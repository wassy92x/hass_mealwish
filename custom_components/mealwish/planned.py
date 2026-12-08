"""Regeln für Erwachsene: Gerichte mit Tag (in Mealie) oder ohne Tag (hier) planen.

Reine Funktionen ohne Bezug zu Home Assistant; sie werfen RuleError, bevor sie etwas ändern.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, timedelta

from .catalog import ENTRY_LUNCH, PlanEntry, planned_after
from .models import PlannedMeal, PlanningState
from .rules import RuleContext, RuleError, planned_meals


def lunch_days(plan: Iterable[PlanEntry]) -> set[date]:
    """Tage, an denen in Mealie schon ein Mittagessen steht."""
    return {entry.day for entry in plan if entry.entry_type == ENTRY_LUNCH}


def check_meal(ctx: RuleContext, recipe_id: str, side_ids: list[str]) -> None:
    """Gericht bekannt, Beilagen passen dazu."""
    meal = ctx.catalog.meals.get(recipe_id)
    if meal is None:
        raise RuleError("unknown_meal")
    if any(side_id not in meal.side_ids for side_id in side_ids):
        raise RuleError("invalid_side", meal=meal.name)


def check_planned_day(ctx: RuleContext, recipe_id: str, side_ids: list[str], day: date) -> None:
    """Planen mit Tag oder heute kochen: Tag frei.

    Ein vergangener Tag heißt: An dem Tag wurde es gekocht, nur nicht eingetragen.
    """
    check_meal(ctx, recipe_id, side_ids)
    if day in lunch_days(ctx.plan):
        key = "today_taken" if day == ctx.today else "day_taken"
        raise RuleError(key, day=day.isoformat())


def find_planned(state: PlanningState, uid: str) -> PlannedMeal:
    """Geplantes Gericht ohne Tag."""
    for meal in state.planned:
        if meal.uid == uid:
            return meal
    raise RuleError("entry_not_found")


def add_planned(
    state: PlanningState,
    ctx: RuleContext,
    *,
    recipe_id: str,
    side_ids: list[str],
    uid: str,
    now: datetime,
) -> PlannedMeal:
    """Gericht ohne Tag planen; offene Wünsche dazu gelten damit als erfüllt."""
    check_meal(ctx, recipe_id, side_ids)
    name = ctx.catalog.meals[recipe_id].name
    if planned := planned_after(ctx.plan, ctx.today - timedelta(days=1)).get(recipe_id):
        raise RuleError("already_planned", meal=name, day=planned.isoformat())
    if any(meal.recipe_id == recipe_id for meal in planned_meals(state, ctx.plan)):
        raise RuleError("already_fixed", meal=name)
    meal = PlannedMeal(uid, recipe_id, now, side_ids)
    state.planned.append(meal)
    return meal


def drop_planned(state: PlanningState, recipe_id: str) -> None:
    """Gericht hat einen Tag in Mealie bekommen: aus den Gerichten ohne Tag nehmen."""
    state.planned = [meal for meal in state.planned if meal.recipe_id != recipe_id]


def remove_planned(state: PlanningState, uids: Iterable[str]) -> None:
    """Gerichte ohne Tag streichen; Wünsche dazu sind wieder offen. Alle oder keins."""
    meals = [find_planned(state, uid) for uid in uids]
    for meal in meals:
        state.planned.remove(meal)
