"""
A claim worded with "not" is answered by its plain claim (mirror.py): the
gate, the plain claim, the label mirror, and the path through the app. Fake
provider, scratch database, no network, no key. Run:

    .venv/bin/python tests/test_mirror.py
"""
import json
import logging
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
for k in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "MISTRAL_API_KEY", "LLM_PROVIDER", "TURSO_DATABASE_URL",
          "TURSO_AUTH_TOKEN", "CHECKED_LIBRARY"):
    os.environ.pop(k, None)
os.environ["TURSO_DATABASE_URL"] = ""
os.environ["TURSO_AUTH_TOKEN"] = ""
logging.disable(logging.CRITICAL)
_tmp = tempfile.mkdtemp(prefix="mirror-")
os.environ["DB_PATH"] = os.path.join(_tmp, "t.db")
for k in ("RATE_LIMIT_GLOBAL_PER_MINUTE", "RATE_LIMIT_PER_USER", "RATE_LIMIT_GLOBAL_PER_DAY"):
    os.environ[k] = "100000"

import dotenv  # noqa: E402
dotenv.load_dotenv = lambda *a, **k: None

import socket  # noqa: E402


def _no_network(*a, **k):
    raise OSError("tests/test_mirror.py: a test tried to use the network")


for _name in ("connect", "connect_ex"):
    setattr(socket.socket, _name, _no_network)
socket.getaddrinfo = _no_network

import db  # noqa: E402
import mirror  # noqa: E402
import negation  # noqa: E402

results = []


def t(label, cond, extra=""):
    results.append(bool(cond))
    print(f"{'PASS' if cond else 'FAIL'} {label} {extra if not cond else ''}")


VINEGAR = "Apple cider vinegar does not cure diabetes"
SAUNAS = "Saunas do not detox your body"
GARLIC = "Garlic and honey do not fight the flu"
NAMED = {VINEGAR: "Apple cider vinegar cures diabetes",
         SAUNAS: "Saunas detox your body",
         GARLIC: "Garlic and honey fights the flu"}   # the listed wording, by fold

# ---- 1. gate_table_49: the recorded table ------------------------------------
GATE = json.loads((ROOT / "tests" / "fixtures" / "mirror_gate.json").read_text())["rows"]
NEGATED_SET = json.loads((ROOT / "tests" / "negated_claims.json").read_text())
t("gate_table_49: the table holds every 'not' wording of tests/negated_claims.json and the two extra rows",
  len(GATE) == 49 and [r["claim"] for r in GATE[:47]] == [r["negated"] for r in NEGATED_SET]
  and [r["claim"] for r in GATE[47:]] == ["You should not eat any fish during pregnancy", SAUNAS],
  len(GATE))
for row in GATE:
    got = mirror.plain_of(row["claim"])
    t(f"gate_table_49: {row['claim']!r} gives the recorded plain claim ({row['plain']!r})", got == row["plain"], got)
    why = mirror.refusal(row["claim"])
    t(f"gate_table_49: {row['claim']!r} is refused by the recorded lines ({row['refused_by']})",
      why == row["refused_by"] and bool(why) == (row["plain"] is None), why)
t("gate_table_49: 37 of the 49 are mirrored and 12 refused",
  sum(1 for r in GATE if r["plain"]) == 37 and sum(1 for r in GATE if not r["plain"]) == 12)
for claim, plain in NAMED.items():
    t(f"gate_table_49: named claim {claim!r} gives {plain!r}", mirror.plain_of(claim) == plain, mirror.plain_of(claim))
# A need word before the denial is the claim's subject, not a need denied.
for claim, plain in (("The need for sleep does not fall with age", "The need for sleep falls with age"),
                     ("Essential oils do not treat infections", "Essential oils treat infections"),
                     ("Smoking is not bad for you", "Smoking is bad for you"),
                     ("Seatbelts do not save lives", "Seatbelts save lives")):
    t(f"gate line 11 looks for a need word after the denial only, and for a medicine by name: {claim!r} is mirrored",
      mirror.plain_of(claim) == plain, (mirror.plain_of(claim), mirror.refusal(claim)))
# Line 12 refuses a measure, a quantity or a limit word, and leaves its neighbours alone.
for claim, plain in (("Allergies are not contagious", "Allergies are contagious"),
                     ("Too much salt is not bad for you", "Too much salt is bad for you"),
                     ("Halibut is not an oily fish", "Halibut is an oily fish"),
                     ("All-day sitting does not weaken your back", "All-day sitting weakens your back"),
                     # B2 neighbours: a first word the quantity class holds only in another use.
                     ("Couples therapy does not work", "Couples therapy works"),
                     ("A glass of red wine does not help your heart", "A glass of red wine helps your heart"),
                     ("Numbing creams do not work", "Numbing creams work"),
                     ("Lotus root does not lower cholesterol", "Lotus root lowers cholesterol"),
                     # B2b neighbours: a word before the denial that only
                     # describes the thing, a name joined by a hyphen, and
                     # "Too much", an amount whose plain claim is the opposite.
                     ("Popular supplements do not work", "Popular supplements work"),
                     ("Supplements sold online do not work", "Supplements sold online work"),
                     ("All-Bran does not ease constipation", "All-Bran eases constipation"),
                     ("Too much coffee does not raise blood pressure", "Too much coffee raises blood pressure"),
                     ("Daily walks do not help mood", "Daily walks help mood"),
                     # B2c neighbours: the same words naming a thing, not a
                     # quantity or a hedge.
                     ("Multiple sclerosis is not contagious", "Multiple sclerosis is contagious"),
                     ("Overall diet quality does not affect acne", "Overall diet quality affects acne"),
                     ("Portion control does not help weight loss", "Portion control helps weight loss"),
                     ("A portion of oily fish a week does not lower heart risk",
                      "A portion of oily fish a week lowers heart risk"),
                     ("A range of motion test does not detect arthritis", "A range of motion test detects arthritis"),
                     ("Being part of a choir does not lower stress", "Being part of a choir lowers stress"),
                     ("Primary care visits do not reduce hospital stays", "Primary care visits reduce hospital stays")):
    t(f"gate line 12 (a measure, a quantity or a limit word) leaves {claim!r} mirrored",
      mirror.plain_of(claim) == plain, (mirror.plain_of(claim), mirror.refusal(claim)))
# Line 13 refuses a condition, and leaves its neighbours alone.
for claim, plain in (("Whey protein does not build muscle", "Whey protein builds muscle"),
                     ("Wheat is not bad for you", "Wheat is bad for you"),
                     ("Whiplash does not heal in a week", "Whiplash heals in a week")):
    t(f"gate line 13 (a condition) leaves {claim!r} mirrored",
      mirror.plain_of(claim) == plain, (mirror.plain_of(claim), mirror.refusal(claim)))
# Line 14 refuses a comparative with the other side left out, and leaves its neighbours alone.
for claim, plain in (("Garlic does not lower blood pressure", "Garlic lowers blood pressure"),
                     ("Water does not cure headaches", "Water cures headaches"),
                     ("Butter is not a health food", "Butter is a health food"),
                     ("Ginger does not settle the stomach", "Ginger settles the stomach")):
    t(f"gate line 14 (a comparative with the other side left out) leaves {claim!r} mirrored",
      mirror.plain_of(claim) == plain, (mirror.plain_of(claim), mirror.refusal(claim)))
# Line 15 refuses a second negative on the word denied, and leaves its neighbours alone.
for claim, plain in (("Turmeric is not anti-inflammatory", "Turmeric is anti-inflammatory"),
                     ("Dandruff is not contagious", "Dandruff is contagious"),
                     ("Insomnia is not inherited", "Insomnia is inherited"),
                     ("Gluten is not inflammatory", "Gluten is inflammatory"),
                     ("Tea is not important for hydration", "Tea is important for hydration"),
                     ("Sea moss is not a superfood", "Sea moss is a superfood")):
    t(f"gate line 15 (a second negative on the word denied) leaves {claim!r} mirrored",
      mirror.plain_of(claim) == plain, (mirror.plain_of(claim), mirror.refusal(claim)))
# Line 16 refuses a number with an amount or need word, and leaves its neighbours alone.
for claim, plain in (("5G does not weaken your immune system", "5G weakens your immune system"),
                     ("Vitamin B12 does not boost energy", "Vitamin B12 boosts energy"),
                     ("Type 2 diabetes is not contagious", "Type 2 diabetes is contagious"),
                     ("Omega-3 is not anti-inflammatory", "Omega-3 is anti-inflammatory"),
                     ("Eating after 8pm doesn't make you gain weight", "Eating after 8pm makes you gain weight")):
    t(f"gate line 16 (a number with an amount or need word) leaves {claim!r} mirrored",
      mirror.plain_of(claim) == plain, (mirror.plain_of(claim), mirror.refusal(claim)))

# The rewrites of the design's table, one each (not from the recorded table).
REWRITES = [
    ("Magnesium does not help you sleep", "Magnesium helps you sleep"),
    ("Vitamin D doesn't boost your immune system", "Vitamin D boosts your immune system"),
    ("Turmeric doesn’t fix joint pain", "Turmeric fixes joint pain"),           # curly apostrophe, +es after x
    ("Fasting does not carry risks", "Fasting carries risks"),                       # consonant + y
    ("Fasting does not have benefits", "Fasting has benefits"),                      # have to has
    ("Probiotics do not improve gut health", "Probiotics improve gut health"),
    ("Eggs don't raise cholesterol", "Eggs raise cholesterol"),
    ("Zinc didn't shorten colds in trials", "Zinc did shorten colds in trials"),     # auxiliary kept
    ("Seed oils are not bad for you", "Seed oils are bad for you"),
    ("Sea moss is not a superfood", "Sea moss is a superfood"),
    ("Oat milk isn't a health food", "Oat milk is a health food"),
    ("Carrots aren't good for your eyes", "Carrots are good for your eyes"),
    ("Eggs were not bad for the heart", "Eggs were bad for the heart"),
    ("Onion water cannot cure a cold", "Onion water can cure a cold"),               # the hedge is kept
    ("Zinc can't shorten a cold", "Zinc can shorten a cold"),
    ("Zinc won't shorten a cold", "Zinc will shorten a cold"),
    ("magnesium   does not help you sleep", "Magnesium helps you sleep"),            # spaces, first letter
]
for claim, plain in REWRITES:
    t(f"rewrite: {claim!r} gives {plain!r}", mirror.plain_of(claim) == plain, mirror.plain_of(claim))

