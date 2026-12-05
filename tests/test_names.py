"""Anzeigenamen: nur der Vorname."""

from __future__ import annotations

from homeassistant.core import HomeAssistant

from custom_components.wunschteller.names import first_name


async def test_first_name(hass: HomeAssistant) -> None:
    """Vorname aus dem Namen, sonst aus der Entitäts-ID."""
    hass.states.async_set("person.a", "home", {"friendly_name": "Mia Muster"})
    hass.states.async_set("person.b", "home", {"friendly_name": "  Ben  "})
    assert first_name(hass, "person.a") == "Mia"
    assert first_name(hass, "person.b") == "Ben"
    assert first_name(hass, "person.lea_lustig") == "Lea"
