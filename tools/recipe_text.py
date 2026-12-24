"""Shared text parsing for recipes written as ordinary English text
(Wikibooks, the public-domain collections, MedlinePlus).

  parse_line("1 can (15 oz) black beans, drained")  -> quantity, unit, name, note
  parse_minutes("1 hour 30 minutes")                -> 90
  estimate_times(steps, n_ingredients)              -> prep, cook and waiting minutes
  british("sauté the zucchini at 350°F")            -> UK words and °C

    python tools/recipe_text.py     runs the built-in tests
"""

import re
import sys
import unicodedata

# ------------------------------------------------------------------ numbers

FRACTIONS = {"½": .5, "⅓": 1 / 3, "⅔": 2 / 3, "¼": .25, "¾": .75, "⅕": .2, "⅖": .4, "⅗": .6, "⅘": .8,
             "⅙": 1 / 6, "⅚": 5 / 6, "⅛": .125, "⅜": .375, "⅝": .625, "⅞": .875, "⅐": 1 / 7, "⅑": 1 / 9, "⅒": .1}
NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "dozen": 12, "half": .5,
                "quarter": .25, "couple": 2, "few": 3, "several": 4, "both": 2}


def plain_numbers(s):
    """'2 ½', '2½', '1 1/2' and '1⁄2' all become decimals ('2.5', '1.5', '0.5')."""
    s = s.replace("⁄", "/").replace("∕", "/").replace("\u00a0", " ").replace("\u2009", " ").replace("\u202f", " ")
    s = re.sub(r"(\d)\s*(?:&|and)\s*(?=[½⅓⅔¼¾⅛⅜⅝⅞]|\d\s*/\s*\d)", r"\1 ", s)

    def uni(m):
        whole = float(m.group(1)) if m.group(1) else 0
        return f" {whole + FRACTIONS[m.group(2)]:.4g} "
    s = re.sub(r"(\d+)?\s*([" + "".join(FRACTIONS) + "])", uni, s)

    def frac(m):
        den = float(m.group(3))
        if not den:
            return m.group(0)
        return f" {(float(m.group(1)) if m.group(1) else 0) + float(m.group(2)) / den:.4g} "
    # "1 1/2", "1-1/2" (mixed number) and "1/2"; not dates or "9/13 tin"
    s = re.sub(r"(?<![\d/.])(?:(\d+)[\s-]+)?(\d{1,2})\s*/\s*(\d{1,2})(?![\d/])", frac, s)
    s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)                 # 1,000 -> 1000
    s = re.sub(r"(?<=\d),(?=\d{1,2}\s*(?:kg|g|l|ml|dl|cl)\b)", ".", s)   # 1,5 kg -> 1.5 kg
    return re.sub(r"[ \t]+", " ", s).strip()


NUM = r"\d+(?:\.\d+)?"
RANGE = rf"({NUM})\s*(?:(?:-|–|—|~|to|or)\s*({NUM}))?"


def mid(a, b):
    a = float(a)
    return a if not b or float(b) < a else (a + float(b)) / 2


# ------------------------------------------------------------------ units

# text -> (our unit, multiplier)
UNITS = {}
for names, unit, mult in [
    ("g gm gms gr grs gram grams gramme grammes", "g", 1), ("mg milligram milligrams", "g", .001),
    ("kg kgs kilo kilos kilogram kilograms kilogramme", "g", 1000),
    ("ml mls mL millilitre millilitres milliliter milliliters cc", "ml", 1), ("cl centilitre centiliter", "ml", 10),
    ("dl decilitre deciliter decilitres deciliters", "ml", 100),
    ("l ltr litre litres liter liters", "ml", 1000),
    ("cup cups c", "cup", 1), ("tablespoon tablespoons tablespoonful tablespoonfuls tbsp tbsps tbs tbl tb", "tbsp", 1),
    ("teaspoon teaspoons teaspoonful teaspoonfuls tsp tsps ts", "tsp", 1),
    ("dessertspoon dessertspoons dessertspoonful", "tsp", 2), ("cookspoon cookspoons cookspoonful", "tbsp", 3), ("spoon spoons spoonful spoonfuls", "tbsp", 1),
    ("pint pints pt pts", "ml", 473), ("quart quarts qt qts", "ml", 946), ("gallon gallons gal", "ml", 3785),
    ("oz ounce ounces", "oz", 1), ("lb lbs pound pounds", "lb", 1),
    ("stick sticks", "stick", 1), ("clove cloves", "clove", 1), ("sprig sprigs", "sprig", 1),
    ("slice slices rasher rashers", "slice", 1), ("bunch bunches bundle bundles", "bunch", 1),
    ("handful handfuls handfull fistful", "handful", 1), ("leaf leaves", "leaf", 1),
    ("pinch pinches dash dashes smidgen drop drops shake shakes hint touch sprinkle sprinkling splash splashes", "pinch", 1),
    ("glass glasses", "ml", 200), ("mug mugs", "ml", 250), ("shot shots", "ml", 30), ("jigger jiggers", "ml", 45),
    ("ladle ladles", "ml", 100), ("drizzle drizzles", "tsp", 2), ("scoop scoops", "g", 60),
    ("dollop dollops", "tbsp", 1), ("pat pats", "g", 8),
    ("piece pieces pc pcs ea each whole unit units ear ears stalk stalks rib ribs fillet fillets filet filets "
     "bulb bulbs pod pods cob cobs link links sheet sheets round rounds ball balls square squares strip strips "
     "steak steaks chop chops head heads heart hearts loaf loaves cube cubes medallion medallions patty patties", "each", 1),
]:
    for n in names.split():
        UNITS[n] = (unit, mult)
CONTAINERS = {"can", "cans", "tin", "tins", "jar", "jars", "package", "packages", "packet", "packets", "pkg", "pkgs", "pkt",
              "pack", "packs", "box", "boxes", "bag", "bags", "carton", "cartons", "bottle", "bottles", "container",
              "containers", "envelope", "envelopes", "sachet", "sachets", "block", "blocks", "tub", "tubs", "punnet",
              "tube", "tubes", "bar", "bars", "pouch", "roll", "rolls", "brick", "log"}
SIZES = {"large", "small", "medium", "big", "medium-sized", "large-sized", "small-sized", "heaping", "heaped", "level",
         "rounded", "scant", "generous", "good", "full", "short", "tall", "extra-large", "jumbo", "thick", "thin", "fat",
         "average", "mid-sized", "good-sized", "packed", "firmly", "lightly", "loosely", "average-sized", "metric", "fluid",
         "fl", "fl.", "us", "imperial", "dry", "very", "loose", "nice"}
UNIT_RX = "|".join(sorted((re.escape(u) for u in UNITS), key=len, reverse=True))
MASS = r"(?:kg|kgs|kilograms?|kilos?|g|gm|grams?|gr)"
VOL = r"(?:ml|mL|cl|dl|l|L|litres?|liters?|millilit(?:re|er)s?)"
LEAD = re.compile(r"^(?:(?:about|approx|approximately|around|roughly|circa|at least|up to|nearly|almost|"
                  r"another|additional|an additional|extra|scant|generous|heaping|the|plus|and)\b\.?|ca\.(?=\s)|ca(?=\s+\d)|"
                  r"~|≈|\+|[-–•*·,:]|\.(?!\d))\s*", re.I)


def _unit(word):
    w = word.strip(".").strip()
    if w in ("T", "Tb", "Tbs", "TB"):
        return "tbsp", 1
    if w in ("t",):
        return "tsp", 1
    return UNITS.get(w) or UNITS.get(w.lower())


def _metric(text):
    """(grams or ml, unit) for the first metric amount in a bit of text."""
    m = re.search(rf"(?<![\d.])({NUM})\s*(?:(?:-|–|to)\s*({NUM}))?\s*({MASS}|{VOL})\b", text)
    if not m:
        return None
    u, mult = _unit(m.group(3))
    return mid(m.group(1), m.group(2)) * mult, u


def _imperial(text):
    m = re.search(rf"({NUM})\s*(?:(?:-|–|to)\s*({NUM}))?[\s-]*(?:fl\.?\s*|fluid\s*)?(oz|ounces?|lbs?|pounds?)\b", text, re.I)
    if not m:
        return None
    u, _ = _unit(m.group(3).lower())
    return mid(m.group(1), m.group(2)) * (28.35 if u == "oz" else 454), "g"


PLAIN_SIZE = {"tsp": 5, "tbsp": 15, "cup": 240, "oz": 28.35, "lb": 454}


def _slip(metric, imperial, qty, unit, text):
    """"1/4 teaspoon (60 ml) garlic powder": the figure in brackets is a slip, and the measure in front of it is the one to use.
    Not when a third figure backs the bracket up ("1/2 cup (60 ml / 2 fl oz)"), nor for cooked rice, where the cup is the slip."""
    if unit not in PLAIN_SIZE or not qty or re.search(r"\+|\bplus\b|\band\b|\bcooked\b|\bcans?\b|\btins?\b", text, re.I):
        return False
    k = metric[0] / (qty * PLAIN_SIZE[unit])
    low, high = (.55, 1.8) if unit in ("oz", "lb") else (.6, 1.7) if metric[1] == "ml" else (0, 1.95)
    return not low < k < high and not (imperial and .7 < imperial[0] / metric[0] < 1.4)


