"""Speicher des Wunschtellers mit einer einzigen Stelle für Änderungen.

Alle Änderungen – aus Karte, To-do-Listen, Aktionen oder Zeitplänen – laufen
durch `PlanningStore.async_update`. Dort gilt:

* Eine Änderung nach der anderen (asyncio.Lock).
* Erst prüfen, dann ändern: Die Änderung arbeitet auf einer Kopie. Wirft sie
  einen Fehler, bleibt der gespeicherte Zustand unverändert.
* Nach jeder erfolgreichen Änderung werden alle Zuhörer benachrichtigt, damit
  To-do-Listen und Sensoren neu geschrieben werden.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
from collections.abc import Awaitable, Callable

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.storage import Store

from .const import STORAGE_KEY, STORAGE_VERSION
from .models import PlanningState

_LOGGER = logging.getLogger(__name__)


class PlanningStore:
    """Hält den Zustand im Speicher und auf der Platte."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Speicher anlegen; geladen wird mit async_load."""
        self._hass = hass
        self._store: Store[dict] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._state = PlanningState()
        self._lock = asyncio.Lock()
        self._listeners: list[Callable[[], None]] = []

    @property
    def state(self) -> PlanningState:
        """Aktueller Zustand, nur lesen. Ändern ausschließlich über async_update."""
        return self._state

    async def async_load(self) -> None:
        """Zustand von der Platte laden."""
        self._state = PlanningState.from_dict(await self._store.async_load())

    async def async_update[T](self, mutation: Callable[[PlanningState], Awaitable[T] | T]) -> T:
        """Eine Änderung ausführen, speichern und Zuhörer benachrichtigen.

        mutation bekommt eine Kopie des Zustands und darf sie verändern. Sie darf
        auch async sein, z. B. um zuerst Mealie aufzurufen. Wirft sie, wird nichts
        übernommen.
        """
        async with self._lock:
            draft = self._state.copy()
            result = mutation(draft)
            if inspect.isawaitable(result):
                result = await result
            data = draft.to_dict()
            # Nichts geändert (z. B. Abgleich ohne Neuigkeiten): nicht schreiben.
            if data == self._state.to_dict():
                return result  # type: ignore[return-value]
            await self._store.async_save(data)
            self._state = draft
        self._notify()
        return result  # type: ignore[return-value]

    async def async_remove(self) -> None:
        """Gespeicherte Daten löschen (beim Entfernen der Integration)."""
        await self._store.async_remove()

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        """Zuhörer für Änderungen anmelden; gibt eine Abmeldefunktion zurück."""
        self._listeners.append(listener)

        @callback
        def remove() -> None:
            self._listeners.remove(listener)

        return remove

    @callback
    def _notify(self) -> None:
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:  # Ein fehlerhafter Zuhörer darf die anderen nicht aufhalten.
                _LOGGER.exception("Fehler beim Aktualisieren nach einer Änderung")
