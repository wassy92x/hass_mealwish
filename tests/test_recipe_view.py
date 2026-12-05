"""Tests für die PDF-Durchleitung der Rezepte."""

from __future__ import annotations

from http import HTTPStatus

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from .conftest import MEALIE_HOST, MEALIE_TOKEN, NUDELN

PDF = b"%PDF-1.7 erfunden"
URL = f"/api/wunschteller/rezept/{NUDELN}"
MEALIE_PDF = f"{MEALIE_HOST}/api/recipes/nudeln-mit-sosse/exports/pdf?include_images=true"


async def test_requires_login(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    hass_client_no_auth: ClientSessionGenerator,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Ohne Anmeldung gibt es keine PDF und Mealie wird nicht gefragt."""
    client = await hass_client_no_auth()
    assert (await client.get(URL)).status == HTTPStatus.UNAUTHORIZED
    assert aioclient_mock.call_count == 0


async def test_pdf_is_passed_through(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Angemeldet kommt die PDF aus Mealie, mit Mealie-Token und zum Anzeigen im Browser."""
    aioclient_mock.get(MEALIE_PDF, content=PDF, headers={"Content-Type": "application/pdf"})
    client = await hass_client()
    response = await client.get(URL)
    assert response.status == HTTPStatus.OK
    assert response.headers["Content-Type"] == "application/pdf"
    assert response.headers["Content-Disposition"].startswith("inline;")
    assert await response.read() == PDF
    _method, _url, _data, headers = aioclient_mock.mock_calls[0]
    assert headers == {"Authorization": f"Bearer {MEALIE_TOKEN}"}


async def test_unknown_recipe_and_errors(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Unbekannte Rezepte, fremde Inhalte und Fehler von Mealie gehen nicht durch."""
    client = await hass_client()
    assert (await client.get("/api/wunschteller/rezept/unbekannt")).status == HTTPStatus.NOT_FOUND
    assert (await client.get("/api/wunschteller/rezept/a_b")).status == HTTPStatus.BAD_REQUEST

    aioclient_mock.get(MEALIE_PDF, content=b"<html>", headers={"Content-Type": "text/html"})
    assert (await client.get(URL)).status == HTTPStatus.BAD_GATEWAY
    aioclient_mock.clear_requests()
    aioclient_mock.get(MEALIE_PDF, status=HTTPStatus.INTERNAL_SERVER_ERROR)
    assert (await client.get(URL)).status == HTTPStatus.BAD_GATEWAY