BY_LENGTH = re.compile(r"\b(ginger|galangal|turmeric|cinnamon|cassia|lemon ?grass|horseradish|daikon|mooli|kombu|kelp|cucumber|leek|celery|"
                       r"vanilla|chorizo|liquorice|licorice|orange|lemon|lime)\b", re.I)

JUICE = {"lemon": 3, "lime": 2, "orange": 5, "grapefruit": 12, "mandarin": 4, "tangerine": 4}    # tbsp each


def _juice_or_zest(text):
    """'Juice of 1 lemon', 'zest and juice of 2 limes', '1 lemon, juiced'."""
    fruit = r"(lemon|lime|orange|grapefruit|mandarin|tangerine)s?"
    m = re.match(rf"^(?:the |freshly |fresh |finely |grated |squeezed )*(juice|zest|rind|peel|juice and (?:grated )?(?:zest|rind|peel)|"
                 rf"(?:grated )?(?:zest|rind|peel) and juice|zest \+ juice)\s*(?:of|from)\s*(?:about )?"
                 rf"(?:({NUM})\s*(?:(?:-|–|to|or)\s*({NUM}))?|(half an?|half|an?|one|two|three))?\s*"
                 rf"(?:large |small |medium |whole |fresh |ripe |unwaxed )*{fruit}\b(.*)$", text, re.I)
    if m:
        what, a, b, word, fr, rest = m.groups()
        n = mid(a, b) if a else {"half": .5, "half a": .5, "half an": .5, "two": 2, "three": 3}.get((word or "a").lower(), 1)
        what = what.lower()
        fr = fr.lower()
        if "juice" in what and what != "juice":
            return {"raw": fr, "qty": n, "unit": "each", "note": "zest and juice", "text": text}
        if what == "juice":
            return {"raw": f"{fr} juice", "qty": round(n * JUICE[fr] * 2) / 2, "unit": "tbsp",
                    "note": f"juice of {n:g} {fr}{'s' if n > 1 else ''}", "text": text}
        return {"raw": f"{fr} zest", "qty": max(1, round(n * 2)), "unit": "tsp",
                "note": f"zest of {n:g} {fr}{'s' if n > 1 else ''}", "text": text}
    m = re.match(rf"^({NUM})\s*(?:(?:-|–|to)\s*({NUM}))?\s*(?:large |small |medium |whole |fresh )*{fruit}\s*,?\s*\(?(?:freshly |fresh )?"
                 rf"(juiced|juice of|juice only|juice|zested)\)?\s*$", text, re.I)
    if m:
        a, b, fr, what = m.groups()
        n, fr = mid(a, b), fr.lower()
        if what.lower() == "zested":
            return {"raw": f"{fr} zest", "qty": max(1, round(n * 2)), "unit": "tsp", "note": f"zest of {n:g}", "text": text}
        return {"raw": f"{fr} juice", "qty": round(n * JUICE[fr] * 2) / 2, "unit": "tbsp",
                "note": f"juice of {n:g} {fr}{'s' if n > 1 else ''}", "text": text}
    return None


def _has_food(s):
    """Is there a food word in here, or only amounts ("1 lb", "2 large cans")?"""
    s = re.sub(r"\([^)]*\)", " ", s)
    words = [w for w in re.findall(r"[A-Za-z]{3,}", s.lower())
             if w not in UNITS and w not in CONTAINERS and w not in SIZES and w not in NUMBER_WORDS
             and w not in ("about", "approx", "approximately", "each", "more", "less", "the", "and")]
    return bool(words)


