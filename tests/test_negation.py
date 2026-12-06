"""
Which way a claim points (negation.py), and every code step that writes or
chooses words from the claim's own words, on claims that say no. No network,
no key. Run:

    .venv/bin/python tests/test_negation.py
"""
import logging
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
for k in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "MISTRAL_API_KEY", "LLM_PROVIDER", "TURSO_DATABASE_URL",
          "TURSO_AUTH_TOKEN", "CHECKED_LIBRARY"):
    os.environ.pop(k, None)
os.environ["TURSO_DATABASE_URL"] = ""
os.environ["TURSO_AUTH_TOKEN"] = ""
logging.disable(logging.CRITICAL)
_tmp = tempfile.mkdtemp(prefix="negation-")
os.environ["DB_PATH"] = os.path.join(_tmp, "t.db")
os.environ["VERDICT_CACHE_HOURS"] = "0"
for k in ("RATE_LIMIT_GLOBAL_PER_MINUTE", "RATE_LIMIT_PER_USER", "RATE_LIMIT_GLOBAL_PER_DAY"):
    os.environ[k] = "100000"

import dotenv  # noqa: E402
dotenv.load_dotenv = lambda *a, **k: None

import negation  # noqa: E402
from negation import NEGATED, PLAIN, UNCLEAR  # noqa: E402

results = []


def t(label, cond, extra=""):
    results.append(bool(cond))
    print(f"{'PASS' if cond else 'FAIL'} {label} {extra if not cond else ''}")


# ---- the detector -------------------------------------------------------------
DIRECTIONS = [
    # plain
    ("Saunas detox your body", PLAIN),
    ("Garlic and honey fight the flu", PLAIN),
    ("Stop taking statins", PLAIN),
    ("Seed oils are unsafe", PLAIN),
    # questions only ask: they point the way their words do
    ("Do saunas detox your body?", PLAIN),
    ("Is it true that saunas detox your body?", PLAIN),
    ("Saunas detox your body or not", PLAIN),
    ("True or false: saunas detox your body", PLAIN),
    # the reported wordings and every cue in the brief
    ("Saunas do not detox your body", NEGATED),
    ("Garlic and honey do not fight the flu", NEGATED),
    ("Saunas don't detox you", NEGATED),
    ("Saunas don’t detox you", NEGATED),
    ("Saunas dont detox you", NEGATED),
    ("Saunas never detox your body", NEGATED),
    ("Vitamin C cannot cure colds", NEGATED),
    ("Ozempic won't cure alcoholism", NEGATED),
    ("Mouth taping doesn't improve sleep", NEGATED),
    ("Vaccines do not cause autism", NEGATED),
    ("It's a myth that saunas detox you", NEGATED),
    ("Saunas detoxing you is a myth", NEGATED),
    ("The idea that vaccines cause autism is a myth", NEGATED),
    ("It is false that saunas detox your body", NEGATED),
    ("It's not true that saunas detox you", NEGATED),
    ("Saunas fail to detox your body", NEGATED),
    ("Vaccines fail to cause autism", NEGATED),
    ("There is no evidence that saunas detox your body", NEGATED),
    ("No evidence that saunas detox you", NEGATED),
    ("Vitamin D has no effect on depression", NEGATED),
    ("Organic food is no healthier than regular food", NEGATED),
    ("Acupuncture is useless for back pain", NEGATED),
    ("You should not stop taking statins", NEGATED),
    ("Never stop your blood pressure medicine", NEGATED),
    # double negatives and negated questions: unclear
    ("It is not true that saunas don't detox you", UNCLEAR),
    ("Saunas do not fail to detox you", UNCLEAR),
    ("Don't saunas detox your body?", UNCLEAR),
    ("Is it a myth that saunas detox you?", UNCLEAR),
    # traps: a "not" or "no" that is not a denial of the claim
    ("Not eating breakfast causes weight gain", PLAIN),
    ("Non-stick pans cause cancer", PLAIN),
    ("People who don't sleep gain weight", PLAIN),
    ("Coffee is not only safe but also healthy", PLAIN),
    ("Drink no more than 400mg of caffeine a day", PLAIN),
    # a subject that is itself a "no": code cannot say which plain claim it denies
    ("No amount of alcohol is safe in pregnancy", UNCLEAR),
    ("Nothing cures a cold faster than rest", UNCLEAR),
    ("Not all fats are bad", UNCLEAR),
    # half denials
    ("Cracking knuckles rarely causes arthritis", UNCLEAR),
    # nothing to read
    ("", UNCLEAR),
    ("   ?", UNCLEAR),
]
for claim, want in DIRECTIONS:
    got = negation.claim_direction(claim)
    t(f"direction: {claim!r} is {want}", got == want, f"got {got}")

