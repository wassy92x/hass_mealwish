"""Gemeinsame Test-Hilfen. Alle Daten sind frei erfunden."""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components.frontend import (
    DATA_EXTRA_JS_URL_ES5,
    DATA_EXTRA_MODULE_URL,
    UrlManager,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_API_TOKEN, CONF_HOST, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    mock_integration,
)

from custom_components.mealwish.const import (
    CONF_ADULTS,
    CONF_KIDS,
    CONF_MEALIE_ENTRY_ID,
    DEFAULT_OPTIONS,
    DOMAIN,
    MEALIE_DOMAIN,
)

KID_1 = "person.kind_eins"
KID_2 = "person.kind_zwei"
ADULT_1 = "person.erwachsener_eins"
ADULT_NO_USER = "person.ohne_benutzer"

MEALIE_HOST = "http://mealie.example.test:9000"
MEALIE_TOKEN = "test-token-erfunden"

# Rezept-IDs wie in Mealie (UUID-Form), frei erfunden.
NUDELN = "11111111-1111-1111-1111-111111111111"
SCHNITZEL = "22222222-2222-2222-2222-222222222222"
SUPPE = "33333333-3333-3333-3333-333333333333"
POMMES = "44444444-4444-4444-4444-444444444444"
REIS = "55555555-5555-5555-5555-555555555555"


def recipe(
    recipe_id: str,
    name: str,
    *,
    tags: list[str] = (),
    categories: list[str] = (),
    total_time: str | None = None,
) -> dict[str, Any]:
    """Rezept so, wie es mealie.get_recipes liefert (gekürzt)."""
    return {
        "recipe_id": recipe_id,
        "name": name,
        "slug": name.casefold().replace(" ", "-"),
        "image": f"img{recipe_id[:4]}",
        "tags": [{"name": tag} for tag in tags],
        "categories": [{"name": category} for category in categories],
        "total_time": total_time,
    }


def default_recipes() -> list[dict[str, Any]]:
    """Kleiner Katalog mit Haupt- und Beilagen-Rezepten."""
    return [
        recipe(
            NUDELN,
            "Nudeln mit Soße",
            tags=["Schnell"],
            categories=["Pasta"],
            total_time="20 Minuten",
        ),
        recipe(
            SCHNITZEL,
            "Schnitzel",
            tags=["Beilage: Pommes", "beilage:  reis", "Beilage: Kartoffelsalat"],
            categories=["Fleisch"],
        ),
        recipe(SUPPE, "Gemüsesuppe", categories=["Suppe", "Vegetarisch"], total_time="1 Stunde"),
        recipe(POMMES, "Pommes", categories=["Beilage"]),
        recipe(REIS, "Reis", categories=["Beilage"]),
    ]


def plan_item(
    mealplan_id: int, day: date, entry_type: str, recipe_id: str | None, title: str | None
) -> dict[str, Any]:
    """Eintrag so, wie ihn mealie.get_mealplan liefert (gekürzt)."""
    return {
        "mealplan_id": mealplan_id,
        "mealplan_date": day,
        "entry_type": entry_type,
        "title": title,
        "recipe": {"recipe_id": recipe_id, "name": title} if recipe_id else None,
    }


