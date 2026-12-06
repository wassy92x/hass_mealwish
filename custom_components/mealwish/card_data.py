"""Lage für die Karte: Kinder, Wünsche, geplante Gerichte ohne Tag und die nächsten Tage.

Die Karte bekommt alles mit einer Antwort von mealwish.get_catalog,
damit sie nichts selbst nachrechnen muss, was die Regeln schon wissen.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .access import Actor
from .catalog import lunch_on
from .const import (
    CARD_DAYS_MAX,
    CONF_KIDS,
    CONF_WINDOW_DAYS,
    DEFAULT_WINDOW_DAYS,
    DOMAIN,
)
from .data import MealWishConfigEntry
from .models import PlanningState
from .rules import RuleContext, open_wishes, planned_meals, recent_fulfilment, wish_budget
from .texts import join_names


def _entity_id(hass: HomeAssistant, unique_id: str, domain: str) -> str | None:
    return er.async_get(hass).async_get_entity_id(domain, DOMAIN, unique_id)


def popularity(
    state: PlanningState,
) -> tuple[dict[str, Counter[str]], dict[str, dict[str, list[str]]]]:
    """Wie oft sich jedes Kind ein Gericht gewünscht hat, und seine häufigsten Beilagen dazu.

    Der Speicher hält offene Wünsche und erfüllte aus dem Verlaufszeitraum; ältere räumt
    das nächtliche Aufräumen weg. Deshalb reicht es, alles zu zählen, was da ist.
    """
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    sides: dict[tuple[str, str], Counter[tuple[str, ...]]] = defaultdict(Counter)
    for wish in state.wishes:
        counts[wish.person][wish.recipe_id] += 1
        if wish.side_ids:
            sides[(wish.person, wish.recipe_id)][tuple(wish.side_ids)] += 1
    # Vorauswahl: die Zusammenstellung, die das Kind zu dem Gericht am häufigsten wählte.
    favourite: dict[str, dict[str, list[str]]] = defaultdict(dict)
    for (person, recipe_id), counter in sides.items():
        favourite[person][recipe_id] = list(counter.most_common(1)[0][0])
    return counts, favourite


def build_situation(
    hass: HomeAssistant,
    entry: MealWishConfigEntry,
    ctx: RuleContext,
    actor: Actor,
) -> dict[str, Any]:
    """Alles außer dem Katalog, was die Karte zum Anzeigen braucht."""
    runtime = entry.runtime_data
    state = runtime.store.state
    manager = runtime.manager
    today = ctx.today
    counts, favourite = popularity(state)

    kids: list[dict[str, Any]] = []
    for person in entry.options.get(CONF_KIDS, []):
        person_state = hass.states.get(person)
        own = open_wishes(state, ctx, person)
        budget = wish_budget(state, ctx, person)
        recent = recent_fulfilment(state, ctx, person)
        kids.append(
            {
                "person": person,
                "name": manager.person_name(person),
                "image": person_state.attributes.get("entity_picture") if person_state else None,
                "list": _entity_id(hass, f"{entry.entry_id}_wishes_{person}", "todo"),
                "wishes": [
                    {
                        "uid": wish.uid,
                        "meal": wish.recipe_id,
                        "sides": list(wish.side_ids),
                        "wish_day": wish.day.isoformat() if wish.day else None,
                        # Seit wie vielen Tagen das Kind auf dieses Gericht wartet.
                        "waiting_days": max((today - wish.created.date()).days, 0),
                    }
                    for wish in own
                ],
                "free": budget.free,
                "easy_free": budget.quick_free,
                "elaborate_free": budget.elaborate_free,
                # „2 von 5 erfüllt“ im eingestellten Zeitraum.
                "fulfilled_recent": recent.fulfilled,
                "wished_recent": recent.wished,
                "popular": dict(counts.get(person, {})),
                "preferred_sides": favourite.get(person, {}),
            }
        )

    family: Counter[str] = Counter()
    for counter in counts.values():
        family.update(counter)

    # Gerichte, die Erwachsene ohne Tag geplant haben und die noch keinen Tag in Mealie haben.
    window = [
        {"uid": item.uid, "meal": item.recipe_id, "sides": list(item.side_ids)}
        for item in sorted(planned_meals(state, ctx.plan), key=lambda e: e.created)
    ]

    window_list = _entity_id(hass, f"{entry.entry_id}_planned_meals", "todo")
    window_days = int(entry.options.get(CONF_WINDOW_DAYS, DEFAULT_WINDOW_DAYS))
    absent = manager.absent_days()

    wished = open_wishes(state, ctx)

    def plan_day(day: date) -> dict[str, Any]:
        meal = lunch_on(ctx.plan, day)
        return {
            "date": day.isoformat(),
            "meal": meal.recipe_id if meal else None,
            "name": meal.title if meal else None,
            "sides": list(meal.side_ids) if meal else [],
            "side_names": (join_names(hass, meal.side_titles) or None) if meal else None,
            "away": day in absent,
            # Hinweise der Kinder für diesen Tag, ohne Einfluss auf die Planung.
            "wish_days": [
                {"person": w.person, "meal": w.recipe_id} for w in wished if w.day == day
            ],
        }

    # Mehr Tage als der Speiseplan lang ist, damit die Speiseplan-Karte weiter vorausschauen kann.
    days = [plan_day(today + timedelta(days=i)) for i in range(max(window_days, CARD_DAYS_MAX))]
    # Ebenso viele vergangene Tage für den Blick zurück in der Speiseplan-Karte.
    past = [plan_day(today - timedelta(days=i)) for i in range(len(days), 0, -1)]

    return {
        "me": {"role": actor.role.value, "person": actor.person},
        "limits": {
            "easy": ctx.limits.max_quick
            if ctx.limits.max_quick is not None
            else ctx.limits.max_wishes,
            "elaborate": ctx.limits.max_elaborate,
            "days": window_days,
            "fair_days": ctx.limits.max_wishes,
        },
        "kids": kids,
        "family_popular": dict(family),
        "window": window,
        "days": days,
        "past": past,
        "window_list": window_list,
        "entities": [
            entity_id
            for entity_id in (
                window_list,
                _entity_id(hass, f"{entry.entry_id}_meal_today", "sensor"),
                *(kid["list"] for kid in kids),
            )
            if entity_id
        ],
    }
