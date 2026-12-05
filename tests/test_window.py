"""Tests für Fenster-Planung, Festlegen, Streichen und Abgleich (ohne HA). Daten erfunden.

Heute ist Samstag, der 5.12.2026: Sa und So sind Wochenende, Mo bis Fr Wochentage.
"""

from __future__ import annotations

import itertools
import random
from datetime import date, datetime, timedelta

from custom_components.wunschteller.catalog import parse_catalog, parse_mealplan
from custom_components.wunschteller.models import (
    Origin,
    PlanningState,
    SlotType,
    WindowEntry,
    Wish,
    WishStatus,
)
from custom_components.wunschteller.rules import Limits, RuleContext
from custom_components.wunschteller.window import (
    apply_planned,
    fix_without_day,
    free_slots,
    plan_window,
    reconcile,
    remove_entry,
    strike_planned,
)

from .conftest import NUDELN, POMMES, SCHNITZEL, SUPPE, default_recipes, plan_item, recipe

TODAY = date(2026, 12, 5)
NOW = datetime(2026, 12, 5, 12, 0).astimezone()
A = "person.kind_eins"
B = "person.kind_zwei"
QUICK = [f"q{i}000000-0000-0000-0000-000000000000" for i in range(6)]
ELABORATE = [f"e{i}000000-0000-0000-0000-000000000000" for i in range(3)]
LIMITS = Limits(max_wishes=7, max_elaborate=2, block_days=14, history_days=180)


def _ctx(plan: list | None = None, *, without: set[str] = frozenset()) -> RuleContext:
    recipes = default_recipes()
    recipes += [recipe(rid, f"Schnell {i}", tags=["Schnell"]) for i, rid in enumerate(QUICK)]
    recipes += [recipe(rid, f"Aufwendig {i}") for i, rid in enumerate(ELABORATE)]
    recipes = [r for r in recipes if r["recipe_id"] not in without]
    catalog = parse_catalog(
        {"recipes": {"items": recipes}},
        tag_quick="Schnell",
        tag_side="Beilage",
        tag_side_prefix="Beilage: ",
        limit=500,
    )
    return RuleContext(catalog, parse_mealplan({"mealplan": plan or []}), TODAY, LIMITS)


def _wish(
    uid: str, person: str, recipe_id: str, days_ago: int = 1, side: str | None = None
) -> Wish:
    return Wish(uid, person, recipe_id, side, NOW - timedelta(days=days_ago, minutes=len(uid)))


def _plan(state: PlanningState, ctx: RuleContext, absent: set[date] = frozenset()):
    counter = itertools.count()
    return plan_window(
        state,
        ctx,
        slots=free_slots(ctx, 7, set(absent)),
        now=NOW,
        history_days=180,
        new_uid=lambda: f"n{next(counter)}",
        rng=random.Random(1),
    )


def _people(state: PlanningState, entry: WindowEntry) -> set[str]:
    return {w.person for w in state.wishes if w.uid in entry.wish_uids}


def test_free_slots() -> None:
    """7 Tage ab heute ohne Abwesenheit und ohne Tage mit festem Gericht."""
    ctx = _ctx([plan_item(1, TODAY + timedelta(days=2), "lunch", SUPPE, "Suppe")])
    slots = free_slots(ctx, 7, {TODAY + timedelta(days=3)})
    assert [s.day.day for s in slots] == [5, 6, 9, 10, 11]
    assert [s.slot_type for s in slots[:3]] == [
        SlotType.WEEKEND,
        SlotType.WEEKEND,
        SlotType.WEEKDAY,
    ]


def test_round_robin_by_waiting_time() -> None:
    """Das Kind mit der längsten Wartezeit zuerst, danach abwechselnd."""
    state = PlanningState(
        wishes=[_wish(f"a{i}", A, QUICK[i]) for i in range(3)]
        + [_wish(f"b{i}", B, QUICK[3 + i]) for i in range(2)],
        wait_start={A: NOW - timedelta(days=9), B: NOW - timedelta(days=3)},
    )
    outcome = _plan(state, _ctx())
    order = [next(iter(_people(state, e))) for e in state.window]
    assert order == [A, B, A, B, A]
    assert [e.recipe_id for e in state.window][:2] == [QUICK[0], QUICK[3]]  # älteste Wünsche
    assert len(outcome.added) == 5


