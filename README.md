# MealWish for Mealie – meal planning for Home Assistant

Kids wish for meals from Mealie, adults decide and cook. Fair about waiting times, with a
rolling meal plan for the next days and pictures from Mealie.

## What's included

- **Integration** `custom_components/mealwish`
  - A to-do list per kid (`todo.wishes_<person>`, `<person>` = the person's ID without
    `person.`) and the planned meals (`todo.planned_meals`)
  - `sensor.mealwish_meal_today` (meal today) with picture
  - `sensor.wishes_left_<person>` (wishes left) per kid: free wishes, of which easy and elaborate
  - Sensors and to-do lists show the icon `mdi:food-fork-drink`
  - Actions `mealwish.wish`, `plan_meal`, `cook_today`, `clear_day`, `move_meal`, `get_catalog`
  - Device triggers “Meal added to the planned meals”, “Wish fulfilled”, “Cooked today”
  - Pictures and recipes from Mealie passed through Home Assistant (recipe as PDF, Mealie 3.31
    or newer)
  - After a restart, even after days without Home Assistant, the integration syncs with Mealie
    right away: whatever was entered in Mealie during the break fulfils matching wishes, and
    past wish days are cleared.
- **Cards** that the integration registers in the frontend itself:
  - `custom:mealwish-card` with `mode: kids` (wishing) or `mode: adults` (deciding and cooking)
  - `custom:mealwish-plan-card`: the meal plan for the next days; `days: 10` (1–14) sets how
    many days the card shows. The days support `tap_action`, `hold_action` and
    `double_tap_action` like the standard cards (see below). Adults can move a meal to another
    free day or, without a day, to the planned meals, or remove it. The strip starts with
    today; the “Earlier” button on the left switches to the same number of past days
    (scrolled to yesterday), and “Today” on the right switches back. Adults can still move
    past meals. `show_past: false` hides the “Earlier” button, the strip then always starts
    with today (default: shown). Below are the planned meals without a day: a tap assigns a meal to a day, the
    icon buttons mark it as cooked today or remove it. Wishes only count as planned once an
    adult confirms them; until then a kid can take back a wish at any time by tapping it
    again in the kids card. With `view: read_only` (“View only” in the card settings) the
    card shows no buttons for changes, not even to adults; the default is `edit`. `title`
    sets a heading.
  - In the meal grid, easy and quick meals are marked with a rabbit.
  - Tapping the “i” of a meal opens the recipe as a PDF in a popup, with a link to the recipe
    page in Mealie
  - Language: cards, editor and generated texts are available in English and German. The
    cards follow the user's language, descriptions in to-do lists and the sensor state follow
    the system language; if a language is missing, English is used.
- **Blueprints** in `blueprints/automation/mealwish`: push notification for a newly planned
  meal, reminder, announcement
- **Dashboard** `dashboards/essen.yaml` with the views “Wish” and “Plan”, instructions (in
  German) in [dashboards/ANLEITUNG.md](dashboards/ANLEITUNG.md)

## Requirements

- Home Assistant 2026.10 or newer (tested with 2026.10.4)
- Mealie with the official Mealie integration in Home Assistant
- Persons for all kids and adults; adults with a Home Assistant user
- Optionally Browser Mod for the kitchen tablet

## Installation

**HACS:** HACS → menu ⋮ → “Custom repositories” →
`https://github.com/wassy92x/hass_mealwish`, type “Integration”. Then download
“MealWish for Mealie” and restart Home Assistant. Or directly:

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=wassy92x&repository=hass_mealwish&category=integration)

**Manually:** Copy the folder `custom_components/mealwish` to
`/config/custom_components/mealwish` and restart Home Assistant.

## Setup

Settings → Devices & services → “Add integration” → “MealWish for Mealie”:

- Mealie integration
- Kids and adults

Under “Configure” you can change:

- Persons, absence helpers, internal Mealie address for pictures (how Home Assistant reaches
  Mealie), external Mealie address for the “Open in Mealie” link (empty: the address of the
  Mealie integration)
- Period of the planned meals, open wishes per kid, of which at most easy and elaborate
- How an easy meal is recognised: by its duration (maximum in minutes), by a tag or by both;
  at least one must be chosen, with both, both must match. The duration is the total time in
  Mealie, otherwise preparation plus cooking time; recipes without a readable duration count
  as elaborate.
- Block after cooking and period for “Popular” (default 180 days)
- Tags for side dishes: recipes with the tag `Beilage` are side dishes; a meal with the tag
  `Beilage: <name of the side dish>` offers that side dish (both configurable)

Then create the dashboard following [dashboards/ANLEITUNG.md](dashboards/ANLEITUNG.md) and
import the blueprints:

- [Push when a meal is added to the planned meals](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2Fwassy92x%2Fhass_mealwish%2Fmain%2Fblueprints%2Fautomation%2Fmealwish%2Fmeal_planned.yaml)
- [Reminder when nothing is planned for today](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2Fwassy92x%2Fhass_mealwish%2Fmain%2Fblueprints%2Fautomation%2Fmealwish%2Freminder.yaml)
- [Announcement “Today we have …”](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2Fwassy92x%2Fhass_mealwish%2Fmain%2Fblueprints%2Fautomation%2Fmealwish%2Fannouncement.yaml)

## Meal plan card interactions

Without a `tap_action` of its own, tapping a day opens the recipe. With actions you can pass
on the day's date and meal: in all texts of the action, `{{ date }}` (e.g. 2026-12-06),
`{{ recipe_id }}`, `{{ meal }}`, `{{ side_ids }}` and `{{ sides }}` are replaced. A meal can
have any number of side dishes: `{{ side_ids }}` then holds the IDs separated by commas,
`{{ sides }}` the names (“Fries and rice”). If a placeholder stands alone in a value and is
empty on that day, the value is dropped; this makes the recipe ID optional.

```yaml
type: custom:mealwish-plan-card
days: 7
tap_action:
  action: perform-action
  perform_action: script.meal_day
  data:
    date: "{{ date }}"
    recipe_id: "{{ recipe_id }}"
hold_action:
  action: navigate
  navigation_path: /meals/plan?day={{ date }}
```

Home Assistant runs the actions itself, with everything the standard cards can do (including
`confirmation`). The “Remove” button does not trigger an action.

## Development

Home Assistant only runs on Linux. On Linux or macOS:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest
```

On Windows in a Docker container:

```bash
docker run --rm -v "$PWD:/src:ro" python:3.14 bash -c \
  "cp -r /src/. /work && cd /work && pip install -q -r requirements_test.txt && pytest -p no:cacheprovider"
```

The tests only use made-up data.

## License

[MIT](LICENSE)
