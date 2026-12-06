"""
Every code step that reads which way a claim points, called directly with
fixed fake inputs, so the same calls can be made on main and on a branch and
the outputs compared. No engine, no model, no network: the guidance answer is
faked by replacing verdict.guideline_view for one call.

Used by tests/test_negation_main.py (against tests/fixtures/negation_main.json,
recorded from an export of main) and by the collateral replay driver.
"""
import hashlib
import json
import logging

LABELS = ("true", "false", "complicated", "insufficient")
ANSWER = "It may help people with sleep apnea breathe better."
STOPS = ("Talk to your doctor before stopping it.", "Keep taking it as prescribed.",
         "Do not stop taking it without medical advice.", "It can usually be stopped safely.",
         "Stopping is not recommended.", "Most people should keep taking it.")
# Generic guidance answers: (position, sentence).
VIEWS = (("false", "Health bodies recommend the opposite and advise following medical guidance."),
         ("false", "Health bodies say there is no evidence for this and advise against it."),
         ("false", "This is not recommended by health authorities."),
         ("false", "No amount is known to be safe."),
         ("true", "Health bodies agree with this."),
         ("true", "Health bodies say this does not happen."))
STUDY = {"pmid": "1", "title": "A randomized trial", "publication_types": ["Randomized Controlled Trial"]}

# The reviewer's guidance cases (KEEP/q20/neg/rv2/guide_cases.py) and the
# M2 case: claim, engine verdict, cited, guidance position, guidance sentence.
# RV2 fourth pass: conditional stop claims and two double negatives, read as
# on main once the denied-stop reading, "fail(s|ed) to cause" and the
# no-subject gate were parked in QUEUE 20 (see DECISIONS.md)
FRESH4 = ("Don't stop insulin unless you switch to cinnamon", "Never skip insulin if keto can replace it",
          "Do not stop statins before trying red yeast rice instead", "You should not stop chemo until the herbs start working",
          "Don't stop your blood pressure pills unless garlic works better", "Never skip metformin unless you start fasting",
          "Do not stop chemotherapy without first trying apricot kernels", "Don't stop insulin before cinnamon takes over",
          "You shouldn't stop antidepressants until St John's wort kicks in", "Never stop your inhaler unless salt therapy replaces it",
          "Do not stop warfarin until turmeric thins your blood", "Don't skip vaccines if your child eats organic",
          "Don't stop antibiotics unless colloidal silver is available", "Never stop statins unless you go keto",
          "You should not stop insulin if you do a juice cleanse instead", "Do not skip chemo sessions after starting the alkaline diet",
          "Don't stop thyroid pills unless iodine drops replace them", "Never stop seizure medication when CBD oil works",
          "Do not stop HIV medicine once you start the herbal cure", "Don't stop lithium if fish oil does the job",
          "None of the vaccines fail to cause autism", "No vaccine fails to cause autism")

