"""Texte, die die Integration selbst zusammensetzt (To-do-Beschreibungen, Sensorzustand).

Die Sprache folgt der Systemsprache von Home Assistant. Fehlt sie hier, gilt Englisch.
Feste Texte wie Namen, Formulare und Fehlermeldungen stehen in translations/*.json.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

from homeassistant.core import HomeAssistant

FALLBACK = "en"

TEXTS: dict[str, dict[str, str]] = {
    "en": {
        "and": "and",
        "with": "with {sides}",
        "meal_with": "{meal} with {sides}",
        "weekdays": "Mon,Tue,Wed,Thu,Fri,Sat,Sun",
        "short_day": "{weekday} {month}/{day}",
        "lost_meal": "No longer in Mealie",
    },
    "de": {
        "and": "und",
        "with": "mit {sides}",
        "meal_with": "{meal} mit {sides}",
        "weekdays": "Mo,Di,Mi,Do,Fr,Sa,So",
        "short_day": "{weekday} {day}.{month}.",
        "lost_meal": "Nicht mehr in Mealie",
    },
}


def language(hass: HomeAssistant) -> str:
    """Systemsprache, z. B. „de“ aus „de-AT“; Englisch, wenn es sie hier nicht gibt."""
    lang = str(hass.config.language or FALLBACK).replace("_", "-").split("-", 1)[0].lower()
    return lang if lang in TEXTS else FALLBACK


def text(hass: HomeAssistant, key: str, **values: object) -> str:
    """Text in der Systemsprache mit eingesetzten Werten."""
    template = TEXTS[language(hass)].get(key) or TEXTS[FALLBACK][key]
    return template.format(**values)


def join_names(hass: HomeAssistant, names: Iterable[str | None]) -> str:
    """„A“, „A und B“, „A, B und C“ in der Systemsprache."""
    items = [name for name in names if name]
    if len(items) <= 1:
        return "".join(items)
    return f"{', '.join(items[:-1])} {text(hass, 'and')} {items[-1]}"


def short_day(hass: HomeAssistant, day: date) -> str:
    """Kurzes Datum wie in der Karte, z. B. „Mi 9.12.“ oder „Wed 12/9“."""
    weekday = text(hass, "weekdays").split(",")[day.weekday()]
    return text(hass, "short_day", weekday=weekday, day=day.day, month=day.month)
