"""Aktionen des Wunschtellers."""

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
from .data import WunschtellerConfigEntry
from .image_proxy import async_recipe_page_base, image_path
from .manager import as_date
from .models import PlanningState, Wish, side_list
from .rules import RuleError, add_wish

SERVICE_KATALOG_ABRUFEN = "katalog_abrufen"
SERVICE_WUENSCHEN = "wuenschen"
ATTR_PERSON = "person"
ATTR_REZEPT = "rezept_id"
ATTR_BEILAGE = "beilage_id"
ATTR_ERSETZT = "ersetzt"
ATTR_DATUM = "datum"
ATTR_WUNSCHTAG = "wunschtag"
SERVICE_FESTLEGEN = "festlegen"
SERVICE_HEUTE_KOCHEN = "heute_kochen"
SERVICE_STREICHEN = "streichen"
SERVICE_VERSCHIEBEN = "verschieben"
ATTR_NACH = "nach"

# Beilagen: eine ID oder eine Liste, beliebig viele.
BEILAGEN = vol.Any(None, "", cv.string, [cv.string])

FESTLEGEN_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_REZEPT): cv.string,
        vol.Optional(ATTR_BEILAGE): BEILAGEN,
        vol.Optional(ATTR_DATUM): vol.Any(None, "", cv.date),
    }
)
HEUTE_KOCHEN_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_REZEPT): cv.string,
        vol.Optional(ATTR_BEILAGE): BEILAGEN,
    }
)
STREICHEN_SCHEMA = vol.Schema({vol.Required(ATTR_DATUM): cv.date})
# Ohne „nach“ kommt das Gericht zu den geplanten Gerichten ohne Tag.
VERSCHIEBEN_SCHEMA = vol.Schema(
    {vol.Required(ATTR_DATUM): cv.date, vol.Optional(ATTR_NACH): vol.Any(None, "", cv.date)}
)

WUENSCHEN_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_PERSON): cv.entity_domain("person"),
        vol.Required(ATTR_REZEPT): cv.string,
        vol.Optional(ATTR_BEILAGE): BEILAGEN,
        vol.Optional(ATTR_ERSETZT): vol.Any(None, cv.string),
        vol.Optional(ATTR_WUNSCHTAG): vol.Any(None, "", cv.date),
    }
)


def _loaded_entry(hass: HomeAssistant) -> WunschtellerConfigEntry:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_loaded")
    return entries[0]


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value else None


def build_catalog_response(
    entry: WunschtellerConfigEntry, today: date, page_base: str | None = None
) -> dict[str, Any]:
    """Katalog für die Karte: Gerichte, Beilagen, Kategorien, Sperren und Links nach Mealie."""
    data = entry.runtime_data.coordinator.data
    if data is None:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_data")
    catalog = data.catalog
    block_days = int(entry.options.get(CONF_BLOCK_DAYS, DEFAULT_BLOCK_DAYS))
    cooked = last_cooked(data.plan, today)
    planned = planned_after(data.plan, today)

    dishes: list[dict[str, Any]] = []
    for dish in sorted(catalog.dishes.values(), key=lambda item: item.name.casefold()):
        last = cooked.get(dish.recipe_id)
        blocked_until = last + timedelta(days=block_days) if last else None
        if blocked_until and blocked_until <= today:
            blocked_until = None
        dishes.append(
            {
                "id": dish.recipe_id,
                "name": dish.name,
                "schnell": dish.quick,
                "dauer": dish.minutes,
                "beschreibung": dish.description,
                "rezept": dish.slug is not None,
                "mealie": f"{page_base}{quote(dish.slug, safe='')}"
                if page_base and dish.slug
                else None,
                "kategorien": list(dish.categories),
                "beilagen": list(dish.side_ids),
                "bild": image_path(dish.recipe_id, "klein", dish.image),
                "bild_gross": image_path(dish.recipe_id, "gross", dish.image),
                "zuletzt_gekocht": _iso(last),
                "gesperrt_bis": _iso(blocked_until),
                "geplant_am": _iso(planned.get(dish.recipe_id)),
            }
        )

    sides = [
        {
            "id": side.recipe_id,
            "name": side.name,
            "bild": image_path(side.recipe_id, "klein", side.image),
        }
        for side in sorted(catalog.sides.values(), key=lambda item: item.name.casefold())
    ]
    categories = sorted(
        {category for dish in catalog.dishes.values() for category in dish.categories},
        key=str.casefold,
    )
    return {
        "heute": today.isoformat(),
        "kategorien": categories,
        "gerichte": dishes,
        "beilagen": sides,
    }