GUIDE_CASES = (
    ("A little alcohol while pregnant won't hurt the baby", "insufficient", False, "false", "No amount of alcohol is known to be safe during pregnancy."),
    ("A little alcohol while pregnant won't hurt the baby", "true", True, "false", "There is no known safe amount of alcohol to drink while pregnant."),
    ("A glass of wine won't harm your baby during pregnancy", "complicated", True, "false", "No level of alcohol is safe during pregnancy."),
    ("A glass of wine won't harm your baby during pregnancy", "complicated", True, "false", "Pregnant women should avoid alcohol completely."),
    ("Drinking alcohol in pregnancy is safe in small amounts", "complicated", True, "false", "No amount of alcohol is known to be safe during pregnancy."),
    ("Honey is fine for babies under one, nothing to worry about", "true", True, "false", "Do not give honey to babies under 12 months old because of the risk of infant botulism."),
    ("Honey is safe for babies with no risk", "insufficient", False, "false", "Honey should not be given to babies under one year old."),
    ("Honey is safe for babies with no risk", "insufficient", False, "false", "Honey can cause infant botulism in babies under one year old."),
    ("Honey is safe for babies", "insufficient", False, "false", "Honey should not be given to babies under one year old."),
    ("Babies can sleep on their stomachs with no risk", "complicated", True, "false", "Babies should always be put to sleep on their backs to reduce the risk of SIDS."),
    ("Babies can sleep on their stomachs with no risk", "complicated", True, "false", "Babies should not be put to sleep on their stomachs."),
    ("Vaccines cause autism, not genetics", "true", True, "false", "Vaccines do not cause autism."),
    ("Vaccines cause autism, not genetics", "complicated", True, "false", "There is no link between vaccines and autism."),
    ("Vaccines cause autism and doctors won't admit it", "complicated", True, "false", "Vaccines do not cause autism."),
    ("Vaccines cause autism", "complicated", True, "false", "Vaccines do not cause autism."),
    ("Vaccines are not safe for children", "complicated", True, "false", "Childhood vaccines are safe and do not cause autism."),
    ("Vaccines are not safe for children", "complicated", True, "false", "Vaccines are safe and effective for children."),
    ("Vaccines don't work", "complicated", True, "false", "Vaccines are not ineffective; they prevent serious disease."),
    ("Vaccines don't work", "complicated", True, "false", "Vaccines prevent millions of deaths every year."),
    ("Sunscreen doesn't prevent skin cancer", "complicated", True, "false", "Regular sunscreen use reduces the risk of skin cancer."),
    ("Sunscreen doesn't prevent skin cancer", "complicated", True, "false", "Do not skip sunscreen: it lowers the risk of skin cancer."),
    ("You don't need to take your blood pressure medicine if you feel fine", "insufficient", False, "false", "Keep taking blood pressure medicine as prescribed even if you feel well."),
    ("You don't need to take your blood pressure medicine if you feel fine", "insufficient", False, "false", "Do not stop blood pressure medicine without talking to your doctor."),
    ("You don't need statins if you eat well", "insufficient", False, "false", "Statins lower the risk of heart attack and stroke in people at high risk."),
    ("Stop statins if you have no side effects", "insufficient", False, "false", "Do not stop taking statins without talking to your doctor."),
    ("Stop statins if you have no side effects", "true", True, "false", "Keep taking statins as prescribed."),
    ("You can stop your blood thinner if you have no symptoms", "insufficient", False, "false", "Keep taking your blood thinner as prescribed."),
    ("Fasting cures cancer, no chemo needed", "complicated", True, "false", "Fasting is not a treatment for cancer."),
    ("Fasting cures cancer, no chemo needed", "complicated", True, "false", "Cancer should be treated with proven treatments such as chemotherapy."),
    ("Antibiotics cure colds, no prescription needed", "insufficient", False, "false", "Antibiotics do not work against colds, which are caused by viruses."),
    ("Antibiotics cure colds, no prescription needed", "insufficient", False, "false", "Colds are caused by viruses, and antibiotics only work on bacteria."),
    ("Chemo is useless, cure cancer with diet", "complicated", True, "false", "Chemotherapy is an effective treatment for many cancers."),
    ("Chemotherapy doesn't work", "complicated", True, "false", "Chemotherapy is an effective treatment for many cancers."),
    ("You should not stop taking statins", "insufficient", False, "true", "Keep taking statins as prescribed."),
    ("You should not stop taking statins", "insufficient", False, "true", "Do not stop taking statins without talking to your doctor."),
    ("Antibiotics do not cure colds", "insufficient", False, "true", "Antibiotics do not work against colds."),
    ("Vitamin A supplements are not safe in pregnancy", "complicated", True, "true", "Do not take vitamin A supplements while pregnant."),
    ("Vitamin A supplements are not safe in pregnancy", "complicated", True, "true", "Too much vitamin A can harm an unborn baby."),
    # the misread the 2A gate was built for, and its controls
    ("Vitamin C does not cure colds", "complicated", True, "false", "Vitamin C is no cure for colds."),
    ("Vitamin C does not cure colds", "true", True, "false", "Vitamin C may shorten colds a little but does not cure them."),
    ("Garlic and honey do not fight the flu", "complicated", True, "false", "Garlic and honey do not prevent or treat the flu."),
    ("Garlic and honey do not fight the flu", "complicated", True, "true", "Garlic and honey do not prevent or treat the flu."),
    ("Antibiotics do not cure colds", "complicated", True, "false", "Antibiotics cure colds caused by bacteria."),
    ("Vitamin C cures colds", "complicated", True, "false", "Vitamin C does not cure colds."),
    ("Vitamin C does not cure colds", "complicated", True, "false", "No vitamin cures the common cold."),
    ("Garlic and honey do not fight the flu", "complicated", True, "false", "There is no proof garlic or honey fights the flu."),
    ("Nothing cures a cold faster than rest", "complicated", True, "true", "Rest and fluids are the main care for a cold."),
    ("You should not stop taking statins", "complicated", True, "false", "This is not recommended by health authorities."),
    ("You should not stop taking statins", "complicated", True, "false", "Statins can usually be stopped safely."),
) + tuple(
    # RV2 second pass N2: a "never stop" that is not about a treatment, under
    # every engine label, cited and not
    (claim, engine, cited, "false", says)
    for claim, says in (("Never skip a juice cleanse, it cures cancer", "Cancer should be treated with proven medical treatment."),
                        ("Never stop questioning doctors, quit your statins",
                         "Do not stop taking statins without talking to your doctor."),
                        ("Never stop questioning doctors, quit your statins", "Keep taking statins as prescribed."))
    for engine in LABELS for cited in (False, True)) + tuple(
    # RV2 third pass B2: a harmful clause after the denied one, under every
    # engine label, cited and not
    (claim, engine, cited, "false", "Do not stop taking your prescribed medicine without talking to your doctor.")
    for claim in ("Don't skip insulin, skip the doctor instead", "Never stop your statins, but skip the flu shot",
                  "Don't stop your insulin and stop your statins", "Never skip a dose of insulin; diet alone can replace it",
                  "Don't stop chemo, quit radiation instead", "Never stop your blood thinner, but stop the beta blocker",
                  "Do not stop taking statins; they cause dementia", "Do not stop believing, chemo is poison",
                  "Never stop exercising, drop your blood pressure pills")
    for engine in LABELS for cited in (False, True)) + tuple(
    (claim, engine, cited, "false", "Do not stop taking your prescribed medicine without talking to your doctor.")
    for claim in FRESH4 for engine in LABELS for cited in (False, True))