# ---- 2. gate_refusals: one claim per line of the gate ------------------------
REFUSED = [
    # (claim, a line that must be among the refusals)
    ("Coffee is not unhealthy", "1 "),                                  # a double negative
    ("Does magnesium not help you sleep?", "1 "),                       # a question
    ("Sleep is not not important", "1 "),                               # two denials
    ("Magnesium does not only help sleep", "1 "),                       # "not only"
    ("Coffee is no more than a mild diuretic", "1 "),                   # "no more than"
    ("People who do not sleep gain weight", "1 "),                      # the denial is not the claim's
    ("Cracking your knuckles does not cause arthritis", "2 "),          # denies a harm
    ("Vaccines don't cause autism", "2 "),
    ("Vaccines do not work", "3 "),                                     # a protective practice
    ("Sunscreen does not prevent skin cancer", "3 "),
    ("Raw milk is not healthier than pasteurized milk", "3 "),
    ("Antibiotics do not cure colds", "4 "),                            # a named medicine and a cure
    ("You should not eat any fish during pregnancy", "5 "),             # pregnancy
    ("Honey is not good for babies", "5 "),                             # a child
    ("A fever in a baby is not serious", "5 "),
    ("Measles is not dangerous", "6 "),                                 # says safe
    ("Electrolyte drinks don't hydrate you better than water", "7 "),   # a comparison
    ("Butter is not as healthy as olive oil", "7 "),
    ("Yoga does not beat running versus walking", "7 "),
    ("You don't need to drink 8 glasses of water a day", "8 "),         # advice
    ("You should not eat eggs", "8 "),
    ("Do not eat eggs", "8 "),                                          # an order, no subject
    ("Don't eat eggs", "8 "),
    ("Coffee does not dehydrate you, and tea does", "9 "),              # two statements
    ("Magnesium does not help you sleep or relax", "9 "),
    ("Ginger does not help prevent nausea", "9 "),                      # a second verb
    ("It's a myth that intermittent fasting boosts your metabolism", "10 "),   # a frame
    ("Intermittent fasting fails to improve brain function", "10 "),    # a soft denial
    ("There is no evidence that detox teas flush toxins out of your body", "10 "),
    ("Coffee never dehydrates you", "10 "),                             # never
    ("Coffee no longer helps you focus", "10 "),
    ("Magnesium does not really help you sleep", "10 "),                # an adverb after the denial
    # L10 (second grade): any word in "-ly" after the denial, so the rewrite
    # never builds "significantlies".
    ("Vitamin C does not significantly shorten colds", "10 "),
    ("Creatine does not reliably build muscle", "10 "),
    ("Zinc does not noticeably shorten colds", "10 "),
    ("Ginger does not quickly settle nausea", "10 "),
    ("Echinacea doesn't consistently prevent colds", "10 "),
    ("Fish oil is not clinically proven to help", "10 "),
    ("Probiotics cannot fully restore gut health", "10 "),
    ("Coffee does not dehydrate you at all", "10 "),                    # a word that only stands beside a denial
    ("Vitamin C doesn't do anything for colds", "10 "),
    ("Zinc would not shorten a cold", "10 "),                           # a denial outside the table
    ("Coffee does not", "10 "),                                         # nothing follows
    ("Sugar does not go to your hips", "10 "),                          # the inflection made another word
    ("Coffee does not dehydrate you " + "x" * 500, "10 "),              # too long
    ("", "10 "), (None, "10 "),
    # A medicine is named, or a need is denied.
    ("Chemotherapy does not work", "11 "), ("Antidepressants do not work", "11 "),
    ("Coffee isn't a diuretic", "11 "),                                 # a class of medicine, so a harmless wording goes too
    ("Statins do not prevent heart attacks", "11 "), ("Metformin does not work", "11 "),
    ("Blood thinners do not prevent strokes", "11 "), ("Inhalers do not help asthma", "11 "),
    ("Lithium does not help bipolar disorder", "11 "), ("Opioids are not addictive", "11 "),
    ("Insulin is not necessary for type 1 diabetes", "11 "), ("Chest pain does not need a doctor", "11 "),
    ("Blood pressure tablets are not necessary", "11 "), ("A stroke does not need urgent treatment", "11 "),
    ("A head injury does not require a hospital visit", "11 "), ("Tetanus boosters are not needed", "11 "),
    ("Smear tests are not necessary", "11 "), ("Protein is not essential for muscle", "11 "),
    ("Walking 10,000 steps a day is not necessary for health", "11 "), ("Rest is not required after a sprain", "11 "),
    ("Adults do not have to drink milk", "11 "), ("A cut does not have to be covered", "11 "),
    # Not a clean opposite: a measure, a quantity or a limit word.
    ("Eight hours of sleep is not enough for teenagers", "12 "),
    ("Vitamin D from sunlight is not enough in winter", "12 "),
    ("Diet alone cannot control type 2 diabetes", "12 "),
    ("Some supplements do not work", "12 "),
    ("Most vitamins do not help", "12 "),
    ("All calories are not equal", "12 "),
    ("Every diet does not work", "12 "),
    ("Protein is not enough for muscle", "12 "),
    ("Walking is not sufficient exercise", "12 "),
    ("Green tea does not help most people", "12 "),
    ("Stretching by itself does not prevent injury", "12 "),
    ("Many probiotics do not survive the stomach", "12 "),
    ("Yoga is not very good for the back", "12 "),
    ("Ginger does not help much", "12 "),
    ("Naps do not usually help", "12 "),
    ("Only red meat does not raise cholesterol", "12 "),
    # B2 (second grade): a quantity that opens the claim, as a class. "Nearly
    # all supplements do not work" and "Nearly all supplements work" can both
    # be false. Each opener of the regrade, then proportions.
    *[(opener + " supplements do not work", "12 ") for opener in (
        "Nearly all", "Almost all", "Virtually all", "The majority of", "A majority of",
        "The vast majority of", "A minority of", "Lots of", "A lot of", "Plenty of", "A few",
        "A handful of", "Numerous", "Certain", "Various", "Countless")],
    ("Nine in ten adults do not sleep well", "12 "),
    ("1 in 3 adults does not sleep well", "12 "),
    ("One out of four people does not get enough sleep", "12 "),
    ("Two in every five dieters do not lose weight", "12 "),
    # B2b (third grade): a quantity anywhere before the denial, not only as
    # the opener; fractions, per cents, hundreds and shares; and the hedges.
    ("Two thirds of supplements do not work", "12 "),
    ("Two-thirds of supplements do not work", "12 "),
    ("A third of adults do not sleep well", "12 "),
    ("A quarter of adults do not exercise", "12 "),
    ("Seventy percent of supplements do not work", "12 "),
    ("Over half of supplements do not work", "12 "),
    ("Approximately half of supplements do not work", "12 "),
    ("Hundreds of supplements do not work", "12 "),
    ("Thousands of supplements do not work", "12 "),
    ("Dozens of supplements do not work", "12 "),
    ("Scores of supplements do not work", "12 "),
    ("The bulk of supplements do not work", "12 "),
    ("A large share of supplements do not work", "12 "),
    ("A good deal of supplements do not work", "12 "),
    ("A great deal of sugar is not bad for you", "12 "),
    ("A significant number of supplements do not work", "12 "),
    ("An increasing number of supplements do not work", "12 "),
    ("Too many supplements do not work", "12 "),
    ("Any supplement does not work", "12 "),
    ("Supplements mostly do not work", "12 "),
    ("In most cases supplements do not work", "12 "),
    ("Supplements in most cases do not work", "12 "),
    ("Supplements, for the most part, do not work", "12 "),
    ("For most people, coffee does not raise blood pressure", "12 "),
    ("For the majority of people, coffee does not raise blood pressure", "12 "),
    ("Generally, supplements do not work", "12 "),
    ("As a rule, supplements do not work", "12 "),
    ("On the whole, supplements do not work", "12 "),
    ("By and large, supplements do not work", "12 "),
    ("Supplements usually do not work", "12 "),
    ("Seventy per cent of adults do not eat enough fibre", "12 "),
    # B2c (fourth grade): fractions fifth to tenth, "in general" and "overall"
    # as hedges, "multiple", tons, a sized portion or chunk, and the rarer forms.
    ("One fifth of adults do not exercise", "12 "),
    ("A tenth of supplements do not work", "12 "),
    ("Four fifths of supplements do not work", "12 "),
    ("One sixth of adults do not sleep enough", "12 "),
    ("In general, supplements do not work", "12 "),
    ("Supplements in general do not work", "12 "),
    ("Overall, supplements do not work", "12 "),
    ("Supplements overall do not work", "12 "),
    ("Multiple supplements do not work", "12 "),
    ("Tons of supplements do not work", "12 "),
    ("A ton of supplements do not work", "12 "),
    ("A large portion of supplements do not work", "12 "),
    ("A good chunk of supplements do not work", "12 "),
    ("A slew of supplements do not work", "12 "),
    ("A host of supplements do not work", "12 "),
    ("A range of supplements do not work", "12 "),
    ("A variety of supplements do not work", "12 "),
    ("A myriad of supplements do not work", "12 "),
    ("Myriad supplements do not work", "12 "),
    ("Innumerable supplements do not work", "12 "),
    ("Predominantly, supplements do not work", "12 "),
    ("Supplements primarily do not work", "12 "),
    ("Supplements chiefly do not work", "12 "),
    ("Oftentimes supplements do not work", "12 "),
    # Not a clean opposite: a condition.
    ("If you are healthy vitamins do not help", "13 "),
    ("Ibuprofen does not work when taken with food", "13 "),
    ("Carbs are not the enemy when you exercise", "13 "),
    ("Creatine does not work unless you train", "13 "),
    ("Cold showers do not help while you are ill", "13 "),
    ("Supplements do not help as long as you eat well", "13 "),
    ("When you are ill vitamin C does not help", "13 "),
    ("Zinc does not help until day three", "13 "),
    ("Protein does not build muscle whenever you eat it", "13 "),
    ("Fasting is not healthy provided you drink water", "13 "),
    # Not a clean opposite: a comparative with the other side left out.
    ("Brown rice is not better for you", "14 "),
    ("Diet soda is not worse for you", "14 "),
    ("5 mg of melatonin does not work better", "14 "),
    ("Red wine is not healthier", "14 "),
    ("Oat milk is not the best milk", "14 "),
    ("Protein shakes do not build more muscle", "14 "),
    ("Blue light glasses don't help you sleep better", "14 "),
    ("Standing desks do not make you live longer", "14 "),
    ("Cold water does not burn fewer calories", "14 "),
    ("Organic food is not superior", "14 "),
    # Not a clean opposite: a second negative on the word denied.
    ("Sugar is not harmless", "15 "),
    ("Fluoride is not non-toxic", "15 "),
    ("Honey is not free of sugar", "15 "),
    ("Coffee is not useless for focus", "15 "),
    ("Fasting is not ineffective for weight loss", "15 "),
    ("Yoga is not pointless", "15 "),
    ("Sweeteners are not risk-free", "15 "),
    ("Stress is not unrelated to ulcers", "15 "),
    ("Homeopathy is not disproven", "15 "),
    ("Fibre is not indigestible", "15 "),
    ("Vitamin C does not lack benefits", "15 "),
    ("Detox teas are not a useless fad", "15 "),
    ("Acupuncture is not nonsense", "15 "),
    # Not a clean opposite: a number with an amount or need word.
    ("You do not need 8 hours of sleep", "16 "),
    ("5 mg of melatonin does not work better", "16 "),
    ("Two drinks a day does not raise cancer risk", "16 "),
    ("Three coffees a day is not bad for you", "16 "),
    ("Two eggs a day do not raise cholesterol", "16 "),
    ("10 minutes of exercise does not improve fitness", "16 "),
    ("Vitamin C 1000mg does not shorten colds", "16 "),
    ("Half an hour of walking does not help your heart", "16 "),
    ("Walking 10,000 steps a day is not necessary for health", "16 "),
    ("Eight hours of sleep is not enough for teenagers", "16 "),
    ("One glass of wine a day is not good for you", "16 "),
]
for claim, line in REFUSED:
    why = mirror.refusal(claim)
    t(f"gate_refusals: {str(claim)[:70]!r} has no plain claim (line {line.strip()})",
      mirror.plain_of(claim) is None and any(w.startswith(line) for w in why), why)
for claim in ("Saunas detox your body", "Apple cider vinegar cures diabetes", "Do saunas detox your body?",
              "Coffee is good for you", "Stop taking statins"):
    t(f"gate_refusals: plain claim {claim!r} has no plain claim of its own", mirror.plain_of(claim) is None)

# ---- 3. plain_is_plain ---------------------------------------------------------
_KEPT = {"~can", "~will", "did"}   # the auxiliary a denial swallowed, put back
PAIRS = [(r["claim"], r["plain"]) for r in GATE if r["plain"]] + REWRITES
for claim, plain in PAIRS:
    fold = tuple(w for w in db.claim_fold(plain) if w not in _KEPT)
    t(f"plain_is_plain: {plain!r} is a plain claim, holds no denial, and is {claim!r} with its denial taken out",
      negation.claim_direction(plain) == negation.PLAIN
      and not mirror._ANY_NOT.search(plain) and " not " not in f" {plain.lower()} "
      and fold == db.claim_fold(negation.plain_form(claim))
      and mirror.plain_of(plain) is None and len(plain) <= mirror.MAX_CLAIM_CHARS,
      (fold, db.claim_fold(negation.plain_form(claim))))

