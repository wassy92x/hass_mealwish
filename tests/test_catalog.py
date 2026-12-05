"""Tests für das Auslesen von Katalog und Essensplan (ohne Home Assistant)."""

from __future__ import annotations

from datetime import date
from enum import StrEnum

from custom_components.wunschteller.catalog import (
    last_cooked,
    lunch_on,
    parse_catalog,
    parse_mealplan,
    planned_after,
)

from .conftest import NUDELN, POMMES, REIS, SCHNITZEL, SUPPE, default_recipes, plan_item

TAGS = {"tag_quick": "Schnell", "tag_side": "Beilage", "tag_side_prefix": "Beilage: "}
DAY = date(2026, 12, 5)


def _catalog(limit: int = 500):
    return parse_catalog({"recipes": {"items": default_recipes()}}, limit=limit, **TAGS)


def test_sides_and_dishes() -> None:
    """Rezepte mit dem Beilagen-Tag sind Beilagen, alle anderen Hauptgerichte."""
    catalog = _catalog()
    assert set(catalog.sides) == {POMMES, REIS}
    assert set(catalog.dishes) == {NUDELN, SCHNITZEL, SUPPE}
    assert catalog.dishes[NUDELN].quick
    assert not catalog.dishes[SUPPE].quick
    assert catalog.dishes[SUPPE].categories == ("Suppe", "Vegetarisch")
    assert catalog.name_of(POMMES) == "Pommes"
    assert catalog.image_of(SCHNITZEL) == "img2222"
    assert catalog.knows(REIS)
    assert not catalog.knows("unbekannt")


def test_side_tags_ignore_case_and_spaces() -> None:
    """„beilage:  reis“ passt zur Beilage „Reis“."""
    assert _catalog().dishes[SCHNITZEL].side_ids == (POMMES, REIS)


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
    assert not catalog.dishes and not catalog.sides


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
    assert (meal.recipe_id, meal.title, meal.side_id, meal.side_title) == (
        SCHNITZEL,
        "Schnitzel",
        POMMES,
        "Pommes",
    )
    assert lunch_on(_plan(), date(2026, 12, 2)) is None


def test_last_cooked_and_planned() -> None:
    """Zuletzt gekocht zählt bis heute, geplant erst ab morgen, jeweils das nächste Datum."""
    plan = _plan()
    assert last_cooked(plan, DAY) == {NUDELN: date(2026, 12, 3), SCHNITZEL: DAY}
    assert planned_after(plan, DAY) == {SUPPE: date(2026, 12, 7)}
