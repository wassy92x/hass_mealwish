"""Anzeigenamen der Personen: nur der Vorname, der Nachname erscheint nirgends."""

from __future__ import annotations

from homeassistant.core import HomeAssistant


def first_name(hass: HomeAssistant, person: str) -> str:
    """Vorname aus dem Namen der Person, sonst aus ihrer Entitäts-ID."""
    state = hass.states.get(person)
    name = str(state.attributes.get("friendly_name") or "").strip() if state else ""
    if name:
        return name.split()[0]
    object_id = person.split(".", 1)[-1]
    return object_id.split("_", 1)[0].capitalize() or object_id
