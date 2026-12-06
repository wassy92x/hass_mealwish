"""Tests für die Rezeptdetails im Rezept-Popup (mealwish.get_recipe)."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mealwish.const import DOMAIN
from custom_components.mealwish.recipe_details import ingredient_text, parse_recipe_details

from .conftest import NUDELN, FakeMealie, default_recipes, recipe

# Erfundenes Rezept im Format der Mealie-API.
RECIPE = {
    "name": "Nudeln mit Soße",
    "recipeServings": 4,
    "recipeYield": "4 Teller",
    "prepTime": "10 Minuten",
    "performTime": "20 Minuten",
    "totalTime": "etwa eine halbe Stunde",
    "recipeIngredient": [
        {"title": "Soße", "display": "400 g Tomaten"},
        {"quantity": 1, "unit": {"name": "EL"}, "food": {"name": "Olivenöl"}, "note": ""},
        {"title": "", "display": "", "originalText": "Salz nach Geschmack"},
    ],
    "recipeInstructions": [
        {"title": "", "text": "Wasser aufsetzen."},
        {"title": "Soße", "text": "Tomaten köcheln.\nAbschmecken."},
    ],
}


def test_parse_recipe_details() -> None:
    """Portionen, Zeiten in Minuten oder als Text, Zutaten und Schritte mit Abschnitten."""
    details = parse_recipe_details(RECIPE)
    assert details["servings"] == "4"
    assert details["prep_time"] == 10
    assert details["cook_time"] == 20
    assert details["total_time"] == "etwa eine halbe Stunde"
    assert details["ingredients"] == [
        {"section": "Soße", "text": "400 g Tomaten"},
        {"section": None, "text": "1 EL Olivenöl"},
        {"section": None, "text": "Salz nach Geschmack"},
    ]
    assert details["instructions"] == [
        {"section": None, "text": "Wasser aufsetzen."},
        {"section": "Soße", "text": "Tomaten köcheln.\nAbschmecken."},
    ]


def test_parse_recipe_details_sparse() -> None:
    """Ohne Angaben bleiben die Felder leer; Ertrag ersetzt fehlende Portionen."""
    details = parse_recipe_details({"recipeYield": "1 Blech"})
    assert details == {
        "servings": "1 Blech",
        "prep_time": None,
        "cook_time": None,
        "total_time": None,
        "ingredients": [],
        "instructions": [],
    }
    assert ingredient_text({"quantity": 0.5, "food": "Zitrone"}) == "0.5 Zitrone"


def test_parse_get_recipe() -> None:
    """Die Felder von mealie.get_recipe (snake_case, ingredients/instructions)."""
    details = parse_recipe_details(
        {
            "recipe_servings": 2,
            "ingredients": [{"title": "", "display": "1 Glas Kichererbsen"}],
            "instructions": [{"title": None, "text": "Pürieren."}],
        }
    )
    assert details["servings"] == "2"
    assert details["ingredients"] == [{"section": None, "text": "1 Glas Kichererbsen"}]
    assert details["instructions"] == [{"section": None, "text": "Pürieren."}]


async def _get_recipe(hass: HomeAssistant, recipe_id: str) -> dict:
    return await hass.services.async_call(
        DOMAIN, "get_recipe", {"recipe_id": recipe_id}, blocking=True, return_response=True
    )


async def test_get_recipe(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie
) -> None:
    """Die Aktion holt das Rezept live über mealie.get_recipe."""
    fake_mealie.details[NUDELN] = {
        "recipe_servings": 4,
        "ingredients": [{"title": "Soße", "display": "400 g Tomaten"}],
    }
    response = await _get_recipe(hass, NUDELN)
    assert response["id"] == NUDELN
    assert response["name"]
    assert response["image_large"].startswith(f"/api/mealwish/image/{NUDELN}/large")
    assert response["details"]["servings"] == "4"
    assert response["details"]["ingredients"][0] == {"section": "Soße", "text": "400 g Tomaten"}
    assert any(n == "get_recipe" and d["recipe_id"] == NUDELN for n, d in fake_mealie.calls)


async def test_get_recipe_new(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie
) -> None:
    """Ein Rezept, das erst nach dem letzten Abruf in Mealie angelegt wurde, geht auch."""
    fake_mealie.recipes = [*default_recipes(), recipe("neu", "Neues Gericht")]
    response = await _get_recipe(hass, "neu")
    assert response["name"] == "Neues Gericht"
    assert sum(1 for name, _ in fake_mealie.calls if name == "get_recipes") == 1


async def test_get_recipe_errors(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, fake_mealie: FakeMealie
) -> None:
    """Unbekannte Rezepte melden einen Fehler; antwortet Mealie nicht, fehlen nur die Details."""
    with pytest.raises(ServiceValidationError):
        await _get_recipe(hass, "unbekannt")

    fake_mealie.error = "boom"
    response = await _get_recipe(hass, NUDELN)
    assert response["name"]
    assert response["details"] is None