def parse_line(text):
    """One ingredient line -> {raw, qty, unit, note, text}. qty is None when
    there's no amount. unit is one of ours, or cup/lb/oz/stick (converted by
    the importer), or 'pack' for a container whose size isn't given."""
    original = re.sub(r"\s+", " ", re.sub(r"(?<![\d.])\.(?=\d)", "0.", text)).strip(" .;")      # ".5 TB" is half a tablespoon
    t = plain_numbers(original)
    t = re.sub(rf"^(\W*{NUM}) \(\s*({NUM})\s*\)\s*-?(pounds?|lbs?|ounces?|oz)\b", r"\1 (\2 \3)", t, flags=re.I)        # "2 (3½) pound chickens"
    t = re.sub(rf"^(\W*(?:[2-9]|\d\d) )\(((?:{NUM}[\s–-]*)+(?:k?g|oz|ounces?|pounds?|lbs?))\)(?: \([^()]*\))? (?!(?:{'|'.join(CONTAINERS)})\b)", r"\1(\2 each) ", t, flags=re.I)   # "4 (6-ounce) fillets"
    t = re.sub(r"\b(tea|table|dessert)[- ]spoon", r"\1spoon", t, flags=re.I)
    t = re.sub(r"\bcooking[- ]spoon", "cookspoon", t, flags=re.I)      # the ladle-sized spoon of Nigerian recipes
    t = re.sub(r"^\s*(?:for the [\w ]+:\s*)", "", t, flags=re.I)
    t = re.sub(r"^\W*an? (quarter|half|third) (?:of )?an? ", lambda m: {"quarter": "0.25", "half": "0.5", "third": "0.333"}[m.group(1).lower()] + " ", t, flags=re.I)
    t = re.sub(rf"^(\W*{NUM})\s+(?:of\s+)?an?\s+(?=(?:{UNIT_RX})\b)", r"\1 ", t, flags=re.I)        # "½ a cup"
    # "a little oil", "a good amount of oil": no amount
    t = re.sub(r"^\W*(?:a (?:little(?: bit of)?|bit of|(?:good|generous|small|large|fair)? ?(?:amount|quantity) of|lot of|(?:good )?glug of)|plenty of|lots of|an amount of)\s+", "", t, flags=re.I)
    jz = _juice_or_zest(LEAD.sub("", t))
    if jz:
        jz["text"] = original
        return jz

    # "8 strips bacon or 1 lb (400 g) sausage": read the amount of the first choice only.
    second = None
    om = re.search(rf"\s(?:and/)?or\s+(?=(?:about |approx\.? )?{NUM}\s*[A-Za-z(])", t, re.I)
    if om and _has_food(t[:om.start()]):
        second = t[om.start():].strip()
        t = t[:om.start()].rstrip(" ,;")

    optional = bool(re.search(r"\boptional(ly)?\b|\bif desired\b|\bif (you )?(like|wish|want)\b", f"{t} {second or ''}", re.I))
    notes = []
    metric = imperial = None

    # Pull out (...) groups, keeping any weight or size in them.
    def paren(m):
        nonlocal metric, imperial
        inner = m.group(1).strip()
        if not re.search(r"\beach\b|\bper\b|\bapiece\b", inner):
            metric = metric or _metric(inner)
            imperial = imperial or _imperial(inner)
        words = re.sub(rf"(?:about|approx\.?|approximately|~|or)?\s*{NUM}\s*(?:[-–to]+\s*{NUM})?\s*-?(?:{UNIT_RX}|fl\.? oz|in|inch|inches|cm|mm)\b\.?",
                       " ", inner, flags=re.I)
        words = re.sub(r"[\s/;,~|+-]+", " ", words).strip(" .")
        if re.search(r"[A-Za-z]{3}", words) and not re.fullmatch(r"(?i)optional|about|or|each|total|us|metric|imperial", words):
            notes.append(inner)
        return " "
    body = re.sub(r"\(([^()]*)\)", paren, t)
    body = re.sub(r"[()]", " ", body)
    body = re.sub(r"\s+", " ", body).strip(" .;,")
    each_metric = re.search(rf"\(([^()]*\b(?:each|apiece)\b[^()]*)\)", t)

    qty = unit = cups = None
    vague = False          # a pint or a glass: not the same size everywhere
    rest = body
    for _ in range(4):
        new = LEAD.sub("", rest)
        if new == rest:
            break
        rest = new

    # "8 6-inch corn tortillas" is 8 tortillas; "2 (1-inch) pieces ginger" lost its bracket above
    sm = re.match(rf"^({NUM})(?:\s*x\s*|\s+)({NUM})\s*(?:(?:-|–|to|x|by)\s*{NUM})?[\s-]*(inch(?:es)?|in\.|\"|”|cm|mm)[\s-]+(.*)$", rest, re.I)
    if sm and re.match(r"(?:long |thick )?(?:pieces?|knobs?|lengths?|chunks?|thumbs?)\b", sm.group(4), re.I):
        rest = f"{float(sm.group(1)) * float(sm.group(2)):g} {sm.group(3)} {sm.group(4)}"
    elif sm:
        rest = f"{sm.group(1)} {sm.group(4)}"
        notes.append(f"{sm.group(2)} {'cm' if sm.group(3).lower() == 'cm' else 'mm' if sm.group(3).lower() == 'mm' else 'inch'}")
    # "2 x 400 g tins tomatoes", "2 15-ounce cans beans", "1 3-lb chicken", "4 6-oz steaks"
    # (something must separate the two numbers, or "15 oz" would read as 1 x 5 oz)
    m = re.match(rf"^({NUM})(?:\s*[x×*]\s*|\s+)({NUM})\s*(?:(?:-|–|to)\s*({NUM}))?[\s-]*(oz|ounces?|lbs?|pounds?|{MASS}|{VOL})\b\.?[\s-]*(\w+)?\s*(.*)$",
                 rest, re.I)
    if m and (float(m.group(2)) > float(m.group(1)) or re.search(r"^\S+\s*[x×]", rest)):
        n, size = float(m.group(1)), mid(m.group(2), m.group(3))
        u, mult = _unit(m.group(4))
        mult = {"oz": 28.35, "lb": 454}.get(u, mult)
        qty, unit = n * size * mult, "ml" if u == "ml" else "g"
        word = m.group(5) or ""
        rest = m.group(6) if word.lower() in CONTAINERS else f"{word} {m.group(6)}"
    else:
        m = re.match(rf"^{RANGE}\s*[-–]?\s*(.*)$", rest)
        w = re.match(r"^(half an?|a few|a couple(?: of)?|half|quarter|a dozen|an?|one|two|three|four|five|six|seven|eight|nine|ten|twelve|several)\b\s*(.*)$",
                     rest, re.I)
        n = None
        if re.match(r"half[ -](?:and|&|n)[ -]half\b", rest, re.I):
            w = None                              # the American cream, not a number
        if m:
            n, tail = mid(m.group(1), m.group(2)), m.group(3)
        elif w:
            key = re.sub(r"\s*of$", "", w.group(1).lower())
            n = {"half a": .5, "half an": .5, "a few": 3, "a couple": 2, "a dozen": 12}.get(key, NUMBER_WORDS.get(key))
            tail = w.group(2)
        if n is not None:
            if re.match(r"dozen\b", tail, re.I):
                n, tail = n * 12, tail[5:].strip()
            sizes = []
            while True:       # sizes before the unit: "2 heaping tbsp", "1 large bunch"
                sm = re.match(r"^([\w.-]+)[,]?\s+(.*)$", tail)
                if sm and sm.group(1).lower() in SIZES:
                    sizes.append(sm.group(1).lower())
                    tail = sm.group(2)
                else:
                    break
            um = re.match(r"^([A-Za-z]+)\.?(?=$|[\s,/])\s*(.*)$", tail)
            u = _unit(um.group(1)) if um else None
            if um and um.group(1).lower() in CONTAINERS and re.match(r"rolls?|bars?|logs?|blocks?$", um.group(1), re.I) \
                    and re.match(r"\s*(?:$|[,;(])", tail[um.end(1):]):
                um = u = None              # "2 rolls, soaked in milk": the roll is the food
            if um and um.group(1).lower() in CONTAINERS:
                qty, unit, rest = n, "pack", um.group(2)
                size = metric or imperial
                sm = re.match(rf"^of\b\s*(.*)$", rest)
                rest = sm.group(1) if sm else rest
                if size:
                    # "2 cans (29 oz)" is 29 oz in all, because one can isn't that big; "2 cans (15 oz)" is two of 15 oz
                    in_all = n >= 2 and (size[0] > 520 or (size[0] > 230 and re.search(r"\btuna\b", rest, re.I))) and not um.group(1).lower().startswith("bottle")
                    qty, unit = size[0] * (1 if in_all else n), size[1]
                    metric = imperial = None
                elif um.group(1).lower() in ("can", "cans", "tin", "tins"):
                    unit = "tin"
                rest = re.sub(rf"^or\s+(?:about )?{RANGE}\s*(?:(?:{UNIT_RX})\b\.?)?\s*(?:of\b)?\s*", "", rest, flags=re.I)
            elif u:
                qty, unit, rest = n * u[1], u[0], um.group(2)
                vague = bool(re.match(r"(pints?|pts?|quarts?|qts?|gallons?|gal|glass(es)?|mugs?|ladles?|shots?|scoops?)$", um.group(1), re.I))
                if unit == "oz" and ("fl" in sizes or "fluid" in sizes or "fl." in sizes):
                    qty, unit = qty * 29.6, "ml"
                # "1/2 cup / 120 ml", "9 oz / 250 g", "250 g / 9 oz", "1 cup, 240 ml,"
                sl = re.match(rf"^(?:/|or|=|,)\s*{RANGE}\s*[-–]?\s*({UNIT_RX}|fl\.? ?oz)\b\.?\s*(.*)$", rest, re.I)
                if sl:
                    alt = _unit(sl.group(3).split()[-1])
                    if alt and alt[0] in ("g", "ml") and unit not in ("g", "ml"):
                        cups = qty if unit == "cup" and alt[0] == "g" else None
                        qty, unit = mid(sl.group(1), sl.group(2)) * alt[1], alt[0]
                    rest = sl.group(4)
                # "1 cup plus 2 tbsp sugar", "2 tbsp + 1 tsp"
                pl = re.match(rf"^(?:plus|\+|and|&)\s*{RANGE}\s*({UNIT_RX})\b\.?\s*(.*)$", rest, re.I)
                if pl:
                    alt = _unit(pl.group(3))
                    ml = {"cup": 240, "tbsp": 15, "tsp": 5, "ml": 1}
                    if alt and alt[0] in ml and unit in ml:
                        total = qty * ml[unit] + mid(pl.group(1), pl.group(2)) * alt[1] * ml[alt[0]]
                        qty, rest = total / ml[unit], pl.group(4)
                    elif alt and {alt[0], unit} <= {"oz", "lb"}:
                        gr = {"oz": 28.35, "lb": 454}
                        qty = (qty * gr[unit] + mid(pl.group(1), pl.group(2)) * gr[alt[0]]) / gr[unit]
                        rest = pl.group(4)
                # "2 cloves garlic" fine; "2 cloves" (the spice) stays a count of cloves
                if unit == "clove" and not re.search(r"\w", rest):
                    unit, rest = "each", "cloves"
            else:
                # "2-inch piece of ginger", "5 cm ginger" are lengths; "9-inch pie crust" is one pie crust
                im = re.match(r"^(?:inch(?:es)?|in\.?|\"|”|cm|centimet(?:er|re)s?)\b[\s-]*(?:(?:long|thick|square|wide|round)\b\s*)*"
                              r"((?:pieces?|knobs?|lengths?|sticks?|chunks?|cubes?|strips?|sections?|thumbs?|slices?|nubs?)\b)?\s*(?:of\b\s*)?(.*)$",
                              tail, re.I)
                if im and im.group(2):
                    if im.group(1) or BY_LENGTH.search(im.group(2)):
                        qty, unit = n * (1 if tail.lower().startswith(("cm", "cent")) else 2.5), "cm"
                    else:
                        qty, unit = 1, "each"
                        notes.append(f"{n:g} {'cm' if tail.lower().startswith(('cm', 'cent')) else 'inch'}")
                    rest = im.group(2)
                else:
                    qty, unit, rest = n, "each", tail
            if any(s in ("large", "small", "jumbo", "extra-large", "big") for s in sizes) and unit == "each":
                notes.insert(0, next(s for s in sizes if s in ("large", "small", "jumbo", "extra-large", "big")))
        else:
            # Amount at the end: "Flour – 250 g", "Butter: 2 tbsp", "Sugar, 1 cup"
            em = re.match(rf"^(.*?[A-Za-z)])\s*(?:[-–—:=,]|\s)\s*(?:about |approx\.? |~)?{RANGE}\s*({UNIT_RX}|pcs?|nos?|cans?|tins?)?\.?\s*$", rest, re.I)
            if em and len(em.group(1)) > 2:
                u = _unit(em.group(4)) if em.group(4) else ("each", 1)
                if em.group(4) and em.group(4).lower() in ("can", "cans", "tin", "tins"):
                    u = ("tin", 1)
                u = u or ("each", 1)
                qty, unit, rest = mid(em.group(2), em.group(3)) * u[1], u[0], em.group(1)
            else:
                pm = re.match(r"^(pinch(?:es)?|dash(?:es)?|handful|bunch|sprigs?|splash|drizzle|sprinkle|sprinkling|knob)\s+(?:of\s+)?(.*)$", rest, re.I)
                if pm:
                    key = pm.group(1).lower()
                    qty, unit = (15, "g") if key == "knob" else (UNITS[key][1], UNITS[key][0])
                    rest = pm.group(2)

    # A weight in brackets beats a volume or a count.
    if metric and not vague and _slip(metric, imperial, qty, unit, t):
        metric = None
    if metric and (vague or unit not in ("g", "ml")) and unit != "pack" and not (unit in ("tsp", "tbsp", "pinch", "clove", "leaf") and metric[0] < 60):
        n_each = qty if (each_metric and unit == "each" and qty) else 1
        cups = qty if unit == "cup" and metric[1] == "g" else None
        qty, unit = metric[0] * n_each, metric[1]
    elif imperial and unit in (None, "each", "pack", "tin"):
        qty, unit = imperial
    elif each_metric and unit == "each" and qty:
        size = _metric(each_metric.group(1)) or _imperial(each_metric.group(1))
        if size:
            qty, unit = qty * size[0], size[1]

    rest = re.sub(r"^(?:of|worth of)\s+(?:the |a |an |some )?", "", rest.strip(" ,;:-–"), flags=re.I)
    # "clove of garlic", "head of garlic", "knob of ginger", "piece of beef"
    hm = re.match(r"^(large |small |medium |whole )?(heads?|bulbs?|cloves?|pieces?|knobs?|sprigs?|stalks?|sticks?|bunch(?:es)?|leaves|ears?|slices?|fillets?|strips?)\s+(?:of\s+)?(.+)$", rest, re.I)
    if hm and unit in ("each", None):
        key = hm.group(2).lower()
        u = _unit(key) or ("each", 1)
        if key.startswith("knob"):
            u = ("cm", 2.5) if BY_LENGTH.search(hm.group(3)) else ("g", 15)
        if key.startswith("stick") and not re.search(r"butter|margarine", hm.group(3)):
            u = ("each", 1)
        if qty is not None:
            qty, unit = qty * u[1], u[0]
        notes += [hm.group(2)] if key.startswith(("head", "bulb")) else []
        rest = hm.group(3)
    name, _, after = rest.partition(",")
    if after.strip():
        notes.append(after.strip())
    if re.search(r"\b(heads?|bulbs?)\b", body, re.I) and re.search(r"\bgarlic\b", rest, re.I) and unit == "each":
        qty, unit = (qty or 1) * 10, "clove"
    pk = re.match(r"^(.*?\S)\s+(?:packets?|packages?|envelopes?|sachets?|pkts?|pkgs?)(\s*,.*)?$", rest, re.I)
    if pk and unit == "each":                     # "1 taco seasoning packet"
        rest, unit = pk.group(1) + (pk.group(2) or ""), "pack"
    if second:
        notes.append(second)
    note = "; ".join(dict.fromkeys(n for n in notes if n and n.lower() not in ("optional",)))
    return {"raw": rest.strip(), "qty": None if qty is None else round(qty, 3), "unit": unit if qty is not None else None,
            "note": note, "text": original, "optional": optional, "cups": cups}


