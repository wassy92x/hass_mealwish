"""Bild-Durchleitung: Rezeptbilder aus Mealie über Home Assistant ausliefern.

Adresse: /api/mealwish/image/<Rezept-ID>/<small|large>?v=<Bildschlüssel>

Ausgeliefert wird nur, wenn
* die Anfrage angemeldet ist (Token oder eine mit auth/sign_path signierte Adresse), oder
* ein gültiger Zugriffsschlüssel der Integration angehängt ist (?token=…, für das Bild
  von sensor.mealwish_meal_today, so wie bei Kamera- und Bild-Entitäten),
und die Rezept-ID im Katalog steht. Damit ist die Adresse kein offener Durchgang zu Mealie.
"""

from __future__ import annotations

import logging
import re
import secrets
from collections import OrderedDict, deque
from http import HTTPStatus
from typing import TYPE_CHECKING
from urllib.parse import quote

from aiohttp import ClientError, ClientTimeout, web
from homeassistant.components.http import KEY_AUTHENTICATED, HomeAssistantView
from homeassistant.const import CONF_API_TOKEN, CONF_HOST, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_MEALIE_EXTERNAL_URL,
    CONF_MEALIE_URL,
    DOMAIN,
    IMAGE_CACHE_SIZE,
    IMAGE_SIZES,
    IMAGE_URL_BASE,
)

if TYPE_CHECKING:
    from .data import MealWishConfigEntry

_LOGGER = logging.getLogger(__name__)

_RECIPE_ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")
_VERSION = re.compile(r"^[A-Za-z0-9._-]{0,64}$")
_TIMEOUT = ClientTimeout(total=15)
_GROUP_TIMEOUT = ClientTimeout(total=5)
DEFAULT_GROUP = "home"
CACHE_HEADERS = {"Cache-Control": "private, max-age=31536000, immutable"}
NO_CACHE_HEADERS = {"Cache-Control": "private, no-cache"}


def image_path(recipe_id: str, size: str, version: str | None) -> str:
    """Adresse eines Bildes ohne Zugriffsschlüssel (für die Karte, die sie signieren lässt)."""
    path = f"{IMAGE_URL_BASE}/{recipe_id}/{size}"
    return f"{path}?v={version}" if version else path


class AccessTokens:
    """Wechselnde Zugriffsschlüssel; die letzten zwei bleiben gültig."""

    def __init__(self) -> None:
        """Mit einem ersten Schlüssel anlegen."""
        self._tokens: deque[str] = deque(maxlen=2)
        self.rotate()

    @property
    def current(self) -> str:
        """Aktueller Schlüssel."""
        return self._tokens[-1]

    @callback
    def rotate(self) -> None:
        """Neuen Schlüssel erzeugen."""
        self._tokens.append(secrets.token_hex(32))

    def is_valid(self, token: str | None) -> bool:
        """Ist der Schlüssel gültig?"""
        return bool(token) and any(secrets.compare_digest(token, known) for known in self._tokens)


class ImageCache:
    """Kleiner Zwischenspeicher für Vorschaubilder (zuletzt benutzt bleibt)."""

    def __init__(self, max_items: int = IMAGE_CACHE_SIZE) -> None:
        """Leerer Speicher."""
        self._items: OrderedDict[tuple[str, str, str], tuple[bytes, str]] = OrderedDict()
        self._max = max_items

    def get(self, key: tuple[str, str, str]) -> tuple[bytes, str] | None:
        """Bild holen und als zuletzt benutzt markieren."""
        if (item := self._items.get(key)) is not None:
            self._items.move_to_end(key)
        return item

    def put(self, key: tuple[str, str, str], body: bytes, content_type: str) -> None:
        """Bild ablegen; älteste fallen heraus."""
        self._items[key] = (body, content_type)
        self._items.move_to_end(key)
        while len(self._items) > self._max:
            self._items.popitem(last=False)

    def clear(self) -> None:
        """Alles verwerfen."""
        self._items.clear()


def mealie_connection(
    hass: HomeAssistant, entry: MealWishConfigEntry
) -> tuple[str, str | None, bool] | None:
    """Interne Adresse, Token und SSL-Prüfung für Mealie.

    Die Adresse kommt aus „Konfigurieren“ oder aus dem Eintrag der Mealie-Integration.
    Wie die Mealie-Integration ihre Daten ablegt, ist deren interne Sache; deshalb wird
    hier vorsichtig gelesen und notfalls None zurückgegeben.
    """
    mealie_entry = hass.config_entries.async_get_entry(entry.runtime_data.mealie_entry_id)
    mealie_data = mealie_entry.data if mealie_entry else {}
    base = entry.options.get(CONF_MEALIE_URL) or mealie_data.get(CONF_HOST)
    if not base:
        return None
    return (
        str(base).rstrip("/"),
        mealie_data.get(CONF_API_TOKEN),
        bool(mealie_data.get(CONF_VERIFY_SSL, True)),
    )


