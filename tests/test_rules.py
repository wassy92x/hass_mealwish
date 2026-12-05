"""Tests für die Spielregeln der Wünsche (ohne Home Assistant). Alle Daten sind erfunden."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from custom_components.wunschteller.catalog import parse_catalog, parse_mealplan
from custom_components.wunschteller.models import (
    Origin,
    PlanningState,
    SlotType,
    Suppression,
    WindowEntry,
    Wish,
    WishStatus,
)
from custom_components.wunschteller.rules import (
    Limits,
    RuleContext,
    RuleError,
    add_wish,
    clean_up,
    remove_wishes,
    wish_budget,
)

from .conftest import NUDELN, POMMES, REIS, SCHNITZEL, SUPPE, default_recipes, plan_item, recipe

TODAY = date(2026, 12, 5)
NOW = datetime(2026, 12, 5, 12, 0).astimezone()
KID = "person.kind_eins"
OTHER = "person.kind_zwei"
QUICK = [f"q{i}000000-0000-0000-0000-000000000000" for i in range(9)]
ELABORATE = [f"e{i}000000-0000-0000-0000-000000000000" for i in range(3)]
LIMITS = Limits(max_wishes=7, max_elaborate=2, block_days=14, history_days=180)


def _ctx(plan: list | None = None) -> RuleContext:
    recipes = default_recipes()
    recipes += [recipe(rid, f"Schnell {i}", tags=["Schnell"]) for i, rid in enumerate(QUICK)]
    recipes += [recipe(rid, f"Aufwendig {i}") for i, rid in enumerate(ELABORATE)]
    catalog = parse_catalog(
        {"recipes": {"items": recipes}},
        tag_quick="Schnell",
        tag_side="Beilage",
        tag_side_prefix="Beilage: ",
        limit=500,
    )
    return RuleContext(
        catalog=catalog,
        plan=parse_mealplan({"mealplan": plan or []}),
        today=TODAY,
        limits=LIMITS,
    )


def _wish(
    state: PlanningState,
    recipe_id: str,
    *,
    person: str = KID,
    side_id: str | None = None,
    replaces: str | None = None,
    ctx: RuleContext | None = None,
    uid: str | None = None,
    day: date | None = None,
) -> Wish:
    return add_wish(
        state,
        ctx or _ctx(),
        person=person,
        recipe_id=recipe_id,
        side_id=side_id,
        uid=uid or f"w{len(state.wishes)}-{recipe_id[:4]}-{person[-4:]}",
        now=NOW,
        replaces=replaces,
        day=day,
    )


def _rule(key: str):
    return pytest.raises(RuleError, match=f"^{key}$")


def test_wish_with_side_starts_waiting() -> None:
    """Ein Wunsch wird eingetragen; die Wartezeit beginnt mit dem ersten Wunsch."""
    state = PlanningState()
    wish = _wish(state, SCHNITZEL, side_id=POMMES)
    assert (wish.person, wish.recipe_id, wish.side_id) == (KID, SCHNITZEL, POMMES)
    assert state.wait_start == {KID: NOW}


def test_eighth_wish_rejected() -> None:
    """Mehr als 7 offene Wünsche gehen nicht."""
    state = PlanningState()
    for rid in QUICK[:7]:
        _wish(state, rid)
    with _rule("too_many_wishes") as err:
        _wish(state, QUICK[7])
    assert err.value.placeholders == {"max": "7"}
    assert len(state.wishes) == 7


def test_third_elaborate_rejected() -> None:
    """Höchstens 2 aufwendige Wünsche; schnelle gehen trotzdem."""
    state = PlanningState()
    _wish(state, ELABORATE[0])
    _wish(state, ELABORATE[1])
    with _rule("too_many_elaborate"):
        _wish(state, ELABORATE[2])
    _wish(state, NUDELN)


def test_too_many_quick_rejected() -> None:
    """Höchstens so viele einfache Wünsche wie eingestellt; aufwendige gehen trotzdem."""
    ctx = _ctx()
    ctx = RuleContext(
        catalog=ctx.catalog,
        plan=ctx.plan,
        today=ctx.today,
        limits=Limits(max_wishes=7, max_elaborate=2, block_days=14, history_days=180, max_quick=2),
    )
    state = PlanningState()
    _wish(state, QUICK[0], ctx=ctx)
    _wish(state, QUICK[1], ctx=ctx)
    with _rule("too_many_quick") as err:
        _wish(state, QUICK[2], ctx=ctx)
    assert err.value.placeholders["max"] == "2"
    _wish(state, ELABORATE[0], ctx=ctx)
    budget = wish_budget(state, ctx.catalog, ctx.limits, KID)
    assert (budget.open, budget.free, budget.quick_free, budget.elaborate_free) == (3, 4, 0, 1)


def test_budget_capped_by_total() -> None:
    """Freie einfache und aufwendige Wünsche sind nie mehr als die freien insgesamt."""
    ctx = _ctx()
    state = PlanningState()
    for rid in QUICK[:6]:
        _wish(state, rid, ctx=ctx)
    budget = wish_budget(state, ctx.catalog, ctx.limits, KID)
    assert (budget.free, budget.quick_free, budget.elaborate_free) == (1, 1, 1)


def test_cooked_five_days_ago_blocked() -> None:
    """Vor 5 Tagen gekocht: gesperrt bis 14 Tage danach."""
    ctx = _ctx([plan_item(1, TODAY - timedelta(days=5), "lunch", NUDELN, "Nudeln")])
    with _rule("recently_cooked") as err:
        _wish(PlanningState(), NUDELN, ctx=ctx)
    assert err.value.placeholders["until"] == (TODAY + timedelta(days=9)).isoformat()


def test_cooked_long_ago_allowed() -> None:
    """Nach Ablauf der Sperre darf wieder gewünscht werden."""
    ctx = _ctx([plan_item(1, TODAY - timedelta(days=14), "lunch", NUDELN, "Nudeln")])
    _wish(PlanningState(), NUDELN, ctx=ctx)


def test_planned_in_mealie_blocked() -> None:
    """Fest mit Tag geplante Gerichte stehen nicht zur Auswahl."""
    ctx = _ctx([plan_item(1, TODAY + timedelta(days=3), "lunch", SUPPE, "Suppe")])
    with _rule("already_planned"):
        _wish(PlanningState(), SUPPE, ctx=ctx)


def test_fixed_in_window_blocked() -> None:
    """Fest ohne Tag geplante Gerichte stehen auch nicht zur Auswahl."""
    state = PlanningState(window=[WindowEntry("f1", SUPPE, Origin.FIXED, SlotType.WEEKEND, NOW)])
    with _rule("already_fixed"):
        _wish(state, SUPPE)


def test_duplicate_only_per_kid() -> None:
    """Ein Kind kann ein Gericht nur einmal wünschen, ein anderes Kind trotzdem."""
    state = PlanningState()
    _wish(state, SCHNITZEL, side_id=POMMES)
    with _rule("already_wished"):
        _wish(state, SCHNITZEL, side_id=REIS)
    _wish(state, SCHNITZEL, person=OTHER, side_id=REIS)


def test_side_must_match() -> None:
    """Nur passende Beilagen; Beilagen selbst sind kein Wunsch."""
    with _rule("invalid_side"):
        _wish(PlanningState(), NUDELN, side_id=POMMES)
    with _rule("unknown_dish"):
        _wish(PlanningState(), POMMES)
    with _rule("unknown_dish"):
        _wish(PlanningState(), "gibt-es-nicht")


def test_replace_at_limit_keeps_waiting_time() -> None:
    """Ersetzen geht auch mit 7 Wünschen; die Wartezeit bleibt."""
    state = PlanningState(wait_start={KID: NOW - timedelta(days=9)})
    for rid in QUICK[:7]:
        _wish(state, rid)
    old = state.wishes[0].uid
    _wish(state, QUICK[8], replaces=old)
    assert old not in {w.uid for w in state.wishes}
    assert len(state.wishes) == 7
    assert state.wait_start[KID] == NOW - timedelta(days=9)


def test_replace_same_dish_other_side() -> None:
    """Beim Ersetzen zählt der ersetzte Wunsch nicht als doppelt."""
    state = PlanningState()
    old = _wish(state, SCHNITZEL, side_id=POMMES)
    new = _wish(state, SCHNITZEL, side_id=REIS, replaces=old.uid)
    assert [w.uid for w in state.wishes] == [new.uid]


def test_replace_rules() -> None:
    """Gesperrte, fremde und unbekannte Wünsche lassen sich nicht ersetzen."""
    state = PlanningState()
    mine = _wish(state, NUDELN)
    theirs = _wish(state, SUPPE, person=OTHER)
    state.window.append(
        WindowEntry("e1", NUDELN, Origin.WISH, SlotType.WEEKDAY, NOW, wish_uids=[mine.uid])
    )
    with _rule("wish_locked"):
        _wish(state, QUICK[0], replaces=mine.uid)
    with _rule("not_own_wish"):
        _wish(state, QUICK[0], replaces=theirs.uid)
    with _rule("wish_not_found"):
        _wish(state, QUICK[0], replaces="gibt-es-nicht")


def test_remove_rules() -> None:
    """Zurücknehmen: nur offene Wünsche außerhalb des Fensters, alle oder keiner."""
    state = PlanningState()
    a = _wish(state, NUDELN)
    b = _wish(state, QUICK[0])
    done = _wish(state, QUICK[1])
    done.status = WishStatus.FULFILLED
    state.window.append(
        WindowEntry("e1", QUICK[0], Origin.WISH, SlotType.WEEKDAY, NOW, wish_uids=[b.uid])
    )
    with _rule("wish_locked"):
        remove_wishes(state, [a.uid, b.uid], person=KID)
    assert a in state.wishes  # nichts geändert
    with _rule("wish_fulfilled"):
        remove_wishes(state, [done.uid], person=KID)
    with _rule("not_own_wish"):
        remove_wishes(state, [a.uid], person=OTHER)
    remove_wishes(state, [a.uid], person=KID)
    assert a not in state.wishes


def test_clean_up() -> None:
    """Alte erfüllte Wünsche und abgelaufene Streichungen verschwinden, offene bleiben."""
    old = NOW - timedelta(days=200)
    state = PlanningState(
        wishes=[
            Wish("open", KID, NUDELN, None, old),
            Wish("old", KID, SUPPE, None, old, WishStatus.FULFILLED, fulfilled_at=old),
            Wish("new", KID, SCHNITZEL, None, old, WishStatus.FULFILLED, fulfilled_at=NOW),
        ],
        suppressions=[
            Suppression(NUDELN, KID, TODAY - timedelta(days=1)),
            Suppression(SUPPE, None, TODAY),
        ],
    )
    assert clean_up(state, NOW, 180)
    assert [w.uid for w in state.wishes] == ["open", "new"]
    assert [s.recipe_id for s in state.suppressions] == [SUPPE]
    assert not clean_up(state, NOW, 180)


def test_wish_day_one_per_kid_and_day() -> None:
    """Pro Kind ein Wunsch je Tag; andere Kinder dürfen denselben Tag wählen."""
    state = PlanningState()
    day = TODAY + timedelta(days=3)
    first = _wish(state, QUICK[0], day=day)
    assert first.day == day
    with _rule("wish_day_taken") as err:
        _wish(state, QUICK[1], day=day)
    assert err.value.placeholders == {"day": day.isoformat(), "dish": "Schnell 0"}
    assert _wish(state, QUICK[1], person=OTHER, day=day).day == day
    assert _wish(state, QUICK[2], day=day + timedelta(days=1)).day == day + timedelta(days=1)
    # Wer seinen Wunsch für den Tag ersetzt, darf den Tag behalten.
    replaced = _wish(state, QUICK[3], day=day, replaces=first.uid)
    assert replaced.day == day
    assert first not in state.wishes


def test_wish_day_within_window() -> None:
    """Der Wunschtag liegt zwischen heute und dem letzten Tag des Fensters."""
    state = PlanningState()
    assert _wish(state, QUICK[0], day=TODAY).day == TODAY
    assert _wish(state, QUICK[1], day=TODAY + timedelta(days=6)).day == TODAY + timedelta(days=6)
    for bad in (TODAY - timedelta(days=1), TODAY + timedelta(days=7)):
        with _rule("invalid_wish_day") as err:
            _wish(state, QUICK[2], day=bad)
        assert err.value.placeholders == {
            "first": TODAY.isoformat(),
            "last": (TODAY + timedelta(days=6)).isoformat(),
        }


def test_past_wish_day_is_dropped() -> None:
    """Nachts verliert ein vergangener Wunschtag seinen Hinweis; der Wunsch bleibt offen."""
    state = PlanningState()
    wish = _wish(state, QUICK[0], day=TODAY + timedelta(days=1))
    assert not clean_up(state, NOW + timedelta(days=1), 180)
    assert clean_up(state, NOW + timedelta(days=2), 180)
    assert wish.day is None
    assert wish.status is WishStatus.OPEN
    assert Wish.from_dict(wish.to_dict()) == wish
