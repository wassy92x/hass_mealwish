"""Ablauf der Änderungen von Erwachsenen mit Mealie-Aufrufen und Ereignissen.

Gerichte mit Tag stehen nur in Mealie; MealWish speichert nur Gerichte ohne Tag. Jede
Änderung läuft durch PlanningStore.async_update: erst prüfen, dann Mealie, dann den
Entwurf ändern. Schlägt Mealie fehl, bleibt in HA alles, wie es war. Danach wird der
Speiseplan neu gelesen.

Ob ein Wunsch erfüllt ist, wird aus Speiseplan und Gerichten ohne Tag abgeleitet. Der
Manager merkt sich nur im Arbeitsspeicher, welche Wünsche zuletzt erfüllt waren, um für
neu erfüllte das Ereignis „Wunsch erfüllt“ auszulösen.
"""

from __future__ import annotations

import inspect
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util import dt as dt_util

from .access import Actor, Role, as_service_error, rule_context
from .catalog import ENTRY_LUNCH, ENTRY_SIDE
from .const import CONF_ABSENCE_FROM, CONF_ABSENCE_TO, DOMAIN, MEALIE_DOMAIN
from .data import MealWishConfigEntry
from .models import PlannedMeal, PlanningState
from .names import first_name
from .planned import (
    add_planned,
    check_planned_day,
    drop_planned,
    find_planned,
    lunch_days,
    remove_planned,
)
from .rules import (
    RuleContext,
    RuleError,
    is_open,
    mark_cooked,
    planned_meals,
    set_cooked_day,
    wishes_served_by,
)
from .texts import join_names, text

_LOGGER = logging.getLogger(__name__)

EVENT_TYPE = f"{DOMAIN}_event"
TYPE_PLANNED = "meal_planned"
TYPE_FULFILLED = "wish_fulfilled"
TYPE_COOKED = "cooked_today"
TRIGGER_TYPES = (TYPE_PLANNED, TYPE_FULFILLED, TYPE_COOKED)


def _new_uid() -> str:
    return uuid.uuid4().hex


