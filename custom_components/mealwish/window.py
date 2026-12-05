"""Fenster planen, Festlegen, Kochen, Streichen und Abgleich mit Mealie, ohne Bezug zu HA.

Wie in rules.py arbeiten alle Funktionen auf einem Entwurf des Zustands und werfen
RuleError, bevor sie etwas ändern. Aufrufe an Mealie macht die HA-Seite (manager.py);
hier wird nur geprüft, was vorher gelten muss, und eingetragen, was danach gilt.
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .catalog import ENTRY_LUNCH, PlanEntry, last_cooked, planned_after
from .const import PLAN_DAYS_AHEAD
from .models import (
    Origin,
    PlanLink,
    PlanningState,
    SideChoice,
    SlotType,
    Suppression,
    WindowEntry,
    Wish,
    WishStatus,
    side_list,
)
from .rules import RuleContext, RuleError, blocked_until


@dataclass(frozen=True, slots=True)
class Slot:
    """Ein freier Tag im Fenster."""

    day: date
    slot_type: SlotType


@dataclass(slots=True)
class Outcome:
    """Was eine Änderung bewirkt hat; daraus entstehen Ereignisse und Geräte-Auslöser."""

    added: list[WindowEntry] = field(default_factory=list)
    fulfilled: list[Wish] = field(default_factory=list)
    cooked: list[str] = field(default_factory=list)  # Rezept-IDs, heute gekocht


def slot_type_of(day: date) -> SlotType:
    """Sa und So sind Wochenende."""
    return SlotType.WEEKEND if day.weekday() >= 5 else SlotType.WEEKDAY


def lunch_days(plan: Iterable[PlanEntry]) -> set[date]:
    """Tage, an denen in Mealie schon ein Mittagessen steht."""
    return {entry.day for entry in plan if entry.entry_type == ENTRY_LUNCH}


def free_slots(ctx: RuleContext, window_days: int, absent: set[date]) -> list[Slot]:
    """Freie Tage von heute an: ohne Abwesenheit und ohne festes Gericht mit Tag."""
    taken = lunch_days(ctx.plan)
    days = (ctx.today + timedelta(days=offset) for offset in range(window_days))
    return [Slot(day, slot_type_of(day)) for day in days if day not in taken | absent]


# --- Erfüllen und Zurückgeben ---------------------------------------------------------


def fulfil(state: PlanningState, recipe_id: str, now: datetime, by: str) -> list[Wish]:
    """Alle offenen Wünsche zu diesem Gericht erfüllen; die Wartezeit beginnt neu."""
    done: list[Wish] = []
    for wish in state.wishes:
        if wish.recipe_id != recipe_id or wish.status is not WishStatus.OPEN:
            continue
        wish.status = WishStatus.FULFILLED
        wish.fulfilled_at = now
        wish.fulfilled_by = by
        wish.previous_wait_start = state.wait_start.get(wish.person, wish.created)
        state.wait_start[wish.person] = now
        done.append(wish)
    return done


def restore(state: PlanningState, wish_uids: Iterable[str]) -> None:
    """Erfüllte Wünsche wieder öffnen, mit der alten Wartezeit."""
    uids = set(wish_uids)
    for wish in state.wishes:
        if wish.uid not in uids or wish.status is not WishStatus.FULFILLED:
            continue
        # Nur zurückdrehen, wenn das Kind seitdem nichts anderes erfüllt bekommen hat.
        if wish.previous_wait_start and state.wait_start.get(wish.person) == wish.fulfilled_at:
            state.wait_start[wish.person] = wish.previous_wait_start
        wish.status = WishStatus.OPEN
        wish.fulfilled_at = None
        wish.fulfilled_by = None
        wish.previous_wait_start = None


# --- Prüfungen für Erwachsene ------------------------------------------------------


def _check_dish(ctx: RuleContext, recipe_id: str, side_ids: list[str]) -> None:
    dish = ctx.catalog.dishes.get(recipe_id)
    if dish is None:
        raise RuleError("unknown_dish")
    if any(side_id not in dish.side_ids for side_id in side_ids):
        raise RuleError("invalid_side", dish=dish.name)


def check_planned_day(ctx: RuleContext, recipe_id: str, side_ids: list[str], day: date) -> None:
    """Festlegen mit Tag oder heute kochen: Tag frei, nicht in der Vergangenheit."""
    _check_dish(ctx, recipe_id, side_ids)
    if day < ctx.today:
        raise RuleError("past_day")
    if day in lunch_days(ctx.plan):
        key = "today_taken" if day == ctx.today else "day_taken"
        raise RuleError(key, day=day.isoformat())


def side_for(entry: WindowEntry) -> list[str]:
    """Beilagen beim Abhaken: die festgelegten, sonst alle gewünschten."""
    if entry.origin is Origin.FIXED:
        return list(entry.fixed_side_ids)
    return side_list([side_id for side in entry.sides for side_id in side.side_ids])


def find_entry(state: PlanningState, uid: str) -> WindowEntry:
    """Eintrag im Fenster."""
    for entry in state.window:
        if entry.uid == uid:
            return entry
    raise RuleError("entry_not_found")


# --- Änderungen -------------------------------------------------------------------


def fix_without_day(
    state: PlanningState,
    ctx: RuleContext,
    *,
    recipe_id: str,
    side_ids: list[str],
    uid: str,
    now: datetime,
) -> Outcome:
    """Fest ohne Tag: Gericht ist geplant, Wünsche dazu sind sofort erfüllt."""
    _check_dish(ctx, recipe_id, side_ids)
    if planned := planned_after(ctx.plan, ctx.today - timedelta(days=1)).get(recipe_id):
        raise RuleError(
            "already_planned", dish=ctx.catalog.dishes[recipe_id].name, day=planned.isoformat()
        )
    entry = next((e for e in state.window if e.recipe_id == recipe_id), None)
    if entry is not None and entry.origin is Origin.FIXED:
        raise RuleError("already_fixed", dish=ctx.catalog.dishes[recipe_id].name)
    if entry is None:
        entry = WindowEntry(uid, recipe_id, Origin.FIXED, SlotType.WEEKEND, now)
        state.window.append(entry)
    # Ein Wunsch oder eine Idee im Fenster wird zum festen Gericht.
    entry.origin = Origin.FIXED
    entry.fixed_side_ids = list(side_ids)
    entry.sides = []
    done = fulfil(state, recipe_id, now, by=entry.uid)
    entry.wish_uids = [wish.uid for wish in done]
    return Outcome(fulfilled=done)


def apply_planned(
    state: PlanningState,
    *,
    recipe_id: str,
    mealplan_id: int,
    day: date,
    now: datetime,
    cooked_today: bool,
) -> Outcome:
    """Nach einem Mealie-Eintrag mit Tag: Fenster bereinigen, Wünsche erfüllen, merken."""
    by = f"mealie:{mealplan_id}"
    moved: list[str] = []
    for entry in [e for e in state.window if e.recipe_id == recipe_id]:
        if entry.origin is Origin.FIXED:
            moved += entry.wish_uids
        state.window.remove(entry)
    for wish in state.wishes:
        if wish.uid in moved:
            wish.fulfilled_by = by
    done = fulfil(state, recipe_id, now, by=by)
    state.plan_links.append(
        PlanLink(mealplan_id, day, recipe_id, wish_uids=moved + [w.uid for w in done])
    )
    return Outcome(fulfilled=done, cooked=[recipe_id] if cooked_today else [])


def strike_planned(state: PlanningState, mealplan_id: int) -> None:
    """Nach dem Löschen eines Mealie-Eintrags: erfüllte Wünsche kommen zurück."""
    for link in [link for link in state.plan_links if link.mealplan_id == mealplan_id]:
        restore(state, link.wish_uids)
        state.plan_links.remove(link)


def _take_links(state: PlanningState, mealplan_id: int) -> list[str]:
    """Verknüpfungen eines Mealie-Eintrags lösen; die Wünsche dazu zurückgeben."""
    uids: list[str] = []
    for link in [link for link in state.plan_links if link.mealplan_id == mealplan_id]:
        uids += link.wish_uids
        state.plan_links.remove(link)
    return uids


def move_planned(
    state: PlanningState, *, old_id: int, new_id: int, day: date, recipe_id: str
) -> None:
    """Mealie-Eintrag auf einen anderen Tag verschoben: die erfüllten Wünsche ziehen mit."""
    uids = _take_links(state, old_id)
    for wish in state.wishes:
        if wish.uid in uids and wish.fulfilled_by == f"mealie:{old_id}":
            wish.fulfilled_by = f"mealie:{new_id}"
    state.plan_links.append(PlanLink(new_id, day, recipe_id, wish_uids=uids))


def unschedule_planned(
    state: PlanningState,
    ctx: RuleContext,
    *,
    mealplan_id: int,
    recipe_id: str,
    side_ids: list[str],
    uid: str,
    now: datetime,
) -> Outcome:
    """Mealie-Eintrag ohne Tag weiter: festes Gericht bei den geplanten Gerichten, Wünsche bleiben erfüllt."""
    existing = next((e for e in state.window if e.recipe_id == recipe_id), None)
    if existing is not None and existing.origin is Origin.FIXED:
        raise RuleError("already_fixed", dish=ctx.catalog.name_of(recipe_id) or recipe_id)
    uids = _take_links(state, mealplan_id)
    if existing is not None:
        # Ein Wunsch oder eine Idee zum selben Gericht geht im festen Eintrag auf.
        state.window.remove(existing)
    entry = WindowEntry(uid, recipe_id, Origin.FIXED, SlotType.WEEKEND, now)
    entry.fixed_side_ids = list(side_ids)
    for wish in state.wishes:
        if wish.uid in uids:
            wish.fulfilled_by = uid
    done = fulfil(state, recipe_id, now, by=uid)
    entry.wish_uids = uids + [wish.uid for wish in done]
    state.window.append(entry)
    return Outcome(fulfilled=done)


def remove_entry(state: PlanningState, uid: str, today: date, window_days: int) -> None:
    """Eintrag im Fenster streichen; das nächstbeste Gericht rückt beim Planen nach."""
    entry = find_entry(state, uid)
    state.window.remove(entry)
    until = today + timedelta(days=window_days)
    if entry.origin is Origin.FIXED:
        restore(state, entry.wish_uids)
    elif entry.origin is Origin.WISH:
        people = {w.person for w in state.wishes if w.uid in entry.wish_uids}
        state.suppressions += [Suppression(entry.recipe_id, person, until) for person in people]
    else:
        state.suppressions.append(Suppression(entry.recipe_id, None, until))


def reconcile(state: PlanningState, ctx: RuleContext, now: datetime, history_days: int) -> Outcome:
    """Stand mit dem Mealie-Essensplan abgleichen.

    * Ein gemerkter Eintrag fehlt in Mealie: wie Streichen, die Wünsche kommen zurück.
      Liegt er außerhalb des abgerufenen Zeitraums, wird er nur vergessen.
    * Ein Mittagessen ohne Vermerk wurde direkt in Mealie eingetragen: zählt wie Festlegen
      mit Tag. Das gilt ab heute und, falls Home Assistant eine Weile aus war, auch für die
      Tage seit dem letzten Abgleich; so werden dort gekochte Wünsche noch erfüllt.
    * Einträge hinter dem abgerufenen Zeitraum werden nicht angefasst.
    """
    known_ids = {entry.mealplan_id for entry in ctx.plan}
    oldest = ctx.today - timedelta(days=history_days)
    newest = ctx.today + timedelta(days=PLAN_DAYS_AHEAD)
    for link in list(state.plan_links):
        if link.mealplan_id in known_ids or link.day > newest:
            continue
        if link.day >= oldest:
            restore(state, link.wish_uids)
        state.plan_links.remove(link)

    outcome = Outcome()
    linked = {link.mealplan_id for link in state.plan_links}
    since = ctx.today if state.last_synced is None else min(state.last_synced, ctx.today)
    for entry in sorted(ctx.plan, key=lambda e: e.day):
        if (
            entry.entry_type != ENTRY_LUNCH
            or entry.recipe_id is None
            or entry.day < since
            or entry.mealplan_id in linked
        ):
            continue
        result = apply_planned(
            state,
            recipe_id=entry.recipe_id,
            mealplan_id=entry.mealplan_id,
            day=entry.day,
            now=now,
            cooked_today=False,
        )
        outcome.fulfilled += result.fulfilled
    state.last_synced = ctx.today
    return outcome


# --- Fenster planen ------------------------------------------------------------------


def _quick(ctx: RuleContext, recipe_id: str) -> bool:
    dish = ctx.catalog.dishes.get(recipe_id)
    return bool(dish and dish.quick)


def _unavailable(ctx: RuleContext, recipe_id: str) -> bool:
    """Gesperrt, mit Tag geplant oder nicht (mehr) im Katalog."""
    return (
        recipe_id not in ctx.catalog.dishes
        or blocked_until(ctx, recipe_id) is not None
        or recipe_id in planned_after(ctx.plan, ctx.today - timedelta(days=1))
    )


def _suppressed(state: PlanningState, recipe_id: str, person: str | None, today: date) -> bool:
    return any(
        s.recipe_id == recipe_id and s.person == person and s.until >= today
        for s in state.suppressions
    )


def plan_window(
    state: PlanningState,
    ctx: RuleContext,
    *,
    slots: list[Slot],
    now: datetime,
    history_days: int,
    new_uid: Callable[[], str],
    rng: random.Random | None = None,
) -> Outcome:
    """Fenster nach den Spielregeln füllen; bestehende Einträge bleiben, wo es geht."""
    rng = rng or random.Random()
    today = ctx.today
    open_wishes = [w for w in state.wishes if w.status is WishStatus.OPEN]
    cooked = last_cooked(ctx.plan, today)

    # 1. Ungültig gewordene Einträge entfernen, Stimmen anderer Kinder ergänzen.
    kept: list[WindowEntry] = []
    for entry in state.window:
        if entry.origin is Origin.FIXED:
            if entry.recipe_id in ctx.catalog.dishes:
                kept.append(entry)
            else:  # Gericht direkt in Mealie gelöscht
                restore(state, entry.wish_uids)
            continue
        if _unavailable(ctx, entry.recipe_id):
            continue
        if entry.origin is Origin.WISH:
            matching = [w for w in open_wishes if w.recipe_id == entry.recipe_id]
            if not matching:
                continue
            entry.wish_uids = [w.uid for w in matching]
            entry.sides = [SideChoice(w.person, w.side_ids) for w in matching]
        kept.append(entry)

    # 2. Plätze je Art; feste Gerichte zuerst.
    free = Counter(slot.slot_type for slot in slots)

    def take(*order: SlotType) -> SlotType | None:
        for slot_type in order:
            if free[slot_type] > 0:
                free[slot_type] -= 1
                return slot_type
        return None

    result: list[WindowEntry] = []
    for entry in sorted(kept, key=lambda e: e.created):
        if entry.origin is not Origin.FIXED:
            continue
        # Für Erwachsene gelten keine Grenzen: jeder freie Platz, passender zuerst.
        if _quick(ctx, entry.recipe_id):
            order = (SlotType.WEEKDAY, SlotType.WEEKEND)
        else:
            order = (SlotType.WEEKEND, SlotType.WEEKDAY)
        entry.slot_type = take(*order) or entry.slot_type
        result.append(entry)

    # 3. Bestehende Wünsche und Ideen behalten, solange Platz der passenden Art frei ist.
    rank = {Origin.WISH: 0, Origin.IDEA: 1}
    for entry in sorted(
        (e for e in kept if e.origin is not Origin.FIXED),
        key=lambda e: (rank[e.origin], e.created),
    ):
        # Kinderwünsche und Ideen: aufwendige nur am Wochenende. Schnelle behalten
        # ihre bisherige Art, damit das Fenster beim Neuplanen nicht springt.
        if _quick(ctx, entry.recipe_id):
            other = SlotType.WEEKEND if entry.slot_type is SlotType.WEEKDAY else SlotType.WEEKDAY
            order = (entry.slot_type, other)
        else:
            order = (SlotType.WEEKEND,)
        if (slot_type := take(*order)) is not None:
            entry.slot_type = slot_type
            result.append(entry)

    in_window = {e.recipe_id for e in result}
    placed = {uid for e in result for uid in e.wish_uids}
    served: Counter[str] = Counter(
        w.person for w in state.wishes if w.uid in placed and w.status is WishStatus.OPEN
    )
    votes = Counter(w.recipe_id for w in open_wishes)
    outcome = Outcome()

    def candidates(*, quick: bool | None) -> list[Wish]:
        return [
            w
            for w in open_wishes
            if w.uid not in placed
            and w.recipe_id not in in_window
            and not _unavailable(ctx, w.recipe_id)
            and not _suppressed(state, w.recipe_id, w.person, today)
            and (quick is None or _quick(ctx, w.recipe_id) is quick)
        ]

    def place(slot_type: SlotType, pool: list[Wish]) -> bool:
        if not pool:
            return False
        oldest: dict[str, Wish] = {}
        for wish in sorted(pool, key=lambda w: w.created):
            oldest.setdefault(wish.person, wish)
        person = min(
            oldest,
            key=lambda p: (
                served[p],
                state.wait_start.get(p, now),
                -votes[oldest[p].recipe_id],
                cooked.get(oldest[p].recipe_id, date.min),
                rng.random(),
            ),
        )
        recipe_id = oldest[person].recipe_id
        matching = [
            w
            for w in open_wishes
            if w.recipe_id == recipe_id and not _suppressed(state, recipe_id, w.person, today)
        ]
        entry = WindowEntry(
            new_uid(),
            recipe_id,
            Origin.WISH,
            slot_type,
            now,
            wish_uids=[w.uid for w in matching],
            sides=[SideChoice(w.person, w.side_ids) for w in matching],
        )
        result.append(entry)
        outcome.added.append(entry)
        in_window.add(recipe_id)
        placed.update(entry.wish_uids)
        served.update({w.person for w in matching})
        return True

    # 4. Wochenende: zuerst aufwendige Wünsche, dann schnelle. Unter der Woche: nur schnelle.
    while free[SlotType.WEEKEND] > 0 and (
        place(SlotType.WEEKEND, candidates(quick=False))
        or place(SlotType.WEEKEND, candidates(quick=True))
    ):
        free[SlotType.WEEKEND] -= 1
    while free[SlotType.WEEKDAY] > 0 and place(SlotType.WEEKDAY, candidates(quick=True)):
        free[SlotType.WEEKDAY] -= 1

    # 5. Übrige Plätze: Ideen aus den Wünschen der ganzen Familie.
    since = now - timedelta(days=history_days)
    popular = Counter(w.recipe_id for w in state.wishes if w.created >= since)
    ideas = sorted(
        (
            rid
            for rid in popular
            if rid not in in_window
            and not _unavailable(ctx, rid)
            # Gestrichen, egal ob als Idee oder als Kinderwunsch: nicht als Idee zurück.
            and not any(x.recipe_id == rid and x.until >= today for x in state.suppressions)
        ),
        key=lambda rid: (-popular[rid], cooked.get(rid, date.min)),
    )
    for slot_type in (SlotType.WEEKEND, SlotType.WEEKDAY):
        while free[slot_type] > 0:
            rid = next(
                (
                    r
                    for r in ideas
                    if r not in in_window and (slot_type is SlotType.WEEKEND or _quick(ctx, r))
                ),
                None,
            )
            if rid is None:
                break
            entry = WindowEntry(new_uid(), rid, Origin.IDEA, slot_type, now)
            result.append(entry)
            outcome.added.append(entry)
            in_window.add(rid)
            free[slot_type] -= 1

    state.window = result
    return outcome
