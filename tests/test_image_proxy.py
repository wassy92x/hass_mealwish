"""Tests für die Bild-Durchleitung."""

from __future__ import annotations

from http import HTTPStatus

from aiohttp import ClientError
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.wunschteller.const import CONF_MEALIE_URL
from custom_components.wunschteller.image_proxy import ImageCache

from .conftest import MEALIE_HOST, MEALIE_TOKEN, NUDELN

IMAGE = b"RIFF\x00\x00\x00\x00WEBPVP8 erfunden"
SMALL = f"/api/wunschteller/bild/{NUDELN}/klein?v=img1111"
MEALIE_SMALL = f"{MEALIE_HOST}/api/media/recipes/{NUDELN}/images/min-original.webp"
MEALIE_BIG = f"{MEALIE_HOST}/api/media/recipes/{NUDELN}/images/original.webp"
WEBP = {"Content-Type": "image/webp"}


async def test_requires_login_or_token(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    hass_client_no_auth: ClientSessionGenerator,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Ohne Anmeldung und ohne gültigen Schlüssel gibt es nichts, mit Schlüssel das Bild."""
    aioclient_mock.get(MEALIE_SMALL, content=IMAGE, headers=WEBP)
    client = await hass_client_no_auth()

    assert (await client.get(SMALL)).status == HTTPStatus.UNAUTHORIZED
    assert (await client.get(SMALL + "&token=falsch")).status == HTTPStatus.UNAUTHORIZED
    assert aioclient_mock.call_count == 0

    token = loaded_entry.runtime_data.image_tokens.current
    response = await client.get(f"{SMALL}&token={token}")
    assert response.status == HTTPStatus.OK
    assert await response.read() == IMAGE


async def test_logged_in_with_cache(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Angemeldet kommt das Bild mit Mealie-Token; Vorschaubilder werden zwischengespeichert."""
    aioclient_mock.get(MEALIE_SMALL, content=IMAGE, headers=WEBP)
    client = await hass_client()

    for _ in range(2):
        response = await client.get(SMALL)
        assert response.status == HTTPStatus.OK
        assert response.headers["Content-Type"] == "image/webp"
        assert "immutable" in response.headers["Cache-Control"]
        assert await response.read() == IMAGE

    assert aioclient_mock.call_count == 1
    _method, _url, _data, headers = aioclient_mock.mock_calls[0]
    assert headers == {"Authorization": f"Bearer {MEALIE_TOKEN}"}


async def test_big_images_are_not_cached(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Große Bilder gehen jedes Mal durch, ohne Bildschlüssel ohne Dauer-Cache."""
    aioclient_mock.get(MEALIE_BIG, content=IMAGE, headers=WEBP)
    client = await hass_client()
    for _ in range(2):
        response = await client.get(f"/api/wunschteller/bild/{NUDELN}/gross")
        assert response.status == HTTPStatus.OK
        assert response.headers["Cache-Control"] == "private, no-cache"
    assert aioclient_mock.call_count == 2


async def test_bad_requests(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Falsche Größe, unbekannte Rezepte und fremde Pfade werden nicht weitergereicht."""
    client = await hass_client()
    assert (await client.get(f"/api/wunschteller/bild/{NUDELN}/riesig")).status == 400
    assert (await client.get(f"/api/wunschteller/bild/{NUDELN}/klein?v=a/b")).status == 400
    assert (await client.get("/api/wunschteller/bild/unbekannt/klein")).status == 404
    assert aioclient_mock.call_count == 0


async def test_mealie_errors(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Fehler von Mealie werden zu 404 oder 502 und nicht zwischengespeichert."""
    client = await hass_client()

    aioclient_mock.get(MEALIE_SMALL, status=HTTPStatus.NOT_FOUND)
    assert (await client.get(SMALL)).status == HTTPStatus.NOT_FOUND

    aioclient_mock.clear_requests()
    aioclient_mock.get(MEALIE_SMALL, status=HTTPStatus.INTERNAL_SERVER_ERROR)
    assert (await client.get(SMALL)).status == HTTPStatus.BAD_GATEWAY

    aioclient_mock.clear_requests()
    aioclient_mock.get(MEALIE_SMALL, exc=ClientError())
    assert (await client.get(SMALL)).status == HTTPStatus.BAD_GATEWAY

    aioclient_mock.clear_requests()
    aioclient_mock.get(
        MEALIE_SMALL, text="<html>Anmeldung</html>", headers={"Content-Type": "text/html"}
    )
    assert (await client.get(SMALL)).status == HTTPStatus.BAD_GATEWAY


async def test_internal_mealie_url(
    hass: HomeAssistant,
    loaded_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Ist unter „Konfigurieren“ eine interne Adresse gesetzt, wird sie benutzt."""
    hass.config_entries.async_update_entry(
        loaded_entry, options={**loaded_entry.options, CONF_MEALIE_URL: "http://mealie:9000"}
    )
    await hass.async_block_till_done()
    aioclient_mock.get(
        f"http://mealie:9000/api/media/recipes/{NUDELN}/images/min-original.webp",
        content=IMAGE,
        headers=WEBP,
    )
    client = await hass_client()
    assert (await client.get(SMALL)).status == HTTPStatus.OK


async def test_unloaded(
    hass: HomeAssistant, loaded_entry: MockConfigEntry, hass_client: ClientSessionGenerator
) -> None:
    """Ist die Integration entladen, antwortet die Adresse mit 503."""
    assert await hass.config_entries.async_unload(loaded_entry.entry_id)
    client = await hass_client()
    assert (await client.get(SMALL)).status == HTTPStatus.SERVICE_UNAVAILABLE


def test_cache_drops_oldest() -> None:
    """Der Zwischenspeicher behält die zuletzt benutzten Bilder."""
    cache = ImageCache(max_items=2)
    cache.put(("a", "klein", "1"), b"a", "image/webp")
    cache.put(("b", "klein", "1"), b"b", "image/webp")
    assert cache.get(("a", "klein", "1"))
    cache.put(("c", "klein", "1"), b"c", "image/webp")
    assert cache.get(("b", "klein", "1")) is None
    assert cache.get(("a", "klein", "1")) and cache.get(("c", "klein", "1"))
