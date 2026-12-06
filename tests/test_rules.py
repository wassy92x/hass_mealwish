"""Tests für die Spielregeln der Wünsche (ohne Home Assistant). Alle Daten sind erfunden."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from custom_components.mealwish.catalog import parse_catalog, parse_mealplan
from custom_components.mealwish.models import PlannedMeal, PlanningState, Wish
from custom_components.mealwish.rules import (
    Limits,
    RuleContext,
    RuleError,
    add_wish,
    clean_up,
    is_open,
    open_wishes,
    planned_load,
    recent_fulfilment,
    remove_wishes,
    scheduled_on,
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


def _ctx(plan: list | None = None, limits: Limits = LIMITS) -> RuleContext:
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
        limits=limits,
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
        side_ids=[side_id] if side_id else [],
        uid=uid or f"w{len(state.wishes)}-{recipe_id[:4]}-{person[-4:]}",
        now=NOW,
        replaces=replaces,
        day=day,
    )


def _rule(key: str):
    return pytest.raises(RuleError, match=f"^{key}$")


def test_wish_with_side() -> None:
    """Ein Wunsch wird mit Beilage eingetragen und ist offen."""
    state = PlanningState()
    wish = _wish(state, SCHNITZEL, side_id=POMMES)
    assert (wish.person, wish.recipe_id, wish.side_ids) == (KID, SCHNITZEL, [POMMES])
    assert open_wishes(state, _ctx(), KID) == [wish]


def test_eighth_wish_rejected() -> None:
    """Mehr als 7 offene Wünsche gehen nicht."""
    state = PlanningState()
    for rid in QUICK[:7]:
        _wish(state, rid)
    with _rule("too_many_wishes") as err:
        _wish(state, QUICK[7])
    assert err.value.placeholders == {"max": "7"}
    assert len(state.wishes) == 7


def test_fulfilled_wishes_free_the_limit() -> None:
    """Erfüllte Wünsche zählen nicht mehr; dann darf wieder gewünscht werden."""
    state = PlanningState()
    for rid in QUICK[:7]:
        _wish(state, rid)
    # Erst nach den nächsten 7 Tagen geplant: senkt die freien Wünsche nicht.
    ctx = _ctx([plan_item(1, TODAY + timedelta(days=7), "lunch", QUICK[0], "Schnell 0")])
    assert wish_budget(state, ctx, KID).free == 1
    _wish(state, QUICK[7], ctx=ctx)


def test_planned_by_adults_lowers_budget_of_all_kids() -> None:
    """Geplantes in den nächsten max_wishes Tagen und ohne Tag zählt bei jedem Kind mit."""
    plan = [
        plan_item(1, TODAY, "lunch", NUDELN, "Nudeln"),  # einfach, heute
        plan_item(2, TODAY + timedelta(days=6), "lunch", SUPPE, "Suppe"),  # aufwendig, letzter Tag
        plan_item(3, TODAY + timedelta(days=7), "lunch", QUICK[0], "Schnell 0"),  # zu spät
        plan_item(4, TODAY - timedelta(days=1), "lunch", QUICK[1], "Schnell 1"),  # vorbei
        plan_item(5, TODAY + timedelta(days=2), "side", POMMES, "Pommes"),  # Beilage
        plan_item(6, TODAY + timedelta(days=3), "lunch", None, "Grillen"),  # ohne Rezept: einfach
    ]
    state = PlanningState(planned=[PlannedMeal("p1", ELABORATE[0], NOW)])
    ctx = _ctx(plan)
    load = planned_load(state, ctx)
    # „Grillen“ ohne Rezept zählt als einfach.
    assert (load.total, load.quick, load.elaborate) == (4, 2, 2)
    _wish(state, QUICK[2], ctx=ctx)
    for person, own in ((KID, 1), (OTHER, 0)):
        budget = wish_budget(state, ctx, person)
        assert (budget.open, budget.free, budget.elaborate_free) == (own, 3 - own, 0)
    with _rule("too_many_elaborate"):
        _wish(state, ELABORATE[1], person=OTHER, ctx=ctx)
    _wish(state, QUICK[3], person=OTHER, ctx=ctx)


def test_entry_without_recipe_counts_as_easy() -> None:
    """Ein Mittagessen ohne Rezept senkt die einfachen Wünsche und die Gesamtzahl."""
    limits = Limits(max_wishes=7, max_elaborate=2, block_days=14, history_days=180, max_quick=2)
    ctx = _ctx([plan_item(1, TODAY + timedelta(days=1), "lunch", None, "Grillen")], limits)
    state = PlanningState()
    budget = wish_budget(state, ctx, KID)
    assert (budget.free, budget.quick_free, budget.elaborate_free) == (6, 1, 2)
    _wish(state, QUICK[0], ctx=ctx)
    with _rule("too_many_quick"):
        _wish(state, QUICK[1], ctx=ctx)


def test_budget_never_below_zero() -> None:
    """Mehr geplant als erlaubt: 0 frei, nicht weniger; Wünschen geht dann nicht."""
    plan = [plan_item(i, TODAY + timedelta(days=i), "lunch", QUICK[i], "x") for i in range(7)]
    state = PlanningState(planned=[PlannedMeal("p1", ELABORATE[0], NOW)])
    _wish(state, SUPPE)  # vor der Planung gewünscht
    ctx = _ctx(plan)
    budget = wish_budget(state, ctx, KID)
    assert (budget.free, budget.quick_free, budget.elaborate_free) == (0, 0, 0)
    with _rule("too_many_wishes"):
        _wish(state, QUICK[8], person=OTHER, ctx=ctx)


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
    ctx = _ctx(
        limits=Limits(max_wishes=7, max_elaborate=2, block_days=14, history_days=180, max_quick=2)
    )
    state = PlanningState()
    _wish(state, QUICK[0], ctx=ctx)
    _wish(state, QUICK[1], ctx=ctx)
    with _rule("too_many_quick") as err:
        _wish(state, QUICK[2], ctx=ctx)
    assert err.value.placeholders["max"] == "2"
    _wish(state, ELABORATE[0], ctx=ctx)
    budget = wish_budget(state, ctx, KID)
    assert (budget.open, budget.free, budget.quick_free, budget.elaborate_free) == (3, 4, 0, 1)


def test_budget_capped_by_total() -> None:
    """Freie einfache und aufwendige Wünsche sind nie mehr als die freien insgesamt."""
    ctx = _ctx()
    state = PlanningState()
    for rid in QUICK[:6]:
        _wish(state, rid, ctx=ctx)
    budget = wish_budget(state, ctx, KID)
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
    """Mit Tag geplante Gerichte stehen nicht zur Auswahl."""
    ctx = _ctx([plan_item(1, TODAY + timedelta(days=3), "lunch", SUPPE, "Suppe")])
    with _rule("already_planned"):
        _wish(PlanningState(), SUPPE, ctx=ctx)


def test_planned_without_day_blocked() -> None:
    """Ohne Tag geplante Gerichte stehen auch nicht zur Auswahl."""
    state = PlanningState(planned=[PlannedMeal("f1", SUPPE, NOW)])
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
    with _rule("unknown_meal"):
        _wish(PlanningState(), POMMES)
    with _rule("unknown_meal"):
        _wish(PlanningState(), "gibt-es-nicht")


def test_replace_at_limit() -> None:
    """Ersetzen geht auch mit 7 Wünschen."""
    state = PlanningState()
    for rid in QUICK[:7]:
        _wish(state, rid)
    old = state.wishes[0].uid
    _wish(state, QUICK[8], replaces=old)
    assert old not in {w.uid for w in state.wishes}
    assert len(state.wishes) == 7


def test_replace_same_meal_other_side() -> None:
    """Beim Ersetzen zählt der ersetzte Wunsch nicht als doppelt."""
    state = PlanningState()
    old = _wish(state, SCHNITZEL, side_id=POMMES)
    new = _wish(state, SCHNITZEL, side_id=REIS, replaces=old.uid)
    assert [w.uid for w in state.wishes] == [new.uid]


def test_replace_rules() -> None:
    """Fremde und unbekannte Wünsche lassen sich nicht ersetzen."""
    state = PlanningState()
    theirs = _wish(state, SUPPE, person=OTHER)
    with _rule("not_own_wish"):
        _wish(state, QUICK[0], replaces=theirs.uid)
    with _rule("wish_not_found"):
        _wish(state, QUICK[0], replaces="gibt-es-nicht")


def test_remove_rules() -> None:
    """Zurücknehmen: nur offene, eigene Wünsche; alle oder keiner."""
    ctx = _ctx()
    state = PlanningState()
    a = _wish(state, NUDELN)
    b = _wish(state, QUICK[0])
    done = _wish(state, QUICK[1])
    state.planned.append(PlannedMeal("p1", QUICK[1], NOW))
    with _rule("wish_fulfilled"):
        remove_wishes(state, ctx, [a.uid, done.uid], person=KID)
    assert a in state.wishes  # nichts geändert
    remove_wishes(state, ctx, [b.uid], person=KID)
    assert b not in state.wishes
    with _rule("not_own_wish"):
        remove_wishes(state, ctx, [a.uid], person=OTHER)
    remove_wishes(state, ctx, [a.uid], person=KID)
    assert a not in state.wishes


def test_fulfilled_by_mealie_plan() -> None:
    """Erfüllt, sobald das Gericht ab dem Wunschtag in Mealie steht; gelöscht wieder offen."""
    state = PlanningState()
    wish = _wish(state, QUICK[0])
    ctx = _ctx([plan_item(1, TODAY + timedelta(days=2), "lunch", QUICK[0], "Schnell 0")])
    assert scheduled_on(wish, ctx.plan) == TODAY + timedelta(days=2)
    assert not is_open(wish, state, ctx.plan)
    assert wish_budget(state, ctx, KID).open == 0
    # Früher gekocht (vor dem Wunsch) oder nur als Beilage zählt nicht.
    other = _ctx(
        [
            plan_item(1, TODAY - timedelta(days=1), "lunch", QUICK[0], "Schnell 0"),
            plan_item(2, TODAY + timedelta(days=1), "side", QUICK[0], "Schnell 0"),
        ]
    )
    assert is_open(wish, state, other.plan)
    assert is_open(wish, state, _ctx().plan)


def test_fulfilled_by_planned_without_day() -> None:
    """Erfüllt, solange das Gericht ohne Tag geplant ist; gestrichen wieder offen."""
    state = PlanningState()
    wish = _wish(state, QUICK[0])
    state.planned.append(PlannedMeal("p1", QUICK[0], NOW + timedelta(minutes=1)))
    assert not is_open(wish, state, [])
    state.planned.clear()
    assert is_open(wish, state, [])


def test_clean_up() -> None:
    """Gekochtes wird festgehalten, alte erfüllte Wünsche verschwinden, offene bleiben."""
    old = NOW - timedelta(days=200)
    yesterday = TODAY - timedelta(days=1)
    state = PlanningState(
        wishes=[
            Wish("open", KID, NUDELN, [], old),
            Wish("old", KID, SUPPE, [], old, fulfilled_on=(old + timedelta(days=1)).date()),
            Wish("cooked", KID, SCHNITZEL, [], NOW - timedelta(days=3)),
            Wish("soon", KID, QUICK[0], [], NOW - timedelta(days=3)),
        ],
        planned=[
            PlannedMeal("done", SCHNITZEL, NOW - timedelta(days=3)),
            PlannedMeal("later", QUICK[0], NOW - timedelta(days=3)),
            PlannedMeal("waiting", QUICK[1], NOW - timedelta(days=3)),
        ],
    )
    plan = _ctx(
        [
            plan_item(1, yesterday, "lunch", SCHNITZEL, "Schnitzel"),
            plan_item(2, TODAY + timedelta(days=1), "lunch", QUICK[0], "Schnell 0"),
        ]
    ).plan
    assert clean_up(state, plan, TODAY, 180)
    assert [w.uid for w in state.wishes] == ["open", "cooked", "soon"]
    assert state.wishes[1].fulfilled_on == yesterday
    assert state.wishes[2].fulfilled_on is None  # erst morgen gekocht
    assert [m.uid for m in state.planned] == ["later", "waiting"]
    assert not clean_up(state, plan, TODAY, 180)
    # Fällt der Kochtag aus dem abgerufenen Zeitraum, bleibt der Wunsch erfüllt.
    assert not is_open(state.wishes[1], state, [])


def test_wish_day_one_per_kid_and_day() -> None:
    """Pro Kind ein Wunsch je Tag; andere Kinder dürfen denselben Tag wählen."""
    state = PlanningState()
    day = TODAY + timedelta(days=3)
    first = _wish(state, QUICK[0], day=day)
    assert first.day == day
    with _rule("wish_day_taken") as err:
        _wish(state, QUICK[1], day=day)
    assert err.value.placeholders == {"day": day.isoformat(), "meal": "Schnell 0"}
    assert _wish(state, QUICK[1], person=OTHER, day=day).day == day
    assert _wish(state, QUICK[2], day=day + timedelta(days=1)).day == day + timedelta(days=1)
    # Wer seinen Wunsch für den Tag ersetzt, darf den Tag behalten.
    replaced = _wish(state, QUICK[3], day=day, replaces=first.uid)
    assert replaced.day == day
    assert first not in state.wishes


def test_wish_day_within_range() -> None:
    """Der Wunschtag liegt zwischen heute und dem eingestellten letzten Tag."""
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
    assert not clean_up(state, [], TODAY + timedelta(days=1), 180)
    assert clean_up(state, [], TODAY + timedelta(days=2), 180)
    assert wish.day is None
    assert is_open(wish, state, [])
    assert Wish.from_dict(wish.to_dict()) == wish


def test_recent_fulfilment() -> None:
    """„X von Y erfüllt“: gekocht im Zeitraum (heute zählt mit) oder schon eingeplant."""
    old = NOW - timedelta(days=20)
    state = PlanningState(
        wishes=[
            # Heute gekocht, vor 6 Tagen gekocht (letzter Tag im Zeitraum), vor 7 Tagen (nicht mehr).
            Wish("today", KID, QUICK[0], [], old),
            Wish("six", KID, QUICK[1], [], old, fulfilled_on=TODAY - timedelta(days=6)),
            Wish("seven", KID, QUICK[2], [], old, fulfilled_on=TODAY - timedelta(days=7)),
            # Für übermorgen eingeplant und ohne Tag geplant: beachtet.
            Wish("later", KID, QUICK[3], [], old),
            Wish("noday", KID, QUICK[4], [], old),
            # Noch offen.
            Wish("open", KID, QUICK[5], [], old),
            # Anderes Kind.
            Wish("other", OTHER, QUICK[0], [], old),
        ],
        planned=[PlannedMeal("p1", QUICK[4], NOW)],
    )
    ctx = _ctx(
        [
            plan_item(1, TODAY, "lunch", QUICK[0], "Schnell 0"),
            plan_item(2, TODAY + timedelta(days=2), "lunch", QUICK[3], "Schnell 3"),
        ]
    )
    recent = recent_fulfilment(state, ctx, KID)
    assert (recent.fulfilled, recent.wished) == (4, 5)
    # Das andere Kind hat dasselbe Gericht gewünscht: es zählt für beide.
    other = recent_fulfilment(state, ctx, OTHER)
    assert (other.fulfilled, other.wished) == (1, 1)

    # Der Zeitraum folgt den offenen Wünschen je Kind: bei 1 zählt nur heute.
    short = _ctx(
        [
            plan_item(1, TODAY, "lunch", QUICK[0], "Schnell 0"),
            plan_item(2, TODAY + timedelta(days=2), "lunch", QUICK[3], "Schnell 3"),
        ],
        Limits(max_wishes=1, max_elaborate=2, block_days=14, history_days=180),
    )
    recent = recent_fulfilment(state, short, KID)
    assert (recent.fulfilled, recent.wished) == (3, 4)
