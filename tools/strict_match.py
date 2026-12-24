"""Strict ingredient matching for ordinary recipe text.

The older Matcher (import_common.py) finds the longest known food inside a
name and ignores the other words. That's fine for the two curated datasets,
but in everyday recipes the other words matter: "cream of mushroom soup"
(usually thickened with wheat) isn't mushrooms, and "chicken-flavoured rice
mix" isn't chicken or rice.

So here every word must be accounted for: part of a known food phrase, or on
the BENIGN list of words that never change what a food is ("chopped",
"large", "cold"). Anything else and the line isn't matched, and the whole
recipe is left out. For someone with coeliac disease, leaving a recipe out is
always better than guessing.

    python tools/strict_match.py      runs the built-in tests

load_strict() adds the wider wording in tools/ingredient_extra.txt. That
wording is only used here, so it never changes how the older sources match.
"""

import re
import sys
import unicodedata

from import_common import TOOLS, _phrases, add_weights, ingredient_from_row, load_ingredients
from ingnorm import norm

# ------------------------------------------------------------------ words

SPELLING = {"leave": "leaf", "loave": "loaf", "halve": "half", "knive": "knife", "calve": "calf",
            "chile": "chilli", "chili": "chilli", "chilly": "chilli", "chily": "chilli",
            "yoghurt": "yogurt", "yoghourt": "yogurt", "colour": "color", "coloured": "colored", "colouring": "coloring",
            "flavour": "flavor", "flavoured": "flavored", "flavouring": "flavoring", "omelet": "omelette",
            "centre": "center", "litre": "liter", "fibre": "fiber", "caramelised": "caramelized", "pasteurised": "pasteurized",
            "dessicated": "desiccated", "barbeque": "barbecue", "donut": "doughnut", "seasame": "sesame", "parmesean": "parmesan",
            "parmasan": "parmesan", "mozarella": "mozzarella", "mozzerella": "mozzarella", "cinammon": "cinnamon", "corriander": "coriander",
            "tumeric": "turmeric", "vinager": "vinegar", "tomatoe": "tomato", "potatoe": "potato", "brocolli": "broccoli",
            "margerine": "margarine", "shalot": "shallot", "parsely": "parsley", "tyme": "thyme", "cardamon": "cardamom", "zuchini": "zucchini"}


def canon(w):
    """One form for singular, plural and common spellings: 'berries' and 'berry',
    'chiles' and 'chilli'. Only used for comparing, never shown."""
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    if len(w) > 3 and w.endswith("ie"):
        w = w[:-2] + "y"
    elif len(w) > 4 and w.endswith("oe"):
        w = w[:-1]
    elif len(w) > 4 and w.endswith(("che", "she", "xe", "sse", "zze")):
        w = w[:-1]
    return SPELLING.get(w, w)


def key_of(text):
    return " ".join(canon(w) for w in norm(text).split())


BENIGN_TEXT = """
a an the of in into with without from at on by as and or per each to about such like any some your you own is are be it its this that
if use used using needed need necessary desired required preferably preferred ideally possible available usually choice choose
chosen favorite favourite liking like likes amount quantity total equivalent equal parts part more less extra additional enough few several bit little
chopped minced crushed cut sliced diced cubed grated shredded ground mashed pressed peeled unpeeled skinned cored seeded stoned
destoned deseeded unseeded trimmed untrimmed cleaned washed unwashed scrubbed rinsed unrinsed dried dry drained soaked squeezed beaten whisked separated melted softened chilled cold cool cooled
warm lukewarm warmed hot heated boiling boiled cooked uncooked precooked parboiled steamed roasted toasted untoasted fried grilled frozen thawed defrosted
refrigerated room temperature packed unpacked loosely tightly firmly lightly heaping heaped level rounded scant generous sifted unsifted
halved quartered torn snipped slivered julienned julienne crumbled cracked bruised split splitted butterflied deveined shelled unshelled shucked husked hulled
podded pitted unpitted deboned boned boneless bone bones skin skinless skinned skins peel removed discarded reserved divided separately finely coarsely
roughly thinly thickly freshly fresh fine coarse thin thick small smaller medium large larger big jumbo giant tiny long short round whole half halves
quarter quarters third piece pieces chunk chunks chunky cube cubes strip strips slice slices wedge wedges ring rings round rounds dice matchstick
matchsticks batons bite bitesize sized size sizes inch inches cm mm centimetre centimeter centimetres centimeters diameter length lengthwise lengthways
crosswise diagonally diagonal width wide deep square squares shape shaped baby young old mature new ripe unripe overripe very firm tender soft
crisp crunchy juicy sweet tart sour mild sharp strong hot spicy plain natural pure real good quality best high low reduced fat lowfat nonfat free
light dark extra virgin refined unrefined unbleached bleached enriched organic range wild farmed local seasonal unwaxed waxed
unsalted salted sodium no added unsweetened sweetened canned tinned tin can cans bottled jarred jar store bought shop homemade home
prepared ready made instant quick regular ordinary normal standard common commercial white red green yellow black brown orange purple golden pink blue
head heads bulb bulbs stalk stalks stem stems leaf leaves sprig sprigs bunch bunches ear ears floret florets kernel kernels
root roots top tops end ends tip tips heart hearts rib ribs tail tails center centre middle lean trimmed
mixed assorted various different kind kinds type types variety varieties brand style
according taste garnish garnishing serving serve decoration decorating decorate sprinkling dusting greasing brushing frying coating topping
optional approximately approx around roughly also well just only still both either etc eg ie see note notes below above recipe
time until them they not but do don when while before after then up down off out over under through between all
one two three four five six seven eight nine ten dozen couple oz ounce ounces pound pounds lb lbs g kg gram grams ml l litre liter cup cups tbsp tsp
tablespoon tablespoons teaspoon teaspoons pinch dash handful package packages packet packets pack bag bags box container carton block bar
american english british european italian french greek spanish mexican indian thai chinese japanese korean turkish asian african
nigerian ethiopian jamaican danish dutch german irish persian lebanese moroccan vietnamese hungarian polish russian egyptian
day days s t x n quarts quart pint pints gallon stick sticks sheet sheets fillet fillets filet filets steak steaks loin cutlet cutlets joint
liquid juice juices undrained including include plus another other others same
broken bent bashed smashed pounded flattened scored rolled squashed pulled picked plucked gutted scaled filleted pan
stale leftover overnight previously ahead weight weighing measured approximate average
thickness apiece good full thawed blanched unblanched washed patted pat clean cleaned fluid ounce healthy lightly beated
spoonful squirt squeeze grating grind textured overly slightly barely moderately super quite huge fair portion portions eating cooking kosher
starchy imported potable moist live pre sauteed ripped shaved measure bowl plate mini unsliced meltable melty crumbly cupful suitable selection brick
non iodized reheated leaved flavorless bottle bottles quantity jumbo tidy extremely ultra plump giant handfull knob nub sliver slivers splash drizzle dollop
"""
BENIGN = {canon(w) for w in BENIGN_TEXT.split()}
# Words that must never be treated as harmless, even by accident.
NEVER = re.compile(r"\b(soups?|mix|mixes|stuffing|gravy|sauce|paste|crumbs?|breaded|battered|flavou?red|seasoned|imitation|substitute|filling|crust|"
                   r"dressing|spread|cereal|crackers?|cookies?|biscuits?|cakes?|pastry|dough|batter|bouillon|powder|flour|malt\w*|wheat\w*|"
                   r"barley|rye|bran|germ)\b")
