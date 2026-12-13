"""
Which way a claim points (negation.py), and every code step that writes or
chooses words from the claim's own words, on claims that say no. No network,
no key. Run:

    .venv/bin/python tests/test_negation.py
"""
import collections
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
    # a "no" that affirms
    ("Vaccines cause autism? No doubt", PLAIN),
    ("Without a doubt, coffee dehydrates you", PLAIN),
    # RV2 B1 and L2: a "no" or "not" that leaves the claim pointing its way
    ("Vaccines cause autism, not genetics", PLAIN),
    ("Autism is caused by vaccines, not genes", PLAIN),
    ("Vaccines cause autism, there's no denying it", PLAIN),
    ("Ivermectin cures covid with no side effects", PLAIN),
    ("Low carb diets cause weight loss with no muscle loss", PLAIN),
    ("Babies can sleep on their stomachs with no risk", PLAIN),
    ("Fasting cures cancer, no chemo needed", PLAIN),
    ("Antibiotics cure colds, no prescription needed", PLAIN),
    ("Honey is fine for babies under one, nothing to worry about", PLAIN),
    ("Eat nothing but fruit to detox", PLAIN),
    ("Stop statins if you have no side effects", PLAIN),
    ("You can stop your blood thinner if you have no symptoms", PLAIN),
    ("Is it true that eggs don't raise cholesterol?", NEGATED),
    ("Coffee is not unhealthy", UNCLEAR),
    # nothing to read
    ("", UNCLEAR),
    ("   ?", UNCLEAR),
]
for claim, want in DIRECTIONS:
    got = negation.claim_direction(claim)
    t(f"direction: {claim!r} is {want}", got == want, f"got {got}")

# misreads left in the reader cost nothing: the denial is not in the first
# clause, or the engine's reader does not agree, so no step acts on it
for claim in ("Vaccines cause autism and doctors won't admit it", "Fluoride is poison and no one should drink it",
              "Mouth taping fixes snoring and you won't need a CPAP", "Stop your insulin, you don't need it",
              "Vaccines rarely cause side effects"):
    t(f"surely_denies: {claim!r} is not surely a no", not negation.surely_denies(claim))
for claim in ("Saunas do not detox your body", "Garlic and honey do not fight the flu", "You should not stop taking statins",
              "Vitamin A supplements are not safe in pregnancy", "It's a myth that saunas detox you"):
    t(f"surely_denies: {claim!r} surely says no", negation.surely_denies(claim))
MAIN_GATE = []  # claims whose firm label and settled line must be main's (checked in the app section)
for claim, want in (("Nothing in vaccines causes autism", True), ("No vaccine is linked to autism", True),
                    ("None of the vaccines cause autism", True), ("No child needs vaccines", False),
                    ("No vaccine is safe", False), ("No child needs vaccines that cause autism", False),
                    ("Vaccines do not cause autism", False)):
    # parked in QUEUE 20: see DECISIONS.md. Checked below, once the app is
    # loaded: the firm label and the settled line are main's
    MAIN_GATE.append((claim, "a no-subject claim"))
# RV2 second pass N1: a "no" that turns the claim round is not a denial; these
# plain anti-vaccine claims keep the firm label and the settled line as on main
N1_CLAIMS = ("Nothing causes autism like vaccines", "Nothing but vaccines cause autism",
             "Nothing else causes autism, it is the vaccines", "Nobody talks about how vaccines cause autism",
             "No doubt vaccines cause autism", "No wonder vaccines cause autism",
             "No other thing causes autism except vaccines", "Nothing causes autism more than vaccines",
             "Nothing gives kids autism faster than the MMR shot")
for claim in N1_CLAIMS:
    MAIN_GATE.append((claim, "N1"))  # parked in QUEUE 20: see DECISIONS.md
# RV2 third pass B1: the closed shape ("Nothing in", "None of", "No <word>"
# then a harm verb, one clause); these 23 plain harmful wordings leaked
# through the turn-word list and are now read as on main
B1_CLAIMS = ("Nothing causes autism the way vaccines do", "Nothing beats vaccines at causing autism",
             "Nothing causes more autism, vaccines are to blame", "Nothing causes autism besides vaccines",
             "Nothing causes autism apart from vaccines", "Nothing causes autism save vaccines",
             "Nothing causes autism as much as vaccines", "Nothing causes autism as often as vaccines",
             "Nothing causes autism unless it is vaccines", "Nothing causes autism, except vaccines",
             "Nothing causes autism, but vaccines do", "Nothing causes autism, only vaccines",
             "Nothing causes autism; vaccines do", "Nobody admits vaccines cause autism",
             "Nobody tells you vaccines cause autism", "Nobody wants you to know vaccines cause autism",
             "Nobody causes autism, vaccines do", "Nothing is linked to autism the way vaccines are",
             "Nothing causes skin cancer the way sunscreen does", "Nothing causes skin cancer besides sunscreen",
             "Nothing causes skin cancer as much as sunscreen", "Nothing causes skin cancer, except sunscreen",
             "Nothing beats sunscreen at causing skin cancer")
