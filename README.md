# MealWish for Mealie – Essensplanung für Home Assistant

Kinder wünschen sich Gerichte aus Mealie, Erwachsene legen fest und kochen. Fair über
Wartezeiten, mit einem rollierenden Speiseplan für die nächsten Tage und Bildern aus Mealie.

## Was dabei ist

- **Integration** `custom_components/mealwish`
  - To-do-Liste je Kind (`todo.wishes_<person>`, `<person>` = ID der Person ohne `person.`) und die geplanten Gerichte (`todo.planned_dishes`)
  - `sensor.mealwish_meal_today` (Essen heute) mit Bild
  - `sensor.wishes_left_<person>` (Wünsche übrig) je Kind: freie Wünsche, davon einfach und aufwendig
  - Sensoren und To-do-Listen zeigen das Icon `mdi:food-fork-drink`
  - Aktionen `mealwish.wish`, `plan_dish`, `cook_today`, `clear_day`, `move_dish`, `get_catalog`
  - Geräte-Auslöser „Gericht kommt zu den geplanten Gerichten“, „Wunsch erfüllt“, „Heute gekocht“
  - Bild- und Rezept-Durchleitung von Mealie über Home Assistant (Rezept als PDF, ab Mealie 3.31)
  - Nach einem Neustart, auch nach Tagen ohne Home Assistant, gleicht die Integration sofort mit
    Mealie ab: Was in der Pause in Mealie eingetragen wurde, erfüllt passende Wünsche, und
    vergangene Wunschtage werden geleert.
- **Karten**, die die Integration selbst im Frontend anmeldet:
  - `custom:mealwish-card` mit `mode: kids` (Wünschen) oder `mode: adults` (Festlegen und Kochen)
  - `custom:mealwish-plan-card`: der Speiseplan der nächsten Tage; mit `days: 10`
    (1–14) lässt sich in der Karte wählen, wie viele Tage sie zeigt. Die Tage unterstützen
    `tap_action`, `hold_action` und `double_tap_action` wie die Standard-Karten (siehe unten).
    Erwachsene können dort ein Gericht auf einen anderen freien Tag oder ohne Tag zu den
    geplanten Gerichten verschieben oder streichen. Die Leiste beginnt mit heute; der Knopf
    „Früher“ am linken Rand blendet die letzten 7 Tage ein. Auch deren Gerichte können
    Erwachsene noch verschieben. Darunter stehen die geplanten Gerichte ohne Tag: ein Tipp
    ordnet ein Gericht einem Tag zu, die Icon-Knöpfe haken es als heute gekocht ab oder
    entfernen es. Wünsche gelten erst als geplant, wenn ein Erwachsener sie festlegt; bis
    dahin kann ein Kind seinen Wunsch jederzeit zurücknehmen, indem es ihn in der
    Kinder-Karte noch einmal antippt. Mit `view: read_only` (in den Karteneinstellungen „Nur ansehen“) zeigt die
    Karte auch Erwachsenen keine Knöpfe zum Ändern; Standard ist `edit`. Eine Überschrift
    setzt `title`.
  - Ein Tipp auf das „i“ eines Gerichts öffnet das Rezept als PDF in einem Popup, mit Link
    auf die Rezeptseite in Mealie
  - Sprache: Karten, Editor und selbst erzeugte Texte gibt es auf Deutsch und Englisch.
    Die Karten folgen der Sprache des Benutzers, Beschreibungen in To-do-Listen und der
    Sensorzustand der Systemsprache; fehlt eine Sprache, gilt Englisch.
- **Blaupausen** in `blueprints/automation/mealwish`: Push bei neu geplantem Gericht,
  Erinnerung, Ansage
- **Dashboard** `dashboards/essen.yaml` mit den Ansichten „Wünschen“ und „Planen“,
  Anleitung in [dashboards/ANLEITUNG.md](dashboards/ANLEITUNG.md)

## Voraussetzungen

- Home Assistant 2026.10 oder neuer (getestet mit 2026.10.4)
- Mealie mit der offiziellen Mealie-Integration in Home Assistant
- Personen für alle Kinder und Erwachsenen; Erwachsene mit Home-Assistant-Benutzer
- Für das Küchen-Tablet optional Browser Mod