STOP = re.compile(r"\b(?:such as\b|like (?:a |an )?|e\.g\.?|eg\b|i\.e\.?|ie\b|preferably|ideally|depending|according|if |until |which |that |cut (?:in|into|to)\b|"
                  r"as needed|as required|as desired|to cover|enough (?:to|for)|for |per |plus |at room|to taste|of your|of choice|to garnish|to serve|to decorate|to dust|to grease|to sprinkle|to fry|"
                  r"chopped into|sliced into|broken into|torn into|in chunks|in pieces|in \d|in small|in large|in thin|in bite|on the side|and cut|and chopped|and sliced|and diced|and peeled|and minced|"
                  r"and drained|and rinsed|and grated|and cubed|and crushed|and seeded|and deseeded|and trimmed|and cleaned|and shredded|and separated|and mashed|and halved|and quartered|and cooled|and cored|and finely|and thinly|and roughly|"
                  r"and washed|and patted|and cooked|and pitted|and soaked|and boiled|and beaten|and melted|and packed|and coarsely|and lightly|and very|and slightly|"
                  r"in (?:its|their|a little|a light|light|heavy|a) |in (?:brine|syrup|juice|water|(?:olive |vegetable |sunflower )?oil|vinegar)\b|packed in|mixed with|dissolved in|made (?:from|with)|"
                  r"soaked in|stirred into|tied in|with (?:the )?(?:skins?|bones?|stems?|seeds?|tops?|leaves|heads?|tails?|shells?|large|small|bone)\b|"
                  r"to (?:dredge|coat|finish|roll|top|drizzle|season|brush|thicken|moisten|cook|bind|form|poach|boil|cover|make|line|use|sweeten|fill|soak|spread|thin)\b)")

CHEESES = set("cheddar mozzarella parmesan veg-hard-cheese feta cream-cheese mascarpone ricotta cottage-cheese paneer halloumi goats-cheese "
              "blue-cheese gruyere pecorino cotija semi-hard-cheese brie-camembert cottage-cheese-tub".split())
HERBS = set("coriander basil parsley mint dill garlic-chives chives lemongrass curry-leaves thyme rosemary sage tarragon chervil lovage "
            "fresh-oregano epazote marjoram dried-oregano mixed-herbs bay-leaf fenugreek-leaves kaffir-lime-leaves pandan celery-leaves bouquet-garni".split())
