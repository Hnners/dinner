# Changelog

## 0.8.0

- Import from a TikTok link, including the short ones from **Share → Copy link**. It reads the caption
  and splits it into ingredients and steps.

## 0.7.0

- `sensor.dinner_recipe` holds the whole of tonight's recipe, so Kindle Paper can show it in the evening.

## 0.6.0

- Calories and macros are estimated from the ingredients when a recipe has no figures of its own,
  using a built-in food list. It works offline.
- **How it's worked out** shows the food and weight used for each ingredient. Press one to correct it,
  or enter the figures from a packet.

## 0.5.0

- Calories, protein, carbs and fat per serving. Imports fill them in where the website lists them,
  and **Get these from the website** does the same for recipes imported earlier.
- Daily totals per person on the plan, and a *Most protein* sort on the Recipes page.
- `show_nutrition` option to hide all of it.

## 0.4.0

- Dice button on each day to pick a random dinner that isn't already on that week's plan, and
  **Pick another** on a planned dinner to roll again. Replaces **Surprise me**.

## 0.3.0

- One-tap types for recipes: Meal, Dessert, Snack, Breakfast, Side, Baking and Drink. Filter by them
  on the Recipes page. Imported recipes get theirs from the website where it says.
- **Surprise me** no longer suggests a dessert for dinner.

## 0.2.0

- Import recipes from a web link, with their photo, or by pasting the recipe's text. You check it
  before it's saved.
- Better at reading ingredients written without commas (*2 onions finely chopped*) and with two
  kinds of measurement (*500g/1lb 2oz beef mince*).

## 0.1.0

- First version: recipes, weekly meal plan, shopping list, cooking view, and the
  `sensor.dinner_tonight` and `sensor.dinner_shopping_list` sensors.
