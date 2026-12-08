"""Spielregeln für Wünsche, ohne Bezug zu Home Assistant.

Ein Wunsch ist erfüllt, sobald sein Gericht ab dem Tag des Wunsches im Mealie-Speiseplan
steht oder Erwachsene es ohne Tag geplant haben. Das wird live abgeleitet und nicht
gespeichert: Wird der Eintrag in Mealie gelöscht oder das Gericht ohne Tag entfernt, ist
der Wunsch wieder offen.

Alle ändernden Funktionen arbeiten auf einem Entwurf des Zustands (siehe
PlanningStore.async_update) und werfen RuleError, bevor sie etwas ändern.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .catalog import ENTRY_LUNCH, Catalog, PlanEntry, last_cooked, planned_after
from .models import PlannedMeal, PlanningState, Wish


class RuleError(Exception):
    """Ein Verstoß gegen die Spielregeln; key ist der Übersetzungsschlüssel."""

    def __init__(self, key: str, **placeholders: str) -> None:
        """Verstoß mit Platzhaltern für die Meldung."""
        super().__init__(key)
        self.key = key
        self.placeholders = placeholders


@dataclass(frozen=True, slots=True)
class Limits:
    """Grenzen aus „Konfigurieren“."""

    max_wishes: int
    max_elaborate: int
    block_days: int
    history_days: int
    # Ein Wunschtag liegt zwischen heute und so vielen Tagen voraus.
    window_days: int = 7
    # Höchstens so viele einfache Gerichte je Kind; None heißt: nur max_wishes zählt.
    max_quick: int | None = None


@dataclass(frozen=True, slots=True)
class RuleContext:
    """Was die Regeln außer dem gespeicherten Zustand wissen müssen."""

    catalog: Catalog
    plan: list[PlanEntry]
    today: date
    limits: Limits


# --- Abgeleitet: erfüllt oder offen ------------------------------------------------


def _scheduled_on(plan: Iterable[PlanEntry], recipe_id: str, since: date) -> date | None:
    """Erster Tag ab since, an dem das Gericht in Mealie als Mittagessen steht."""
    days = [
        entry.day
        for entry in plan
        if entry.entry_type == ENTRY_LUNCH and entry.recipe_id == recipe_id and entry.day >= since
    ]
    return min(days) if days else None


def scheduled_on(wish: Wish, plan: Iterable[PlanEntry]) -> date | None:
    """Tag, an dem der Wunsch gekocht wird oder wurde, oder None."""
    if wish.fulfilled_on is not None:
        return wish.fulfilled_on
    return _scheduled_on(plan, wish.recipe_id, wish.created.date())


def wishes_served_by(
    state: PlanningState, plan: Iterable[PlanEntry], recipe_id: str, day: date | None
) -> list[Wish]:
    """Wünsche, die gerade der Eintrag an day erfüllt; mit None die ohne Tag im Essensplan.

    Ohne Tag heißt: noch offen oder nur über die geplanten Gerichte erfüllt.
    """
    entries = list(plan)
    return [
        wish
        for wish in state.wishes
        if wish.recipe_id == recipe_id and scheduled_on(wish, entries) == day
    ]


def set_cooked_day(wishes: Iterable[Wish], day: date | None, today: date) -> None:
    """Kochtag nach dem Verschieben neu festlegen.

    Vergangene Tage werden festgehalten: Der Essensplan allein reicht dort nicht, weil ein
    Wunsch nur ab seinem eigenen Tag als erfüllt gilt. Ab heute leitet sich der Tag wieder
    aus dem Essensplan ab.
    """
    for wish in wishes:
        wish.fulfilled_on = day if day is not None and day < today else None


def mark_cooked(state: PlanningState, ctx: RuleContext, recipe_id: str) -> None:
    """„Gab es schon“: gekocht, ohne einen Tag einzutragen.

    Alle Wünsche zu dem Gericht, die keinen Tag im Essensplan haben, gelten mit heute als
    Kochtag als erfüllt; das Gericht verlässt die geplanten Gerichte. Die Sperre nach dem
    Kochen kommt aus Mealie und greift deshalb nicht.
    """
    for wish in wishes_served_by(state, ctx.plan, recipe_id, None):
        wish.fulfilled_on = ctx.today
    state.planned = [meal for meal in state.planned if meal.recipe_id != recipe_id]


def planned_meals(state: PlanningState, plan: Iterable[PlanEntry]) -> list[PlannedMeal]:
    """Geplante Gerichte ohne Tag, die noch keinen Tag in Mealie bekommen haben."""
    entries = list(plan)
    return [
        meal
        for meal in state.planned
        if _scheduled_on(entries, meal.recipe_id, meal.created.date()) is None
    ]


def is_open(wish: Wish, state: PlanningState, plan: Iterable[PlanEntry]) -> bool:
    """Weder in Mealie eingeplant noch ohne Tag geplant."""
    entries = list(plan)
    if scheduled_on(wish, entries) is not None:
        return False
    return all(meal.recipe_id != wish.recipe_id for meal in planned_meals(state, entries))


def open_wishes(state: PlanningState, ctx: RuleContext, person: str | None = None) -> list[Wish]:
    """Offene Wünsche, die ältesten zuerst; mit person nur die eines Kindes."""
    return sorted(
        (
            wish
            for wish in state.wishes
            if (person is None or wish.person == person) and is_open(wish, state, ctx.plan)
        ),
        key=lambda wish: wish.created,
    )


@dataclass(frozen=True, slots=True)
class Fulfilment:
    """Wie viele Wünsche eines Kindes im Zeitraum beachtet wurden, von wie vielen."""

    fulfilled: int = 0
    wished: int = 0


def recent_fulfilment(state: PlanningState, ctx: RuleContext, person: str) -> Fulfilment:
    """Beachtete Wünsche im Zeitraum (heute eingeschlossen) und alle, die dafür in Frage kamen.

    Der Zeitraum ist so viele Tage lang, wie ein Kind offene Wünsche haben darf.

    Beachtet ist ein Wunsch, dessen Gericht im Zeitraum gekocht wurde oder schon eingeplant
    ist (an einem späteren Tag oder ohne Tag). Dazu zählen alle noch offenen Wünsche;
    zurückgenommene sind nicht mehr gespeichert und zählen nicht.
    """
    first = ctx.today - timedelta(days=ctx.limits.max_wishes - 1)
    planned_ids = {meal.recipe_id for meal in planned_meals(state, ctx.plan)}
    fulfilled = still_open = 0
    for wish in state.wishes:
        if wish.person != person:
            continue
        day = scheduled_on(wish, ctx.plan)
        if day is not None:
            fulfilled += day >= first
        elif wish.recipe_id in planned_ids:
            fulfilled += 1
        else:
            still_open += 1
    return Fulfilment(fulfilled=fulfilled, wished=fulfilled + still_open)


def blocked_until(ctx: RuleContext, recipe_id: str) -> date | None:
    """Letzter Tag der Sperre nach dem Kochen, oder None, wenn nicht gesperrt."""
    cooked = last_cooked(ctx.plan, ctx.today).get(recipe_id)
    if cooked is None:
        return None
    until = cooked + timedelta(days=ctx.limits.block_days)
    return until if until > ctx.today else None


# --- Wünsche ------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PlannedLoad:
    """Was Erwachsene schon geplant haben; senkt die freien Wünsche aller Kinder."""

    total: int = 0
    quick: int = 0
    elaborate: int = 0


def planned_load(state: PlanningState, ctx: RuleContext) -> PlannedLoad:
    """Mittagessen von heute an in den nächsten max_wishes Tagen und Gerichte ohne Tag.

    Einfach oder aufwendig zählt nach dem Gericht; ein Eintrag ohne bekanntes Rezept
    (z. B. nur ein Titel in Mealie oder ein gelöschtes Rezept) zählt als einfach.
    """
    last = ctx.today + timedelta(days=ctx.limits.max_wishes - 1)
    recipe_ids: list[str | None] = [
        entry.recipe_id
        for entry in ctx.plan
        if entry.entry_type == ENTRY_LUNCH and ctx.today <= entry.day <= last
    ]
    recipe_ids += [meal.recipe_id for meal in planned_meals(state, ctx.plan)]
    quick = elaborate = 0
    for recipe_id in recipe_ids:
        meal = ctx.catalog.meals.get(recipe_id) if recipe_id else None
        if meal is None or meal.quick:
            quick += 1
        else:
            elaborate += 1
    return PlannedLoad(total=len(recipe_ids), quick=quick, elaborate=elaborate)


@dataclass(frozen=True, slots=True)
class WishBudget:
    """Wie viele Wünsche ein Kind noch frei hat."""

    open: int
    free: int
    quick_free: int
    elaborate_free: int


def wish_budget(state: PlanningState, ctx: RuleContext, person: str) -> WishBudget:
    """Freie Wünsche insgesamt und je Art; die Arten sind durch „insgesamt“ gedeckelt.

    Was Erwachsene geplant haben (planned_load), zählt bei jedem Kind mit; nie unter 0.
    """
    own = open_wishes(state, ctx, person)
    load = planned_load(state, ctx)
    meals = ctx.catalog.meals
    quick = load.quick + sum(
        1 for w in own if (d := meals.get(w.recipe_id)) is not None and d.quick
    )
    elaborate = load.elaborate + sum(
        1 for w in own if (d := meals.get(w.recipe_id)) is not None and not d.quick
    )
    limits = ctx.limits
    free = max(limits.max_wishes - len(own) - load.total, 0)
    max_quick = limits.max_wishes if limits.max_quick is None else limits.max_quick
    return WishBudget(
        open=len(own),
        free=free,
        quick_free=min(max(max_quick - quick, 0), free),
        elaborate_free=min(max(limits.max_elaborate - elaborate, 0), free),
    )


def _find(state: PlanningState, uid: str) -> Wish:
    for wish in state.wishes:
        if wish.uid == uid:
            return wish
    raise RuleError("wish_not_found")


def check_removable(
    state: PlanningState, ctx: RuleContext, uid: str, *, person: str | None = None
) -> Wish:
    """Darf dieser Wunsch zurückgenommen (oder ersetzt) werden? Nur, solange er offen ist.

    person: wenn gesetzt, muss der Wunsch diesem Kind gehören.
    """
    wish = _find(state, uid)
    if person is not None and wish.person != person:
        raise RuleError("not_own_wish")
    if not is_open(wish, state, ctx.plan):
        raise RuleError("wish_fulfilled")
    return wish


def add_wish(
    state: PlanningState,
    ctx: RuleContext,
    *,
    person: str,
    recipe_id: str,
    side_ids: list[str],
    uid: str,
    now: datetime,
    replaces: str | None = None,
    day: date | None = None,
) -> Wish:
    """Wunsch prüfen und eintragen; optional einen offenen Wunsch dabei ersetzen.

    Ein Kind hat nie mehr offene Wünsche als erlaubt. day ist der Wunschtag; jedes Kind
    kann einen Tag mit höchstens einem Wunsch belegen.
    """
    replaced = check_removable(state, ctx, replaces, person=person) if replaces else None

    meal = ctx.catalog.meals.get(recipe_id)
    if meal is None:
        raise RuleError("unknown_meal")
    if any(side_id not in meal.side_ids for side_id in side_ids):
        raise RuleError("invalid_side", meal=meal.name)

    others = [
        w for w in open_wishes(state, ctx, person) if replaced is None or w.uid != replaced.uid
    ]
    if any(w.recipe_id == recipe_id for w in others):
        raise RuleError("already_wished", meal=meal.name)
    # Von Erwachsenen Geplantes zählt bei jedem Kind mit.
    load = planned_load(state, ctx)
    if len(others) + load.total >= ctx.limits.max_wishes:
        raise RuleError("too_many_wishes", max=str(ctx.limits.max_wishes))
    meals = ctx.catalog.meals
    if meal.quick and ctx.limits.max_quick is not None:
        quick = load.quick + sum(
            1 for w in others if (o := meals.get(w.recipe_id)) is not None and o.quick
        )
        if quick >= ctx.limits.max_quick:
            raise RuleError("too_many_quick", max=str(ctx.limits.max_quick))
    if not meal.quick:
        elaborate = load.elaborate + sum(
            1 for w in others if (o := meals.get(w.recipe_id)) is not None and not o.quick
        )
        if elaborate >= ctx.limits.max_elaborate:
            raise RuleError("too_many_elaborate", max=str(ctx.limits.max_elaborate))
    if day is not None:
        last = ctx.today + timedelta(days=ctx.limits.window_days - 1)
        if not ctx.today <= day <= last:
            raise RuleError("invalid_wish_day", first=ctx.today.isoformat(), last=last.isoformat())
        if taken := next((w for w in others if w.day == day), None):
            name = ctx.catalog.name_of(taken.recipe_id) or taken.recipe_id
            raise RuleError("wish_day_taken", day=day.isoformat(), meal=name)

    if until := blocked_until(ctx, recipe_id):
        raise RuleError("recently_cooked", meal=meal.name, until=until.isoformat())
    if planned := planned_after(ctx.plan, ctx.today).get(recipe_id):
        raise RuleError("already_planned", meal=meal.name, day=planned.isoformat())
    if any(p.recipe_id == recipe_id for p in planned_meals(state, ctx.plan)):
        raise RuleError("already_fixed", meal=meal.name)

    if replaced is not None:
        state.wishes.remove(replaced)
    wish = Wish(
        uid=uid, person=person, recipe_id=recipe_id, side_ids=side_ids, created=now, day=day
    )
    state.wishes.append(wish)
    return wish


def remove_wishes(
    state: PlanningState, ctx: RuleContext, uids: Iterable[str], *, person: str | None
) -> None:
    """Offene Wünsche zurücknehmen; alle oder keiner."""
    wishes = [check_removable(state, ctx, uid, person=person) for uid in uids]
    for wish in wishes:
        state.wishes.remove(wish)


# --- Nächtliches Aufräumen -----------------------------------------------------------


def clean_up(state: PlanningState, plan: list[PlanEntry], today: date, history_days: int) -> bool:
    """Nachts: was vorbei ist, festhalten oder entfernen; True, wenn sich etwas tat.

    * Ein Wunsch, dessen Gericht an einem vergangenen Tag gekocht wurde, bekommt diesen Tag
      fest; so bleibt er für „Beliebt“ erfüllt, auch wenn der Tag aus dem abgerufenen
      Zeitraum fällt.
    * Erfüllte Wünsche älter als der Verlaufszeitraum werden gelöscht.
    * Ein vergangener Wunschtag ist als Hinweis wertlos; der Wunsch selbst bleibt.
    * Ein Gericht ohne Tag, das in Mealie an einem vergangenen Tag stand, ist erledigt.
    """
    changed = False
    for wish in state.wishes:
        if wish.fulfilled_on is None:
            day = _scheduled_on(plan, wish.recipe_id, wish.created.date())
            if day is not None and day < today:
                wish.fulfilled_on = day
                changed = True
        if wish.day is not None and wish.day < today and wish.fulfilled_on is None:
            wish.day = None
            changed = True
    limit = today - timedelta(days=history_days)
    keep = [w for w in state.wishes if w.fulfilled_on is None or w.fulfilled_on >= limit]
    planned = [
        meal
        for meal in state.planned
        if (day := _scheduled_on(plan, meal.recipe_id, meal.created.date())) is None or day >= today
    ]
    changed |= len(keep) != len(state.wishes) or len(planned) != len(state.planned)
    state.wishes = keep
    state.planned = planned
    return changed