# Leftover words that are harmless only for some kinds of food.
KIND_WORDS = [
    (lambda i: i["id"] in CHEESES, "cheese block log wheel shaving shred curd rind"),
    (lambda i: i["storage"] == "spices" and i["id"] not in ("spice-blend", "salt"), "powder powdered seed pod strand thread spice quill bark"),
    (lambda i: i["id"] in HERBS, "flake leaf sprig weed herb branch twig flat curly broad pot"),
    (lambda i: i["id"] in ("ginger", "galangal"), "thumb knob nub"),
    (lambda i: i["aisle"] == "bakery", "loaf slice sandwich"),
    (lambda i: i["id"] == "pork-ribs", "slab rack"),
    (lambda i: i["id"] in ("squid", "octopus"), "mantle tentacle"),
    (lambda i: i["id"] == "vanilla", "essence flavoring extract paste powder bean pod seed"),
    (lambda i: "meat" in i["flags"], "meat joint roast boiling stewing braising roasting prime grade"),
    (lambda i: "fish" in i["flags"] or "shellfish" in i["flags"], "meat side"),
    (lambda i: i["aisle"] == "fruit-veg", "flesh spear fruit vegetable"),
    (lambda i: i["id"] in ("water",), "ice filtered bottled"),
]
KIND_WORDS = [(f, {canon(w) for w in ws.split()}) for f, ws in KIND_WORDS]

# Brand names that say nothing about what the food is.
BRANDS = re.compile(r"\b(king arthur|bob'?s red mill|hershey'?s?|kraft|heinz|goya|badia|mccormick|pillsbury|lee kum kee|trader joe'?s?|swanson|nestle|"
                    r"del monte|hellmann'?s|best foods|land o'? lakes|philadelphia|old el paso|la costena|domino)\b(?!\s+(?:cube|bar|kiss|syrup|seasoning|adobo|sazon|sauce|cream cheese))")
# "Toppings of your choice": the cook decides, so there's nothing to list.
FREE_CHOICE = re.compile(r"^(?:any |your |favou?rite |other |additional |desired |optional |extra |assorted |various )*(?:toppings?|garnish(?:es)?|add ?ins?|accompaniments?)"
                         r"(?: of (?:your )?(?:own )?choice| as (?:desired|needed|necessary|you like)| to taste| optional| if desired)*$")
# A sentence of advice inside the ingredient list, not an ingredient.
ADVICE = re.compile(r"\b(can be (?:used|made|substituted|added)|may be (?:used|substituted|added)|if you (?:want|prefer|like|don't)|not (?:readily )?available|"
                    r"this recipe|you (?:can|may|might|should)|the preferred|will result|gives? more)\b")

# Things that turn up in ingredient lists but aren't food.
NOT_FOOD = re.compile(
    r"^(?:(?:a|an|the|some|few|small|large|medium|long|short|wooden|bamboo|metal|clean|plastic|disposable|heavy|duty|kitchen|cooking|baking|"
    r"reusable|sterilized|sterilised|round|square|paper|of|piece|pieces|sheet|sheets|roll|wide|soaked|cocktail|candy|instant|read|meat|oven|safe|cup|"
    r"inch|non|stick|greased|cotton|unbleached|natural|thin|strong|extra|double|layered|aluminum|aluminium|tin|cupcake|muffin|cookie|biscuit)\s+)*"
    r"(?:skewers?|toothpicks?|cocktail sticks?|cheese ?cloth|muslin(?: cloth)?|thermometers?|(?:butcher ?s? |kitchen )?(?:twine|string)|"
    r"foil|parchment(?: paper)?|baking paper|baking parchment|wax(?:ed)? paper|greaseproof paper|paper towels?|kitchen (?:paper|towels?)|"
    r"plastic wrap|cling ?film|zip ?lock bags?|ziploc bags?|freezer bags?|zip top bags?|piping bags?|pastry bags?|ice cream maker|ice cream machine|"
    r"popsicle sticks?|lollipop sticks?|craft sticks?|ice pop molds?|popsicle molds?|muffin (?:tin|tray|pan)s?|(?:cupcake|muffin) liners?|liners?|paper cases?|"
    r"baking (?:tray|sheet|dish|pan)s?|cookie (?:cutter|sheet)s?|mason jars?|jam jars?|gloves|rubber gloves|blender|food processor|"
    r"mortar and pestle|rolling pin|sieve|strainer|colander|saucepan|frying pan|skillet|wok|pressure cooker|slow cooker|grill|smoker|"
    r"candles?|ribbon|napkins?|straws?|tongs|spray bottle|wire rack|bundt pan|springform pan|loaf pan|pie (?:dish|plate|pan|weights?)|baking beans|"
    r"bamboo mat|sushi mat|rolling mat|pizza stone|dutch oven|cast iron (?:pan|skillet)|stand mixer|hand mixer|whisk|spatula|"
    r"cake (?:tin|pan|board|rack|circle)s?|ramekins?|molds?|moulds?|bowls?|pots?|plates?|patience|love|time)$")


# "chicken or vegetable stock" is chicken stock, so the first choice borrows these endings.
SHARED_ENDINGS = {canon(w) for w in """stock broth bouillon vinegar oil sauce flour juice zest rind paste powder mince soup sausage wine milk cream
                                       cheese seed syrup sugar noodle tortilla gravy granules cube cubes bun roll bread cracker dough pastry
                                       mix dressing pasta bean leaf""".split()}