def test_elaborate_only_on_weekend() -> None:
    """Aufwendige Kinderwünsche nur am Wochenende, dort aber zuerst."""
    state = PlanningState(
        wishes=[_wish(f"e{i}", A, ELABORATE[i]) for i in range(3)] + [_wish("q", B, QUICK[0], 5)],
        wait_start={A: NOW - timedelta(days=1), B: NOW - timedelta(days=9)},
    )
    _plan(state, _ctx())
    weekend = [e.recipe_id for e in state.window if e.slot_type is SlotType.WEEKEND]
    weekday = [e.recipe_id for e in state.window if e.slot_type is SlotType.WEEKDAY]
    assert weekend == [ELABORATE[0], ELABORATE[1]]
    assert weekday == [QUICK[0]]


def test_shared_wish_counts_for_both() -> None:
    """Wünschen sich zwei Kinder dasselbe Gericht, steht es einmal mit beiden Beilagen drin."""
    state = PlanningState(
        wishes=[_wish("a", A, SCHNITZEL, side=POMMES), _wish("b", B, SCHNITZEL, side=None)],
        wait_start={A: NOW, B: NOW},
    )
    _plan(state, _ctx())
    (entry,) = state.window
    assert set(entry.wish_uids) == {"a", "b"}
    assert {(s.person, tuple(s.side_ids)) for s in entry.sides} == {(A, (POMMES,)), (B, ())}


def test_fixed_days_and_entries_take_slots() -> None:
    """Feste Gerichte mit Tag in Mealie und feste ohne Tag belegen Plätze zuerst."""
    plan = [
        plan_item(i, TODAY + timedelta(days=2 + i), "lunch", None, "Auswärts") for i in range(5)
    ]
    state = PlanningState(
        wishes=[_wish("a", A, QUICK[0]), _wish("b", B, QUICK[1])],
        window=[WindowEntry("f", SUPPE, Origin.FIXED, SlotType.WEEKEND, NOW)],
        wait_start={A: NOW, B: NOW - timedelta(days=1)},
    )
    _plan(state, _ctx(plan))
    assert [e.origin for e in state.window] == [Origin.FIXED, Origin.WISH]
    assert _people(state, state.window[1]) == {B}


def test_ideas_fill_free_slots() -> None:
    """Freie Plätze bekommen das beliebteste Gericht als Idee, aber nichts Gesperrtes."""
    done = dict(status=WishStatus.FULFILLED, fulfilled_at=NOW - timedelta(days=30))
    state = PlanningState(
        wishes=[
            Wish("x1", A, SCHNITZEL, None, NOW - timedelta(days=40), **done),
            Wish("x2", B, SCHNITZEL, None, NOW - timedelta(days=40), **done),
            Wish("x3", A, NUDELN, None, NOW - timedelta(days=40), **done),
        ]
    )
    ctx = _ctx([plan_item(1, TODAY - timedelta(days=2), "lunch", NUDELN, "Nudeln")])
    _plan(state, ctx)
    assert [(e.origin, e.recipe_id, e.slot_type) for e in state.window] == [
        (Origin.IDEA, SCHNITZEL, SlotType.WEEKEND)
    ]


def test_struck_wish_stays_open_but_out() -> None:
    """Ein gestrichener Kinderwunsch bleibt offen, kommt aber 7 Tage nicht wieder hinein."""
    state = PlanningState(wishes=[_wish("a", A, QUICK[0])], wait_start={A: NOW})
    ctx = _ctx()
    _plan(state, ctx)
    remove_entry(state, state.window[0].uid, TODAY, 7)
    outcome = _plan(state, ctx)
    assert state.window == [] and outcome.added == []
    assert state.wishes[0].status is WishStatus.OPEN
    later = RuleContext(ctx.catalog, ctx.plan, TODAY + timedelta(days=8), LIMITS)
    _plan(state, later)
    assert [e.recipe_id for e in state.window] == [QUICK[0]]