@dataclass
class FakeMealie:
    """Ersatz für die Aktionen der Mealie-Integration."""

    recipes: list[dict[str, Any]] = field(default_factory=default_recipes)
    plan: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    # Eintragsart, bei der set_mealplan scheitert (z. B. "side"), um halbe Einträge zu prüfen.
    fail_entry_type: str | None = None
    next_id: int = 100
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    # Zusätzliche Angaben, die nur mealie.get_recipe liefert (Zutaten, Schritte …), je Rezept.
    details: dict[str, dict[str, Any]] = field(default_factory=dict)

    async def get_recipes(self, call: ServiceCall) -> dict[str, Any]:
        self.calls.append(("get_recipes", dict(call.data)))
        if self.error:
            raise HomeAssistantError(self.error)
        limit = call.data.get("result_limit", 10)
        return {"recipes": {"items": self.recipes[:limit]}}

    async def get_recipe(self, call: ServiceCall) -> dict[str, Any]:
        self.calls.append(("get_recipe", dict(call.data)))
        if self.error:
            raise HomeAssistantError(self.error)
        wanted = call.data["recipe_id"]
        for item in self.recipes:
            if wanted in (item["recipe_id"], item["slug"]):
                return {"recipe": {**item, **self.details.get(item["recipe_id"], {})}}
        raise ServiceValidationError("recipe_not_found")

    async def get_mealplan(self, call: ServiceCall) -> dict[str, Any]:
        self.calls.append(("get_mealplan", dict(call.data)))
        if self.error:
            raise HomeAssistantError(self.error)
        return {"mealplan": list(self.plan)}

    async def set_mealplan(self, call: ServiceCall) -> dict[str, Any]:
        self.calls.append(("set_mealplan", dict(call.data)))
        if self.error or call.data["entry_type"] == self.fail_entry_type:
            raise HomeAssistantError(self.error or "Mealie antwortet nicht")
        names = {item["recipe_id"]: item["name"] for item in self.recipes}
        item = plan_item(
            self.next_id,
            call.data["date"],
            call.data["entry_type"],
            call.data["recipe_id"],
            names.get(call.data["recipe_id"]),
        )
        self.next_id += 1
        self.plan.append(item)
        return {"mealplan": item}

    async def delete_mealplan(self, call: ServiceCall) -> None:
        self.calls.append(("delete_mealplan", dict(call.data)))
        if self.error:
            raise HomeAssistantError(self.error)
        before = len(self.plan)
        self.plan = [i for i in self.plan if i["mealplan_id"] != int(call.data["mealplan_id"])]
        if len(self.plan) == before:
            raise ServiceValidationError("mealplan_not_found")


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Eigene Integrationen in allen Tests erlauben."""


@pytest.fixture(autouse=True)
def mock_frontend(hass: HomeAssistant) -> None:
    """Frontend ohne das Paket hass_frontend: nur die Liste der Zusatzmodule.

    Die echte Integration braucht die gebauten Frontend-Dateien, die im Test-Image fehlen.
    Die Karte meldet sich nur über add_extra_js_url an; dafür reicht der UrlManager.
    """

    async def _setup(hass: HomeAssistant, config: Any) -> bool:
        hass.data[DATA_EXTRA_MODULE_URL] = UrlManager(lambda *_: None, [])
        hass.data[DATA_EXTRA_JS_URL_ES5] = UrlManager(lambda *_: None, [])
        return True

    mock_integration(hass, MockModule("frontend", async_setup=_setup))


@pytest.fixture(autouse=True)
def german(hass: HomeAssistant) -> None:
    """Die Tests prüfen die deutschen Texte; Englisch prüft test_texts.py."""
    hass.config.language = "de"


@pytest.fixture
def today(hass: HomeAssistant) -> date:
    """Heutiges Datum in der Zeitzone von Home Assistant."""
    return dt_util.now().date()


@pytest.fixture
def people(hass: HomeAssistant) -> None:
    """Personen-Zustände wie von der Personen-Integration."""
    hass.states.async_set(KID_1, "home", {"friendly_name": "Mia Muster"})
    hass.states.async_set(KID_2, "home", {"friendly_name": "Ben Beispiel"})
    hass.states.async_set(ADULT_1, "home", {"friendly_name": "Erwachsener", "user_id": "user-1"})
    hass.states.async_set(ADULT_NO_USER, "home", {"friendly_name": "Ohne Benutzer"})


@pytest.fixture
def fake_mealie(hass: HomeAssistant, today: date) -> FakeMealie:
    """Mealie-Aktionen mit einem kleinen Katalog und Plan.

    Heute: Schnitzel mit Pommes; vor drei Tagen Nudeln; in zwei Tagen Suppe.
    """
    fake = FakeMealie(
        plan=[
            plan_item(1, today - timedelta(days=3), "lunch", NUDELN, "Nudeln mit Soße"),
            plan_item(2, today, "lunch", SCHNITZEL, "Schnitzel"),
            plan_item(3, today, "side", POMMES, "Pommes"),
            plan_item(4, today + timedelta(days=2), "lunch", SUPPE, "Gemüsesuppe"),
            plan_item(5, today, "dinner", SUPPE, "Gemüsesuppe"),
        ]
    )
    for name, support in (
        ("get_recipes", SupportsResponse.ONLY),
        ("get_recipe", SupportsResponse.ONLY),
        ("get_mealplan", SupportsResponse.ONLY),
        ("set_mealplan", SupportsResponse.OPTIONAL),
        ("delete_mealplan", SupportsResponse.NONE),
    ):
        hass.services.async_register(
            MEALIE_DOMAIN, name, getattr(fake, name), supports_response=support
        )
    return fake


@pytest.fixture
def mealie_entry(hass: HomeAssistant, fake_mealie: FakeMealie) -> MockConfigEntry:
    """Eine geladene Mealie-Integration, ohne sie wirklich zu starten.

    Die echte Mealie-Integration wird durch ein Ersatzmodul ersetzt, damit HA sie
    beim Aufräumen nach dem Test nicht wirklich entladen will.
    """
    mock_integration(
        hass,
        MockModule(
            MEALIE_DOMAIN,
            async_setup_entry=AsyncMock(return_value=True),
            async_unload_entry=AsyncMock(return_value=True),
        ),
    )
    entry = MockConfigEntry(
        domain=MEALIE_DOMAIN,
        title="Mealie",
        state=ConfigEntryState.LOADED,
        data={CONF_HOST: MEALIE_HOST, CONF_API_TOKEN: MEALIE_TOKEN, CONF_VERIFY_SSL: True},
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
def config_entry(hass: HomeAssistant, mealie_entry: MockConfigEntry) -> MockConfigEntry:
    """Eingerichtetes MealWish."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="MealWish for Mealie",
        data={CONF_MEALIE_ENTRY_ID: mealie_entry.entry_id},
        options={**DEFAULT_OPTIONS, CONF_KIDS: [KID_1, KID_2], CONF_ADULTS: [ADULT_1]},
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
async def loaded_entry(
    hass: HomeAssistant, config_entry: MockConfigEntry, people: None
) -> MockConfigEntry:
    """Gestartetes MealWish."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return config_entry


@pytest.fixture
def mock_setup_entry() -> Generator[AsyncMock]:
    """Start der Integration in Dialog-Tests überspringen."""
    with patch("custom_components.mealwish.async_setup_entry", return_value=True) as mock:
        yield mock
