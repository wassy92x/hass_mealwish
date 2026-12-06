"""Tests für das Auslesen von Katalog und Essensplan (ohne Home Assistant)."""

from __future__ import annotations

from datetime import date
from enum import StrEnum

import pytest

from custom_components.mealwish.catalog import (
    last_cooked,
    lunch_on,
    parse_catalog,
    parse_mealplan,
    parse_minutes,
    planned_after,
    recipe_minutes,
)

from .conftest import (
    NUDELN,
    POMMES,
    REIS,
    SCHNITZEL,
    SUPPE,
    default_recipes,
    plan_item,
    recipe,
)

TAGS = {"tag_quick": "Schnell", "tag_side": "Beilage", "tag_side_prefix": "Beilage: "}
DAY = date(2026, 12, 5)


def _catalog(limit: int = 500):
    return parse_catalog({"recipes": {"items": default_recipes()}}, limit=limit, **TAGS)


def test_sides_and_meals() -> None:
    """Rezepte der Beilagen-Kategorie sind Beilagen, alle anderen Hauptgerichte."""
    catalog = _catalog()
    assert set(catalog.sides) == {POMMES, REIS}
    assert set(catalog.meals) == {NUDELN, SCHNITZEL, SUPPE}
    assert catalog.meals[NUDELN].quick
    assert not catalog.meals[SUPPE].quick
    assert catalog.meals[SUPPE].categories == ("Suppe", "Vegetarisch")
    assert catalog.name_of(POMMES) == "Pommes"
    assert catalog.image_of(SCHNITZEL) == "img2222"
    assert catalog.knows(REIS)
    assert not catalog.knows("unbekannt")


def test_side_tag_alone_is_no_side() -> None:
    """Nur die Kategorie macht ein Rezept zur Beilage, der gleichnamige Tag nicht."""
    items = [recipe("x1", "Püree", tags=["Beilage"]), recipe("x2", "Salat", categories=["beilage"])]
    catalog = parse_catalog({"recipes": {"items": items}}, limit=500, **TAGS)
    assert set(catalog.meals) == {"x1"}
    assert set(catalog.sides) == {"x2"}


def test_side_tags_ignore_case_and_spaces() -> None:
    """„beilage:  reis“ passt zur Beilage „Reis“."""
    assert _catalog().meals[SCHNITZEL].side_ids == (POMMES, REIS)


def test_unknown_side_tags() -> None:
    """Ein Beilagen-Tag ohne Beilagen-Rezept wird mit dem Gericht gemeldet."""
    assert _catalog().unknown_side_tags == {"Beilage: Kartoffelsalat": ("Schnitzel",)}


def test_truncation() -> None:
    """Erreicht die Antwort das Limit, fehlen vermutlich Rezepte."""
    assert not _catalog().maybe_truncated
    assert _catalog(limit=5).maybe_truncated


def test_recipes_without_id_or_name_are_skipped() -> None:
    """Unvollständige Rezepte werden übergangen statt einen Fehler auszulösen."""
    response = {"recipes": {"items": [{"recipe_id": None, "name": "x"}, {"recipe_id": "a"}]}}
    catalog = parse_catalog(response, limit=500, **TAGS)
    assert not catalog.meals and not catalog.sides


@pytest.mark.parametrize(
    ("text", "minutes"),
    [
        ("20", 20),
        ("20 Minuten", 20),
        ("1 Stunde 30 Minuten", 90),
        ("1 Std. 15 Min.", 75),
        ("1,5 Stunden", 90),
        ("1 hour 30 min", 90),
        ("45 mins", 45),
        ("1h 30m", 90),
        ("1:15", 75),
        ("PT1H30M", 90),
        ("PT45M", 45),
        ("P1D", 1440),
        (25, 25),
        ("", None),
        (None, None),
        ("über Nacht", None),
        ("30-40 Minuten", None),
        ("0", None),
    ],
)
def test_parse_minutes(text: object, minutes: int | None) -> None:
    """Freitext-Dauern aus Mealie werden gelesen, Unklares bleibt unbekannt."""
    assert parse_minutes(text) == minutes


