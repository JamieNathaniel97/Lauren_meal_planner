"""Coeliac and nut safety scan of recipe TEXT.

Diet tags come from the ingredients, but a recipe's words can still mislead:
a gluten-free version whose method says "add the soy sauce", or a nut-free one
that says "scatter with almonds". For every recipe that is gluten-free and/or
nut-free by its ingredients, this checks the name, description, ingredient
notes and method steps for gluten words (gluten-free recipes) and nut words
(nut-free recipes) that aren't clearly the safe version.

    python tools/safety_scan.py           list every problem (exit 1 if any)
    python tools/safety_scan.py --test    run the built-in tests

tools/validate.py runs this too, so validation fails on any problem.

Reviewed exceptions:
  ALLOW_PHRASES   harmless figures of speech, removed before scanning
  ALLOW_RECIPE    per-recipe phrases reviewed by hand
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

# Harmless wording, removed from the text before it's scanned (case-insensitive).
ALLOW_PHRASES = [
    r"hazelnut[- ]?(brown|gold|golden|coloured|colored|colou?r)", r"(butter|it) to (a )?hazelnut\b(?![- ](oil|flour|paste|butter|meal))",
    r"noisette", r"nutty", r"nuttiness", r"(lobster|nut|crab) ?crackers?", r"nutcrackers?",
    r"(walnut|hazelnut|almond|peanut)[- ](sized?|shaped)", r"(sized?|shape|size and shape|shape and size) of (an? )?(small |large |shelled |whole )*(walnut|hazelnut|almond|peanut)s?",
    r"(smaller|bigger|larger|thicker) than (an? )?(small |large )?(walnut|hazelnut|almond|peanut)s?",
    r"(smells?|smelling) (faintly )?(like|of) (toasted |roasted |brown(ed)? )*(hazelnuts?|nuts|almonds?)",
    r"(aroma|scent|taste|flavou?r)s? of (toasted |roasted )*(hazelnuts?|nuts|almonds?)",
    r"almond[- ]shaped", r"almond bitterness", r"\bbitter almond (note|flavou?r)s?",
    r"(resembles?|resembling|look like|looks like|like|texture of|until it is like) (very |fine |coarse |damp |wet |pea-sized |coarse, pea-sized )*breadcrumbs",
    r"breadcrumb (texture|consistency)", r"do not add breadcrumbs", r"no breadcrumbs",
    r"soya?[- ]free", r"without (any )?(flour|breadcrumbs|bread|wheat)", r"no flour", r"not fine flour", r"\bnot (?:plain |wheat |white )?flour\b(?! (?:tortilla|the|your))", r"un-?floured",
    r"\bas (?:fine|smooth|soft|powdery|white)(?: and \w+)? as (?:\w+ )?flour", r"\breminiscent of (?:\w+[ -]){0,3}?(?:bread|cakes?|biscuits?|cookies|pastry|toast)\b",
    r"nut[- ]free gluten[- ]free (granola|muesli|trail mix)", r"flour(-|\s)?free", r"nut[- ]free", r"wheat[- ]free",
    r"substitute with flour", r"floury (smell|streaks?|texture|potatoes?)", r"raw floury smell",
    r"nutmeg", r"butternut", r"doughnuts?", r"water chestnuts?", r"chestnut mushrooms?",
    r"nut of butter", r"knob of butter", r"chestnut[- ]brown", r"\b(no|without) (pea)?nuts\b",
    r"without (any )?(added )?(eggs? or )?(bread|breadcrumbs?|flour)", r"floured \(use gluten-free flour\)", r"pineapple", r"pine needles?",
    r"rice paper", r"rice wine", r"breadfruit", r"bread ?(and |& )?butter pickles?",
    r"as (thin|thick) as (a )?pasta( sheet)?", r"pasta[- ]like", r"pasta[- ](?:cooking )?(?:water|sauce|machine|maker|roller|attachment|bowls?|pot)", r"\bpastry (cream|bag|brush|cutter|board|scraper)",
    r"(ice|egg|choux|crème|creme) pastry",  # choux made with GF flour is checked through the flour word
    r"bread knife", r"bread machine", r"loaf (tin|pan)", r"(serrated|bread) knife", r"bread-and-butter pudding dish",
    r"(not|no|without) (one |a |any )?(grain|trace|gram|scrap|speck|pinch) of (flour|wheat)",
    r"instead of [^.;]*",   # a stated swap: "sunflower seeds instead of walnuts"
    # The importer's own warnings about bought versions (tools/import_common.py): never reworded.
    r"bought crispy onions usually contain wheat", r"bought suya spice contains peanuts", r"shredded suet from a packet is coated in wheat flour",
    r"rather than [^.;,()]*", r"in place of [^.;,()]*",
    r"wafer[- ]thin", r"(rice|edible) wafer paper", r"(muffin|cupcake|cake|loaf|pie|bun|bread|tart|cookie|biscuit|waffle|sandwich|pizza)[- ](tins?|pans?|trays?|cups?|cases?|liners?|papers?|"
    r"moulds?|molds?|wrappers?|cutters?|sheets?|irons?|makers?|machines?|stones?|wheels?|peels?|dish(es)?|plates?|racks?|knife|knives|press(es)?|weights?|cookers?)",
    r"breadboard", r"bread[- ]?(crumbs? )?(like|texture)", r"(tiger|palm|kola|betel) ?nuts?", r"satay (sticks?|skewers?)", r"\b(meat|lentil|rice|bean|salmon|turkey|beef|ham|veal|chicken|vegetable|bison|pork)[- ]loa(f|ves)\b(?! of)", r"soy(a)? ?(milk|beans?|mince|flour|protein|chunks?|curls?|lecithin|yogh?urt|cream|oil|wax|crumbles)",
    r"pastry (blender|cloth|wheel|chef|kitchen)", r"(paper|parchment|pine|baking[- ]paper) cones?", r"cone[- ]shaped", r"like (a |thin |thick )?(pancake|cake|muffin|waffle|bread|biscuit|cookie) (batter|dough|mix(ture)?)",
    r"consistency of (a |thin |thick |very )*(\w+ )?(batter|dough|bread|cake|porridge|oatmeal|gravy|pasta)", r"malt(ed)? whisk(e)?y", r"nut[- ]?(brown|coloured|colored)", r"like (a |the )?(tortellini|ravioli|wonton)s?( filling)?", r"vermicelli rice noodles",
    r"(licorice|liquorice)[- ](like|sharp\w*|flavou?rs?|notes?|taste|aroma|scent|sweetness)", r"(taste|smell|hint|flavou?r|note)s? of (licorice|liquorice)", r"a nut\b(?! ?(butter|milk|roast|mix))",
]

# Reviewed by hand: recipe id -> phrases that are fine in that recipe
# (the "allow" entries in tools/recipe_fixes.json).
_FIXES = Path(__file__).resolve().parent / "recipe_fixes.json"
ALLOW_RECIPE = {rid: f["allow"] for rid, f in
                (json.loads(_FIXES.read_text(encoding="utf-8"))["fixes"].items() if _FIXES.exists() else [])
                if f.get("allow")}

GLUTEN = re.compile(
    r"\b(wheat|flours?|floured|flouring|breadcrumbs?|panko|bread|breads|loaf|baguette|brioche|croutons?|"
    r"pastry|pastries|shortcrust|puff pastry|filo|phyllo|soy sauces?|shoyu|couscous|bulg(?:h?u|h?a)r|barley|rye|spelt|"
    r"semolina|beers?|ales?|lager|stout|malt|malted|seitan|udon|ramen|soba|langue de chat|orzo|pasta|noodles?|spaghetti|linguine|"
    r"emmer|einkorn|kamut|triticale|maida|sooji|suji|lo mein|pide|crostini|bruschetta|grissini|bread ?sticks?|english muffins?|guinness|soy bean sauce|(?:maggi|knorr|oxo) (?:\w+ )?cubes?|"
    r"tagliatelle|fettuccine|penne|macaroni|lasagne|gnocchi|tortillas?|pittas?|pitas?|naan|chapp?att?h?is?|rotis?|bhaturas?|puris?|kulchas?|"
    r"flatbreads?|crackers?|biscuits?|cookies|savoiardi|ladyfingers|sponge fingers|cake crumbs|hoisin|"
    r"oyster sauce|worcestershire|farro|freekeh|wheat berries|crumpets?|bagels?|buns?|loaves|dumpling wrappers?|"
    # bought things that are easy to overlook
    r"(?:ice[- ]cream|waffle|wafer|sugar) cones?|wafers?|cones|graham|mat[sz]oh?|mat[sz]ah?|teriyaki|croissants?|muffins?|scones?|pretzels?|cereals?|granola|muesli|corn ?flakes?|"
    r"rice krispies|weetabix|shredded wheat|bisquick|(?:cake|pancake|brownie|muffin|biscuit|cornbread|waffle|stuffing|soup|gravy|batter|baking) mix(?:es)?|"
    r"(?:bread|sage and onion|packet) stuffing|pizzas?|(?:pie|tart|flan) (?:crusts?|shells?|cases?|dough)|kama|vermicelli|wontons?|(?:egg|spring) roll wrappers?|ciabatta|focaccia|challah|"
    r"rusks?|crispbreads?|saltines?|ritz|oats|oatmeal|oat ?cakes?|gravy (?:granules|powder|browning)|soy|soya sauce|tempura|liquorice|licorice|marmite|vegemite|ovaltine|horlicks|"
    r"parathas?|lavash|injera|ravioli|tortellini|cannelloni|fusilli|rigatoni|farfalle|angel hair|fregola|ditalini|kataifi|(?:imitation|mock) crab|crab sticks?|surimi|"
    r"cream of \w+(?: \w+)? soup|(?:sponge|pound|angel food) cake|(?:on|with|over|of|buttered|garlic|french|melba) toast(?!ed|ing)|toast points?|dinner rolls?|crusty rolls?|bread rolls?|(?:wheat|oat) bran|bran flakes|wheatgerm)\b",
    re.I)
NUTS = re.compile(
    r"\b(peanuts?|peanut butter|groundnuts?|almonds?|amarett[oi]s?|cashews?|walnuts?|pecans?|pistachios?|"
    r"hazelnuts?|macadamias?|brazil nuts?|pine ?nuts?|pignoli|praline|marzipan|frangipane|nougat|satay|"
    r"pesto|nut butters?|nut oils?|nuts|candlenuts?|gianduja|nutella|chestnuts?|filberts?|cobnuts?|nut (?:mix|mixture|roast|loaf|crust|topping|filling|milk|cream|paste|meal|flour)|"
    r"trail mix|granola|muesli|turr[oó]n|mole paste|dukkah|romesco|frangelico|bombay mix|snickers|reese'?s|ferrero|m&m'?s|lupins?|lupini)\b", re.I)

# A gluten word is fine right after "gluten-free". What a thing is made of only counts for some words: rice flour
# and corn tortillas are safe, but corn bread, potato rolls and coconut biscuits are usually part wheat.
GF_SAID = re.compile(r"(gluten[- ]free|\bgf)[- ]((?!(?:or|and|with|of|on|in|to|for|from|then|plus|some|the|a|an|into|over|your|like|as|but|not|than|using|made)\b)[\w-]+[- ]){0,2}$", re.I)
MADE_OF = re.compile(
    r"\b(rice|corn|maize|chickpea|gram|buckwheat|teff|tapioca|potato|cassava|coconut|sorghum|millet|quinoa|soy|soya|banana|arrowroot|plantain|yam|cocoyam|garri|lentil|urad|moong|ragi|jowar|bajra|amaranth|konjac|"
    r"glass|sweet potato|kelp|mung bean|bean thread|cellophane|shirataki|courgette|zucchini|cauliflower|seeds?|"
    r"almond|hazelnut|walnut|pistachio|chestnut|nut|peanut|groundnut|sesame|sunflower|cashew|pecan|macadamia|flax|linseed|hemp)[- ]((?!or |and |with )\w+[- ])?$", re.I)
TAKES_MADE_OF = re.compile(r"\b(flours?|noodles?|pasta|spaghetti|linguine|tagliatelle|vermicelli|tortillas?|couscous|lasagne|ravioli)$", re.I)
VEG_BASE = re.compile(r"\b(cauliflower|lettuce|courgette|zucchini|aubergine|portobello|mushroom|polenta)[- ]((?!or |and |with )\w+[- ])?$", re.I)
TAKES_VEG = re.compile(r"\b(pizzas?|pizza crusts?|buns?|wraps?|crusts?|loaf)$", re.I)


def qualified(text, start, words):
    """Do the words just before `words` (which starts at `start`) make it the safe kind?"""
    before = text[max(0, start - 40):start]
    return bool(GF_SAID.search(before) or MADE_OF.search(before) and TAKES_MADE_OF.search(words) or VEG_BASE.search(before) and TAKES_VEG.search(words))


# Words that are fine in a gluten-free recipe whose own ingredient is the GF version,
# e.g. "drain the pasta" when the ingredient list says gluten-free pasta.
COVERED_BY = {
    "pasta": {"gf-pasta", "gf-spaghetti", "gf-lasagne"},
    "spaghetti": {"gf-spaghetti"}, "linguine": {"gf-spaghetti"}, "lasagne": {"gf-lasagne"},
    "penne": {"gf-pasta"}, "macaroni": {"gf-pasta"}, "tagliatelle": {"gf-pasta", "gf-spaghetti"},
    "fettuccine": {"gf-pasta", "gf-spaghetti"},
    "ramen": {"rice-noodles", "gf-ramen-noodles"},
    "noodle": {"rice-noodles", "glass-noodles", "gf-ramen-noodles", "gf-udon", "soba-gf", "sweet-potato-noodles",
               "rice-vermicelli", "rice-sticks", "kelp-noodles"},
    "gnocchi": {"gf-gnocchi"},
    "tortilla": {"corn-tortillas"},
    "bread": {"gf-bread"}, "bruschetta": {"gf-bread"}, "crostini": {"gf-bread"}, "breadcrumb": {"gf-breadcrumbs"}, "french toast": {"gf-bread"},
    "loaf": {"gf-bread", "gf-flour", "beef-mince", "pork-mince", "lamb-mince", "turkey-mince", "gf-breadcrumbs"}, "loaves": {"gf-bread", "gf-flour"}, "bun": {"gf-bread", "gf-flour"},
    "pastry": {"gf-pastry", "gf-flour"}, "shortcrust": {"gf-pastry", "gf-flour"}, "puff pastry": {"gf-pastry"},
    # Home-made from gluten-free flour. Bought biscuits, beer, hoisin and oyster sauce must say "gluten-free".
    "biscuit": {"gf-flour"}, "cracker": {"gf-flour"}, "cookies": {"gf-flour"},
    # The dish itself, when it's made from gluten-free flour (or oats, almonds, polenta).
    **{w: {"gf-flour", "gf-self-raising", "gf-baking-mix", "rice-flour", "ground-almonds", "gram-flour", "buckwheat-flour", "polenta", "masarepa", "masa-harina", "gf-oats", "coconut-flour", "tapioca-starch",
           "potato-starch", "cassava-flour", "teff-flour", "sorghum-flour", "millet-flour", "quinoa-flour", "glutinous-rice-flour"} for w in ("muffin", "scone")},
    "pizza": {"gf-pizza-base", "gf-flour", "gf-self-raising", "gf-bread"},
    "pie crust": {"gf-pastry", "gf-flour"}, "pie shell": {"gf-pastry", "gf-flour"}, "pie case": {"gf-pastry", "gf-flour"}, "pie dough": {"gf-pastry", "gf-flour"},
    "tart shell": {"gf-pastry", "gf-flour"}, "tart case": {"gf-pastry", "gf-flour"},
    "oats": {"gf-oats"}, "oatmeal": {"gf-oats"}, "teriyaki": {"gf-teriyaki", "tamari"}, "vermicelli": {"rice-noodles", "glass-noodles"}, "injera": {"teff-flour"},
    "pretzel": {"gf-pretzels"}, "granola": {"gf-granola", "gf-oats"}, "soya sauce": set(),
    "tempura": {"gf-flour", "rice-flour", "potato-starch", "cornflour", "tapioca-starch"}, "muesli": {"gf-oats"},
    **{w: {"gf-pasta", "gf-spaghetti"} for w in ("fusilli", "rigatoni", "farfalle", "angel hair", "ditalini")},
    "wrap": {"corn-tortillas", "rice-paper"},
}


# Home-made granola from a recipe without nuts isn't the bought kind.
NUT_COVERED_BY = {"chestnut": {"water-chestnuts"}, "chestnuts": {"water-chestnuts"}, "granola": {"gf-oats", "porridge-oats"}, "muesli": {"gf-oats", "porridge-oats"}}


def _singular(w):
    w = w.lower()
    for a, b in (("pastries", "pastry"), ("cookies", "cookies"), ("noodles", "noodle"), ("breadcrumbs", "breadcrumb"),
                 ("buns", "bun"), ("loaves", "loaves")):
        if w == a:
            return b
    return w[:-1] if w.endswith("s") and w[:-1] in COVERED_BY else w


def load_all():
    ings = {i["id"]: i for i in json.loads((DATA / "ingredients.json").read_text(encoding="utf-8"))}
    index = json.loads((DATA / "recipes" / "index.json").read_text(encoding="utf-8"))
    recipes = []
    for b in index["batches"]:
        batch = json.loads((DATA / "recipes" / b).read_text(encoding="utf-8"))
        sp = DATA / "steps" / b
        steps = json.loads(sp.read_text(encoding="utf-8")) if sp.exists() else {}
        for r in batch:
            if "steps" not in r:
                r = dict(r, steps=steps.get(r["id"], []))
            recipes.append(r)
    return ings, recipes


def facts(recipe, ings):
    flags, allergens = set(), set()
    for line in recipe["ingredients"]:
        if line.get("optional"):
            continue
        i = ings[line["id"]]
        flags |= set(i["flags"])
        allergens |= set(i["allergens"])
    gf = "gluten" not in flags and "gluten" not in allergens
    nf = not ({"nuts", "peanuts", "lupin"} & allergens) and "pine-nut" not in flags     # lupin can set off a peanut allergy
    return gf, nf


def texts(recipe, ings):
    yield "name", recipe.get("name", "")
    yield "description", recipe.get("description", "")
    for line in recipe["ingredients"]:
        if line.get("note"):
            yield f"note on {line['id']}", line["note"]
    for n, s in enumerate(recipe.get("steps", []), 1):
        yield f"step {n}", s if isinstance(s, str) else json.dumps(s)


def food_cone(text):
    """Are the cones in this text for eating ("scoop into cones") or a shape ("roll into cones", "a cone of steam")?"""
    return bool(re.search(r"ice[- ]?cream|gelato|sorbet|frozen yogh?urt|scoop|(waffle|wafer|sugar) cones?|serv\w+ (it |them )?(in|with) [^.]{0,30}\bcones?\b", text, re.I))


def strip_allowed(text, recipe_id):
    for p in ALLOW_PHRASES + ALLOW_RECIPE.get(recipe_id, []):
        text = re.sub(p, " ", text, flags=re.I)
    return text


def scan_recipe(recipe, ings):
    """Problems as (where, word, context) for one recipe."""
    gf, nf = facts(recipe, ings)
    if not (gf or nf):
        return []
    ids = {l["id"] for l in recipe["ingredients"]}
    out = []
    for where, raw in texts(recipe, ings):
        says_gf = False
        if where == "name":
            # "Banana Bread (gluten-free)": the name says so itself.
            says_gf = bool(re.search(r"gluten[- ]free|gluten- & nut-free", raw, re.I))
            raw = re.sub(r"\((gluten|nut)[^)]*\)", " ", raw)
        t = strip_allowed(raw, recipe["id"])
        if gf and not says_gf:
            for m in GLUTEN.finditer(t):
                w = m.group(0)
                if qualified(t, m.start(), w):
                    continue
                if re.match(r"\s*\(gluten[- ]free", t[m.end():], re.I):   # "oyster sauce (gluten-free)"
                    continue
                if COVERED_BY.get(_singular(w), set()) & ids or w.lower() == "cones" and not food_cone(t):
                    continue
                if w.lower().startswith("tortilla") and recipe.get("cuisine") == "spanish" and "eggs" in ids:
                    continue   # a Spanish tortilla is a potato omelette
                out.append((where, w, t[max(0, m.start() - 50):m.end() + 40].strip()))
        if nf:
            for m in NUTS.finditer(t):
                w = m.group(0)
                if re.search(r"(seeds?|sunflower|pumpkin|tiger|nut-free)[- ]$", t[max(0, m.start() - 12):m.start()], re.I) or NUT_COVERED_BY.get(w.lower(), set()) & ids:
                    continue
                out.append((where, w, t[max(0, m.start() - 50):m.end() + 40].strip()))
    return out


def scan(ings=None, recipes=None):
    if ings is None:
        ings, recipes = load_all()
    problems = []
    for r in recipes:
        for where, w, ctx in scan_recipe(r, ings):
            problems.append((r["id"], where, w, ctx))
    return problems


# ------------------------------------------------------------------ tests

def _tests():
    ings = {
        "gf-flour": {"flags": [], "allergens": []}, "plain-flour": {"flags": ["gluten"], "allergens": ["gluten"]},
        "gf-pasta": {"flags": [], "allergens": []}, "tamari": {"flags": [], "allergens": ["soya"]},
        "sunflower-seeds": {"flags": [], "allergens": []}, "walnuts": {"flags": [], "allergens": ["nuts"]},
        "egg": {"flags": ["egg"], "allergens": ["eggs"]}, "gf-oats": {"flags": [], "allergens": []},
    }

    def r(steps, ingredients=("egg",), name="Test"):
        return {"id": "t", "name": name, "description": "", "steps": steps,
                "ingredients": [{"id": i} for i in ingredients]}

    cases = [
        # (recipe, expected number of problems, label)
        (r(["Add the soy sauce."]), 1, "soy sauce in a GF recipe"),
        (r(["Add the tamari."]), 0, "tamari is fine"),
        (r(["Roll out on a lightly floured surface."]), 1, "floured surface"),
        (r(["Roll out on a surface dusted with gluten-free flour."]), 0, "GF-dusted surface"),
        (r(["Add the rice flour and cornflour."]), 0, "qualified flours"), (r(["Serve with corn bread."]), 1, "corn bread isn't safe"), (r(["Fill the potato rolls and buns."]), 1, "potato buns"),
        (r(["Toss with rice noodles, or fill corn tortillas and lettuce wraps."]), 0, "rice noodles, corn tortillas"), (r(["Crumble in the coconut biscuits."]), 1, "coconut biscuits"),
        (r(["Drain the pasta."], ("gf-pasta",)), 0, "pasta covered by GF pasta ingredient"),
        (r(["Drain the pasta."]), 1, "pasta with no GF pasta ingredient"),
        (r(["Serve with crusty bread."]), 1, "bread serving suggestion"),
        (r(["Serve with gluten-free bread."]), 0, "GF bread suggestion"),
        (r(["Scatter with the walnuts."]), 1, "walnuts in a NF recipe"),
        (r(["Scatter with the walnuts."], ("walnuts",)), 0, "walnuts in a recipe that isn't NF"),
        (r(["Cook until hazelnut-brown and smelling of toasted hazelnuts."]), 0, "figures of speech"),
        (r(["Roll into walnut-sized balls."]), 0, "walnut-sized"), (r(["Tear pieces no bigger than a walnut."]), 0, "no bigger than a walnut"), (r(["Serve with chapattis."], ("walnuts",)), 1, "chapattis"),
        (r(["Guinness will do."], ("walnuts",)), 1, "Guinness"), (r(["Dissolve the maida."], ("walnuts",)), 1, "maida"), (r(["Add the bulghur."], ("walnuts",)), 1, "bulghur"),
        (r(["Rub in until it resembles fine breadcrumbs."]), 0, "rubbed-in texture"),
        (r(["Toast the sunflower seeds instead of walnuts."]), 0, "stated swap"),
        (r(["Grate over nutmeg; add coconut milk; roast the butternut."]), 0, "false friends"),
        (r(["Beat in the praline paste."]), 1, "praline"),
        (r(["Add the almonds."], ("plain-flour",)), 1, "nut word in NF-only recipe"),
        (r(["Add the bread."], ("walnuts",)), 1, "gluten word in GF-only recipe"),
        (r(["x"], name="Peanut stew (nut-free)"), 1, "nut word in a name"),
        (r(["x"], name="Fish stew (gluten-free)"), 0, "label in a name"), (r(["x"], name="Banana Bread (gluten-free)"), 0, "a name that says so"),
        (r(["x"], name="Banana Bread"), 1, "a name that doesn't say so"), (r(["x"], name="Bread (nut-free)"), 1, "only labelled nut-free"),
        (r(["Add both soy sauces."]), 1, "plural soy sauces"),
        (r(["Serve in wafer cones."]), 1, "cones"), (r(["Scoop into cones."]), 1, "plain cones"), (r(["Roll the dough into small cones."]), 0, "a cone shape"),
        (r(["x"], name="x") | {"ingredients": [{"id": "egg", "note": "bought crispy onions usually contain wheat"}]}, 0, "our own warning"),
        (r(["Seed the chillies and toast them."]), 0, "toast as a verb"),
        (r(["Mix the oats and seeds."], ("gf-oats",), name="Muesli"), 0, "home-made muesli"), (r(["Slice wafer-thin."]), 0, "wafer-thin"),
        (r(["Press in the toasted graham crumbs."]), 1, "graham"), (r(["Spoon into a muffin tin."]), 0, "muffin tin"),
        (r(["Serve on toast."]), 1, "on toast"), (r(["Toast the spices, then toast the seeds."]), 0, "to toast"),
        (r(["Drizzle with soy and sesame."]), 1, "soy on its own"), (r(["Add the soy milk and soya beans."]), 0, "soy milk"),
        (r(["Top with granola."], ("walnuts",)), 1, "granola isn't gluten-free"), (r(["Top with nut-free granola."], ("walnuts",)), 1, "nut-free isn't gluten-free"), (r(["Add the lupini beans."]), 1, "lupin word"),
        (r(["Stir in the oats."]), 1, "oats that aren't on the list"), (r(["Stir until the consistency of thick batter."]), 0, "a comparison"),
        (r(["Add a can of cream of chicken soup."]), 1, "cream soup"), (r(["Add the nut mixture."]), 1, "nut mixture"),
    ]
    failed = 0
    for rec, want, label in cases:
        got = scan_recipe(rec, ings)
        ok = len(got) == want
        failed += not ok
        print(("PASS" if ok else "FAIL"), label, "" if ok else f"(expected {want}, got {len(got)}: {got})")

    # The automatic rewrites (tools/text_safety.py) must leave nothing for the scan to find.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import text_safety
    ings.update({"mixed-seeds": {"flags": [], "allergens": []}, "gf-bread": {"flags": [], "allergens": []},
                 "rice-noodles": {"flags": [], "allergens": []}, "gf-beer": {"flags": [], "allergens": []},
                 "polenta": {"name": "Polenta or cornmeal", "flags": [], "allergens": []}, "glutinous-rice-flour": {"name": "Glutinous (sticky) rice flour", "flags": [], "allergens": []}})
    rewrites = [
        ("Add the soy sauce and stir.", ("egg",), "tamari"),
        ("Roll out on a lightly floured surface.", ("egg",), "surface dusted with gluten-free flour"),
        ("Pour into a greased and floured 9x13-inch pan.", ("egg",), "floured (use gluten-free flour)"),
        ("Serve with crusty bread.", ("egg",), "gluten-free bread"),
        ("Serve with rye bread.", ("gf-bread",), "gluten-free bread"),
        ("Scatter with toasted walnuts.", ("sunflower-seeds",), "sunflower seeds"),
        ("Stir in the peanut sauce.", ("sunflower-seeds",), "sunflower seed sauce"),
        ("Beat in the hazelnut praline paste.", ("sunflower-seeds",), "sunflower seed praline paste"),
        ("Brown the butter to hazelnut, then add sage.", ("egg",), "Brown the butter to hazelnut"),
        ("Roll into walnut-sized balls.", ("egg",), "walnut-sized"), ("Shape it to the size and shape of a walnut.", ("egg",), "shape of a walnut"), ("At the first scent of toasty hazelnut, take it off.", ("egg",), "first nutty scent, take"),
        ("It has a distinctly hazelnut aroma.", ("egg",), "distinctly nutty aroma"), ("Toast the peanuts in a dry pan.", ("sunflower-seeds",), "Toast the sunflower seeds in"), ("Serve with toasted, salted almonds.", ("egg",), "with toasted, salted seeds"),
        ("Stir in the peanuts butter.", ("sunflower-seeds",), "the sunflower seed butter"), ("Serve with chapattis.", ("egg",), "with gluten-free flatbread"), ("Dissolve the maida/rice flour in water.", ("egg",), "the rice flour in"),
        ("Add the bulghur.", ("quinoa",), "Add the quinoa"), ("Rinse the emmer.", ("brown-rice",), "Rinse the brown rice"), ("Serve with chopped parsley, and toast by the side.", ("egg",), "and gluten-free toast by"),
        ("Crumble in the Maggi cube.", ("egg",), "the gluten-free stock cube"), ("Spread it on crostini.", ("egg",), "on gluten-free crostini"), ("Serve on whole-wheat hamburger buns.", ("egg",), "on gluten-free hamburger buns"),
        ("Fry in peanut, vegetable or sunflower oil.", ("egg",), "Fry in vegetable or sunflower oil"),
        ("Batter the fish in beer.", ("gf-beer",), "gluten-free beer"),
        ("Drain the soba noodles.", ("rice-noodles",), "rice noodles"),
        ("Press in a shortbread biscuit or langue de chat.", ("egg",), "gluten-free shortbread biscuit"),
        ("Serve in wafer cones.", ("egg",), "gluten-free wafer cones"), ("Serve on hot buttered toast.", ("egg",), "on hot buttered gluten-free toast"),
        ("Scatter over the toasted graham crumbs.", ("egg",), "gluten-free biscuit crumbs"), ("Season with soy and ginger.", ("egg",), "Season with tamari and ginger"),
        ("Form a cone from each half and fill the cone.", ("egg",), "Form a cone from each half and fill the cone."), ("Scoop into a cone.", ("egg",), "into a gluten-free cone"),
        ("Fry them (bought crispy onions usually contain wheat).", ("egg",), "usually contain wheat"), ("Mix it (bought suya spice contains peanuts).", ("egg",), "contains peanuts"),
        ("Goes well with pizza.", ("egg",), "gluten-free pizza"), ("Stir in the granola.", ("egg",), "nut-free gluten-free granola"),
        ("Glaze the soy-braised pork; use soy-free margarine.", ("egg",), "tamari-braised pork; use soy-free"), ("Day-old brioche slices soaked in custard.", ("egg",), "gluten-free bread slices soaked"),
        ("Tear up the pita bread.", ("egg",), "Tear up the gluten-free flatbread."), ("Good with corn bread or oat biscuits.", ("egg",), "gluten-free corn bread or gluten-free oat biscuits"),
        ("Serve with the buttered toast.", ("egg",), "with the buttered gluten-free toast"), ("Roll out, flouring your palms.", ("egg",), "dusting your palms with gluten-free flour"),
        ("Arrange the buns in a pan.", ("gf-flour",), "Arrange the buns in a pan."), ("Split the hamburger buns.", ("egg",), "Split the gluten-free hamburger buns."),
        ("A gluten-free flatbread of wheat dough.", ("egg",), "flatbread of rice dough"), ("Crush the whole wheat biscuits.", ("egg",), "Crush the gluten-free biscuits"), ("Crumble the corn muffin.", ("egg",), "the gluten-free corn muffin"),
        ("Serve with potato gnocchi.", ("egg",), "with gluten-free potato gnocchi"), ("Tip in the corn tortilla chips.", ("egg",), "in the corn tortilla chips (check"), ("Fold in the puffed rice cereal.", ("egg",), "the gluten-free puffed rice cereal"),
        ("Stir in the peanut flour.", ("walnuts",), "the peanut flour"), ("Tear the lavash bread.", ("egg",), "Tear the gluten-free flatbread."), ("Shape into a meat loaf.", ("egg",), "into a meat loaf"),
        ("Season with soya sauce.", ("egg",), "with tamari"), ("Serve with crusty rye, sourdough, or brown bread.", ("egg",), "Serve with gluten-free bread."),
        ("Add the plantain flour and coconut flour.", ("egg",), "the plantain flour and coconut flour"), ("Lay on the next noodle layer.", ("gf-pasta",), "next gluten-free noodle layer"),
        ("Crush the Ritz crackers with the Rice Krispies.", ("egg",), "Crush the gluten-free crackers with the gluten-free crisped rice"), ("Add the nut mixture.", ("egg",), "seed mixture"),
        ("Warm the floured tortillas.", ("egg",), "Warm the corn tortillas."), ("Fill the flour tortilla wraps.", ("egg",), "Fill the corn tortillas."), ("Mix the oat flour and salt.", ("gf-oats",), "the gluten-free oat flour and"),
        ("It is the cream, not flour, that thickens it.", ("egg",), "cream, not flour, that"), ("Grind until as fine as flour.", ("egg",), "as fine as flour"), ("Rain in the flour, stirring.", ("polenta",), "Rain in the cornmeal, stirring."),
        ("Stir in the flour.", ("glutinous-rice-flour",), "Stir in the glutinous rice flour."), ("Stick in some blanched sweet almonds.", ("egg",), "in some toasted seeds"), ("Line a pie crust with the filling.", ("egg",), "gluten-free pie crust"),
    ]
    ings.update({i: {"flags": [], "allergens": []} for i in ("quinoa", "brown-rice")})
    for text, ingredients, want in rewrites:
        rec = r([text], ingredients)
        text_safety.make_text_safe(rec, ings)
        out = rec["steps"][0]
        ok = want in out and not scan_recipe(rec, ings)
        failed += not ok
        print(("PASS" if ok else "FAIL"), "rewrite:", text, "" if ok else f"-> {out!r} {scan_recipe(rec, ings)}")
    # Names (ingredients, name -> safe name).
    names = [
        (("gf-flour",), "Lemon Pound Cake (gluten-free)", "Lemon Pound Cake (gluten-free)"), (("gf-flour",), "Meringue Cookies", "Meringue Cookies"),
        (("egg",), "Meringue Cookies", "Meringue Cookies (gluten-free)"), (("quinoa",), "Couscous Salad (gluten-free)", "Quinoa Salad (gluten-free)"),
        (("gf-flour",), "Whole-Wheat Quick Bread (gluten-free)", "Quick Bread (gluten-free)"), (("sunflower-seeds",), "Walnut Loaf (nut-free)", "Sunflower Seed Loaf (gluten- & nut-free)"),
        (("gf-beer",), "Beef and Guinness stew (gluten-free)", "Beef and Beer stew (gluten-free)"), (("egg",), "Doughnut holes", "Doughnut holes"),
    ]
    for ingredients, name, want in names:
        rec = r(["Mix."], ingredients, name=name)
        text_safety.make_text_safe(rec, ings)
        ok = rec["name"] == want and not scan_recipe(rec, ings)
        failed += not ok
        print(("PASS" if ok else "FAIL"), "name:", name, "" if ok else f"-> {rec['name']!r} {scan_recipe(rec, ings)}")
    total = len(cases) + len(rewrites) + len(names)
    print(f"{total - failed}/{total} passed")
    return failed == 0


def main():
    if "--test" in sys.argv:
        sys.exit(0 if _tests() else 1)
    problems = scan()
    for rid, where, w, ctx in problems:
        print(f"{rid} | {where} | {w} | {ctx}")
    print(f"SAFETY PROBLEMS: {len(problems)} in {len({p[0] for p in problems})} recipes")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