# "chicken and herb seasoning" is one product, not chicken plus herbs.
ONE_PRODUCT = {canon(w) for w in "seasoning mix sauce dressing soup rub stuffing flavoring blend filling spread dip relish marinade gravy cracker crisp".split()}
# Grains and the like: "oat, corn, or granola cereal" is three cereals, not some sweetcorn.
GRAIN = re.compile(r"\b(corn|maize|rice|oats?|wheat|rye|barley|bran|buckwheat|quinoa|millet|spelt|potato|tapioca|almond|soya?|chickpea|egg|multi ?grain|whole ?grain)\W*$")
STANDS_ALONE = set("salt black-pepper white-pepper butter sugar brown-sugar olive-oil vegetable-oil water eggs milk garlic onion soy-sauce tamari fish-sauce "
                   "tomato-puree ketchup mayonnaise honey".split())


def ascii_low(s):
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


# ------------------------------------------------------------------ the extra wording

def load_extra(ingredients, p2i, path=TOOLS / "ingredient_extra.txt", weights=True):
    """Adds tools/ingredient_extra.txt to the ingredients and wording. Returns
    (all ingredients, canonical phrase -> id, problems, wording it overrides).
    weights=False leaves the given ingredients' spoon and cup weights for later (see load_ingredients)."""
    by_id = {i["id"]: add_weights(i) if weights else i for i in ingredients}
    problems, overrides = [], []
    base = {}
    for p, iid in p2i.items():
        k = " ".join(canon(w) for w in p.split())
        if k in base and base[k] != iid:
            # singular and plural can mean different things ("clove"/"cloves"): the exact wording wins
            iid = p2i.get(k, base[k])
        base[k] = iid
    extra, where = {}, {}
    rows = [(n, l) for n, l in enumerate(path.read_text(encoding="utf-8").splitlines(), 1) if l.strip() and not l.startswith("#")]
    order = list(ingredients)
    wording = []
    for n, line in rows:
        if line.startswith("+"):
            iid, _, phrases = line[1:].partition("|")
            wording.append((n, iid.strip(), phrases))
            continue
        cols = [c.strip() for c in line.split("|")]
        if len(cols) != 10:
            problems.append(f"extra line {n}: {len(cols)} columns ({cols[0]})")
            continue
        if cols[0] in by_id:
            problems.append(f"extra line {n}: {cols[0]} already exists")
            continue
        ing = ingredient_from_row(cols, f"extra line {n}", problems)
        if ing:
            add_weights(ing)
            by_id[ing["id"]] = ing
            order.append(ing)
            name = "" if re.search(r"[(,]", cols[1]) else ", " + cols[1]     # its own name always matches it
            wording.append((n, cols[0], cols[2] + name))
    for n, iid, phrases in wording:
        if iid not in by_id:
            problems.append(f"extra line {n}: unknown id {iid}")
            continue
        for p in _phrases(phrases):
            k = key_of(p)
            if not k:
                problems.append(f"extra line {n}: '{p}' has no words left")
                continue
            if k in extra:
                if extra[k] != iid:
                    problems.append(f"extra line {n}: '{p}' ({iid}) is already {extra[k]} on line {where[k]}")
                continue
            extra[k], where[k] = iid, n
            if k in base and base[k] != iid:
                overrides.append((p, base[k], iid))
    merged = {**base, **extra}
    names = {i["name"] for i in ingredients}
    for i in order:
        if i["name"] in names and i not in ingredients:
            problems.append(f"{i['id']}: the name '{i['name']}' is already used")
    return order, merged, problems, overrides


def load_strict():
    """(ingredients, StrictMatcher, problems, overrides)."""
    ings, p2i, problems = load_ingredients()
    order, merged, more, overrides = load_extra(ings, p2i)
    return order, StrictMatcher(merged, {i["id"]: i for i in order}), problems + more, overrides


# ------------------------------------------------------------------ matching

# Different foods whose names look like a known food plus a harmless word.
OTHER_FOOD = re.compile(r"\b(african pears?|head cheese|prickly pears?|custard apples?|(?:guinea corn|sorghum|millet)(?: stalk| stalks)? (?:leaf|leaves)|"
                        r"ice cream salt|bread ?fruit chips|corn ?dogs?)\b")


# In a later comma part: examples of the food, or something done to a part of it.
EXAMPLES = re.compile(r"\b(such as|for example|e\.g|eg|for instance|including|preferably|ideally|like(?! to\b))\b")
ABOUT_IT = re.compile(r"\b(removed|discarded|reserved|separated|scraped|trimmed off|cut off|taken off|taken out|saved|left on|left in|set aside|intact|attached|picked off|squeezed out|drained off)\b")


