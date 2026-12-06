"""Tests für die Rezeptdetails im Rezept-Popup (mealwish.get_recipe)."""

from __future__ import annotations

from http import HTTPStatus

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.mealwish.const import DOMAIN
from custom_components.mealwish.recipe_details import (
    async_recipe_details,
    ingredient_text,
    parse_recipe_details,
)

from .conftest import MEALIE_HOST, MEALIE_TOKEN, NUDELN

MEALIE_RECIPE = f"{MEALIE_HOST}/api/recipes/nudeln-mit-sosse"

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


async def _get_recipe(hass: HomeAssistant, recipe_id: str) -> dict:
    return await hass.services.async_call(
        DOMAIN, "get_recipe", {"recipe_id": recipe_id}, blocking=True, return_response=True
    )


async def test_get_recipe(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Die Aktion holt das Rezept mit dem Token der Mealie-Integration über den Slug."""
    aioclient_mock.get(MEALIE_RECIPE, json=RECIPE)
    response = await _get_recipe(hass, NUDELN)
    assert response["id"] == NUDELN
    assert response["name"]
    assert response["image_large"].startswith(f"/api/mealwish/image/{NUDELN}/large")
    assert response["details"]["servings"] == "4"
    assert response["details"]["ingredients"][0] == {"section": "Soße", "text": "400 g Tomaten"}
    _method, _url, _data, headers = aioclient_mock.mock_calls[0]
    assert headers == {"Authorization": f"Bearer {MEALIE_TOKEN}"}


async def test_get_recipe_errors(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Unbekannte Rezepte fragen Mealie nicht; antwortet Mealie nicht, fehlen nur die Details."""
    with pytest.raises(ServiceValidationError):
        await _get_recipe(hass, "unbekannt")
    assert aioclient_mock.call_count == 0

    aioclient_mock.get(MEALIE_RECIPE, status=HTTPStatus.INTERNAL_SERVER_ERROR)
    response = await _get_recipe(hass, NUDELN)
    assert response["name"]
    assert response["details"] is None


async def test_recipe_details_error(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker
) -> None:
    """Der Abruf der Details selbst meldet Fehler von Mealie."""
    aioclient_mock.get(MEALIE_RECIPE, status=HTTPStatus.INTERNAL_SERVER_ERROR)
    with pytest.raises(HomeAssistantError):
        await async_recipe_details(hass, loaded_entry, NUDELN)