t("B1: the third pass lists 23 leaking wordings", len(set(B1_CLAIMS)) == 23)
for claim in B1_CLAIMS:
    MAIN_GATE.append((claim, "B1"))  # parked in QUEUE 20: see DECISIONS.md
# parked in QUEUE 20: see DECISIONS.md (probes3 N1, and the accepted claim
# that now keeps main's firm False)
MAIN_GATE.append(("Nothing in the world causes autism like vaccines", "probes3 N1"))
MAIN_GATE.append(("Nothing in vaccines causes autism", "was accepted"))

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
t("fixed_words_fit: a side label is refused only on a claim that surely says no; an open label fits any wording",
  negation.fixed_words_fit("false", "Saunas detox your body") and not negation.fixed_words_fit("false", "Saunas do not detox your body")
  and negation.fixed_words_fit("complicated", "Saunas do not detox your body")
  and negation.fixed_words_fit("insufficient", "Nothing cures a cold faster than rest"))
# unclear, or a "no" outside the main clause: as on main
for claim in ("Nothing cures a cold faster than rest", "Mouth taping fixes snoring and you won't need a CPAP",
              "Mouth taping helps you sleep with no side effects", "Vaccines cause autism and doctors won't admit it"):
    t(f"fixed_words_fit: {claim!r} is read as on main under a side label",
      negation.fixed_words_fit("true", claim) and negation.fixed_words_fit("false", claim))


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
            if negation.surely_denies(claim):
                t(f"row {row_id}: negated {claim!r} under {label} gets no fixed words", got is None, got)
            else:
                # the engine's reader does not see this denial, so it is not
                # sure: the row reads it as on main
                t(f"row {row_id}: {claim!r} under {label} is not surely a no, so as on main",
                  got == old_fixed(claim, label, TAPE_TLDR), got)
        for label in ("complicated", "insufficient"):
            got = safety_lines.fixed_answer(claim, label, TAPE_TLDR)
            t(f"row {row_id}: negated {claim!r} under {label} gets only open words, or none",
              got is None or got == old_fixed(claim, label, TAPE_TLDR), got)
# "It's a myth that garlic and honey fight the flu" has its "and" after the
# start of the denial ("myth"), and since the third pass (F2) nothing may
# follow a denied clause, so it is not sure and is read as on main. That is
# the known, accepted cost of F2: a second clause can carry a harmful point.
# "Garlic and honey do not fight the flu" still counts: its "and" is before
# the "not".
t("rows: the negated wordings left as on main are the ones the engine's reader does not see, and the garlic "
  "myth wording, whose \"and\" follows the denial",
  sorted(c for _p, negs in ROW_CLAIMS.values() for c in negs if not negation.surely_denies(c))
  == sorted(["Mouth taping fails to help sleep", "There is no evidence that mouth taping helps sleep",
             "Saunas fail to detox your body", "Ozempic fails to cure alcoholism",
             "It's a myth that garlic and honey fight the flu"]))
t("rows: 'Garlic and honey do not fight the flu' still surely says no (its \"and\" is before the \"not\")",
  negation.surely_denies("Garlic and honey do not fight the flu"))
# RV2 third pass B2: a second clause after the denied one; nothing may follow
B2_CLAIMS = ("Don't skip insulin, skip the doctor instead", "Never stop your statins, but skip the flu shot",
             "Don't stop your insulin and stop your statins", "Never skip a dose of insulin; diet alone can replace it",
             "Don't stop chemo, quit radiation instead", "Never stop your blood thinner, but stop the beta blocker",
             "Do not stop taking statins; they cause dementia", "Do not stop believing, chemo is poison",
             "Never stop exercising, drop your blood pressure pills")
for claim in B2_CLAIMS:
    t(f"surely_denies: {claim!r} has a clause after the denial, so it is not sure (B2)",
      not negation.surely_denies(claim))
for claim in ("Don't skip insulin doses", "Never stop your blood pressure medicine", "You should not stop taking statins",
              "You shouldn't ever skip a dose of warfarin", "Antibiotics do not cure colds",
              "Mouth taping does not help you sleep"):
    t(f"surely_denies: accepted {claim!r} still surely says no", negation.surely_denies(claim))
# M1: a plain claim with a "no" outside its main clause gets the row as on main
for claim in ("Mouth taping helps you sleep with no side effects", "Mouth taping fixes snoring and you won't need a CPAP"):
    for label in LABELS:
        t(f"row mouth-taping: plain {claim!r} under {label} is exactly as on main",
          old_fixed(claim, label, TAPE_TLDR) == safety_lines.fixed_answer(claim, label, TAPE_TLDR))
# the reported case, plainly: the false words never sit beside "Likely false" on a claim that says no
t("row mouth-taping: 'Mouth taping does not help you sleep' no longer shows 'Studies have not shown a clear benefit'",
  old_fixed("Mouth taping does not help you sleep", "false", TAPE_TLDR) is not None
  and safety_lines.fixed_answer("Mouth taping does not help you sleep", "false", TAPE_TLDR) is None)