# ------------------------------------------------------------------ times

# Pages that say they were taken from someone's magazine, book, website or channel. The app is
# published, so these are left out even though the page itself is openly licensed.
SOMEONE_ELSES = re.compile(r"Tesco'?s? magazine|Somerfield recipe|channel Tasty|Allrecipes|New York Times|Betty Crocker'?s|Sephardic Table|dianasdesserts|recipe by Thomas Keller|"
                           r"Ber[ae]nbaum|Julia Child|Keith Floyd|David Lebovitz|King Arthur Flour Baker|freely adapted from a recipe|Cook's Illustrated|yumcurry|foodnetwork\.com|"
                           r"Binging With Babish|bbcgoodfood\.com/recipes/best-yorkshire|Credits to creator of recipe|Mark Rippetoe|Smokin' & Grillin'|AB's Seafood Gumbo", re.I)


# Spelling mistakes in the sources' own titles.
TITLE_FIXES = {"Chadian Gilled Fish": "Chadian Grilled Fish", "Nigerian peper soup": "Nigerian Pepper Soup",
               "Basin Ki Kadi (Sindhi Chickpea Flour Curry)": "Besan Ki Kadhi (Sindhi Chickpea Flour Curry)", 'Cuca "Italiana': "Cuca Italiana"}


T_UNIT = r"(seconds?|secs?|minutes?|mins?|min\.|m|hours?|hrs?|hr\.|h|days?|weeks?|months?)"
DUR = re.compile(rf"({NUM})\s*(?:(?:-|–|—|to|or)\s*({NUM}))?\s*(?:more |full |additional |extra |good )?{T_UNIT}(?![a-z])", re.I)


def _to_min(a, b, unit):
    u = unit.lower()
    n = mid(a, b)
    return n * (1 / 60 if u.startswith("s") else 60 if u.startswith("h") else 1440 if u.startswith("d")
                else 10080 if u.startswith("w") else 43200 if u.startswith("mo") else 1)


TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
TENS_RX = re.compile(rf"\b({'|'.join(TENS)})(?:[- ](one|two|three|four|five|six|seven|eight|nine))?(?=(?: (?:to|or) [a-z-]+)?[- ](?:minutes?|hours?|seconds?)\b)", re.I)


def _time_words(s):
    s = plain_numbers(s.replace("~", " "))
    s = TENS_RX.sub(lambda m: str(TENS[m.group(1).lower()] + (NUMBER_WORDS[m.group(2).lower()] if m.group(2) else 0)), s)
    s = re.sub(r"\b(hours?) and (twenty|thirty|forty|fifty)(?=\s*[,.;]|$)", lambda m: f"{m.group(1)} and {TENS[m.group(2).lower()]} minutes", s, flags=re.I)
    for w, n in (("half an hour", "30 minutes"), ("half hour", "30 minutes"), ("quarter of an hour", "15 minutes"),
                 ("an hour and a half", "90 minutes"), ("one and a half hours", "90 minutes"), ("hour and a half", "90 minutes"),
                 ("an hour", "1 hour"), ("a minute", "1 minute"), ("a few minutes", "4 minutes"), ("few minutes", "4 minutes"),
                 ("several minutes", "6 minutes"), ("a couple of minutes", "2 minutes"), ("couple of minutes", "2 minutes"),
                 ("several hours", "4 hours"), ("a few hours", "3 hours"), ("few hours", "3 hours"),
                 ("couple of hours", "2 hours"), ("overnight", "8 hours")):
        s = re.sub(rf"\b{w}\b", n, s, flags=re.I)
    for w, n in NUMBER_WORDS.items():
        if w not in ("a", "an", "few", "couple", "half", "quarter", "both", "several"):
            s = re.sub(rf"\b{w}(?= (?:or \w+ )?(?:more )?(?:minutes?|hours?|seconds?|days?)\b)", str(n), s, flags=re.I)
    return s


def parse_minutes(s):
    """'1 hour 30 minutes' -> 90, '10–15 minutes' -> 12.5; None if unreadable."""
    if not s:
        return None
    t = _time_words(re.sub(r"<[^>]+>", " ", s))
    if re.fullmatch(rf"\s*{NUM}\s*", t):
        return float(t)          # a bare number is minutes
    total = sum(_to_min(*m.groups()) for m in DUR.finditer(t))
    return total or None


# Words that say whether the minutes next to them are waiting or cooking.
WAIT = re.compile(r"\b(chill\w*|refrigerat\w*|fridge|freezer|marinat\w*|rest|resting|rise|rises|rising|prove|proving|proof\w*|"
                  r"doubled?|soak\w*|freez\w*|frozen|cool|cooled|cooler|cooling|stand|standing|set aside|set in|to set|sit|sits|sitting|"
                  r"overnight|ferment\w*|dry out|to dry|cure|curing|steep\w*|infuse\w*|macerat\w*|drain\w*|thaw\w*|defrost\w*|"
                  r"hang|leave|left|marinade(?= (?:for|at least|over|\d)))\b(?! of\b)", re.I)
HEAT = re.compile(r"\b(bak\w+|roast\w*|simmer\w*|boil\w*|fry\w*|fried|saut\w*|cook\w*|grill\w*|broil\w*|steam\w*|brais\w*|"
                  r"stew\w*|poach\w*|heat\w*|toast\w*|sear\w*|brown\w*|microwav\w*|oven|smok\w*|reduc\w*|blanch\w*|stir-?fr\w*|"
                  r"caramel\w*|melt\w*|barbecu\w*|pressure|slow cooker)\b", re.I)
STORAGE = re.compile(r"\b(keeps?|kept|holds? (?:well|refrigerated|in the fridge)|stor(e|ed|age)|will last|lasts|leftovers?|shelf|up to \d+ (days|weeks|months)|in advance|ahead|"
                     r"within|before (using|serving)|consume|eat within|best (after|if|the next))\b", re.I)
SKIP_BEFORE = re.compile(r"(every|each|per|first|last|final|(?<!baked )(?<!done )(?<!ready )(?<!cooked )after|every other|additional time|than|under|less than|at least every|"
                         r"beyond|exceed|exceeding|as long as|stretch to|can last|may last|a total of)\s*(the )?(about |around )?(first |last |final )?$", re.I)
# "at least 4 hours, ideally overnight" is 4 hours, not 12.
CHOICE = re.compile(r"\b(or|ideally|preferably|better|best|if possible|up to|at most|not more than|no more than|max|maximum|even|but)\b|[—–(/]", re.I)
IDEAL = re.compile(r"\s*(\([^)]*\)|\))?\s*(is|are|would be|will be|gives?|produces?|makes?|works?|yields?)?\s*(\w+ly )?(even |the |much |still )*"
                   r"(ideal|better|best|sweet spot|recommended|preferable|preferred|plenty|optimal|perfect|safe|maximum|max|if you can|no difference|no\b)", re.I)