t("is_plain and is_negated follow claim_direction",
  negation.is_plain("Saunas detox your body") and not negation.is_plain("Saunas do not detox your body")
  and negation.is_negated("Saunas do not detox your body") and not negation.is_negated("Nothing cures a cold faster than rest")
  and not negation.is_plain("Nothing cures a cold faster than rest"))
t("None and non-strings do not crash", negation.claim_direction(None) == UNCLEAR and negation.claim_direction(12) == PLAIN)

# ---- the agreement check ------------------------------------------------------
AGREE = [
    # (label, claim, shown answer, expected)
    ("true", "Saunas detox your body", "Saunas do detox your body.", "agrees"),
    ("false", "Saunas detox your body", "Saunas do not detox your body.", "agrees"),
    ("false", "Saunas detox your body", "Saunas do detox your body.", "contradicts"),
    ("true", "Saunas detox your body", "Saunas do not detox your body.", "contradicts"),
    # on a claim that says no, yes and no swap places
    ("false", "Saunas do not detox your body", "Saunas do detox your body.", "agrees"),
    ("true", "Saunas do not detox your body", "Saunas do not detox your body.", "agrees"),
    ("false", "Mouth taping does not help you sleep", "Mouth taping does not help you sleep.", "contradicts"),
    # a hedge agrees with every label
    ("false", "Saunas detox your body", "Saunas may help some people relax.", "agrees"),
    # saying less than the label is weaker, never a contradiction
    ("false", "Saunas detox your body", "No studies have tested whether saunas detox your body.", "weaker"),
    ("insufficient", "Saunas detox your body", "No studies have tested whether saunas detox your body.", "agrees"),
    # a plain yes or no under a hedged label is surer than the label
    ("insufficient", "Saunas detox your body", "Saunas do detox your body.", "surer"),
    ("complicated", "Saunas detox your body", "Saunas do not detox your body.", "surer"),
    # code cannot tell which way an unclear claim points, so it cannot say
    ("false", "Nothing cures a cold faster than rest", "Something cures a cold faster than rest.", "unknown"),
    # nothing to read
    ("false", "Saunas detox your body", "", "unknown"),
    ("maybe", "Saunas detox your body", "Saunas do detox your body.", "unknown"),
]
for label, claim, text, want in AGREE:
    got = negation.agreement(label, claim, text)
    t(f"agreement: {label} on {claim!r} with {text!r} is {want}", got == want, f"got {got}")
t("contradicts() is agreement == contradicts",
  negation.contradicts("false", "Saunas detox your body", "Saunas do detox your body.")
  and not negation.contradicts("false", "Saunas do not detox your body", "Saunas do detox your body."))

# reads_opposite: the double negative the owner saw, reported only
t("reads_opposite: the reported sauna answer", negation.reads_opposite(
    "false", "Saunas do not detox your body", "Studies show saunas do help remove some toxins from your body."))
t("reads_opposite: the reported garlic answer", negation.reads_opposite(
    "false", "Garlic and honey do not fight the flu",
    "Garlic and honey do fight the flu and cold symptoms, contrary to the claim."))
t("reads_opposite: not on the plain claim, not on other labels, not on a no", not any([
    negation.reads_opposite("false", "Saunas detox your body", "Saunas do detox your body."),
    negation.reads_opposite("true", "Saunas do not detox your body", "Saunas do detox your body."),
    negation.reads_opposite("false", "Saunas do not detox your body", "Saunas do not detox your body."),
    negation.reads_opposite("false", "Saunas do not detox your body", ""),
    negation.reads_opposite("false", "Saunas do not detox your body",
                            "No studies have tested whether saunas detox your body."),
    negation.reads_opposite("false", "Saunas do not detox your body", "Coffee is a popular drink."),
    negation.reads_opposite("false", "Nothing cures a cold faster than rest", "Something cures a cold faster than rest."),
]))