async def async_recipe_page_base(hass: HomeAssistant, entry: MealWishConfigEntry) -> str | None:
    """Anfang der Adresse einer Rezeptseite in Mealie, z. B. „https://mealie/g/home/r/“.

    Mealie zeigt Rezepte unter /g/<Gruppe>/r/<Slug>. Die Gruppe kommt einmalig aus
    /api/groups/self; klappt das nicht, gilt vorerst die Standardgruppe „home“.

    Der Link ist für Browser und App: Er nimmt die externe Adresse aus „Konfigurieren“,
    sonst die der Mealie-Integration, nie die interne Adresse nur für Home Assistant.
    """
    connection = mealie_connection(hass, entry)
    if connection is None:
        return None
    base, token, verify_ssl = connection
    mealie_entry = hass.config_entries.async_get_entry(entry.runtime_data.mealie_entry_id)
    link_base = entry.options.get(CONF_MEALIE_EXTERNAL_URL) or (
        mealie_entry.data.get(CONF_HOST) if mealie_entry else None
    )
    if not link_base:
        return None
    runtime = entry.runtime_data
    group = runtime.mealie_group
    if group is None:
        session = async_get_clientsession(hass, verify_ssl=verify_ssl)
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            async with session.get(
                f"{base}/api/groups/self", headers=headers, timeout=_GROUP_TIMEOUT
            ) as response:
                if response.status == HTTPStatus.OK:
                    slug = (await response.json()).get("slug")
                    if slug:
                        runtime.mealie_group = group = str(slug)
        except Exception as err:  # noqa: BLE001 - ein fehlender Link ist kein Fehler
            _LOGGER.debug("Could not fetch the group from Mealie: %s", err)
    return f"{str(link_base).rstrip('/')}/g/{quote(group or DEFAULT_GROUP, safe='')}/r/"


class RecipeImageView(HomeAssistantView):
    """Liefert Rezeptbilder aus."""

    url = IMAGE_URL_BASE + "/{recipe_id}/{size}"
    name = "api:mealwish:image"
    # Die Prüfung macht die Ansicht selbst, weil auch der Zugriffsschlüssel gilt.
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        """Ansicht anlegen; sie sucht sich bei jeder Anfrage den geladenen Eintrag."""
        self.hass = hass

    def _entry(self) -> MealWishConfigEntry | None:
        entries = self.hass.config_entries.async_loaded_entries(DOMAIN)
        return entries[0] if entries else None

    async def get(self, request: web.Request, recipe_id: str, size: str) -> web.StreamResponse:
        """Bild ausliefern."""
        entry = self._entry()
        if entry is None:
            return web.Response(status=HTTPStatus.SERVICE_UNAVAILABLE)
        runtime = entry.runtime_data

        if not request.get(KEY_AUTHENTICATED) and not runtime.image_tokens.is_valid(
            request.query.get("token")
        ):
            return web.Response(status=HTTPStatus.UNAUTHORIZED)

        file_name = IMAGE_SIZES.get(size)
        version = request.query.get("v", "")
        if file_name is None or not _RECIPE_ID.match(recipe_id) or not _VERSION.match(version):
            return web.Response(status=HTTPStatus.BAD_REQUEST)

        data = runtime.coordinator.data
        if data is None or not data.catalog.knows(recipe_id):
            return web.Response(status=HTTPStatus.NOT_FOUND)

        key = (recipe_id, size, version)
        headers = CACHE_HEADERS if version else NO_CACHE_HEADERS
        if (cached := runtime.image_cache.get(key)) is not None:
            return web.Response(body=cached[0], content_type=cached[1], headers=headers)

        connection = mealie_connection(self.hass, entry)
        if connection is None:
            return web.Response(status=HTTPStatus.SERVICE_UNAVAILABLE)
        base, token, verify_ssl = connection
        session = async_get_clientsession(self.hass, verify_ssl=verify_ssl)
        mealie_headers = {"Authorization": f"Bearer {token}"} if token else {}
        url = f"{base}/api/media/recipes/{recipe_id}/images/{file_name}"
        try:
            async with session.get(url, headers=mealie_headers, timeout=_TIMEOUT) as response:
                if response.status == HTTPStatus.NOT_FOUND:
                    return web.Response(status=HTTPStatus.NOT_FOUND)
                if response.status != HTTPStatus.OK:
                    _LOGGER.debug("Mealie answered %s for %s", response.status, url)
                    return web.Response(status=HTTPStatus.BAD_GATEWAY)
                body = await response.read()
                content_type = response.content_type or "image/webp"
        except (ClientError, TimeoutError) as err:
            _LOGGER.debug("Could not fetch image (%s): %s", url, err)
            return web.Response(status=HTTPStatus.BAD_GATEWAY)

        if not content_type.startswith("image/"):
            return web.Response(status=HTTPStatus.BAD_GATEWAY)
        if size == "small":
            runtime.image_cache.put(key, body, content_type)
        return web.Response(body=body, content_type=content_type, headers=headers)