def async_setup_services(hass: HomeAssistant) -> None:
    """Aktionen einmalig anmelden (unabhängig vom Laden des Eintrags)."""

    async def katalog_abrufen(call: ServiceCall) -> ServiceResponse:
        entry = _loaded_entry(call.hass)
        page_base = await async_recipe_page_base(call.hass, entry)
        response = build_catalog_response(entry, dt_util.now().date(), page_base)
        actor = resolve_actor(call.hass, entry, call.context)
        response.update(build_situation(call.hass, entry, rule_context(entry), actor))
        return response

    async def wuenschen(call: ServiceCall) -> ServiceResponse:
        entry = _loaded_entry(call.hass)
        person: str = call.data[ATTR_PERSON]
        try:
            if person not in entry.options.get(CONF_KIDS, []):
                raise RuleError("unknown_kid")
            if not resolve_actor(call.hass, entry, call.context).may_act_for(person):
                raise RuleError("only_for_self")
            ctx = rule_context(entry)

            def mutate(draft: PlanningState) -> Wish:
                return add_wish(
                    draft,
                    ctx,
                    person=person,
                    recipe_id=call.data[ATTR_REZEPT],
                    side_ids=side_list(call.data.get(ATTR_BEILAGE)),
                    replaces=call.data.get(ATTR_ERSETZT) or None,
                    day=as_date(call.data.get(ATTR_WUNSCHTAG)),
                    uid=uuid.uuid4().hex,
                    now=dt_util.now(),
                )

            wish = await entry.runtime_data.store.async_update(mutate)
        except RuleError as err:
            raise as_service_error(err) from err
        await entry.runtime_data.manager.async_replan()
        return {"wunsch": wish.uid}

    async def festlegen(call: ServiceCall) -> None:
        entry = _loaded_entry(call.hass)
        await entry.runtime_data.manager.async_fix(
            resolve_actor(call.hass, entry, call.context),
            call.data[ATTR_REZEPT],
            side_list(call.data.get(ATTR_BEILAGE)),
            as_date(call.data.get(ATTR_DATUM)),
        )

    async def heute_kochen(call: ServiceCall) -> None:
        entry = _loaded_entry(call.hass)
        await entry.runtime_data.manager.async_cook_today(
            resolve_actor(call.hass, entry, call.context),
            call.data[ATTR_REZEPT],
            side_list(call.data.get(ATTR_BEILAGE)),
        )

    async def streichen(call: ServiceCall) -> None:
        entry = _loaded_entry(call.hass)
        day = as_date(call.data[ATTR_DATUM])
        assert day is not None
        await entry.runtime_data.manager.async_strike(
            resolve_actor(call.hass, entry, call.context), day
        )

    async def verschieben(call: ServiceCall) -> None:
        entry = _loaded_entry(call.hass)
        day = as_date(call.data[ATTR_DATUM])
        assert day is not None
        await entry.runtime_data.manager.async_move(
            resolve_actor(call.hass, entry, call.context), day, as_date(call.data.get(ATTR_NACH))
        )

    hass.services.async_register(DOMAIN, SERVICE_FESTLEGEN, festlegen, schema=FESTLEGEN_SCHEMA)
    hass.services.async_register(
        DOMAIN, SERVICE_HEUTE_KOCHEN, heute_kochen, schema=HEUTE_KOCHEN_SCHEMA
    )
    hass.services.async_register(DOMAIN, SERVICE_STREICHEN, streichen, schema=STREICHEN_SCHEMA)
    hass.services.async_register(
        DOMAIN, SERVICE_VERSCHIEBEN, verschieben, schema=VERSCHIEBEN_SCHEMA
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_WUENSCHEN,
        wuenschen,
        schema=WUENSCHEN_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_KATALOG_ABRUFEN,
        katalog_abrufen,
        supports_response=SupportsResponse.ONLY,
    )