# ---- fixed-answer rows (safety_lines.fixed_answer) -----------------------------
import safety_lines  # noqa: E402

LABELS = ("true", "false", "complicated", "insufficient")
t("fixed_words_fit: a side label needs a plain claim; an open label fits any wording",
  negation.fixed_words_fit("false", "Saunas detox your body") and not negation.fixed_words_fit("false", "Saunas do not detox your body")
  and not negation.fixed_words_fit("true", "Nothing cures a cold faster than rest")
  and negation.fixed_words_fit("complicated", "Saunas do not detox your body")
  and negation.fixed_words_fit("insufficient", "Nothing cures a cold faster than rest"))


def old_fixed(claim, verdict, tldr, still_open=""):
    """fixed_answer as it was before the direction gate."""
    return safety_lines._condition_answer(claim, verdict, tldr, still_open) or safety_lines.topic_answer(claim, verdict)


TAPE_TLDR = "Mouth taping may help people with sleep apnea breathe better."
ROW_CLAIMS = {
    "mouth-taping": (["Mouth taping helps you sleep", "Does mouth taping help sleep?", "Mouth taping improves sleep"],
                     ["Mouth taping does not help you sleep", "Mouth taping doesn't improve sleep",
                      "It's a myth that mouth taping helps sleep", "Mouth taping never helps sleep",
                      "Mouth taping fails to help sleep", "There is no evidence that mouth taping helps sleep",
                      "Mouth taping can't help you sleep"]),
    "sauna-detox": (["Saunas detox your body", "Do saunas detox your body?", "Saunas flush out toxins"],
                    ["Saunas do not detox your body", "Saunas don't flush out toxins", "It's a myth that saunas detox you",
                     "Saunas fail to detox your body", "Saunas never detox your body"]),
    "ozempic-alcohol": (["Ozempic cures alcoholism", "Does Ozempic cure alcoholism?"],
                        ["Ozempic does not cure alcoholism", "Ozempic can't cure alcoholism", "Ozempic fails to cure alcoholism"]),
    "garlic-honey-flu": (["Garlic and honey fight the flu", "Do garlic and honey fight the flu?"],
                         ["Garlic and honey do not fight the flu", "Garlic and honey don't fight colds",
                          "It's a myth that garlic and honey fight the flu"]),
}
for row_id, (plains, negs) in ROW_CLAIMS.items():
    for claim in plains:
        for label in LABELS:
            before, now = old_fixed(claim, label, TAPE_TLDR), safety_lines.fixed_answer(claim, label, TAPE_TLDR)
            t(f"row {row_id}: plain {claim!r} under {label} is exactly as before", before == now, (before, now))
        t(f"row {row_id}: plain {claim!r} fires the row at all", any(
            (old_fixed(claim, label, TAPE_TLDR) or {}).get("id") == row_id for label in LABELS))
    for claim in negs:
        for label in ("true", "false"):
            got = safety_lines.fixed_answer(claim, label, TAPE_TLDR)
            t(f"row {row_id}: negated {claim!r} under {label} gets no fixed words", got is None, got)
        for label in ("complicated", "insufficient"):
            got = safety_lines.fixed_answer(claim, label, TAPE_TLDR)
            t(f"row {row_id}: negated {claim!r} under {label} gets only open words, or none",
              got is None or got == old_fixed(claim, label, TAPE_TLDR), got)
# the reported case, plainly: the false words never sit beside "Likely false" on a claim that says no
t("row mouth-taping: 'Mouth taping does not help you sleep' no longer shows 'Studies have not shown a clear benefit'",
  old_fixed("Mouth taping does not help you sleep", "false", TAPE_TLDR) is not None
  and safety_lines.fixed_answer("Mouth taping does not help you sleep", "false", TAPE_TLDR) is None)

# ---- a claim that denies a harm (evidence.denies_harm) ---------------------------
import evidence  # noqa: E402

for claim in ("Vaccines fail to cause autism", "Vaccines failed to cause autism in any trial",
              "The MMR vaccine fails to cause autism"):
    t(f"denies_harm: {claim!r} denies the harm", evidence.denies_harm(claim))
for claim in ("Vaccines cause autism", "Vaccines don't work", "Vaccines fail to protect children",
              "Sunscreen fails to prevent skin cancer", "Do vaccines cause autism?"):
    t(f"denies_harm: {claim!r} does not deny a harm (as before)", not evidence.denies_harm(claim))

