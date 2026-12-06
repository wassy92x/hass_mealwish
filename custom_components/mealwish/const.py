"""Konstanten der Integration MealWish."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "mealwish"
NAME: Final = "MealWish for Mealie"

# Speicher
STORAGE_VERSION: Final = 1
STORAGE_KEY: Final = DOMAIN

# Daten des Konfigurationseintrags (ändern sich praktisch nie)
CONF_MEALIE_ENTRY_ID: Final = "mealie_entry_id"

# Optionen (unter „Konfigurieren“ änderbar)
CONF_KIDS: Final = "kids"
CONF_ADULTS: Final = "adults"
# Optional: interne Mealie-Adresse für die Bild-Durchleitung, falls sie sich nicht
# aus der Mealie-Integration lesen lässt.
CONF_MEALIE_URL: Final = "mealie_url"
CONF_MEALIE_EXTERNAL_URL: Final = "mealie_external_url"
CONF_ABSENCE_FROM: Final = "absence_from"
CONF_ABSENCE_TO: Final = "absence_to"
CONF_TAG_QUICK: Final = "tag_quick"
CONF_TAG_SIDE: Final = "tag_side"
CONF_TAG_SIDE_PREFIX: Final = "tag_side_prefix"
CONF_MAX_WISHES: Final = "max_wishes"
CONF_MAX_ELABORATE: Final = "max_elaborate"
CONF_MAX_QUICK: Final = "max_quick"
# Woran ein einfaches Gericht erkannt wird: Dauer, Tag oder beides (dann müssen beide passen).
CONF_QUICK_CRITERIA: Final = "quick_criteria"
CONF_QUICK_MINUTES: Final = "quick_minutes"
QUICK_BY_DURATION: Final = "duration"
QUICK_BY_TAG: Final = "tag"
QUICK_CRITERIA: Final = (QUICK_BY_DURATION, QUICK_BY_TAG)
CONF_BLOCK_DAYS: Final = "block_days"
CONF_WINDOW_DAYS: Final = "window_days"
CONF_HISTORY_DAYS: Final = "history_days"
# Abgleich mit Mealie: Speiseplan alle n Minuten, Rezeptkatalog und nächtliche Arbeiten zur Uhrzeit.
CONF_UPDATE_MINUTES: Final = "update_minutes"
CONF_CATALOG_TIME: Final = "catalog_time"
CONF_REPLAN_TIME: Final = "replan_time"
CONF_CLEANUP_TIME: Final = "cleanup_time"

DEFAULT_TAG_QUICK: Final = "Schnell"
DEFAULT_TAG_SIDE: Final = "Beilage"
DEFAULT_TAG_SIDE_PREFIX: Final = "Beilage: "
DEFAULT_MAX_WISHES: Final = 7
DEFAULT_MAX_ELABORATE: Final = 2
DEFAULT_MAX_QUICK: Final = 7
DEFAULT_QUICK_CRITERIA: Final = (QUICK_BY_DURATION,)
DEFAULT_QUICK_MINUTES: Final = 30
DEFAULT_BLOCK_DAYS: Final = 14
DEFAULT_WINDOW_DAYS: Final = 7
DEFAULT_HISTORY_DAYS: Final = 180
DEFAULT_UPDATE_MINUTES: Final = 15
DEFAULT_CATALOG_TIME: Final = "03:00:00"
DEFAULT_REPLAN_TIME: Final = "00:05:00"
DEFAULT_CLEANUP_TIME: Final = "03:15:00"

DEFAULT_OPTIONS: Final[dict[str, object]] = {
    CONF_TAG_QUICK: DEFAULT_TAG_QUICK,
    CONF_TAG_SIDE: DEFAULT_TAG_SIDE,
    CONF_TAG_SIDE_PREFIX: DEFAULT_TAG_SIDE_PREFIX,
    CONF_MAX_WISHES: DEFAULT_MAX_WISHES,
    CONF_MAX_QUICK: DEFAULT_MAX_QUICK,
    CONF_MAX_ELABORATE: DEFAULT_MAX_ELABORATE,
    CONF_QUICK_CRITERIA: list(DEFAULT_QUICK_CRITERIA),
    CONF_QUICK_MINUTES: DEFAULT_QUICK_MINUTES,
    CONF_BLOCK_DAYS: DEFAULT_BLOCK_DAYS,
    CONF_WINDOW_DAYS: DEFAULT_WINDOW_DAYS,
    CONF_HISTORY_DAYS: DEFAULT_HISTORY_DAYS,
    CONF_UPDATE_MINUTES: DEFAULT_UPDATE_MINUTES,
    CONF_CATALOG_TIME: DEFAULT_CATALOG_TIME,
    CONF_REPLAN_TIME: DEFAULT_REPLAN_TIME,
    CONF_CLEANUP_TIME: DEFAULT_CLEANUP_TIME,
}

# Grenzen für die Eingabefelder
LIMITS: Final[dict[str, tuple[int, int]]] = {
    CONF_MAX_WISHES: (1, 20),
    CONF_MAX_QUICK: (0, 20),
    CONF_MAX_ELABORATE: (0, 20),
    CONF_QUICK_MINUTES: (5, 240),
    CONF_BLOCK_DAYS: (0, 60),
    CONF_WINDOW_DAYS: (1, 14),
    CONF_HISTORY_DAYS: (30, 365),
    CONF_UPDATE_MINUTES: (1, 240),
}

MEALIE_DOMAIN: Final = "mealie"
PERSON_DOMAIN: Final = "person"
INPUT_DATETIME_DOMAIN: Final = "input_datetime"

# Abruf aus Mealie
RECIPE_LIMIT: Final = 500
PLAN_DAYS_AHEAD: Final = 30
# So viele Tage kann die Speiseplan-Karte höchstens zeigen.
CARD_DAYS_MAX: Final = 14

# Liste der geplanten Gerichte.
WINDOW_ENTITY_ID: Final = "todo.planned_meals"

# Reparatur-Hinweise
ISSUE_MEALIE_UNAVAILABLE: Final = "mealie_unavailable"
ISSUE_UNKNOWN_SIDE_TAGS: Final = "unknown_side_tags"
ISSUE_RECIPE_LIMIT: Final = "recipe_limit"

# Bild-Durchleitung
IMAGE_URL_BASE: Final = "/api/mealwish/image"
IMAGE_SIZES: Final[dict[str, str]] = {"small": "min-original.webp", "large": "original.webp"}
IMAGE_CACHE_SIZE: Final = 300
IMAGE_TOKEN_INTERVAL: Final = timedelta(minutes=5)