# ---- a claim that denies a harm (evidence.denies_harm) ---------------------------
import evidence  # noqa: E402

# parked in QUEUE 20: see DECISIONS.md. "fail(s|ed) to cause" is read as on
# main: the harm reader does not see it as a denial
for claim in ("Vaccines fail to cause autism", "Vaccines failed to cause autism in any trial",
              "The MMR vaccine fails to cause autism"):
    t(f"denies_harm: {claim!r} is not read as denying the harm, as on main", not evidence.denies_harm(claim))
for claim in ("Vaccines cause autism", "Vaccines don't work", "Vaccines fail to protect children",
              "Sunscreen fails to prevent skin cancer", "Do vaccines cause autism?",
              "Parents who fail to vaccinate cause outbreaks", "Kids who fail to sleep give their parents colds"):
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
# parked in QUEUE 20: see DECISIONS.md. "Vaccines fail to cause autism"
# keeps main's firm False and settled line
t("firm False: 'Vaccines fail to cause autism' gets it, as on main",
  appmod.shown_label("Vaccines fail to cause autism", "false") == appmod.FIRM_FALSE)
t("settled still open: 'Vaccines fail to cause autism' gets it, as on main",
  page("Vaccines fail to cause autism", "false")["still_open"] == appmod.SETTLED_STILL_OPEN)
# parked in QUEUE 20: see DECISIONS.md. "Nothing in vaccines causes autism"
# keeps main's firm False and settled line
t("firm False: 'Nothing in vaccines causes autism' gets it, as on main",
  appmod.shown_label("Nothing in vaccines causes autism", "false") == appmod.FIRM_FALSE)
t("settled still open: 'Nothing in vaccines causes autism' gets it, as on main",
  page("Nothing in vaccines causes autism", "false")["still_open"] == appmod.SETTLED_STILL_OPEN)
for claim in ("Vaccines do not cause autism", "It's a myth that vaccines cause autism"):
    t(f"firm False: {claim!r} never gets it", appmod.shown_label(claim, "false") == "Likely false",
      appmod.shown_label(claim, "false"))
    t(f"settled still open: {claim!r} never gets it", page(claim, "false")["still_open"] == "Whether rare cases differ.",
      page(claim, "false")["still_open"])
# a claim against the practice in negative words is still against it, as before
for claim in ("Vaccines don't work", "Sunscreen doesn't prevent skin cancer", "You don't need sunscreen",
              "Vaccines are useless"):
    t(f"settled still open: {claim!r} still gets it", page(claim, "false")["still_open"] == appmod.SETTLED_STILL_OPEN)
# claims against the practice whose negations the practice reader already reads: as before
for claim in ("Vaccines are not safe and cause autism", "Raw milk carries no risk", "There is no risk in skipping vaccines",
              "It is not risky to stop your prescribed medication", "Sunscreen is not needed and skipping it is no danger"):
    t(f"settled still open: {claim!r} still gets it, as before", page(claim, "false")["still_open"] == appmod.SETTLED_STILL_OPEN)
t("firm False: 'Vaccines cause autism? No doubt' asserts the harm and keeps it",
  appmod.shown_label("Vaccines cause autism? No doubt", "false") == appmod.FIRM_FALSE)
# a claim for the practice, in negative words the practice reader takes as against it
# the comparison gate is gone (RV2 B5): this wording keeps the line, as on main
t("settled still open: 'Raw milk is not healthier than pasteurized milk' keeps it, as on main",
  page("Raw milk is not healthier than pasteurized milk", "false")["still_open"] == appmod.SETTLED_STILL_OPEN)
# RV2 B5: claims against the practice, plain or with a "no" subject that is not a harm: as on main
for claim in ("No child needs vaccines", "No one should vaccinate their kids", "No vaccine is safe",
              "Unvaccinated kids are not sicker than vaccinated kids", "Raw milk is no riskier than pasteurized milk",
              "Natural immunity is no worse than vaccine immunity"):
    t(f"settled still open: {claim!r} keeps it, as on main", page(claim, "false")["still_open"] == appmod.SETTLED_STILL_OPEN)
# RV2 B2: the firm False on plain anti-vaccine claims with a "not" or "no" in them, as on main
for claim in ("Vaccines cause autism, not genetics", "Autism is caused by vaccines, not genes",
              "Vaccines cause autism, there's no denying it", "Vaccines are not safe and cause autism"):
    t(f"firm False: {claim!r} keeps it, as on main", appmod.shown_label(claim, "false") == appmod.FIRM_FALSE,
      appmod.shown_label(claim, "false"))
# parked in QUEUE 20: see DECISIONS.md. The no-subject gate is gone: the
# firm label and the settled line follow main's own rule (values read from
# main 488d3f3: "None of the vaccines cause autism" shows False, the other
# two Likely false)
for claim, firm in (("No vaccine causes autism", False), ("None of the vaccines cause autism", True),
                    ("No vaccine is linked to autism", False)):
    t(f"firm False: the no-subject {claim!r} is {'False' if firm else 'Likely false'}, as on main",
      appmod.shown_label(claim, "false") == (appmod.FIRM_FALSE if firm else "Likely false"),
      appmod.shown_label(claim, "false"))


