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
t("gate_table_49: 39 of the 49 are mirrored and 10 refused",
  sum(1 for r in GATE if r["plain"]) == 39 and sum(1 for r in GATE if not r["plain"]) == 10)
for claim, plain in NAMED.items():
    t(f"gate_table_49: named claim {claim!r} gives {plain!r}", mirror.plain_of(claim) == plain, mirror.plain_of(claim))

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
    ("Coffee isn't a diuretic", "Coffee is a diuretic"),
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
    ("Coffee does not dehydrate you at all", "10 "),                    # a word that only stands beside a denial
    ("Vitamin C doesn't do anything for colds", "10 "),
    ("Zinc would not shorten a cold", "10 "),                           # a denial outside the table
    ("Coffee does not", "10 "),                                         # nothing follows
    ("Sugar does not go to your hips", "10 "),                          # the inflection made another word
    ("Coffee does not dehydrate you " + "x" * 500, "10 "),              # too long
    ("", "10 "), (None, "10 "),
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
MUST_REFUSE = ["You should not stop taking statins", "Stopping statins is not dangerous", "Vaccines do not work",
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

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