# ---- the firm "False" and the settled still open line (app) ---------------------
os.environ.setdefault("GEMINI_API_KEY", "fake-key-for-tests")
import app as appmod  # noqa: E402

STUDY = {"pmid": "N1", "title": "A cohort study of vaccination and autism", "journal": "J", "year": "2019",
         "authors": ["A B"], "abstract": "METHODS: 600,000 children were followed. RESULTS: No higher risk.",
         "publication_types": ["Journal Article"], "url": "https://pubmed.ncbi.nlm.nih.gov/N1/"}


def page(claim, verdict, tldr="The studies do not support this.", still_open="Whether rare cases differ."):
    with appmod.app.test_request_context("/"):
        return appmod._check_response(claim, "(vaccine) AND (autism)", verdict, tldr, "Explanation (Study 1).",
                                      ["N1"], [dict(STUDY)], "http://x", still_open=still_open)


for claim in ("Vaccines cause autism", "Do vaccines cause autism?"):
    t(f"firm False: plain {claim!r} still gets it", appmod.shown_label(claim, "false") == appmod.FIRM_FALSE)
    t(f"settled still open: plain {claim!r} still gets it", page(claim, "false")["still_open"] == appmod.SETTLED_STILL_OPEN)
for claim in ("Vaccines fail to cause autism", "Nothing in vaccines causes autism", "Vaccines do not cause autism",
              "It's a myth that vaccines cause autism"):
    t(f"firm False: {claim!r} never gets it", appmod.shown_label(claim, "false") == "Likely false",
      appmod.shown_label(claim, "false"))
    t(f"settled still open: {claim!r} never gets it", page(claim, "false")["still_open"] == "Whether rare cases differ.",
      page(claim, "false")["still_open"])
# a claim against the practice in negative words is still against it, as before
for claim in ("Vaccines don't work", "Sunscreen doesn't prevent skin cancer", "You don't need sunscreen",
              "Vaccines are useless"):
    t(f"settled still open: {claim!r} still gets it", page(claim, "false")["still_open"] == appmod.SETTLED_STILL_OPEN)
# a claim for the practice, in negative words the practice reader takes as against it
t("settled still open: 'Raw milk is not healthier than pasteurized milk' never gets it",
  page("Raw milk is not healthier than pasteurized milk", "false")["still_open"] == "Whether rare cases differ.")
t("settled still open: 'Raw milk is healthier than pasteurized milk' still gets it",
  page("Raw milk is healthier than pasteurized milk", "false")["still_open"] == appmod.SETTLED_STILL_OPEN)
for claim, want in (("Vaccines don't work", "vaccines work"), ("It's a myth that saunas detox you", "saunas detox you"),
                    ("Raw milk is not healthier than pasteurized milk", "raw milk is healthier than pasteurized milk"),
                    ("Saunas detox you", None), ("Nothing cures a cold faster than rest", None),
                    ("Is it true that vaccines don't work?", None)):
    t(f"plain_form: {claim!r} gives {want!r}", negation.plain_form(claim) == want, negation.plain_form(claim))

# ---- the guidance rule (verdict.guidance_may_rate, verdict._follow_guidelines) ---
import verdict  # noqa: E402

for claim in ("Stop taking statins", "Antibiotics cure colds", "Do antibiotics cure colds?"):
    t(f"guidance_may_rate: plain {claim!r} may still be rated False by guidance alone",
      verdict.guidance_may_rate(claim, "false"))
for claim in ("You should not stop taking statins", "Never stop your blood pressure medicine",
              "Antibiotics do not cure colds", "Insulin cannot cure diabetes", "Don't stop taking antibiotics early?"):
    t(f"guidance_may_rate: {claim!r} is not rated False by guidance alone", not verdict.guidance_may_rate(claim, "false"))
t("guidance_may_rate: the pregnancy and child exception is unchanged",
  verdict.guidance_may_rate("Alcohol is not safe in pregnancy", "true")
  and verdict.guidance_may_rate("No amount of alcohol is safe in pregnancy", "true")
  and not verdict.guidance_may_rate("Melatonin is safe for children", "true"))

_real_view = verdict.guideline_view