## Installation

**HACS:** HACS → Menü ⋮ → „Benutzerdefinierte Repositories“ →
`https://github.com/wassy92x/hass_mealwish`, Typ „Integration“. Danach „MealWish for Mealie“
herunterladen und Home Assistant neu starten. Oder direkt:

[![In HACS öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=wassy92x&repository=hass_mealwish&category=integration)

**Von Hand:** Den Ordner `custom_components/mealwish` nach
`/config/custom_components/mealwish` kopieren und Home Assistant neu starten.

## Einrichtung

Einstellungen → Geräte & Dienste → „Integration hinzufügen“ → „MealWish for Mealie“:

- Mealie-Integration
- Kinder und Erwachsene
- Mealie-Adresse für Bilder (so, wie Home Assistant Mealie erreicht)

Unter „Konfigurieren“ lassen sich ändern:

- Personen, Abwesenheits-Helfer, interne Mealie-Adresse für Bilder, externe Mealie-Adresse
  für den Link „In Mealie öffnen“ (leer: Adresse der Mealie-Integration)
- Zeitraum der geplanten Gerichte, offene Wünsche je Kind, davon höchstens einfache und aufwendige
- Woran ein einfaches Gericht erkannt wird: an der Dauer (Höchstdauer in Minuten), am Tag
  oder an beidem; mindestens eins muss gewählt sein, bei beiden müssen beide passen.
  Rezepte ohne lesbare Dauer in Mealie gelten als aufwendig.
- Sperre nach dem Kochen und Zeitraum für „Beliebt“ (Vorgabe 180 Tage)
- Tags für Beilagen

Danach das Dashboard nach [dashboards/ANLEITUNG.md](dashboards/ANLEITUNG.md) anlegen und
die Blaupausen importieren:

- [Push, wenn ein Gericht zu den geplanten Gerichten kommt](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2Fwassy92x%2Fhass_mealwish%2Fmain%2Fblueprints%2Fautomation%2Fmealwish%2Fdish_planned.yaml)
- [Erinnerung, wenn heute nichts eingetragen ist](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2Fwassy92x%2Fhass_mealwish%2Fmain%2Fblueprints%2Fautomation%2Fmealwish%2Freminder.yaml)
- [Ansage „Heute gibt es …“](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2Fwassy92x%2Fhass_mealwish%2Fmain%2Fblueprints%2Fautomation%2Fmealwish%2Fannouncement.yaml)

## Interaktionen der Speiseplan-Karte

Ohne eigene `tap_action` öffnet ein Tipp auf einen Tag das Rezept. Mit Aktionen lassen sich
Datum und Gericht des Tages weitergeben: In allen Texten der Aktion werden
`{{ date }}` (z. B. 2026-12-06), `{{ recipe_id }}`, `{{ dish }}`, `{{ side_ids }}` und
`{{ sides }}` ersetzt. Ein Gericht kann beliebig viele Beilagen haben: `{{ side_ids }}`
enthält dann die IDs mit Komma getrennt, `{{ sides }}` die Namen („Pommes und Reis“). Steht ein Platzhalter allein in einem Wert und ist an dem Tag leer,
fällt der Wert weg; so ist die Rezept-ID optional.

```yaml
type: custom:mealwish-plan-card
days: 7
tap_action:
  action: perform-action
  perform_action: script.essen_tag
  data:
    date: "{{ date }}"
    recipe_id: "{{ recipe_id }}"
hold_action:
  action: navigate
  navigation_path: /essen/plan?tag={{ date }}
```

Die Aktionen führt Home Assistant selbst aus, mit allem, was die Standard-Karten können
(auch `confirmation`). Der Knopf „Streichen“ löst keine Aktion aus.

## Entwicklung

Home Assistant läuft nur unter Linux. Unter Linux oder macOS:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest
```

Unter Windows im Docker-Container:

```bash
docker run --rm -v "$PWD:/src:ro" python:3.14 bash -c \
  "cp -r /src/. /work && cd /work && pip install -q -r requirements_test.txt && pytest -p no:cacheprovider"
```

Die Tests nutzen nur frei erfundene Daten.

## Lizenz

[MIT](LICENSE)