# A wait the cook can skip: "serve now, or refrigerate for up to 4 hours".
OPTIONAL = re.compile(r"\b(immediately,?( if .{0,40})?,? or|you can|can be|may be|alternatively|optional(ly)?|if (using|you|making|time|desired|possible|not|preferred))\b", re.I)
MEANWHILE = re.compile(r"^\s*(meanwhile|in the meantime|at the same time|while (the|it|they|this|that|you))\b", re.I)


def _durations(s):
    """[(start, end, shortest, longest)] in minutes. '1 hour 15 minutes' is one
    time, and '1 hour to 1 hour 15 minutes' is one range."""
    out = []
    for m in DUR.finditer(s):
        unit = _to_min(1, None, m.group(3))
        low, high = float(m.group(1)) * unit, float(m.group(2) or m.group(1)) * unit
        if out:
            start, end, lo, hi, last_unit, ranged = out[-1]
            gap = s[end:m.start()]
            if unit < last_unit and re.fullmatch(r"\s*(,|and|&)?\s*", gap) and high < last_unit:
                out[-1] = (start, m.end(), lo if ranged else lo + low, hi + high, unit, ranged)
                continue
            if not ranged and re.fullmatch(r"\s*(-|–|—|to)\s*", gap) and high >= lo:
                out[-1] = (start, m.end(), lo, high, unit, True)
                continue
        out.append((m.start(), m.end(), low, high, unit, bool(m.group(2))))
    return [d[:4] for d in out]


def _kind(s, start, end):
    """'wait', 'cook' or None: the last such word before the time decides
    ("refrigerate 2 hours before grilling" is waiting), else the next one after."""
    def words(text):
        found = []
        for rx, kind in ((WAIT, "wait"), (HEAT, "cook")):
            for m in rx.finditer(text):
                before = text[max(0, m.start() - 14):m.start()].lower()
                word = m.group(0).lower()
                if re.search(r"\b(the|your|a|an|of|with|some|these|those|any|and) $", before) and re.search(r"(ed|frozen|left|fried)$", word):
                    continue          # "bake the chilled dough for 20 minutes"
                if word in ("heat", "oven", "freezer", "fridge", "cooler") and re.search(r"\b(off|from|off of|out of)( the| your)? $", before):
                    continue          # "take off the heat"
                found.append((m.start(), kind))
        return sorted(found)
    before = words(s[:start])
    if before:
        return before[-1][1]
    after = words(s[end:end + 45])
    return after[0][1] if after else None


def estimate_times(steps, n_ingredients):
    """(prep, cook, wait) in minutes, worked out from the method. Used when a
    source gives no time; the app marks these as estimates."""
    cook = wait = 0.0
    prep_steps = 0
    for step in steps:
        s_all = _time_words(step)
        step_heat = bool(HEAT.search(s_all))
        step_cook = 0.0
        last_kind = None
        previous = 0.0
        for s in re.split(r"(?<=[.;!])\s+|,\s*then\s+|\bthen\b", s_all):
            found = _durations(s)
            if not found:
                last_kind = _kind(s, len(s), len(s)) or last_kind
                continue
            if STORAGE.search(s) and not re.search(r"\b(bake|simmer|boil|fry|roast|cook|smoke|grill|steam|braise|stew|poach)\b", s, re.I) \
                    and not re.search(r"\b(marinat\w*|chill|soak|at least|minimum)\b", s, re.I):
                continue
            counted_to = None
            for start, end, low, high in found:
                before, after = s[:start], s[end:]
                if SKIP_BEFORE.search(before[-34:]) or re.match(r"\s*(old|apart|ahead|a day|later|intervals?)\b", after, re.I):
                    continue
                if re.match(r"\s*before\b", after, re.I) and not re.search(r"\b(for|at least|minimum of|rest|chill|soak|marinate)( about| around| at least)?\s*$", before, re.I):
                    continue          # "2 hours before cooking, take it out of the fridge"
                if IDEAL.match(after) and (last_kind or counted_to is not None):
                    continue
                if counted_to is not None and re.fullmatch(r"[\s,(]*", s[counted_to:start]):
                    continue          # "overnight, 8 to 12 hours"
                if counted_to is not None and CHOICE.search(s[counted_to:start]) and not re.search(r"\b(and|plus)\b(?! (ideally|preferably|up to|better|at most|no more|not more))", s[counted_to:start], re.I):
                    continue
                if re.search(r"\blonger\b.{0,40}\(?up to\s*$", before, re.I):
                    continue
                kind = _kind(s, start, end)
                if kind is None:
                    kind = last_kind if last_kind and re.search(r"\b(minimum|at least|ideal)", s, re.I) else "cook"
                mins = low if kind == "wait" and low >= 60 else (low + high) / 2
                if kind == "wait" and mins >= 60 and OPTIONAL.search(before):
                    continue
                if mins > (45 * 1440 if kind == "wait" else 2 * 1440):
                    continue
                if re.match(r"\s*(?:on |for |per )?(?:each|per|both|a|every)\s*sides?|\s*(?:on|per) (?:each|both) sides?|\s*each side", after, re.I):
                    mins *= 2
                if re.match(r"\s*(?:per|a|for each|for every|to the) (?:pound|lb)\b", after, re.I):
                    mins *= 3         # a typical joint: 1.4 kg
                elif re.match(r"\s*(?:per|a|for each|for every|to the) (?:kg|kilo)", after, re.I):
                    mins *= 1.4
                counted_to, last_kind = end, kind
                if MEANWHILE.search(s):
                    mins, previous = max(0, mins - previous), max(mins, previous)
                else:
                    previous = mins
                if kind == "wait":
                    wait += mins
                else:
                    step_cook += mins
        if step_heat and not step_cook and not DUR.search(s_all):
            step_cook = 10 if re.search(r"\b(simmer|bake|roast|until (tender|soft|cooked))", s_all, re.I) else 5
        cook += step_cook
        if not step_heat:
            prep_steps += 1
    prep = 5 + 1.1 * min(n_ingredients, 14) + 1.5 * min(prep_steps, 6)
    return tidy_minutes(min(prep, 35)), tidy_minutes(cook), tidy_minutes(wait) if wait >= 10 else 0


def tell_waiting_apart(prep, cook, wait, by_method):
    """(prep, cook, wait): a source's own figures, with the waiting its method describes taken out of
    them, or added when they leave it out. by_method is what estimate_times() read there."""
    ep, ec, ew = by_method
    if wait >= 30 or ew < 30:
        return prep, cook, wait
    if prep >= max(45, ep + .6 * ew):                      # it was counted as preparing...
        return max(prep - ew, ep + 5), cook, ew
    if cook >= max(45, ec + .6 * ew):                      # ... or as cooking
        left = cook - ew
        return prep, left if .7 * ec <= left <= 1.4 * ec + 5 else ec, ew
    return prep, cook, ew


def tidy_minutes(x):
    x = x or 0
    if x <= 0:
        return 0
    if x < 10:
        return max(1, int(round(x)))
    if x < 120:
        return int(round(x / 5) * 5)
    return int(round(x / 15) * 15)


# ------------------------------------------------------------------ British wording

def f_to_c(f, exact=False):
    """Oven settings (350°F, 375°F...) go to the usual 10° step. Meat, milk, yeast and sugar temperatures stay exact:
    chicken is done at 165°F, which is 74°C, not 70°C."""
    f = float(f)
    c = (f - 32) * 5 / 9
    if exact or f < 200 or (f % 25 and f < 320):
        return int(round(c))
    return int(round(c / 5) * 5) if f % 25 else int(round(c / 10) * 10)


def c_to_f(c):
    f = float(c) * 9 / 5 + 32
    step = int(round(f / 25) * 25)
    return step if f >= 200 and abs(step - f) <= 10 else int(round(f / 5) * 5) if f >= 200 else int(round(f))


TEMP_PAIR = re.compile(r"(?<![\d–-])(\d{2,3}) ?°([CF])(\s*[(/,]\s*(?:or |about |approximately |around )?)(\d{2,3}) ?°([CF])")
SUGAR_WORK = re.compile(r"(?i)\bsyrup|\bcandy|\bball stage|\bcrack\b|\btoffee|\bcaramel|\bsugar thermometer")
OVEN = re.compile(r"(?i)\b(oven|bake|baking|baked|roast\w*|preheat\w*|grill\w*|broil\w*|smoker)\b")


def fix_pair(m):
    """'350°F (125°C)' -> '350°F (180°C)': where the two figures don't match, the first is the original."""
    a, u, gap, b, v = m.groups()
    if u == v or abs((float(a) if u == "C" else (float(a) - 32) * 5 / 9) - (float(b) if v == "C" else (float(b) - 32) * 5 / 9)) <= 9:
        return m.group(0)
    return f"{a}°{u}{gap}{f_to_c(a) if u == 'F' else c_to_f(a)}°{v}"


