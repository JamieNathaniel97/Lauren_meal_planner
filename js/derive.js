// Works out a recipe's facts from its ingredients, so they can't be typed
// in wrong: diet tags, allergens, "check the label" notes, ingredient count,
// and nutrition per portion. Pure functions, no browser APIs, so the same
// code runs in the app and in tools/validate.html.

// Grams per unit when an ingredient doesn't give its own figure.
// Keep in step with DEFAULT_UNIT_GRAMS in tools/import_common.py.
const DEFAULT_UNIT_GRAMS = { tsp: 5, tbsp: 15, pinch: 0.5, ml: 1, g: 1, kg: 1000, l: 1000,
  sprig: 1, leaf: 0.3, slice: 25, bunch: 25, handful: 30, clove: 4, cm: 5, stick: 40, tin: 400 };

const NUT_ALLERGENS = ["peanuts", "nuts", "lupin"];
const MEAT_LIKE = ["meat", "pork", "fish", "shellfish", "animal-rennet", "gelatin"];

/** Grams for one recipe line, 0 for "to taste", or null if the unit is unknown. */
export function gramsFor(line, ing) {
  if (line.qty == null) return 0;
  const unit = line.unit || "each";
  const perUnit = (ing.units && ing.units[unit]) ?? DEFAULT_UNIT_GRAMS[unit];
  return perUnit == null ? null : line.qty * perUnit;
}

/** Derive everything for one recipe. ingById maps ingredient id -> ingredient. */
export function deriveRecipe(recipe, ingById) {
  const problems = [];
  const flags = new Set();
  const allergens = new Set();
  const optionalAllergens = new Set();
  const optionalFlags = new Set();
  const checkLabels = [];
  const totals = { kcal: 0, protein: 0, carbs: 0, fat: 0, fibre: 0 };
  const counted = new Set();   // an ingredient used twice (butter for the base and the topping) counts once

  for (const line of recipe.ingredients) {
    const ing = ingById[line.id];
    if (!ing) {
      problems.push(`unknown ingredient "${line.id}"`);
      continue;
    }
    if (ing.checkLabel && !checkLabels.some((c) => c.id === ing.id)) {
      checkLabels.push({ id: ing.id, name: ing.name, reason: ing.checkLabel, optional: !!line.optional });
    }
    if (line.optional) {
      ing.flags.forEach((f) => optionalFlags.add(f));
      ing.allergens.forEach((a) => optionalAllergens.add(a));
      continue; // optional extras don't count towards tags, count or calories
    }
    ing.flags.forEach((f) => flags.add(f));
    ing.allergens.forEach((a) => allergens.add(a));
    if (!ing.staple) counted.add(ing.id);
    const grams = gramsFor(line, ing);
    if (grams == null) {
      problems.push(`no weight for unit "${line.unit}" of "${line.id}"`);
      continue;
    }
    // absorb: the share that ends up in the food (e.g. 0.15 of deep-frying oil).
    const eaten = grams * (line.absorb ?? 1);
    for (const k of Object.keys(totals)) totals[k] += (ing.per100g[k] || 0) * eaten / 100;
  }
  allergens.forEach((a) => optionalAllergens.delete(a));

  const servings = recipe.servings || 1;
  const perPortion = {};
  for (const [k, v] of Object.entries(totals)) perPortion[k] = Math.round(v / servings * (k === "kcal" ? 1 : 10)) / (k === "kcal" ? 1 : 10);
  perPortion.kcal = Math.round(perPortion.kcal / 5) * 5;

  const has = (f) => flags.has(f);
  const vegetarian = !MEAT_LIKE.some(has);
  const diets = [];
  if (!has("gluten") && !allergens.has("gluten")) diets.push("gluten-free");
  // Nut-free also excludes pine nuts (not a legal tree-nut allergen, but
  // avoided by people who avoid all nuts) and lupin, which can set off a peanut
  // allergy. Coconut is allowed; see containsCoconut.
  if (!NUT_ALLERGENS.some((a) => allergens.has(a)) && !has("pine-nut")) diets.push("nut-free");
  if (vegetarian) diets.push("vegetarian");
  if (vegetarian && !has("dairy") && !has("egg") && !has("honey")) diets.push("vegan");
  if (!has("meat") && !has("pork") && !has("animal-rennet") && !has("gelatin")) diets.push("pescatarian");
  if (!has("dairy")) diets.push("dairy-free");
  if (!has("pork") && !has("alcohol") && !has("gelatin")) diets.push("halal");
  if (perPortion.carbs <= 20) diets.push("low-carb");

  return {
    diets,
    allergens: [...allergens].sort(),
    optionalAllergens: [...optionalAllergens].sort(),
    optionalFlags: [...optionalFlags].sort(),
    containsCoconut: has("coconut"),
    checkLabels,
    ingredientCount: counted.size,
    totalMins: (recipe.prepMins || 0) + (recipe.cookMins || 0),
    waitMins: recipe.waitMins || 0,   // chilling, soaking, rising... on top of totalMins
    perPortion,
    problems,
  };
}

/** Does a recipe suit the profile? Returns { ok, reasons }. */
export function fitsProfile(recipe, derived, profile, ingById) {
  const reasons = [];
  if (!profile) return { ok: true, reasons };
  for (const d of profile.diets || []) {
    if (!derived.diets.includes(d)) reasons.push(`not ${d.replace("-", " ")}`);
  }
  for (const a of profile.allergens || []) {
    if (derived.allergens.includes(a)) reasons.push(`contains ${a}`);
  }
  const dislikes = new Set(profile.dislikes || []);
  for (const line of recipe.ingredients) {
    if (!line.optional && dislikes.has(line.id)) reasons.push(`has ${ingById[line.id]?.name || line.id}`);
  }
  if (Array.isArray(profile.tools)) {
    const owned = new Set(profile.tools);
    for (const t of recipe.tools) if (!owned.has(t)) reasons.push(`needs ${t.replace("-", " ")}`);
  }
  return { ok: reasons.length === 0, reasons };
}

