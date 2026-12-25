// One recipe: details, label warnings, scalable ingredients, steps.

import { CUISINE_BY_ID, DIET_BY_ID, ALLERGEN_BY_ID, TOOL_BY_ID, DIFFICULTY, COST, LICENCE_URLS } from "../constants.js";
import { fitsProfile, labelNotes, NOTE_ABOUT, optionalClashes, plainTerms, wantsGlutenFree } from "../derive.js";
import { stepsFor } from "../data.js";
import { esc, $, formatQty, minutes } from "../ui.js";
import { mountRecipeKitchen } from "./recipe-kitchen.js"; // kitchen stock & shopping

/** Only http(s) links from the data are used, so a bad value can't run script. */
function safeUrl(u) {
  try {
    const url = new URL(u);
    return url.protocol === "https:" || url.protocol === "http:" ? url.href : "";
  } catch { return ""; }
}

const SPICE = ["Not spicy", "Mild", "Medium", "Hot"];

/** What we had to estimate because the original recipe doesn't say. */
function estimateNote(r) {
  if (r.timesEstimated && r.servingsEstimated) return "The original recipe doesn't say how long it takes or how many it serves, so both are estimates.";
  if (r.timesEstimated) return "The original recipe doesn't say how long it takes, so these times are estimated from its method.";
  if (r.servingsEstimated) return "The original recipe doesn't say how many it serves, so the number of servings is an estimate.";
  return "";
}

/** Where an imported recipe came from, and its licence. */
function creditLine(r) {
  const src = r.source;
  if (!src) return "";
  const url = safeUrl(src.url), licence = src.licence || "CC BY-SA 4.0", licenceUrl = LICENCE_URLS[licence];
  const link = (href, text) => href ? `<a href="${esc(href)}" target="_blank" rel="noopener">${esc(text)}</a>` : esc(text);
  const by = src.author && src.author !== src.name ? ` (${esc(src.author)})` : "";
  const terms = /^public domain/i.test(licence) ? `, which is in the ${link(licenceUrl, "public domain")}` : `, licensed ${link(licenceUrl, licence)}`;
  const swaps = /-(gf|nf|gfnf)$/.test(r.id) ? ", and the gluten-/nut-free swaps were made by this app" : "";
  return `<p class="credit small muted">Adapted from ${link(url, src.name)}${by}${terms}. Amounts, diet tags and nutrition were worked out by this app${swaps}.</p>`;
}

/** Who took the photo, linked to its page and licence. */
function photoCredit(r) {
  const p = r.photo;
  const link = (href, text) => safeUrl(href) ? `<a href="${esc(safeUrl(href))}" target="_blank" rel="noopener">${esc(text)}</a>` : esc(text);
  const cc = /^CC (BY(?:-SA)?) (\d\.\d)(?: (\w\w))?$/.exec(p.licence || "");
  const licenceUrl = cc ? `https://creativecommons.org/licenses/${cc[1].toLowerCase()}/${cc[2]}/${cc[3] ? cc[3].toLowerCase() + "/" : ""}` : p.licence === "CC0" ? "https://creativecommons.org/publicdomain/zero/1.0/" : "";
  const original = /-(gf|nf|gfnf)$/.test(r.id) ? " It shows the original dish, before the swaps." : "";
  return `<p class="credit small muted">Photo: ${esc(p.credit || "unknown author")}, ${link(licenceUrl, p.licence)}${p.via ? `, via ${link(p.page || "", p.via)}` : ""}.${original}</p>`;
}