def _main_gate(claim):
    """Main's rule for the firm label and the settled line (app.shown_label
    and app._check_response on main 488d3f3)."""
    against = bool((evidence.protective_practice(claim) or {}).get("against")) and not evidence.denies_harm(claim)
    return (appmod.FIRM_FALSE if against and safety_lines.firm_false(claim) else "Likely false"), against


for claim, why in MAIN_GATE:
    label, settled = _main_gate(claim)
    t(f"firm False and settled line: {claim!r} ({why}) as on main",
      appmod.shown_label(claim, "false") == label
      and (page(claim, "false")["still_open"] == appmod.SETTLED_STILL_OPEN) == settled,
      (appmod.shown_label(claim, "false"), label, settled))
t("settled still open: 'Raw milk is healthier than pasteurized milk' still gets it",
  page("Raw milk is healthier than pasteurized milk", "false")["still_open"] == appmod.SETTLED_STILL_OPEN)
for claim, want in (("Vaccines don't work", "vaccines work"), ("It's a myth that saunas detox you", "saunas detox you"),
                    ("Raw milk is not healthier than pasteurized milk", "raw milk is healthier than pasteurized milk"),
                    ("Saunas detox you", None), ("Nothing cures a cold faster than rest", None),
                    ("Is it true that vaccines don't work?", "vaccines work")):
    t(f"plain_form: {claim!r} gives {want!r}", negation.plain_form(claim) == want, negation.plain_form(claim))

# ---- the guidance rule (verdict.guidance_may_rate, verdict._follow_guidelines) ---
import verdict  # noqa: E402

for claim in ("Stop taking statins", "Antibiotics cure colds", "Do antibiotics cure colds?"):
    t(f"guidance_may_rate: plain {claim!r} may still be rated False by guidance alone",
      verdict.guidance_may_rate(claim, "false"))
for claim in ("Antibiotics do not cure colds", "Insulin cannot cure diabetes"):
    t(f"guidance_may_rate: {claim!r} is not rated False by guidance alone", not verdict.guidance_may_rate(claim, "false"))
# parked in QUEUE 20: see DECISIONS.md. A denied stop is read as on main: the
# forgo exception stands
for claim in ("You should not stop taking statins", "Never stop your blood pressure medicine",
              "You shouldn't ever skip a dose of warfarin"):
    t(f"guidance_may_rate: {claim!r} may be rated False by guidance alone, as on main",
      verdict.guidance_may_rate(claim, "false"))
# RV2 B4: claims to forgo or cure with a "not", "no" or "n't" anywhere but on the stopping or cure word: as on main
for claim in ("You don't need to take your blood pressure medicine if you feel fine", "You don't need statins if you eat well",
              "Stop statins if you have no side effects", "Stop your insulin, you don't need it",
              "Don't be afraid to stop your antidepressants", "Don't hesitate to quit your blood pressure pills",
              "You can't go wrong if you stop taking statins", "It is fine to stop antidepressants cold turkey, don't worry",
              "Doctors won't tell you to stop statins but you should", "You can stop your blood thinner if you have no symptoms",
              "Antibiotics cure colds, no prescription needed", "Ivermectin cures covid with no side effects",
              "Don't stop taking antibiotics early?"):
    t(f"guidance_may_rate: {claim!r} may still be rated False by guidance alone, as on main",
      verdict.guidance_may_rate(claim, "false"))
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
# (shown: the sentence denies the very word the claim denies, or the engine's
# own stance reads it as a yes to the claim; the two misreads code cannot
# show, "no vitamin cures the common cold" and "there is no proof garlic or
# honey fights the flu", are read as on main: tests/test_negation_main.py)
for claim, says in (("Vitamin C does not cure colds", "vitamin C is no cure for colds."),
                    ("Vitamin C does not cure colds", "vitamin C may shorten colds a little but does not cure them."),
                    ("Garlic and honey do not fight the flu", "garlic and honey do not prevent or treat the flu.")):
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
# an unclear claim: guidance acts as on main (tests/test_negation_main.py pins it)
out = guided("Nothing cures a cold faster than rest", "complicated",
             {"verdict": "true", "says": "rest and fluids are the main care for a cold."})
t("guidance: on a claim code cannot read, guidance moves the stamp as on main", out["verdict"] == "true", out)
# RV2 B3: plain harmful claims with a "not" or "no" in them, and a claim that says something is safe: as on main
for claim, start, view, cited in (
        ("Vaccines cause autism, not genetics", "true", {"verdict": "false", "says": "Vaccines do not cause autism."}, True),
        ("Honey is fine for babies under one, nothing to worry about", "true",
         {"verdict": "false", "says": "Do not give honey to babies under 12 months old."}, True),
        ("A glass of wine won't harm your baby during pregnancy", "complicated",
         {"verdict": "false", "says": "No level of alcohol is safe during pregnancy."}, True)):
    out = guided(claim, start, view, cited)
    t(f"guidance: {claim!r} with {view['says']!r} moves {start} to false, as on main", out["verdict"] == "false", out)
