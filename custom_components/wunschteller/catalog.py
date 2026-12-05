"""Katalog und Essensplan aus den Antworten der Mealie-Aktionen.

Reine Funktionen ohne Bezug zu Home Assistant. Sie nehmen die Antworten von
`mealie.get_recipes` und `mealie.get_mealplan` so, wie die Mealie-Integration
sie liefert (Python-Objekte aus `dataclasses.asdict`), und vertragen auch die
JSON-Form (Daten als Zeichenketten), falls eine Antwort über die Websocket-
Schnittstelle kam.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

ENTRY_LUNCH = "lunch"
ENTRY_SIDE = "side"


@dataclass(frozen=True, slots=True)
class Side:
    """Eine Beilage (Rezept mit dem Tag „Beilage“)."""

    recipe_id: str
    name: str
    image: str | None


@dataclass(frozen=True, slots=True)
class Dish:
    """Ein Hauptgericht."""

    recipe_id: str
    name: str
    image: str | None
    quick: bool
    categories: tuple[str, ...]
    side_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Catalog:
    """Alle Gerichte und Beilagen."""

    dishes: dict[str, Dish] = field(default_factory=dict)
    sides: dict[str, Side] = field(default_factory=dict)
    # Tags „Beilage: X“, zu denen es kein Beilagen-Rezept gibt: Tag -> Gerichte
    unknown_side_tags: dict[str, tuple[str, ...]] = field(default_factory=dict)
    # True, wenn die Antwort genau das Limit erreicht hat: dann fehlen vermutlich Rezepte.
    maybe_truncated: bool = False

    def image_of(self, recipe_id: str) -> str | None:
        """Bildschlüssel eines Gerichts oder einer Beilage."""
        if dish := self.dishes.get(recipe_id):
            return dish.image
        if side := self.sides.get(recipe_id):
            return side.image
        return None

    def knows(self, recipe_id: str) -> bool:
        """Gibt es dieses Rezept im Katalog?"""
        return recipe_id in self.dishes or recipe_id in self.sides

    def name_of(self, recipe_id: str) -> str | None:
        """Name eines Gerichts oder einer Beilage."""
        if dish := self.dishes.get(recipe_id):
            return dish.name
        if side := self.sides.get(recipe_id):
            return side.name
        return None


@dataclass(frozen=True, slots=True)
class PlanEntry:
    """Ein Eintrag im Mealie-Essensplan."""

    mealplan_id: int
    day: date
    entry_type: str
    recipe_id: str | None
    title: str | None


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


def _names(items: Iterable[Mapping[str, Any]] | None) -> list[str]:
    return [str(item["name"]) for item in items or () if item.get("name")]


def _enum_value(value: Any) -> str:
    return str(getattr(value, "value", value)).lower()


def _as_date(value: Any) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def parse_catalog(
    response: Mapping[str, Any],
    *,
    tag_quick: str,
    tag_side: str,
    tag_side_prefix: str,
    limit: int,
) -> Catalog:
    """Antwort von mealie.get_recipes in Gerichte und Beilagen aufteilen."""
    items: list[Mapping[str, Any]] = list(response.get("recipes", {}).get("items", []))
    quick = _norm(tag_quick)
    side_tag = _norm(tag_side)
    prefix = _norm(tag_side_prefix)

    sides: dict[str, Side] = {}
    mains: list[tuple[Mapping[str, Any], list[str]]] = []
    for item in items:
        recipe_id = item.get("recipe_id")
        name = item.get("name")
        if not recipe_id or not name:
            continue
        tags = _names(item.get("tags"))
        if side_tag in {_norm(tag) for tag in tags}:
            sides[str(recipe_id)] = Side(str(recipe_id), str(name), item.get("image") or None)
        else:
            mains.append((item, tags))

    side_by_name = {_norm(side.name): side.recipe_id for side in sides.values()}
    dishes: dict[str, Dish] = {}
    unknown: dict[str, list[str]] = {}
    for item, tags in mains:
        side_ids: list[str] = []
        is_quick = False
        for tag in tags:
            norm = _norm(tag)
            if norm == quick:
                is_quick = True
            elif prefix and norm.startswith(prefix):
                side_name = norm.removeprefix(prefix).strip()
                if side_id := side_by_name.get(side_name):
                    if side_id not in side_ids:
                        side_ids.append(side_id)
                else:
                    unknown.setdefault(tag.strip(), []).append(str(item["name"]))
        recipe_id = str(item["recipe_id"])
        dishes[recipe_id] = Dish(
            recipe_id=recipe_id,
            name=str(item["name"]),
            image=item.get("image") or None,
            quick=is_quick,
            categories=tuple(_names(item.get("categories"))),
            side_ids=tuple(side_ids),
        )

    return Catalog(
        dishes=dishes,
        sides=sides,
        unknown_side_tags={tag: tuple(names) for tag, names in sorted(unknown.items())},
        maybe_truncated=len(items) >= limit,
    )


def parse_mealplan(response: Mapping[str, Any]) -> list[PlanEntry]:
    """Antwort von mealie.get_mealplan in Einträge umwandeln, nach Datum sortiert."""
    entries: list[PlanEntry] = []
    for item in response.get("mealplan", []):
        recipe = item.get("recipe") or {}
        entries.append(
            PlanEntry(
                mealplan_id=int(item["mealplan_id"]),
                day=_as_date(item["mealplan_date"]),
                entry_type=_enum_value(item.get("entry_type", "")),
                recipe_id=str(recipe["recipe_id"]) if recipe.get("recipe_id") else None,
                title=item.get("title") or recipe.get("name") or None,
            )
        )
    entries.sort(key=lambda entry: (entry.day, entry.mealplan_id))
    return entries


@dataclass(frozen=True, slots=True)
class DayMeal:
    """Mittagessen eines Tages mit Beilage."""

    day: date
    recipe_id: str | None
    title: str
    side_id: str | None
    side_title: str | None


def lunch_on(entries: Iterable[PlanEntry], day: date) -> DayMeal | None:
    """Mittagessen und Beilage eines Tages; None, wenn nichts eingetragen ist."""
    lunch: PlanEntry | None = None
    side: PlanEntry | None = None
    for entry in entries:
        if entry.day != day:
            continue
        if entry.entry_type == ENTRY_LUNCH and lunch is None:
            lunch = entry
        elif entry.entry_type == ENTRY_SIDE and side is None:
            side = entry
    if lunch is None:
        return None
    return DayMeal(
        day=day,
        recipe_id=lunch.recipe_id,
        title=lunch.title or "",
        side_id=side.recipe_id if side else None,
        side_title=side.title if side else None,
    )


def last_cooked(entries: Iterable[PlanEntry], today: date) -> dict[str, date]:
    """Letztes Datum bis einschließlich heute, an dem es ein Gericht mittags gab."""
    result: dict[str, date] = {}
    for entry in entries:
        if entry.entry_type != ENTRY_LUNCH or not entry.recipe_id or entry.day > today:
            continue
        if entry.day > result.get(entry.recipe_id, date.min):
            result[entry.recipe_id] = entry.day
    return result


def planned_after(entries: Iterable[PlanEntry], today: date) -> dict[str, date]:
    """Nächstes Datum nach heute, an dem ein Gericht mittags fest geplant ist."""
    result: dict[str, date] = {}
    for entry in entries:
        if entry.entry_type != ENTRY_LUNCH or not entry.recipe_id or entry.day <= today:
            continue
        if entry.day < result.get(entry.recipe_id, date.max):
            result[entry.recipe_id] = entry.day
    return result