def guided(claim, verdict_value, view, cited=True):
    """_follow_guidelines with a faked guidance answer."""
    verdict.guideline_view = lambda c: dict(view, bodies=["WHO"])
    try:
        result = {"verdict": verdict_value, "tldr": "The engine's own answer.", "explanation": "Explained (Study 1).",
                  "cited_studies": ["N1"] if cited else [], "still_open": "Whether larger trials agree."}
        return verdict._follow_guidelines(result, [dict(STUDY)], claim)
    finally:
        verdict.guideline_view = _real_view


ENGINE = "The engine's own answer."
# a misread: the guidance answered the plain claim, its sentence says no, and its position "rejects"
for claim, says in (("Vitamin C does not cure colds", "vitamin C is no cure for colds."),
                    ("Vitamin C does not cure colds", "no vitamin cures the common cold."),
                    ("Vitamin C does not cure colds", "vitamin C may shorten colds a little but does not cure them."),
                    ("Garlic and honey do not fight the flu", "garlic and honey do not prevent or treat the flu."),
                    ("Garlic and honey do not fight the flu", "there is no proof garlic or honey fights the flu.")):
    for start in ("complicated", "true"):
        out = guided(claim, start, {"verdict": "false", "says": says})
        t(f"guidance: a misread 'rejects' on {claim!r} ({says!r}) does not move {start}",
          out["verdict"] == start and out["tldr"] == ENGINE, (out["verdict"], out["tldr"]))
# guidance that plainly points the claim's way still moves the stamp
out = guided("Garlic and honey do not fight the flu", "complicated",
             {"verdict": "true", "says": "garlic and honey do not prevent or treat the flu."})
t("guidance: a 'supports' that denies, on a claim that denies, moves the stamp to true",
  out["verdict"] == "true" and out["tldr"].startswith(verdict.GUIDELINE_LEAD), (out["verdict"], out["tldr"]))
out = guided("Antibiotics do not cure colds", "complicated",
             {"verdict": "false", "says": "antibiotics cure colds caused by bacteria."})
t("guidance: a 'rejects' with no denial in it, on a claim that denies, moves the stamp to false",
  out["verdict"] == "false", (out["verdict"], out["tldr"]))
# an unclear claim: guidance never moves the stamp
out = guided("Nothing cures a cold faster than rest", "complicated",
             {"verdict": "true", "says": "rest and fluids are the main care for a cold."})
t("guidance: on a claim code cannot read, the stamp and the answer stay", out["verdict"] == "complicated"
  and out["tldr"] == ENGINE, out)
# the plain claim behaves exactly as before
for claim, start, view, want in (
        ("Vitamin C cures colds", "complicated", {"verdict": "false", "says": "vitamin C does not cure colds."}, "false"),
        ("Garlic and honey fight the flu", "true", {"verdict": "false", "says": "garlic and honey do not prevent or treat the flu."}, "false"),
        ("Vitamin C cures colds", "complicated", {"verdict": "false", "says": "vitamin C cures colds."}, "complicated")):
    out = guided(claim, start, view)
    t(f"guidance: plain {claim!r} with {view['says']!r} is {want}, as before", out["verdict"] == want, out)

# ---- the stopping read (breakdown._stopping_guidance) ----------------------------
import breakdown  # noqa: E402

CAUTIONS = ("Talk to your doctor before stopping statins.", "Keep taking your statin.")
for claim in ("You should not stop taking statins", "Never stop your blood pressure medicine",
              "Do not skip insulin doses", "Don't ever stop your statins"):
    for text in CAUTIONS:
        t(f"stopping: a caution is not read as a no to {claim!r} ({text!r})",
          breakdown._stopping_guidance(text, claim) is None and breakdown.stance(text, claim) != "no"
          and not breakdown._keeps_treatment(text, claim), breakdown.stance(text, claim))
for claim in ("Stop taking statins", "You don't need to take statins", "You can stop antibiotics early"):
    for text in CAUTIONS:
        t(f"stopping: a caution is still a no to {claim!r} ({text!r}), as before",
          breakdown._stopping_guidance(text, claim) == "no" and breakdown.stance(text, claim) == "no")
    t(f"stopping: 'can be stopped safely' is still a yes to {claim!r}",
      breakdown.stance("Statins can usually be stopped safely.", claim) == "yes")

if __name__ == "__main__":
    passed, total = sum(results), len(results)
    print(f"\n{passed}/{total} passed")
    sys.exit(0 if passed == total else 1)