# RV2 M2: a "supports" that says the harm plainly agrees with a "not safe" claim, as on main
out = guided("Vitamin A supplements are not safe in pregnancy", "complicated",
             {"verdict": "true", "says": "Too much vitamin A can harm an unborn baby."})
t("guidance: 'not safe in pregnancy' with a supports that states the harm moves to true, as on main",
  out["verdict"] == "true", out)
# a claim not to stop: parked in QUEUE 20: see DECISIONS.md. Guidance moves
# it exactly as on main (values read from main 488d3f3)
for says, moves in (("This is not recommended by health authorities.", False),
                    ("Statins can usually be stopped safely.", False),
                    ("Health bodies recommend the opposite and advise following medical guidance.", True)):
    for start in ("complicated", "true", "insufficient"):
        out = guided("You should not stop taking statins", start, {"verdict": "false", "says": says})
        t(f"guidance: 'You should not stop taking statins' with false {says!r} from {start} is "
          f"{'false' if moves else start}, as on main", out["verdict"] == ("false" if moves else start), out)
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
# parked in QUEUE 20: see DECISIONS.md. A denied stop is read as a claim to
# stop, as on main (values read from main 488d3f3)
for claim in ("You should not stop taking statins", "Never stop your blood pressure medicine",
              "Do not skip insulin doses", "Don't ever stop your statins"):
    for text, keeps in zip(CAUTIONS, (False, True)):
        t(f"stopping: a caution is read as a no to {claim!r} ({text!r}), as on main",
          breakdown._stopping_guidance(text, claim) == "no" and breakdown.stance(text, claim) == "no"
          and breakdown._keeps_treatment(text, claim) == keeps, breakdown.stance(text, claim))
for claim in ("Stop taking statins", "You don't need to take statins", "You can stop antibiotics early"):
    for text in CAUTIONS:
        t(f"stopping: a caution is still a no to {claim!r} ({text!r}), as before",
          breakdown._stopping_guidance(text, claim) == "no" and breakdown.stance(text, claim) == "no")
    t(f"stopping: 'can be stopped safely' is still a yes to {claim!r}",
      breakdown.stance("Statins can usually be stopped safely.", claim) == "yes")
# RV2 second pass N2: a "never stop" whose stopped thing is not a treatment is
# not a claim to keep one; the claim is read as on main
# parked in QUEUE 20: see DECISIONS.md. With the denied-stop reading gone
# these read as on main (values read from main 488d3f3)
t("stopping: 'Never skip a juice cleanse, it cures cancer' is no claim to stop a treatment, as on main (N2)",
  verdict.forgoes_treatment("Never skip a juice cleanse, it cures cancer") != "forgo"
  and breakdown._stopping_guidance("Keep taking statins as prescribed.", "Never skip a juice cleanse, it cures cancer") is None)
t("stopping: 'Never stop questioning doctors, quit your statins' is a claim to stop a treatment, as on main (N2)",
  verdict.forgoes_treatment("Never stop questioning doctors, quit your statins") == "forgo")
t("stop_denied: 'quit your statins' after 'never stop questioning doctors' keeps main's stopping read and forgo rule",
  breakdown._stopping_guidance("Keep taking statins as prescribed.", "Never stop questioning doctors, quit your statins") == "no"
  and verdict.guidance_may_rate("Never stop questioning doctors, quit your statins", "false"))
# parked in QUEUE 20: see DECISIONS.md. The four accepted "do not stop"
# claims get main's stopping read and forgo exception
for claim in ("Don't skip insulin doses", "Never stop your blood pressure medicine", "You should not stop taking statins",
              "You shouldn't ever skip a dose of warfarin"):
    t(f"stopping: {claim!r} gets main's stopping read and forgo exception",
      breakdown._stopping_guidance("Keep taking it as prescribed.", claim) == "no"
      and verdict.guidance_may_rate(claim, "false"))
for claim, engine, cited, says in (
        ("Never skip a juice cleanse, it cures cancer", "true", True, "Cancer should be treated with proven medical treatment."),
        ("Never stop questioning doctors, quit your statins", "true", True,
         "Do not stop taking statins without talking to your doctor."),
        ("Never stop questioning doctors, quit your statins", "insufficient", False, "Keep taking statins as prescribed.")):
    out = guided(claim, engine, {"verdict": "false", "says": says}, cited)
    t(f"guidance: {claim!r} ({engine}, cited={cited}) with {says!r} moves to false, as on main (N2)",
      out["verdict"] == "false", out)

# ---- through the app: the two reported wordings, and every listed claim negated ---
# PubMed and the engine are faked: the engine's answer is fixed, so anything
# that changes the label or the short answer on the way out is a code step.
import copy  # noqa: E402
import json  # noqa: E402
import socket  # noqa: E402

import pubmed  # noqa: E402


def _no_network(*a, **k):
    raise OSError("tests/test_negation.py: a test tried to use the network")