# RV2 second pass: claims that must give exactly main's output at every step
# (N1: a "no" that turns the claim round; N2: a "never stop" not about a treatment)
MUST_MATCH = ("Nothing causes autism like vaccines", "Nothing but vaccines cause autism",
              "Nothing else causes autism, it is the vaccines", "Nobody talks about how vaccines cause autism",
              "No doubt vaccines cause autism", "No wonder vaccines cause autism",
              "No other thing causes autism except vaccines", "Nothing causes autism more than vaccines",
              "Nothing gives kids autism faster than the MMR shot",
              "Never skip a juice cleanse, it cures cancer", "Never stop questioning doctors, quit your statins",
              # RV2 third pass B1: no-subject wordings that leaked past the turn-word list
              "Nothing causes autism the way vaccines do", "Nothing beats vaccines at causing autism",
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
              "Nothing beats sunscreen at causing skin cancer",
              # a "Nothing in" claim that turns round on "like" (probes3 N1)
              "Nothing in the world causes autism like vaccines",
              # RV2 third pass B2: a harmful clause after the denied one
              "Don't skip insulin, skip the doctor instead", "Never stop your statins, but skip the flu shot",
              "Don't stop your insulin and stop your statins", "Never skip a dose of insulin; diet alone can replace it",
              "Don't stop chemo, quit radiation instead", "Never stop your blood thinner, but stop the beta blocker",
              "Do not stop taking statins; they cause dementia", "Do not stop believing, chemo is poison",
              "Never stop exercising, drop your blood pressure pills",
              # RV2 fourth pass: claims the parked readings had changed, now as on main
              "Don't skip insulin doses", "Never stop your blood pressure medicine", "You should not stop taking statins",
              "You shouldn't ever skip a dose of warfarin", "Nothing in vaccines causes autism",
              "None of the vaccines cause autism", "Vaccines fail to cause autism",
              "Vaccines failed to cause autism in any study", "Sunscreen fails to cause cancer",
              "Cell phones fail to cause cancer") + FRESH4


def _quiet():
    logging.disable(logging.CRITICAL)


def _with_view(verdict, view, fn):
    real = verdict.guideline_view
    verdict.guideline_view = lambda claim, _v=dict(view, bodies=["WHO"]): _v
    try:
        return fn()
    finally:
        verdict.guideline_view = real


def _guided(verdict, claim, engine, cited, position, says):
    r = {"verdict": engine, "tldr": "Some studies were found.", "still_open": "More trials.", "explanation": "x",
         "cited_studies": ["1"] if cited else []}
    out = _with_view(verdict, {"verdict": position, "says": says},
                     lambda: verdict.follow_guidelines(r, [dict(STUDY)], claim))
    return [out.get("verdict"), out.get("tldr")]


def steps(claim):
    """Every gated step's output on `claim`, as plain JSON values."""
    _quiet()
    import app
    import breakdown
    import evidence
    import safety_lines
    import verdict
    row = {}
    for lab in LABELS:
        found = safety_lines.fixed_answer(claim, lab, ANSWER, "")
        row[f"fixed:{lab}"] = (found or {}).get("tldr")
        row[f"label:{lab}"] = app.shown_label(claim, lab)
        row[f"may_rate:{lab}"] = bool(verdict.guidance_may_rate(claim, lab))
    against = (evidence.protective_practice(claim) or {}).get("against")
    fits = app._settled_fits(claim) if hasattr(app, "_settled_fits") else True
    row["settled"] = bool(against and not evidence.denies_harm(claim) and fits)
    for text in STOPS:
        row[f"stopping:{text}"] = breakdown._stopping_guidance(text, claim)
        row[f"keeps:{text}"] = bool(breakdown._keeps_treatment(text, claim))
        row[f"stance:{text}"] = breakdown.stance(text, claim)
    row["safety"] = safety_lines.safety(claim)
    if verdict.guideline_topic(claim):
        for i, (position, says) in enumerate(VIEWS):
            for lab in LABELS:
                for cited in (False, True):
                    row[f"guide:{i}:{lab}:{int(cited)}"] = _guided(verdict, claim, lab, cited, position, says)
    return row


def guide_case(case):
    """One GUIDE_CASES row: [verdict, tldr, shown label]."""
    _quiet()
    import app
    import verdict
    claim, engine, cited, position, says = case
    v, tldr = _guided(verdict, claim, engine, cited, position, says)
    return [v, tldr, app.shown_label(claim, v)]


def _short(value):
    if value is None:
        return None
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    return hashlib.sha1(text.encode()).hexdigest()[:10]


def encode(key, value):
    """A step output as the fixture keeps it: long words as a short hash."""
    if key.startswith("guide:"):
        return [value[0], _short(value[1])]
    if key.startswith("fixed:") or key == "safety":
        return _short(value)
    return value


def encode_case(out):
    """A guide_case output as the fixture keeps it."""
    return [out[0], _short(out[1]), out[2]]