def celsius(s):
    """'350°F' -> '180°C (350°F)'. Text that already gives both is left alone, unless the two don't match."""
    dot = r"(?:\.(?!\s*(?:[A-Z(]|$)))?"                       # "350 °F. Grease the tin": that dot ends the sentence
    s = re.sub(rf"(\d)\s*(?:(?i:degrees?|deg\.?)|°|º|˚)\s*(?i:fahrenheit|F)\b{dot}", r"\1°F", s)
    s = re.sub(rf"(\d)\s*(?:(?i:degrees?|deg\.?)|°|º|˚)\s*(?i:celsius|centigrade|C)\b{dot}", r"\1°C", s)
    s = re.sub(r"\b(\d{3})\s*F\b", r"\1°F", s)
    exact = bool(SUGAR_WORK.search(s) and not OVEN.search(s))
    if "°C" in s and "°F" in s:
        return add_celsius(TEMP_PAIR.sub(fix_pair, s), exact)
    s = re.sub(r"\b(\d{2,3})\s*(?:°F)?\s*(?:-|–|to)\s*(\d{2,3})°F", lambda m: f"{f_to_c(m.group(1), exact)}–{f_to_c(m.group(2), exact)}°C ({m.group(1)}–{m.group(2)}°F)", s)
    # A bare "350 degrees" in an American recipe is Fahrenheit.
    s = re.sub(r"\b([2-5]\d[05])\s*(?:degrees|°)(?!\s*[CF])(?![CF])", lambda m: f"{m.group(1)}°F" if int(m.group(1)) >= 275 else m.group(0), s, flags=re.I)
    return add_celsius(s, exact)


def add_celsius(s, exact):
    """°C for every °F that hasn't one beside it."""
    def one(m):
        if "°C" in s[max(0, m.start() - 16):m.start()] + s[m.end():m.end() + 16]:
            return m.group(0)
        f = m.group(0)[:-2]
        c = "–".join(str(f_to_c(x, exact)) for x in re.findall(r"\d+", f))
        inside = s[:m.start()].count("(") > s[:m.start()].count(")")
        return f"{c}°C / {f}°F" if inside else f"{c}°C ({f}°F)"
    return re.sub(r"(?<![\d–-])\d{2,3}(?:\s?[–-]\s?\d{2,3})?°F", one, s)


# ------------------------------------------------------------------ metric measures in the method

FRACTION = {"½": 1 / 2, "¼": 1 / 4, "¾": 3 / 4, "⅓": 1 / 3, "⅔": 2 / 3, "⅛": 1 / 8, "⅜": 3 / 8, "⅝": 5 / 8, "⅞": 7 / 8}
NUMBER = r"(?:\d+\s*[½¼¾⅓⅔⅛⅜⅝⅞]|\d+\s+\d/\d|\d/\d|\d+(?:\.\d+)?|[½¼¾⅓⅔⅛⅜⅝⅞])"
US_MEASURE = re.compile(rf"(?<![\d./])({NUMBER})(?:(\s*(?:-|–|to|or)\s*)({NUMBER}))?(\s*-?\s*)(cups?|quarts?|qts?|gallons?|pints?|pounds?|lbs?|ounces?|oz)\b(?:\.(?=\s+[a-z]))?(?!\s*(?:loaf|tin of|bottle))", re.I)
HAS_METRIC = re.compile(r"^\s*[(/]\s*(?:about |approx\w*\.? |around )?[\d.,½¼¾⅓⅔ –-]+\s*(?:ml|g|kg|l|litres?|liters?|cl|dl|grams?)\b", re.I)
AFTER_METRIC = re.compile(r"\d\s*(?:ml|g|kg|l|litres?|liters?|cl|dl|grams?)\s*[(/]\s*(?:about |approx\w*\.? |[\d½¼¾ ]+\w+ ?[/,] ?)?$", re.I)
OVEN_WORDS = {"very low": 120, "very slow": 120, "cool": 140, "low": 150, "slow": 150, "medium": 180, "moderate": 180, "medium to hot": 190, "medium-hot": 190,
              "moderately hot": 200, "fairly hot": 200, "hot": 220, "quick": 220, "very hot": 230}


def number(s):
    """'1½', '4 1/2', '3/4' -> a number."""
    total = 0
    for x in re.findall(r"\d/\d|\d+(?:\.\d+)?|[½¼¾⅓⅔⅛⅜⅝⅞]", s):
        total += FRACTION.get(x) or (int(x[0]) / int(x[2]) if "/" in x else float(x))
    return total


def neat(x):
    return f"{x:.1f}".rstrip("0").rstrip(".")


def metric(s):
    """'½ cup water' -> '½ cup (120 ml) water', '4-quart pan' -> '4-litre pan', '2 lbs of meat' -> '900 g of meat'.
    Where the text gives the metric amount itself it's left alone."""
    s = re.sub(r"(?i)\b(a |an |one |1[ -]|)gallon[- ]?sized?\b", lambda m: ("A " if m.group(1)[:1] == "A" else "a " if m.group(1) else "") + "large", s)
    s = re.sub(r"(?i)\b(?:a|one) gallon of\b", "4 litres of", s)

    def one(m):
        a, to, b, gap, unit = m.groups()
        if HAS_METRIC.match(s[m.end():]) or AFTER_METRIC.search(s[:m.start()]) or re.search(r"(?i)\b(?:into|between|among|fill(?:s|ing)?|line|grease)(?: the| each of(?: the)?)? $", s[:m.start()]) and "cup" in m.group(5).lower():
            return m.group(0)                     # its own metric figure, or cups to drink or bake in
        many, unit = unit.lower().endswith("s"), unit.lower().rstrip("s")
        ns = [number(a)] + ([number(b)] if b else [])
        inside = s[:m.start()].count("(") > s[:m.start()].count(")")
        if unit == "cup" or unit == "pint":
            ml = [n * (240 if unit == "cup" else 475) for n in ns]
            words = "–".join(neat(x / 1000) for x in ml) + " litres" if min(ml) >= 1000 else "–".join(str(int(round(x / 5) * 5 if x < 200 else round(x / 10) * 10)) for x in ml) + " ml"
            return words if unit != "cup" else f"{m.group(0)} / {words}" if inside else f"{m.group(0)} ({words})"
        if unit in ("quart", "qt", "gallon"):
            words = "–".join(neat(n * 3.8 if unit == "gallon" else n) for n in ns)      # a quart is a litre, near enough
            return f"{words}-litre" if gap.strip() == "-" or (not many and ns[-1] > 1) else f"{words} litre" + ("" if words == "1" else "s")
        g = [n * (454 if unit in ("pound", "lb") else 28.35) for n in ns]
        if unit in ("ounce", "oz") and re.match(r"\s*(?:microwave\S* |heatproof |coffee )*(?:mug|glass|cup|jar|ramekin|bottle)", s[m.end():], re.I):
            return "–".join(str(int(round(n * 29.6 / 10) * 10)) for n in ns) + " ml"
        if min(g) >= 1000:
            return "–".join(neat(x / 1000) for x in g) + " kg"
        return "–".join(str(int(round(x / 50) * 50 if unit in ("pound", "lb") and x > 200 else round(x / 5) * 5)) for x in g) + " g"
    s = US_MEASURE.sub(one, s)
    if not re.search(r"°C|gas mark", s, re.I):          # "a moderate oven" means nothing on today's dials
        s = re.sub(rf"(?i)(?<!the )(?<!your )\b({'|'.join(sorted(OVEN_WORDS, key=len, reverse=True))}) oven\b", lambda m: f"{m.group(0)} (about {OVEN_WORDS[m.group(1).lower()]}°C)", s, count=1)
    return s


UK_WORDS = [(rf"\b{a}\b", b) for a, b in [
    ("all[- ]purpose flour", "plain flour"), ("self[- ]rising flour", "self-raising flour"), ("whole[- ]wheat flour", "wholemeal flour"),
    ("eggplants", "aubergines"), ("eggplant", "aubergine"), ("zucchinis?", "courgette"), ("cilantro", "coriander"),
    ("scallions", "spring onions"), ("scallion", "spring onion"), ("green onions", "spring onions"), ("green onion", "spring onion"),
    ("cornstarch", "cornflour"), ("corn starch", "cornflour"), ("heavy (?:whipping )?cream", "double cream"),
    ("(?:confectioner'?s'?|powdered) sugar", "icing sugar"), ("superfine sugar", "caster sugar"), ("arugula", "rocket"),
    ("(?:green |red |yellow )?bell peppers", "peppers"), ("ground beef", "beef mince"), ("ground pork", "pork mince"),
    ("ground lamb", "lamb mince"), ("ground turkey", "turkey mince"), ("ground chicken", "chicken mince"),
    ("shrimps?", "prawns"), ("baking soda", "bicarbonate of soda"), ("plastic wrap", "cling film"), ("saran wrap", "cling film"),
    ("alumin(?:i)?um foil", "foil"), ("tin foil", "foil"), ("parchment paper", "baking paper"), ("wax(?:ed)? paper", "greaseproof paper"),
    ("skillets", "frying pans"), ("skillet", "frying pan"), ("stove ?tops?", "hob"), ("stoves?", "hob"), ("cookie sheets?", "baking tray"),
    ("baking sheets", "baking trays"), ("baking sheet", "baking tray"), ("beets", "beetroot"), ("beet", "beetroot"),
    ("rutabagas?", "swede"), ("garbanzo beans?", "chickpeas"), ("golden raisins", "sultanas"), ("molasses", "black treacle"),
    ("cookies", "biscuits"), ("cookie", "biscuit"), ("fava beans", "broad beans"), ("romaine", "cos lettuce"), ("broiler", "grill"),
    ("broiled", "grilled"), ("broiling", "grilling"), ("broil", "grill"), ("canned", "tinned"), ("cans", "tins"),
    ("candies", "sweets"), ("ziploc bags?", "sealable bag"), ("paper towels?", "kitchen paper"), ("flavor", "flavour"),
    ("flavors", "flavours"), ("flavored", "flavoured"), ("flavorful", "flavourful"), ("color", "colour"), ("colored", "coloured"),
    ("yogurt", "yogurt"), ("caramelize", "caramelise"), ("fiber", "fibre"), ("center", "centre"), ("liters?", "litres"),
    ("snow peas", "mangetout"), ("collard greens", "spring greens"), ("tomato paste", "tomato purée"), ("half[- ]and[- ]half", "single cream"),
    ("chil[ei] peppers", "chillies"), ("chil[ei] pepper", "chilli"), ("chil(?:i|e|ie)s", "chillies"), ("chil[ei]", "chilli"),
]]