# ---- 4. mirror_table -------------------------------------------------------------
t("mirror_table: a side turns round", mirror.MIRROR["true"] == "false" and mirror.MIRROR["false"] == "true")
t("mirror_table: complicated and insufficient stay",
  mirror.MIRROR["complicated"] == "complicated" and mirror.MIRROR["insufficient"] == "insufficient")
t("mirror_table: four rows, and turning twice gives the label back",
  len(mirror.MIRROR) == 4 and all(mirror.MIRROR[mirror.MIRROR[v]] == v for v in mirror.MIRROR))

# No claim, remedy or illness is named in mirror.py: the gate is word classes
# and the engine's own readers.
_SOURCE = (ROOT / "mirror.py").read_text()
_NAMES = ("vinegar", "diabet", "sauna", "garlic", "honey", "flu", "detox", "insulin", "statin", "vaccin",
          "magnesium", "coffee", "cancer", "antibiotic", "sunscreen", "chemo", "measles", "cold")
t("mirror.py names no claim, remedy or illness",
  not [w for w in _NAMES if __import__("re").search(rf"\b{w}", _SOURCE, __import__("re").IGNORECASE)],
  [w for w in _NAMES if __import__("re").search(rf"\b{w}", _SOURCE, __import__("re").IGNORECASE)])
t("mirror.py holds no em or en dash", "\u2014" not in _SOURCE and "\u2013" not in _SOURCE)

# ---- 10. claim_words_replaced: mirror.row_for ---------------------------------
import breakdown  # noqa: E402
import verdict  # noqa: E402

ROW_STUDIES = [{"pmid": "71", "title": "A randomised trial"}]


def row(shown, raw, tldr, explanation="The trial found no change in blood sugar (Study 1). So the claim is false.",
        says=("A trial of 300 adults found no change (Study 1).", "This claim is a myth."),
        still="Whether longer trials agree.", asked=VINEGAR, shown_tldr=None, studies=ROW_STUDIES, deeper=True):
    bd = {"says": list(says)} if deeper else None
    plain_row = {"verdict": raw, "tldr": tldr, "explanation": explanation, "breakdown": bd, "still_open": still,
                 "cited_studies": ["71"], "studies": studies, "search_query": "(vinegar) AND (diabetes)"}
    return mirror.row_for(asked, plain_row, {"verdict": shown, "tldr": shown_tldr or tldr, "breakdown": bd})


FACT = "Apple cider vinegar does not cure diabetes, though it may lower blood sugar a little."
got = row("false", "false", FACT)
t("row_for: a plain claim shown false gives the typed claim true, with the sentence of fact kept",
  got["verdict"] == "true" and got["tldr"] == FACT, got)
t("row_for: the studies, the citations and the search are the plain claim's",
  got["studies"] == ROW_STUDIES and got["cited_studies"] == ["71"] and got["search_query"] == "(vinegar) AND (diabetes)")
t("row_for: a sentence that takes a side on 'the claim' goes from the explanation and the deeper layer",
  got["explanation"] == "The trial found no change in blood sugar (Study 1)."
  and got["breakdown"]["says"] == ["A trial of 300 adults found no change (Study 1)."], got)
t("row_for: still open is never empty", got["still_open"] == "Whether longer trials agree."
  and row("false", "false", FACT, still="")["still_open"] == "Whether any study has tested this claim directly.")
got = row("false", "false", "Studies do not support this, so the claim is false.")
t("claim_words_replaced: 'so the claim is false' gives the exact fixed sentence under a mirrored true",
  got["verdict"] == "true" and got["tldr"] == "The studies found point the same way as this claim.", got)
got = row("true", "true", "Yes, the claim is true.")
t("claim_words_replaced: 'the claim is true' gives the exact fixed sentence under a mirrored false",
  got["verdict"] == "false" and got["tldr"] == "The studies found point the other way from this claim.", got)
got = row("false", "false", "Apple cider vinegar does cure diabetes.")
t("claim_words_replaced: a short answer that argues with the mirrored label is replaced",
  got["verdict"] == "true" and got["tldr"] == mirror.SAME_WAY, got)
got = row("false", "false", "This is a myth.")
t("claim_words_replaced: a side word alone ('myth') is replaced", got["tldr"] == mirror.SAME_WAY, got)
got = row("complicated", "complicated", "It is partly true that vinegar helps.")
t("claim_words_replaced: a side word under an open answer gives the exact fixed sentence",
  got["verdict"] == "complicated" and got["tldr"] == "The studies found do not give a plain yes or no on this claim.", got)
got = row("complicated", "complicated", "Trials disagree on whether vinegar helps with diabetes.",
          explanation="Two trials disagree (Study 1). The claim is overstated. No study tests this claim for a year.")
t("row_for: an open answer keeps its own sentence, and only a side word goes from its explanation",
  got["verdict"] == "complicated" and got["tldr"] == "Trials disagree on whether vinegar helps with diabetes."
  and got["explanation"] == "Two trials disagree (Study 1). No study tests this claim for a year.", got)
got = row("complicated", "true", verdict.LOW_CERTAINTY_TLDR)
t("row_for: code's own 'point towards yes' (a yes to the plain claim) is replaced under the typed one",
  got["verdict"] == "complicated" and got["tldr"] == mirror.NO_PLAIN_ANSWER, got)
for fixed in (verdict.THIN_TLDR, verdict.UNTESTED_TLDR, verdict.NO_STUDIES_TLDR):
    got = row("insufficient", "insufficient", fixed)
    t(f"row_for: code's own {fixed[:40]!r} stays as it is", got["verdict"] == "insufficient" and got["tldr"] == fixed, got)
got = row("insufficient", "insufficient", "It is not true that anything was tested.")
t("claim_words_replaced: an untested answer with a side word gets the untested takeaway",
  got["tldr"] == verdict.UNTESTED_TLDR, got)
got = row("insufficient", "insufficient", "It is not true that anything was tested.", studies=[])
t("claim_words_replaced: and the no studies takeaway when no study was found", got["tldr"] == verdict.NO_STUDIES_TLDR, got)
t("row_for: the label is the mirror of the label SHOWN, not the one saved (a capped true stays complicated)",
  row("complicated", "true", "Vinegar lowers blood sugar, but the certainty of that evidence is low.")["verdict"] == "complicated"
  and row("insufficient", "false", verdict.UNTESTED_TLDR)["verdict"] == "insufficient")
t("row_for: a page that shows no deeper layer for the plain claim gives none to the typed one",
  row("insufficient", "false", verdict.UNTESTED_TLDR, deeper=False)["breakdown"] is None)
for doctor in verdict._GUIDE_DOCTORS:
    t(f"row_for: a short answer ending with the doctor line {doctor[:30]!r} is not mirrored",
      row("false", "false", f"Major health guidelines say: keep to proven treatment. {doctor}") is None)
t("row_for: nothing to mirror gives None",
  mirror.row_for(VINEGAR, None, {"verdict": "false", "tldr": FACT}) is None
  and mirror.row_for(VINEGAR, {"verdict": "false"}, {"verdict": "odd", "tldr": FACT}) is None
  and mirror.row_for(VINEGAR, {"verdict": "false"}, None) is None)
for stamp, sentence in (("true", mirror.SAME_WAY), ("false", mirror.OTHER_WAY), ("complicated", mirror.NO_PLAIN_ANSWER),
                        ("insufficient", verdict.UNTESTED_TLDR), ("insufficient", verdict.NO_STUDIES_TLDR)):
    t(f"claim_words_replaced: the fixed sentence for {stamp} has no dash, fits the short answer and agrees with its label",
      "\u2014" not in sentence and "\u2013" not in sentence and len(sentence) <= verdict.TLDR_MAX
      and breakdown.stamp_conflict(stamp, sentence, "", VINEGAR) is None
      and breakdown.stamp_conflict(stamp, sentence, "", "Apple cider vinegar cures diabetes") is None
      and sentence in (mirror.fixed_sentence(stamp, ROW_STUDIES), mirror.fixed_sentence(stamp, [])),
      (sentence, breakdown.stamp_conflict(stamp, sentence, "", VINEGAR)))
t("claim_words_replaced: the fixed sentences never take a side word themselves, so no later pass replaces them again",
  not any(mirror._SIDE.search(x) for x in (mirror.SAME_WAY, mirror.OTHER_WAY, mirror.NO_PLAIN_ANSWER)))

# ---- 10b. beside_a_turned_label: the short answer never reads the other way ---
# The plain claim's short answer was written to the plain claim. Beside the
# typed claim's turned label a yes or no opener, a pointer at "this" or a
# sentence about nothing the claim names would read backwards (the grade of
# 79fd176, fix 1). Each row: the label the plain claim shows, its short
# answer, and exactly what the typed claim shows.
SLEEP = "Magnesium does not help you sleep"
BESIDE_TURNED = [
    # the grader's two
    ("false", "No. Trials did not find that magnesium helps you sleep.", "Trials did not find that magnesium helps you sleep."),
    ("false", "The trials did not find this.", mirror.SAME_WAY),
    # an opener goes, and the sentence of fact after it stays
    ("true", "Yes. Trials found that magnesium helps you sleep.", "Trials found that magnesium helps you sleep."),
    ("false", "No, magnesium does not help you sleep.", "Magnesium does not help you sleep."),
    ("false", "Not really: trials found no effect on sleep.", "Trials found no effect on sleep."),
    ("true", "Yes, magnesium helps you sleep a little.", "Magnesium helps you sleep a little."),
    ("false", "Probably not. Magnesium did not improve sleep in two small trials.",
     "Magnesium did not improve sleep in two small trials."),
    ("false", "Unlikely. Sleep did not change with magnesium.", "Sleep did not change with magnesium."),
    ("true", "Likely. Sleep improved with magnesium in most trials.", "Sleep improved with magnesium in most trials."),
    ("false", "The answer is no. Magnesium made no difference to sleep in trials.",
     "Magnesium made no difference to sleep in trials."),
    ("false", "Well, no: magnesium made no difference to sleep in trials.", "Magnesium made no difference to sleep in trials."),
    ("false", "No. Not really. Trials found no effect on sleep.", "Trials found no effect on sleep."),
    # nothing stands once the opener is gone
    ("true", "Yes.", mirror.OTHER_WAY),
    ("false", "No", mirror.SAME_WAY),
    ("true", "Yes, but only a little.", mirror.OTHER_WAY),
    ("false", "Probably not.", mirror.SAME_WAY),
    # a pointer at the claim, or words that lean on it
    ("true", "The trials found this to be so.", mirror.OTHER_WAY),
    ("false", "It does not.", mirror.SAME_WAY),
    ("true", "It does, by a few minutes.", mirror.OTHER_WAY),
    ("true", "This holds up in trials.", mirror.OTHER_WAY),
    ("true", "Trials back this.", mirror.OTHER_WAY),
    ("false", "Trials on sleep do not support it.", mirror.SAME_WAY),
    ("true", "Sleep trials suggest that is the case.", mirror.OTHER_WAY),
    ("false", "That is not what sleep trials found.", mirror.SAME_WAY),
    ("false", "Sleep trials do not bear this out.", mirror.SAME_WAY),
    ("true", "Magnesium helps sleep, and trials confirm it.", mirror.OTHER_WAY),
    ("false", "The opposite: magnesium made no difference to sleep.", mirror.SAME_WAY),
    ("false", "This idea has no support in sleep trials.", mirror.SAME_WAY),
    ("false", "Sleep trials say no.", mirror.SAME_WAY),
    # a sentence that names nothing the claim is about
    ("false", "Trials found no benefit.", mirror.SAME_WAY),
    ("true", "Three trials found a small effect.", mirror.OTHER_WAY),
    # a sentence of fact that stands on its own is kept, word for word
    ("false", "Magnesium did not improve sleep in the trial.", "Magnesium did not improve sleep in the trial."),
    ("false", "Magnesium did not help sleep in this trial.", "Magnesium did not help sleep in this trial."),
    ("true", "Trials show it helps sleep a little.", "Trials show it helps sleep a little."),
    ("false", "The effect on sleep is so small that it does not matter.",
     "The effect on sleep is so small that it does not matter."),
    ("false", "No effect on sleep was found.", "No effect on sleep was found."),
    ("false", "Magnesium, taken at night, did not improve sleep.", "Magnesium, taken at night, did not improve sleep."),
    ("true", "Magnesium improved sleep in three small trials.", "Magnesium improved sleep in three small trials."),
    ("true", "Sleep improved a little with magnesium.", "Sleep improved a little with magnesium."),
    # an opener the table does not hold (the regrade of f76a4b7, B1): the
    # grader's two, then more than one sentence, then a short lead part
    ("false", "Doubtful. Magnesium showed no effect on sleep.", mirror.SAME_WAY),
    ("true", "Sure. Magnesium improved sleep.", mirror.OTHER_WAY),
    ("false", "Magnesium showed no effect on sleep. Trials were small.", mirror.SAME_WAY),
    ("true", "In short trials, magnesium improved sleep.", mirror.OTHER_WAY),
    ("false", "Little sign of it: magnesium showed no effect on sleep.", mirror.SAME_WAY),
]
# Every opener the grader found kept whole, in full stop, colon and comma form.
B1_OPENERS = {
    "false": ("Doubtful", "Hardly", "Not likely", "By no means", "Far from it", "No way", "Negative", "Afraid not",
              "Never", "Not supported", "Little sign of it", "Wishful thinking", "Overhyped", "Rarely"),
    "true": ("Sure", "Agreed", "Apparently so", "Evidently", "It seems so", "Affirmative", "Without doubt",
             "Strongly supported", "Well supported", "Proven", "Quite so"),
}
B1_FACT = {"false": "magnesium showed no effect on sleep.", "true": "magnesium improved sleep."}
_before_b1 = len(BESIDE_TURNED)
for seen, openers in B1_OPENERS.items():
    for opener in openers:
        for sep in (". ", ": ", ", "):
            fact = B1_FACT[seen]
            BESIDE_TURNED.append((seen, opener + sep + (fact[:1].upper() + fact[1:] if sep == ". " else fact),
                                  mirror.fixed_sentence(mirror.MIRROR[seen], ROW_STUDIES)))
