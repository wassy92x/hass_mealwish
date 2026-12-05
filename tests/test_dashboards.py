"""Das mitgelieferte Dashboard passt zur Karte und zu den Mealie-Kalendern."""

from __future__ import annotations

import pathlib
from typing import Any

import yaml

DASHBOARD = pathlib.Path(__file__).parent.parent / "dashboards" / "essen.yaml"


def _cards(card: dict[str, Any]) -> list[dict[str, Any]]:
    return [card, *(c for child in card.get("cards", []) for c in _cards(child))]


def test_one_dashboard_two_views() -> None:
    """Erste Ansicht zum Wünschen (Startseite des Tablets), zweite zum Planen."""
    config = yaml.safe_load(DASHBOARD.read_text(encoding="utf-8"))
    wishes, plan = config["views"]
    assert (wishes["path"], plan["path"]) == ("wuenschen", "plan")

    for view, modus in ((wishes, "kinder"), (plan, "erwachsene")):
        assert view["type"] == "panel"
        assert len(view["cards"]) == 1
        cards = _cards(view["cards"][0])
        assert [c["modus"] for c in cards if c["type"] == "custom:wunschteller-card"] == [modus]

    calendars = [c for c in _cards(plan["cards"][0]) if c["type"] == "calendar"]
    assert calendars[0]["entities"] == ["calendar.mealie_mittagessen", "calendar.mealie_beilage"]
    assert not [c for c in _cards(wishes["cards"][0]) if c["type"] == "calendar"]