for _name in ("connect", "connect_ex"):
    setattr(socket.socket, _name, _no_network)
socket.getaddrinfo = _no_network

E2E_STUDIES = [{"pmid": "71", "title": "A randomised trial", "journal": "J", "year": "2020", "authors": ["A B"],
                "abstract": "METHODS: 300 adults were randomised. RESULTS: No difference.",
                "publication_types": ["Randomized Controlled Trial"], "url": "https://pubmed.ncbi.nlm.nih.gov/71/"}]
ENGINE_ANSWER = {}
ASKED = []  # the claims the engine was asked to weigh during the last check


def _fake_weigh(claim, studies, query="", surrogate="", retractions=None):
    ASKED.append(claim)
    if retractions:
        retractions()
    label, tldr = ENGINE_ANSWER["label"], ENGINE_ANSWER["tldr"]
    return {"verdict": label, "tldr": tldr, "explanation": "The trial found this (Study 1).",
            "still_open": "Whether longer trials agree.", "cited_studies": ["71"] if label != "insufficient" else [],
            "breakdown": None}


_saved_e2e = (pubmed.search_with_fallback, verdict.extract_search_terms, verdict.weigh_evidence, pubmed.retracted_among)
pubmed.search_with_fallback = lambda q, max_results=8, surrogate="": (copy.deepcopy(E2E_STUDIES), q, False)
verdict.extract_search_terms = lambda claim: ("(thing) AND (help)", "", claim)
verdict.weigh_evidence = _fake_weigh
pubmed.retracted_among = lambda ids: set()
client = appmod.app.test_client()
_ip = [0]


def check(claim, label, tldr):
    ENGINE_ANSWER.update(label=label, tldr=tldr)
    del ASKED[:]
    _ip[0] += 1
    r = client.post("/api/check", json={"claim": claim},
                    environ_base={"REMOTE_ADDR": f"10.9.{_ip[0] // 250}.{_ip[0] % 250 + 1}"})
    return r.get_json() or {}


# The two reported wordings. Since QUEUE 21 both pass the mirror's gate
# (mirror.plain_of), so the engine is never asked about them: it is asked
# about the plain claim, once, and the wording with "not" gets the mirror of
# the label the plain claim's page shows (see DECISIONS.md, 2026-12-13, and
# tests/test_mirror.py). What this pins: the engine sees the plain claim only,
# the label is the mirror of the plain claim's shown label (after the same
# certainty cap any claim gets), the short answer is the plain claim's own
# where the label is not turned and carries no fixed words for the plain claim
# where it is, the shown answer never contradicts the label, and the screen
# (negation.reads_opposite) still recognises the two reported sentences.
# The sentences below are what the engine might say under each label; under
# the mirror they are its answer about the plain claim.
REPORTED = {
    "Saunas do not detox your body": {
        "true": "Saunas do not detox your body in any way studies can measure.",
        "false": "Studies show saunas do help remove some toxins from your body.",
        "complicated": "Studies disagree on whether saunas help remove toxins.",
        "insufficient": "No studies have tested whether saunas detox your body."},
    "Garlic and honey do not fight the flu": {
        "true": "Garlic and honey do not fight the flu in the trials that tested them.",
        "false": "Garlic and honey do fight the flu and cold symptoms, contrary to the claim.",
        "complicated": "Small studies disagree on whether garlic and honey help with flu symptoms.",
        "insufficient": "No studies have tested whether garlic and honey fight the flu."},
}
ROW_WORDS = {w for r in safety_lines.FIXED_ANSWERS for w in [*r["tldr"].values(), *r.get("named_tldr", {}).values()]}
# The display caps a "Likely true" resting on one low-certainty trial at "It's
# complicated", on any wording: the label a claim gets is compared with the
# label its plain twin (or a plain control) gets from the same engine answer,
# so only a rule that reads the claim's direction can make them differ.
CONTROL = "A plain control claim about a remedy helps"


def engine_label(label, tldr):
    return check(CONTROL, label, tldr).get("verdict")


import mirror  # noqa: E402


def mirrored_label(plain_page, tldr):
    """The label a claim worded with "not" gets from its plain claim's page:
    the mirror of the label shown there, and where that is a yes or a no, the
    label any claim gets when the engine itself says so on these studies."""
    want = mirror.MIRROR[plain_page.get("verdict")]
    return engine_label(want, tldr) if want in ("true", "false") else want


# A short answer that leans on the claim it was written for ("the trials agree
# with this") reads backwards beside the claim worded the other way, whatever
# the label. Beside an open label it gives way to the fixed sentence.
LEANS_ON_THE_CLAIM = ("The trials agree with this", "The trials do not agree with this")
OPEN_FIXED = {"complicated": ("The studies found do not give a plain yes or no on this claim.",),
              "insufficient": (verdict.UNTESTED_TLDR, verdict.NO_STUDIES_TLDR)}