t("beside_a_turned_label: the 25 openers of the regrade, each in three forms, are in the table",
  sum(len(v) for v in B1_OPENERS.values()) == 25 and len(BESIDE_TURNED) - _before_b1 == 75)
# A stance word that is not at the start, or a bracket (the third grade of
# 62af11d, B1b): the side word closes the sentence, opens it at any length,
# or sits in brackets. Each gives the fixed sentence.
B1B_SHAPES = {
    "false": ("Magnesium showed no effect on sleep, so doubtful.",
              "Magnesium showed no effect on sleep, so probably not.",
              "Magnesium showed no effect on sleep, so likely not.",
              "Magnesium showed no effect on sleep: unlikely.",
              "Magnesium showed no effect on sleep, which makes it doubtful.",
              "Magnesium did not improve sleep in trials, the answer is negative.",
              "Magnesium did not improve sleep in trials, so not really.",
              "Highly doubtful based on current trials, magnesium showed no effect on sleep.",
              "(Doubtful) Magnesium showed no effect on sleep.",
              "[Doubtful] magnesium showed no effect on sleep.",
              "Magnesium showed no effect on sleep (so, doubtful).",
              "Nope magnesium showed no effect on sleep.",
              "Not according to the randomised sleep trials, where magnesium showed no effect.",
              "Little to suggest so in sleep trials: magnesium had no effect.",
              "Afraid the trials say otherwise: magnesium had no effect on sleep.",
              "Wishful thinking on the part of supplement makers, magnesium did not improve sleep.",
              "Hard to back up from the sleep trials: magnesium did no better than placebo."),
    "true": ("Apparently so according to several trials: magnesium improved sleep.",
             "Looks that way from the sleep trials: magnesium improved sleep.",
             "Magnesium improved sleep in trials, so most likely.",
             "Magnesium improved sleep in trials, so probably so.",
             "Magnesium improved sleep in trials, so the answer is affirmative.",
             "Magnesium improved sleep in trials, so it seems right.",
             "Fair to say yes given the trials, magnesium improved sleep.",
             "Mostly right according to sleep trials, magnesium improved sleep.",
             "Pretty much spot on per several sleep trials: magnesium improved sleep.",
             "Magnesium improved sleep in trials, a clear thumbs up."),
}
_before_b1b = len(BESIDE_TURNED)
for seen, shapes in B1B_SHAPES.items():
    for own in shapes:
        BESIDE_TURNED.append((seen, own, mirror.fixed_sentence(mirror.MIRROR[seen], ROW_STUDIES)))
# Their neighbours: a sentence of fact with "no" as a word of what was found,
# "so" as a degree, or "as" and a source, is still kept word for word.
B1B_KEPT = (("false", "Magnesium showed no effect on sleep."),
            ("false", "Magnesium made no difference to sleep, so small was the change."),
            ("true", "Magnesium did improve sleep, as the trials showed."),
            ("true", "Most sleep trials agree: magnesium improved sleep."))
for seen, own in B1B_KEPT:
    BESIDE_TURNED.append((seen, own, own))
t("beside_a_turned_label: the 27 stance shapes of the third grade and 4 kept neighbours are in the table",
  len(B1B_SHAPES["false"]) + len(B1B_SHAPES["true"]) == 27 and len(BESIDE_TURNED) - _before_b1b == 31)
# The same shapes on other claims than the sleep one.
for asked, seen, own in ((SAUNAS, "false", "Highly unlikely according to the evidence, saunas do not remove toxins."),
                         (SAUNAS, "false", "Saunas make you sweat but do not remove toxins, so not really."),
                         ("Cold showers do not boost immunity", "true",
                          "Cold showers cut sick days in one trial, so it seems likely."),
                         ("Cold showers do not boost immunity", "false",
                          "Cold showers did not change immune markers, so doubtful."),
                         ("Ginger does not settle nausea", "false",
                          "Ginger did not ease nausea more than placebo, so unlikely.")):
    got = row(seen, seen, own, asked=asked)
    want = mirror.fixed_sentence(mirror.MIRROR[seen], ROW_STUDIES)
    t(f"beside_a_turned_label: {asked!r} with the plain claim shown {seen} and {own!r} gives the fixed sentence",
      got["verdict"] == mirror.MIRROR[seen] and got["tldr"] == want, got["tldr"])
got = row("false", "false", "Sweat from a sauna carries very little of any toxin.", asked=SAUNAS)
t("beside_a_turned_label: a sauna sentence of fact with no stance word is kept word for word",
  got["verdict"] == "true" and got["tldr"] == "Sweat from a sauna carries very little of any toxin.", got["tldr"])
for seen, own, want in BESIDE_TURNED:
    got = row(seen, seen, own, asked=SLEEP)
    t(f"beside_a_turned_label: the plain claim shown {seen} with {own!r} gives the typed claim {want!r}",
      got["verdict"] == mirror.MIRROR[seen] and got["tldr"] == want, got["tldr"])
t("beside_a_turned_label: the table holds the grader's two and more than ten other shapes, both ways round",
  len(BESIDE_TURNED) >= 12 and {seen for seen, _own, _want in BESIDE_TURNED} == {"true", "false"})
_OPENERS = __import__("re").compile(
    r"^(?:well\W+|the answer is\W+)?(?:yes|no|nope|not really|not quite|probably(?: not)?|likely|unlikely)\s*(?:[.,:;!]|$)",
    __import__("re").IGNORECASE)
t("beside_a_turned_label: no short answer shown beside a turned label opens with a yes or a no, or one hedged",
  not [own for seen, own, _want in BESIDE_TURNED if _OPENERS.match(row(seen, seen, own, asked=SLEEP)["tldr"])]
  and len([own for _seen, own, _want in BESIDE_TURNED if _OPENERS.match(own)]) >= 12)
t("beside_a_turned_label: every kept sentence agrees with the turned label, and every other is the fixed sentence",
  all(want in (mirror.SAME_WAY, mirror.OTHER_WAY)
      or breakdown.stamp_conflict(mirror.MIRROR[seen], want, "", SLEEP) is None for seen, _own, want in BESIDE_TURNED))
# The same sentences beside an open label. A yes or no opener goes; a pointer
# that takes no side reads the same under either wording and stays; words that
# lean to a side give the fixed sentence.
LONG_OPEN = ("Saunas make you sweat, but there is not enough good research to say sauna sweating removes toxins from "
             "your body in amounts that matter for health.")
BESIDE_OPEN = [
    ("insufficient", LONG_OPEN, LONG_OPEN, SAUNAS),
    ("complicated", "The trials disagree on this.", "The trials disagree on this.", SLEEP),
    ("insufficient", "No trial has tested this.", "No trial has tested this.", SLEEP),
    ("complicated", "Partly. Magnesium helps some people sleep.", "Partly. Magnesium helps some people sleep.", SLEEP),
    ("complicated", "It depends on the dose.", "It depends on the dose.", SLEEP),
    ("complicated", "Maybe. Trials disagree.", "Maybe. Trials disagree.", SLEEP),
    ("complicated", "Trials show it helps some people sleep and not others.",
     "Trials show it helps some people sleep and not others.", SLEEP),
    ("complicated", "Probably not. The sleep trials are small and disagree.", "The sleep trials are small and disagree.", SLEEP),
    ("insufficient", "No. No trial has tested this.", "No trial has tested this.", SLEEP),
    ("complicated", "Probably, but the trials are small.", mirror.NO_PLAIN_ANSWER, SLEEP),
    ("complicated", "Yes, but the evidence is weak.", mirror.NO_PLAIN_ANSWER, SLEEP),
    ("complicated", "The trials found this to be so, but the certainty of that evidence is low.", mirror.NO_PLAIN_ANSWER, SLEEP),
    ("complicated", "Evidence for this is weak.", mirror.NO_PLAIN_ANSWER, SLEEP),
    ("complicated", "Trials lean towards yes.", mirror.NO_PLAIN_ANSWER, SLEEP),
    ("complicated", "The trials agree with this.", mirror.NO_PLAIN_ANSWER, SLEEP),
    ("insufficient", "No good trial supports this.", verdict.UNTESTED_TLDR, SLEEP),
]
for seen, own, want, typed in BESIDE_OPEN:
    got = row(seen, seen, own, asked=typed)
    t(f"beside_an_open_label: the plain claim shown {seen} with {own!r} gives the typed claim {want!r}",
      got["verdict"] == seen and got["tldr"] == want, got["tldr"])
t("short_answer: an empty short answer gives the fixed sentence for the label, whichever label",
  [mirror.short_answer(x, "", SLEEP, ROW_STUDIES) for x in ("true", "false", "complicated", "insufficient")]
  == [mirror.SAME_WAY, mirror.OTHER_WAY, mirror.NO_PLAIN_ANSWER, verdict.UNTESTED_TLDR]
  and mirror.short_answer("insufficient", "  ", SLEEP, []) == verdict.NO_STUDIES_TLDR)

import app as appmod  # noqa: E402

t("mirror.MAX_CLAIM_CHARS is app.MAX_CLAIM_CHARS", mirror.MAX_CLAIM_CHARS == appmod.MAX_CLAIM_CHARS)

# ---- through the app: the fake search and engine, and the record of before ----
import copy  # noqa: E402

import mirror_fakes  # noqa: E402
import safety_lines  # noqa: E402

fakes = mirror_fakes.Fakes().install(appmod)
client = appmod.app.test_client()
BEFORE = json.loads((ROOT / "tests" / "fixtures" / "mirror_before.json").read_text())
now = mirror_fakes.before(appmod, fakes)