class StrictMatcher:
    def __init__(self, phrases, ing_by_id):
        self.p2i = phrases
        self.ings = ing_by_id
        self.maxlen = max(len(p.split()) for p in phrases)

    def best(self, key):
        """(id, phrase, start word) of the longest known phrase in a canonical key."""
        words = key.split()
        for n in range(min(self.maxlen, len(words)), 0, -1):
            hits = [(i, " ".join(words[i:i + n])) for i in range(len(words) - n + 1)]
            hits = [(i, p) for i, p in hits if p in self.p2i]
            if hits:
                i, p = max(hits, key=lambda h: len(h[1]))
                return self.p2i[p], p, i
        return None, None, 0

    def harmless(self, w, iid):
        ing = self.ings[iid]
        if any(w in ws and f(ing) for f, ws in KIND_WORDS):
            return True
        if NEVER.fullmatch(w):
            return False
        if w in ("dried", "dry") and ing["aisle"] == "fruit-veg" and iid not in HERBS:
            return False            # a dried tomato isn't a tomato
        return w in BENIGN

    def segment(self, seg):
        """(id, leftover words) for one food name with no 'and'/'or' in it."""
        key = key_of(seg)
        if not key:
            return None, []
        iid, phrase, at = self.best(key)
        words = key.split()
        if phrase == "green" and not re.search(r"\bgreens\b", seg, re.I):     # "2 green and 2 red peppers"
            iid = None
        if phrase == "pepper" and iid == "black-pepper" and re.search(r"\bpeppers\b|\b(?:chopped|sliced|blended|diced|seeded|deseeded)\b", seg, re.I):
            return None, ["pepper (which kind?)"]
        if phrase == "kidney" and not re.search(r"\bkidneys\b|\b(?:beef|calf|lamb|pig|pork|veal|ox)\b", seg, re.I):     # "kidney, black, or pinto beans"
            return None, ["kidney (beans or offal?)"]
        if phrase == "grape" and re.search(r"\bleaf|\bleaves\b", seg, re.I):
            return None, ["grape leaves"]
        if phrase == "chip" and re.fullmatch(r"\W*chips?\W*", seg, re.I):   # crisps, tortilla chips or chocolate?
            return None, ["chips (which kind?)"]
        if not iid:
            return None, [w for w in words if w not in BENIGN and len(w) > 1]
        rest = words[:at] + words[at + len(phrase.split()):]
        # "gluten-free baking powder": fine when the match has no gluten anyway.
        if "gluten" in rest and "free" in rest and "gluten" not in self.ings[iid]["allergens"]:
            rest.remove("gluten")
            rest.remove("free")
        left = [w for w in rest if len(w) > 1 and not self.harmless(w, iid)]
        # A leftover that is the same food again ("garlic ... garlic cloves") is fine.
        left = [w for w in left if self.p2i.get(w) != iid]
        return iid, left

    def unsafe(self, iid):
        i = self.ings[iid]
        return bool({"gluten", "nuts", "peanuts"} & set(i["allergens"])) or "pine-nut" in i["flags"]

    def head(self, text):
        """[ids], leftover words, text of the alternative that was used."""
        key_text = re.sub(r"[-/]", lambda m: " or " if m.group(0) == "/" else " ", text)
        whole = key_of(key_text)
        iid, phrase, _ = self.best(whole) if whole else (None, None, 0)
        if iid and (" or " in phrase or " and " in phrase):     # a known phrase covers the "and"/"or"
            i, left = self.segment(key_text)
            extra = set(whole.split()) - set(phrase.split())
            if not left and " or " not in whole.replace(phrase, " ") and not extra & {"ground", "minced", "mince"}:
                return [i], [], text
        if re.search(r"\bor\b", key_text):
            alts = [a.strip() for a in re.split(r"\bor\b", key_text) if a.strip()]
            if not alts:
                return [], ["(no match)"], text
            slashed = "/" in text and not re.search(r"\bor\b", text)
            got, odd = [], []
            for n, a in enumerate(alts):
                ids, left, _ = self.head(a)
                for later in alts[n + 1:]:
                    # "chicken or vegetable stock": lend the first alternative a later one's ending
                    mine = self.best(key_of(a))[1] or ""
                    tail_words = norm(later).split()
                    borrowed = False
                    for k in range(1, len(tail_words)):
                        cand = norm(a) + " " + " ".join(tail_words[k:])
                        ci, cl = self.segment(cand)
                        cp = self.best(key_of(cand))[1] or ""
                        borrow = not ids or left or (len(cp) > len(mine) and canon(tail_words[-1]) in SHARED_ENDINGS)
                        if ci and not cl and borrow and set(key_of(a).split()) & set(cp.split()):
                            ids, left, a, borrowed = [ci], [], cand, True
                            break
                    if borrowed:
                        break
                if ids and not left:
                    got.append((ids, a))
                elif left and not (n and re.match(r"\W*(?:an |any |some )?(?:other|another|any|similar|equivalent|something|more|so|few drops)\b", a)):
                    odd += left
            if not got:
                return [], self.head(alts[0])[1] or ["(no match)"], alts[0]
            # An alternative with words we don't know may change what the line means
            # ("vegetable- or tom yam-quick noodles"), so it isn't guessed.
            if odd:
                return [], ["or"] + odd, text
            safe = [g for g in got if not any(self.unsafe(i) for i in g[0])]
            # "Crushed peanuts/sesame" may well mean both, so it counts as both.
            if slashed and safe and len(safe) < len(got):
                risky = [g for g in got if g not in safe]
                both = list(dict.fromkeys(i for g in risky + (safe if re.search(r"\bmix(?:ed|ture)?\b", text) else []) for i in g[0]))
                return both, [], risky[0][1]
            # Prefer an alternative that's gluten-free ("soy sauce or tamari" -> tamari).
            pick = safe[0] if safe and any(self.unsafe(i) for i in got[0][0]) else got[0]
            return pick[0], [], pick[1]
        if re.search(r"\band\b|&|\+", key_text):
            ids, left = [], []
            split = re.split(r"\band\b|&|\+", key_text)
            tail_words = norm(split[-1]).split()
            if tail_words and canon(tail_words[-1]) in ONE_PRODUCT:
                first = self.segment(split[0])[0]
                if first and first not in STANDS_ALONE and canon((norm(split[0]).split() or [""])[-1]) not in ONE_PRODUCT:
                    return [], ["product: " + whole], text
            for part in split:
                if not key_of(part):
                    continue
                i, l = self.segment(part)
                if not i and re.fullmatch(r"\W*(red|green|yellow|orange|white|black|brown|dark|light|sweet|hot)\W*", part):
                    for k in range(1, len(tail_words)):        # "green and red bell peppers"
                        i, l = self.segment(part + " " + " ".join(tail_words[k:]))
                        if i and not l:
                            break
                if i and i not in ids:
                    ids.append(i)
                left += l
            return ids, left, text
        i, left = self.segment(key_text)
        return ([i] if i else []), left, text

    def cut(self, text):
        """The text up to its first "for frying", "and chopped" or similar. "Basil and grated
        parmesan" isn't cut: a food follows the "and grated"."""
        for m in STOP.finditer(text):
            if m.start() <= 2:
                return text
            after = text[m.end():]
            if m.group(0).startswith("and ") and not re.match(r"\W*(?:with|in|into|for|from|to|at|on|until|by|or|as|then|cut)\b", after) \
                    and self.best(key_of(after))[0]:
                continue
            return text[:m.start()]
        return text

    def match(self, raw):
        """(ids, problem or None, wording used). Every word must be known.
        ([], None, "") means the line isn't food (skewers, foil)."""
        t = ascii_low(raw)
        t = re.sub(r"\([^)]*\)", " ", t)
        if len(t) > 60 and not re.match(r"\W*\d", t) and ADVICE.search(t):
            return [], None, ""
        if OTHER_FOOD.search(t):
            return [], "another food: " + OTHER_FOOD.search(t).group(0), raw
        t = re.sub(r"[*\"]|\b\d+(?:\.\d+)?\s*%?", " ", t)
        t = BRANDS.sub(" ", t)
        if re.search(r"\b(?:nuts?|pecans?|walnuts?|hazelnuts?|almonds?)\b", t):       # butternuts are walnuts; one butternut is a squash
            t = re.sub(r"\bbutternuts?\b(?! squash)", "walnuts", t)
        plain = re.sub(r"\s+", " ", re.sub(r"[^a-z ]", " ", t)).strip()
        first = re.sub(r"\s+", " ", re.sub(r"[^a-z ]", " ", re.split(r",| soaked| for | to ", t)[0])).strip()
        if NOT_FOOD.match(plain) or NOT_FOOD.match(first) or FREE_CHOICE.match(plain):
            return [], None, ""
        # "beef, chicken or vegetable bouillon" is beef bouillon
        t = re.sub(r"\b(beef|chicken|vegetable|veal|lamb|pork|turkey|fish)\s*,\s*(?:\w+\s*,\s*)*\w+\s*,?\s+(?:and/)?or\s+\w+\s+(stock|broth|bouillon)\b.*", r"\1 \2", t)
        # "kidney, black, or pinto beans" is kidney beans
        t = re.sub(r"\b(kidney|black|pinto|white|navy|cannellini|red|borlotti|lima|great northern)\s*,\s*(?:\w+\s*,?\s+)*?(?:and/)?or\s+\w+\s+beans?\b", r"\1 beans", t)
        # "beans, black or pinto" is black beans
        t = re.sub(r"^(\W*)beans?\s*,\s*(kidney|black|pinto|white|navy|cannellini|borlotti|lima|great northern)\b(?:\s*,?\s*(?:or\s+)?(?:kidney|black|pinto|white|navy|cannellini|borlotti|lima|great northern))*\b", r"\1\2 beans", t)
        # "olive, corn or sunflower oil" is olive oil
        t = re.sub(r"^((?:(?!peanut|groundnut).)*?)\b(olive|vegetable|corn|sunflower|canola|rapeseed)\s*,\s*(?:\w+\s*,?\s+)*?(?:and/)?or\s+\w+\s+oil\b", r"\1\2 oil", t)
        parts = [p.strip() for p in re.split(r"[,;:]| - | -- ", t) if p.strip()]
        if not parts:
            return [], "empty", raw
        ids = left = None
        used = 1
        pick = raw
        for k in range(1, min(4, len(parts)) + 1):
            text = " ".join(parts[:k])
            text_cut = self.cut(text)
            ids, left, pick = self.head(text_cut)
            if not ids and text_cut != text and not left:      # "peeled and chopped apple"
                again = re.sub(r"\b(peeled|crushed|soaked|sliced|steamed|chopped|boiled|cored|seeded|washed),? and\b", " ", text)
                ids, left, pick = self.head(self.cut(again))
            used = k
            if ids:
                break
        if not ids:
            return [], "not recognised: " + (" ".join(left or []) or parts[0])[:60], raw
        if left:
            return [], "extra words: " + " ".join(left) + f" [{'+'.join(ids)}]", raw
        # "Garlic, tomato, and naga sauce" is one product with a name we don't know.
        tail = norm(parts[-1]).split()
        if len(parts) > used and re.match(r"(and|&)\b", parts[-1]) and tail and canon(tail[-1]) in ONE_PRODUCT:
            i, l = self.segment(re.sub(r"^(and|&)\s+", "", parts[-1]))
            if not i or l:
                return [], "product: " + parts[-1][:50], raw
        # "butter, coconut oil, or shortening" is a choice: only one of them is used.
        for n, p in enumerate(parts[used:]):
            m = re.match(r"(?:and/)?or\s+(.*)$", p)
            if m and self.segment(m.group(1))[0]:
                options = [(ids, pick)]
                ending = (norm(m.group(1)).split() or [""])[-1]
                for q in parts[used:used + n] + [m.group(1)]:
                    i, l = self.segment(q)
                    if q != m.group(1) and (canon(ending) in SHARED_ENDINGS or canon(ending) == "cereal"):
                        ci, cl = self.segment(q + " " + ending)          # "corn" borrows "cereal"
                        if ci and not cl:
                            i, l, q = ci, cl, q + " " + ending
                        elif GRAIN.search(q):
                            continue
                    if i and not l:
                        options.append(([i], q))
                safe = [o for o in options if not any(self.unsafe(i) for i in o[0])]
                if safe and any(self.unsafe(i) for i in ids):
                    return safe[0][0], None, safe[0][1]
                return ids, None, pick
        # Later comma parts that are themselves foods ("salt, pepper, paprika") are extra ingredients.
        for n, p in enumerate(parts):
            if EXAMPLES.search(p):          # "jam, such as cherry, plum": what follows are examples of it
                parts = parts[:n]
                break
        alone = list(ids)
        for p in parts[used:]:
            if re.match(r"(or|and/or|preferably|such|like|e\.?g|i\.?e|not|no|without|cut|from|for|in|with|as|to|at|if|until|optional)\b", p):
                continue
            if ABOUT_IT.search(p) or ("garlic" in ids and re.match(r"(?:the |all )?cloves\b", p)):      # "seeds removed", "cloves peeled"
                continue
            if re.search(r"\bor\b", p):     # "butter, margarine, oil or cooking spray" is a choice, so only the first is used
                i, l = self.segment(re.split(r"\bor\b", p)[0])
                if i and not l and not any(self.unsafe(x) for x in ids if x not in alone):
                    ids = list(alone)
                continue
            p2 = re.sub(r"^and\s+", "", p)
            both = [self.segment(x) for x in re.split(r"\band\b|&", p2) if key_of(x)]     # "..., paprika and turmeric"
            if len(both) > 1 and (any(not i or l for i, l in both) or canon((norm(p2).split() or [""])[-1]) in ONE_PRODUCT):
                both = [self.segment(p2)]
            for (i, l), words in zip(both, re.split(r"\band\b|&", p2) if len(both) > 1 else [p2]):
                if i and not l and i not in ids and i not in ("water",) and len(norm(words).split()) <= 3:
                    if [w for w in key_of(words).split() if w not in BENIGN]:
                        ids.append(i)
        return ids, None, pick