def test_fix_without_day_and_strike() -> None:
    """Festlegen ohne Tag erfüllt den Wunsch; Streichen gibt ihn mit alter Wartezeit zurück."""
    waited = NOW - timedelta(days=9)
    state = PlanningState(wishes=[_wish("a", A, SCHNITZEL, side=POMMES)], wait_start={A: waited})
    ctx = _ctx()
    _plan(state, ctx)
    outcome = fix_without_day(state, ctx, recipe_id=SCHNITZEL, side_ids=[POMMES], uid="f", now=NOW)
    (entry,) = state.window
    assert entry.origin is Origin.FIXED and entry.fixed_side_ids == [POMMES]
    assert [w.uid for w in outcome.fulfilled] == ["a"]
    assert state.wait_start[A] == NOW

    remove_entry(state, entry.uid, TODAY, 7)
    assert state.wishes[0].status is WishStatus.OPEN
    assert state.wait_start[A] == waited


def test_planned_with_day_and_strike() -> None:
    """Fest mit Tag: Wunsch erfüllt und vermerkt; Streichen in Mealie gibt ihn zurück."""
    waited = NOW - timedelta(days=4)
    state = PlanningState(wishes=[_wish("a", A, SUPPE)], wait_start={A: waited})
    _plan(state, _ctx())
    outcome = apply_planned(
        state, recipe_id=SUPPE, mealplan_id=42, day=TODAY, now=NOW, cooked_today=True
    )
    assert state.window == [] and outcome.cooked == [SUPPE]
    assert state.plan_links[0].wish_uids == ["a"]
    strike_planned(state, 42)
    assert state.wishes[0].status is WishStatus.OPEN
    assert state.wait_start[A] == waited and state.plan_links == []


def test_reconcile_with_mealie() -> None:
    """Direkt in Mealie gelöscht: Wunsch zurück. Direkt in Mealie eingetragen: erfüllt."""
    state = PlanningState(wishes=[_wish("a", A, SUPPE), _wish("b", B, QUICK[0])])
    apply_planned(state, recipe_id=SUPPE, mealplan_id=42, day=TODAY, now=NOW, cooked_today=False)
    _plan(state, _ctx([plan_item(42, TODAY, "lunch", SUPPE, "Suppe")]))
    assert [e.recipe_id for e in state.window] == [QUICK[0]]

    ctx = _ctx([plan_item(77, TODAY + timedelta(days=1), "lunch", QUICK[0], "Schnell 0")])
    outcome = reconcile(state, ctx, NOW, 180)
    assert state.wishes[0].status is WishStatus.OPEN  # Mealie-Eintrag 42 fehlt
    assert [w.uid for w in outcome.fulfilled] == ["b"]
    assert state.window == []
    assert [link.mealplan_id for link in state.plan_links] == [77]


def test_dish_deleted_in_mealie() -> None:
    """Fehlt ein Gericht im Katalog, verschwindet es aus dem Fenster; Wünsche kommen zurück."""
    state = PlanningState(wishes=[_wish("a", A, SUPPE), _wish("b", B, QUICK[0])])
    ctx = _ctx()
    fix_without_day(state, ctx, recipe_id=SUPPE, side_ids=[], uid="f", now=NOW)
    _plan(state, ctx)
    _plan(state, _ctx(without={SUPPE, QUICK[0]}))
    assert state.window == []
    assert state.wishes[0].status is WishStatus.OPEN


def test_replanning_is_stable() -> None:
    """Ein zweites Planen ändert nichts und meldet nichts Neues."""
    state = PlanningState(
        wishes=[_wish(f"a{i}", A, QUICK[i]) for i in range(3)], wait_start={A: NOW}
    )
    ctx = _ctx()
    _plan(state, ctx)
    before = [e.to_dict() for e in state.window]
    assert _plan(state, ctx).added == []
    assert [e.to_dict() for e in state.window] == before


def test_absence_reduces_slots() -> None:
    """Tage im Abwesenheitszeitraum zählen nicht als Plätze."""
    state = PlanningState(wishes=[_wish(f"a{i}", A, QUICK[i]) for i in range(6)])
    _plan(state, _ctx(), absent={TODAY + timedelta(days=i) for i in range(1, 6)})
    assert len(state.window) == 2
