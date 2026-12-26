# D.I.N.N.E.R. – Dishes, Ingredients, Nightly Nosh & Easy Recipes

Plan the week's meals, keep your recipes, and get a shopping list that writes itself.

## Recipes

Type or paste the ingredients **one per line**, the way you'd write them down:

```
500g beef mince
2 onions, finely chopped
2 x 400g tins chopped tomatoes
1½ tbsp olive oil
# Topping
1kg potatoes
```

A line starting with `#` (or ending with `:`) is a heading. As you type, the panel underneath shows
how the shopping list will read each line, so you can spot anything it has misunderstood.

### Types and tags

Tap one or more types on a recipe (*Meal*, *Dessert*, *Snack*…) and add any tags of your own, separated
by commas. Both appear as filters on the Recipes page once a recipe uses them. The random dinner
button on the plan only picks recipes marked *Meal*, or with no type.

### Nutrition

Each recipe can have calories, protein, carbs and fat **per serving**. Imports fill these in when the
website lists them. For a recipe you imported before 0.5.0, edit it and press **Get these from the
website**, or type them in.

If you leave them blank, D.I.N.N.E.R. **estimates** them from the ingredients with a built-in list of
over 300 foods. Estimates are always marked. Open **How it's worked out** on the recipe to see the food
and weight used for each ingredient, and press a line to correct it: choose a different food, enter the
figures from the packet, set what one weighs, or leave it out. Corrections apply to every recipe.

Anything it doesn't recognise is listed as *Not included* rather than guessed at. Expect estimates to
be roughly right, not exact: weights such as "1 onion" are typical ones, meat varies in fat, and it
counts everything in the pan, including oil you pour away and alcohol that cooks off. Tins of beans,
sweetcorn and tuna are counted drained. Don't rely on it for medical diets.

Figures per 100g are from the US Department of Agriculture's
[FoodData Central](https://fdc.nal.usda.gov/) (SR Legacy, public domain), with fibre taken off the
carbohydrate to match UK labels. American foods can differ a little from British ones.

The plan adds up each day **per person**, assuming one serving of each meal. If a meal has no figures
the day says so, because the real total will be higher.

### Importing

Press **Import** on the Recipes page and paste a link. The recipe opens in the normal form with its
photo, times and servings filled in. Nothing is saved until you press **Save recipe**.

It works on sites that include a machine-readable copy of the recipe, which most big ones do. Some
sites refuse, need a login, or don't include one. For those, open **Or paste the recipe's text** and
paste it from the title to the end of the method. It looks for the words *Ingredients* and *Method*.

**TikTok:** press **Share → Copy link** on the video and paste it in the same box. The caption is split
into ingredients and steps, which is partly guesswork, so check it over. If the recipe is only spoken or
shown on screen it can't be read, but you still get the name, cover picture and link to fill in the rest.
TikTok can change its pages without warning, so this may stop working until the add-on is updated.

Sub-headings such as *For the sauce* are often missing from what sites provide, so add them back
with `#` if you want them. American cup measurements are left as they are.

On a recipe, **–** and **+** change the servings and scale the ingredients. Amounts written into the
method aren't changed.

**Start cooking** opens a large-text view. Tap ingredients and steps to cross them off. The screen
stays on where the browser allows it; many only do over HTTPS.

## Plan

Press **+ Add** on a day and pick a recipe, or type anything (*Leftovers*, *Takeaway*, *At Mum's*).
Press a meal to change its day, servings or note, or to remove it. With a mouse you can also drag
meals between days, and drag recipes onto days from the strip underneath.

Can't decide? Press the **dice** on a day with no dinner and it picks a recipe at random, skipping
anything already on that week's plan. Don't fancy it? Press the meal, then **Pick another**.

## Shopping

The list is worked out from the week's plan, scaled to the servings you chose. The same ingredient
in several recipes is added together, and everything is grouped by aisle.

- Tick things as they go in the trolley. Two people can use the list at once; it refreshes every
  few seconds.
- If the plan changes and you need **more** of something you've ticked, it comes back on the list.
- Press **⋮** on an item to move it to another aisle (remembered from then on), or to say you've
  **already got it** this week or have **always got it in**. Those items sit under *Already in the
  cupboard*. Salt and pepper start there.
- Extras you add yourself carry over to the next week until they're ticked.

Ingredients only add together when they're called the same thing: *onions* and *1 large onion* do,
*spring onions* don't. Different kinds of amount are listed side by side, such as *200g + 1 tin*.

## Configuration

| Option | Default | What it does |
| --- | --- | --- |
| `week_starts` | `monday` | First day of the week. Set it to your shopping day so each list covers one shop. |
| `default_servings` | 2 | Servings used when you plan a meal |
| `publish_sensors` | true | Publish the sensors below to Home Assistant |
| `show_nutrition` | true | Show calories and macros. Turning it off hides them but keeps the figures |
| `max_upload_mb` | 25 | Largest photo accepted |
| `photo_max_px` | 2048 | Photos are shrunk to fit this size |

Changing `week_starts` later clears the ticks on the current list.

## Sensors

| Sensor | State | Attributes |
| --- | --- | --- |
| `sensor.dinner_tonight` | Tonight's dinner, or `Nothing planned` | `planned`, `tomorrow`, `week`, and for a recipe `servings`, `prep_minutes`, `cook_minutes`, `total_minutes`, `ingredients`, `note`, and `kcal`, `protein`, `carbs`, `fat` per serving if known, with `nutrition_estimated` |
| `sensor.dinner_recipe` | The recipe for tonight, or `Nothing planned` | `ingredients`, `method`, `notes`, `servings` and times, for showing the whole recipe somewhere |
| `sensor.dinner_shopping_list` | Number of things left to get | `items` |

The [Kindle Paper](https://github.com/Hnners/dailypaper) add-on (1.2.0 or later) uses `sensor.dinner_recipe`
to put tonight's recipe on the Kindle each afternoon.

For example, a reminder in the afternoon:

```yaml
alias: What's for dinner
triggers:
  - trigger: time
    at: "16:00:00"
conditions:
  - condition: state
    entity_id: sensor.dinner_tonight
    attribute: planned
    state: true
actions:
  - action: notify.notify
    data:
      message: "Tonight: {{ states('sensor.dinner_tonight') }}. {{ state_attr('sensor.dinner_tonight', 'note') or '' }}"
```

## Your data

Everything is stored in the add-on's `/data`, so it's included in Home Assistant backups.
Uninstalling the add-on deletes it.
