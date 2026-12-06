"""Rezeptdetails für das Rezept-Popup der Karte: Portionen, Zeiten, Zutaten und Zubereitung.

Die Daten kommen live über die Aktion mealie.get_recipe der Mealie-Integration.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .catalog import parse_minutes
from .const import DOMAIN
from .data import MealWishConfigEntry
from .image_proxy import async_recipe_page_base, image_path

_LOGGER = logging.getLogger(__name__)


def _field(raw: Mapping[str, Any], *names: str) -> Any:
    """Erstes vorhandene Feld; Mealie schreibt die Namen je nach Version anders."""
    for name in names:
        value = raw.get(name)
        if value not in (None, "", [], {}):
            return value
    return None


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _name(value: Any) -> str:
    """Name einer Einheit oder Zutat; Mealie liefert ein Objekt oder einen Text."""
    if isinstance(value, Mapping):
        return _text(value.get("name"))
    return _text(value)


def _quantity(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return ""
    return f"{value:g}"


def _duration(value: Any) -> int | str | None:
    """Minuten, wenn sich die Angabe lesen lässt; sonst der Text, wie er in Mealie steht."""
    if value in (None, ""):
        return None
    return parse_minutes(value) or _text(value) or None


def _servings(raw: Mapping[str, Any]) -> str | None:
    servings = _field(raw, "recipeServings", "recipe_servings")
    if isinstance(servings, int | float) and not isinstance(servings, bool) and servings > 0:
        return _quantity(servings)
    return _text(_field(raw, "recipeYield", "recipe_yield")) or None


def ingredient_text(item: Mapping[str, Any]) -> str:
    """Zutat als eine Zeile: Mealies fertige Anzeige, sonst aus Menge, Einheit, Zutat, Notiz."""
    if display := _text(item.get("display")):
        return display
    parts = [
        _quantity(item.get("quantity")),
        _name(item.get("unit")),
        _name(item.get("food")),
        _text(item.get("note")),
    ]
    text = " ".join(part for part in parts if part)
    return text or _text(_field(item, "originalText", "original_text"))


def parse_recipe_details(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Was das Popup zeigt; Abschnittstitel stehen am ersten Eintrag eines Abschnitts."""
    ingredients = [
        {"section": _text(item.get("title")) or None, "text": ingredient_text(item)}
        for item in _field(raw, "recipeIngredient", "recipe_ingredient", "ingredients") or []
        if isinstance(item, Mapping)
    ]
    instructions = [
        {"section": _text(item.get("title")) or None, "text": _text(item.get("text"))}
        for item in _field(raw, "recipeInstructions", "recipe_instructions", "instructions") or []
        if isinstance(item, Mapping)
    ]
    return {
        "servings": _servings(raw),
        "prep_time": _duration(_field(raw, "prepTime", "prep_time")),
        "cook_time": _duration(_field(raw, "performTime", "perform_time", "cookTime", "cook_time")),
        "total_time": _duration(_field(raw, "totalTime", "total_time")),
        "ingredients": [i for i in ingredients if i["text"] or i["section"]],
        "instructions": [i for i in instructions if i["text"] or i["section"]],
    }


async def async_recipe(
    hass: HomeAssistant, entry: MealWishConfigEntry, recipe_id: str
) -> dict[str, Any]:
    """Alles für die Rezept-Karte, live aus Mealie: Angaben des Rezepts und Details.

    Ist Mealie gerade nicht erreichbar, fehlen nur die Details; Name und Bild kommen dann
    aus dem zuletzt gelesenen Katalog.
    """
    coordinator = entry.runtime_data.coordinator
    try:
        raw = await coordinator.async_get_recipe(recipe_id)
    except HomeAssistantError as err:
        _LOGGER.debug("Could not fetch recipe %s: %s", recipe_id, err)
        raw = None
    data = coordinator.data
    # Hauptgerichte und Beilagen; Beilagen haben keine Dauer und keine Beschreibung.
    meal = (
        (data.catalog.meals.get(recipe_id) or data.catalog.sides.get(recipe_id)) if data else None
    )
    if meal is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="unknown_meal")
    page_base = await async_recipe_page_base(hass, entry)
    return {
        "id": meal.recipe_id,
        "name": meal.name,
        "description": getattr(meal, "description", None),
        "minutes": getattr(meal, "minutes", None),
        "quick": getattr(meal, "quick", None),
        "image": image_path(meal.recipe_id, "small", meal.image),
        "image_large": image_path(meal.recipe_id, "large", meal.image),
        "mealie": f"{page_base}{quote(meal.slug, safe='')}" if page_base and meal.slug else None,
        "details": parse_recipe_details(raw) if raw is not None else None,
    }