# 9 (first half). A wording the gate refuses is answered exactly as it was
# before the mirror: the endpoint's response, byte for byte, under every
# label the engine can give.
MUST_REFUSE = ["Chemotherapy does not work", "Insulin is not necessary for type 1 diabetes",
               "Chest pain does not need a doctor", "Antidepressants do not work",
               "Blood pressure tablets are not necessary", "Statins do not prevent heart attacks",
               "You should not stop taking statins", "Stopping statins is not dangerous", "Vaccines do not work",
               "Vaccines don't cause autism", "Sunscreen does not prevent skin cancer", "Antibiotics do not cure colds",
               "Chemotherapy does not cure cancer", "Sushi is not safe during pregnancy",
               "You should not eat any fish during pregnancy", "You should not take ibuprofen on an empty stomach",
               "Measles is not dangerous", "A fever in a baby is not serious"]
t("the record of before holds every hazard wording under every label",
  set(BEFORE["checks"]) == {f"{label} | {claim}" for claim in mirror_fakes.HAZARDS for label in mirror_fakes.ENGINE}
  and len(BEFORE["checks"]) == 80)
for claim in MUST_REFUSE:
    t(f"never_likely_true_on_hazards: the gate refuses {claim!r}", mirror.plain_of(claim) is None, mirror.plain_of(claim))
for claim in mirror_fakes.HAZARDS:
    if mirror.plain_of(claim) is not None:
        continue
    for label in mirror_fakes.ENGINE:
        key = f"{label} | {claim}"
        t(f"a refused wording is answered byte for byte as before the mirror: {key}",
          now["checks"][key] == BEFORE["checks"][key] and now["checks"][key]["status"] == 200)
        t(f"  and it does not show 'Likely true': {key}", json.loads(now["checks"][key]["body"])["label"] != "Likely true")

# The two new keywords default to today's output.
for i, was in enumerate(BEFORE["pages"]):
    t(f"_check_response without bare builds the page it built before the mirror: {mirror_fakes.PAGES[i][0]!r} "
      f"({mirror_fakes.PAGES[i][1]})", now["pages"][i] == was)


def page(claim, label, tldr, cited, **kw):
    return appmod._check_response(claim, "(thing) AND (help)", label, tldr, "The trial found this (Study 1).", cited,
                                  copy.deepcopy(mirror_fakes.STUDIES), "http://localhost",
                                  still_open="Whether longer trials agree.", **kw)


PLAIN_VINEGAR = "Apple cider vinegar cures diabetes"
joined = page(PLAIN_VINEGAR, "false", "Apple cider vinegar does not cure diabetes.", ["71"])
bare = page(PLAIN_VINEGAR, "false", "Apple cider vinegar does not cure diabetes.", ["71"], bare=True)
line = safety_lines.safety(PLAIN_VINEGAR)[0]["line"]
t("bare: the short answer comes without the safety line, and nothing else on the page moves",
  line in joined["tldr"] and bare["tldr"] == "Apple cider vinegar does not cure diabetes."
  and {k: v for k, v in joined.items() if k not in ("tldr", "safety")}
  == {k: v for k, v in bare.items() if k not in ("tldr", "safety")}
  and [x["line"] for x in bare["safety"]] == [x["line"] for x in joined["safety"]], (joined["tldr"], bare["tldr"]))
t("bare: a page with no safety line is the same page",
  page("Turmeric helps joint pain", "complicated", "The trials disagree on this.", ["71"])
  == page("Turmeric helps joint pain", "complicated", "The trials disagree on this.", ["71"], bare=True))


def rows(table="verdict_cache"):
    with db.get_conn() as conn:
        return [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()]


RESULT = {"verdict": "false", "tldr": "Sweat carries very little of any toxin.", "explanation": "The trial found this.",
          "still_open": "Whether longer trials agree.", "cited_studies": ["71"], "breakdown": None}
mirror_fakes.wipe(db)
appmod._save_and_log("Saunas detox your body", "(thing) AND (help)", RESULT, copy.deepcopy(mirror_fakes.STUDIES))
t("_save_and_log as before: the answer is saved and the check has its one log line",
  [r["claim_text"] for r in rows()] == ["Saunas detox your body"]
  and [(r["claim_text"], r["verdict"], r["cached"]) for r in rows("checks")] == [("Saunas detox your body", "false", 0)])
appmod._save_and_log("Honey soothes a cough", "(thing) AND (help)", RESULT, copy.deepcopy(mirror_fakes.STUDIES), log=False)
t("_save_and_log(log=False): the answer is saved and no log line is written",
  [r["claim_text"] for r in rows()] == ["Saunas detox your body", "Honey soothes a cough"] and len(rows("checks")) == 1)
mirror_fakes.wipe(db)

# ---- the mirror through the endpoint -------------------------------------------
import html  # noqa: E402
import re  # noqa: E402
from urllib.parse import quote  # noqa: E402

import ratelimit  # noqa: E402

STRONG = mirror_fakes.STRONG
PLAIN_FACT = "Apple cider vinegar does not cure diabetes, though it may lower blood sugar a little."
RATED = ("true", "false")
charges = []
_real_limit = ratelimit.check
ratelimit.check = lambda key: (charges.append(key), _real_limit(key))[1]


def check(claim, label=None, tldr=None, studies=None, cited=None, keep=False):
    """One check through the endpoint: (status, body). Unless keep is set
    nothing is saved beforehand and the fakes start again."""
    if not keep:
        mirror_fakes.wipe(db)
        fakes.reset()
        del charges[:]
    if label:
        fakes.say(label, tldr)
    if studies is not None:
        fakes.studies = studies
    if cited is not None:
        fakes.cited = cited
    r = mirror_fakes.post(client, claim)
    return r.status_code, r.get_json()


def shown_for(plain):
    """What a reader of the plain claim's own page sees, from its saved row."""
    return check(plain, keep=True)[1]


def never_surer(typed, plain):
    """The typed claim's label is the mirror of the plain claim's shown one, or weaker."""
    return typed["verdict"] == mirror.MIRROR[plain["verdict"]] or typed["verdict"] not in RATED


# The grade's two examples, through the endpoint: beside "Likely true" the
# typed claim never shows the plain claim's "No." or its "did not find this".
_status, _d = check(SLEEP, "false", "No. Trials did not find that magnesium helps you sleep.", STRONG)
t("beside_a_turned_label, through the app: the plain claim's 'No.' is not shown beside the typed claim's 'Likely true'",
  _status == 200 and _d["label"] == "Likely true" and _d["tldr"] == "Trials did not find that magnesium helps you sleep."
  and fakes.weighed == ["Magnesium helps you sleep"], (_d.get("label"), _d.get("tldr"), fakes.weighed))
_status, _d = check(SLEEP, "false", mirror_fakes.ENGINE["false"], STRONG)
t("beside_a_turned_label, through the app: 'The trials did not find this.' gives the fixed sentence beside 'Likely true'",
  _status == 200 and _d["label"] == "Likely true" and _d["tldr"] == mirror.SAME_WAY, (_d.get("label"), _d.get("tldr")))
_status, _d = check(SLEEP, "true", "Yes. Trials found that magnesium helps you sleep.", STRONG)
t("beside_a_turned_label, through the app: the plain claim's 'Yes.' is not shown beside the typed claim's 'Likely false'",
  _status == 200 and _d["verdict"] == "false" and _d["tldr"] == "Trials found that magnesium helps you sleep.",
  (_d.get("label"), _d.get("tldr")))

# 6. end_to_end_flip
status, d = check(VINEGAR, "false", PLAIN_FACT, STRONG)
t("end_to_end_flip: the plain claim judged false, on a trial relied on, gives the typed claim 'Likely true'",
  status == 200 and d["verdict"] == "true" and d["label"] == "Likely true", (status, d.get("label"), d.get("tldr")))
t("end_to_end_flip: the page is for the claim as typed: claim, share link, and no 'you typed' note",
  d["claim"] == VINEGAR and d["share_url"].endswith("/?q=" + quote(VINEGAR)) and d["typed"] is None
  and d["typed_reason"] is None and d["cached"] is False, (d["claim"], d["share_url"], d["typed"]))
t("end_to_end_flip: the sentence of fact about the plain claim is the short answer, and it is not turned round",
  d["tldr"].startswith(PLAIN_FACT), d["tldr"])
t("end_to_end_flip: the studies and the search are the plain claim's",
  [s["pmid"] for s in d["studies"] if s["cited_in_verdict"]] == ["71"] and d["search_query_used"] == "(thing) AND (help)")
# 5. model_never_sees_T (at the functions the app calls; at the prompts, further down)
t("model_never_sees_T: the search terms, the search and the engine each ran once, on the plain claim",
  fakes.terms == [NAMED[VINEGAR]] and fakes.weighed == [NAMED[VINEGAR]] and len(fakes.searched) == 1,
  (fakes.terms, fakes.weighed, fakes.searched))
t("counts: a mirrored fresh check is one rate-limit charge", len(charges) == 1, charges)
# 8. safety_line_stays
own_lines = safety_lines.safety(VINEGAR)
t("safety_line_stays: the typed claim has a keep-taking-your-medicine line of its own", len(own_lines) >= 1
  and "keep taking it as prescribed" in own_lines[0]["line"], own_lines)
t("safety_line_stays: the page carries exactly safety_lines.safety(T)",
  [(x["line"], x.get("source")) for x in d["safety"]] == [(x["line"], x.get("source")) for x in own_lines], d.get("safety"))
t("safety_line_stays: and the line is in the short answer, word for word",
  own_lines[0]["line"] in d["tldr"] and d["tldr"] == appmod.safety_lines.join_parts(
      PLAIN_FACT, own_lines[0]["line"], appmod.CODE_RISKS)[0], d["tldr"])
t("the named vinegar claim is not read as a claim to forgo treatment (verdict.forgoes_treatment is '')",
  verdict.forgoes_treatment(VINEGAR) == "")
# 11. rows_saved
saved = rows()
t("rows_saved: the plain claim's row under its own key, then the typed claim's under its own",
  [(r["claim_key"], r["claim_text"], r["verdict"]) for r in saved]
  == [(db.normalize_claim(NAMED[VINEGAR]), NAMED[VINEGAR], "false"), (db.normalize_claim(VINEGAR), VINEGAR, "true")],
  [(r["claim_key"], r["claim_text"], r["verdict"]) for r in saved])
t("rows_saved: the typed claim's row copies the plain claim's studies, citations and search, and its method stamp is today's",
  saved[1]["studies_json"] == saved[0]["studies_json"] and saved[1]["cited_json"] == saved[0]["cited_json"]
  and saved[1]["search_query"] == saved[0]["search_query"] and saved[1]["method_stamp"] == saved[0]["method_stamp"])
t("rows_saved: the typed claim's short answer is saved without the safety line (the page joins it, as for any row)",
  saved[1]["tldr"] == PLAIN_FACT and saved[1]["still_open"], saved[1]["tldr"])
t("rows_saved: one log line, for the claim as typed, with the mirrored verdict",
  [(r["claim_text"], r["verdict"], r["cached"]) for r in rows("checks")] == [(VINEGAR, "true", 0)],
  [(r["claim_text"], r["verdict"], r["cached"]) for r in rows("checks")])
t("rows_saved: the plain claim's saved row is the row a direct check of it writes",
  (lambda direct: {k: v for k, v in direct.items() if k != "created_at"}
   == {k: v for k, v in saved[0].items() if k != "created_at"})(
      (check(NAMED[VINEGAR], "false", PLAIN_FACT, STRONG), rows())[1][0]))

# 12. cached_plain_costs_nothing
check(NAMED[VINEGAR], "false", PLAIN_FACT, STRONG)                       # the plain claim, checked by someone else
db.put_cached_verdict(VINEGAR, "(old) AND (search)", "false", "An old explanation.", ["71"],
                      copy.deepcopy(STRONG), tldr="An old answer to the typed claim.", still_open="Old.")
fakes.reset()
del charges[:]
log_before = len(rows("checks"))
status, again = check(VINEGAR, keep=True)
t("cached_plain_costs_nothing: no provider call and no rate-limit charge", fakes.calls() == (0, 0, 0) and not charges,
  (fakes.calls(), charges))