# ------------------------------------------------------------------ tests

def _tests():
    ings, m, problems, _ = load_strict()
    fails = len(problems)
    for p in problems:
        print("PROBLEM", p)
    for raw, want in [
        ("garlic cloves, minced", ["garlic"]), ("garlic powder", ["garlic-granules"]), ("fresh serrano chilies", ["green-chilli"]),
        ("cream of mushroom soup", ["cream-soup"]), ("soy sauce or tamari", ["tamari"]), ("flour or corn tortillas", ["corn-tortillas"]),
        ("salt and freshly ground black pepper", ["salt", "black-pepper"]), ("chicken or vegetable stock", ["gf-chicken-stock"]),
        ("all-purpose flour", ["plain-flour"]), ("self-raising flour", ["self-raising-flour"]), ("gluten-free baking powder", ["baking-powder"]),
        ("bamboo skewers", []), ("aluminum foil", []), ("dried cranberries", None), ("sun-dried tomatoes", ["sun-dried-tomatoes"]),
        ("cooked rice", ["cooked-rice"]), ("graham cracker crust", None), ("mole paste", ["mole-paste"]),
        ("unsweetened cocoa powder", ["cocoa"]), ("unicorn dust", None), ("chicken flavored rice mix", None), ("breaded chicken breasts", None),
        ("dried tomatoes", None), ("extra-virgin olive oil", ["olive-oil"]), ("eggs, beaten", ["eggs"]), ("large egg yolks", ["egg-yolks"]),
        ("paprika or cayenne pepper", ["paprika"]), ("ground beef or lamb", ["beef-mince"]), ("red or green bell pepper", ["red-pepper"]),
        ("warm half and half", ["single-cream"]), ("red and white cabbage", ["red-cabbage", "white-cabbage"]), ("mustard greens", ["mustard-greens"]),
        ("peeled and chopped apples", ["apple"]), ("bamboo skewers, soaked in water 30 minutes", []), ("toppings of your choice", []),
        ("chickpeas in brine", ["chickpeas"]), ("King Arthur all-purpose flour", ["plain-flour"]), ("flour mixed with water", ["plain-flour"]),
        ("hamburger or potato buns", None), ("low sodium beef, chicken or vegetable bouillon", ["gf-beef-stock"]), ("chicken and herb seasoning", ["spice-blend"]), ("cheese and ham filling", None),
        ("vegetable- or tom yam-quick noodles", None), ("vermicelli noodles", ["vermicelli-wheat"]), ("rice vermicelli", ["rice-noodles"]),
        ("salt and Italian seasoning", ["salt", "mixed-herbs"]), ("oil to fill the pot or fryer", ["vegetable-oil"]),
        ("tabasco sauce or similar hot sauce", ["sriracha"]), ("pumpkin or other hard squash", ["butternut-squash"]),
        ("licorice", ["unsafe-sweets"]), ("nutella", ["choc-nut-spread"]), ("beer", ["beer"]), ("root beer", ["soft-drink"]),
        ("ginger ale", ["soft-drink"]),
        ("butter, coconut oil, or shortening", ["butter"]), ("soy sauce, tamari, or coconut aminos", ["tamari"]), ("garlic, tomato, and naga sauce", None),
        ("chopped pecans, walnuts, hazelnuts, or butternuts", ["pecans"]), ("butternuts or walnuts", ["walnuts"]), ("butternut squash", ["butternut-squash"]),
        ("oat, corn, or granola cereal", ["porridge-oats"]), ("Mixed toasted crushed peanuts/sesame", ["peanuts", "sesame-seeds"]), ("soy sauce/tamari", ["soy-sauce"]),
        ("dragees or almonds", ["almonds"]), ("silver dragees", ["sweets"]), ("butter/margarine", ["butter"]),
        ("salt, pepper, and paprika", ["salt", "black-pepper", "paprika"]), ("onion, chopped, or shallots", ["onion"]),
        ("Fresh basil and grated parmesan, to serve", ["basil", "parmesan"]), ("garlic, peeled and crushed with salt", ["garlic"]), ("coconut or palm sugar", ["brown-sugar"]),
        ("cumin, ground coriander, paprika and turmeric", ["ground-cumin", "ground-coriander", "paprika", "turmeric"]), ("beef, cut into strips and cubes", ["braising-beef"]),
        ("African pear", None), ("caraway seeds", ["caraway-seeds"]), ("poppy seeds", ["poppy-seeds"]), ("Guinea corn leaves, washed", None),
        ("2 peppers", None), ("pepper", ["black-pepper"]), ("red peppers", ["red-pepper"]), ("peppers, sliced", None), ("chips", None),
        ("kidney, black, or pinto beans", ["kidney-beans"]), ("kidney, black or pinto beans", ["kidney-beans"]), ("beans, black or pinto", ["black-beans"]),
        ("olive oil, butter or lard", ["olive-oil"]), ("peanut, canola, corn, or soybean oil", ["vegetable-oil"]), ("vegetable, peanut or corn oil", ["vegetable-oil"]), ("grape or cabbage leaves", ["vine-leaves"]), ("lamb kidneys", ["beef-offal"]), ("vanilla sugar", ["vanilla-sugar"]),
        ("psyllium husk powder", ["psyllium"]),
        ("cucumber, seeds removed", ["cucumber"]), ("1 head garlic, cloves peeled", ["garlic"]), ("Italian sausages, casings removed", ["sausages"]),
        ("jam, such as cherry, plum or apricot", ["jam"]), ("butter, melted or cooking spray", ["butter"]), ("cooked meat, beans or tofu", ["braising-beef"]), ("butter, margarine, oil or cooking spray", ["butter"]), ("salt, soy sauce, ginger or garlic", ["salt", "soy-sauce"]),
        ("olive, corn or sunflower oil", ["olive-oil"]),
        ("salt, pepper, paprika", ["salt", "black-pepper", "paprika"]),
        ("dried chickpeas", ["dried-chickpeas"]), ("dry kidney beans", ["dried-kidney-beans"]), ("black beans", ["black-beans"]), ("teriyaki sauce", ["teriyaki-sauce"]), ("imitation crab", ["crab-sticks"]),
    ]:
        ids, problem, _ = m.match(raw)
        got = None if problem else ids
        if want is None and raw in ("dried cranberries", "graham cracker crust", "dried tomatoes"):
            # must not become the plain food; either rejected or its own ingredient
            ok = got is None or got[0] not in ("cranberries", "tomato", "gf-biscuits")
        else:
            ok = got == want
        fails += not ok
        if not ok:
            print(f"FAIL {raw!r}: got {got}, want {want} ({problem})")
    # Nothing in a gluten- or nut-flagged wording may lead to an unflagged ingredient.
    risk = re.compile(r"\b(wheat|barley|rye|spelt|semolina|couscous|bulgur|breadcrumb|panko|soy sauce|seitan|malt|beer|udon|stuffing|"
                      r"almond|walnut|pecan|hazelnut|cashew|pistachio|macadamia|peanut|marzipan|nutella|praline)\b")
    ok_words = re.compile(r"gluten (or wheat )?free|wheat free|without|corn|rice|tamari|free|buckwheat|root beer|ginger beer|malt vinegar|water chestnut|coconut|whisk")
    for p, iid in m.p2i.items():
        if risk.search(p) and not ok_words.search(p) and not m.unsafe(iid) and not m.ings[iid].get("checkLabel"):
            fails += 1
            print("RISKY WORDING", p, "->", iid)
    print("strict_match tests:", "all passed" if not fails else f"{fails} problems")
    return not fails


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(0 if _tests() else 1)