// What a "check the label" note is about. Every note must be about at least one (tools/validate.html checks).
export const NOTE_ABOUT = { gluten: /gluten|wheat/i, nuts: /\bnuts?\b/i };

/** Has this profile asked for gluten-free recipes? */
export const wantsGlutenFree = (profile) => !!profile
  && ((profile.diets || []).includes("gluten-free") || (profile.allergens || []).includes("gluten") || !!profile.coeliac);

/** Has this profile asked for nut-free recipes? */
export const wantsNutFree = (profile) => !!profile
  && ((profile.diets || []).includes("nut-free") || ["nuts", "peanuts"].some((a) => (profile.allergens || []).includes(a)));

/** The "check the label" notes to show: those about gluten only to people who asked for gluten-free
 *  recipes, those about nuts only to people who asked for nut-free ones, and none to anyone else. */
export function labelNotes(derived, profile) {
  const gluten = wantsGlutenFree(profile), nuts = wantsNutFree(profile);
  return derived.checkLabels.filter((c) => (gluten && NOTE_ABOUT.gluten.test(c.reason)) || (nuts && NOTE_ABOUT.nuts.test(c.reason)));
}

// Bought foods that ordinary recipes list as gluten-free although an ordinary one does the same job.
const SWAPPABLE = new Set(["gf-chicken-stock", "gf-veg-stock", "gf-beef-stock", "stock-cubes-gf", "fish-stock", "demi-glace", "burgers", "veggie-mince"]);
// "gluten-free" straight before one of these foods, but not "naturally gluten-free flatbread".
const GF_FOOD = /(?<!naturally )\bgluten-free (?=((?:[\p{L}'’-]+ ){0,2}?(?:bread(?:crumb)?s?|flat ?breads?|toast|loaf|buns?|rolls?|baguettes?|ciabatta|challah|croissants?|sandwich(?:es)?|crostini|bruschetta|croutons?|crumbs?|tortillas?|pitt?as?|naan|muffins?|scones?|dumplings?|matzoh?|crackers?|biscuits?|cookies|shortbread|pretzels?|wafers?|cones?|sponge fingers|cakes?|pastry|pastries|pie shell|phyllo|filo|pizza|pasta|spaghetti|noodles?|gnocchi|flour|baking mix|blend|oats|oatmeal|cereal|beer|stock|soup|gravy|tamari))(?![\p{L}]))/giu;

/** A food's name in the kitchen stock and shopping list. As on recipe pages, "(gluten-free)" is only
 *  shown on stock cubes and the like to people who asked for gluten-free. */
export function foodName(ing, profile) {
  if (wantsGlutenFree(profile) || !SWAPPABLE.has(ing.id)) return ing.name;
  return dropGlutenFree(ing.name);
}

function dropGlutenFree(s) {
  const plain = s.replace(/^Gluten-free /, "").replace(/ \(gluten-free\)$/, "").replace(/ flour blend$/, " flour");
  return plain[0].toUpperCase() + plain.slice(1);
}

/** The words to show for a recipe. Ordinary recipes name gluten-free bread, stock and so on, which suits
 *  everyone who needs it; people who haven't asked for gluten-free just see "bread" and "stock".
 *  Gluten-free versions, and recipes built on gluten-free flour or pasta, always keep their wording.
 *  `foods` collects what was shortened, so the page can say how to keep the recipe gluten-free. */
export function plainTerms(recipe, profile) {
  const foods = new Set();
  const keep = wantsGlutenFree(profile) || /-(gf|gfnf)$/.test(recipe.id) || /gluten/i.test(recipe.name)
    || recipe.ingredients.some((l) => !l.optional && l.id.startsWith("gf-") && !SWAPPABLE.has(l.id));
  if (keep) return { foods, words: (s) => s, name: (s) => s };
  const words = (s) => s.replace(GF_FOOD, (m, food, at) => {
    foods.add(food.toLowerCase());
    return m[0] === "G" && (at === 0 || /[.!?:(]\s*$/.test(s.slice(0, at))) ? "\u0001" : "";
  }).replace(/\u0001(.)/gu, (_, c) => c.toUpperCase());
  const name = (s) => {
    if (!/^Gluten-free | \(gluten-free\)$/.test(s)) return s;
    const plain = dropGlutenFree(s);
    foods.add(plain.toLowerCase());
    return plain;
  };
  return { foods, words, name };
}

/** Optional extras in a recipe that clash with the profile (to warn about). */
export function optionalClashes(recipe, profile, ingById) {
  if (!profile) return [];
  const bad = new Set(profile.allergens || []);
  const diets = new Set(profile.diets || []);
  const out = [];
  for (const line of recipe.ingredients) {
    if (!line.optional) continue;
    const ing = ingById[line.id];
    if (!ing) continue;
    const hit = ing.allergens.some((a) => bad.has(a))
      || (diets.has("gluten-free") && ing.flags.includes("gluten"))
      || (diets.has("nut-free") && (ing.allergens.some((a) => NUT_ALLERGENS.includes(a)) || ing.flags.includes("pine-nut")))
      || ((diets.has("vegetarian") || diets.has("vegan")) && ing.flags.some((f) => MEAT_LIKE.includes(f)))
      || (diets.has("vegan") && ing.flags.some((f) => ["dairy", "egg", "honey"].includes(f)))
      || (diets.has("dairy-free") && ing.flags.includes("dairy"))
      || (profile.dislikes || []).includes(ing.id);
    if (hit) out.push(ing.name);
  }
  return out;
}