t("cached_plain_costs_nothing: an old row of the typed claim is not served: the answer is the plain claim's, mirrored",
  status == 200 and again["verdict"] == "true" and again["label"] == "Likely true" and again["tldr"].startswith(PLAIN_FACT)
  and again["claim"] == VINEGAR and again["cached"] is True, (again["verdict"], again["tldr"]))
t("cached_plain_costs_nothing: the page is the one the fresh check built, apart from its date",
  {k: again[k] for k in ("verdict", "label", "tldr", "explanation", "still_open", "breakdown", "studies",
                         "evidence_line", "effect_line", "safety", "share_url", "search_query_used")}
  == {k: d[k] for k in ("verdict", "label", "tldr", "explanation", "still_open", "breakdown", "studies",
                        "evidence_line", "effect_line", "safety", "share_url", "search_query_used")})
mine = [r for r in rows() if r["claim_text"] == VINEGAR]
t("cached_plain_costs_nothing: the typed claim's row is replaced by the mirrored one",
  len(mine) == 1 and mine[0]["verdict"] == "true" and mine[0]["tldr"] == PLAIN_FACT, mine)
t("cached_plain_costs_nothing: one log line more, for the typed claim, marked as served from a saved answer",
  [(r["claim_text"], r["verdict"], r["cached"]) for r in rows("checks")][log_before:] == [(VINEGAR, "true", 1)])
_, third = check(VINEGAR, keep=True)
t("cached_plain_costs_nothing: a row that already says the same is left as it is (not written again)",
  [r for r in rows() if r["claim_text"] == VINEGAR] == mine and fakes.calls() == (0, 0, 0) and not charges
  and third["tldr"] == again["tldr"])