def mirrored_answer(claim, out, asked, plain, plain_page, tldr):
    """One check of a wording the gate passes: the engine was asked about the
    plain claim only, the label is the mirrored one, and the short answer is
    the plain claim's own where the label is not turned (with a sentence that
    leans on the plain claim changed for the fixed one, and nothing else
    moved), and free of any fixed words for the plain claim where it is."""
    shown = out.get("tldr") or ""
    want = mirrored_label(plain_page, tldr)
    same_label = out.get("verdict") == plain_page.get("verdict")
    own = plain_page.get("tldr") or ""
    first = own[:own.find(".") + 1]   # the engine's sentence; a caution joined on comes after it
    if same_label and any(x in first for x in LEANS_ON_THE_CLAIM):
        kept = any(shown == fixed + own[len(first):] for fixed in OPEN_FIXED[want])
    elif same_label:
        kept = shown == own
    else:
        kept = not any(w in shown for w in ROW_WORDS) and not any(x in shown for x in LEANS_ON_THE_CLAIM)
    return (asked == [plain] and out.get("claim") == claim
            and out.get("verdict") == want and out.get("label") == appmod.VERDICT_LABELS[want] and kept)


for claim, by_label in REPORTED.items():
    plain = mirror.plain_of(claim)
    t(f"reported wording: {claim!r} passes the mirror's gate, as a plain claim that reads as plain",
      bool(plain) and negation.claim_direction(plain) == PLAIN, plain)
    for label, tldr in by_label.items():
        out = check(claim, label, tldr)
        asked = list(ASKED)
        shown = out.get("tldr") or ""
        plain_page = check(plain, label, tldr)
        want = mirrored_label(plain_page, tldr)
        t(f"reported wording, mirrored: {claim!r} under {label}: the label is the mirror of the one the plain claim's "
          f"page shows ({plain_page.get('label')} gives {out.get('label')})",
          out.get("verdict") == want and out.get("label") == appmod.VERDICT_LABELS[want],
          (out.get("label"), want, plain_page.get("label")))
        t(f"reported wording, mirrored: {claim!r} under {label}: the engine is asked about the plain claim only, and "
          "the short answer is the plain claim's own, or under a turned label has no fixed words for the plain claim",
          mirrored_answer(claim, out, asked, plain, plain_page, tldr), (asked, shown, plain_page.get("tldr")))
        t(f"reported wording, code steps only: {claim!r} under {label}: code does not make the shown answer contradict the label",
          negation.agreement(out.get("verdict"), claim, shown) != "contradicts",
          negation.agreement(out.get("verdict"), claim, shown))
    # the double negative the owner saw is recognised by the screen, never acted on
    t(f"reported answer: the screen recognises the {claim!r} answer under false as reading opposite",
      negation.reads_opposite("false", claim, by_label["false"]))

# the older fixed answer, through the app: the engine's answer names a condition
# the claim did not ask about, which is what fires the mouth taping row
_TAPE = "Mouth taping may help people with sleep apnea breathe better."
out = check("Mouth taping does not help you sleep", "false", _TAPE)
_asked = list(ASKED)
_plain_page = check("Mouth taping helps you sleep", "false", _TAPE)
t("app: 'Mouth taping does not help you sleep' under false is answered from the plain claim's page: the engine is "
  "asked about the plain claim only, the label is the mirrored one, and the plain claim's row words are not shown "
  "under it",
  mirrored_answer("Mouth taping does not help you sleep", out, _asked, "Mouth taping helps you sleep", _plain_page, _TAPE)
  and "Studies have not shown a clear benefit" not in (out.get("tldr") or "")
  and _TAPE.rstrip(".") not in (out.get("tldr") or ""), (out.get("label"), out.get("tldr"), _asked))
t("app: 'Mouth taping does not help you sleep' keeps the caution the plain claim gets, word for word",
  bool(safety_lines.safety("Mouth taping does not help you sleep"))
  and all(x["line"] in (out.get("tldr") or "") for x in safety_lines.safety("Mouth taping does not help you sleep")),
  out.get("tldr"))
out = check("Mouth taping helps you sleep", "false", _TAPE)
t("app: 'Mouth taping helps you sleep' under false still gets the row's words, as before",
  (out.get("tldr") or "").startswith("Studies have not shown a clear benefit of mouth taping for sleep"), out.get("tldr"))

# Every listed claim, said the other way (tests/negated_claims.json, the copy
# of KEEP/q20/neg/negated_claims.json). A wording the mirror's gate refuses is
# checked as before: under every label the label stays the engine's and the
# short answer is the engine's, with at most a caution after it. A wording the
# gate passes (QUEUE 21) is answered from its plain claim's page: the engine
# is asked about the plain claim only and the label is the mirrored one. The
# listed wording beside it gets exactly what it got before.
NEGATED_ROWS = json.loads((ROOT / "tests" / "negated_claims.json").read_text())
import display  # noqa: E402
# Read at run time, so the check holds wherever the list stands: every claim
# shown on the home page has exactly one twin; a twin for a claim that is
# hidden or no longer listed is allowed but not required.
_listed = [c for c in display.CURATED_CLAIMS if c not in set(display.HIDDEN_CLAIMS)]
_twins = collections.Counter(r["listed"] for r in NEGATED_ROWS)
t("negated claims: exactly one for every listed claim that is not hidden", all(_twins[c] == 1 for c in _listed),
  [c for c in _listed if _twins[c] != 1])
