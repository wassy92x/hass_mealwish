"""Lage für die Karte: Kinder, Wünsche, Fenster und die nächsten Tage.

Die Karte bekommt alles mit einer Antwort von wunschteller.katalog_abrufen,
damit sie nichts selbst nachrechnen muss, was die Regeln schon wissen.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .access import Actor
from .catalog import lunch_on
from .const import (
    CARD_DAYS_MAX,
    CARD_PAST_DAYS,
    CONF_KIDS,
    CONF_WINDOW_DAYS,
    DEFAULT_WINDOW_DAYS,
    DOMAIN,
)
from .data import WunschtellerConfigEntry
from .models import PlanningState, WishStatus
from .rules import RuleContext, wish_budget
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
    entry: WunschtellerConfigEntry,
    ctx: RuleContext,
    actor: Actor,
) -> dict[str, Any]:
    """Alles außer dem Katalog, was die Karte zum Anzeigen braucht."""
    runtime = entry.runtime_data
    state = runtime.store.state
    manager = runtime.manager
    today = ctx.today
    catalog = ctx.catalog
    counts, favourite = popularity(state)

    kids: list[dict[str, Any]] = []
    for person in entry.options.get(CONF_KIDS, []):
        person_state = hass.states.get(person)
        own = [w for w in state.wishes if w.person == person and w.status is WishStatus.OPEN]
        own.sort(key=lambda wish: wish.created)
        budget = wish_budget(state, catalog, ctx.limits, person)
        start = state.wait_start.get(person)
        kids.append(
            {
                "person": person,
                "name": manager.person_name(person),
                "bild": person_state.attributes.get("entity_picture") if person_state else None,
                "liste": _entity_id(hass, f"{entry.entry_id}_wuensche_{person}", "todo"),
                "wartet_tage": (today - dt_util.as_local(start).date()).days if start else None,
                "wuensche": [
                    {
                        "uid": wish.uid,
                        "gericht": wish.recipe_id,
                        "beilagen": list(wish.side_ids),
                        "wunschtag": wish.day.isoformat() if wish.day else None,
                    }
                    for wish in own
                ],
                "frei": budget.free,
                "einfach_frei": budget.quick_free,
                "aufwendig_frei": budget.elaborate_free,
                "beliebt": dict(counts.get(person, {})),
                "beilage_vorauswahl": favourite.get(person, {}),
            }
        )

    family: Counter[str] = Counter()
    for counter in counts.values():
        family.update(counter)

    window = [
        {
            "uid": item.uid,
            "gericht": item.recipe_id,
            "herkunft": item.origin.value,
            "art": item.slot_type.value,
            "beilagen_fest": list(item.fixed_side_ids),
            "beilagen": [{"person": s.person, "beilagen": list(s.side_ids)} for s in item.sides],
            "beschreibung": manager.describe(item),
        }
        for item in sorted(state.window, key=lambda e: (e.origin.value != "fixed", e.created))
    ]

    window_list = _entity_id(hass, f"{entry.entry_id}_fenster", "todo")
    window_days = int(entry.options.get(CONF_WINDOW_DAYS, DEFAULT_WINDOW_DAYS))
    absent = manager.absent_days()

    def plan_day(day: date) -> dict[str, Any]:
        meal = lunch_on(ctx.plan, day)
        return {
            "datum": day.isoformat(),
            "gericht": meal.recipe_id if meal else None,
            "name": meal.title if meal else None,
            "beilagen": list(meal.side_ids) if meal else [],
            "beilage_name": (join_names(hass, meal.side_titles) or None) if meal else None,
            "abwesend": day in absent,
            # Hinweise der Kinder für diesen Tag, ohne Einfluss auf die Planung.
            "wunschtage": [
                {"person": w.person, "gericht": w.recipe_id}
                for w in state.wishes
                if w.status is WishStatus.OPEN and w.day == day
            ],
        }

    # Mehr Tage als der Speiseplan lang ist, damit die Speiseplan-Karte weiter vorausschauen kann.
    days = [plan_day(today + timedelta(days=i)) for i in range(max(window_days, CARD_DAYS_MAX))]
    # Die letzten Tage für den Blick zurück in der Speiseplan-Karte.
    past = [plan_day(today - timedelta(days=i)) for i in range(CARD_PAST_DAYS, 0, -1)]

    return {
        "ich": {"rolle": actor.role.value, "person": actor.person},
        "grenzen": {
            "wuensche": ctx.limits.max_wishes,
            "einfach": ctx.limits.max_quick
            if ctx.limits.max_quick is not None
            else ctx.limits.max_wishes,
            "aufwendig": ctx.limits.max_elaborate,
            "sperrtage": ctx.limits.block_days,
            "tage": window_days,
        },
        "kinder": kids,
        "familie_beliebt": dict(family),
        "fenster": window,
        "tage": days,
        "vergangen": past,
        "fenster_liste": window_list,
        "entitaeten": [
            entity_id
            for entity_id in (
                window_list,
                _entity_id(hass, f"{entry.entry_id}_essen_heute", "sensor"),
                *(kid["liste"] for kid in kids),
            )
            if entity_id
        ],
    }