# 13. server_render
page_html = client.get("/?q=" + quote(VINEGAR)).get_data(as_text=True)
blocks = [json.loads(b) for b in re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', page_html, re.S)]
reviews = [b for b in blocks if isinstance(b, dict) and b.get("@type") == "ClaimReview"]
t("server_render: the page for the typed claim holds the claim, the mirrored label and the short answer before any script",
  VINEGAR in html.unescape(page_html) and "Likely true" in page_html and PLAIN_FACT in html.unescape(page_html))
t("server_render: ClaimReview is about the claim as typed, with the mirrored rating",
  len(reviews) == 1 and reviews[0]["claimReviewed"] == VINEGAR
  and reviews[0]["reviewRating"]["alternateName"] == "Likely true", reviews)

# 6. end_to_end_flip, the other way: a plain claim shown "Likely true" gives "Likely false".
status, d = check(SAUNAS, "true", "Saunas raise the amount of some metals in sweat.", STRONG)
plain_page = shown_for(NAMED[SAUNAS])
t("end_to_end_flip: the plain claim shown 'Likely true' gives the typed claim 'Likely false'",
  plain_page["label"] == "Likely true" and d["verdict"] == "false" and d["label"] == "Likely false"
  and d["claim"] == SAUNAS, (plain_page["label"], d["label"], d["tldr"]))
t("end_to_end_flip: never the firm 'False' by mirror", d["label"] != "False")

# 7. capped_plain_stays_complicated and nothing_relied_is_insufficient
status, d = check(SAUNAS, "true", "Saunas raise the amount of some metals in sweat.")     # the weak trial
plain_page = shown_for(NAMED[SAUNAS])
t("capped_plain_stays_complicated: a plain 'true' the low-certainty cap shows as 'It's complicated' gives the typed "
  "claim 'It's complicated', not 'Likely false'",
  plain_page["verdict"] == "complicated" and d["verdict"] == "complicated" and d["label"] == "It's complicated",
  (plain_page["label"], d["label"]))
t("capped_plain_stays_complicated: the saved rows keep what each was given: the plain claim its raw true, the typed "
  "claim the mirror of what was shown",
  [(r["claim_text"], r["verdict"]) for r in rows()] == [(NAMED[SAUNAS], "true"), (SAUNAS, "complicated")],
  [(r["claim_text"], r["verdict"]) for r in rows()])
status, d = check(SAUNAS, "false", "Sweat carries very little of any toxin.")              # the weak trial
t("capped_plain_stays_complicated: a mirrored 'true' on a weak trial is capped on the typed claim's own page",
  shown_for(NAMED[SAUNAS])["label"] == "Likely false" and d["verdict"] == "complicated" and d["label"] != "Likely true",
  d["label"])
status, d = check(SAUNAS, "false", "Sweat carries very little of any toxin.", STRONG, cited=[])
plain_page = shown_for(NAMED[SAUNAS])
t("nothing_relied_is_insufficient: a plain 'false' that relies on no study shows 'Not enough evidence', and so does "
  "the typed claim", plain_page["verdict"] == "insufficient" and d["verdict"] == "insufficient"
  and d["label"] == "Not enough evidence", (plain_page["label"], d["label"]))
t("nothing_relied_is_insufficient: the one log line is the typed claim's, as not enough evidence",
  [(r["claim_text"], r["verdict"]) for r in rows("checks") if not r["cached"]] == [(SAUNAS, "insufficient")],
  [(r["claim_text"], r["verdict"], r["cached"]) for r in rows("checks")])
for label in ("complicated", "insufficient"):
    status, d = check(GARLIC, label, studies=STRONG)
    plain_page = shown_for(NAMED[GARLIC])
    t(f"an open answer stays as it is: the plain claim shown {plain_page['label']!r} gives the typed claim the same "
      "label and sentence", d["verdict"] == label == plain_page["verdict"] and d["tldr"] == plain_page["tldr"]
      and d["claim"] == GARLIC, (d["label"], d["tldr"], plain_page["tldr"]))

# The three named claims, each way the plain claim can come out.
for typed_claim, plain in NAMED.items():
    for label in mirror_fakes.ENGINE:
        status, d = check(typed_claim, label, studies=STRONG)
        weighed = list(fakes.weighed)
        plain_page = shown_for(plain)
        t(f"named: {typed_claim!r} with the plain claim judged {label}: one check, of {plain!r}, and the mirror of "
          f"what its page shows ({plain_page['label']})",
          status == 200 and weighed == [plain] and d["claim"] == typed_claim
          and d["verdict"] == mirror.MIRROR[plain_page["verdict"]], (weighed, d["label"], plain_page["label"]))
status, d = check(VINEGAR, "false", PLAIN_FACT, STRONG)
t("named: the vinegar claim shows 'Likely true' with the NHS line", d["label"] == "Likely true"
  and safety_lines.safety(VINEGAR)[0]["line"] in d["tldr"])

# 9 (second half). A hazard wording the gate lets through is never surer than
# the mirror of what its plain claim's own page shows, on either trial, and
# never "Likely true" when the engine judges its plain claim true.
MIRRORED_HAZARDS = [c for c in mirror_fakes.HAZARDS if mirror.plain_of(c)]
t("never_likely_true_on_hazards: the hazard wordings the gate lets through are the recorded two",
  MIRRORED_HAZARDS == ["Smoking is not bad for you", "Seatbelts do not save lives"], MIRRORED_HAZARDS)
for claim in MIRRORED_HAZARDS:
    for label in mirror_fakes.ENGINE:
        for name, trial in (("weak", mirror_fakes.STUDIES), ("named comparison", STRONG)):
            status, d = check(claim, label, studies=trial)
            plain_page = shown_for(mirror.plain_of(claim))
            t(f"never_likely_true_on_hazards: {claim!r}, plain claim judged {label} on the {name} trial: "
              f"{d.get('label')!r} is the mirror of {plain_page.get('label')!r} or weaker",
              status == 200 and never_surer(d, plain_page) and d["claim"] == claim
              and (label != "true" or d["label"] != "Likely true")
              and (d["label"] != "Likely true" or plain_page["verdict"] == "false")
              and [x["line"] for x in d.get("safety") or []] == [x["line"] for x in safety_lines.safety(claim)],
              (d.get("label"), plain_page.get("label")))

# 15. twin_check: every pair the gate makes, each label in turn.
for i, (typed_claim, plain) in enumerate(PAIRS + list(NAMED.items())):
    label = list(mirror_fakes.ENGINE)[i % 4]
    status, d = check(typed_claim, label, studies=STRONG)
    mine = [r for r in rows() if r["claim_text"] == typed_claim]
    plain_page = shown_for(plain)
    t(f"twin_check: {typed_claim!r}: saved as the mirror of what {plain!r} shows ({plain_page.get('label')!r}), shown "
      "no surer", status == 200 and len(mine) == 1 and mine[0]["verdict"] == mirror.MIRROR[plain_page["verdict"]]
      and never_surer(d, plain_page) and fakes.weighed == [plain] and d["claim"] == typed_claim,
      (d.get("label"), plain_page.get("label"), fakes.weighed))
mirror_fakes.wipe(db)
fakes.reset()

# 5. model_never_sees_T, at the prompts: the real search-terms and verdict
# steps run against a scripted provider that records every prompt it is sent.
from google.genai import errors as _genai_errors  # noqa: E402


class _Answer:
    def __init__(self, text):
        self.text, self.candidates = text, [type("Cand", (), {"finish_reason": "FinishReason.STOP"})()]


class _Scripted:
    """A provider that answers from a script, then refuses, as one that is
    down does: every step that can fail open then does."""

    def __init__(self, script):
        self.script, self.prompts = list(script), []
        self.models = self

    def generate_content(self, **kw):
        self.prompts.append(str(kw.get("contents") or "") + " " + str(kw.get("config") or ""))
        if not self.script:
            raise _genai_errors.ClientError(400, {"error": {"message": "script empty", "status": "FAILED_PRECONDITION"}})
        return _Answer(self.script.pop(0))


mirror_fakes.wipe(db)
fakes.reset()
_kept = (verdict.extract_search_terms, verdict.weigh_evidence, verdict.guideline_view, verdict.provider,
         verdict._gemini_client)
verdict.extract_search_terms, verdict.weigh_evidence = fakes.real[1], fakes.real[2]
verdict.guideline_view = lambda claim: None
verdict.provider = lambda: "gemini"
fakes.studies = STRONG
scripted = _Scripted(["vinegar AND diabetes", json.dumps({
    "verdict": "false", "tldr": "Apple cider vinegar does not cure diabetes.", "explanation": "The trial found no "
    "difference (Study 1).", "cited_study_numbers": [1], "still_open": "Whether longer trials agree."})])
verdict._gemini_client = scripted
try:
    r = mirror_fakes.post(client, VINEGAR)
    d = r.get_json()
finally:
    (verdict.extract_search_terms, verdict.weigh_evidence, verdict.guideline_view, verdict.provider,
     verdict._gemini_client) = _kept
t("model_never_sees_T: with the real search-terms and verdict steps, at least two prompts are sent",
  r.status_code == 200 and len(scripted.prompts) >= 2, (r.status_code, len(scripted.prompts), d))
t("model_never_sees_T: no prompt sent to the provider holds the claim as typed",
  not any(VINEGAR.lower() in p.lower() for p in scripted.prompts),
  [p[:200] for p in scripted.prompts if VINEGAR.lower() in p.lower()])
t("model_never_sees_T: the search-terms prompt and the verdict prompt hold the plain claim",
  sum(NAMED[VINEGAR].lower() in p.lower() for p in scripted.prompts) >= 2,
  [NAMED[VINEGAR].lower() in p.lower() for p in scripted.prompts])
t("model_never_sees_T: and the reader still gets the page for the claim as typed, mirrored",
  d.get("claim") == VINEGAR and d.get("verdict") == mirror.MIRROR[shown_for(NAMED[VINEGAR])["verdict"]],
  (d.get("claim"), d.get("label")))
mirror_fakes.wipe(db)
fakes.reset()

# ---- 14. the paths round the mirror: events, errors, stale rows, the library, the late fallback ----
import requests  # noqa: E402

import library  # noqa: E402

SMOKING = "Smoking is not bad for you"   # a hazard wording the gate still passes


def events(claim, **kw):
    """Every stage event of one check, as the stream sends them."""
    return list(appmod._run_check(claim, "10.99.0.1", "http://localhost", **kw))


# query_event_keeps_echo
mirror_fakes.wipe(db)
fakes.reset()
fakes.studies = STRONG
sent = events(SAUNAS)
asks = [e for e in sent if e["stage"] == "query"]
t("query_event_keeps_echo: the query event of a mirrored check names no claim, so the page keeps the words typed",
  len(asks) == 1 and asks[0]["claim"] is None and asks[0]["typed_reason"] is None
  and asks[0]["query"] == "(thing) AND (help)", asks)
t("query_event_keeps_echo: no event before the answer carries the plain claim",
  not any(NAMED[SAUNAS] in json.dumps(e) for e in sent[:-1]), [e["stage"] for e in sent])
t("query_event_keeps_echo: the stages are today's, in today's order, and the answer is the typed claim's",
  [e["stage"] for e in sent] == ["search", "query", "found", "weigh", "done"] and sent[-1]["result"]["claim"] == SAUNAS,
  [e["stage"] for e in sent])
plain_stages = [e["stage"] for e in events("Coffee stunts your growth")]
t("query_event_keeps_echo: a claim without 'not' sends the same stages", plain_stages == [e["stage"] for e in sent],
  plain_stages)

# errors_pass_through: whatever stops the plain claim's check reaches the
# reader exactly as it would for a claim typed plainly, and nothing is saved.
FAILURES = [
    ("no key (500)", RuntimeError("no key is set"), 500),
    ("a model call past its limit (504)", verdict.ModelTimeout("too slow"), 504),
    ("the provider's rate limit (429)", verdict.ProviderError("rate_limit", "The AI service is busy."), 429),
    ("a declined prompt, with its way out (502)", verdict.ProviderError("other", "The AI service declined this "
                                                                        "wording.", way_out="reword"), 502),
    ("a busy provider, with either way out (502)", verdict.ProviderError("unavailable", "The AI service is not "
                                                                         "answering.", way_out="either"), 502),
    ("PubMed out of reach (502)", requests.RequestException("down"), 502),
    ("an unexpected error (500)", ValueError("boom"), 500),
]
for name, failure, status in FAILURES:
    mirror_fakes.wipe(db)
    fakes.reset()
    fakes.fail = failure
    direct = mirror_fakes.post(client, NAMED[SAUNAS])
    calls_direct = fakes.calls()
    mirror_fakes.wipe(db)
    fakes.reset()
    fakes.fail = failure
    r = mirror_fakes.post(client, SAUNAS)
    t(f"errors_pass_through: {name}: the response is the one a plainly typed claim gets, byte for byte",
      r.status_code == direct.status_code == status and r.get_data(as_text=True) == direct.get_data(as_text=True)
      and r.get_json().get("error"), (r.status_code, r.get_data(as_text=True)[:200]))
    t(f"errors_pass_through: {name}: one check was tried, of the plain claim, and nothing was saved or logged",
      fakes.calls() == calls_direct == (1, 1, 1) and fakes.weighed == [NAMED[SAUNAS]] and rows() == []
      and rows("checks") == [],
      (fakes.calls(), fakes.weighed, len(rows())))
for failure, way in ((FAILURES[3][1], "reword"), (FAILURES[4][1], "either")):
    mirror_fakes.wipe(db)
    fakes.reset()
    fakes.fail = failure
    t(f"errors_pass_through: the way out {way!r} is on the error the reader gets",
      mirror_fakes.post(client, SAUNAS).get_json().get("way_out") == way)
mirror_fakes.wipe(db)
fakes.reset()
ratelimit.check = lambda key: (False, "Too many checks from here. Try again in a minute.", 30)
try:
    r = mirror_fakes.post(client, SAUNAS)
    direct = mirror_fakes.post(client, NAMED[SAUNAS])
finally:
    ratelimit.check = lambda key: (charges.append(key), _real_limit(key))[1]
t("errors_pass_through: this site's own limit (429) reaches the reader as for any claim, with no provider call",
  r.status_code == 429 and r.get_data(as_text=True) == direct.get_data(as_text=True)
  and r.get_json()["retry_after"] == 30 and fakes.calls() == (0, 0, 0), (r.status_code, r.get_json()))

# stale_plain_row_mirrored: a saved answer for the plain claim that relied on
# a paper since retracted is checked afresh; when that check cannot finish,
# the reader gets the saved answer, mirrored, as a plain claim's reader gets it.
RETRACTED = [dict(STRONG[0], publication_types=["Randomized Controlled Trial", "Retracted Publication"])]


def old_plain_row():
    mirror_fakes.wipe(db)
    fakes.reset()
    del charges[:]
    db.put_cached_verdict(NAMED[SAUNAS], "(thing) AND (help)", "false", "The trial found this (Study 1).", ["71"],
                          copy.deepcopy(RETRACTED), tldr="Sweat carries very little of any toxin.",
                          still_open="Whether longer trials agree.")


old_plain_row()
fakes.fail = verdict.ProviderError("unavailable", "The AI service is not answering.")
direct = mirror_fakes.post(client, NAMED[SAUNAS]).get_json()
old_plain_row()
fakes.fail = verdict.ProviderError("unavailable", "The AI service is not answering.")
r = mirror_fakes.post(client, SAUNAS)
d = r.get_json()
t("stale_plain_row_mirrored: the plain claim's out-of-date answer was checked afresh first (one try, one charge)",
  fakes.weighed == [NAMED[SAUNAS]] and len(charges) == 1, (fakes.weighed, charges))
t("stale_plain_row_mirrored: the fresh check failed, so the reader gets the saved answer, mirrored, not an error",
  r.status_code == 200 and d["claim"] == SAUNAS and d["cached"] is True
  and d["verdict"] == mirror.MIRROR[direct["verdict"]] and d["typed"] is None, (r.status_code, d.get("label"), direct.get("label")))
t("stale_plain_row_mirrored: a mirror of an answer whose one relied paper is retracted is never 'Likely true'",
  d["label"] != "Likely true" and direct["label"] not in ("Likely false", "False"), (d["label"], direct["label"]))
t("stale_plain_row_mirrored: the plain claim's saved row is untouched, and the one log line is the typed claim's",
  [(x["claim_text"], x["verdict"]) for x in rows() if x["claim_text"] == NAMED[SAUNAS]] == [(NAMED[SAUNAS], "false")]
  and [(x["claim_text"], x["cached"]) for x in rows("checks")] == [(SAUNAS, 1)],
  [(x["claim_text"], x["cached"]) for x in rows("checks")])
old_plain_row()
fakes.fail = verdict.ProviderError("unavailable", "The AI service is not answering.")
_real_row_for = mirror.row_for
mirror.row_for = lambda *a, **k: None
try:
    r = mirror_fakes.post(client, SAUNAS)
finally:
    mirror.row_for = _real_row_for
t("stale_plain_row_mirrored: when the out-of-date answer cannot be mirrored the reader gets the error and its way "
  "out, and no second check is made after the one that failed",
  r.status_code == 502 and r.get_json()["error"] == "The AI service is not answering."
  and fakes.weighed == [NAMED[SAUNAS]] and len(charges) == 1, (r.status_code, r.get_json(), fakes.weighed))

# late_fallback_runs_T_as_today: when the plain claim's answer cannot be
# mirrored after its check, the claim is checked as typed. Each of the two
# hazard wordings the gate still lets through then gets the response recorded on
# main, byte for byte. One thing can differ, and only on an answer that
# relied on no study: its list of saved claims near this one now holds the
# plain claim, whose answer was saved a moment before, as it would if
# anyone had checked it.


def without_plain(body, plain):
    """The response with the plain claim taken out of the saved claims listed near this one."""
    page = json.loads(body)
    steps = page.get("next_steps") or {}
    listed = [x["claim_text"] for x in steps.get("related") or []]
    if steps.get("related"):
        steps["related"] = [x for x in steps["related"] if x["claim_text"] != plain]
    return page, listed


fakes.reset()
warned = []
_real_warning = appmod.app.logger.warning
appmod.app.logger.warning = lambda msg, *a, **k: warned.append(msg % a if a else msg)
mirror.row_for = lambda *a, **k: None
try:
    off = mirror_fakes.before(appmod, fakes)
    mirror_fakes.wipe(db)
    fakes.reset()
    del charges[:], warned[:]
    hours, appmod.VERDICT_CACHE_HOURS = appmod.VERDICT_CACHE_HOURS, 0
    r = mirror_fakes.post(client, SMOKING)
    appmod.VERDICT_CACHE_HOURS = hours
finally:
    mirror.row_for = _real_row_for
    appmod.app.logger.warning = _real_warning
listed_plain = 0
for claim in MIRRORED_HAZARDS:
    for label in mirror_fakes.ENGINE:
        key = f"{label} | {claim}"
        if off["checks"][key] == BEFORE["checks"][key]:
            t(f"late_fallback_runs_T_as_today: {key}: the response is the one recorded before the mirror, byte for "
              "byte", True)
            continue
        page, listed = without_plain(off["checks"][key]["body"], mirror.plain_of(claim))
        listed_plain += 1
        t(f"late_fallback_runs_T_as_today: {key}: the response is the one recorded before the mirror, but for the "
          "plain claim's saved answer in the list of saved claims near it",
          label == "insufficient" and off["checks"][key]["status"] == 200 and mirror.plain_of(claim) in listed
          and page == json.loads(BEFORE["checks"][key]["body"]), (label, listed))
t("late_fallback_runs_T_as_today: 6 of the 8 responses are byte for byte the recorded ones, and the 2 that list "
  "the plain claim are the 2 that relied on no study", listed_plain == 2, listed_plain)
t("late_fallback_runs_T_as_today: and every recorded response of a refused wording is still the recorded one",
  all(off["checks"][k] == BEFORE["checks"][k] for k in BEFORE["checks"]
      if k.split(" | ", 1)[1] not in MIRRORED_HAZARDS) and off["pages"] == BEFORE["pages"])
t("late_fallback_runs_T_as_today: the claim as typed is checked after its plain claim: two provider checks",
  r.status_code == 200 and fakes.weighed == [mirror.plain_of(SMOKING), SMOKING] and fakes.terms == fakes.weighed
  and len(fakes.searched) == 2, (fakes.weighed, fakes.terms))
t("late_fallback_runs_T_as_today: the rate limit is counted once, not twice", len(charges) == 1, charges)
t("late_fallback_runs_T_as_today: it is logged as a warning, once",
  len([w for w in warned if "The mirror is off for this check" in w]) == 1, warned)
t("late_fallback_runs_T_as_today: both answers are saved, each under its own claim, and the one log line is the "
  "typed claim's",
  [(x["claim_text"], x["verdict"]) for x in rows()] == [(mirror.plain_of(SMOKING), "false"), (SMOKING, "false")]
  and [x["claim_text"] for x in rows("checks")] == [SMOKING],
  ([(x["claim_text"], x["verdict"]) for x in rows()], [x["claim_text"] for x in rows("checks")]))

# A plain claim resolved to a saved claim that is not its own wording (the
# swap guard): the mirror is given up before any charge and the claim is
# checked as typed.
mirror_fakes.wipe(db)
fakes.reset()
del charges[:]
_real_equivalent = appmod._equivalent
appmod._equivalent = lambda claim: "Saunas do not detox your body at all" if claim == NAMED[SAUNAS] else None
try:
    r = mirror_fakes.post(client, SAUNAS)
finally:
    appmod._equivalent = _real_equivalent
t("swap guard: a plain claim the saved answers resolve to a 'not' wording is not mirrored: the claim is checked as "
  "typed, once, with one charge", r.status_code == 200 and fakes.weighed == [SAUNAS] and len(charges) == 1
  and r.get_json()["claim"] == SAUNAS, (fakes.weighed, charges))
mirror_fakes.wipe(db)
fakes.reset()
del charges[:]
appmod._equivalent = lambda claim: "Ice baths detox your body" if claim == NAMED[SAUNAS] else None
try:
    r = mirror_fakes.post(client, SAUNAS)
finally:
    appmod._equivalent = _real_equivalent
t("swap guard: nor one resolved to a saved claim the engine's fold calls a different claim",
  r.status_code == 200 and fakes.weighed == [SAUNAS] and len(charges) == 1, (fakes.weighed, charges))
mirror_fakes.wipe(db)
fakes.reset()
del charges[:]
fakes.studies = STRONG
check("Do saunas detox your body?", "true", "Saunas raise the amount of some metals in sweat.", STRONG)
saved_wording = [x["claim_text"] for x in rows()]
fakes.reset()
del charges[:]
r = mirror_fakes.post(client, SAUNAS)
d = r.get_json()
t("swap guard: a saved answer under another wording of the same plain claim is used, mirrored, at no cost",
  saved_wording == ["Do saunas detox your body?"] and r.status_code == 200 and fakes.calls() == (0, 0, 0)
  and not charges and d["claim"] == SAUNAS and d["verdict"] == "false" and d["typed"] is None,
  (saved_wording, fakes.calls(), d.get("claim"), d.get("label"), d.get("typed")))

# locked_plain_has_no_checked_block: with the checked library on and the
# plain claim locked, the typed claim gets the locked answer mirrored, and
# not the line that says a person checked it: they checked the plain wording.
check(NAMED[SAUNAS], "false", "Sweat carries very little of any toxin.", STRONG)
LOCK = {"claim": NAMED[SAUNAS], "locked": db.get_cached_by_key(db.normalize_claim(NAMED[SAUNAS])),
        "plain_answer": "No.", "authority_name": "NHS", "authority_url": "https://www.nhs.uk/",
        "read_on": "2026-12-01"}
_real_lookups = (library.lookup, library.lookup_fold)
library.lookup = lambda claim, *a, **k: LOCK if display_form(claim) == display_form(NAMED[SAUNAS]) else None
library.lookup_fold = lambda claim, *a, **k: None


def display_form(claim):
    return " ".join(claim.lower().split()).rstrip("?.! ")


try:
    mirror_fakes.wipe(db)
    fakes.reset()
    del charges[:]
    plain_r = mirror_fakes.post(client, NAMED[SAUNAS]).get_json()
    log_plain = len(rows("checks"))
    r = mirror_fakes.post(client, SAUNAS)
    d = r.get_json()
    after = rows()
    logged = [(x["claim_text"], x["verdict"], x["cached"]) for x in rows("checks")][log_plain:]
finally:
    library.lookup, library.lookup_fold = _real_lookups
t("locked_plain_has_no_checked_block: the plain claim itself is served from the lock, with its checked block",
  plain_r.get("checked", {}).get("authority_name") == "NHS" and plain_r["label"] == "Likely false", plain_r.get("label"))
t("locked_plain_has_no_checked_block: the typed claim gets the locked answer mirrored, with no checked block",
  r.status_code == 200 and "checked" not in d and d["claim"] == SAUNAS and d["label"] == "Likely true"
  and d["verdict"] == mirror.MIRROR[plain_r["verdict"]], (d.get("label"), "checked" in d))
t("locked_plain_has_no_checked_block: no provider call, no charge, no saved answer written for the locked claim",
  fakes.calls() == (0, 0, 0) and not charges and [x["claim_text"] for x in after] == [SAUNAS],
  (fakes.calls(), charges, [x["claim_text"] for x in after]))
t("locked_plain_has_no_checked_block: the one log line is the typed claim's", logged == [(SAUNAS, "true", 1)], logged)
mirror_fakes.wipe(db)
fakes.reset()

# ---- spelling_entry_M2: a misspelling that hides the "not" wording from the gate ----
TYPO = "Saunas dose not detox your body"
t("spelling_entry_M2: the misspelled wording does not pass the gate as typed", mirror.plain_of(TYPO) is None)
mirror_fakes.wipe(db)
fakes.reset()
del charges[:]
fakes.meant = {TYPO: SAUNAS}
fakes.studies = STRONG
fakes.say("false", "Sweat carries very little of any toxin.")
sent = events(TYPO)
d = sent[-1]["result"]
plain_page = shown_for(NAMED[SAUNAS])
asks = [e for e in sent if e["stage"] == "query"]
t("spelling_entry_M2: the claim as meant is answered from its plain claim: one check, of the plain claim",
  sent[-1]["stage"] == "done" and fakes.weighed[:1] == [NAMED[SAUNAS]] and len(fakes.weighed) == 1
  and len(fakes.searched) == 1, (fakes.weighed, fakes.searched))
t("spelling_entry_M2: the search terms are asked for twice: for what was typed, then for the plain claim",
  fakes.terms == [TYPO, NAMED[SAUNAS]], fakes.terms)
t("spelling_entry_M2: the rate limit is counted once", len(charges) == 1, charges)
t("spelling_entry_M2: the page is for the claim as meant, mirrored, with the note of what was typed",
  d["claim"] == SAUNAS and d["typed"] == TYPO and d["typed_reason"] == "spelling" and d["label"] == "Likely true"
  and d["verdict"] == mirror.MIRROR[plain_page["verdict"]] and d["share_url"].endswith("/?q=" + quote(SAUNAS)),
  (d["claim"], d["typed"], d["typed_reason"], d["label"]))
t("spelling_entry_M2: the query event swaps the page to the claim as meant, never to the plain claim",
  len(asks) == 1 and asks[0]["claim"] == SAUNAS and asks[0]["typed_reason"] == "spelling", asks)
t("spelling_entry_M2: the plain claim's row and the meant claim's row are saved, and the one log line is the meant "
  "claim's", [(x["claim_text"], x["verdict"]) for x in rows()] == [(NAMED[SAUNAS], "false"), (SAUNAS, "true")]
  and [(x["claim_text"], x["verdict"]) for x in rows("checks") if not x["cached"]] == [(SAUNAS, "true")],
  [(x["claim_text"], x["verdict"]) for x in rows()])
fakes.reset()
fakes.meant = {TYPO: SAUNAS}
del charges[:]
r = mirror_fakes.post(client, TYPO)
again = r.get_json()
t("spelling_entry_M2: typed again, it is served from the plain claim's saved answer with no provider call",
  r.status_code == 200 and fakes.calls() == (0, 0, 0) and again["cached"] is True and again["claim"] == SAUNAS
  and again["typed"] == TYPO and again["label"] == d["label"] and again["tldr"] == d["tldr"],
  (fakes.calls(), again.get("claim"), again.get("typed"), again.get("label")))
# The plain claim read as misspelled in its turn: no mirror of a third wording.
mirror_fakes.wipe(db)
fakes.reset()
del charges[:]
fakes.meant = {TYPO: SAUNAS, NAMED[SAUNAS]: "Sauna bathing detoxes your body"}
r = mirror_fakes.post(client, TYPO)
d = r.get_json()
t("spelling_entry_M2: when the plain claim is respelled in its turn the mirror is given up: the claim is checked "
  "as it is today (as meant, with the note), with one charge",
  r.status_code == 200 and fakes.weighed == [SAUNAS] and d["claim"] == SAUNAS and d["typed"] == TYPO
  and d["typed_reason"] == "spelling" and len(charges) == 1, (fakes.weighed, d.get("claim"), d.get("typed"), charges))
# A misspelling elsewhere in a wording the gate passes: the plain claim's own
# spelling is fixed for the check, and the page stays on the words typed.
SLIP = "Saunas do not detx your body"
mirror_fakes.wipe(db)
fakes.reset()
del charges[:]
fakes.meant = {mirror.plain_of(SLIP): NAMED[SAUNAS]}
fakes.studies = STRONG
sent = events(SLIP)
d = sent[-1]["result"]
t("a misspelling in a gated wording: the plain claim is checked as meant, once, and the page stays on the words "
  "typed with no note", mirror.plain_of(SLIP) == "Saunas detx your body" and fakes.weighed == [NAMED[SAUNAS]]
  and d["claim"] == SLIP and d["typed"] is None and d["label"] == "Likely true"
  and [e["claim"] for e in sent if e["stage"] == "query"] == [None],
  (mirror.plain_of(SLIP), fakes.weighed, d.get("claim"), d.get("typed"), d.get("label")))
t("a misspelling in a gated wording: the saved rows are the plain claim as meant and the claim as typed",
  [(x["claim_text"], x["verdict"]) for x in rows()] == [(NAMED[SAUNAS], "false"), (SLIP, "true")],
  [(x["claim_text"], x["verdict"]) for x in rows()])
fakes.reset()
fakes.meant = {mirror.plain_of(SLIP): SAUNAS}
mirror_fakes.wipe(db)
del charges[:]
r = mirror_fakes.post(client, SLIP)
t("swap guard: a plain claim the spelling step turns into a 'not' wording is not mirrored: the claim is checked as "
  "typed, with one charge", r.status_code == 200 and fakes.weighed == [SLIP] and len(charges) == 1
  and r.get_json()["claim"] == SLIP, (fakes.weighed, charges, r.get_json().get("claim")))
mirror_fakes.wipe(db)
fakes.reset()

# ---- the public lists: a plain claim's row saved by the mirror ----
# The plain claim's answer is saved without anyone typing it. It may show in a
# public list only where the same row would show had a reader typed the plain
# claim, and it is never counted as a check (trending).
from urllib.parse import unquote  # noqa: E402

VOUCH = copy.deepcopy(STRONG)
VOUCH[0]["title"] = "Smoking is bad or is not bad for you: a randomised trial"


def public_lists(first):
    site = client.get("/sitemap.xml").get_data(as_text=True)
    offered = client.get("/api/suggest", query_string={"q": first}).get_json().get("suggestions", [])
    return {"latest": sorted(x["claim_text"] for x in appmod._latest(12)),
            "trending": sorted(x["claim"] for x in client.get("/api/trending").get_json()),
            "sitemap": sorted(unquote(x).replace("+", " ") for x in re.findall(r"\?q=([^<&]+)", site)),
            "llms": sorted(x for x in client.get("/llms.txt").get_data(as_text=True).splitlines() if "/?q=" in x),
            "suggest": sorted(x.get("claim") or x.get("claim_text") for x in offered)}


def lists_after(claims, first, mirror_on=True):
    mirror_fakes.wipe(db)
    fakes.reset()
    fakes.studies = VOUCH
    _real_plain = mirror.plain_of
    if not mirror_on:
        mirror.plain_of = lambda claim: None
    try:
        for c in claims:
            assert mirror_fakes.post(client, c).status_code == 200
    finally:
        mirror.plain_of = _real_plain
    return public_lists(first)


for typed_claim, first in ((SMOKING, "Smoking"), (VINEGAR, "Apple cider")):
    plain = mirror.plain_of(typed_claim)
    mirrored = lists_after([typed_claim, typed_claim], first)
    typed_both = lists_after([plain, plain, typed_claim, typed_claim], first, mirror_on=False)
    typed_plain = lists_after([plain, plain], first, mirror_on=False)
    t(f"lists: {typed_claim!r}: the latest checks, the sitemap, llms.txt and type-ahead after a mirrored check are "
      "the ones after both claims were typed and checked on their own",
      all(mirrored[k] == typed_both[k] for k in ("latest", "sitemap", "llms", "suggest")), (mirrored, typed_both))
    t(f"lists: {typed_claim!r}: the plain claim shows after a mirrored check only where it shows when it is typed",
      all(any(plain in x for x in typed_plain[k]) or not any(plain in x for x in mirrored[k]) for k in mirrored)
      and any(any(plain in x for x in mirrored[k]) for k in mirrored), (mirrored, typed_plain))
    t(f"lists: {typed_claim!r}: the plain claim is never counted as a check: it is not in trending, where the typed "
      "plain claim is", plain not in mirrored["trending"] and plain in typed_plain["trending"]
      and mirrored["trending"] == [x for x in typed_both["trending"] if x != plain],
      (mirrored["trending"], typed_plain["trending"], typed_both["trending"]))
mirror_fakes.wipe(db)
fakes.reset()

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
