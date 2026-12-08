"""Aktionen von MealWish."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any
from urllib.parse import quote

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .access import as_service_error, resolve_actor, rule_context
from .card_data import build_situation
from .catalog import last_cooked, planned_after
from .const import CONF_BLOCK_DAYS, CONF_KIDS, DEFAULT_BLOCK_DAYS, DOMAIN
from .data import MealWishConfigEntry
from .image_proxy import async_recipe_page_base, image_path
from .manager import as_date
from .models import PlanningState, side_list
from .recipe_details import async_recipe
from .rules import RuleError, add_wish

SERVICE_GET_CATALOG = "get_catalog"
SERVICE_WISH = "wish"
ATTR_PERSON = "person"
ATTR_RECIPE = "recipe_id"
ATTR_SIDES = "side_ids"
ATTR_REPLACES = "replaces"
ATTR_DATE = "date"
ATTR_WISH_DAY = "wish_day"
SERVICE_PLAN_MEAL = "plan_meal"
SERVICE_COOK_TODAY = "cook_today"
SERVICE_MARK_COOKED = "mark_cooked"
SERVICE_CLEAR_DAY = "clear_day"
SERVICE_MOVE_MEAL = "move_meal"
SERVICE_REFRESH_CATALOG = "refresh_catalog"
SERVICE_GET_RECIPE = "get_recipe"
ATTR_NEW_DATE = "new_date"

# Beilagen: eine ID oder eine Liste, beliebig viele.
SIDES = vol.Any(None, "", cv.string, [cv.string])

PLAN_MEAL_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_RECIPE): cv.string,
        vol.Optional(ATTR_SIDES): SIDES,
        vol.Optional(ATTR_DATE): vol.Any(None, "", cv.date),
    }
)
COOK_TODAY_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_RECIPE): cv.string,
        vol.Optional(ATTR_SIDES): SIDES,
    }
)
MARK_COOKED_SCHEMA = vol.Schema({vol.Required(ATTR_RECIPE): cv.string})
CLEAR_DAY_SCHEMA = vol.Schema({vol.Required(ATTR_DATE): cv.date})
# Ohne „new_date“ kommt das Gericht zu den geplanten Gerichten ohne Tag.
MOVE_MEAL_SCHEMA = vol.Schema(
    {vol.Required(ATTR_DATE): cv.date, vol.Optional(ATTR_NEW_DATE): vol.Any(None, "", cv.date)}
)

GET_RECIPE_SCHEMA = vol.Schema({vol.Required(ATTR_RECIPE): cv.string})

WISH_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_PERSON): cv.entity_domain("person"),
        vol.Required(ATTR_RECIPE): cv.string,
        vol.Optional(ATTR_SIDES): SIDES,
        vol.Optional(ATTR_REPLACES): vol.Any(None, cv.string),
        vol.Optional(ATTR_WISH_DAY): vol.Any(None, "", cv.date),
    }
)


def _loaded_entry(hass: HomeAssistant) -> MealWishConfigEntry:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_loaded")
    return entries[0]


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value else None


def build_catalog_response(
    entry: MealWishConfigEntry, today: date, page_base: str | None = None
) -> dict[str, Any]:
    """Katalog für die Karte: Gerichte, Beilagen, Kategorien, Sperren und Links nach Mealie."""
    data = entry.runtime_data.coordinator.data
    if data is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_data")
    catalog = data.catalog
    block_days = int(entry.options.get(CONF_BLOCK_DAYS, DEFAULT_BLOCK_DAYS))
    cooked = last_cooked(data.plan, today)
    planned = planned_after(data.plan, today)

    meals: list[dict[str, Any]] = []
    for meal in sorted(catalog.meals.values(), key=lambda item: item.name.casefold()):
        last = cooked.get(meal.recipe_id)
        blocked_until = last + timedelta(days=block_days) if last else None
        if blocked_until and blocked_until <= today:
            blocked_until = None
        meals.append(
            {
                "id": meal.recipe_id,
                "name": meal.name,
                "quick": meal.quick,
                "minutes": meal.minutes,
                "description": meal.description,
                "recipe": meal.slug is not None,
                "mealie": f"{page_base}{quote(meal.slug, safe='')}"
                if page_base and meal.slug
                else None,
                "categories": list(meal.categories),
                "sides": list(meal.side_ids),
                "image": image_path(meal.recipe_id, "small", meal.image),
                "image_large": image_path(meal.recipe_id, "large", meal.image),
                "last_cooked": _iso(last),
                "blocked_until": _iso(blocked_until),
                "planned_on": _iso(planned.get(meal.recipe_id)),
            }
        )

    sides = [
        {
            "id": side.recipe_id,
            "name": side.name,
            "image": image_path(side.recipe_id, "small", side.image),
        }
        for side in sorted(catalog.sides.values(), key=lambda item: item.name.casefold())
    ]
    categories = sorted(
        {category for meal in catalog.meals.values() for category in meal.categories},
        key=str.casefold,
    )
    return {
        "today": today.isoformat(),
        "categories": categories,
        "meals": meals,
        "sides": sides,
    }


async def _live(entry: MealWishConfigEntry, call: ServiceCall) -> None:
    """Vor einer Aktion den Speiseplan live aus Mealie holen.

    Kennt der Katalog Rezept oder Beilagen der Aktion nicht, kommt auch er live, damit
    sich Rezepte nutzen lassen, die gerade erst in Mealie angelegt wurden.
    """
    coordinator = entry.runtime_data.coordinator
    await coordinator.async_refresh_live()
    if ATTR_RECIPE in call.data:
        await coordinator.async_ensure_known(
            [call.data[ATTR_RECIPE], *side_list(call.data.get(ATTR_SIDES))]
        )


def async_setup_services(hass: HomeAssistant) -> None:
    """Aktionen einmalig anmelden (unabhängig vom Laden des Eintrags)."""

    async def get_catalog(call: ServiceCall) -> ServiceResponse:
        entry = _loaded_entry(call.hass)
        # Live aus Mealie, damit neue oder geänderte Rezepte sofort in der Karte stehen.
        await entry.runtime_data.coordinator.async_refresh_live(catalog=True)
        page_base = await async_recipe_page_base(call.hass, entry)
        response = build_catalog_response(entry, dt_util.now().date(), page_base)
        actor = resolve_actor(call.hass, entry, call.context)
        response.update(build_situation(call.hass, entry, rule_context(entry), actor))
        return response

    async def wish(call: ServiceCall) -> None:
        entry = _loaded_entry(call.hass)
        person: str = call.data[ATTR_PERSON]
        await _live(entry, call)
        try:
            if person not in entry.options.get(CONF_KIDS, []):
                raise RuleError("unknown_kid")
            if not resolve_actor(call.hass, entry, call.context).may_act_for(person):
                raise RuleError("only_for_self")
            ctx = rule_context(entry)

            def mutate(draft: PlanningState) -> None:
                add_wish(
                    draft,
                    ctx,
                    person=person,
                    recipe_id=call.data[ATTR_RECIPE],
                    side_ids=side_list(call.data.get(ATTR_SIDES)),
                    replaces=call.data.get(ATTR_REPLACES) or None,
                    day=as_date(call.data.get(ATTR_WISH_DAY)),
                    uid=uuid.uuid4().hex,
                    now=dt_util.now(),
                )

            await entry.runtime_data.store.async_update(mutate)
        except RuleError as err:
            raise as_service_error(err) from err

    async def plan_meal(call: ServiceCall) -> None:
        entry = _loaded_entry(call.hass)
        await _live(entry, call)
        await entry.runtime_data.manager.async_fix(
            resolve_actor(call.hass, entry, call.context),
            call.data[ATTR_RECIPE],
            side_list(call.data.get(ATTR_SIDES)),
            as_date(call.data.get(ATTR_DATE)),
        )

    async def cook_today(call: ServiceCall) -> None:
        entry = _loaded_entry(call.hass)
        await _live(entry, call)
        await entry.runtime_data.manager.async_cook_today(
            resolve_actor(call.hass, entry, call.context),
            call.data[ATTR_RECIPE],
            side_list(call.data.get(ATTR_SIDES)),
        )

    async def mark_cooked(call: ServiceCall) -> None:
        entry = _loaded_entry(call.hass)
        await _live(entry, call)
        await entry.runtime_data.manager.async_mark_cooked(
            resolve_actor(call.hass, entry, call.context), call.data[ATTR_RECIPE]
        )

    async def clear_day(call: ServiceCall) -> None:
        entry = _loaded_entry(call.hass)
        day = as_date(call.data[ATTR_DATE])
        assert day is not None
        await _live(entry, call)
        await entry.runtime_data.manager.async_strike(
            resolve_actor(call.hass, entry, call.context), day
        )

    async def move_meal(call: ServiceCall) -> None:
        entry = _loaded_entry(call.hass)
        day = as_date(call.data[ATTR_DATE])
        assert day is not None
        await _live(entry, call)
        await entry.runtime_data.manager.async_move(
            resolve_actor(call.hass, entry, call.context),
            day,
            as_date(call.data.get(ATTR_NEW_DATE)),
        )

    async def refresh_catalog(call: ServiceCall) -> None:
        # Rezepte und Speiseplan sofort aus Mealie.
        await _loaded_entry(call.hass).runtime_data.coordinator.async_refresh_catalog()

    async def get_recipe(call: ServiceCall) -> ServiceResponse:
        entry = _loaded_entry(call.hass)
        await entry.runtime_data.coordinator.async_ensure_known([call.data[ATTR_RECIPE]])
        return await async_recipe(call.hass, entry, call.data[ATTR_RECIPE])

    hass.services.async_register(DOMAIN, SERVICE_REFRESH_CATALOG, refresh_catalog)
    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_RECIPE,
        get_recipe,
        schema=GET_RECIPE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(DOMAIN, SERVICE_PLAN_MEAL, plan_meal, schema=PLAN_MEAL_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_COOK_TODAY, cook_today, schema=COOK_TODAY_SCHEMA)
    hass.services.async_register(
        DOMAIN, SERVICE_MARK_COOKED, mark_cooked, schema=MARK_COOKED_SCHEMA
    )
    hass.services.async_register(DOMAIN, SERVICE_CLEAR_DAY, clear_day, schema=CLEAR_DAY_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_MOVE_MEAL, move_meal, schema=MOVE_MEAL_SCHEMA)

    hass.services.async_register(DOMAIN, SERVICE_WISH, wish, schema=WISH_SCHEMA)
    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_CATALOG,
        get_catalog,
        supports_response=SupportsResponse.ONLY,
    )
