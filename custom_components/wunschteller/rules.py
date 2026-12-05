"""Spielregeln für Wünsche, ohne Bezug zu Home Assistant.

Alle Funktionen arbeiten auf einem Entwurf des Zustands (siehe PlanningStore.async_update)
und werfen RuleError, bevor sie etwas ändern. Damit bleibt bei einem Verstoß alles, wie es war.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .catalog import Catalog, PlanEntry, last_cooked, planned_after
from .models import Origin, PlanningState, Wish, WishStatus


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
    # Ein Wunschtag liegt zwischen heute und dem letzten Tag des Fensters.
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


def locked_wish_uids(state: PlanningState) -> set[str]:
    """Wünsche, die gerade im Fenster stehen und deshalb gesperrt sind."""
    return {uid for entry in state.window if entry.origin is Origin.WISH for uid in entry.wish_uids}


def blocked_until(ctx: RuleContext, recipe_id: str) -> date | None:
    """Letzter Tag der Sperre nach dem Kochen, oder None, wenn nicht gesperrt."""
    cooked = last_cooked(ctx.plan, ctx.today).get(recipe_id)
    if cooked is None:
        return None
    until = cooked + timedelta(days=ctx.limits.block_days)
    return until if until > ctx.today else None


def _open_wishes(state: PlanningState, person: str) -> list[Wish]:
    return [w for w in state.wishes if w.person == person and w.status is WishStatus.OPEN]


def _find(state: PlanningState, uid: str) -> Wish:
    for wish in state.wishes:
        if wish.uid == uid:
            return wish
    raise RuleError("wish_not_found")


@dataclass(frozen=True, slots=True)
class WishBudget:
    """Wie viele Wünsche ein Kind noch frei hat."""

    open: int
    free: int
    quick_free: int
    elaborate_free: int


def wish_budget(state: PlanningState, catalog: Catalog, limits: Limits, person: str) -> WishBudget:
    """Freie Wünsche insgesamt und je Art; die Arten sind durch „insgesamt“ gedeckelt."""
    own = _open_wishes(state, person)
    quick = sum(1 for w in own if (d := catalog.dishes.get(w.recipe_id)) is not None and d.quick)
    elaborate = sum(
        1 for w in own if (d := catalog.dishes.get(w.recipe_id)) is not None and not d.quick
    )
    free = max(limits.max_wishes - len(own), 0)
    max_quick = limits.max_wishes if limits.max_quick is None else limits.max_quick
    return WishBudget(
        open=len(own),
        free=free,
        quick_free=min(max(max_quick - quick, 0), free),
        elaborate_free=min(max(limits.max_elaborate - elaborate, 0), free),
    )


def check_removable(state: PlanningState, uid: str, *, person: str | None = None) -> Wish:
    """Darf dieser Wunsch zurückgenommen (oder ersetzt) werden?

    person: wenn gesetzt, muss der Wunsch diesem Kind gehören.
    """
    wish = _find(state, uid)
    if person is not None and wish.person != person:
        raise RuleError("not_own_wish")
    if wish.status is not WishStatus.OPEN:
        raise RuleError("wish_fulfilled")
    if wish.uid in locked_wish_uids(state):
        raise RuleError("wish_locked")
    return wish


def add_wish(
    state: PlanningState,
    ctx: RuleContext,
    *,
    person: str,
    recipe_id: str,
    side_id: str | None,
    uid: str,
    now: datetime,
    replaces: str | None = None,
    day: date | None = None,
) -> Wish:
    """Wunsch prüfen und eintragen; optional einen offenen Wunsch dabei ersetzen.

    day ist der Wunschtag. Jedes Kind kann einen Tag mit höchstens einem Wunsch belegen;
    andere Kinder dürfen denselben Tag wählen.
    """
    replaced = check_removable(state, replaces, person=person) if replaces else None

    dish = ctx.catalog.dishes.get(recipe_id)
    if dish is None:
        raise RuleError("unknown_dish")
    if side_id is not None and side_id not in dish.side_ids:
        raise RuleError("invalid_side", dish=dish.name)

    others = [w for w in _open_wishes(state, person) if replaced is None or w.uid != replaced.uid]
    if any(w.recipe_id == recipe_id for w in others):
        raise RuleError("already_wished", dish=dish.name)
    if len(others) >= ctx.limits.max_wishes:
        raise RuleError("too_many_wishes", max=str(ctx.limits.max_wishes))
    if dish.quick and ctx.limits.max_quick is not None:
        quick = sum(
            1
            for w in others
            if (other := ctx.catalog.dishes.get(w.recipe_id)) is not None and other.quick
        )
        if quick >= ctx.limits.max_quick:
            raise RuleError("too_many_quick", max=str(ctx.limits.max_quick))
    if not dish.quick:
        elaborate = sum(
            1
            for w in others
            if (other := ctx.catalog.dishes.get(w.recipe_id)) is not None and not other.quick
        )
        if elaborate >= ctx.limits.max_elaborate:
            raise RuleError("too_many_elaborate", max=str(ctx.limits.max_elaborate))
    if day is not None:
        last = ctx.today + timedelta(days=ctx.limits.window_days - 1)
        if not ctx.today <= day <= last:
            raise RuleError("invalid_wish_day", first=ctx.today.isoformat(), last=last.isoformat())
        if taken := next((w for w in others if w.day == day), None):
            name = ctx.catalog.name_of(taken.recipe_id) or taken.recipe_id
            raise RuleError("wish_day_taken", day=day.isoformat(), dish=name)

    if until := blocked_until(ctx, recipe_id):
        raise RuleError("recently_cooked", dish=dish.name, until=until.isoformat())
    if planned := planned_after(ctx.plan, ctx.today).get(recipe_id):
        raise RuleError("already_planned", dish=dish.name, day=planned.isoformat())
    if any(e.origin is Origin.FIXED and e.recipe_id == recipe_id for e in state.window):
        raise RuleError("already_fixed", dish=dish.name)

    if replaced is not None:
        state.wishes.remove(replaced)
    wish = Wish(uid=uid, person=person, recipe_id=recipe_id, side_id=side_id, created=now, day=day)
    state.wishes.append(wish)
    # Die Wartezeit beginnt mit dem ersten Wunsch und bleibt beim Zurücknehmen erhalten.
    state.wait_start.setdefault(person, now)
    return wish


def remove_wishes(state: PlanningState, uids: Iterable[str], *, person: str | None) -> None:
    """Offene Wünsche zurücknehmen; alle oder keiner."""
    wishes = [check_removable(state, uid, person=person) for uid in uids]
    for wish in wishes:
        state.wishes.remove(wish)


def clean_up(state: PlanningState, now: datetime, history_days: int) -> bool:
    """Alte erfüllte Wünsche und abgelaufene Streichungen entfernen; True, wenn sich etwas tat."""
    limit = now - timedelta(days=history_days)
    keep = [
        w
        for w in state.wishes
        if w.status is WishStatus.OPEN or (w.fulfilled_at or w.created) >= limit
    ]
    removed = {w.uid for w in state.wishes} - {w.uid for w in keep}
    suppressions = [s for s in state.suppressions if s.until >= now.date()]
    changed = bool(removed) or len(suppressions) != len(state.suppressions)
    # Ein vergangener Wunschtag ist als Hinweis wertlos; der Wunsch selbst bleibt.
    for wish in keep:
        if wish.status is WishStatus.OPEN and wish.day is not None and wish.day < now.date():
            wish.day = None
            changed = True
    state.wishes = keep
    state.suppressions = suppressions
    for link in state.plan_links:
        link.wish_uids = [uid for uid in link.wish_uids if uid not in removed]
    return changed