TWICE = re.compile(r"\b(the|and|until|with|then|about|lined|lettuce|of|to|a|in|on|for|is|it|or|toasted|ground|chopped)(?: \1)+\b", re.I)      # slips such as "until until"


def british(s):
    """UK words and °C for a method step or note."""
    s = celsius(s)
    for rx, rep in UK_WORDS:
        s = re.sub(rx, lambda m, rep=rep: rep[:1].upper() + rep[1:] if m.group(0)[:1].isupper() else rep, s, flags=re.I)
    s = re.sub(r"\bpeppers peppers\b", "peppers", s)
    return TWICE.sub(r"\1", s)


# ------------------------------------------------------------------ tests

def full_stop(s):
    """A capital to start, a full stop to end, and no stray comma or colon before it."""
    s = re.sub(r"[\s,;:]+$", "", s.strip())
    return s[:1].upper() + s[1:] + ("" if re.search(r"[.!?][)\"”]?$", s) else ".")


def clean_steps(steps):
    """British wording and full stops. A short line ending in a colon ("For the sauce:") introduces the next step."""
    out, head = [], ""
    for s in steps:
        s = re.sub(r"\s+", " ", s).strip()
        if len(s) < 3:
            continue
        if s.endswith(":") and len(s.split()) <= 7:
            head = s
            continue
        out.append(full_stop(british(metric(f"{head} {s}" if head else s))))
        head = ""
    return out


