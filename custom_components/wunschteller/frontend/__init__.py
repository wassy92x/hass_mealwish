"""Die Karte wunschteller-card im Frontend anmelden.

Die Integration liefert die Datei selbst aus und meldet sie als zusätzliches
Modul an. Eine Dashboard-Ressource von Hand ist deshalb nicht nötig. Die Adresse
trägt einen Prüfwert des Dateiinhalts: Nach einem Update lädt der Browser die
neue Karte, ohne dass jemand den Zwischenspeicher leeren muss.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant

CARD_FILE = Path(__file__).parent / "wunschteller-card.js"
CARD_URL = "/wunschteller/wunschteller-card.js"


def _fingerprint() -> str:
    return hashlib.sha256(CARD_FILE.read_bytes()).hexdigest()[:12]


async def async_register_card(hass: HomeAssistant) -> str:
    """Datei ausliefern und als Modul anmelden; gibt die angemeldete Adresse zurück."""
    version = await hass.async_add_executor_job(_fingerprint)
    # Ohne Zwischenspeicher-Header: Die Adresse ändert sich ohnehin mit jedem Update.
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(CARD_FILE), cache_headers=False)]
    )
    url = f"{CARD_URL}?v={version}"
    add_extra_js_url(hass, url)
    return url
