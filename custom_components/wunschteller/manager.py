"""Ablauf aller Änderungen mit Mealie-Aufrufen, Neuplanung und Ereignissen.

Jede Änderung läuft durch PlanningStore.async_update: erst prüfen, dann Mealie, dann
den Entwurf ändern und das Fenster neu planen. Schlägt Mealie fehl, bleibt in HA alles,
wie es war. Danach wird der Plan neu abgerufen und die Ereignisse werden ausgelöst.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util import dt as dt_util

from .access import Actor, Role, as_service_error, rule_context
from .catalog import ENTRY_LUNCH, ENTRY_SIDE, PlanEntry, join_names
from .const import (
    CONF_ABSENCE_FROM,
    CONF_ABSENCE_TO,
    CONF_HISTORY_DAYS,
    CONF_WINDOW_DAYS,
    DEFAULT_HISTORY_DAYS,
    DEFAULT_WINDOW_DAYS,
    DOMAIN,
    MEALIE_DOMAIN,
)
from .data import WunschtellerConfigEntry
from .models import Origin, PlanningState, WindowEntry
from .names import first_name
from .rules import RuleContext, RuleError
from .window import (
    Outcome,
    apply_planned,
    check_planned_day,
    find_entry,
    fix_without_day,
    free_slots,
    lunch_days,
    move_planned,
    plan_window,
    reconcile,
    remove_entry,
    side_for,
    strike_planned,
    unschedule_planned,
)

_LOGGER = logging.getLogger(__name__)

EVENT_TYPE = f"{DOMAIN}_ereignis"
TYPE_IN_WINDOW = "ins_fenster"
TYPE_FULFILLED = "wunsch_erfuellt"
TYPE_COOKED = "heute_gekocht"
TRIGGER_TYPES = (TYPE_IN_WINDOW, TYPE_FULFILLED, TYPE_COOKED)


def _new_uid() -> str:
    return uuid.uuid4().hex


class PlanningManager:
    """Führt Festlegen, Kochen, Streichen, Abgleich und Planung aus."""

    def __init__(self, hass: HomeAssistant, entry: WunschtellerConfigEntry) -> None:
        """Für einen geladenen Eintrag."""
        self.hass = hass
        self.entry = entry

    # --- Hilfen -------------------------------------------------------------------

    @property
    def _window_days(self) -> int:
        return int(self.entry.options.get(CONF_WINDOW_DAYS, DEFAULT_WINDOW_DAYS))

    @property
    def _history_days(self) -> int:
        return int(self.entry.options.get(CONF_HISTORY_DAYS, DEFAULT_HISTORY_DAYS))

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

    def describe(self, entry: WindowEntry) -> str:
        """Herkunft eines Eintrags, z. B. „Wunsch: Kind 3 (wartete 9 Tage)“."""
        catalog = self.entry.runtime_data.coordinator.data.catalog
        state = self.entry.runtime_data.store.state

        def side_names(side_ids: list[str]) -> str:
            return join_names(catalog.name_of(side_id) for side_id in side_ids)

        if entry.origin is Origin.FIXED:
            text = "Fest (Erwachsene)"
            if sides := side_names(entry.fixed_side_ids):
                text += f", mit {sides}"
            return text
        if entry.origin is Origin.IDEA:
            return "Idee"
        today = dt_util.now().date()
        people: list[str] = []
        for side in entry.sides:
            if side.person in people:
                continue
            people.append(side.person)
        wish_days = {
            wish.person: wish.day
            for wish in state.wishes
            if wish.uid in entry.wish_uids and wish.day is not None
        }
        parts = []
        for person in people:
            start = state.wait_start.get(person)
            days = (today - dt_util.as_local(start).date()).days if start else 0
            text = f"wartete {days} Tage"
            if day := wish_days.get(person):
                text += f", wünscht sich {short_day(day)}"
            parts.append(f"{self.person_name(person)} ({text})")
        text = "Wunsch: " + ", ".join(parts)
        sides = [
            f"{names} ({self.person_name(side.person)})"
            for side in entry.sides
            if (names := side_names(side.side_ids))
        ]
        if sides:
            text += "; Beilage: " + "; ".join(sides)
        return text

    @staticmethod
    def require_adult(actor: Actor) -> None:
        """Festlegen, Kochen und Streichen sind Sache der Erwachsenen."""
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

    async def _set_meal(self, day: date, recipe_id: str, side_ids: list[str]) -> int:
        """Hauptgericht als lunch und jede Beilage als side eintragen; ID des Hauptgerichts."""
        response = await self._mealie(
            "set_mealplan", {"date": day, "entry_type": ENTRY_LUNCH, "recipe_id": recipe_id}
        )
        mealplan_id = int(((response or {}).get("mealplan") or {})["mealplan_id"])
        created = [mealplan_id]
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
                    _LOGGER.debug("Eintrag %s ließ sich nicht entfernen", entry_id)
            raise
        return mealplan_id

    async def _run(
        self, change: Callable[[PlanningState, RuleContext], Awaitable[Outcome] | Outcome]
    ) -> Outcome:
        """Änderung, Neuplanung, neuer Abruf und Ereignisse."""
        ctx = rule_context(self.entry)
        store = self.entry.runtime_data.store

        async def mutate(draft: PlanningState) -> Outcome:
            outcome = change(draft, ctx)
            if not isinstance(outcome, Outcome):
                outcome = await outcome
            planned = self._plan(draft, ctx)
            outcome.added += planned.added
            outcome.fulfilled += planned.fulfilled
            return outcome

        try:
            outcome = await store.async_update(mutate)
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
        self._fire(outcome)
        return outcome

    def _plan(self, draft: PlanningState, ctx: RuleContext) -> Outcome:
        slots = free_slots(ctx, self._window_days, self.absent_days())
        return plan_window(
            draft,
            ctx,
            slots=slots,
            now=dt_util.now(),
            history_days=self._history_days,
            new_uid=_new_uid,
        )

    async def _refresh(self) -> None:
        await self.entry.runtime_data.coordinator.async_refresh()

    def _fire(self, outcome: Outcome) -> None:
        catalog = self.entry.runtime_data.coordinator.data.catalog
        fire = self.hass.bus.async_fire
        for entry in outcome.added:
            fire(
                EVENT_TYPE,
                {
                    "typ": TYPE_IN_WINDOW,
                    "rezept_id": entry.recipe_id,
                    "gericht": catalog.name_of(entry.recipe_id) or entry.recipe_id,
                    "herkunft": entry.origin.value,
                    "beschreibung": self.describe(entry),
                },
            )
        for wish in outcome.fulfilled:
            fire(
                EVENT_TYPE,
                {
                    "typ": TYPE_FULFILLED,
                    "rezept_id": wish.recipe_id,
                    "gericht": catalog.name_of(wish.recipe_id) or wish.recipe_id,
                    "person": wish.person,
                    "kind": self.person_name(wish.person),
                },
            )
        for recipe_id in outcome.cooked:
            fire(
                EVENT_TYPE,
                {
                    "typ": TYPE_COOKED,
                    "rezept_id": recipe_id,
                    "gericht": catalog.name_of(recipe_id) or recipe_id,
                },
            )

    # --- Änderungen -----------------------------------------------------------------

    async def async_sync(self) -> None:
        """Abgleich mit Mealie und Neuplanung (nach jedem Abruf und täglich 00:05)."""
        if self.entry.runtime_data.coordinator.data is None:
            return
        now = dt_util.now()
        await self._run(lambda draft, ctx: reconcile(draft, ctx, now, self._history_days))

    async def async_fix(
        self, actor: Actor, recipe_id: str, side_ids: list[str], day: date | None
    ) -> None:
        """Festlegen, mit Tag (Mealie) oder ohne Tag (im Fenster)."""
        self.require_adult(actor)
        now = dt_util.now()
        if day is None:
            await self._run(
                lambda draft, ctx: fix_without_day(
                    draft, ctx, recipe_id=recipe_id, side_ids=side_ids, uid=_new_uid(), now=now
                )
            )
            return

        async def change(draft: PlanningState, ctx: RuleContext) -> Outcome:
            check_planned_day(ctx, recipe_id, side_ids, day)
            mealplan_id = await self._set_meal(day, recipe_id, side_ids)
            return apply_planned(
                draft,
                recipe_id=recipe_id,
                mealplan_id=mealplan_id,
                day=day,
                now=now,
                cooked_today=day == ctx.today,
            )

        await self._run(change)
        await self._refresh()

    async def async_cook_today(self, actor: Actor, recipe_id: str, side_ids: list[str]) -> None:
        """Heute kochen, auch für Gerichte außerhalb des Fensters."""
        self.require_adult(actor)
        await self.async_fix(actor, recipe_id, side_ids, dt_util.now().date())

    async def async_cook_entry(self, actor: Actor, uid: str) -> None:
        """Eintrag im Fenster abhaken: heute gekocht, mit seiner Beilage."""
        self.require_adult(actor)
        entry = next((e for e in self.entry.runtime_data.store.state.window if e.uid == uid), None)
        if entry is None:
            raise as_service_error(RuleError("entry_not_found"))
        await self.async_cook_today(actor, entry.recipe_id, side_for(entry))

    async def async_strike(self, actor: Actor, day: date) -> None:
        """Festes Gericht mit Tag aus Mealie entfernen; Wünsche kommen zurück."""
        self.require_adult(actor)

        async def change(draft: PlanningState, ctx: RuleContext) -> Outcome:
            if day < ctx.today:
                raise RuleError("past_day")
            entries = [
                e for e in ctx.plan if e.day == day and e.entry_type in (ENTRY_LUNCH, ENTRY_SIDE)
            ]
            if not any(e.entry_type == ENTRY_LUNCH for e in entries):
                raise RuleError("nothing_planned", day=day.isoformat())
            for plan_entry in entries:
                try:
                    await self._mealie("delete_mealplan", {"mealplan_id": plan_entry.mealplan_id})
                except ServiceValidationError:
                    _LOGGER.debug("Eintrag %s war in Mealie schon weg", plan_entry.mealplan_id)
                strike_planned(draft, plan_entry.mealplan_id)
            return Outcome()

        await self._run(change)
        await self._refresh()

    async def _delete_entries(self, entries: list[PlanEntry]) -> None:
        for plan_entry in entries:
            try:
                await self._mealie("delete_mealplan", {"mealplan_id": plan_entry.mealplan_id})
            except ServiceValidationError:
                _LOGGER.debug("Eintrag %s war in Mealie schon weg", plan_entry.mealplan_id)

    async def async_move(self, actor: Actor, day: date, to_day: date | None) -> None:
        """Festes Gericht eines Tages auf einen anderen Tag oder ohne Tag zu den geplanten Gerichten."""
        self.require_adult(actor)
        now = dt_util.now()

        async def change(draft: PlanningState, ctx: RuleContext) -> Outcome:
            # Ein vergangener Tag darf Quelle sein (es gab es doch nicht), aber nie Ziel.
            if to_day is not None and to_day < ctx.today:
                raise RuleError("past_day")
            entries = [
                e for e in ctx.plan if e.day == day and e.entry_type in (ENTRY_LUNCH, ENTRY_SIDE)
            ]
            lunch = next((e for e in entries if e.entry_type == ENTRY_LUNCH and e.recipe_id), None)
            if lunch is None or lunch.recipe_id is None:
                raise RuleError("nothing_planned", day=day.isoformat())
            if to_day == day:
                return Outcome()
            side_ids = [e.recipe_id for e in entries if e.entry_type == ENTRY_SIDE and e.recipe_id]
            if to_day is None:
                outcome = unschedule_planned(
                    draft,
                    ctx,
                    mealplan_id=lunch.mealplan_id,
                    recipe_id=lunch.recipe_id,
                    side_ids=side_ids,
                    uid=_new_uid(),
                    now=now,
                )
                await self._delete_entries(entries)
                return outcome
            if to_day in lunch_days(ctx.plan):
                key = "today_taken" if to_day == ctx.today else "day_taken"
                raise RuleError(key, day=to_day.isoformat())
            # Erst neu eintragen, dann den alten Tag leeren: scheitert Mealie, bleibt das Alte.
            new_id = await self._set_meal(to_day, lunch.recipe_id, side_ids)
            await self._delete_entries(entries)
            move_planned(
                draft,
                old_id=lunch.mealplan_id,
                new_id=new_id,
                day=to_day,
                recipe_id=lunch.recipe_id,
            )
            return Outcome(cooked=[lunch.recipe_id] if to_day == ctx.today else [])

        await self._run(change)
        await self._refresh()

    async def async_remove_entries(self, actor: Actor, uids: list[str]) -> None:
        """Einträge im Fenster streichen."""
        self.require_adult(actor)
        today = dt_util.now().date()

        def change(draft: PlanningState, ctx: RuleContext) -> Outcome:
            for uid in uids:
                find_entry(draft, uid)
            for uid in uids:
                remove_entry(draft, uid, today, self._window_days)
            return Outcome()

        await self._run(change)

    async def async_replan(self) -> None:
        """Nur neu planen, z. B. nach einem Wunsch."""
        if self.entry.runtime_data.coordinator.data is None:
            return
        await self._run(lambda draft, ctx: Outcome())


WEEKDAYS = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")


def short_day(day: date) -> str:
    """Kurzes Datum wie in der Karte, z. B. „Mi 9.12.“."""
    return f"{WEEKDAYS[day.weekday()]} {day.day}.{day.month}."


def as_date(value: Any) -> date | None:
    """Datum aus einem Aktions-Feld."""
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))
