"""Datenmodell von MealWish.

Gespeichert wird nur, was Mealie nicht kennt:

* die Wünsche der Kinder (offene und, für „Beliebt“, erfüllte aus dem Verlaufszeitraum),
* die geplanten Gerichte ohne Tag; Mealie kennt keine Einträge ohne Datum.

Ob ein Wunsch erfüllt ist, wird live aus dem Mealie-Speiseplan und den geplanten Gerichten
ohne Tag abgeleitet (siehe rules.is_open). Nur für vergangene Tage hält das nächtliche
Aufräumen das Datum am Wunsch fest, damit es auch nach dem abgerufenen Zeitraum bleibt.

Alle Klassen sind reine Daten ohne Bezug zu Home Assistant und lassen sich
deshalb ohne laufendes HA testen.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Self


def _d(value: str | None) -> date | None:
    return date.fromisoformat(value[:10]) if value else None


def _iso(value: date | datetime | None) -> str | None:
    return value.isoformat() if value else None


def side_list(value: Any) -> list[str]:
    """Beilagen als Liste ohne Leere und Doppelte; nimmt auch eine einzelne ID oder None."""
    if value is None or value == "":
        return []
    items = [value] if isinstance(value, str) else list(value)
    out: list[str] = []
    for item in items:
        if item and str(item) not in out:
            out.append(str(item))
    return out


@dataclass(slots=True)
class Wish:
    """Ein Wunsch eines Kindes."""

    uid: str
    person: str
    recipe_id: str
    # Beilagen in der gewählten Reihenfolge; beliebig viele, leer = egal.
    side_ids: list[str]
    created: datetime
    # Wunschtag: nur ein Hinweis für die Erwachsenen.
    day: date | None = None
    # Tag, an dem der Wunsch gekocht wurde; vom nächtlichen Aufräumen festgehalten.
    fulfilled_on: date | None = None

    def __post_init__(self) -> None:
        self.side_ids = side_list(self.side_ids)

    def to_dict(self) -> dict[str, Any]:
        """Für den Speicher."""
        return {
            "uid": self.uid,
            "person": self.person,
            "recipe_id": self.recipe_id,
            "side_ids": list(self.side_ids),
            "created": _iso(self.created),
            "day": _iso(self.day),
            "fulfilled_on": _iso(self.fulfilled_on),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        """Aus dem Speicher."""
        return cls(
            uid=data["uid"],
            person=data["person"],
            recipe_id=data["recipe_id"],
            side_ids=side_list(data.get("side_ids")),
            created=datetime.fromisoformat(data["created"]),
            day=_d(data.get("day")),
            fulfilled_on=_d(data.get("fulfilled_on")),
        )


@dataclass(slots=True)
class PlannedMeal:
    """Ein Gericht, das Erwachsene ohne Tag geplant haben."""

    uid: str
    recipe_id: str
    created: datetime
    # Beilagen, die ein Erwachsener beim Planen gewählt hat.
    side_ids: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.side_ids = side_list(self.side_ids)

    def to_dict(self) -> dict[str, Any]:
        """Für den Speicher."""
        return {
            "uid": self.uid,
            "recipe_id": self.recipe_id,
            "created": _iso(self.created),
            "side_ids": list(self.side_ids),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        """Aus dem Speicher."""
        return cls(
            uid=data["uid"],
            recipe_id=data["recipe_id"],
            created=datetime.fromisoformat(data["created"]),
            side_ids=side_list(data.get("side_ids")),
        )


@dataclass(slots=True)
class PlanningState:
    """Gesamter gespeicherter Zustand."""

    wishes: list[Wish] = field(default_factory=list)
    planned: list[PlannedMeal] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Für den Speicher."""
        return {
            "wishes": [wish.to_dict() for wish in self.wishes],
            "planned": [meal.to_dict() for meal in self.planned],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> Self:
        """Aus dem Speicher; leerer Zustand, wenn noch nichts gespeichert ist."""
        if not data:
            return cls()
        return cls(
            wishes=[Wish.from_dict(item) for item in data.get("wishes", [])],
            planned=[PlannedMeal.from_dict(item) for item in data.get("planned", [])],
        )

    def copy(self) -> PlanningState:
        """Tiefe Kopie über die Speicherform; so bleibt das Original bei Fehlern unberührt."""
        return PlanningState.from_dict(self.to_dict())

    def remove_person(self, person: str) -> None:
        """Entfernt alle Wünsche eines Kindes, das nicht mehr eingerichtet ist."""
        self.wishes = [wish for wish in self.wishes if wish.person != person]
