# Recipe data licence and credits

## Imported recipes

These files contain recipes adapted from openly licensed collections:

- `data/recipes/unitools-*.json` and `data/steps/unitools-*.json`:
  adapted from **UniTools World Recipes** by UniTools — theunitools.com
  (https://theunitools.com/en/data), licensed CC BY-SA 4.0.
- `data/recipes/fork-*.json` and `data/steps/fork-*.json`: adapted from the
  **ForkRecipe open recipe dataset**, © 2026 FoodML and the ForkRecipe
  contributors (https://github.com/futurechef/forkrecipe-recipes), licensed
  CC BY-SA 4.0. "ForkRecipe" and "FoodML" are trademarks of FoodML; this app
  is not ForkRecipe and is not endorsed by FoodML.
- `data/recipes/wikibooks-*.json` and `data/steps/wikibooks-*.json`: adapted
  from the **Wikibooks Cookbook** by the contributors to Wikibooks
  (https://en.wikibooks.org/wiki/Cookbook:Table_of_Contents), licensed
  CC BY-SA 4.0. Each recipe links to its original page, where "View history"
  lists the authors.
- `data/recipes/medline-*.json` and `data/steps/medline-*.json`: adapted from
  the MedlinePlus recipes (https://medlineplus.gov/recipes/), courtesy of
  **MedlinePlus from the National Library of Medicine**. Public domain. The
  National Library of Medicine does not endorse this app.
- `data/recipes/publicdomain-*.json` and `data/steps/publicdomain-*.json`:
  adapted from **Public Domain Recipes** (https://publicdomainrecipes.com/)
  and **based.cooking** (https://based.cooking/), by their contributors.
  Public domain (Unlicense).
- `data/recipes/howtocook-*.json` and `data/steps/howtocook-*.json`:
  translated from the Chinese and adapted from **HowToCook**
  (https://github.com/Anduin2017/HowToCook), by its contributors. Public
  domain (Unlicense).

Each recipe also stores its own source, author, licence and, where there is
one, a link to the original.

**Changes made:** ingredients were matched to this app's ingredient list and
renamed; amounts were converted (ForkRecipe ratios were scaled to real
quantities); serving counts were adjusted in some recipes; kitchen tools,
spice level, cost and meal type were worked out; and gluten-free and
nut-free versions (recipe ids ending `-gf`, `-nf` or `-gfnf`) were created
by ingredient swaps with matching changes to the method text. Diet tags,
allergens and nutrition are calculated by the app, not taken from the
sources.

The recipes adapted from the CC BY-SA collections, and the matching entries in
`data/ingredients.json`, are shared under the same licence: **Creative Commons
Attribution-ShareAlike 4.0 International**
(https://creativecommons.org/licenses/by-sa/4.0/).

## Photos

Recipe photos come from Wikimedia Commons, either directly
(`tools/photos.json`) or through UniTools. Nothing is copied into this
repository: the app links to each picture. Its author, licence and page are
stored with the recipe (`photo` field) and shown on its recipe page. Photos
without a stated open licence were left out.

## Our own recipes

`data/recipes/batch-*.json` and `data/recipes/ours-*.json` (written out in
`tools/our_recipes.md`) were written for this app and are shared under
CC BY-SA 4.0.