def test_recipe_minutes_prefers_seconds() -> None:
    """Sekundenfelder gehen vor, sonst Gesamtzeit, sonst Vorbereitung plus Kochen."""
    assert recipe_minutes({"total_time_seconds": 1800, "total_time": "2 Stunden"}) == 30
    assert recipe_minutes({"prep_time_seconds": 600, "perform_time_seconds": 1200}) == 30
    assert recipe_minutes({"total_time": "40 Minuten"}) == 40
    assert recipe_minutes({"prep_time": "10 Minuten", "perform_time": "15 Minuten"}) == 25
    assert recipe_minutes({}) is None


QUICK_RECIPES = [
    recipe("a", "Schnell und kurz", tags=["Schnell"], total_time="15 Minuten"),
    recipe("b", "Schnell, aber lang", tags=["Schnell"], total_time="1 Stunde"),
    recipe("c", "Kurz ohne Tag", total_time="20 Minuten"),
    recipe("d", "Ohne Dauer", tags=["Schnell"]),
]


@pytest.mark.parametrize(
    ("criteria", "quick"),
    [
        (["duration"], {"a", "c"}),
        (["tag"], {"a", "b", "d"}),
        (["duration", "tag"], {"a"}),
        ([], set()),
    ],
)
def test_quick_criteria(criteria: list[str], quick: set[str]) -> None:
    """Einfach nach Dauer, nach Tag oder nach beidem (dann müssen beide passen)."""
    catalog = parse_catalog(
        {"recipes": {"items": QUICK_RECIPES}},
        limit=500,
        quick_criteria=criteria,
        quick_minutes=30,
        **TAGS,
    )
    assert {rid for rid, meal in catalog.meals.items() if meal.quick} == quick
    assert catalog.meals["a"].minutes == 15
    assert catalog.meals["d"].minutes is None
    assert catalog.meals["a"].slug == "schnell-und-kurz"


class EntryType(StrEnum):
    """Wie die Aufzählung in der Mealie-Bibliothek."""

    LUNCH = "lunch"


def test_parse_mealplan_objects_and_json() -> None:
    """Datum als Objekt oder Text und Eintragsart als Aufzählung oder Text."""
    plan = parse_mealplan(
        {
            "mealplan": [
                plan_item(2, DAY, EntryType.LUNCH, SCHNITZEL, "Schnitzel"),
                {
                    "mealplan_id": 1,
                    "mealplan_date": "2026-12-04",
                    "entry_type": "LUNCH",
                    "title": None,
                    "recipe": {"recipe_id": NUDELN, "name": "Nudeln mit Soße"},
                },
                plan_item(3, DAY, "lunch", None, "Reste"),
            ]
        }
    )
    assert [entry.mealplan_id for entry in plan] == [1, 2, 3]
    assert plan[0].day == date(2026, 12, 4)
    assert plan[0].entry_type == "lunch"
    assert plan[0].title == "Nudeln mit Soße"
    assert plan[1].entry_type == "lunch"
    assert plan[2].recipe_id is None


def _plan():
    return parse_mealplan(
        {
            "mealplan": [
                plan_item(1, date(2026, 12, 1), "lunch", NUDELN, "Nudeln"),
                plan_item(2, date(2026, 12, 3), "lunch", NUDELN, "Nudeln"),
                plan_item(3, DAY, "lunch", SCHNITZEL, "Schnitzel"),
                plan_item(4, DAY, "side", POMMES, "Pommes"),
                plan_item(5, DAY, "dinner", SUPPE, "Suppe"),
                plan_item(6, date(2026, 12, 8), "lunch", SUPPE, "Suppe"),
                plan_item(7, date(2026, 12, 7), "lunch", SUPPE, "Suppe"),
            ]
        }
    )


def test_lunch_on() -> None:
    """Mittagessen mit Beilage; Abendessen zählt nicht."""
    meal = lunch_on(_plan(), DAY)
    assert meal is not None
    assert (meal.recipe_id, meal.title, meal.side_ids, meal.side_titles) == (
        SCHNITZEL,
        "Schnitzel",
        (POMMES,),
        ("Pommes",),
    )
    assert meal.side_titles == ("Pommes",)
    assert lunch_on(_plan(), date(2026, 12, 2)) is None


def test_last_cooked_and_planned() -> None:
    """Zuletzt gekocht zählt bis heute, geplant erst ab morgen, jeweils das nächste Datum."""
    plan = _plan()
    assert last_cooked(plan, DAY) == {NUDELN: date(2026, 12, 3), SCHNITZEL: DAY}
    assert planned_after(plan, DAY) == {SUPPE: date(2026, 12, 7)}
