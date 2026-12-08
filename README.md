# MealWish for Mealie – meal planning for Home Assistant

Kids wish for meals from Mealie, adults take over wishes and cook. MealWish only manages the
wishes; the meal plan itself lives in Mealie and is read from there, with pictures.

## How it works

- **Wishing:** each kid has at most “open wishes per kid” open wishes, of which at most so
  many easy and so many elaborate ones. A kid can take back an open wish at any time or swap
  it for another meal when the list is full. Optionally a kid adds a wish day as a hint for
  the adults (from today up to the set number of days ahead).
- **Taking over:** adults plan a wished meal (or any other) for a day or without a day, cook
  it today, move it or remove it. Nothing is planned automatically.
- **Waiting time:** the open wishes show for each kid how many days they have been waiting
  for the meal, the longest wait first. A swapped wish starts again at 0.
- **Fair share:** for each kid the cards show how many wishes were fulfilled in the last days
  (as many days as “open wishes per kid”, today included) out of how many: “2/5” means 2 of the
  wishes that were open in that period were cooked or are already planned. In the adults' card
  the kid with open wishes who was served least often is highlighted, on a tie the one waiting
  longest.
- **Fulfilled:** a wish is fulfilled as soon as its meal is in the Mealie meal plan on a day
  (from the day of the wish on) or in the planned meals without a day, no matter whether this
  happened in MealWish or directly in Mealie. If the meal is removed again, the wish is open
  again.
- **What adults planned counts for every kid:** lunches in Mealie from today on for as many
  days as “open wishes per kid”, and the planned meals without a day, lower the free wishes of
  all kids, the easy or elaborate ones depending on the meal (entries without a recipe count
  as easy). A wish that adults planned is counted only once. The number never drops below 0;
  wishes a kid already has stay, and adults can always plan more.
- **Blocked:** a meal cooked within the last days (“block after cooking”) or already planned
  cannot be wished for.
- **Deleted in Mealie:** a wish for a recipe that was deleted in Mealie stays as “No longer in
  Mealie” until the kid or an adult removes it.
- **Stored:** only the wishes (with wish day and, for “Popular”, the day they were cooked) and
  the planned meals without a day. Everything else comes from Mealie.

## What's included

- **Integration** `custom_components/mealwish`
  - A to-do list per kid (`todo.wishes_<person>`, `<person>` = the person's ID without
    `person.`) and the planned meals without a day (`todo.planned_meals`)
  - `sensor.mealwish_meal_today` (meal today) with picture
  - `sensor.wishes_left_<person>` (wishes left) per kid, with the attributes `easy` and
    `elaborate` (free easy and elaborate wishes), `open` and `maximum`
  - `sensor.wishes_fulfilled_<person>` (wishes fulfilled) per kid: wishes cooked or already
    planned in the last days (as many as “open wishes per kid”, today included), with the
    attributes `wished` (out of how many) and `days`. It is a measurement with long-term
    statistics, e.g. to compare the kids over months in a statistics graph.
  - Sensors and to-do lists show the icon `mdi:food-fork-drink`
  - Actions `mealwish.wish`, `plan_meal`, `cook_today`, `mark_cooked` (“Already had it”: open
    wishes for the meal count as fulfilled today, the planned meal without a day is removed),
    `clear_day`, `move_meal`, `get_catalog`,
    `refresh_catalog` (fetches recipes and the meal plan from Mealie right away), `get_recipe`
    (picture, servings, times, ingredients and instructions of a recipe)
  - Device triggers “Meal added to the planned meals”, “Wish fulfilled”, “Cooked today”
  - Pictures and recipes from Mealie passed through Home Assistant