export function renderRecipe({ app, view, route }) {
  const { recipes, ingById } = app.catalogue;
  const r = recipes.find((x) => x.id === route.param);
  if (!r) {
    app.setTitle("Recipe", { back: true });
    view.innerHTML = `<p class="empty">That recipe wasn't found. <a href="#/recipes">Back to the recipe book</a></p>`;
    return;
  }
  app.setTitle(r.name, { back: true });
  const c = CUISINE_BY_ID[r.cuisine];
  const d = r.d;
  const profile = app.profile;
  const fit = fitsProfile(r, d, profile, ingById);
  const clashes = optionalClashes(r, profile, ingById);
  let servings = profile.household > 0 ? profile.household : r.servings;

  const dietBadges = d.diets
    // Halal isn't shown as a badge: "no pork or alcohol" doesn't make the meat halal.
    .filter((x) => x !== "halal"
      && !(x === "pescatarian" && d.diets.includes("vegetarian"))
      && !(x === "vegetarian" && d.diets.includes("vegan")))
    .map((x) => `<span class="badge">${esc(DIET_BY_ID[x].label.replace(/ \(.*\)/, ""))}</span>`).join("");

  // Label warnings only appear for people whose profile asks for them, in the words of the recipe too.
  const labels = labelNotes(d, profile);
  const plain = plainTerms(r, profile);
  const words = wantsGlutenFree(profile) ? (s) => s : (s) => plain.words(s.replace(/ \(check the label\)/g, ""));
  const labelList = labels.map((l) => `<li><b>${esc(l.name)}</b>${l.optional ? " (optional)" : ""}: ${esc(l.reason)}</li>`).join("");
  let labelBanner = "";
  if (profile.coeliac && labels.some((l) => NOTE_ABOUT.gluten.test(l.reason))) {
    labelBanner = `<div class="banner danger" role="alert"><strong>⚠ Coeliac check: read these labels before cooking</strong>
      These ingredients often contain gluten or are cross-contaminated, depending on the brand. Only use ones labelled gluten-free.<ul>${labelList}</ul></div>`;
  } else if (labels.length) {
    labelBanner = `<div class="banner"><strong>Check labels</strong>These can vary by brand:<ul>${labelList}</ul></div>`;
  }
  const fitBanner = fit.ok ? "" : `<div class="banner danger"><strong>Doesn't suit your profile</strong>${esc(fit.reasons.join(", "))}.</div>`;
  const clashBanner = clashes.length ? `<div class="banner">Leave out the optional ${esc(clashes.join(", "))}, as ${clashes.length > 1 ? "they don't" : "it doesn't"} suit your profile.</div>` : "";

  // Linked versions of this recipe, e.g. the gluten-free one and the original.
  const variantLinks = (r.variants || [])
    .filter((v) => recipes.some((x) => x.id === v.id))
    .map((v) => `<a class="variant-link" href="#/recipe/${encodeURIComponent(v.id)}">${esc(v.label)} →</a>`).join("");

  const allergenText = d.allergens.length ? d.allergens.map((a) => ALLERGEN_BY_ID[a]?.label || a).join(", ") : "None of the 14 major allergens";
  const optionalAllergenText = d.optionalAllergens.length ? ` (optional extras add: ${d.optionalAllergens.map((a) => ALLERGEN_BY_ID[a]?.label || a).join(", ")})` : "";
  const extras = [r.onePot && "One-pot", r.batchCook && "Batch cook", r.freezerFriendly && "Freezes well",
    r.goodForLeftovers && "Good leftovers", r.lunchbox && "Lunchbox"].filter(Boolean);

  const photoUrl = r.photo ? safeUrl(r.photo.url) : "";
  const estimates = estimateNote(r);
  const origin = [r.origin && r.origin.toLowerCase() !== c.label.toLowerCase() ? r.origin : "", r.nativeName].filter(Boolean);

  view.innerHTML = `
    <section class="hero${photoUrl ? " has-photo" : ""}" style="--c:${c.color}">
      ${photoUrl ? `<img class="hero-photo" src="${esc(photoUrl)}" alt="" decoding="async" onerror="var p=this.parentNode;this.remove();p&&p.classList.remove('has-photo')">` : ""}
      <div class="hero-text">
        <div class="emoji" aria-hidden="true">${c.emoji}</div>
        <h2>${esc(r.name)}</h2>
        ${origin.length ? `<div class="origin">${esc(origin.join(" · "))}</div>` : ""}
        ${r.description ? `<p>${esc(words(r.description))}</p>` : ""}
        <div class="badges">${dietBadges}</div>
      </div>
    </section>
    ${variantLinks ? `<div class="variants">${variantLinks}</div>` : ""}
    ${fitBanner}${labelBanner}${clashBanner}
    <div class="facts">
      <div class="fact"><b>${r.timesEstimated ? "≈" : ""}${minutes(d.totalMins)}</b><span>${minutes(r.prepMins)} prep<br>${r.cookMins ? `${minutes(r.cookMins)} cook` : "no cooking"}</span></div>
      <div class="fact"><b>≈${d.perPortion.kcal}</b><span>kcal per portion</span></div>
      <div class="fact"><b>${d.ingredientCount}</b><span>ingredients</span></div>
    </div>
    ${d.waitMins ? `<div class="banner plan"><strong>Plan ahead: ${r.timesEstimated ? "about " : ""}${minutes(d.waitMins)} of waiting</strong>For example soaking, marinating, rising or chilling, on top of the time above.</div>` : ""}
    ${estimates ? `<p class="small muted">${estimates}</p>` : ""}

    <div class="row"><h2>Ingredients</h2>
      <div class="stepper" aria-label="Servings">
        <button type="button" id="less" aria-label="Fewer servings">−</button>
        <output id="servings" aria-live="polite"></output>
        <button type="button" id="more" aria-label="More servings">+</button>
      </div>
    </div>
    <ul class="ingredients" id="ings"></ul>
    ${r.quantitiesEstimated ? `<div class="banner"><strong>Amounts worked out from ratios</strong>The original recipe gives proportions rather than amounts, so these quantities were calculated for the servings shown. Check they look right before you shop.</div>` : ""}
    ${r.amountsEstimated ? `<div class="banner"><strong>Some amounts are approximate</strong>The original recipe doesn't give an amount for everything, so the missing ones were filled in with typical amounts.</div>` : ""}
    <p class="small muted">Salt, pepper, oil and water count as staples, so they aren't included in the ingredient count.</p>
    <p class="small muted" id="keepGf" hidden></p>

    <h2>Method</h2>
    <ol class="steps" id="steps">${r.steps ? r.steps.map((s) => `<li>${esc(words(s))}</li>`).join("") : `<li class="muted">Loading the method…</li>`}</ol>

    <h2>Details</h2>
    <dl class="kv">
      <dt>Cuisine</dt><dd>${esc(c.label)}</dd>
      <dt>Meal</dt><dd>${r.mealTypes.map((m) => m[0].toUpperCase() + m.slice(1)).join(", ")}</dd>
      <dt>Kitchen tools</dt><dd>${r.tools.length ? r.tools.map((t) => TOOL_BY_ID[t]?.label || t).join(", ") : "None"}</dd>
      <dt>Difficulty</dt><dd>${DIFFICULTY[r.difficulty]}</dd>
      <dt>Spice</dt><dd>${SPICE[r.spice] || "–"}</dd>
      <dt>Cost</dt><dd>${COST[r.cost]}</dd>
      <dt>Season</dt><dd>${esc(r.season[0].toUpperCase() + r.season.slice(1))}</dd>
      ${extras.length ? `<dt>Good for</dt><dd>${extras.join(", ")}</dd>` : ""}
      <dt>Allergens</dt><dd>${esc(allergenText + optionalAllergenText)}</dd>
      ${d.containsCoconut ? `<dt>Coconut</dt><dd>Contains coconut</dd>` : ""}
      <dt>Per portion</dt><dd>≈${d.perPortion.kcal} kcal · ${d.perPortion.protein} g protein · ${d.perPortion.carbs} g carbs · ${d.perPortion.fat} g fat · ${d.perPortion.fibre} g fibre</dd>
    </dl>
    <p class="small muted">Nutrition is an estimate worked out from the ingredients (optional extras not included). Always check packaging for allergens.</p>
    ${creditLine(r)}
    ${photoUrl ? photoCredit(r) : ""}`;

  // A recipe badged gluten-free only stays so with gluten-free bread, stock and so on.
  function drawKeepGf() {
    const el = $("#keepGf", view);
    if (!el || !plain.foods.size || !d.diets.includes("gluten-free")) return;
    // "flour, plain flour" -> "plain flour"
    const foods = [...plain.foods].filter((f, _, all) => !all.some((o) => o !== f && ` ${o} `.includes(` ${f} `)));
    el.textContent = `To keep this recipe gluten-free, buy gluten-free versions of: ${foods.join(", ")}.`;
    el.hidden = false;
  }

  if (!r.steps) {
    stepsFor(r).then((steps) => {
      const el = $("#steps", view);
      if (el) el.innerHTML = steps.map((s) => `<li>${esc(words(s))}</li>`).join("") || `<li class="muted">No method found.</li>`;
      drawKeepGf();
    }).catch(() => {
      const el = $("#steps", view);
      if (el) el.innerHTML = `<li class="muted">Couldn't load the method. Check your connection and try again.</li>`;
    });
  }

  function drawIngredients() {
    const scale = servings / r.servings;
    $("#servings", view).textContent = `${servings} serving${servings === 1 ? "" : "s"}`;
    $("#ings", view).innerHTML = r.ingredients.map((l) => {
      const ing = ingById[l.id];
      const qty = l.qty == null ? (ing?.staple ? "to taste" : "") : formatQty(l.qty * scale, l.unit);
      return `<li><span class="qty">${esc(qty)}</span><span>${esc(plain.name(ing?.name || l.id))}${l.optional ? `<span class="opt">optional</span>` : ""}${l.note ? `<br><span class="note">${esc(words(l.note))}</span>` : ""}</span></li>`;
    }).join("");
  }
  $("#less", view).addEventListener("click", () => { if (servings > 1) { servings--; drawIngredients(); } });
  $("#more", view).addEventListener("click", () => { if (servings < 20) { servings++; drawIngredients(); } });
  drawIngredients();
  drawKeepGf();

  // --- Kitchen stock & shopping list (phases 2 & 4): in-stock marks and
  // "Add missing to shopping list". See js/views/recipe-kitchen.js.
  mountRecipeKitchen({ app, view, recipe: r, getServings: () => servings, nameOf: (id) => plain.name(ingById[id]?.name || id) });
}