class PlanningManager:
    """Führt Planen, Kochen, Streichen und Verschieben aus."""

    def __init__(self, hass: HomeAssistant, entry: MealWishConfigEntry) -> None:
        """Für einen geladenen Eintrag."""
        self.hass = hass
        self.entry = entry
        # Zuletzt erfüllte Wünsche (nur im Arbeitsspeicher); None bis zum ersten Blick.
        self._fulfilled: set[str] | None = None

    # --- Hilfen -------------------------------------------------------------------

    def person_name(self, person: str) -> str:
        """Anzeigename einer Person: nur der Vorname."""
        return first_name(self.hass, person)

    def absent_days(self) -> set[date]:
        """Tage im Abwesenheitszeitraum aus den gewählten Datums-Helfern."""
        options = self.entry.options
        bounds: list[date] = []
        for key in (CONF_ABSENCE_FROM, CONF_ABSENCE_TO):
            entity_id = options.get(key)
            state = self.hass.states.get(entity_id) if entity_id else None
            try:
                bounds.append(date.fromisoformat(state.state[:10]))  # type: ignore[union-attr]
            except (AttributeError, ValueError):
                return set()
        start, end = bounds
        return {start + timedelta(days=i) for i in range((end - start).days + 1)}

    def describe(self, meal: PlannedMeal) -> str | None:
        """Beilagen eines Gerichts ohne Tag, z. B. „mit Reis“."""
        catalog = self.entry.runtime_data.coordinator.data.catalog
        names = join_names(self.hass, (catalog.name_of(side_id) for side_id in meal.side_ids))
        return text(self.hass, "with", sides=names) if names else None

    @staticmethod
    def require_adult(actor: Actor) -> None:
        """Planen, Kochen und Streichen sind Sache der Erwachsenen."""
        if actor.role is not Role.ADULT:
            raise as_service_error(RuleError("adults_only"))

    async def _mealie(self, service: str, data: dict[str, Any]) -> dict[str, Any] | None:
        response = await self.hass.services.async_call(
            MEALIE_DOMAIN,
            service,
            {"config_entry_id": self.entry.runtime_data.mealie_entry_id, **data},
            blocking=True,
            return_response=service == "set_mealplan",
        )
        return dict(response) if response else None

    async def _set_meal(self, day: date, recipe_id: str, side_ids: list[str]) -> None:
        """Hauptgericht als lunch und jede Beilage als side eintragen."""
        response = await self._mealie(
            "set_mealplan", {"date": day, "entry_type": ENTRY_LUNCH, "recipe_id": recipe_id}
        )
        created = [int(((response or {}).get("mealplan") or {})["mealplan_id"])]
        try:
            for side_id in side_ids:
                side = await self._mealie(
                    "set_mealplan", {"date": day, "entry_type": ENTRY_SIDE, "recipe_id": side_id}
                )
                if side_entry_id := ((side or {}).get("mealplan") or {}).get("mealplan_id"):
                    created.append(int(side_entry_id))
        except HomeAssistantError:
            # Kein halber Eintrag in Mealie: was schon eingetragen ist, wieder entfernen.
            for entry_id in reversed(created):
                try:
                    await self._mealie("delete_mealplan", {"mealplan_id": entry_id})
                except HomeAssistantError:
                    _LOGGER.debug("Could not remove entry %s", entry_id)
            raise

    async def _delete_day(self, draft: PlanningState, ctx: RuleContext, day: date) -> None:
        """Mittagessen und Beilagen eines Tages aus Mealie löschen.

        War das Gericht vorher ohne Tag geplant und bekam es seinen Tag direkt in Mealie,
        steht es noch im Speicher; ohne den Tag in Mealie tauchte es sonst wieder auf.
        """
        entries = [
            e for e in ctx.plan if e.day == day and e.entry_type in (ENTRY_LUNCH, ENTRY_SIDE)
        ]
        for plan_entry in entries:
            try:
                await self._mealie("delete_mealplan", {"mealplan_id": plan_entry.mealplan_id})
            except ServiceValidationError:
                _LOGGER.debug("Entry %s was already gone in Mealie", plan_entry.mealplan_id)
        for entry in entries:
            if entry.entry_type == ENTRY_LUNCH and entry.recipe_id:
                drop_planned(draft, entry.recipe_id)

    async def _run[T](self, change: Callable[[PlanningState, RuleContext], Awaitable[T] | T]) -> T:
        """Änderung ausführen und danach den Speiseplan neu lesen."""
        ctx = rule_context(self.entry)
        store = self.entry.runtime_data.store

        async def mutate(draft: PlanningState) -> T:
            result = change(draft, ctx)
            if inspect.isawaitable(result):
                result = await result
            return result  # type: ignore[return-value]

        try:
            result = await store.async_update(mutate)
        except RuleError as err:
            raise as_service_error(err) from err
        except ServiceValidationError:
            raise
        except HomeAssistantError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="mealie_failed",
                translation_placeholders={"error": str(err) or type(err).__name__},
            ) from err
        await self.entry.runtime_data.coordinator.async_refresh()
        return result

    def _fire(self, kind: str, recipe_id: str, **extra: Any) -> None:
        catalog = self.entry.runtime_data.coordinator.data.catalog
        self.hass.bus.async_fire(
            EVENT_TYPE,
            {"type": kind, "recipe_id": recipe_id, "meal": catalog.name_of(recipe_id) or recipe_id}
            | extra,
        )

    @callback
    def async_check_fulfilled(self) -> None:
        """Für Wünsche, die seit dem letzten Blick erfüllt sind, „Wunsch erfüllt“ auslösen.

        Läuft nach dem regelmäßigen Abgleich und nach jeder Änderung, nicht nach einem reinen
        Live-Abruf (Karte öffnen): der liest nur. Beim ersten Mal wird nur gemerkt, was schon
        erfüllt ist.
        """
        coordinator = self.entry.runtime_data.coordinator
        data = coordinator.data
        if data is None or coordinator.live_read:
            return
        state = self.entry.runtime_data.store.state
        fulfilled = {w.uid for w in state.wishes if not is_open(w, state, data.plan)}
        previous, self._fulfilled = self._fulfilled, fulfilled
        if previous is None:
            return
        for wish in state.wishes:
            if wish.uid in fulfilled - previous:
                self._fire(
                    TYPE_FULFILLED,
                    wish.recipe_id,
                    person=wish.person,
                    child=self.person_name(wish.person),
                )

    # --- Änderungen -----------------------------------------------------------------

    async def async_fix(
        self, actor: Actor, recipe_id: str, side_ids: list[str], day: date | None
    ) -> None:
        """Planen, mit Tag (in Mealie) oder ohne Tag (hier)."""
        self.require_adult(actor)
        if day is None:
            meal = await self._run(
                lambda draft, ctx: add_planned(
                    draft,
                    ctx,
                    recipe_id=recipe_id,
                    side_ids=side_ids,
                    uid=_new_uid(),
                    now=dt_util.now(),
                )
            )
            self._fire(TYPE_PLANNED, recipe_id, description=self.describe(meal))
            return

        async def change(draft: PlanningState, ctx: RuleContext) -> bool:
            check_planned_day(ctx, recipe_id, side_ids, day)
            # Wünsche ohne Tag im Essensplan (offen oder ohne Tag geplant) hängen danach an
            # diesem Tag; ein vergangener Tag wird festgehalten.
            served = wishes_served_by(draft, ctx.plan, recipe_id, None)
            await self._set_meal(day, recipe_id, side_ids)
            drop_planned(draft, recipe_id)
            if day < ctx.today:
                set_cooked_day(served, day, ctx.today)
            return day == ctx.today

        if await self._run(change):
            self._fire(TYPE_COOKED, recipe_id)

    async def async_cook_today(self, actor: Actor, recipe_id: str, side_ids: list[str]) -> None:
        """Heute kochen."""
        self.require_adult(actor)
        await self.async_fix(actor, recipe_id, side_ids, dt_util.now().date())

    async def async_cook_entry(self, actor: Actor, uid: str) -> None:
        """Gericht ohne Tag abhaken: heute gekocht, mit seinen Beilagen."""
        self.require_adult(actor)
        try:
            meal = find_planned(self.entry.runtime_data.store.state, uid)
        except RuleError as err:
            raise as_service_error(err) from err
        await self.async_cook_today(actor, meal.recipe_id, list(meal.side_ids))

    async def async_strike(self, actor: Actor, day: date) -> None:
        """Gericht eines Tages aus Mealie entfernen; Wünsche dazu sind wieder offen."""
        self.require_adult(actor)

        async def change(draft: PlanningState, ctx: RuleContext) -> None:
            if day < ctx.today:
                raise RuleError("past_day")
            if day not in lunch_days(ctx.plan):
                raise RuleError("nothing_planned", day=day.isoformat())
            await self._delete_day(draft, ctx, day)

        await self._run(change)

    async def async_move(self, actor: Actor, day: date, to_day: date | None) -> None:
        """Gericht eines Tages auf einen anderen Tag oder zu den Gerichten ohne Tag."""
        self.require_adult(actor)

        async def change(draft: PlanningState, ctx: RuleContext) -> str | None:
            # Vergangene Tage dürfen Quelle (es gab es doch nicht) und Ziel (es gab es an
            # einem anderen Tag) sein; die Wünsche ziehen mit.
            lunch = next(
                (
                    e
                    for e in ctx.plan
                    if e.day == day and e.entry_type == ENTRY_LUNCH and e.recipe_id
                ),
                None,
            )
            if lunch is None or lunch.recipe_id is None:
                raise RuleError("nothing_planned", day=day.isoformat())
            if to_day == day:
                return None
            side_ids = [
                e.recipe_id
                for e in ctx.plan
                if e.day == day and e.entry_type == ENTRY_SIDE and e.recipe_id
            ]
            served = wishes_served_by(draft, ctx.plan, lunch.recipe_id, day)
            if to_day is None:
                if any(m.recipe_id == lunch.recipe_id for m in planned_meals(draft, ctx.plan)):
                    name = ctx.catalog.name_of(lunch.recipe_id) or lunch.recipe_id
                    raise RuleError("already_fixed", meal=name)
                await self._delete_day(draft, ctx, day)
                set_cooked_day(served, None, ctx.today)
                draft.planned.append(
                    PlannedMeal(_new_uid(), lunch.recipe_id, dt_util.now(), side_ids)
                )
                return None
            if to_day in lunch_days(ctx.plan):
                key = "today_taken" if to_day == ctx.today else "day_taken"
                raise RuleError(key, day=to_day.isoformat())
            # Erst neu eintragen, dann den alten Tag leeren: scheitert Mealie, bleibt das Alte.
            await self._set_meal(to_day, lunch.recipe_id, side_ids)
            await self._delete_day(draft, ctx, day)
            set_cooked_day(served, to_day, ctx.today)
            return lunch.recipe_id if to_day == ctx.today else None

        if cooked := await self._run(change):
            self._fire(TYPE_COOKED, cooked)

    async def async_mark_cooked(self, actor: Actor, recipe_id: str) -> None:
        """„Gab es schon“: gekocht, ohne einen Tag in Mealie einzutragen."""
        self.require_adult(actor)
        await self._run(lambda draft, ctx: mark_cooked(draft, ctx, recipe_id))

    async def async_remove_entries(self, actor: Actor, uids: list[str]) -> None:
        """Gerichte ohne Tag streichen; Wünsche dazu sind wieder offen."""
        self.require_adult(actor)
        await self._run(lambda draft, _ctx: remove_planned(draft, uids))


def as_date(value: Any) -> date | None:
    """Datum aus einem Aktions-Feld."""
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))
