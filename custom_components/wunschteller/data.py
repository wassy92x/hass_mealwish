"""Laufzeitdaten eines Konfigurationseintrags."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry

from .coordinator import MealieCoordinator
from .image_proxy import AccessTokens, ImageCache
from .store import PlanningStore

if TYPE_CHECKING:
    from .manager import PlanningManager


@dataclass(slots=True)
class WunschtellerData:
    """Was die Plattformen, Aktionen und die Bild-Durchleitung zur Laufzeit brauchen."""

    store: PlanningStore
    mealie_entry_id: str
    coordinator: MealieCoordinator
    image_tokens: AccessTokens = field(default_factory=AccessTokens)
    image_cache: ImageCache = field(default_factory=ImageCache)
    # Gruppe in Mealie für Links auf Rezeptseiten; wird beim ersten Abruf ermittelt.
    mealie_group: str | None = None
    # Wird direkt nach dem Anlegen gesetzt (braucht den Eintrag selbst).
    manager: PlanningManager = field(init=False)


type WunschtellerConfigEntry = ConfigEntry[WunschtellerData]
