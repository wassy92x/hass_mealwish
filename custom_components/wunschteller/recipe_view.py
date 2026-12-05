"""Rezept als PDF: die PDF-Ausgabe von Mealie über Home Assistant durchreichen.

Adresse: /api/wunschteller/rezept/<Rezept-ID>

Nur für angemeldete Anfragen (Token oder eine mit auth/sign_path signierte Adresse,
so lädt die Karte die PDF in ihr Popup) und nur für Rezepte aus dem Katalog. Mealie
bietet die PDF-Ausgabe ab Version 3.31 unter /api/recipes/<slug>/exports/pdf an.
"""

from __future__ import annotations

import logging
import re
from http import HTTPStatus
from urllib.parse import quote

from aiohttp import ClientError, ClientTimeout, web
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN, RECIPE_URL_BASE
from .image_proxy import mealie_connection

_LOGGER = logging.getLogger(__name__)

_RECIPE_ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")
# Das Erzeugen der PDF mit Bildern dauert in Mealie ein paar Sekunden.
_TIMEOUT = ClientTimeout(total=60)
_MAX_BYTES = 30 * 1024 * 1024


def recipe_path(recipe_id: str) -> str:
    """Adresse der PDF ohne Signatur."""
    return f"{RECIPE_URL_BASE}/{recipe_id}"


class RecipePdfView(HomeAssistantView):
    """Liefert die Rezept-PDF aus Mealie aus."""

    url = RECIPE_URL_BASE + "/{recipe_id}"
    name = "api:wunschteller:rezept"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        """Ansicht anlegen; sie sucht sich bei jeder Anfrage den geladenen Eintrag."""
        self.hass = hass

    async def get(self, request: web.Request, recipe_id: str) -> web.StreamResponse:
        """PDF ausliefern."""
        entries = self.hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            return web.Response(status=HTTPStatus.SERVICE_UNAVAILABLE)
        entry = entries[0]
        if not _RECIPE_ID.match(recipe_id):
            return web.Response(status=HTTPStatus.BAD_REQUEST)

        data = entry.runtime_data.coordinator.data
        slug = data.catalog.slug_of(recipe_id) if data else None
        if not slug:
            return web.Response(status=HTTPStatus.NOT_FOUND)

        connection = mealie_connection(self.hass, entry)
        if connection is None:
            return web.Response(status=HTTPStatus.SERVICE_UNAVAILABLE)
        base, token, verify_ssl = connection
        session = async_get_clientsession(self.hass, verify_ssl=verify_ssl)
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        url = f"{base}/api/recipes/{quote(slug, safe='')}/exports/pdf"
        try:
            async with session.get(
                url, headers=headers, params={"include_images": "true"}, timeout=_TIMEOUT
            ) as response:
                if response.status == HTTPStatus.NOT_FOUND:
                    return web.Response(status=HTTPStatus.NOT_FOUND)
                if response.status != HTTPStatus.OK:
                    _LOGGER.debug("Mealie antwortet mit %s auf %s", response.status, url)
                    return web.Response(status=HTTPStatus.BAD_GATEWAY)
                if response.content_type != "application/pdf":
                    return web.Response(status=HTTPStatus.BAD_GATEWAY)
                if int(response.headers.get("Content-Length") or 0) > _MAX_BYTES:
                    return web.Response(status=HTTPStatus.BAD_GATEWAY)
                body = await response.read()
        except (ClientError, TimeoutError) as err:
            _LOGGER.debug("PDF nicht abrufbar (%s): %s", url, err)
            return web.Response(status=HTTPStatus.BAD_GATEWAY)
        file_name = re.sub(r"[^A-Za-z0-9._-]", "_", slug) + ".pdf"
        return web.Response(
            body=body,
            content_type="application/pdf",
            headers={
                "Content-Disposition": f'inline; filename="{file_name}"',
                "Cache-Control": "private, no-cache",
            },
        )