def _tests():
    fails = 0

    def check(label, got, want):
        nonlocal fails
        ok = got == want
        fails += not ok
        if not ok:
            print(f"FAIL {label}: got {got!r}, want {want!r}")

    for text, want in [
        ("2 ½ pounds (1.35 kg) English cut beef shortribs", (1350, "g", "English cut beef shortribs")),
        ("¼ teaspoon (60 ml) garlic powder", (.25, "tsp", "garlic powder")), ("½ cup (240 ml) almond milk", (.5, "cup", "almond milk")), ("4 ounces (215 g) chocolate", (4, "oz", "chocolate")),
        ("½ cup (60 ml/2 fl oz) white wine", (60, "ml", "white wine")), ("1 cup (900 g) basmati rice, cooked", (900, "g", "basmati rice, cooked")), ("1 cup (340 g) honey", (340, "g", "honey")),
        ("1 can (15 oz) black beans, drained", (425.25, "g", "black beans, drained")),
        ("1 can (14–16 oz) of peeled, diced tomatoes", (425.25, "g", "peeled, diced tomatoes")),
        ("2 15-ounce cans chickpeas", (850.5, "g", "chickpeas")),
        ("2 x 400 g tins chopped tomatoes", (800, "g", "chopped tomatoes")),
        ("1 1/2 cups flour", (1.5, "cup", "flour")), ("1½ cups flour", (1.5, "cup", "flour")),
        ("3–6 fresh serrano chilies", (4.5, "each", "fresh serrano chilies")),
        ("½ fresh finely chopped onion", (.5, "each", "fresh finely chopped onion")),
        ("1 pinch of pepper", (1, "pinch", "pepper")), ("Salt", (None, None, "Salt")),
        ("Pinch of salt", (1, "pinch", "salt")), ("250 g / 9 oz butter", (250, "g", "butter")),
        ("9 oz / 250 g butter", (250, "g", "butter")), ("Flour – 250 g", (250, "g", "Flour")),
        ("4 garlic cloves, minced", (4, "each", "garlic cloves, minced")), ("2 cloves garlic", (2, "clove", "garlic")),
        ("1 head garlic", (10, "clove", "garlic")), ("juice of 1 lemon", (3, "tbsp", "lemon juice")),
        ("Zest and juice of 2 limes", (2, "each", "lime")), ("2 inch piece of ginger", (5, "cm", "ginger")),
        ("1 cup plus 2 tablespoons sugar", (1.125, "cup", "sugar")), ("a few sprigs of thyme", (3, "sprig", "thyme")),
        ("2 large eggs", (2, "each", "eggs")), ("1 kg chicken", (1000, "g", "chicken")), ("1 l milk", (1000, "ml", "milk")),
        ("4 chicken breasts (6 oz each)", (680.4, "g", "chicken breasts")), ("1 stick butter", (1, "stick", "butter")),
        ("1 (3-pound) chicken", (1362, "g", "chicken")), ("2 dozen oysters", (24, "each", "oysters")),
        ("2 T olive oil", (2, "tbsp", "olive oil")), ("1 t salt", (1, "tsp", "salt")), ("8 fluid ounces milk", (236.8, "ml", "milk")),
        ("1 cup (240 ml) milk", (240, "ml", "milk")), ("1 pint (570 ml) milk", (570, "ml", "milk")), ("2 pints milk", (946, "ml", "milk")), ("1 packet yeast", (1, "pack", "yeast")), ("5 cloves", (5, "each", "cloves")),
        ("Carrots", (None, None, "Carrots")), ("Cayenne pepper", (None, None, "Cayenne pepper")), ("Canola oil, as needed", (None, None, "Canola oil, as needed")),
        ("ca. 200 g cassava", (200, "g", "cassava")), ("extra virgin olive oil", (None, None, "virgin olive oil")),
        ("½ teaspoon (2.5 ml) anise seed", (.5, "tsp", "anise seed")), ("1.5 kg potatoes", (1500, "g", "potatoes")),
        ("2 tbsp. sugar", (2, "tbsp", "sugar")), ("3 stalks celery", (3, "each", "celery")),
        ("2¼-inch wide sausage casings", (1, "each", "sausage casings")), ("2 cm slices of ginger", (2, "cm", "ginger")),
        ("1 dessert spoon golden syrup", (2, "tsp", "golden syrup")), ("2 table-spoonfuls butter", (2, "tbsp", "butter")),
        ("1–2 rolls, soaked in some milk", (1.5, "each", "rolls, soaked in some milk")), ("2 rolls marzipan", (2, "pack", "marzipan")),
        ("2 tablespoons flour OR 1 egg", (2, "tbsp", "flour")),
        ("1 9-inch pie crust", (1, "each", "pie crust")), ("9-inch pie crust", (1, "each", "pie crust")),
        ("8 6-inch corn tortillas", (8, "each", "corn tortillas")), ("1 2-inch piece ginger", (5, "cm", "ginger")),
        ("8 strips bacon or 1 lb (400 g) sausage", (8, "each", "bacon")), ("1 lb or 500 g beef", (500, "g", "beef")),
        ("2 or 3 carrots", (2.5, "each", "carrots")), ("1 can (400 g) or 2 cups cooked chickpeas", (400, "g", "cooked chickpeas")),
        ("3 inch cinnamon stick", (7.5, "cm", "cinnamon stick")), ("15 oz chicken", (15, "oz", "chicken")), ("25 g butter", (25, "g", "butter")),
        ("½ a cup of flour", (.5, "cup", "flour")), ("a quarter of a pound of rice", (.25, "lb", "rice")), ("A little olive oil", (None, None, "olive oil")),
        ("A good amount of vegetable oil", (None, None, "vegetable oil")), ("Half and half cream", (None, None, "Half and half cream")), ("1 knob of butter", (15, "g", "butter")),
        ("2 pats butter", (16, "g", "butter")), ("1 taco seasoning packet", (1, "pack", "taco seasoning")), ("1 knob of ginger", (2.5, "cm", "ginger")),
        ("28 oz tomatoes", (28, "oz", "tomatoes")), ("2x400g tins tomatoes", (800, "g", "tomatoes")), ("125 ml milk", (125, "ml", "milk")),
    ]:
        g = parse_line(text)
        check(text, (g["qty"], g["unit"], g["raw"]), want)
    check("cups kept", parse_line("1¼ cups (300 g) whole wheat flour")["cups"], 1.25)
    for text, want in [("1 hour 30 minutes", 90), ("½ hour", 30), ("10–20 minutes", 15), ("Prep: 10 minutes<br/>Cooking: 5 minutes", 15),
                       ("1.5 hours", 90), ("Overnight", 480), ("30", 30), ("Two hours", 120), ("varies", None)]:
        check(text, parse_minutes(text), want)
    check("times", estimate_times(["Chop everything.", "Simmer for 45 minutes.", "Chill for 2 hours.", "Fry 3 minutes per side."], 8)[1:], (50, 120))
    check("steaming is cooking", estimate_times(["Cover with foil and steam for 4 hours. Leave to stand for 10 minutes."], 5)[1:], (240, 10))
    check("storage isn't cooking", estimate_times(["Bake for 30 minutes.", "Keeps in the fridge for 3 days."], 5)[1:], (30, 0))
    for text, want in [
        ("Cover and refrigerate for a minimum of 4 hours, ideally overnight (but not more than 8 hours for the best texture).", (0, 240)),
        ("Refrigerate for at least 2 hours or overnight.", (0, 120)),
        ("Cover and refrigerate. Marinate a minimum of 2 hours; 4 hours is the sweet spot. Beyond 8 hours the meat goes soft.", (0, 120)),
        ("Refrigerate. Two hours minimum; four hours ideal. Do not exceed overnight.", (0, 120)),
        ("Refrigerate for 2–3 days (48–72 hours).", (0, 2880)),
        ("Leave it overnight, 8 to 12 hours, in a cool place.", (0, 480)),
        ("Refrigerate for 24–48 hours, changing the water every 8 hours (at least 3 times).", (0, 1440)),
        ("Cool at room temperature for 2 hours. Refrigerate uncovered for at least 4 hours, ideally overnight.", (0, 360)),
        ("Refrigerate for at least 2 hours before grilling.", (0, 120)),
        ("Bake the chilled dough for 20 minutes.", (20, 0)), ("Fry the marinated chicken for 10 minutes.", (10, 0)),
        ("Take off the heat and leave for 20 minutes.", (0, 20)), ("Let it stand off the heat for 20 minutes.", (0, 20)),
        ("Braise in the oven 2 hr 30 min–3 hr, turning the meat halfway.", (165, 0)),
        ("Return to the oven for 1 hour to 1 hour 15 minutes, until tender.", (70, 0)),
        ("Braise for 1 hour 30 minutes, turning the pork every 30 minutes.", (90, 0)),
        ("Bake for 45 minutes. Meanwhile, simmer the sauce for 20 minutes.", (45, 0)),
        ("Bake for 20 minutes. Meanwhile, simmer the sauce for 45 minutes.", (45, 0)),
        ("Boil for 5 minutes, then cool for 30 minutes, then freeze for 4 hours.", (5, 270)),
        ("Cook the rest of the onions for 10 minutes.", (10, 0)),
        ("Let the dough rise until doubled, about 1 hour.", (0, 60)), ("Smoke for 6 to 8 hours.", (420, 0)),
        ("Place in a cooler for at least 1 hour, up to 4 hours.", (0, 60)),
        ("Marinate for 1 hour and cook for 30 minutes.", (30, 60)),
        ("Refrigerate for a minimum of 2 hours and ideally overnight.", (0, 120)),
        ("Refrigerate for forty-eight hours.", (0, 2880)), ("Bake for thirty-five minutes.", (35, 0)), ("Steam for forty minutes.", (40, 0)),
        ("Boil for one hour and twenty minutes, until tender.", (80, 0)), ("Simmer one hour and twenty, until tender.", (80, 0)),
        ("Serve immediately or refrigerate uncovered for up to 4 hours.", (0, 0)), ("Alternatively, refrigerate overnight.", (0, 0)),
        ("If using dried beans (soaked overnight), drain and rinse.", (0, 0)), ("It holds refrigerated for 24 hours.", (0, 0)),
        ("Refrigerate for at least 4 hours; overnight (8–12 hours) is ideal.", (0, 240)),
        ("Let the mix marinade for at least an hour.", (0, 60)), ("Pour in the marinade and cook for 20 minutes.", (20, 0)),
        ("Roast for about 20 minutes per pound (50 minutes per kg) until the juices run clear.", (60, 0)),
        ("Add brisket and cook 9 hours, spraying every 3 hours, to keep the temperature at 90°C.", (540, 0)),
    ]:
        check(text, estimate_times([text], 5)[1:], want)
    check("rise counted as preparing", tell_waiting_apart(150, 25, 0, (25, 15, 120)), (30, 25, 120))
    check("chilling counted as cooking", tell_waiting_apart(1, 180, 0, (15, 0, 180)), (1, 0, 180))
    check("chilling left out", tell_waiting_apart(20, 10, 0, (20, 10, 180)), (20, 10, 180))
    check("baked after", estimate_times(["The potatoes should be baked after 45 minutes."], 3)[1:], (45, 0))
    check("leading point", [parse_line(".5 TB ground allspice")[k] for k in ("qty", "unit", "raw")], [0.5, "tbsp", "ground allspice"])
    check("°F", british("Bake at 350°F in a skillet."), "Bake at 180°C (350°F) in a frying pan.")
    check("both given", british("Heat to 180°C (350°F)."), "Heat to 180°C (350°F).")
    check("full stop kept", celsius("Preheat to 450 °F. Grease the dish."), "Preheat to 230°C (450°F). Grease the dish.")
    check("abbreviation dot", celsius("Bake at 350 deg. F. for an hour"), "Bake at 180°C (350°F) for an hour")
    check("range", celsius("Heat to 350–375°F"), "Heat to 180–190°C (350–375°F)")
    check("chicken is exact", celsius("Cook until it reaches 165°F."), "Cook until it reaches 74°C (165°F).")
    check("brisket is exact", celsius("Smoke until the middle is 203°F."), "Smoke until the middle is 95°C (203°F).")
    check("yeast is exact", celsius("Warm the milk to 105–115°F."), "Warm the milk to 41–46°C (105–115°F).")
    check("syrup is exact", celsius("Boil the syrup to 240°F."), "Boil the syrup to 116°C (240°F).")
    check("odd oven setting", celsius("Bake at 385°F."), "Bake at 195°C (385°F).")
    check("pair that disagrees", celsius("Preheat oven to 350°F (125°C)."), "Preheat oven to 350°F (180°C).")
    check("frying oil", celsius("Heat the oil to 375°F (230°C)."), "Heat the oil to 375°F (190°C).")
    check("pair, °C first", celsius("Roast at 220°C (400°F)."), "Roast at 220°C (425°F).")
    check("near enough", celsius("Bake at 325°F (170°C)."), "Bake at 325°F (170°C).")
    check("no space", celsius("Preheat oven to 350F."), "Preheat oven to 180°C (350°F).")
    check("in brackets", celsius("Heat a pan (350°F in an electric pan) until 74°C inside."), "Heat a pan (180°C / 350°F in an electric pan) until 74°C inside.")
    check("one pair and one alone", celsius("Bake at 350°F (180°C) until the middle of the chicken reaches 165°F."), "Bake at 350°F (180°C) until the middle of the chicken reaches 74°C (165°F).")
    for text, want in [("Add ½ cup water.", "Add ½ cup (120 ml) water."), ("Add 4 1/2 cups of water.", "Add 4 1/2 cups (1.1 litres) of water."), ("Add 1 cup (240 ml) milk.", "Add 1 cup (240 ml) milk."), ("Add 240 ml (1 cup) milk.", "Add 240 ml (1 cup) milk."),
                       ("Use a 4-quart saucepan.", "Use a 4-litre saucepan."), ("Heat it in a 6 quart (or larger) pot.", "Heat it in a 6-litre (or larger) pot."), ("Add the oats (1 cup).", "Add the oats (1 cup / 240 ml)."), ("Boil 2 quarts of water.", "Boil 2 litres of water."), ("Bring 2 litres (2 quarts) of water to a boil.", "Bring 2 litres (2 quarts) of water to a boil."),
                       ("Pour into a gallon size zip-top bag.", "Pour into a large zip-top bag."), ("Fill the pot with 1½ gallons of water.", "Fill the pot with 5.7 litres of water."), ("Grease a 12-ounce mug.", "Grease a 360 ml mug."),
                       ("Shape 2 lbs of meat.", "Shape 900 g of meat."), ("Heat 4½ pounds charcoal.", "Heat 2 kg charcoal."), ("Fill a 1½ lb loaf tin.", "Fill a 1½ lb loaf tin."), ("Bake in a moderate oven for an hour.", "Bake in a moderate oven (about 180°C) for an hour."),
                       ("Put it in the hot oven.", "Put it in the hot oven."), ("Bake in a hot oven (220°C).", "Bake in a hot oven (220°C)."), ("Add 2–3 cups stock.", "Add 2–3 cups (480–720 ml) stock."), ("Spoon into 12 cups.", "Spoon into 12 cups.")]:
        check("metric", metric(text), want)
    check("steps", clean_steps(["For the sauce:", "melt the butter,", "Eat", "", "Serve with:"]), ["For the sauce: melt the butter.", "Eat."])
    check("a word twice", british("Stir until until thick; very very hot"), "Stir until thick; very very hot")
    print("recipe_text tests:", "all passed" if not fails else f"{fails} failed")
    return not fails


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(0 if _tests() else 1)