- **Cards** that the integration registers in the frontend itself:
  - `custom:mealwish-card` with `mode: kids` (wishing) or `mode: adults` (taking over and
    cooking). The meal grid can be filtered by category, easy or elaborate and searched, and
    sorted by popularity, A–Z, “not eaten for a while” or duration. Meals that cannot be
    chosen are hidden by default; more rows load while scrolling. Easy meals are marked with a
    rabbit, the duration is shown on the picture.
  - `custom:mealwish-plan-card`: the meal plan for the next days; `days: 10` (1–14) sets how
    many days the card shows. The days support `tap_action`, `hold_action` and
    `double_tap_action` like the standard cards (see below). Adults can move a meal to another
    free day or, without a day, to the planned meals, or remove it. The strip starts with
    today; the “Earlier” button on the left switches to the same number of past days
    (scrolled to yesterday), and “Today” on the right switches back. Adults can still move
    past meals. `plan_meal` and `move_meal` also accept a past day: the meal then counts as
    cooked on that day (the day must be free). `show_past: false` hides the “Earlier” button, the strip then always starts
    with today (default: shown). Below are the planned meals without a day, as large as the
    tiles of the meal grid: a tap assigns a meal to a day or marks it as “Already had it”, the
    buttons on the picture mark it as cooked today or remove it. All day choices use the same
    chips: the free days, “Other date” (opens the calendar, past days allowed) and, without a
    day, “Planned meals, day still open” or “Already had it”. With `view: read_only` (“View only” in the card settings)
    the card shows no buttons for changes, not even to adults; the default is `edit`.
    `title` sets a heading (default: none).
  - `custom:mealwish-recipe-card`: one recipe with picture, description and expandable details
    (servings, times, ingredients, instructions) and a link to Mealie. Set `recipe_id`, or
    `entity` for an entity with the attribute `recipe_id`, e.g. `sensor.mealwish_meal_today`
    for today's meal. Optional: `show_details` and `show_instructions` (default `true`) show
    or hide the two expandable sections, `details_expanded` (default `true`) and
    `instructions_expanded` (default `false`) set whether they start expanded.
  - Tapping the “i” of a meal or a day in the meal plan opens the recipe card in a popup, with
    a link to Mealie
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
- How many days ahead a wish day may be, open wishes per kid, of which at most easy and
  elaborate
- How an easy meal is recognised: by its duration (maximum in minutes), by a tag or by both;
  at least one must be chosen, with both, both must match. The duration is the total time in
  Mealie, otherwise preparation plus cooking time; recipes without a readable duration count
  as elaborate.
- Block after cooking and period for “Popular” (default 180 days)
- How often the meal plan is read from Mealie (default every 15 minutes) and the time of the
  nightly clean-up (default 03:15)
- Side dishes: recipes in the category `Beilage` are side dishes; a meal with the tag
  `Beilage: <name of the side dish>` offers that side dish (both configurable)

Then create the dashboard following [dashboards/ANLEITUNG.md](dashboards/ANLEITUNG.md) and
import the blueprints:

- [Push when a meal is added to the planned meals](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2Fwassy92x%2Fhass_mealwish%2Fmain%2Fblueprints%2Fautomation%2Fmealwish%2Fmeal_planned.yaml)
- [Reminder when nothing is planned for today](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2Fwassy92x%2Fhass_mealwish%2Fmain%2Fblueprints%2Fautomation%2Fmealwish%2Freminder.yaml)
- [Announcement “Today we have …”](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fraw.githubusercontent.com%2Fwassy92x%2Fhass_mealwish%2Fmain%2Fblueprints%2Fautomation%2Fmealwish%2Fannouncement.yaml)

## Sync with Mealie

- MealWish reads Mealie live instead of polling where it can. Cards get the recipe catalog (at
  most once a minute) and the meal plan (at most every 10 seconds) live when they open, and
  every action gets the meal plan live first. Live reads never change stored data and never
  fire events.
- The catalog is never polled. When the meal plan or an action contains a recipe MealWish does
  not know yet, e.g. one just added in Mealie, only that recipe is fetched
  (`mealie.get_recipe`); the recipe card gets its details the same way.
  `mealwish.refresh_catalog` fetches the whole catalog at any time.
- Only the meal plan is polled, so that to-do lists, sensors and the “Wish fulfilled” trigger
  notice changes made directly in Mealie. It is read from the start of the “Popular” period up
  to 30 days ahead.
- The nightly clean-up keeps the cooking day of fulfilled wishes, deletes fulfilled wishes
  older than the “Popular” period, clears past wish days and removes planned meals without a
  day that were cooked.
- After a restart, even after days without Home Assistant, MealWish reads the meal plan and
  runs the clean-up right away: whatever was planned or cooked in Mealie during the break
  counts. “Wish fulfilled” is not triggered afterwards for wishes fulfilled during the break.
- If Mealie does not answer, the last known state stays and nothing is cleaned up; actions
  that need Mealie are rejected without changing anything.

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