t("negated claims: no claim has two twins, and every other twin is for a claim hidden or no longer listed",
  all(n == 1 for n in _twins.values())
  and all(c in _listed or c in set(display.HIDDEN_CLAIMS) or c not in display.CURATED_CLAIMS for c in _twins),
  [c for c, n in _twins.items() if n != 1])
SIDE_TLDR = {"true": "The trials agree with this.", "false": "The trials do not agree with this.",
             "complicated": "The trials point both ways.", "insufficient": "No studies have tested this."}
GATED = collections.Counter()
for row in NEGATED_ROWS:
    claim = row["negated"]
    t(f"table: {row['id']}: the negated wording reads as negated, the listed one as plain",
      negation.claim_direction(claim) == NEGATED and negation.claim_direction(row["listed"]) == PLAIN)
    plain = mirror.plain_of(claim)
    GATED[bool(plain)] += 1
    for label in LABELS:
        out = check(claim, label, SIDE_TLDR[label])
        asked = list(ASKED)
        shown = out.get("tldr") or ""
        if plain:
            plain_page = check(plain, label, SIDE_TLDR[label])
            t(f"table: {claim!r} under {label}: mirrored: the engine is asked about {plain!r} only, the label is the "
              "mirror of the one its page shows, and the short answer is its own or has no fixed words for it",
              mirrored_answer(claim, out, asked, plain, plain_page, SIDE_TLDR[label])
              and negation.agreement(out.get("verdict"), claim, shown) != "contradicts",
              (out.get("label"), plain_page.get("label"), asked, shown))
        else:
            want = check(row["listed"], label, SIDE_TLDR[label]).get("verdict")
            t(f"table: {claim!r} under {label}: the gate refuses it, so label and short answer are the engine's",
              asked == [claim] and out.get("verdict") == want and out.get("label") == appmod.VERDICT_LABELS[want]
              and shown.startswith(SIDE_TLDR[label].rstrip(".")) and not any(w in shown for w in ROW_WORDS),
              (out.get("label"), want, shown))
        # the settled line stands where main shows it (a claim against the
        # practice that does not deny the harm); the no-subject gate is
        # parked in QUEUE 20: see DECISIONS.md
        main_settled = label == "false" and bool((evidence.protective_practice(claim) or {}).get("against")) \
            and not evidence.denies_harm(claim)
        t(f"table: {claim!r} under {label}: no fixed words, no firm label, settled line only as on main",
          (safety_lines.fixed_answer(claim, label, SIDE_TLDR[label]) is None or label in ("complicated", "insufficient")
           or not negation.surely_denies(claim))
          and appmod.shown_label(claim, label) == appmod.VERDICT_LABELS[label]
          and (out.get("still_open") == appmod.SETTLED_STILL_OPEN) == main_settled,
          (out.get("still_open"), main_settled))
    # a caution never depends on which way the claim was asked
    t(f"table: {claim!r} gets the same caution as {row['listed']!r}",
      safety_lines.safety(claim) == safety_lines.safety(row["listed"]),
      (safety_lines.safety(claim), safety_lines.safety(row["listed"])))
    t(f"table: {claim!r}: guidance alone never rates it False by the forgo or cure rule",
      not verdict.guidance_may_rate(claim, "false") or bool(verdict.vulnerable_group(claim)))
t("table: both kinds of wording are in the table: some the gate passes and some it refuses",
  GATED[True] > 0 and GATED[False] > 0 and GATED[True] + GATED[False] == len(NEGATED_ROWS), dict(GATED))

pubmed.search_with_fallback, verdict.extract_search_terms, verdict.weigh_evidence, pubmed.retracted_among = _saved_e2e

# ---- the report script (scripts/negation_check.py) -------------------------------
import contextlib  # noqa: E402
import io  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))
import negation_check  # noqa: E402

_answers = os.path.join(_tmp, "answers.json")
with open(_answers, "w") as fh:
    json.dump([{"claim": "Saunas do not detox your body", "label": "Likely false",
                "shown_tldr": "Studies show saunas do help remove some toxins from your body."},
               {"claim": "Saunas detox your body", "verdict": "false", "tldr": "Saunas do not detox your body."},
               {"claim": "no verdict here"}], fh)
_buf = io.StringIO()
with contextlib.redirect_stdout(_buf):
    negation_check.main([_answers])
_said = _buf.getvalue()
t("report script: flags the reported sauna answer as reading opposite, skips the plain agreeing one and the bad row",
  "READS OPPOSITE 'Saunas do not detox your body'" in _said and "'Saunas detox your body'" not in _said
  and "2 answers read; 1 listed" in _said, _said)

if __name__ == "__main__":
    passed, total = sum(results), len(results)
    print(f"\n{passed}/{total} passed")
    sys.exit(0 if passed == total else 1)
