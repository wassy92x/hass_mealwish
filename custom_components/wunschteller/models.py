"""Datenmodell des Wunschtellers.

Der Speicher der Integration ist die einzige Quelle für Wünsche, Wartezeiten
und das Fenster. To-do-Listen und Sensoren werden später daraus abgeleitet.
Feste Gerichte mit Tag stehen nur in Mealie; hier wird nur vermerkt, welche
Wünsche durch welchen Mealie-Eintrag erfüllt wurden, damit Streichen sie
zurückgeben kann.

Alle Klassen sind reine Daten ohne Bezug zu Home Assistant und lassen sich
deshalb ohne laufendes HA testen.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any, Self


class WishStatus(StrEnum):
    """Zustand eines Wunsches."""

    OPEN = "open"
    FULFILLED = "fulfilled"


class SlotType(StrEnum):
    """Art eines Platzes im Fenster."""

    WEEKDAY = "weekday"
    WEEKEND = "weekend"


class Origin(StrEnum):
    """Warum ein Gericht im Fenster steht."""

    FIXED = "fixed"
    WISH = "wish"
    IDEA = "idea"


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _d(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _iso(value: date | datetime | None) -> str | None:
    return value.isoformat() if value else None


@dataclass(slots=True)
class Wish:
    """Ein Wunsch eines Kindes."""

    uid: str
    person: str
    recipe_id: str
    side_id: str | None
    created: datetime
    status: WishStatus = WishStatus.OPEN
    fulfilled_at: datetime | None = None
    # Wartebeginn des Kindes vor der Erfüllung; Streichen stellt ihn wieder her.
    previous_wait_start: datetime | None = None
    # Wodurch erfüllt: uid eines Fenster-Eintrags oder "mealie:<id>".
    fulfilled_by: str | None = None
    # Wunschtag: nur ein Hinweis für die Erwachsenen, ohne Einfluss auf die Planung.
    day: date | None = None

    def to_dict(self) -> dict[str, Any]:
        """Für den Speicher."""
        return {
            "uid": self.uid,
            "person": self.person,
            "recipe_id": self.recipe_id,
            "side_id": self.side_id,
            "created": _iso(self.created),
            "status": self.status.value,
            "fulfilled_at": _iso(self.fulfilled_at),
            "previous_wait_start": _iso(self.previous_wait_start),
            "fulfilled_by": self.fulfilled_by,
            "day": _iso(self.day),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        """Aus dem Speicher."""
        return cls(
            uid=data["uid"],
            person=data["person"],
            recipe_id=data["recipe_id"],
            side_id=data.get("side_id"),
            created=datetime.fromisoformat(data["created"]),
            status=WishStatus(data.get("status", WishStatus.OPEN)),
            fulfilled_at=_dt(data.get("fulfilled_at")),
            previous_wait_start=_dt(data.get("previous_wait_start")),
            fulfilled_by=data.get("fulfilled_by"),
            day=_d(data.get("day")),
        )


@dataclass(slots=True)
class SideChoice:
    """Beilage, die ein Kind zu einem Gericht im Fenster gewählt hat."""

    person: str
    side_id: str | None


@dataclass(slots=True)
class WindowEntry:
    """Ein Gericht im Fenster (noch ohne Tag)."""

    uid: str
    recipe_id: str
    origin: Origin
    slot_type: SlotType
    created: datetime
    # Wünsche, die dieses Gericht trägt (bei Origin.WISH) oder erfüllt hat (Origin.FIXED).
    wish_uids: list[str] = field(default_factory=list)
    sides: list[SideChoice] = field(default_factory=list)
    # Beilage, die ein Erwachsener beim Festlegen gewählt hat.
    fixed_side_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Für den Speicher."""
        return {
            "uid": self.uid,
            "recipe_id": self.recipe_id,
            "origin": self.origin.value,
            "slot_type": self.slot_type.value,
            "created": _iso(self.created),
            "wish_uids": list(self.wish_uids),
            "sides": [asdict(side) for side in self.sides],
            "fixed_side_id": self.fixed_side_id,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        """Aus dem Speicher."""
        return cls(
            uid=data["uid"],
            recipe_id=data["recipe_id"],
            origin=Origin(data["origin"]),
            slot_type=SlotType(data["slot_type"]),
            created=datetime.fromisoformat(data["created"]),
            wish_uids=list(data.get("wish_uids", [])),
            sides=[SideChoice(**side) for side in data.get("sides", [])],
            fixed_side_id=data.get("fixed_side_id"),
        )


@dataclass(slots=True)
class Suppression:
    """Ein gestrichenes Gericht, das bis zu einem Datum nicht wieder ins Fenster kommt.

    person ist gesetzt, wenn ein Kinderwunsch gestrichen wurde, sonst None (Idee).
    """

    recipe_id: str
    person: str | None
    until: date

    def to_dict(self) -> dict[str, Any]:
        """Für den Speicher."""
        return {"recipe_id": self.recipe_id, "person": self.person, "until": _iso(self.until)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        """Aus dem Speicher."""
        until = _d(data["until"])
        assert until is not None
        return cls(recipe_id=data["recipe_id"], person=data.get("person"), until=until)


@dataclass(slots=True)
class PlanLink:
    """Verknüpft einen festen Mealie-Eintrag mit den Wünschen, die er erfüllt hat."""

    mealplan_id: int
    day: date
    recipe_id: str
    wish_uids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Für den Speicher."""
        return {
            "mealplan_id": self.mealplan_id,
            "day": _iso(self.day),
            "recipe_id": self.recipe_id,
            "wish_uids": list(self.wish_uids),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Self:
        """Aus dem Speicher."""
        day = _d(data["day"])
        assert day is not None
        return cls(
            mealplan_id=int(data["mealplan_id"]),
            day=day,
            recipe_id=data["recipe_id"],
            wish_uids=list(data.get("wish_uids", [])),
        )


@dataclass(slots=True)
class PlanningState:
    """Gesamter gespeicherter Zustand."""

    wishes: list[Wish] = field(default_factory=list)
    # Wartebeginn je Kind (person entity_id -> Zeitpunkt des letzten erfüllten Wunsches).
    wait_start: dict[str, datetime] = field(default_factory=dict)
    window: list[WindowEntry] = field(default_factory=list)
    suppressions: list[Suppression] = field(default_factory=list)
    plan_links: list[PlanLink] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Für den Speicher."""
        return {
            "wishes": [wish.to_dict() for wish in self.wishes],
            "wait_start": {person: _iso(ts) for person, ts in self.wait_start.items()},
            "window": [entry.to_dict() for entry in self.window],
            "suppressions": [item.to_dict() for item in self.suppressions],
            "plan_links": [link.to_dict() for link in self.plan_links],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> Self:
        """Aus dem Speicher; leerer Zustand, wenn noch nichts gespeichert ist."""
        if not data:
            return cls()
        return cls(
            wishes=[Wish.from_dict(item) for item in data.get("wishes", [])],
            wait_start={
                person: datetime.fromisoformat(ts)
                for person, ts in data.get("wait_start", {}).items()
                if ts
            },
            window=[WindowEntry.from_dict(item) for item in data.get("window", [])],
            suppressions=[Suppression.from_dict(item) for item in data.get("suppressions", [])],
            plan_links=[PlanLink.from_dict(item) for item in data.get("plan_links", [])],
        )

    def copy(self) -> PlanningState:
        """Tiefe Kopie über die Speicherform; so bleibt das Original bei Fehlern unberührt."""
        return PlanningState.from_dict(self.to_dict())

    def remove_person(self, person: str) -> None:
        """Entfernt alle Daten eines Kindes, das nicht mehr eingerichtet ist."""
        removed = {wish.uid for wish in self.wishes if wish.person == person}
        self.wishes = [wish for wish in self.wishes if wish.person != person]
        self.wait_start.pop(person, None)
        self.suppressions = [item for item in self.suppressions if item.person != person]
        for link in self.plan_links:
            link.wish_uids = [uid for uid in link.wish_uids if uid not in removed]
        kept: list[WindowEntry] = []
        for entry in self.window:
            entry.sides = [side for side in entry.sides if side.person != person]
            entry.wish_uids = [uid for uid in entry.wish_uids if uid not in removed]
            # Ein Wunsch-Eintrag ohne Wünsche hat keinen Grund mehr, im Fenster zu stehen.
            if entry.origin is Origin.WISH and not entry.wish_uids:
                continue
            kept.append(entry)
        self.window = kept
