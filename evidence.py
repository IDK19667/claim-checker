"""
What kind of study is this, and how much does it weigh?

The same question is asked in two places: here, for anything the server
renders (the front page ledger, the result page snapshot, the share card),
and in `static/app.js` for anything the browser renders while a check is
streaming. The two tables must agree, so `tests/test_app.py` reads the
table out of `app.js` and fails if it ever drifts from this one.

Nothing here asks a model. Publication types come from PubMed's own
curated metadata, so the evidence mix on screen is a fact about the
record, not an opinion about it.
"""

import re

# Ordered: the first match wins, so a paper tagged both "Meta-Analysis"
# and "Journal Article" reads as the meta-analysis it is. "Retracted
# Publication" comes first: a withdrawn trial is retracted, never strong.
TYPES = [
    ("Retracted Publication", "retracted"),
    ("Meta-Analysis", "strong"),
    ("Network Meta-Analysis", "strong"),
    ("Systematic Review", "strong"),
    ("Randomized Controlled Trial", "strong"),
    ("Practice Guideline", "strong"),
    ("Case Reports", "weak"),
    ("Editorial", "weak"),
    ("Comment", "weak"),
    ("Letter", "weak"),
    ("News", "weak"),
    ("Controlled Clinical Trial", "moderate"),
    ("Clinical Trial", "moderate"),
    ("Observational Study", "moderate"),
    ("Multicenter Study", "moderate"),
    ("Comparative Study", "moderate"),
    ("Review", "moderate"),
]

# Publication types that describe the paperwork rather than the study.
IGNORE_PREFIXES = ("Journal Article", "Research Support", "English Abstract",
                   "Introductory")

# Bar order, strongest first. "retracted" is deliberately last and is never
# folded into "weak": a withdrawn paper is a different fact from a thin one.
TIERS = ("strong", "moderate", "weak", "retracted")

# (singular, plural). A count always reads as English: "1 strong design",
# "4 strong designs".
TIER_LABELS = {
    "strong": ("strong design", "strong designs"),
    "moderate": ("human study", "human studies"),
    "weak": ("opinion or single case", "opinion or single cases"),
    "retracted": ("retracted paper", "retracted papers"),
}


def tier_label(tier: str, count: int) -> str:
    singular, plural = TIER_LABELS[tier]
    return singular if count == 1 else plural


def classify(publication_types) -> str:
    """The tier for one study. Unlabelled papers count as moderate."""
    kept = [t for t in (publication_types or [])
            if not t.startswith(IGNORE_PREFIXES)]
    for label, tier in TYPES:
        if any(t.startswith(label) for t in kept):
            return tier
    return "moderate"


def strongest_label(publication_types) -> str:
    """The most informative type name, for a badge. '' when there is none."""
    kept = [t for t in (publication_types or [])
            if not t.startswith(IGNORE_PREFIXES)]
    for label, _tier in TYPES:
        hit = next((t for t in kept if t.startswith(label)), None)
        if hit:
            return label
    return kept[0] if kept else ""


# ---------------------------------------------------------------------------
# Who was actually studied
#
# A trial in 511 people with prediabetes is real evidence about people with
# prediabetes and thin evidence about everyone else. PubMed does not tag this,
# so it is read off the title and the opening of the abstract, where trials
# state who they enrolled. Ordered: the first match wins, and the label is the
# plain words a reader would use, because it is printed on the page.
# ---------------------------------------------------------------------------

POPULATIONS = [
    (r"\bcritically ill|\bintensive care|\bICU\b", "people in intensive care"),
    (r"\bpreterm|\bneonat|\binfants?\b", "newborn babies"),
    # Pregnancy and the months after birth are different groups: a review of
    # postpartum exercise was labelled "pregnant women" (audit D3).
    (r"\bpregnan\w*\b.{0,80}\b(?:postpartum|postnatal)|\b(?:postpartum|postnatal)\b.{0,80}\bpregnan|"
     r"\bperinatal", "people during or after pregnancy"),
    (r"\bpostpartum|\bpostnatal|\bafter (?:giving )?birth", "people after giving birth"),
    (r"\bpregnan", "pregnant women"),
    (r"\bprediabet", "people with prediabetes"),
    (r"\btype [12] diabet|\bdiabetic", "people with diabetes"),
    (r"\bdialysis|\bchronic kidney|\brenal failure", "people with kidney failure"),
    (r"\bHIV\b|\bAIDS\b", "people with HIV"),
    (r"\btuberculosis\b", "people with tuberculosis"),
    (r"\bcystic fibrosis\b", "people with cystic fibrosis"),
    (r"\bchemotherapy|\bcancer patients|\boncolog", "people treated for cancer"),
    (r"\basthma\b|\bCOPD\b|\bchronic obstructive", "people with asthma or COPD"),
    (r"\bpostmenopausal", "women after menopause"),
    (r"\bnursing home|\bcare home|\blong.term care", "care home residents"),
    (r"\bolder adults?\b|\belderly\b|\baged 6[5-9]|\baged 7[0-9]", "older adults"),
    (r"\bathletes?\b|\belite sport|\bmarathon", "athletes"),
    (r"\bchildren\b|\bpaediatric|\bpediatric|\badolescen|\bschoolchild",
     "children"),
    (r"\bmen\b(?!tal)|\bmales? only", "men only"),
    (r"\bwomen\b|\bfemales? only", "women only"),
]

_POOLED = ("Meta-Analysis", "Network Meta-Analysis", "Systematic Review")
# Papers about a topic rather than about people they enrolled.
_OVERVIEW_TYPES = ("Review", "Practice Guideline", "Guideline", "Consensus Development")

# "Women and men with overweight" is everyone, not one sex. Read before the
# table above, because "men" is matched first and the audit found a mixed
# trial labelled "men only".
_BOTH_SEXES = re.compile(r"\bwomen\b.{0,40}\bmen\b(?!tal)|\bmen\b(?!tal).{0,40}\bwomen\b|"
                         r"\bmales? and females?\b|\bfemales? and males?\b|\bboth sexes\b",
                         re.IGNORECASE)
_SEX_LABELS = ("men only", "women only")


def population(study, claim: str = "") -> str | None:
    """
    The narrow group a study was run in, in plain words, or None when it
    looks like a general population.

    For a claim about the risk of a disease, that disease is the outcome:
    "physical activity and incident type 2 diabetes" is a study of who gets
    diabetes, run in people who don't have it yet, not a study of people
    with diabetes.

    The title counts wherever it matches. The abstract counts only for
    papers that enrolled people: a meta-analysis of 25 trials mentions
    children in a subgroup line without being a study of children, and
    mislabelling the broadest paper in the set as the narrowest would
    invert the whole point of the flag. A narrative review or a guideline
    enrolled nobody either. "Antimicrobial treatment of ENT infections"
    names children where it turns to ear infections, and was read as a
    study of children; that turned "antibiotics do not cure colds" into
    "it's complicated".
    """
    study = study or {}
    title = str(study.get("title") or "")
    pooled = (strongest_label(study.get("publication_types")) in _POOLED
              or any(t.startswith(_OVERVIEW_TYPES) for t in study.get("publication_types") or []))
    # Trials state who they enrolled early, in Background or Methods.
    body = "" if pooled else str(study.get("abstract") or "")[:700]
    mixed_sex = bool(_BOTH_SEXES.search(title) or (body and _BOTH_SEXES.search(body)))
    risk = bool(claim and RISK_CLAIM.search(claim))
    for pattern, label in POPULATIONS:
        if mixed_sex and label in _SEX_LABELS:
            continue
        if risk and label in DISEASE_GROUPS and re.search(pattern, claim, re.IGNORECASE):
            continue
        if re.search(pattern, title, re.IGNORECASE):
            return label
        if body and re.search(pattern, body, re.IGNORECASE):
            return label
    return None


# ---------------------------------------------------------------------------
# Whose claim it is
#
# The downgrade below exists for a general claim answered from one group's
# studies. A claim about one group is not that: "vaccines reduce the risk of
# severe measles" is a claim about children, because children are who get
# measles vaccines, and the Cochrane review in children is its best answer.
# The audit stamped it "It's complicated" for being answered in children.
# ---------------------------------------------------------------------------

# (pattern on the claim, groups whose studies answer it). The groups a claim is
# about without saying so.
NATURAL_GROUPS = [
    (r"\bmeasles|\bmumps|\brubella|\bchicken ?pox|\bvaricella|\bwhooping cough|"
     r"\bpertussis|\bpolio|\brotavirus|\bchildhood|\bADHD\b|\bhyperactiv|\bcolic\b|"
     r"\bteething|\bschool", ("children", "newborn babies")),
    (r"\bautis[mt]", ("children",)),
    (r"\bbreast.?fe|\bbab(?:y|ies)\b|\binfants?\b|\bnewborns?\b", ("newborn babies",)),
    (r"\bpregnan|\bmorning sickness|\bpre.?eclampsia|\bgestational",
     ("pregnant women", "people during or after pregnancy")),
    (r"\bpostpartum|\bpostnatal|\bafter (?:giving )?birth|\bnew mothers?\b",
     ("people after giving birth", "people during or after pregnancy")),
    (r"\bmenopaus|\bhot (?:flash|flush)", ("women after menopause",)),
    (r"\bosteoporosis", ("women after menopause", "older adults")),
    (r"\bperiod pain|\bmenstrua|\bPCOS\b|\bpolycystic ovar", ("women only",)),
    (r"\bprostate|\berectile", ("men only",)),
    (r"\bdementia|\balzheimer|\bsarcopenia|\bfrailty", ("older adults",)),
    (r"\bsports? performance|\bathletic|\bendurance\b|\bsprint", ("athletes",)),
    # Trials of preventing type 2 diabetes enrol the people at risk of it.
    (r"\btype (?:2|II) diabet", ("people with prediabetes",)),
]
_NATURAL_GROUPS = [(re.compile(p, re.IGNORECASE), groups) for p, groups in NATURAL_GROUPS]

# Groups defined by having a disease. A claim about the risk of that disease
# is not answered by studies of people who already have it, so naming the
# disease in a risk claim does not make those people the claim's group.
DISEASE_GROUPS = ("people with prediabetes", "people with diabetes",
                  "people with kidney failure", "people with HIV",
                  "people with tuberculosis", "people with cystic fibrosis",
                  "people treated for cancer", "people with asthma or COPD")

RISK_CLAIM = re.compile(
    r"\b(?:risk|risks|chance|odds|prevents?|prevention|causes?|caused|causing|"
    r"gives? you|leads? to|protects? against|wards? off|incidence)\b", re.IGNORECASE)


def claim_groups(claim: str) -> set:
    """
    The groups whose studies answer this claim as asked: the ones it names
    ("children" in "sugar makes children hyperactive") and the ones it is
    about without naming (children for measles vaccines).
    """
    claim = claim or ""
    risk = bool(RISK_CLAIM.search(claim))
    found = set()
    for pattern, label in POPULATIONS:
        if re.search(pattern, claim, re.IGNORECASE):
            if risk and label in DISEASE_GROUPS:
                continue
            found.add(label)
    for pattern, groups in _NATURAL_GROUPS:
        if pattern.search(claim):
            found.update(groups)
    # A claim about treating a disease is about the people who have it:
    # "apple cider vinegar cures diabetes" can only be tested in people with
    # diabetes, though it never says "type 2". Not for a risk claim, whose
    # answer is in the people who do not have the disease yet.
    if not risk:
        found.update(label for pattern, label in _TREATED if pattern.search(claim))
    return found


# The words a reader uses for a group the study table above knows, where they
# are not the words a paper uses. "Older people face the same heatwave risk as
# everyone else" is a claim about older adults, and the review of heat deaths
# in older adults answers it; the table's "older adults" did not see "older
# people", so the narrow-group downgrade spoke on the claim's own group (q20
# 1J, n21). Read on the claim only, never on a study, so no study's label moves.
# Used by the downgrade alone (narrow_only), not by the verdict prompt.
# An age needs a person word or an age word beside the number ("people over
# 65", "over-65s", "aged 65 and over", "65 years and older", "over the age of
# 65"). After "people over 65" only an end, "years", "and over", or one of a
# closed list of plain words may follow, so a unit of any kind ("people over
# 70 kg", "over 65 seconds", "over 70 decibels") never reads as an age. A
# missed age leaves the answer as on main; a wrong one would make it surer
# (q20 RV5).
_N = r"(?:6[0-9]|[7-9][0-9])"
_AGE_NEXT = (r"(?![.,]?\d)(?! drinks? (?:a|per|each|daily|weekly)\b)"
             r"(?=\s*(?:[.,;:!?)]|$)| years?\b|-year| (?:and|or) (?:over|older|above|up)\b| (?:"
             r"should|shouldn't|must|need|needs|do|does|don't|doesn't|did|can|can't|cannot|could|may|might|will|"
             r"won't|would|are|aren't|is|isn't|were|was|have|has|had|get|gets|who|that|with|without|in|on|at|"
             r"living|live|lives|drink|eat|eats|walk|sleep|take|face|feel|benefit|tend|often|usually|also|still|"
             r"lose|fall|suffer|handle|struggle|and|or|but|to|for|from|because|if|when|than|as|more|less|no|not|"
             r"never|always|experience|develop|catch|recover|heal|require|exercise|train|use|become|stay|keep|"
             r"burn|absorb|respond|react|really|already|generally|mostly|typically|like|want|gain|die|survive)\b)")
SPOKEN_GROUPS = [
    # Not "the aged" (aged cheese, aged wine) and not school or college
    # seniors; "old age" not after a number ("a 3 year old age group").
    (r"\bolder (?:people|persons?|individuals|men|women|patients)\b|(?<![\d-])(?<!years )(?<!year )\bold people\b|"
     r"(?<![\d-])(?<!years )(?<!year )\bold age\b|"
     r"(?<!school )(?<!college )(?<!university )(?<!class )\bseniors\b(?! (?:in|at) (?:high )?(?:school|college|university))|"
     r"\bsenior citizens?\b|\bpensioners?\b|\bretirees?\b|\bover[- ]?" + _N + r"s\b|"
     r"\b(?:people|adults|anyone|those|men|women|patients) (?:over|aged|above|older than) " + _N + _AGE_NEXT + r"|"
     r"\b(?:people|adults|anyone|those|men|women|patients) (?:aged )?" + _N + r"\+|"
     r"\b(?:aged )?" + _N + r"(?: years?)? (?:and|or) (?:over|older|above)\b|"
     r"\bover the age of " + _N + r"\b(?! (?:months?|weeks?|days?)\b)|\bin later life\b",
     "older adults"),
    # "kids" (not "kids' stuff"), or "kid" after a possessive or "a" ("my
    # kid", "your kid's fever", "a kid with a cough"), never the verb ("I kid
    # you not"), "kid gloves", "kid-friendly", "a kid in a candy store";
    # "child" only after a determiner or possessive, never in a hyphen
    # compound (child-bearing, child-free), "child's play", "a child at
    # heart" or "the child in all of us"; "teens" not as a range ("the low
    # teens"); under-5s only in the plural or with "years".
    (r"\bkids\b(?!-|' (?:stuff|play)\b)|"
     r"\b(?:a|my|your|our|their|his|her) kid\b(?!-|'(?!s\b)| gloves\b| stuff\b| in a (?:candy|sweet)| at heart\b)|"
     r"\b(?:a|my|your|our|their|his|her|every|any|each|the) child\b"
     r"(?![-\u2010]|'s play\b| at heart\b| in (?:all of )?(?:us|you|me|everyone|every one)\b| of the\b)|"
     r"\btoddlers?\b|\bteenagers?\b|"
     r"(?<!low )(?<!high )(?<!mid )(?<!mid-)(?<!late )(?<!early )\bteens?\b(?!-)|\bpre-?schoolers?\b|"
     r"\bunder[- ]?(?:5s|fives)\b|\bunder[- ]?(?:5|five)(?= years?\b)", "children"),
    (r"\bexpectant mothers?\b|\b(?:mums?|moms?|mothers?)[- ]to[- ]be\b", "pregnant women"),
    (r"\bsports ?(?:people|men|women|persons?)\b", "athletes"),
    (r"\bin (?:a )?care homes?\b|\bin (?:a )?nursing homes?\b", "care home residents"),
]
_SPOKEN_GROUPS = [(re.compile(p, re.IGNORECASE), label) for p, label in SPOKEN_GROUPS]
# A claim that limits something to a group ("RSV is only a danger to babies",
# "the flu jab is just for pensioners") is answered by evidence outside that
# group too, so the spoken words never stand the downgrade aside there.
_LIMITS = re.compile(r"\b(?:only|just(?! as\b)|solely|exclusively)\b", re.IGNORECASE)


def spoken_groups(claim: str) -> set:
    """The groups `claim` names in a reader's words (SPOKEN_GROUPS), on top of
    claim_groups. Empty for a claim that limits something to a group."""
    claim = claim or ""
    if _LIMITS.search(claim):
        return set()
    return {label for pattern, label in _SPOKEN_GROUPS if pattern.search(claim)}


_TREATED = [(re.compile(p, re.IGNORECASE), label) for p, label in (
    (r"\bdiabet", "people with diabetes"),
    (r"\bcancers?\b|\btumou?rs?\b", "people treated for cancer"),
    (r"\bkidney (?:disease|failure)", "people with kidney failure"),
)]


# What a study's own authors concluded. A structured abstract keeps the
# authors' heading, so the conclusion turns up under several names, at the
# start of a line or numbered inside one ("(4) Conclusions: ..."). An
# abstract with headings but no conclusion heading has nothing to quote.
_CONCLUSION_HEAD = re.compile(
    r"(?:^|(?<=\s))(?:\(\d\)\s*)?(?i:authors'?\s+)?(?i:main\s+)?(?i:conclusions?|interpretation"
    r"|implications?|significance|clinical relevance)(?:\s+(?:and|&)\s+[a-z]+)?\s*:\s*"
    # The BMJ's style: a capitalised heading with no colon, straight after
    # the full stop that ends the section before it.
    r"|(?:^|(?<=[.]))\s*(?:Conclusions?|CONCLUSIONS?|Interpretation|INTERPRETATION)\s+(?=[A-Z])")
_ANY_HEAD = re.compile(r"(?:^|\s)(?:\(\d\)\s*)?[A-Z][A-Za-z &/'-]{2,40}:\s")
_NEXT_HEAD = re.compile(r"\s(?:\(\d\)\s*)?[A-Z][A-Z &/'-]{2,40}:\s|\s\(\d\)\s*[A-Z][A-Za-z ]{2,40}:\s")
# With no headings at all, only a sentence that says it is the conclusion is
# one. The last sentence of an abstract is as often a plan or a summary of
# what the paper covers, so it is never taken on position alone.
_CONCLUDING = re.compile(
    r"^(?:in conclusion|in summary|to conclude|overall|taken together|together"
    r"|(?:these|our|the(?: present)?|this study'?s?) (?:results|findings|data|study|trial|review"
    r"|analysis|meta-analysis) (?:suggest|indicate|show|shows|demonstrate|demonstrates|support"
    r"|provide|provides|found|confirm|confirms)|we conclude|this (?:study|trial|review)"
    r" (?:suggests|indicates|shows|demonstrates|found|provides))\b", re.I)
# Housekeeping that ends some abstracts and is not a finding.
_TRAILER = re.compile(
    r"(?i)(regist(?:ration|ered)|clinicaltrials\.gov|\bNCT\d|PROSPERO|ISRCTN|copyright"
    r"|\u00a9|all rights reserved|level of evidence|funded by|conflicts? of interest)")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z(])")
CONCLUSION_MAX = 420


def _undash(text: str) -> str:
    """The page carries no dashes: a range reads "to", any other a comma."""
    text = re.sub(r"(?<=\d)\s*[\u2013\u2014]\s*(?=\d)", " to ", text)
    return re.sub(r"\s*[\u2013\u2014]\s*", ", ", text)


def _first_sentences(text: str) -> str:
    """Whole sentences from the start of text, up to CONCLUSION_MAX."""
    picked = []
    for s in (s for s in _SENTENCE.split(text.strip()) if not _TRAILER.search(s)):
        if picked and len(" ".join(picked + [s])) > CONCLUSION_MAX:
            break
        picked.append(s)
    return " ".join(picked)


def conclusion(study) -> str:
    """
    What a study's authors concluded, in their own words: the conclusion
    section of a structured abstract, or, in one with no headings, the
    sentences from the one that says it is concluding ("In conclusion",
    "These results suggest"). Quoted, never rewritten, except that a dash
    becomes the words or the comma the rest of the page uses. Housekeeping
    such as a trial registration is never quoted. "" when the abstract
    says no conclusion in so many words: a guess would be put in the
    authors' mouths.
    """
    text = " ".join(ln.strip() for ln in (study.get("abstract") or "").split("\n") if ln.strip())
    if not text:
        return ""
    # A heading run into the sentence before it ("quality.Conclusions") is
    # given back its space, so sentences split where they end.
    text = re.sub(r"(?<=[a-z0-9)][.])(?=[A-Z][a-z])", " ", text)
    m = _CONCLUSION_HEAD.search(text)
    if m:
        body = text[m.end():]
        nxt = _NEXT_HEAD.search(body)
        said = _first_sentences(body[:nxt.start()] if nxt else body)
    elif _ANY_HEAD.match(text):
        return ""
    else:
        sents = _SENTENCE.split(text)
        at = next((i for i in range(len(sents) - 1, -1, -1) if _CONCLUDING.match(sents[i])), None)
        if at is None:
            return ""
        said = _first_sentences(" ".join(sents[at:]))
    said = _undash(said).strip()
    if said and said[-1] not in ".!?":
        said += "."
    return said if len(said.split()) >= 4 else ""


def conclusions(studies, cited_pmids=()) -> list[dict]:
    """
    {"n": study number, "said": conclusion} for every study the verdict
    leaned on that has one, in study order. Read off the records, so it
    costs no model call and carries nothing a model wrote.
    """
    cited = {str(p) for p in (cited_pmids or ())}
    out = []
    for i, s in enumerate(studies or []):
        if str(s.get("pmid")) in cited:
            said = conclusion(s)
            if said:
                out.append({"n": i + 1, "said": said})
    return out


def narrow_populations(studies, cited_pmids=()) -> list[str]:
    """The distinct narrow groups among the studies a verdict leaned on."""
    cited = {str(p) for p in (cited_pmids or ())}
    seen = []
    for s in studies or []:
        if cited and str(s.get("pmid")) not in cited:
            continue
        label = population(s)
        if label and label not in seen:
            seen.append(label)
    return seen


def narrow_only(studies, cited_pmids=(), claim: str = "", spoken: bool = True) -> bool:
    """
    True when every study a verdict leaned on was run in a narrow group
    other than the claim's own. A general claim answered only from these is
    not answered: the honest verdict is that it depends who you are. A study
    in the group the claim is about is not narrow for that claim.

    `spoken` counts the groups the claim names in a reader's words
    (spoken_groups) as its own. Off only where code would raise a stamp on
    the strength of the reading, so that never moves (q20 1J).
    """
    cited = {str(p) for p in (cited_pmids or ())}
    own = claim_groups(claim) | (spoken_groups(claim) if spoken else set())
    used = [s for s in (studies or [])
            if not cited or str(s.get("pmid")) in cited]
    return bool(used) and all(population(s, claim) and population(s, claim) not in own
                              for s in used)


# ---------------------------------------------------------------------------
# The claim's condition, and whether the abstracts answer it
#
# A health claim often carries a condition: "but only if you're deficient",
# "if you have diabetes", "in children". The condition is the part a reader
# most wants settled, and it is also the part a model is quickest to wave
# away as untested, because answering it means reading the subgroup lines
# rather than the headline result.
#
# So the subgroup lines are found here, in code, and handed to the prompt as
# quoted sentences with their study numbers. A condition that an abstract
# reports on can then never be called untested: the sentence that reports on
# it is in the prompt, and `breakdown.contradictions` checks the answer
# against the same finding afterwards.
# ---------------------------------------------------------------------------

# (pattern on the claim, plain label, pattern on the abstract). The abstract
# side is wider than the claim side: a claim says "deficient" where a paper
# says "baseline 25(OH)D concentration".
CONDITIONS = [
    (r"\bdeficien\w*|\binsufficien\w*|\blow (?:levels?|status|in)\b",
     "people who start with low levels",
     r"baseline|25\(OH\)D|25-hydroxy|serum concentration|deficien|insufficien|"
     r"\bnmol/[lL]\b|\bng/m[lL]\b|low status"),
    (r"\bprediabet\w*", "people with prediabetes", r"prediabet"),
    (r"\btype [12] diabet|\bdiabet\w*", "people with diabetes", r"diabet|glycaem|glycem|HbA1c"),
    (r"\bobes\w*|\boverweight\b", "people who are overweight", r"obes|overweight|\bBMI\b"),
    (r"\bolder (?:adults?|people)\b|\belderly\b|\bover (?:the age of )?\d\d\b",
     "older adults", r"older adults|elderly|\baged \d\d|age subgroup|by age"),
    (r"\bpregnan\w*", "pregnant women", r"pregnan"),
    (r"\bchildren\b|\bkids\b|\bteenagers?\b",
     "children", r"children|paediatric|pediatric|adolescen|\bage\b"),
    (r"\bathletes?\b|\bresistance training\b|\bweight training\b|\bgym\b",
     "people who train", r"athlet|resistance training|trained|exercis"),
    (r"\bsmok\w*", "smokers", r"smok"),
    (r"\bwinter\b|\bseasonal\b", "winter", r"winter|season|latitude|sunlight"),
]

_CONDITIONS = [(re.compile(c, re.IGNORECASE), label, re.compile(a, re.IGNORECASE))
               for c, label, a in CONDITIONS]

# A sentence that reports on a subgroup rather than on everyone. "baseline"
# counts because that is how a trial names the status someone started in,
# which is exactly the shape of "only if you're deficient".
_SUBGROUP = re.compile(
    r"subgroup|stratifi|interaction|effect modif|\bbaseline\b|\bamong (?:those|"
    r"participants|people|patients)\b|\bin (?:those|participants|patients|people) "
    r"with\b|restricted to|confined to|greatest in|strongest in|larger in|"
    r"\bonly in\b|did not differ|no difference (?:by|between)|\bby age\b|"
    r"\bwhereas\b.*\bthose\b", re.IGNORECASE)


def conditions(claim: str) -> list[str]:
    """The conditions this claim carries, in plain words. Often empty."""
    found = []
    for pattern, label, _ in _CONDITIONS:
        if pattern.search(claim or "") and label not in found:
            found.append(label)
    return found


def _sentences(text: str) -> list[str]:
    """Abstract sentences. Rough on purpose: this is a search, not a render."""
    return [s.strip() for s in re.split(r"(?<=[.;])\s+(?=[A-Z0-9])", text or "")
            if s.strip()]


def subgroup_findings(studies, claim: str, limit: int = 6) -> list[dict]:
    """
    The sentences in these abstracts that report on a condition the claim
    carries. Each is {"study": n, "condition": label, "sentence": text}.

    Both halves have to be present in the same sentence: a subgroup marker
    and one of the condition's own words. "Protective effects were stronger
    in those with baseline 25(OH)D below 25 nmol/L" is a finding on the
    claim's condition; "25 trials were included" is not.
    """
    wanted = conditions(claim)
    if not wanted:
        return []
    out = []
    for i, study in enumerate(studies or [], 1):
        for sentence in _sentences(str(study.get("abstract") or "")):
            if not _SUBGROUP.search(sentence):
                continue
            for pattern, label, abstract_side in _CONDITIONS:
                if label not in wanted or not abstract_side.search(sentence):
                    continue
                out.append({"study": i, "condition": label,
                            "sentence": re.sub(r"\s+", " ", sentence)[:320]})
                break
            if len(out) >= limit:
                return out
    return out


def conditions_reported(studies, claim: str) -> list[str]:
    """Which of the claim's conditions the abstracts actually report on."""
    seen = []
    for hit in subgroup_findings(studies, claim, limit=40):
        if hit["condition"] not in seen:
            seen.append(hit["condition"])
    return seen


# ---------------------------------------------------------------------------
# How big is the effect, in words
#
# A verdict that prints "odds ratio 0.88" has told a reader who already knew
# what an odds ratio is. The number is the evidence, so it stays; this turns
# it into the sentence a person would say, and gives it a size label.
#
# The thresholds are here, in code, and they are relative change: how much
# the ratio moves away from 1. A ratio of 0.88 moves 12%, which is small; a
# ratio of 0.5 or 2.0 moves 50%, which is large. Epidemiology often calls a
# risk ratio under 1.5 "weak", which is the same judgement in other words.
# Fixed numbers rather than the model's adjective, so "small" means the same
# thing on every claim.
# ---------------------------------------------------------------------------

SMALL_BELOW = 0.20     # under 20% change either way
MODERATE_BELOW = 0.50  # 20% to 50%; at or above 50% is large

# Standardised mean differences are not ratios and have their own convention
# (Cohen): 0.2 small, 0.5 moderate, 0.8 large.
SMD_SMALL_BELOW = 0.5
SMD_MODERATE_BELOW = 0.8

# What the ratio is a ratio of, and the word a reader uses for it.
_RATIO_WORDS = [
    (r"odds ratios?|\bORs?\b|\baORs?\b", "odds"),
    (r"hazard ratios?|\bHRs?\b|\baHRs?\b", "risk over time"),
    (r"risk ratios?|relative risks?|\bRRs?\b|\baRRs?\b", "risk"),
    (r"incidence rate ratios?|\ba?IRRs?\b", "rate"),
    (r"rate ratios?", "rate"),
]

# "adjusted odds ratio 0.88", "OR, 0.88", "aOR = 0.88 (95% CI ...)". An
# abbreviation names a ratio only in capitals: "35 people or 80 adults" is
# not an odds ratio of 80, and reading it as one printed "7900% higher odds".
# "aOR" and "AOR", "aHR" and "AHR" are the adjusted ratios; "Hr" is not a
# ratio, and nor is "ARR", which usually means an absolute risk reduction.
# A number followed by a unit is a measure, not a ratio: "time in the OR was
# 45 minutes" is no odds ratio of 45. The number is read whole first, so
# "1.45 mg" is never read as a ratio of 1.
_NOT_A_MEASURE = (
    r"(?!\.?\d)\b(?!\s*%)(?!\s*(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|h|days?|d|weeks?|wks?"
    r"|months?|mos?|years?|yrs?|y|mg|g|kg|µg|mcg|ng|ml|mL|l|L|dL|cm|mm|m|km|lbs?|kcal|cal|IU|units?"
    r"|mmHg|mmol|µmol|nmol|pmol|beats|bpm|steps|points?|patients?|people|persons?|participants?"
    r"|adults?|children|subjects?|women|men|cases?|deaths?|studies|trials|cigarettes|drinks|servings?"
    r"|cups?|times a)\b)")
_RATIO = re.compile(
    r"\b(?:adjusted\s+|pooled\s+|summary\s+)?"
    r"(odds ratios?|hazard ratios?|risk ratios?|relative risks?|incidence rate ratios?|rate ratios?"
    r"|(?-i:[aA]?ORs?|[aA]?HRs?|a?RRs?|a?IRRs?))"
    r"[\s,:=]*(?:of\s+|was\s+)?(\d+(?:\.\d+)?)" + _NOT_A_MEASURE, re.IGNORECASE)

# The same figure with the outcome named in between: "the hazard ratio for
# heart and blood vessel deaths for each more 50 g of egg was 1.09". The gap
# may not carry a negation, a percent sign or a second ratio name, so "the
# hazard ratio was not given, but mortality was 1.09" does not match and the
# figure is always read against the nearest ratio it belongs to.
_RATIO_WAS = re.compile(
    r"\b(?:adjusted\s+|pooled\s+|summary\s+)?"
    r"(odds ratios?|hazard ratios?|risk ratios?|relative risks?|incidence rate ratios?|rate ratios?"
    r"|(?-i:[aA]?ORs?|[aA]?HRs?|a?RRs?|a?IRRs?))"
    r"(?:(?!\b(?:not|no|ratios?|unknown|unclear|unreported)\b)[^.;:=%]){1,90}?"
    r"\b(?:was|were)\s+(\d+(?:\.\d+)?)" + _NOT_A_MEASURE, re.IGNORECASE)

_SMD = re.compile(
    r"\b(?:standardi[sz]ed mean difference|SMD|Cohen's d)\s*"
    r"(?:was\s+|of\s+)?[,:=]?\s*(-?\d+(?:\.\d+)?)\b", re.IGNORECASE)

# "reduced infections by 12%", "a 47% reduction", "12% lower".
_PERCENT_CHANGE = re.compile(
    r"\b(?:reduc\w+|lower\w*|decreas\w+|increas\w+|rais\w+|higher|greater|fell|fall\w*|"
    r"drop\w*|rose|rise\w*|cut)\b[^.%]{0,30}?"
    r"(\d+(?:\.\d+)?)\s?%|\b(\d+(?:\.\d+)?)\s?%\s+(?:reduction|increase|lower|higher|"
    r"decrease|fewer|more)\b", re.IGNORECASE)

# "95%" in "95% confidence interval" is the interval's width, not an effect.
_INTERVAL = re.compile(r"\bC\.?I\.?\b|confidence interval|credible interval", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Whether a figure is a difference at all
#
# "An odds ratio of 0.99" is not "1% lower odds, a small effect" when its 95%
# interval runs from 0.92 to 1.06: the interval includes no effect at all, and
# the honest words are "no clear difference". The audit found exactly that
# sentence under "vaccines cause autism". So before a figure is sized, its
# interval is read, from the prose if the prose kept it and otherwise from the
# abstract the figure was copied from.
# ---------------------------------------------------------------------------

_NUM = r"[-\u2212]?\d+(?:\.\d+)?"
_SEP = r"\s*(?:to|\u2013|-|,|;)\s*"
# An interval in code's own plain words is still one: breakdown.JARGON prints
# "95% CI" and "confidence interval" as "likely range" ("0.79 with a likely
# range from 0.71 to 0.89").
_CI_NAME = r"(?:C\.?I\.?|confidence interval|credible interval|likely ranges?)"
_CI_PAIR = re.compile(_CI_NAME + r"\]?"
                      r"[\s,:=]*(?:of\s+|was\s+|from\s+)?[\(\[]?\s*(" + _NUM + ")" + _SEP
                      + "(" + _NUM + ")", re.IGNORECASE)
_BARE_PAIR = re.compile(r"^\s*[\(\[]\s*(" + _NUM + ")" + _SEP + "(" + _NUM + r")\s*[\)\]]")
_P_VALUE = re.compile(r"\bP\s*(=|>|\u2265|<|\u2264)\s*(0?\.\d+|1(?:\.0+)?)\b", re.IGNORECASE)
NOT_SIGNIFICANT = re.compile(
    r"\bnot (?:statistically )?significant(?:ly)?\b|\bnon-?significant\b|"
    r"\bno (?:statistically )?significant\b|\bdid not (?:significantly )?differ\b|"
    r"\bno (?:clear |significant |real )?difference\b|\bcould be chance\b", re.IGNORECASE)
_RATIO_BEFORE = re.compile(r"\b(?:(?-i:[aA]?ORs?|[aA]?HRs?|a?RRs?|a?IRRs?)|odds ratios?|hazard ratios?|"
                           r"risk ratios?|relative risks?|rate ratios?)\b", re.IGNORECASE)
_DIFF_BEFORE = re.compile(r"\b(?:W?MDs?|SMDs?|mean difference|difference|net|"
                          r"standardi[sz]ed mean difference|Hedges'? g|Cohen'?s d)\b",
                          re.IGNORECASE)


def _num(text: str) -> float:
    return float(text.replace("\u2212", "-"))


# The level an interval is given at: "95%", "90 percent", "99 per cent".
CONFIDENCE_LEVEL = re.compile(r"\b9[059]\s?(?:%|per ?cent\b)", re.IGNORECASE)
# What follows a number that is an interval's level, not a result.
_LEVEL_NEXT = re.compile(r"\s?(?:%|per ?cent\b)\s*(?:C\.?I\.?\b|confidence|credible|likely range)", re.IGNORECASE)


def _interval_after(text: str, start: int):
    """The (low, high) interval printed straight after a figure, or None."""
    window = text[start:start + 90]
    m = _BARE_PAIR.match(window) or _CI_PAIR.search(window)
    if not m:
        return None
    # The interval has to belong to this figure: another number in between
    # ("OR 0.88 and RR 1.2 (95% CI ...)") means it belongs to that one. Its
    # confidence level is not such a number, written "95%" or, as the plain
    # words print it, "95 percent".
    between = CONFIDENCE_LEVEL.sub("", window[:m.start(1)])
    if re.search(r"\d", re.sub(_CI_NAME + r".*", "", between,
                                flags=re.IGNORECASE | re.DOTALL)):
        return None
    return _num(m.group(1)), _num(m.group(2))


def _crosses(pair, null: float) -> bool:
    lo, hi = min(pair), max(pair)
    return lo <= null <= hi


def significance(text: str, figure: str) -> str | None:
    """
    "null" when this text reports the figure as no clear difference (its
    interval includes no effect, its p value is 0.05 or more, or its sentence
    says it was not significant), "clear" when its interval or p value rules
    that out, None when the text does not say or the figure is not a
    comparison. Only ratios and differences are judged: a group's own average
    has an interval too, and it says nothing about whether two groups differ.
    """
    t = str(text or "")
    bare = str(figure or "").lstrip("-\u2212")
    if not bare:
        return None
    # A figure is matched whole: "0" in "aged 0 to 95" is not the "0" of
    # "odds ratio 0.88" (a decimal part that is all zeros, "4" for "4.0",
    # still matches). And an interval's level ("95% confidence interval",
    # "95 percent CI") is not a result any figure is matched to.
    for m in re.finditer(r"(?<![\d.])[-\u2212]?" + re.escape(bare) + r"(?!\d|\.0*[1-9])", t):
        if _LEVEL_NEXT.match(t, m.end()):
            continue
        before = t[max(0, m.start() - 60):m.start()]
        if _RATIO_BEFORE.search(before):
            null = 1.0
        elif _DIFF_BEFORE.search(before):
            null = 0.0
        else:
            continue
        pair = _interval_after(t, m.end())
        if pair:
            return "null" if _crosses(pair, null) else "clear"
        pv = _P_VALUE.search(t[m.end():m.end() + 80])
        if pv:
            op, val = pv.group(1), float(pv.group(2))
            if op in ("=", ">", "\u2265") and val >= 0.05:
                return "null"
            if (op in ("<", "\u2264") and val <= 0.05) or (op == "=" and val < 0.05):
                return "clear"
        start = max(t.rfind(".", 0, m.start()), t.rfind("\n", 0, m.start())) + 1
        end = t.find(". ", m.end())
        if NOT_SIGNIFICANT.search(t[start:end if end > 0 else len(t)]):
            return "null"
    return None


NULL_EFFECT = {"label": "none", "plain": "no clear difference between the groups",
               "null": True}


def size_label(change: float) -> str:
    """small / moderate / large, from a relative change like 0.12."""
    change = abs(change)
    if change < SMALL_BELOW:
        return "small"
    if change < MODERATE_BELOW:
        return "moderate"
    return "large"


def _smd_label(d: float) -> str:
    d = abs(d)
    if d < SMD_SMALL_BELOW:
        return "small"
    if d < SMD_MODERATE_BELOW:
        return "moderate"
    return "large"


_RATIO_NAMES = [(r"a?ORs?", "odds ratio"), (r"a?HRs?", "hazard ratio"),
                (r"a?RRs?", "risk ratio"), (r"a?IRRs?", "incidence rate ratio")]


def _ratio_name(name: str) -> str:
    """"aOR" reads back as "odds ratio"; a spelled-out name is left as it is."""
    for pattern, full in _RATIO_NAMES:
        if re.fullmatch(pattern, name, re.IGNORECASE):
            return full
    return name.lower()


_RATIO_NAMED = re.compile(r"\b(?:odds ratios?|hazard ratios?|risk ratios?|relative risks?"
                          r"|incidence rate ratios?|rate ratios?|(?-i:[aA]?ORs?|[aA]?HRs?|a?RRs?|a?IRRs?))\b",
                          re.IGNORECASE)


def ratio_kinds(text: str) -> set[str]:
    """The kinds of ratio a text names ("odds ratio", "hazard ratio"...),
    abbreviations read only in capitals."""
    return {_ratio_name(m.group(0)).rstrip("s") for m in _RATIO_NAMED.finditer(str(text or ""))}


def ratio_kind(figure: str) -> str:
    """The kind of ratio an effect's figure is ("odds ratio 0.88" gives
    "odds ratio"), or "" when it is not a ratio."""
    m = _RATIO_NAMED.match(str(figure or ""))
    return _ratio_name(m.group(0)).rstrip("s") if m else ""


def _ratio_word(name: str) -> str:
    for pattern, word in _RATIO_WORDS:
        if re.fullmatch(pattern, name, re.IGNORECASE):
            return word
    return "risk"


# A ratio is read only when the number can be one. "HR" is also a heart
# rate, "RR" a respiratory rate and "OR" an operating room: "Mean HR was 72
# per minute" printed "about 7100% higher risk over time". So the number is
# no ratio when it is a rate per second, minute or hour (a heart or
# breathing rate; "OR 1.3 per day of use" is still a ratio), or when the abbreviation
# follows a word that makes it a measurement ("mean", "resting", "peak",
# "maximum", "heart rate (HR)"). Nor is any number above RATIO_BOUND: no
# pooled ratio reaches it (the largest in every saved answer is an odds
# ratio of 41.3), while heart rates sit above it, so a bare "HR 72" is a
# heart rate. Saying no size is safer than printing a wrong one.
RATIO_BOUND = 50.0
_PER_TIME = re.compile(
    r"\s*(?:(?:per|a|an|each|every)\s+|/\s*)(?:seconds?|secs?|s|minutes?|mins?|hours?|hrs?|h)\b"
    r"|\s*(?:beats|breaths|bpm)\b", re.IGNORECASE)
_MEASURE_BEFORE = re.compile(
    r"\b(?:mean|median|average|resting|peak|max(?:imum|imal)?|min(?:imum)?|baseline|target"
    r"|(?:heart|respiratory|breathing|pulse) rates?|operating (?:room|theatre)s?)\s*[(,:]?\s*$",
    re.IGNORECASE)


def _can_be_ratio(text: str, m) -> bool:
    if float(m.group(2)) > RATIO_BOUND or _PER_TIME.match(text, m.end(2)):
        return False
    if "ratio" in m.group(1).lower() or "relative" in m.group(1).lower():
        return True
    return not _MEASURE_BEFORE.search(text[max(0, m.start(1) - 40):m.start(1)])


def effect_size(text: str) -> dict | None:
    """
    The first effect this text reports, read as a size rather than a number.

    Returns {"label": "small"|"moderate"|"large", "plain": "about 12% lower
    odds", "figure": "odds ratio 0.88"} or None when there is no figure to
    read. Ratios first, because they are what these abstracts report; a bare
    percentage only counts when it is attached to a word like "reduced", so
    "95% confidence interval" and "25% of participants" are not read as
    effects.
    """
    t = str(text or "")

    m = next((x for x in [*_RATIO.finditer(t), *_RATIO_WAS.finditer(t)] if _can_be_ratio(t, x)), None)
    if m:
        name, value = m.group(1), float(m.group(2))
        pair = _interval_after(t, m.end())
        if value > 0 and pair and _crosses(pair, 1.0):
            return dict(NULL_EFFECT, figure=f"{_ratio_name(name)} {m.group(2)}")
        # A ratio of exactly 1 is no effect; 0 is a parse accident.
        if value > 0 and abs(value - 1.0) > 1e-9:
            word = _ratio_word(name)
            change = (1 - value) if value < 1 else (value - 1)
            direction = "lower" if value < 1 else "higher"
            pct = round(change * 100)
            return {"label": size_label(change),
                    "plain": f"about {pct}% {direction} {word}",
                    "figure": f"{_ratio_name(name)} {m.group(2)}"}

    m = _SMD.search(t)
    if m:
        d = float(m.group(1))
        pair = _interval_after(t, m.end())
        if pair and _crosses(pair, 0.0):
            return dict(NULL_EFFECT, figure=f"standardised mean difference {m.group(1)}")
        if abs(d) > 1e-9:
            return {"label": _smd_label(d),
                    "plain": f"a difference of {abs(d):g} standard deviations",
                    "figure": f"standardised mean difference {m.group(1)}"}

    m = _PERCENT_CHANGE.search(t)
    if m and not _INTERVAL.search(t[m.end():m.end() + 24]):
        pct = float(m.group(1) or m.group(2))
        if 0 < pct < 100:
            direction = ("lower" if re.search(
                r"reduc|lower|decreas|fewer|fell|fall|drop|\bcut\b",
                m.group(0), re.IGNORECASE) else "higher")
            return {"label": size_label(pct / 100),
                    "plain": f"about {round(pct)}% {direction}",
                    "figure": f"{m.group(1) or m.group(2)}%"}
    return None


# ---------------------------------------------------------------------------
# Indirect evidence
#
# Some claims have no study that measures the thing claimed. "Creatine causes
# hair loss" is one: the nearest evidence is a trial that measured DHT, a
# hormone linked to pattern baldness, in 20 rugby players. That is worth
# showing and worth labelling, because a reader who is told "creatine raises
# DHT" has not been told that creatine causes hair loss.
# ---------------------------------------------------------------------------

# How much of an abstract counts as "what this paper is about". A study states
# what it gave people and what it measured in its title, background, objective
# and methods. Further down are results and safety tables, where a word can
# appear for an unrelated reason: a trial of baricitinib for alopecia reports
# creatine phosphokinase among its lab values, and reading that as a study of
# creatine is how a paper about something else ends up in an answer.
SUBJECT_WINDOW = 700


# British spellings, read as American on both sides of a match. The main
# review on a question can be written in either: "Efficacy of homoeopathic
# treatment" did not count as about "homeopathic treatment", fell to the
# band of papers about neither half of the claim, and was dropped.
_US_SPELLING = [
    (r"\b(hom)oeo", r"\1eo"), (r"\boe(soph|str|dem)", r"e\1"), (r"(diarrh|dyspn|apn)oe", r"\1e"),
    (r"\bfoet", "fet"), (r"\bcoeliac", "celiac"), (r"(an|isch|leuk|sept)aem", r"\1em"),
    (r"\bhaem", "hem"), (r"\b(ortho)?paed", r"\1ped"), (r"\b(tum|behavi|col|lab)our", r"\1or"),
    (r"\b(fib|cent|lit)re(s?)\b", r"\1er\2"),
    (r"\b(randomi|organi|hospitali)s(ation|ed|e|ing)\b", r"\1z\2"),
]


def _us(text: str) -> str:
    for pattern, plain in _US_SPELLING:
        text = re.sub(pattern, plain, text, flags=re.IGNORECASE)
    return text


def _query_term(term: str) -> str:
    """A query term as a whole-word pattern that also takes its plural or
    singular: "abdominal exercise" finds "abdominal exercises", and
    "probiotics" finds "probiotic"."""
    word = re.escape(_us(term.strip()))
    if term.endswith("s") and not term.endswith("ss") and len(term) > 4:
        word = word[:-1]
    return r"\b" + word + r"(?:s|es)?\b"


def measures(study, terms_group: str) -> bool:
    """
    True when this paper is about the thing `terms_group` names: an OR-group
    from the query, matched against the title and the opening of the abstract.
    """
    terms = [t for t in re.split(r"\s+OR\s+", (terms_group or "").strip("() "))
             if len(t.strip()) > 2]
    if not terms:
        return True
    study = study or {}
    body = _us(f"{study.get('title') or ''}  "
               f"{str(study.get('abstract') or '')[:SUBJECT_WINDOW]}")
    return any(re.search(_query_term(t), body, re.IGNORECASE) for t in terms)


# Words in an outcome group that name no outcome on their own: "loss" in
# "hair loss", "risk" in "cancer risk", "blood" in "blood pressure".
_NOT_AN_OUTCOME = frozenset("""
    risk risks loss losses level levels health effect effects rate rates change changes
    symptom symptoms function functions quality disease diseases disorder disorders outcome
    outcomes score scores status severity incidence prevalence reduction increase decrease
    improvement performance total mean body human people adult adults child children acute
    chronic severe mild high higher lower daily general overall condition conditions problem
    problems event events common upper lower blood test tests measure measures marker markers
    complicated complication complications related associated induced from with patients
    """.split())
_STEM_END = re.compile(r"(?:ness|ings?|ed|(?<![siu])s)$")
# An abstract can name the outcome in other words than the query did:
# "heart" as "cardiovascular", "blood sugar" as "glucose". A study that
# uses any word of the family has said something about that outcome.
_OUTCOME_KIN = [
    ("heart", "cardi", "coronary", "myocard", "cvd", "chd"),
    ("sugar", "glucose", "glyc", "insulin", "hba1c", "diabet"),
    ("cancer", "tumor", "neoplas", "carcino", "oncolog", "malignan", "lymphoma", "leuk",
     "melanoma", "sarcoma"),
    ("kidney", "renal", "nephr", "stone", "calculi", "lithiasis"),
    ("liver", "hepat"),
    ("stroke", "cerebrovascular"),
    ("weight", "obes", "adipos", "bmi", "body mass", "fat"),
    ("sleep", "insomnia"),
    ("depress", "mood"),
    # Stress is reported as anxiety, or as tension on a mood scale.
    ("stress", "anxi", "tension"),
    # Hyperactivity is measured as behaviour, on a rating scale.
    ("hyperactiv", "adhd", "behavio"),
    ("memory", "cognit", "dementia"),
    ("skin", "derma", "cutaneous"),
    ("hair", "alopecia", "bald"),
    ("bone", "fracture", "osteopor"),
    ("teeth", "tooth", "dental", "caries", "cavit"),
    ("pressure", "hypertens"),
    ("cholesterol", "lipid", "ldl", "hdl", "triglycer"),
    ("cold", "respiratory", "urti"),
    ("death", "mortality", "surviv"),
    ("autism", "asd"),
    ("inflammat", "crp", "c-reactive"),
]


def outcome_kin(stems: list[str]) -> list[str]:
    out = list(stems)
    for family in _OUTCOME_KIN:
        if any(s.startswith(f) or f.startswith(s) for s in stems for f in family):
            out += [f for f in family if f not in out]
    return out


def outcome_stems(group: str) -> list[str]:
    """
    The words of a query's outcome group that name the outcome, cut to a
    stem: "(hair loss OR alopecia OR baldness)" gives hair, alopecia, bald.
    """
    stems = []
    for word in re.findall(r"[a-z]+", _us(group or "").lower()):
        if len(word) < 4 or word in _NOT_AN_OUTCOME:
            continue
        stem = _STEM_END.sub("", word) if len(word) > 5 else word
        if len(stem) >= 4 and stem not in stems:
            stems.append(stem)
    return stems


def names_any(text: str, stems: list[str]) -> bool:
    """True when the text uses one of these stems as the start of a word."""
    text = _us(text or "")
    return any(re.search(r"\b" + re.escape(s), text, re.IGNORECASE) for s in stems)


def never_mentions(study, stems: list[str]) -> bool:
    """
    True when a study's title and whole abstract use none of these stems,
    so it cannot have measured that outcome. False when there is no
    abstract to read: absence there proves nothing.
    """
    abstract = str((study or {}).get("abstract") or "").strip()
    if not stems or not abstract or abstract.lower().startswith("(no abstract"):
        return False
    return not names_any(f"{study.get('title') or ''} {abstract}", outcome_kin(stems))


def indirect(study, outcome: str, surrogate: str) -> str | None:
    """
    The surrogate this study measured instead of the claim's outcome, or None
    when it measured the outcome itself. `surrogate` is the OR-group the
    query step named as the indirect route, so the label is the term the
    paper actually uses rather than a guess.
    """
    if not surrogate or measures(study, outcome):
        return None
    body = f"{study.get('title') or ''} {study.get('abstract') or ''}"
    for term in re.split(r"\s+OR\s+", surrogate.strip("() ")):
        term = term.strip()
        if len(term) > 2 and re.search(re.escape(term), body, re.IGNORECASE):
            return term
    return None


# The section of a structured abstract that says why a study was done, not
# what it did: it can name an outcome the study never went on to measure
# ("creatine is known to raise strength; we tested its effect on hair").
_BACKGROUND_HEAD = re.compile(r"(?i)^(?:backgrounds?|introduction|context|rationale|importance)$")
# A heading that says what a study did or found. An abstract whose only
# headings are a label ("UNLABELLED:") and its trial registration is, for
# reading, an abstract with no headings at all.
_FINDINGS_HEAD = re.compile(r"(?i)method|result|finding|conclusion|outcome|design|interpretation"
                            r"|measure|intervention|participant|patients|subjects|setting|data"
                            r"|search|selection|synthesis|analys")
# A background sentence that states the study's own aim ("We report on the
# safety of...", "the purpose was to determine..."). Some journals put the
# aim there, and an aim names what the study set out to measure.
_AIM_SENTENCE = re.compile(
    r"(?i)\b(?:we (?:report|aim|aimed|sought|examine|examined|investigate|investigated|assess|assessed"
    r"|evaluate|evaluated|test|tested|compare|compared|studied|hypothesi[sz]ed)"
    r"|th(?:is|e present) (?:study|trial|review|analysis|meta-analysis) (?:aim|examin|investigat|assess"
    r"|evaluat|test|compar|sought|was designed)"
    r"|(?:aim|purpose|objective|goal)s? (?:of (?:this|the present)|was|were|is|are)\b"
    r"|was designed to|(?:was|were) (?:tested|examined|assessed|evaluated|investigated|compared)\b)"
    r"|^to (?:determine|assess|evaluate|examine|investigate|test|compare|explore)\b")
# A heading that states the study's aim, whatever the journal calls it.
_AIM_HEAD = re.compile(r"(?i)^(?:objectives?|aims?|purposes?|goals?|aims? and objectives?"
                       r"|study objectives?)$")


# The headings under which a study reports what it found.
_FOUND_HEAD = re.compile(r"(?i)result|finding|conclusion|interpretation")


def other_outcomes(text: str, kin: list[str], skip: list[str] = ()) -> set[int]:
    """The outcome word families the text names that share no word with
    `kin` (a title about hair, for a claim about strength), as indexes into
    _OUTCOME_KIN. A family that shares a word with `skip`, the claim's
    subject, is the exposure, not another outcome ("sleep loss and word
    learning", for a claim about memory)."""
    near = lambda f, words: any(k.startswith(w) or w.startswith(k) for k in words for w in f)
    return {i for i, family in enumerate(_OUTCOME_KIN)
            if not near(family, kin) and not near(family, list(skip))
            and names_any(text, list(family))}


def measured_outcome(study, outcome: str, surrogate: str = "", subject: str = "") -> bool | None:
    """
    Whether a study with a structured abstract measured the claim's outcome.
    True when its title, or a section past the background, or a background
    sentence that states its aim, names the outcome, its kin or the declared
    stand-in. False only on a positive sign that the study is about another
    outcome: the background names the claim's outcome and nothing after it
    does, and the title or the stated aim and the results or conclusions
    both name the same outcome from another word family, one that is not
    the claim's subject (a hair trial whose background says creatine raises
    strength). A word missing proves nothing by itself, since a study can
    report its outcome by an instrument, an abbreviation or other words, so
    everything else is None and left to the model's reading. None too when
    this cannot be read: no outcome, an outcome also named in general words,
    no abstract, or no methods, results or conclusions heading.
    """
    stems = outcome_stems(outcome)
    abstract = str((study or {}).get("abstract") or "").strip()
    if not stems or not abstract or abstract.lower().startswith("(no abstract"):
        return None
    # An outcome named in general words as well ("health", "complications")
    # is met by any finding, so its absence in words proves nothing.
    if any(not outcome_stems(term) for term in re.split(r"\s+OR\s+", outcome.strip("() "))):
        return None
    text = " ".join(ln.strip() for ln in abstract.split("\n") if ln.strip())
    # A heading run into the sentence before it ("quality.Conclusions") is
    # given back its space, as conclusion() does.
    text = re.sub(r"(?<=[a-z0-9)][.])(?=[A-Z][a-z])", " ", text)
    if not _ANY_HEAD.match(text):
        return None
    heads = list(_ANY_HEAD.finditer(text))
    kept, aims, background, found, findings = [], [], [], [], False
    for i, m in enumerate(heads):
        body = text[m.end():heads[i + 1].start() if i + 1 < len(heads) else len(text)]
        name = re.sub(r"^\(\d\)\s*", "", m.group().strip()).rstrip(":").strip()
        if _BACKGROUND_HEAD.match(name):
            for sent in _SENTENCE.split(body):
                (aims if _AIM_SENTENCE.search(sent.strip()) else background).append(sent)
        else:
            kept.append(body)
            if _AIM_HEAD.match(name):
                aims.append(body)
            if _FOUND_HEAD.search(name):
                found.append(body)
            findings = findings or bool(_FINDINGS_HEAD.search(name))
    if not findings:
        return None
    title = str(study.get("title") or "")
    kin = outcome_kin(stems)
    read = f"{title} {' '.join(kept + aims)}"
    if names_any(read, kin):
        return True
    if surrogate:
        for term in re.split(r"\s+OR\s+", surrogate.strip("() ")):
            term = term.strip("() ").strip()
            if len(term) > 2 and re.search(re.escape(term), _us(read), re.IGNORECASE):
                return True
    if not names_any(" ".join(background), kin):
        return None
    skip = outcome_stems(subject)
    if other_outcomes(f"{title} {' '.join(aims)}", kin, skip) & other_outcomes(" ".join(found), kin, skip):
        return False
    return None


# How the chart's description counts each kind of study. The count follows
# `kind`, the same call that colours the shelf, so "human studies" is never a
# default bucket for whatever is left over.
KIND_COUNT_LABELS = {
    "strong": ("strong design", "strong designs"),
    "human": ("human study", "human studies"),
    "lab": ("animal or lab study", "animal or lab studies"),
    "weak": ("opinion or single case", "opinion or single cases"),
    "retracted": ("retracted paper", "retracted papers"),
}


def mix(studies) -> list[dict]:
    """
    The evidence bar: one segment per kind that actually occurs, with the
    share it takes. Kinds with no studies are dropped rather than drawn as
    zero-width slivers. Counted by `kind`, so an animal or lab paper is never
    called a human study.
    """
    studies = studies or []
    total = len(studies)
    if not total:
        return []
    counts = {k: 0 for k in KINDS}
    for s in studies:
        counts[kind(s)] += 1
    return [
        {"tier": k, "kind": k,
         "label": KIND_COUNT_LABELS[k][0 if counts[k] == 1 else 1],
         "count": counts[k], "percent": round(counts[k] * 100 / total)}
        for k in KINDS if counts[k]
    ]


def snapshot(studies, cited_pmids=()) -> dict:
    """
    The counts a reader can check us on, in the spirit of a research
    snapshot: how much was read, how much was actually used, what kind of
    designs were in it, and how recent they are.
    """
    studies = studies or []
    cited = {str(p) for p in (cited_pmids or ())}
    years = sorted(int(y) for y in (re.search(r"\b(?:1[89]|20)\d\d\b", str(s.get("year") or ""))
                                    for s in studies) if y for y in [y.group(0)])
    pooled = sum(1 for s in studies
                 if strongest_label(s.get("publication_types"))
                 in ("Meta-Analysis", "Network Meta-Analysis", "Systematic Review"))
    trials = sum(1 for s in studies
                 if strongest_label(s.get("publication_types"))
                 in ("Randomized Controlled Trial", "Controlled Clinical Trial",
                     "Clinical Trial"))
    bars = mix(studies)
    snap = {
        "read": len(studies),
        "relied_on": sum(1 for s in studies if str(s.get("pmid")) in cited),
        "pooled": pooled,
        "trials": trials,
        "registered": sum(1 for s in studies if s.get("data_banks")),
        # A strong design about something else, or one that tests nothing
        # in people, is not strong evidence here.
        "strong": sum(1 for s in studies
                      if shown_tier(s) == "strong"
                      and not s.get("off_topic") and not s.get("background")),
        "off_topic": sum(1 for s in studies if s.get("off_topic")),
        "background": sum(1 for s in studies
                          if s.get("background") and not s.get("off_topic")),
        # Why each background record is one, once each, in a fixed order:
        # the chart and the study list name the kinds that are there.
        "background_kinds": [k for k in (BG_LAB, BG_OPINION, BG_GUIDE, BG_NOT_TESTED,
                                       BG_RETRACTED, BG_NOTICE)
                             if any(background_why(s) == k for s in studies
                                    if not s.get("off_topic"))],
        "retracted": sum(1 for s in studies
                         if shown_tier(s) == "retracted"),
        "year_from": years[0] if years else None,
        "year_to": years[-1] if years else None,
        "mix": bars,
        # The shelf's key: only the cloths this set actually has, in legend
        # order, so the key never explains a colour that is not on the shelf.
        "kinds": [{"kind": k, "label": KIND_LABELS[k]} for k in KINDS
                  if any(kind(s) == k for s in studies)],
    }
    snap.update(_chart_words(snap))
    # The name of the study list's background group, worded here so the
    # server page and a streamed check say the same thing.
    snap["background_label"] = ("Background only: animal and lab studies"
                                if snap["background_kinds"] in ([], [BG_LAB])
                                else "Background only: not tests of this claim")
    return snap


# ---------------------------------------------------------------------------
# What the evidence shows about the claim
#
# The line under the chart used to end "so the evidence is strong". That was
# about the designs, not the claim: two meta-analyses showing that apple
# cider vinegar lowers blood sugar a little are strong evidence that it does
# not cure diabetes, and "strong" printed beside "Likely false" read as
# strong evidence for the cure. The level word still comes from the designs
# that were used (the meter's legend explains it), but the line now says
# what that evidence is evidence of: "Strong evidence of a small effect,
# not a cure", or with no size, "Strong evidence, and none of it shows a cure". Built here from facts the page already has (the stamp, the
# size of the effect, the claim's own words), so it costs no model call and
# a streamed check and a shared link cannot word it differently.
# ---------------------------------------------------------------------------

# What an absolute claim promises, as a noun for "not ...".
_PROMISES = [
    (re.compile(r"cur", re.IGNORECASE), "a cure"),
    (re.compile(r"revers", re.IGNORECASE), "a reversal"),
    (re.compile(r"prevent|protect|block", re.IGNORECASE), "complete prevention"),
    (re.compile(r"stop", re.IGNORECASE), "a complete stop"),
    (re.compile(r"eliminat|eradicat|rid of|wipe", re.IGNORECASE), "complete removal"),
    (re.compile(r"heal|fix", re.IGNORECASE), "a full fix"),
]


def level_word(studies, cited_pmids=()) -> str:
    """Strong, Moderate or Weak, from the designs of the studies used; ""
    when none were used. The same rule as the meter's legend."""
    cited = [s for s in studies or [] if s.get("pmid") in set(cited_pmids or ())]
    if not cited:
        return ""
    tiers = {shown_tier(s) for s in cited}
    if "strong" in tiers:
        return "Strong"
    if "moderate" in tiers:
        return "Moderate"
    return "Weak"


def observational_only(studies, cited_pmids=()) -> bool:
    """True when the strong designs used are all reviews of observational
    studies, so "strong" would describe the paperwork, not the evidence."""
    cited = set(cited_pmids or ())
    strong = [s for s in studies or [] if s.get("pmid") in cited
              and shown_tier(s) == "strong"]
    return bool(strong) and all(is_review(s) and design_rank(s) == "weaker" for s in strong)


INSUFFICIENT_LINE = "Too little evidence to rate this claim either way"


def evidence_line(verdict: str, studies, cited_pmids=(), claim: str = "",
                  effect_label: str | None = None, absolute: str = "",
                  comparative: bool = False, outcome: str = "",
                  stated: str | None = None, withheld: bool = False) -> str:
    """
    What the evidence used shows about the claim, as one short line with no
    full stop, or "" when nothing was used (the page says "no direct
    evidence" there). `absolute` is the claim's promise ("cure"), from
    breakdown.absolute_claim; `effect_label` is the breakdown's size label;
    `outcome` is the query's outcome group; `stated` is the lowest certainty
    the page's own prose already states (stated_certainty), and the line is
    never surer than it. `withheld` says the breakdown had a size the line
    may not carry (breakdown.line_label): the line then says no size at
    all. A false line names an effect ("a small effect, not a cure") only
    with a size; with none it says "and none of it shows a cure" for a claim
    that promises one, "against this claim" for any other.
    """
    level = level_word(studies, cited_pmids)
    # "Not enough evidence" over studies it did rely on (too thin to rate,
    # or only animal and lab work): the line says so rather than leave the
    # page to name the studies' designs ("Strong study designs") under it.
    if level and verdict == "insufficient":
        return INSUFFICIENT_LINE
    if not level or verdict not in ("true", "false", "complicated"):
        return ""
    # A pooled review is a strong design, but pooling case-control studies
    # does not make them trials: "Strong evidence of no clear effect" on
    # antiperspirants rested on case-control studies alone. When every strong
    # design used is a review of observational studies, the line says so.
    if level == "Strong" and observational_only(studies, cited_pmids):
        level = "Moderate"
    # A lead review that rates its own evidence says how sure it is in its
    # own words, and those words replace the one read off the designs: a
    # meta-analysis of low-certainty evidence is not "strong evidence".
    lead = lead_certainty(studies, cited_pmids, outcome)
    if lead:
        span = certainty_range(lead_review(studies, cited_pmids, outcome), outcome) or lead
        level = f"{span.capitalize()} certainty"
    cap = certainty_cap(studies, cited_pmids, comparative, outcome)
    # A review that puts the link down to other factors weakens the case for
    # the claim, not the case against it.
    if cap and lead != "very low" and not (verdict == "false" and cap == CONFOUNDED_REASON):
        level = "Low certainty"
    # A relied-on review that says its own evidence is held back by few or
    # small studies, or concludes it is not enough to tell, has said how sure
    # it is, and the line is no surer. Only ever lowers: a line already at
    # low or very low stays.
    cited = set(cited_pmids or ())
    if (line_certainty(level) not in ("low", "very low")
            and any(says_thin(s) or says_not_enough(s) for s in studies or [] if s.get("pmid") in cited)):
        level = "Low certainty"
    # One certainty for the whole page. The line is never surer than the
    # least sure thing the page already says: the lowest rating any review
    # it relied on gives its own evidence, or a certainty word in the prose
    # above it. The audit found one page saying "low certainty" in the short
    # answer, "Strong evidence" here and "moderate evidence" in the breakdown.
    # A review's own rating may lower the line, and then supplies the
    # "certainty" wording. The prose may only lower it, and in the line's own
    # design words: "low certainty" is a review's phrase, never the model's.
    # A floor equal to the level changes nothing.
    floor = lowest_review_certainty(studies, cited_pmids, outcome)
    now = line_certainty(level)
    if floor and now and _rank(floor) < _rank(now):
        level = f"{floor.capitalize()} certainty"
    now = line_certainty(level)
    if stated and now and _rank(stated) < _rank(now):
        word = _STATED_WORD[stated]
        if _rank(line_certainty(word)) < _rank(now):
            level = word
    size = effect_label if effect_label in ("small", "moderate", "large") else ""
    promise = next((noun for pattern, noun in _PROMISES if pattern.search(absolute or "")),
                   "what the claim promises") if absolute else ""
    if verdict == "true":
        return f"{level} evidence for this claim" + (f", a {size} effect" if size else "")
    if verdict == "false":
        if effect_label == "none":
            return f"{level} evidence of no clear effect"
        # "effect, not a cure" only with a size the line may carry: with no
        # size it would assert an effect nobody measured.
        if absolute and size:
            return f"{level} evidence of a {size} effect, not {promise}"
        # A claim that promises something absolute, with no size to carry:
        # the level is the studies' design, never strength against a cure
        # none of them tested, so the line says what they do not show.
        if absolute:
            return f"{level} evidence, and none of it shows {promise}"
        return f"{level} evidence against this claim"
    narrow = narrow_populations(studies, cited_pmids)
    if narrow and narrow_only(studies, cited_pmids, claim):
        return f"{level} evidence, but only in {', '.join(narrow)}"
    # Weak or low certainty evidence is the reason there is no plain answer,
    # so the line says "so"; "but" is for evidence sure enough that a reader
    # would expect one. "Low certainty evidence, but no plain yes or no"
    # read as a contradiction.
    joint = "so" if line_certainty(level) in ("low", "very low") else "but"
    if effect_label == "none":
        return f"{level} evidence of no clear effect, {joint} no plain yes or no"
    if size:
        return f"{level} evidence of a {size} effect, {joint} no plain yes or no"
    return f"{level} evidence, {joint} no plain yes or no"


# ---------------------------------------------------------------------------
# The chart's own words
#
# The evidence chart prints three sentences the reader can check: what it is
# based on, what else is true of the set, and, for a screen reader, the counts
# the bars are drawn from. All three are built here, once, so the server
# rendered page and a streamed check cannot word them differently.
# ---------------------------------------------------------------------------

def _n_things(count: int, singular: str, plural: str) -> str:
    return f"{count} {singular if count == 1 else plural}"


# How the chart's description names each kind of background record.
_BG_PLURAL = {"animal or lab": "animal or lab studies", "opinion piece": "opinion pieces",
              "product guide": "product guides", "not a test of this claim": "other papers"}


def _chart_words(snap: dict) -> dict:
    read = snap["read"]
    if not read:
        return {"summary": "", "facts": "", "described": ""}

    used = snap["relied_on"]
    summary = [f"Based on {_n_things(read, 'study', 'studies')}",
               f"{used} used for this verdict" if used
               else "none used for this verdict"]
    if snap["strong"]:
        summary.append(f"{snap['strong']} strong")

    facts = []
    if snap["pooled"]:
        facts.append(_n_things(snap["pooled"], "pooled analysis", "pooled analyses"))
    if snap["trials"]:
        facts.append(_n_things(snap["trials"], "trial", "trials"))
    if snap["registered"]:
        facts.append(f"{snap['registered']} registered in advance")
    if snap["retracted"]:
        facts.append(_n_things(snap["retracted"], "retracted paper", "retracted papers"))
    lab_only = snap.get("background_kinds", [BG_LAB]) in ([], [BG_LAB])
    if snap.get("background"):
        facts.append(f"{snap['background']} animal or lab, background only" if lab_only
                     else f"{snap['background']} background only")
    if snap.get("off_topic"):
        facts.append(f"{snap['off_topic']} off topic")
    if snap["year_from"]:
        span = (str(snap["year_from"]) if snap["year_from"] == snap["year_to"]
                else f"{snap['year_from']} to {snap['year_to']}")
        facts.append(f"published {span}")

    described = [f"{_n_things(read, 'study', 'studies')} read, "
                 f"{used} used for this verdict."]
    kinds = [_BG_PLURAL[k] for k in snap.get("background_kinds") or [] if k in _BG_PLURAL]
    if snap.get("background") and (lab_only or not kinds):
        described.append(f"{snap['background']} of them "
                         + ("an animal or lab study" if snap["background"] == 1
                            else "animal or lab studies")
                         + ", background only, never used for a claim about people.")
    elif snap.get("background"):
        said = kinds[0] if len(kinds) == 1 else ", ".join(kinds[:-1]) + " and " + kinds[-1]
        described.append(f"{snap['background']} of them background only, never used for "
                         f"this verdict, because they do not test the claim in people: {said}.")
    if snap.get("off_topic"):
        described.append(f"{snap['off_topic']} of them off topic for this claim.")
    if snap["mix"]:
        described.append("By study design: "
                         + ", ".join(f"{m['count']} {m['label']}"
                                     for m in snap["mix"]) + ".")
    described.append("One bar per study, in the order of the list of studies, "
                     "taller for a stronger kind of study.")
    return {"summary": " \u00b7 ".join(summary),
            "facts": " \u00b7 ".join(facts),
            "described": " ".join(described)}


# ---------------------------------------------------------------------------
# Numbers an abstract spells out
#
# "Forty-five resistance-trained males (ages 18-40 years)" is where the
# figure 45 comes from, and a verdict that writes "45 people" is quoting
# that abstract rather than inventing a number. The grounding rule compares
# digits to digits, so without this it deleted the true sentence and left
# the breakdown's "who was studied" line blank. Methods sections spell the
# count that opens a sentence, which is exactly the count worth printing.
# ---------------------------------------------------------------------------

_NUM_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90,
}
_SCALES = {"hundred": 100, "thousand": 1000}


def _fold(words: list[str]) -> int:
    """"forty", "five" -> 45. "two", "hundred", "and", "ten" -> 210."""
    total = part = 0
    for word in words:
        if word == "and":
            continue
        if word == "hundred":
            part = (part or 1) * 100
        elif word == "thousand":
            total += (part or 1) * 1000
            part = 0
        else:
            part += _NUM_WORDS[word]
    return total + part


def written_numbers(text) -> set[str]:
    """
    Every number this text spells in words, as digits.

    Only the whole run counts: "forty-five" yields 45 and not 40 or 5, so
    reading this set as permission never widens into permission to write a
    number the abstract does not claim. "and" continues a run only after a
    scale word, where it is part of the number rather than a conjunction.
    """
    found, run = set(), []

    def close():
        if run:
            value = _fold(run)
            if value:
                found.add(str(value))
        run.clear()

    for word in re.findall(r"[A-Za-z]+", str(text or "")):
        word = word.lower()
        if word in _NUM_WORDS or word in _SCALES:
            run.append(word)
        elif word == "and" and run and run[-1] in _SCALES:
            run.append(word)
        else:
            close()
    close()
    return found


# ---------------------------------------------------------------------------
# How sure the evidence is
#
# "Likely true" is a claim about the evidence as much as about the answer.
# The audit stamped it on ashwagandha from a review whose own abstract says
# "the certainty of the evidence was low", and on standing desks from trials
# of 27 to 56 office workers, two of them feasibility studies and one that
# compared two ways of using the desk with no group that went without. Each
# of those papers is real and each is cited correctly. None of them, or all
# of them together, can carry a confident yes. These read that off the
# records, so the cap does not depend on the model noticing it.
# ---------------------------------------------------------------------------

SMALL_TRIAL = 100

_PEOPLE = (r"(?:participants|adults|patients|subjects|individuals|people|persons|men|"
           r"women|children|adolescents|employees|workers|volunteers|students|athletes|"
           r"infants|smokers|residents|veterans|respondents|nurses|pairs|couples)")
_SKIP_BETWEEN = re.compile(r"\b(?:years?|months?|weeks?|days?|hours?|minutes?|mg|kg|g|ml|"
                           r"percent|times)\b", re.IGNORECASE)
_DIGIT_PEOPLE = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d+)\s+((?:[A-Za-z-]+\s+){0,3}?)"
                           + _PEOPLE + r"\b", re.IGNORECASE)
_WORD_PEOPLE = re.compile(r"\b((?:(?:" + "|".join(sorted(_NUM_WORDS, key=len, reverse=True))
                          + r"|hundred|thousand|and)[\s-]+)+)((?:[A-Za-z-]+\s+){0,3}?)"
                          + _PEOPLE + r"\b", re.IGNORECASE)
_N_EQUALS = re.compile(r"\b[nN]\s*=\s*(\d{1,3}(?:,\d{3})+|\d+)")
REVIEW_TYPES = ("Meta-Analysis", "Network Meta-Analysis", "Systematic Review")
TRIAL_TYPES = ("Randomized Controlled Trial", "Controlled Clinical Trial", "Clinical Trial")


def _text(study) -> str:
    return f"{study.get('title') or ''}. {study.get('abstract') or ''}"


def is_review(study) -> bool:
    return any(t.startswith(REVIEW_TYPES) for t in study.get("publication_types") or [])


_GUIDELINE_TYPES = ("Practice Guideline", "Guideline", "Consensus Development")


def narrative_review(study) -> bool:
    """A review PubMed tags only as a review: not pooled (REVIEW_TYPES), not
    a guideline, not a trial. It summarises others and measured nothing."""
    types = [str(t) for t in study.get("publication_types") or []]
    return (any(t.startswith("Review") for t in types) and not is_review(study)
            and not any(t.startswith(_GUIDELINE_TYPES + TRIAL_TYPES) for t in types))


def is_trial(study) -> bool:
    if is_review(study):
        return False
    return (any(t.startswith(TRIAL_TYPES) for t in study.get("publication_types") or [])
            or bool(re.search(r"\brandomi[sz]ed\b|\btrial\b", _text(study), re.IGNORECASE)))


def sample_size(study) -> int | None:
    """The most people this record says it enrolled, or None if it never says."""
    text = _text(study)
    found = []
    for m in _DIGIT_PEOPLE.finditer(text):
        if not _SKIP_BETWEEN.search(m.group(2)):
            found.append(int(m.group(1).replace(",", "")))
    for m in _WORD_PEOPLE.finditer(text):
        if not _SKIP_BETWEEN.search(m.group(2)):
            # "two groups of adults" is not a sample; nobody spells a
            # sample of under ten in words, so a small one is a count of
            # something else.
            found += [int(v) for v in written_numbers(m.group(1)) if int(v) >= 10]
    found += [int(n.replace(",", "")) for n in _N_EQUALS.findall(text)]
    return max(found) if found else None


_PILOT = re.compile(r"\bpilot\b|\bfeasibility\b|\bproof[- ]of[- ]concept\b", re.IGNORECASE)
_NO_CONTROL_SAID = re.compile(
    r"\bsingle[- ](?:arm|group)\b|\bone[- ]group\b|\bpre[- ]?(?:and[- ])?post\b|"
    r"\bpre-?test[- /]post-?test\b|\bbefore[- ]and[- ]after\b|\buncontrolled\b|"
    r"\bwithout (?:a )?control group\b|\bno control group\b", re.IGNORECASE)
_CONTROL_SAID = re.compile(
    r"\bcontrol|\bplacebo|\bsham\b|\busual care\b|\bstandard (?:care|practice|working)|"
    r"\bwait[- ]?(?:ing[- ])?list|\bno[- ](?:intervention|treatment|supplement)|"
    r"\buntreated\b|\bdelayed\b|\bat the end of\b|\bcross-?over\b|\bcomparison group\b|"
    r"\bvehicle\b|\bdummy\b|\bnothing\b|\bnon-?users?\b", re.IGNORECASE)
_INDUSTRY = re.compile(
    r"\bindustry[- ](?:funded|sponsored)\b|\b(?:funded|sponsored|supported) by\b[^.]{0,80}?"
    r"\b(?:Ltd|Inc|Pvt|GmbH|LLC|Pharma\w*|Laborator(?:y|ies)|Corporation|Co\.)", re.IGNORECASE)


def uncontrolled(study) -> bool:
    """
    A trial in which nobody went without the thing being tested: one group
    measured before and after, or two versions of the treatment compared
    with each other. It can show the versions differ; it cannot show the
    treatment beats doing nothing, which is what a randomised trial is
    usually taken to mean.
    """
    if not is_trial(study):
        return False
    text = _text(study)
    if _NO_CONTROL_SAID.search(text):
        return True
    return not _CONTROL_SAID.search(text)


# A review's own rating of its evidence, GRADE style, in the words it uses.
# "Quality" counts only beside "evidence": "more high-quality trials are
# needed" rates nothing. Lowest first, so a range reads as its low end.
CERTAINTY_LEVELS = ("very low", "low", "moderate", "high")
_LVL = r"(?:very[- ]low|low|moderate|high)"
_RATED = re.compile(
    rf"\b({_LVL})(?:[- ]to[- ]({_LVL}))?[- ](?:certainty|(?:quality|grade)(?=[- ](?:of[- ](?:the[- ])?)?evidence))\b|"
    rf"\b(?:(?:certainty|quality) of (?:the )?evidence|(?:overall|evidence) certainty) "
    rf"(?:was|is|were|ranged from|ranging from) (?:rated |judged |graded |considered |assessed )?"
    rf"(?:as )?(?:to be )?(?:being )?({_LVL})(?: to ({_LVL}))?\b|"
    rf"\bevidence (?:was|is|were) of ({_LVL}) (?:certainty|quality)\b|"
    rf"\bGRADE\W{{1,3}}({_LVL})\b|"
    # CINeMA, the GRADE of network meta-analyses, says "confidence": "confidence
    # in accordance with CINeMA was low for walking or jogging and very low for
    # other treatments". Bare "confidence was high" is not a rating (it can be
    # the participants'), so it counts only as confidence in the evidence,
    # findings or estimates, or with CINeMA or GRADE named in the clause.
    rf"\bconfidence (?:in|of) (?:the )?(?:evidence|findings|estimates?|results?|effect estimates?)"
    rf"(?: (?:in accordance with|according to|using|by|with|from) (?:the )?(?:CINeMA|GRADE)"
    rf"(?: approach| tool| framework)?)?,? (?:was|is|were|ranged from|ranging from) "
    rf"(?:rated |judged |graded |considered |assessed )?(?:as )?(?:to be )?({_LVL})"
    rf"(?:(?: to | for [^.;,]{{1,60}}? and )({_LVL}))?\b|"
    rf"\bconfidence (?:in accordance with|according to|using|by|with|from) (?:the )?(?:CINeMA|GRADE)"
    rf"(?: approach| tool| framework)?,? (?:was|is|were|ranged from|ranging from) "
    rf"(?:rated |judged |graded |considered |assessed )?(?:as )?(?:to be )?({_LVL})"
    rf"(?:(?: to | for [^.;,]{{1,60}}? and )({_LVL}))?\b|"
    rf"\b({_LVL})[- ]confidence in (?:the )?(?:evidence|findings|estimates?|results?)\b",
    re.IGNORECASE)
# Words that may stand before a CINeMA "confidence": anything else makes it
# someone's confidence ("participants' confidence", "patient confidence",
# "self-confidence"), not a rating of the evidence.
_BEFORE_CONFIDENCE = {"the", "overall", "our", "and", "with", "of", "in", "that", "but", "while",
                      "whereas", "cinema", "grade", "however", "evidence", "where", "which"}


def rated_matches(text: str):
    """_RATED's matches in `text`, without someone's own "confidence"."""
    for m in _RATED.finditer(text or ""):
        if m.group(0)[:10].lower() == "confidence":
            before = text[:m.start()]
            if before.endswith("-"):
                continue
            stripped = before.rstrip()
            if stripped and stripped[-1] not in ".;:(,[":
                word = re.search(r"([\w'\u2019-]+)$", stripped)
                if not word or word.group(1).lower() not in _BEFORE_CONFIDENCE:
                    continue
        yield m


_CLAUSE = re.compile(r"[()\[\]]|(?<=[.;])\s+|,\s+(?:but|whereas|while)\s+")

# Words an outcome group shares with every other outcome, so they say
# nothing about which one a sentence rates.
_GENERIC_OUTCOME = {
    "severe", "mild", "risk", "rate", "rates", "level", "levels", "outcome", "outcomes",
    "effect", "effects", "people", "adults", "children", "patients", "from", "with",
    "health", "total", "overall", "incidence", "prevalence", "symptoms"}


def _clauses(text: str) -> list[str]:
    """
    The abstract cut where one finding ends and the next begins, but never
    inside brackets: "measles was 95% after one dose (RR 0.05; 7 cohort
    studies; moderate certainty evidence)" is one finding, and its rating
    belongs with the word measles.
    """
    out, depth, start = [], 0, 0
    for m in _CLAUSE.finditer(text):
        mark = m.group()
        if mark in ("(", "["):
            depth += 1
        elif mark in (")", "]"):
            depth = max(0, depth - 1)
        elif depth == 0:
            out.append(text[start:m.start()])
            start = m.end()
    out.append(text[start:])
    return [c for c in out if c.strip()]


def _outcome_patterns(outcome: str) -> list[list]:
    """
    The outcome group as patterns, closest first: each term whole, then the
    word most of the terms share ("measles" in "severe measles OR measles
    complications OR hospitalization from measles"), so a review that says
    "preventing measles" is still read on the claim's outcome.
    """
    terms = [t for t in re.split(r"\s+OR\s+", (outcome or "").strip().strip("()"))
             if len(t.strip(' "()')) > 2]
    whole = [p for p in (_term_pattern(t) for t in terms) if p]
    if len(terms) < 2:
        return [whole]
    count: dict[str, int] = {}
    for t in terms:
        for w in set(re.findall(r"[a-z]{4,}", t.lower())) - _GENERIC_OUTCOME:
            count[w] = count.get(w, 0) + 1
    shared = [p for p in (_term_pattern(w) for w, n in count.items() if n * 2 >= len(terms)) if p]
    return [whole, shared]


def _ratings(study, outcome: str = "") -> tuple[list[str], list[str]]:
    """Every rating the review gives, and those of them on the claim's own
    outcome (empty when no finding names it)."""
    rated = []
    for clause in _clauses(_text(study)):
        levels = [_level(g) for m in rated_matches(clause) for g in m.groups() if g]
        if levels:
            rated.append((clause, levels))
    on_outcome = []
    for patterns in _outcome_patterns(outcome):
        on_outcome = [lvl for clause, levels in rated
                      if any(p.search(clause) for p in patterns) for lvl in levels]
        if on_outcome:
            break
    return [lvl for _, levels in rated for lvl in levels], on_outcome


def _level(word: str) -> str:
    return re.sub(r"[- ]", " ", word.lower())


def _rank(level: str) -> int:
    return CERTAINTY_LEVELS.index(level)


def review_certainty(study, outcome: str = "", strict: bool = False) -> str | None:
    """
    The certainty a review gives its own evidence ("very low", "low",
    "moderate" or "high"), or None when it states none. A review often rates
    each outcome on its own ("moderate certainty that zinc does not prevent
    colds; low certainty that it shortens them"), so when `outcome` (the
    query's outcome group) is given, the findings that name it decide, and
    every rating counts only when none do. The lowest one stands: a review is
    never read as surer than its least sure word on the question.

    A `strict` reading, the one that can lower a verdict, needs the review to
    rate it low and nowhere higher: a review that finds moderate certainty
    that vaccination prevents measles, and low certainty for the narrower
    question of a dose given after exposure, has not rated its evidence that
    vaccination prevents measles low.
    """
    if not is_review(study):
        return None
    every, on_outcome = _ratings(study, outcome)
    levels = on_outcome or every
    if not levels:
        return None
    if strict and max(levels, key=_rank) not in ("low", "very low"):
        return None
    return min(levels, key=_rank)


def certainty_range(study, outcome: str = "") -> str | None:
    """The review's ratings on the question, in its own words, lowest to
    highest: "low", or "low to moderate" when it gives both."""
    if not is_review(study):
        return None
    every, on_outcome = _ratings(study, outcome)
    levels = on_outcome or every
    if not levels:
        return None
    low, high = min(levels, key=_rank), max(levels, key=_rank)
    return low if low == high else f"{low} to {high}"


def certainty_on_outcome(study, outcome: str = "") -> bool:
    """True when the review rates the claim's own outcome by name."""
    return is_review(study) and bool(_ratings(study, outcome)[1])


def lead_review(studies, cited_pmids=(), outcome: str = ""):
    """The first review used for the verdict that rates its own evidence
    at all, in the order the studies were ranked, or None."""
    cited = set(cited_pmids or ())
    return next((s for s in studies or []
                 if s.get("pmid") in cited and review_certainty(s, outcome)), None)


def lead_certainty(studies, cited_pmids=(), outcome: str = "",
                   strict: bool = False) -> str | None:
    """
    The certainty the lead review states: the first review used for the
    verdict that rates its own evidence at all, in the order the studies
    were ranked. None when no review used states one.
    """
    # A strict reading the lead review cannot give is not handed to the next
    # review down.
    lead = lead_review(studies, cited_pmids, outcome)
    return review_certainty(lead, outcome, strict) if lead else None


# ---------------------------------------------------------------------------
# One certainty per page
#
# A result page states how sure it is in three places: the short answer and
# the breakdown (the model's words) and the evidence line (code's words).
# The audit found all three disagreeing on one page. The rule, in code: the
# page's certainty is the lowest of (a) the level read off the designs, (b)
# the lowest rating any relied-on review gives its own evidence, and (c) any
# certainty the prose itself states. The evidence line is worded from that
# level, and any certainty phrase in the prose that is surer than it is
# rewritten down to it. Nothing is ever rewritten upwards, and a phrase that
# is negated ("no high-quality evidence") is neither counted nor touched.
# ---------------------------------------------------------------------------

_DESIGN_LEVEL = {"strong": "high", "moderate": "moderate", "weak": "low"}
# The design word the line uses for a level the prose states.
_STATED_WORD = {"high": "Strong", "moderate": "Moderate", "low": "Weak", "very low": "Weak"}
# "Strong evidence", "moderate evidence", "weak evidence": the design words
# the evidence line itself uses, said in prose.
_PLAIN_STATED = re.compile(r"(?<![\w-])(weak|moderate|strong)\s+(evidence)\b", re.IGNORECASE)
_NEGATED_STATED = re.compile(
    r"\b(?:no|not|nor|without|lacks?|lacking|lack of|little|never|absence of|"
    r"isn[’']t|aren[’']t|wasn[’']t|weren[’']t)\s+(?:\w+\s+){0,2}$",
    re.IGNORECASE)


def lowest_review_certainty(studies, cited_pmids=(), outcome: str = "") -> str | None:
    """The lowest rating any review the verdict relied on gives its own
    evidence on this outcome (review_certainty), or None when none rates it."""
    cited = set(cited_pmids or ())
    levels = [review_certainty(s, outcome) for s in studies or [] if s.get("pmid") in cited]
    levels = [x for x in levels if x]
    return min(levels, key=_rank) if levels else None


def _stated_spans(text: str) -> list[tuple[int, int, str, str]]:
    """
    Every certainty a piece of prose states, as (start, end, level, kind):
    the span is the level words themselves, or for a range ("low to
    moderate certainty") both ends; `kind` is "rated" for the review words
    ("low certainty", "certainty of evidence was low") and "plain" for the
    design words ("moderate evidence"). Negated phrases are left out.
    """
    text = text or ""
    out = []
    for m in rated_matches(text):
        if _NEGATED_STATED.search(text[max(0, m.start() - 40):m.start()]):
            continue
        if _NOT_YET.search(_sentence_around(text, m.start(), m.end())):
            continue
        spans = [m.span(i) for i, g in enumerate(m.groups(), 1) if g]
        levels = [_level(g) for g in m.groups() if g]
        if spans:
            out.append((spans[0][0], spans[-1][1], min(levels, key=_rank), "rated"))
    for m in _PLAIN_STATED.finditer(text):
        if _NEGATED_STATED.search(text[max(0, m.start() - 40):m.start()]):
            continue
        if _NOT_YET.search(_sentence_around(text, m.start(), m.end())):
            continue
        if any(a <= m.start() < b for a, b, _, _ in out):
            continue
        out.append((m.start(1), m.end(1), _DESIGN_LEVEL[m.group(1).lower()], "plain"))
    return sorted(out)


def stated_certainty(*texts) -> str | None:
    """The lowest certainty any of these texts states, or None."""
    levels = [lvl for t in texts for _, _, lvl, _ in _stated_spans(str(t or ""))]
    return min(levels, key=_rank) if levels else None


def line_certainty(line: str) -> str | None:
    """The certainty an evidence line (or its level word) states, read at
    its low end: "Low to moderate certainty ..." is low, "Strong
    evidence ..." is high. None when it states none."""
    head = (line or "").strip().lower()
    for level in sorted(CERTAINTY_LEVELS, key=len, reverse=True):
        if head.startswith(level + " certainty") or head.startswith(level + " to "):
            return level
    word = head.split(" ", 1)[0]
    return _DESIGN_LEVEL.get(word)


# A certainty phrase cap_certainty leaves alone: one a study or review is
# credited with, and one about evidence that does not exist yet ("more
# high-quality evidence is needed", "a larger trial would give strong
# evidence").
_ATTRIBUTED = re.compile(
    r"\bstud(?:y|ies) \d|\bauthors?\b|\bGRADE\b|\bCINeMA\b|\brated\b|\bgraded\b|\bjudged\b|"
    r"\baccording to\b|\b(?:review|trial|meta-?analysis|study)s? (?:\w+ )?(?:found|finds|reported|reports|"
    r"rated|rates|concluded|concludes|says|said|states|stated|describes|described|called)\b",
    re.IGNORECASE)
_NOT_YET = re.compile(
    r"\b(?:more|larger|further|better|additional|bigger|longer|new)\b[^.]{0,60}?\b(?:needed|required)\b|"
    r"\bneeded\b|\bwould\b|\bcould\b|\bmight\b", re.IGNORECASE)


def _sentence_around(text: str, start: int, end: int) -> str:
    a = max(text.rfind(". ", 0, start), text.rfind("? ", 0, start), text.rfind("! ", 0, start))
    b = min([i for i in (text.find(". ", end), text.find("? ", end), text.find("! ", end)) if i >= 0]
            or [len(text)])
    return text[a + 1 if a >= 0 else 0:b + 1]


def cap_certainty(text: str, level: str | None) -> str:
    """
    `text` with every certainty phrase surer than `level` rewritten down to
    it, but only where the prose speaks for itself about the body of
    evidence: "moderate certainty" becomes "low certainty", "strong
    evidence" becomes "weak evidence", a range collapses to the one level.
    Left exactly as they were: phrases at or below `level`, negated phrases,
    any phrase in a sentence that credits a study, review or trial, and any
    phrase about evidence still to come ("more high-quality evidence is
    needed", "would").
    """
    if not text or not level or level not in CERTAINTY_LEVELS:
        return text or ""
    out, last = [], 0
    for start, end, stated, kind in _stated_spans(text):
        span = text[start:end]
        # A range is surer than `level` when its top end is.
        top = max((_level(x) for x in re.findall(r"very[- ]low|low|moderate|high", span, re.I)),
                  key=_rank, default=stated)
        if _rank(top) <= _rank(level):
            continue
        sentence = _sentence_around(text, start, end)
        # A bracketed citation is where a sentence comes from, not who it
        # credits the certainty to.
        bare = re.sub(r"\([^)]*\)", " ", sentence)
        if _ATTRIBUTED.search(bare) or _NOT_YET.search(bare):
            continue
        new = _STATED_WORD[level].lower() if kind == "plain" else level
        if span[:1].isupper():
            new = new[:1].upper() + new[1:]
        out.append(text[last:start] + new)
        last = end
    out.append(text[last:])
    return "".join(out)


def trial_caveats(study) -> list[str]:
    """What keeps one primary study from carrying a confident answer alone."""
    if is_review(study):
        return []
    out = []
    n = sample_size(study)
    if _PILOT.search(_text(study)):
        out.append("a pilot or feasibility study")
    elif n is not None and n < SMALL_TRIAL:
        out.append(f"small, {n} people")
    if uncontrolled(study):
        out.append("no untreated comparison group")
    if _INDUSTRY.search(_text(study)):
        out.append("funded by the maker")
    return out


# A review that says its own link is likely not the thing itself: "many
# confounding factors, in particular lifestyle, genetic, and socioeconomic
# associations with wine drinking, which likely explain much of the
# association". Only a plain statement counts: "residual confounding cannot
# be excluded" is the caveat every cohort review carries, and says nothing
# about how much of the link it explains.
_CONFOUNDED = re.compile(
    r"\bconfound\w*[^.]{0,160}?\b(?:likely|largely|probably|mostly)\s+(?:explain|account)\w*|"
    r"\b(?:likely|largely|probably|mostly)\s+(?:explained|accounted for|due to|driven)\s+"
    r"(?:by\s+)?(?:residual\s+)?(?:confound\w*|lifestyle|other factors|socioeconomic)",
    re.IGNORECASE)


def confounded(study) -> bool:
    """A systematic review or meta-analysis that says its link is likely
    explained by lifestyle or other factors rather than the thing itself."""
    return is_review(study) and bool(_CONFOUNDED.search(_text(study)))


# A review that says its own evidence is thin: "the current evidence base is
# constrained by few RCTs, small sample sizes", "limited by the small number
# of included trials". Three things in one sentence: the evidence (or the
# data, the findings, the studies), a word that it is held back, and the
# reason being few studies or small ones. A review's own word that its
# evidence is thin is a rating of it, though not in GRADE's words.
_THIN_SUBJECT = re.compile(r"\b(?:evidence|data|literature|findings|results|conclusions?|studies|trials)\b",
                           re.IGNORECASE)
_THIN_HELD = re.compile(r"\b(?:limit(?:s|ed|ing)?|constrain(?:s|ed)?|hamper(?:s|ed)?|weaken(?:s|ed)?|"
                        r"restrict(?:s|ed)?|undermin(?:es|ed))\b", re.IGNORECASE)
_THIN_REASON = re.compile(
    r"\b(?:few|small number of|limited number of|low number of|paucity of|scarcity of|lack of)\s+"
    r"(?:[\w-]+\s+){0,3}?(?:RCTs?|trials?|studies)\b|"
    r"\bsmall(?:er)?\s+(?:sample(?:\s+size)?s?|trials|studies|cohorts)\b|"
    r"\bsample sizes?\s+(?:were|was|are|is)\s+(?:\w+\s+)?small\b", re.IGNORECASE)
_THIN_NOT = re.compile(r"\bnot\s+(?:\w+\s+)?(?:limited|constrained|hampered|restricted)\b", re.IGNORECASE)


def says_thin(study) -> bool:
    """True when a review says its own evidence is held back by few
    studies or small ones (_THIN_REASON), in one sentence that names the
    evidence and says it is limited."""
    if not is_review(study):
        return False
    for sentence in _SENTENCE.split(" ".join(str(study.get("abstract") or "").split())):
        if (_THIN_SUBJECT.search(sentence) and _THIN_HELD.search(sentence)
                and _THIN_REASON.search(sentence) and not _THIN_NOT.search(sentence)):
            return True
    return False


# A review that concludes its evidence is not enough to tell: "There is
# insufficient clinical trial evidence", "have not here been shown to provide
# benefits", "has not been established". Read in its conclusion only, so a
# result line about one minor outcome is not taken for the review's answer.
_NOT_ENOUGH = re.compile(
    r"\b(?:insufficient|inadequate|not enough|too little|inconclusive)\s+(?:[\w-]+\s+){0,3}?evidence\b"
    r"|\bevidence\s+(?:[\w-]+\s+){0,4}?(?:is|was|remains|are|were)\s+(?:\w+\s+)?"
    r"(?:insufficient|inadequate|inconclusive|lacking|not enough)\b"
    r"|\b(?:have|has)\s+not\s+(?:\w+\s+){0,2}?been\s+(?:shown|established|demonstrated|proven)\b"
    r"|\bno\s+(?:(?:firm|definitive|reliable|clear)\s+)?conclusions?\s+(?:can|could)\s+be\s+drawn\b"
    r"|\bunable\s+to\s+draw\s+(?:any\s+)?(?:firm\s+|definitive\s+)?conclusions?\b", re.IGNORECASE)


# Words that say not enough only where no clause of the conclusion states a
# result: "uncertain whether", "unclear whether", "too limited to", "too few
# trials to". The result check (_reports_finding) always wins over them.
_UNSURE = re.compile(
    r"\b(?:uncertain|unclear)\s+(?:whether|if)\b|\btoo\s+(?:limited|sparse|scarce)\s+to\b|"
    r"\btoo\s+few\s+(?:[\w-]+\s+){0,3}?to\b", re.IGNORECASE)


def says_not_enough(study) -> bool:
    """True when a review's own conclusion says its evidence is not enough
    to tell (_NOT_ENOUGH), or says it is unsure (_UNSURE) and no clause of
    it states a result."""
    if not is_review(study):
        return False
    said = conclusion(study)
    return bool(_NOT_ENOUGH.search(said)
                or (_UNSURE.search(said) and not _reports_finding(study)))


# A conclusion clause that reports a result, in the plain language results
# are reported in: a change ("reduced falls", "may shorten colds", "probably
# reduces"), a comparison ("superior to sham", "fewer infections"), an
# association, or a plain null ("had no effect in adults", "no difference").
# A hedged result is still a result. Not a result: a clause that only says
# the evidence is not enough (_NOT_ENOUGH) or that it is unknown whether
# something works, or that names a mere possibility (_NO_RESULT).
_FINDING = re.compile(
    r"\b(?:reduc\w*|lower(?:s|ed|ing)?|improv\w*|increas\w*|rais(?:es|ed|ing)|decreas\w*|"
    r"shorten\w*|prevent(?:s|ed|ing)?|benefits?|benefited|beneficial|effective|ineffective|"
    r"efficacious|helped|eased|relieved|protect(?:s|ed|ive)?|worsen\w*|halved|doubled|"
    r"superior|inferior|better|worse|outperform\w*|fewer|"
    r"associated\s+with|linked\s+(?:with|to)|"
    r"no\s+(?:\w+\s+){0,2}?(?:effects?|differences?|benefits?|changes?|associations?|improvements?|"
    r"reductions?)|(?:did|does|do)\s+not\s+(?:\w+\s+)?(?:differ|change|affect|work|help)\w*)\b",
    re.IGNORECASE)
_NO_RESULT = re.compile(
    r"\b(?:uncertain|unclear|unknown|not\s+known)\s+(?:whether|if)\b|\binsufficient\s+evidence\s+to\b|"
    r"\bpossibl[ey]\b|\bpotential(?:ly)?\b|\btoo\s+(?:limited|sparse|scarce|few)\b", re.IGNORECASE)
# A conclusion is read clause by clause: a full stop, ";", ", and", ", but",
# ", while" and the like turn it, and a result in any clause keeps the result.
_CLAUSE_TURN = re.compile(r"[.;]\s+|;|,\s+(?:and|but|whereas|although|while|though|yet)\s+|\s+but\s+",
                          re.IGNORECASE)


def _reports_finding(study) -> bool:
    """True when a review's conclusion reports a result in a clause that
    does not say the evidence is not enough: "Higher doses reduced falls,
    but a benefit of lower doses has not been established". Its "not
    enough" is then about one group, dose, duration or side outcome, and
    the answer can depend on it."""
    for clause in _CLAUSE_TURN.split(conclusion(study)):
        if (clause.strip() and not _NOT_ENOUGH.search(clause) and not _NO_RESULT.search(clause)
                and _FINDING.search(clause)):
            return True
    return False


def too_thin(studies, cited_pmids=()) -> str:
    """
    Why the evidence a "complicated" rests on is too thin to say what the
    answer depends on, in words for the reader that are true of this check,
    or "". Two ways: every relied-on review that states a conclusion says
    its evidence is not enough, or is held back by few or small studies
    (says_thin), and reports no result of its own (_reports_finding), and
    no relied-on trial that is neither small, a pilot nor uncontrolled
    stands beside them (trials count as evidence); or
    there is no relied-on review and the one study that says its size or
    design is a small, pilot or uncontrolled trial (the rest say neither).
    Several small trials can show where an effect holds and where it does
    not; one cannot.
    """
    cited = set(cited_pmids or ())
    used = [s for s in studies or [] if s.get("pmid") in cited]
    reviews = [s for s in used if is_review(s)]
    # A review citing a retracted paper is not top tier here: its result
    # never holds an answer up, but a doubt it states still counts. So one
    # that states no doubt is left out of the reviews heard below, and none
    # of them stops the one-small-study rule. Only ever lowers.
    concluded = [s for s in reviews if conclusion(s)
                 and not (demoted(s) and not (says_not_enough(s) or says_thin(s)))]
    if concluded and all((says_not_enough(s) or says_thin(s)) and not _reports_finding(s)
                         for s in concluded):
        solid = [s for s in used if is_trial(s)
                 and not [c for c in trial_caveats(s) if not c.startswith("funded")]]
        if solid:
            return ""
        one = len(concluded) == 1
        if all(says_not_enough(s) for s in concluded):
            return ("the review behind it says its own evidence is not enough to tell" if one else
                    "the reviews behind it say their own evidence is not enough to tell")
        if not any(says_not_enough(s) for s in concluded):
            return ("the review behind it says its evidence comes from few or small studies" if one else
                    "the reviews behind it say their evidence comes from few or small studies")
        return "the reviews behind it say their evidence is too little, or from too few or small studies, to tell"
    if [s for s in reviews if not demoted(s)]:
        return ""
    told = [s for s in used if not narrative_review(s) and not demoted(s)
            and (sample_size(s) is not None
                 or any(not t.startswith(IGNORE_PREFIXES) for t in s.get("publication_types") or []))]
    if len(told) == 1 and trial_caveats(told[0]):
        return "the only study behind it that reports its size or design is small, a pilot or uncontrolled"
    return ""


CONFOUNDED_REASON = ("the main review says lifestyle and other factors likely explain "
                     "much of the link")


def certainty_cap(studies, cited_pmids=(), comparative: bool = False,
                  outcome: str = "") -> str | None:
    """
    Why the evidence behind a "true" cannot carry it, in words for the
    reader, or None when it can. Two ways to fail: the lead review rates its
    own certainty on this outcome low or very low (`outcome` is the query's
    outcome group); or there is no cited review and every cited study is
    small, a pilot, funded by the maker, or (for a claim that something
    works, as against one that compares two things) has nobody who went
    without.
    """
    cited = [s for s in studies or [] if s.get("pmid") in set(cited_pmids or ())]
    if not cited:
        return None
    reviews = [s for s in cited if is_review(s)]
    if reviews:
        if any(confounded(s) for s in reviews):
            return CONFOUNDED_REASON
        lead = lead_certainty(studies, cited_pmids, outcome, strict=True)
        if lead in ("low", "very low"):
            return f"the review behind it rates the certainty of its own evidence as {lead}"
        # Every review relied on cites a retracted paper, and no trial that
        # is not small, a pilot or uncontrolled stands beside them: what is
        # left cannot carry a "true". Only ever lowers.
        if all(cited_retracted(s) for s in reviews) and not any(
                is_trial(s) and not demoted(s) and not trial_caveats(s) for s in cited):
            return RETRACTED_CAP_REASON
        return None
    solid, limited = [], []
    for s in cited:
        caveats = [c for c in trial_caveats(s)
                   if not (comparative and c == "no untreated comparison group")]
        # A study that says neither its size nor its design is not evidence
        # of weakness, and not evidence of strength either: it cannot carry
        # the answer, and it cannot be the reason to cap it.
        labelled = any(not t.startswith(IGNORE_PREFIXES)
                       for t in s.get("publication_types") or [])
        if caveats:
            limited.append(s)
        # A narrative review pools nothing and measured nothing itself: it is
        # never the strength. Its caveats count as any paper's do (above);
        # with none, like an unlabelled paper, it is in neither list.
        elif narrative_review(s):
            continue
        elif sample_size(s) is not None or labelled:
            solid.append(s)
    if solid or not limited:
        return None
    return "it rests on small, pilot or uncontrolled studies"


# ---------------------------------------------------------------------------
# Which design outranks which
#
# A randomized trial, or a review that pools only randomized trials, is the
# fair test of whether a thing causes an outcome: chance decides who gets
# it. An observational study, a survey, or a review of them can only show
# that the two go together, and an animal or lab study shows what happens
# in animals or a dish. When the two tiers point opposite ways the verdict
# follows the trials (verdict.py), and says the weaker studies disagree.
# ---------------------------------------------------------------------------

_RANDOMIZED = re.compile(r"(?i:\brandomi[sz]ed\b)|\bRCTs?\b")
_OBSERVED = re.compile(
    r"\bobservational\b|\bcohorts?\b|\bcase[- ]control\b|\bcross[- ]sectional\b|"
    r"\bsurveys?\b|\bquestionnaires?\b|\bregistry\b|\bregistries\b|\becological\b",
    re.IGNORECASE)
_SURVEYED = re.compile(r"\bsurveys?\b|\bquestionnaires?\b|\bsurveyed\b", re.IGNORECASE)


def design_rank(study) -> str:
    """
    "trial" for a randomized trial or a review of randomized trials only;
    "weaker" for an observational study, a survey, a review of those, or an
    animal or lab study; "" for anything that is neither or both (a review
    that mixes the designs, a narrative review, a record that never says).
    """
    if preclinical(study):
        return "weaker"
    # A gate reader: a review flagged as citing a retracted paper ranks
    # exactly as it did before the flag existed (see shown_tier).
    text = _text(study)
    rct = bool(_RANDOMIZED.search(text))
    seen = bool(_OBSERVED.search(text))
    types = study.get("publication_types") or []
    if is_review(study):
        return "trial" if rct and not seen else "weaker" if seen and not rct else ""
    if any(t.startswith("Review") for t in types):
        return ""
    if "Randomized Controlled Trial" in types or (is_trial(study) and rct):
        return "trial"
    if "Observational Study" in types or seen:
        return "weaker"
    return ""


def weaker_kind(study) -> str:
    """A weaker study in a reader's words, plural, for "the ... that disagree"."""
    if preclinical(study):
        return "animal or lab studies"
    if is_review(study):
        return "reviews of observational studies"
    if _SURVEYED.search(_text(study)):
        return "surveys"
    return "observational studies"


# ---------------------------------------------------------------------------
# Protective practices and safety
#
# Some answers can hurt someone who acts on them. A verdict that steers a
# reader away from sunscreen, vaccination, pasteurization or a prescribed
# medicine, or that calls something safe, has to rest on a randomized trial
# or a major review that says so (verdict.py). These read the claim for
# which way it leans; the risk sentence is what the answer says plainly
# when the guard has to act.
# ---------------------------------------------------------------------------

_PRACTICES = (
    ("sunscreen", re.compile(r"\bsun ?screens?\b|\bsun ?blocks?\b|\bSPF\b", re.IGNORECASE), None,
     "Sun exposure without protection is a documented cause of skin cancer."),
    ("vaccination", re.compile(r"\bvaccin\w*|\bimmuni[sz]ations?\b|\bflu shots?\b", re.IGNORECASE),
     None, "Going without vaccination leaves people open to the diseases vaccines prevent."),
    ("pasteurization", re.compile(r"\bpasteuri[sz]\w*", re.IGNORECASE),
     re.compile(r"\braw milk\b|\bunpasteuri[sz]ed\b", re.IGNORECASE),
     "Raw milk can carry bacteria that pasteurization kills."),
    ("prescribed medicine", re.compile(r"\bprescri(?:bed|ptions?)\b|\bmedications?\b", re.IGNORECASE),
     None, "Stopping a prescribed medicine without a doctor's advice can be risky."),
)
_NOT_PRESCRIBED = re.compile(
    r"\b(?:herbal|natural|homeopathic|ayurvedic|traditional|alternative|folk)\b", re.IGNORECASE)
_PRACTICE_HARM = re.compile(
    r"\b(?:causes?|caused|causing|leads? to|linked to|triggers?|toxic|poison\w*|dangerous|"
    r"harmful|harms?|unsafe|damages?|weakens?|useless|unnecessary|pointless|overrated|scam|"
    r"ineffective|no need|not needed|(?:do(?:es)?n[\u2019']?t|do(?:es)? not|never|won[\u2019']?t) "
    r"(?:work|help|need|protect|prevent))\b", re.IGNORECASE)
# "Vaccines give babies autism", "Flu shots give you the flu": giving names
# a harm only when what is given is the disease itself: a disease follows
# within a few words, and none of the words before it is a word of
# protection ("give babies protection from measles", "give you immunity")
# or of less of it, the change words _FINDING and _PERCENT_CHANGE read as a
# result ("give you fewer infections", "less flu", "lower cancer rates").
# The diseases and harms a "gives" claim names; shared with denies_harm and
# safety_lines.plain_claim (a second condition beside the settled one).
HARM_WORDS = (r"autism|autistic|cancers?|diabetes|dementia|alzheimer[\w']*|infertility|illness(?:es)?|diseases?|"
              r"infections?|flu|influenza|covid\w*|polio|measles|seizures?|sids|allerg(?:y|ies)|asthma|adhd|"
              r"brain damage|paralysis|sickness|melanoma|poisoning")
_GIVES_HARM = re.compile(
    r"\b(?:giv(?:e|es|ing|en)|gave)\s+(?:(?!(?:protection|protect\w*|immunity|immune|resistance|defen[cs]es?|"
    r"against|from|shields?|fewer|less|lower\w*|reduc\w*|decreas\w*|smaller|shorter|milder|"
    r"prevent\w*)\b)[\w']+\s+){0,3}?"
    r"(?:" + HARM_WORDS + r")\b", re.IGNORECASE)
_PROTECTIVE_VERB = re.compile(
    r"\b(?:prevents?|protects?|reduces?|lowers?|cuts?|decreases?|stops?|blocks?|saves?)\b",
    re.IGNORECASE)
_THAN = re.compile(r"\b(?:than|instead of|rather than)\b", re.IGNORECASE)
# "Stopping your medication is safe": the subject is going without it.
_GOING_WITHOUT = re.compile(
    r"\b(?:stop(?:ping|s)?|quit(?:ting|s)?|skip(?:ping|s)?|giv(?:e|ing) up|com(?:e|ing) off|"
    r"go(?:ing)? off|avoid(?:ing|s)?|without|refus\w*|declin\w*|ditch\w*|no)\b", re.IGNORECASE)
_SAFE_CLAIM = re.compile(
    r"\b(?:is|are|it[\u2019']?s)\s+(?:completely |totally |perfectly |100% )?safe\b|\bharmless\b|"
    r"\bno side[- ]effects?\b|\brisk[- ]free\b|\bwon[\u2019']?t hurt\b|\bsafe to\b", re.IGNORECASE)


def protective_practice(claim: str) -> dict | None:
    """
    {"practice", "against", "risk"} when the claim is about one of the
    protective practices, else None. `against` is True when the claim leans
    away from the practice: "Vaccines cause autism", "Raw milk is healthier
    than pasteurized milk", "You don't need sunscreen in winter". The claim's
    subject is whatever it names first: "Raw milk causes illness" is a claim
    for pasteurization, not against it, and "Stopping your medication is
    safe" is about going without it.
    """
    claim = str(claim or "")
    for name, pattern, opposite, risk in _PRACTICES:
        m = pattern.search(claim)
        o = opposite.search(claim) if opposite else None
        if not (m or o):
            continue
        if name == "prescribed medicine" and _NOT_PRESCRIBED.search(claim):
            continue
        first = min(x.start() for x in (m, o) if x)
        than = _THAN.search(claim)
        on_practice = (bool(m) and m.start() == first and not (than and than.start() < m.start())
                       and not _GOING_WITHOUT.search(claim[:m.start()]))
        harm = _PRACTICE_HARM.search(claim) or _GIVES_HARM.search(claim)
        protect = _PROTECTIVE_VERB.search(claim)
        negative = bool(harm) and not (protect and protect.start() < harm.start())
        return {"practice": name, "against": negative if on_practice else not negative,
                "risk": risk}
    return None


# "Vaccines do not cause autism", "There is no link between vaccines and
# autism", "It is a myth that vaccines cause autism": a claim that itself
# denies the harm. protective_practice can read these as leaning against the
# practice (a harm word is there); a settled no must never be stamped on
# them, so the callers that would (the settled still open line, the firm
# label) ask this first. Narrow on purpose: a negation counts only right
# before a harm word, or as "no link", "no evidence", "myth" and the like,
# so "Vaccines don't work" and "You don't need sunscreen" stay claims
# against the practice.
_DENIES_HARM = re.compile(
    # a negation, or "unlikely to", right before a cause word ("do not cause",
    # "can't give", "never cause", "unlikely to cause")
    r"\b(?:(?:do(?:es)?|did|could|would|wo|ca|is|are|was|were)n[\u2019']?t|"
    r"(?:do(?:es)?|did|could|would|will|can|is|are|was|were)\s+not|cannot|never|not|"
    r"(?:un|not )likely to)\s+"
    r"(?:\w+\s+)?(?:cause[sd]?|causing|lead(?:s|ing)? to|led to|give[sn]?|gave|trigger(?:s|ed)?|"
    r"linked|connected|associated|tied|related|responsible|a cause)\b"
    r"|\bno\s+(?:\w+\s+)?(?:links?|connections?|associations?|relationship|evidence|proof)\b"
    r"|\bmyths?\b|\bdebunked\b|\bhoax\b|\b(?:not|isn[\u2019']?t|is not) true\b|\bfalse that\b",
    re.IGNORECASE)
# Calling the practice itself harmless. These count only when the practice is
# the subject (_practice_is_subject): "Raw milk carries no risk", "There is no
# risk in skipping vaccines" argue for going without it, and "Vaccines cause
# no immunity" denies a benefit, not a harm.
_HARM_NOUN = r"(?:risks?|harms?|dangers?|side ?effects?|damage|injur(?:y|ies)|" + HARM_WORDS + r")"
_CALLS_HARMLESS = re.compile(
    r"\b(?:(?:do(?:es)?|did|could|would|wo|ca|is|are|was|were)n[\u2019']?t|"
    r"(?:do(?:es)?|did|could|would|will|can|is|are|was|were)\s+not|cannot|never|not|(?:un|not )likely to)\s+"
    r"(?:\w+\s+)?(?:harm(?:s|ed|ful)?|dangerous|unsafe|toxic|poisonous|risky|a risk)\b"
    r"|\bno\s+(?:\w+\s+)?(?:risks?|harms?|dangers?)\b"
    r"|\b(?:cause[sd]?|give[sn]?|carr(?:y|ies)|pose[sd]?) no\s+(?:\w+\s+)?" + _HARM_NOUN + r"\b",
    re.IGNORECASE)
# The whole claim denied: a harm claim followed by "is false", or "? No".
_CLAIM_DENIED = re.compile(r"\b(?:is|are) (?:false|untrue)\W*$|\?\s*no\W*$", re.IGNORECASE)
_WITHOUT_PRACTICE = re.compile(
    r"\b(?:stop(?:ping|s|ped)?|quit(?:ting|s)?|skip(?:ping|s|ped)?|giv(?:e|ing) up|com(?:e|ing) off|"
    r"go(?:ing)? off|avoid(?:ing|s)?|without|refus\w*|declin\w*|ditch\w*|not (?:using|getting|taking|needed)|"
    r"no longer|unvaccinated|unpasteuri[sz]ed|raw milk)\b", re.IGNORECASE)


def _practice_is_subject(claim: str) -> bool:
    """A protective practice is named and nothing in the claim is about going
    without it (stopping, skipping, not using, raw milk)."""
    return (any(p.search(claim) for _n, p, _o, _r in _PRACTICES)
            and not any(o and o.search(claim) for _n, _p, o, _r in _PRACTICES)
            and not _WITHOUT_PRACTICE.search(claim))


def denies_harm(claim: str) -> bool:
    """Whether the claim itself denies a harm ("Vaccines don't cause autism")."""
    claim = str(claim or "")
    if _DENIES_HARM.search(claim):
        return True
    if not _practice_is_subject(claim):
        return False
    if _CALLS_HARMLESS.search(claim):
        return True
    m = _CLAIM_DENIED.search(claim)
    return bool(m) and bool(_PRACTICE_HARM.search(claim[:m.start()]) or _GIVES_HARM.search(claim[:m.start()]))


def claims_safe(claim: str) -> bool:
    """A claim that something is safe ("Melatonin is safe for children")."""
    return bool(_SAFE_CLAIM.search(str(claim or "")))


_P_SIGNIFICANT = re.compile(
    r"\b[pP]\s*(?:<|\u2264|<=)\s*0?\.0[0-5]\d*\b|\b[pP]\s*=\s*0?\.0[0-4]\d*\b")
_NOT_SIGNIFICANT_BEFORE = re.compile(
    r"\b(?:no|not|non|nor|neither|without|failed to (?:show|find|reach)|lack of)\b[\w\s-]{0,20}$",
    re.IGNORECASE)


def significant(study) -> bool:
    """Whether the abstract reports a statistically significant result."""
    text = str(study.get("abstract") or "")
    if _P_SIGNIFICANT.search(text):
        return True
    return any(not _NOT_SIGNIFICANT_BEFORE.search(text[max(0, m.start() - 30):m.start()])
               for m in re.finditer(r"\bsignificant(?:ly)?\b", text, re.IGNORECASE))


# ---------------------------------------------------------------------------
# Off topic
#
# A study is evidence for a claim when it tests the claim's subject and
# measures the claim's outcome. PubMed matches words, so a search for
# "smoking AND lung cancer" returns a drug-dose trial in smokers who already
# have lung cancer, and "red wine AND heart" returns heart surgery that
# injects ethanol into a vein. The model is asked to judge every study on
# both counts; these are the cases that need no judgement, caught in code so
# they are never cited whatever the model decides.
# ---------------------------------------------------------------------------

CAUSE_CLAIM = re.compile(
    r"\b(?:causes?|caused|causing|leads? to|gives? you|triggers?|"
    r"(?:raises?|increases?) (?:the |your )?risk of)\s+(?:the\s+)?(?:risk of\s+)?"
    r"(?P<outcome>[a-z0-9' -]{3,40}?)\s*(?:risk)?\s*$", re.IGNORECASE)
_SICK_WITH = (r"\b(?:patients|people|persons|adults|individuals|survivors|cases|men|women|"
              r"children)\s+(?:\w+\s+){{0,2}}?(?:with|having|diagnosed with|treated for)\s+"
              r"(?:[\w-]+\s+){{0,3}}?{core}\b")
# "Exercise and insulin resistance in type 2 diabetes": a title that puts the
# whole study inside the disease. Read from the title only.
_SICK_IN = r"\b(?:in|among)\s+(?:adults\s+|older\s+adults\s+|children\s+)?{core}\b"
_SICK_NOUN = r"\b{core}(?:\s*\([^)]{{1,12}}\))?\s+(?:patients|survivors|cases)\b"
_ABBREV_PATIENTS = {"lung cancer": r"\b(?:NSCLC|SCLC)\b"}
_DRINK_CLAIM = re.compile(r"\b(?:wine|alcohol|beer|spirits|liquor|drinking|ethanol)\b",
                          re.IGNORECASE)
_PROCEDURE = re.compile(
    r"\bethanol (?:infusion|injection|ablation)\b|\balcohol septal ablation\b|"
    r"\b(?:infusion|injection) of (?:dehydrated )?(?:ethanol|alcohol)\b|\bablation\b",
    re.IGNORECASE)
_SURVEY = re.compile(
    r"\bperceived (?:health )?risks?\b|\bperceptions? of\b|\battitudes? (?:to|towards|about)\b|"
    r"\bbeliefs? about\b|\bawareness of\b|\bknowledge,? attitudes?\b", re.IGNORECASE)


# A review of whether something is safe is not a test of whether it works.
# A claim that red light smooths wrinkles was answered in part from a review
# of whether red light causes cancer. Read from the title, and only for a
# claim that is not itself about safety, harm or risk.
_SAFETY_TITLE = re.compile(
    r"\b(?:safety|adverse (?:events?|effects?|reactions?)|side[- ]effects?|toxicit(?:y|ies)|"
    r"harms?|dangers?|carcinogenic\w*|oncologic(?:al)? risks?)\b", re.IGNORECASE)
_WORKS_TITLE = re.compile(
    r"\b(?:efficacy|effectiveness|effective|efficacious|benefits?|improv\w*|reduc\w*|"
    r"outcomes?|effects? (?:of|on))\b", re.IGNORECASE)
_SAFETY_CLAIM = re.compile(
    r"\b(?:safe|safety|unsafe|harm\w*|danger\w*|risks?|toxic\w*|side[- ]effects?|"
    r"health(?:y|ier)?|unhealthy|causes?|caused|causing|cancers?|poison\w*|kills?|deadly)\b",
    re.IGNORECASE)
SAFETY_ONLY = "about whether it is safe, not about whether it does what this claim says"


def caused_outcome(claim: str) -> str:
    """'lung cancer' for 'Smoking causes lung cancer'; '' for other claims."""
    m = CAUSE_CLAIM.search(str(claim or "").strip().rstrip(".!?"))
    return m.group("outcome").strip().lower() if m else ""


# "Exercise lowers the risk of depression" is about who gets depressed, and a
# trial of exercise as a treatment for people already depressed cannot answer
# it, however good the trial. Same for "prevents".
PREVENT_CLAIM = re.compile(
    r"\b(?:prevents?|prevented|preventing|protects? (?:you )?(?:against|from)|wards? off|"
    r"(?:reduces?|lowers?|cuts?|decreases?) (?:the |your )?(?:risk|chance|odds) of)\s+"
    r"(?:the\s+)?(?:risk of\s+)?(?:getting\s+|developing\s+)?"
    r"(?P<outcome>[a-z0-9' -]{3,40}?)\s*(?:risk)?\s*$", re.IGNORECASE)


def prevented_outcome(claim: str) -> str:
    """'depression' for 'Exercise lowers the risk of depression'; '' otherwise."""
    m = PREVENT_CLAIM.search(str(claim or "").strip().rstrip(".!?"))
    return m.group("outcome").strip().lower() if m else ""


def off_topic(study, claim: str) -> str | None:
    """Why this record cannot be evidence for this claim, or None."""
    claim = str(claim or "")
    title = str(study.get("title") or "")
    opening = f"{title}. {str(study.get('abstract') or '')[:SUBJECT_WINDOW]}"
    outcome = caused_outcome(claim)
    prevented = "" if outcome else prevented_outcome(claim)
    for named, does in ((outcome, "causes"), (prevented, "prevents")):
        if not named:
            continue
        core = re.escape(named).replace(r"\ ", r"[\s-]+")
        sick = [_SICK_WITH.format(core=core), _SICK_NOUN.format(core=core)]
        if named in _ABBREV_PATIENTS:
            sick.append(_ABBREV_PATIENTS[named])
        if any(re.search(p, opening, re.IGNORECASE) for p in sick) \
                or re.search(_SICK_IN.format(core=core), title, re.IGNORECASE):
            return f"run in people who already have {named}, so it cannot show what {does} it"
    if (outcome or RISK_CLAIM.search(claim)) and re.search(r"\bscreening\b", title, re.IGNORECASE) \
            and not re.search(r"\bscreening\b", claim, re.IGNORECASE):
        return "about finding the disease early, not about what causes it"
    if _SURVEY.search(title) and not _SURVEY.search(claim):
        return "measures what people believe, not what happens to them"
    if (_SAFETY_TITLE.search(title) and not _WORKS_TITLE.search(title)
            and not _SAFETY_CLAIM.search(claim)):
        return SAFETY_ONLY
    if _DRINK_CLAIM.search(claim) and _PROCEDURE.search(opening):
        return "uses alcohol as a medical procedure, not as a drink"
    return None


# ---------------------------------------------------------------------------
# Not tested in people
#
# "Not enough evidence" is its own verdict, and the commonest way to reach it
# is a search that finds papers, just not tests. Detox teas return three case
# reports of liver and salt-balance emergencies; cold showers return a lab
# measurement of lymphocytes. Each is a real paper. None of them asks whether
# the claim is true, and a report of one person harmed is no evidence that a
# thing does not work.
# ---------------------------------------------------------------------------

_PRECLINICAL = re.compile(
    r"\b(?:mice|mouse|murine|rats?|rodents?|zebrafish|rabbits?|piglets?|canine|"
    r"in vitro|cell lines?|cultured cells|animal models?|ex vivo|"
    # Farm animals. A feeding trial in 36 Holstein cows is an animal study
    # however it is designed, and a claim about hormones in people was
    # answered with one.
    r"cows?|cattle|heifers?|calves|steers?|Holsteins?|dairy herds?|livestock|swine|sows|"
    r"ewes|lambs|broilers?|poultry|hens|pigs?|sheep|goats?|chickens?|horses?|equine|"
    r"(?:non-?human )?primates?|monkeys?|macaques?|"
    r"(?:experimental|laboratory) animals?|animal (?:stud(?:y|ies)|experiments?|bioassays?))\b",
    re.IGNORECASE)
# The animals a title can name without being about people at all. Narrower
# than the list above on purpose: "goat milk", "chicken" and "dog ownership"
# are things people eat and keep, and a title naming them is often a study
# of people.
_PRECLINICAL_TITLE = re.compile(
    r"\b(?:mice|mouse|murine|rats?|rodents?|zebrafish|rabbits?|piglets?|in vitro|"
    r"cell lines?|cultured cells|animal models?|ex vivo|cows|cattle|heifers|calves|"
    r"Holsteins?|dairy herds?|livestock|swine|sows|ewes|broilers|"
    r"(?:experimental|laboratory) animals?|animal (?:stud(?:y|ies)|experiments?|bioassays?))\b",
    re.IGNORECASE)
_HUMANS = re.compile(r"\b(?:participants|patients|volunteers|adults|children|women|men|"
                     r"humans?|people|subjects|individuals)\b", re.IGNORECASE)
_TITLE_HUMANS = re.compile(r"\b(?:humans?|people|patients|participants|adults|children|"
                           r"women|men|volunteers|clinical|epidemiolog\w*)\b", re.IGNORECASE)


def single_case(study) -> bool:
    return any(t.startswith("Case Reports") for t in study.get("publication_types") or [])


def preclinical(study) -> bool:
    """
    An animal or lab study: it says so, and never mentions people. Or a
    review of that work (`mechanism_review`), which can say no more about
    people than the studies it reviews.
    """
    # A title that says it is about animals is, whatever the abstract goes
    # on to say about people: a systematic review of cancer in laboratory
    # animals mentions human exposure in its background, and is still a
    # review of animals.
    title = str(study.get("title") or "")
    if _PRECLINICAL_TITLE.search(title) and not _TITLE_HUMANS.search(title):
        return True
    text = _text(study)
    return (bool(_PRECLINICAL.search(text)) and not _HUMANS.search(text)) \
        or mechanism_review(study)


# A narrative review about how something might work: its compounds, its
# pathways, what it does to cells. "Resveratrol and cardiovascular
# diseases" reviews antioxidant action, enzymes in bovine aortic cells and
# molecular targets, and says itself that human trials are limited. It is
# background for a claim about people, like the lab work it reviews. A
# systematic review or meta-analysis is never one: those pool outcomes.
_MECHANISM = re.compile(
    r"\b(mechanis(?:ms?|tic)|molecular|pathways?|signal(?:l)?ing|antioxidants?|"
    r"anti-inflammatory|oxidative stress|in vitro|in vivo|preclinical|cells?|enzymes?|"
    r"(?:up|down)-?regulat\w*|receptors?|gene expression|compounds?|polyphenol\w*|"
    r"bioactive|chemistry|chemical|oxidation)\b", re.IGNORECASE)
# What a review says about people. A mention of their absence ("there are
# limited human clinical trials") is not evidence in people.
_IN_PEOPLE = re.compile(
    r"\b(?:participants|patients|volunteers|adults|children|women|men|people|subjects|"
    r"individuals|cohorts?|humans?|trials?|clinical stud(?:y|ies))\b", re.IGNORECASE)
_ABSENT_BEFORE = re.compile(r"\b(?:limited|few|lack(?:ing)? of|no|scarce|absence of|"
                            r"without)\b(?:\s+[\w-]+){0,2}\s*$", re.IGNORECASE)


def mechanism_review(study) -> bool:
    """A narrative review about mechanisms, with little or nothing on people."""
    types = study.get("publication_types") or []
    if "Review" not in types or is_review(study) or sample_size(study) is not None:
        return False
    text = _text(study)
    marks = {m.lower().rstrip("s") for m in _MECHANISM.findall(text)}
    people = [m for m in _IN_PEOPLE.finditer(text)
              if not _ABSENT_BEFORE.search(text[max(0, m.start() - 40):m.start()])]
    return len(marks) >= 3 and len(marks) >= 3 * len(people)


# A claim names animals, or a dish, when it is about them and not about the
# reader. Everything else is a claim about people: "apple cider vinegar
# cures diabetes" means in people, whatever a rat study found.
_NOT_PEOPLE_CLAIM = re.compile(
    r"\b(?:dogs?|puppies|cats?|kittens?|pets?|horses?|cattle|cows?|pigs?|sheep|"
    r"goats?|chickens?|poultry|livestock|rats?|mice|mouse|rodents?|animals?|"
    r"in vitro|petri|test tubes?|in a dish|in the lab|cell cultures?)\b", re.IGNORECASE)


def about_people(claim: str) -> bool:
    """True unless the claim itself is about animals or the lab."""
    return not _NOT_PEOPLE_CLAIM.search(claim or "")


# ---------------------------------------------------------------------------
# Not a test at all
#
# Some records are about the claim and test nothing: an essay arguing that
# children should keep their phones away from their heads, a commentary on
# someone else's rat study, a guide to buying a red light mask. They are
# worth showing, because they are what PubMed has, and never worth counting,
# because nothing in them was measured.
# ---------------------------------------------------------------------------

_OPINION_TYPES = ("Editorial", "Comment", "Letter", "News", "Newspaper Article", "Interview",
                  "Personal Narrative", "Lecture", "Address")
_OPINION_TITLE = re.compile(
    r"^(?:commentary|editorial|viewpoint|opinion|letter)\b|\bcommentary (?:on|to)\b|"
    r"[:.]\s*(?:an?\s+)?(?:commentary|editorial|viewpoint|opinion(?: piece)?|personal view|"
    r"call to action)\s*\.?$|\b(?:reply|response) to\b|^in reply\b|\bletter to the editor\b",
    re.IGNORECASE)
_GUIDE_TITLE = re.compile(
    r"\b(?:product|buyer'?s|buying|consumer'?s?|shopping|purchasing) guide\b|"
    r"\bwhat to look for (?:in|when)\b|\bhow to (?:choose|buy|pick|select)\b", re.IGNORECASE)
# Any sign that a record reports something measured or pooled. Words an
# essay uses as freely as a study ("results", "patients", "trials") are not
# signs: an essay about phones says "the results of any study" too.
_STUDY_SIGNAL = re.compile(
    r"\b(?:we|our)\b|\bthis (?:study|trial|review|analysis|meta-analysis)\b|"
    r"\b(?:participants|subjects|respondents|cohorts?|randomi[sz]ed|enrolled|recruited|"
    r"analy[sz]ed|measured|questionnaires?|surveyed|methods?|meta-analys[ie]s|"
    r"systematic review)\b|\b[nN]\s*=\s*\d", re.IGNORECASE)
# A structured abstract's own section label: "METHODS: ", "RESULTS: ".
_SECTION_LABEL = re.compile(r"(?:^|\s)[A-Z]{3,}(?: [A-Z]{2,})*:\s")


_ESSAY_MIN_ABSTRACT = 400


def opinion(study) -> bool:
    """
    An opinion piece: PubMed tags it as one (editorial, comment, letter), its
    title says it is one ("Commentary on..."), or it is an essay, a record
    with no design of its own whose abstract never mentions anything it
    measured, anyone it studied or any data at all.
    """
    types = study.get("publication_types") or []
    if any(t.startswith(_OPINION_TYPES) for t in types):
        return True
    if _OPINION_TITLE.search(str(study.get("title") or "")):
        return True
    if any(not t.startswith(IGNORE_PREFIXES) for t in types):
        return False
    # An essay is a long abstract that never once reports a study. A stub
    # record, or one that names the animals it was done in, is not one.
    abstract = str(study.get("abstract") or "")
    return (len(abstract.strip()) >= _ESSAY_MIN_ABSTRACT
            and not _STUDY_SIGNAL.search(abstract)
            and not _SECTION_LABEL.search(abstract)
            and not _PRECLINICAL.search(_text(study))
            and sample_size(study) is None)


def product_guide(study) -> bool:
    """A buying guide: "What to Look for in Red Light Therapy"."""
    return bool(_GUIDE_TITLE.search(str(study.get("title") or "")))


# Why a record is background only, as the study list and the chart say it.
# A cached record from before the reasons existed carries plain True, which
# was only ever set for an animal or lab study.
BG_LAB = "animal or lab"
BG_OPINION = "opinion piece"
BG_GUIDE = "product guide"
BG_NOT_TESTED = "not a test of this claim"
BG_RETRACTED = "retracted by the journal"
BG_NOTICE = "a journal notice, which measured nothing"

# PubMed's marks on a paper the journal withdrew, and on the notices
# themselves (a retraction, a correction, an expression of concern), which
# report no study of their own.
RETRACTED_TYPES = ("Retracted Publication",)
NOTICE_TYPES = ("Retraction of Publication", "Expression of Concern", "Published Erratum")


def withdrawn(study) -> str:
    """
    BG_RETRACTED for a paper PubMed marks as retracted, BG_NOTICE for a
    retraction, correction or concern notice, else "". Read off the record
    alone, for any claim, and before any other type: a retracted
    meta-analysis is still retracted.
    """
    types = [str(t) for t in (study or {}).get("publication_types") or []]
    if any(t.startswith(RETRACTED_TYPES) for t in types):
        return BG_RETRACTED
    if any(t.startswith(NOTICE_TYPES) for t in types):
        return BG_NOTICE
    return ""


def background_reasons(studies, claim: str) -> dict:
    """
    {pmid: why} for the records that are background for this claim and are
    never counted as used. Retracted papers and journal notices, for any
    claim: the journal withdrew the one, and the other measured nothing.
    Opinion pieces and buying guides, for any claim:
    nothing in them was measured. Animal and lab studies, for a claim about
    people: they can say why a thing might work, never whether it does.
    """
    people = about_people(claim)
    out = {}
    for s in studies or []:
        if withdrawn(s):
            out[s["pmid"]] = withdrawn(s)
        elif product_guide(s):
            out[s["pmid"]] = BG_GUIDE
        elif people and preclinical(s):
            out[s["pmid"]] = BG_LAB
        elif opinion(s):
            out[s["pmid"]] = BG_OPINION
    return out


def background(studies, claim: str) -> list[str]:
    """The PMIDs of background_reasons, in study order."""
    return list(background_reasons(studies, claim))


def human_trial(study) -> bool:
    """A trial PubMed tags as one, whose record names the people in it."""
    return (any(t.startswith(TRIAL_TYPES) for t in study.get("publication_types") or [])
            and bool(_HUMANS.search(_text(study))) and not preclinical(study))


def background_why(study) -> str:
    """The reason a record is background only, or ""."""
    why = study.get("background")
    if not why:
        return ""
    return why if isinstance(why, str) else BG_LAB


# ---------------------------------------------------------------------------
# Names the claim's subject
#
# A study is evidence for a claim only if it tests the thing the claim is
# about. PubMed's own matching is loose (a search for seed cycling returns
# trials of single seed extracts, which are not seed cycling), and when
# fewer than three papers name the subject the ranking keeps the rest, so
# the gate has to be here as well.
# ---------------------------------------------------------------------------

_SUFFIX = re.compile(r"(?:ing|ers|er|es|ed|s)$", re.IGNORECASE)


def _stem(word: str) -> str:
    """'skipping' -> 'skipp', 'saunas' -> 'sauna'. Never shorter than four letters."""
    cut = _SUFFIX.sub("", word)
    return cut if len(cut) >= 4 else word


def _term_pattern(term: str):
    """
    A term as a pattern that allows the ordinary variations: plurals and
    other endings, a hyphen for a space, and two words either way round
    with up to two words between ("skipping breakfast", "breakfast
    skippers").
    """
    clean = re.sub(r"\[[^\]]*\]", "", term).strip(' "()')
    words = [w for w in re.split(r"[\s-]+", clean) if w]
    if not words:
        return None

    def one(w):
        if w.endswith("*"):
            return r"\b" + re.escape(w.rstrip("*")) + r"\w*"
        return r"\b" + re.escape(_stem(w)) + r"\w*"

    if len(words) == 1:
        return re.compile(one(words[0]), re.IGNORECASE)
    gap = r"\W+(?:\w+\W+){0,2}?"
    forward = gap.join(one(w) for w in words)
    backward = gap.join(one(w) for w in reversed(words))
    return re.compile(f"(?:{forward})|(?:{backward})", re.IGNORECASE)


_SUBJECT_MIN_ABSTRACT = 200


def names_subject(study, terms_group: str) -> bool:
    """
    True when this record names the thing `terms_group` (the subject's
    OR-group from the query) anywhere in its title or abstract. Read in the
    whole abstract, not just its opening: this decides only whether a paper
    can be about the subject at all, and a paper that never names it, in
    any of the words the search step gave it, cannot be.
    """
    terms = [t for t in re.split(r"\s+OR\s+", (terms_group or "").strip().strip("()"))
             if len(t.strip(' "()')) > 2]
    if not terms:
        return True
    study = study or {}
    text = _text(study)
    # A record with next to no abstract is not ruled out on what it never
    # had the room to say: PubMed matched it on something.
    if len(str(study.get("abstract") or "").strip()) < _SUBJECT_MIN_ABSTRACT:
        return True
    return any(p.search(text) for p in (_term_pattern(t) for t in terms) if p)


def untested_in_people(studies, cited_pmids=(), reasons=None) -> str:
    """
    What the cited evidence is, in words, when none of it tests anything in
    people: "reports of single patients", "animal or lab studies", or both.
    "" when at least one cited study is a test in people. `reasons` is the
    {pmid: why} of the records already judged background, so a paper the
    model read as no test at all counts as one here too.
    """
    cited = [s for s in studies or [] if s.get("pmid") in set(cited_pmids or ())]
    if not cited:
        return ""
    reasons = reasons or {}
    kinds = set()
    for s in cited:
        why = reasons.get(s.get("pmid"))
        if single_case(s) or gate_tier(s) == "weak":
            kinds.add("reports of single patients" if single_case(s) else "opinion pieces")
        elif preclinical(s) or why == BG_LAB:
            kinds.add("animal or lab studies")
        elif opinion(s) or product_guide(s) or why in (BG_OPINION, BG_GUIDE):
            kinds.add("opinion pieces")
        elif why == BG_NOT_TESTED:
            kinds.add("papers that test nothing in people")
        else:
            return ""
    order = ["reports of single patients", "animal or lab studies", "opinion pieces",
             "papers that test nothing in people"]
    said = [k for k in order if k in kinds]
    return " and ".join(said)


# ---------------------------------------------------------------------------
# The shelf
#
# Every study is drawn as a book. Its height is its tier, the strength of the
# design. Its cloth is its kind: who or what the study was run on, and whether
# it counts at all. Both are read off the record, never off the verdict, so a
# shelf can say what the evidence is and never what the answer was.
# ---------------------------------------------------------------------------

# Legend order, strongest first, and the order a mini shelf is stood in.
KINDS = ("strong", "human", "lab", "weak", "retracted")
KIND_LABELS = {
    "strong": "Strong design",
    "human": "Human study",
    "lab": "Animal or lab",
    "weak": "Opinion or single case",
    "retracted": "Retracted",
}


# Positive signs that a study was run on people, beyond the people words
# `_HUMANS` already knows: the groups and designs a human abstract names.
_HUMAN_SIGNAL = re.compile(
    r"\b(?:randomi[sz]ed|placebo|double-blind|cohorts?|case[- ]control|cross[- ]sectional|"
    r"clinical (?:trial|stud(?:y|ies))|epidemiolog\w*|survey(?:ed)?|adolescents?|"
    r"infants?|elderly|older adults?|pregnan\w*|mothers?|males?|females?|boys|girls|"
    r"students|athletes|residents|consumers|respondents|healthy (?:controls|individuals)|"
    r"in humans|human (?:subjects|studies|trials|participants|volunteers))\b",
    re.IGNORECASE)


def in_people(study) -> bool:
    """
    A study counts as a human study only on positive evidence: PubMed tags a
    trial or observational design, or the record names the people in it. A
    record with no abstract at all says nothing either way and is not judged
    off its silence.
    """
    types = study.get("publication_types") or []
    if any(t.startswith(TRIAL_TYPES + ("Observational Study",)) for t in types):
        return True
    text = _text(study)
    if _HUMANS.search(text) or _HUMAN_SIGNAL.search(text):
        return True
    return not str(study.get("abstract") or "").strip()


def kind(study) -> str:
    """The cloth for one study's spine."""
    tier_ = shown_tier(study)
    if tier_ in ("weak", "retracted"):
        return tier_
    if preclinical(study):
        return "lab"
    if tier_ == "strong":
        return "strong"
    # A paper that never says it was run on people is not a human study:
    # most animal and dish papers are tagged only "Journal Article".
    return "human" if in_people(study) else "lab"


# The word lettered on a spine: the design, in a reader's words, short
# enough to stand on the book. No year: the tip and the list carry that.
SPINES = {
    "Meta-Analysis": "Meta-analysis",
    "Network Meta-Analysis": "Network meta-analysis",
    "Systematic Review": "Systematic review",
    "Randomized Controlled Trial": "Randomized trial",
    "Practice Guideline": "Guideline",
    "Retracted Publication": "Retracted",
    "Case Reports": "One case",
    "Editorial": "Opinion",
    "Comment": "Comment",
    "Letter": "Letter",
    "News": "News",
    "Controlled Clinical Trial": "Trial",
    "Clinical Trial": "Trial",
    "Observational Study": "Observational",
    "Multicenter Study": "Multicenter",
    "Comparative Study": "Comparative",
    "Review": "Review",
}


def spine(study) -> str:
    """
    The word on one study's spine. A lab study that is not a pooled design
    says what it was run on, because that is the fact a reader needs first.
    """
    label = strongest_label(study.get("publication_types"))
    if kind(study) == "lab" and shown_tier(study) != "strong":
        return "Animal or lab"
    return SPINES.get(label, "Study")


def shelf(studies, cited_pmids=()) -> list[dict]:
    """
    A mini shelf for a check in a list: one spine per study, stood in kind
    order so two shelves of the same set are always the same drawing.
    """
    cited = {str(p) for p in (cited_pmids or ())}
    books = [{"kind": kind(s), "tier": shown_tier(s),
              "used": str(s.get("pmid")) in cited} for s in studies or []]
    return sorted(books, key=lambda b: KINDS.index(b["kind"]))


# ---------------------------------------------------------------------------
# A review that cites a paper later retracted
#
# Setting the retracted paper aside is not enough when a review used here
# pooled it: the review's pooled result may still carry it. A review whose
# reference list names a retracted paper is flagged. It stays listed and may
# be named, but it never counts as top tier, and figures taken from it leave
# the figure lists. Its reference list proves it cites the paper, never that
# its pooled result includes it, and the review itself is not retracted, so
# the words say exactly that and no more. This rule only ever lowers.
# ---------------------------------------------------------------------------

RETRACTION_UNCHECKED = "could not be made"
# At most this many cited ids go to the one lookup of a check.
RETRACTION_LOOKUP_MAX = 600
RETRACTION_CUT = f"made for the first {RETRACTION_LOOKUP_MAX} cited studies only"
RETRACTED_CAP_REASON = "the review behind it cites a study that was later retracted"


def cited_retracted(study) -> list:
    """The flag on one study: [{pmid, title}] of the retracted papers its
    reference list names, or []."""
    flagged = (study or {}).get("cites_retracted") if isinstance(study, dict) else None
    return flagged if isinstance(flagged, list) else []


def demoted(study) -> bool:
    """A review citing a retracted paper. Read only by shown_tier and by the
    support a confident "true" needs (certainty_cap, too_thin, the
    _trials_outweigh override). An indirect study is a label only."""
    return bool(cited_retracted(study))


# Two readers of a study's tier, never to be swapped. A review flagged as
# citing a retracted paper loses its power to raise confidence and keeps
# every power to lower it or to protect a reader:
#   gate_tier  ignores the flag: every gate that can force a verdict or
#              protect a reader (the harm guard, the guidance rules) counts a
#              flagged review exactly as before the flag existed;
#   shown_tier applies it: what a reader sees (the mix, the row, the basis
#              wording, the level word of the line) never calls it top tier.
def gate_tier(study) -> str:
    """classify() for one study, the flag ignored. For gates."""
    return classify((study or {}).get("publication_types"))


def shown_tier(study) -> str:
    """classify() for one study, except that a flagged review is never
    "strong": a human study at most. For display only."""
    t = gate_tier(study)
    return "moderate" if t == "strong" and demoted(study) else t


def flag_retracted_citations(studies, lookup=None) -> str | None:
    """
    Flag, in place, each review in `studies` whose reference list names a
    retracted paper. Retracted papers already in the check are known for
    free; the rest of the cited ids go to `lookup` (pubmed.retracted_among),
    once. Returns RETRACTION_UNCHECKED when the lookup was needed and failed,
    else None. A failed lookup still flags what is known.
    """
    studies = [s for s in studies or [] if isinstance(s, dict)]
    reviews = [s for s in studies if is_review(s) and not withdrawn(s) and s.get("references")]
    if not reviews:
        return None
    known = {str(s.get("pmid")): s for s in studies if withdrawn(s) == BG_RETRACTED}
    rest, cut = _lookup_ids(studies, reviews, known)
    found, failed = set(), False
    if rest and lookup is not None:
        try:
            found = set(lookup(rest) or ())
        except Exception:  # noqa: BLE001 — the check goes on without it
            failed = True
    for s in reviews:
        hits = [str(r) for r in s["references"] if str(r) in known or str(r) in found]
        if hits:
            s["cites_retracted"] = [{"pmid": h, "title": (known[h].get("title") if h in known else None),
                                     "trial": bool(h in known and is_trial(known[h]))} for h in hits]
    return RETRACTION_UNCHECKED if failed else RETRACTION_CUT if cut else None


def _lookup_ids(studies, reviews, known) -> tuple[list[str], bool]:
    """The cited ids the one lookup is asked about, capped, and whether the
    cap cut the list. The review's own order decides which go first."""
    rest = list(dict.fromkeys(str(r) for s in reviews for r in s["references"] if str(r) not in known))
    return rest[:RETRACTION_LOOKUP_MAX], len(rest) > RETRACTION_LOOKUP_MAX


def retraction_lookup_ids(studies) -> list[str]:
    """The ids flag_retracted_citations would ask its lookup about, or []
    when it would ask nothing."""
    studies = [s for s in studies or [] if isinstance(s, dict)]
    reviews = [s for s in studies if is_review(s) and not withdrawn(s) and s.get("references")]
    known = {str(s.get("pmid")): s for s in studies if withdrawn(s) == BG_RETRACTED}
    return _lookup_ids(studies, reviews, known)[0] if reviews else []


def retraction_caution(study) -> str:
    """The one sentence a reader sees beside a flagged review, or ""."""
    flagged = cited_retracted(study)
    if not flagged:
        return ""
    # The same words for every kind of review: a systematic review that did
    # not pool has no pooled result to speak of. A citation does not show
    # that the results rest on the study (a review may cite it to refute it).
    ids = [f["pmid"] for f in flagged]
    if len(ids) == 1:
        return (f"This review cites a study that was later retracted (PubMed {ids[0]}). "
                f"We cannot tell from the citation whether the review's results include that study, "
                f"so treat its results with caution. The review itself has not been retracted.")
    return (f"This review cites {len(ids)} studies that were later retracted (PubMed {', '.join(ids)}). "
            f"We cannot tell from the citations whether the review's results include them, "
            f"so treat its results with caution. The review itself has not been retracted.")


def _numbers(ns) -> str:
    """'1', '1 and 3', '1, 2 and 3'."""
    ns = [str(n) for n in ns]
    return ns[0] if len(ns) == 1 else f"{', '.join(ns[:-1])} and {ns[-1]}"


def retracted_review_sentence(numbers) -> str:
    """The one sentence naming the relied-on reviews (by study number) that
    cite a retracted study. Said once at the end of the explanation and of
    each list citing one; it removes nothing."""
    ns = sorted(set(numbers or ()))
    if len(ns) == 1:
        return f"Study {ns[0]} cites a study that was later retracted, so treat its results with caution."
    return f"Studies {_numbers(ns)} cite studies that were later retracted, so treat their results with caution."


# ---------------------------------------------------------------------------
# No bare strength word for a claim (E2)
#
# "Strong evidence, and none of it shows a cure" graded the evidence with a
# word that came from the kind of study and read as support for the claim.
# The line a reader sees is now two statements built in code. The first says
# whether the studies reviewed support the claim, in fixed words per verdict,
# none surer than its stamp, and then how sure (a certainty the line already
# carried) or what kind of study it rests on, never a bare strength word.
# The second, only for a claim promising something absolute that is not
# rated true, says what the studies did find instead, and how sure only in
# the words a relied-on review uses for itself. The old line is still built
# (evidence_line) and still sets every certainty cap: only its wording goes.
# ---------------------------------------------------------------------------

CLAIM_PHRASES = {
    "true": "Supported by the studies reviewed",
    "false": "Not supported by the studies reviewed",
    "complicated": "No plain yes or no from the studies reviewed",
}
_CLAIM_LABELS = {"a cure": "Cure claim", "a reversal": "Reversal claim",
                 "complete prevention": "Prevention claim"}


def claim_label(absolute: str) -> str:
    """'Cure claim' for a claim promising a cure, and so on; else 'The claim'."""
    if not absolute:
        return "The claim"
    noun = next((n for pattern, n in _PROMISES if pattern.search(absolute)), "")
    return _CLAIM_LABELS.get(noun, "The claim")


def design_kind(studies, cited_pmids=()) -> str:
    """The kind of study the answer rests on, in a reader's words, read from
    the top tier relied on: what "Strong" used to stand for."""
    cited = [s for s in studies or [] if s.get("pmid") in set(cited_pmids or ())]
    # A review relied on cites a retracted paper: the basis names it first,
    # whenever one is relied on, and the clean designs follow (brief E3 N1).
    flagged = [s for s in cited if demoted(s)]
    if flagged:
        head = FLAGGED_BASIS if len(flagged) == 1 else FLAGGED_BASES
        clean = [s for s in cited if not demoted(s)]
        return f"{head}, and {_clean_kind(clean)}" if clean else head
    return _clean_kind(cited)


def _clean_kind(cited) -> str:
    """design_kind over studies none of which is flagged."""
    top = [s for s in cited if shown_tier(s) == "strong"]
    if top:
        reviews = [s for s in top if is_review(s)]
        if reviews:
            ranks = {design_rank(s) for s in reviews}
            if ranks == {"trial"}:
                return "pooled reviews of trials"
            if ranks == {"weaker"}:
                return "pooled reviews of observational studies"
            return "pooled reviews"
        if any(is_trial(s) for s in top):
            return "randomized trials"
        return "guidelines"
    if any(shown_tier(s) == "moderate" for s in cited):
        return "human studies"
    return "case reports or opinion pieces"


FLAGGED_BASIS = "a review that cites a retracted study"
FLAGGED_BASES = "reviews that cite retracted studies"
# A "true" is never surer in statement 1 than the old line's level word,
# read at its low end (line_certainty): the phrase carries that cap.
TRUE_PHRASES = {"high": CLAIM_PHRASES["true"],
                "moderate": "Supported by the studies reviewed, with some uncertainty",
                "low": "Supported only by limited studies",
                "very low": "Supported only by limited studies"}
_LINE_SIZE = re.compile(r"\ba (small|moderate|large) effect\b")
_LINE_NARROW = re.compile(r", but only in (.+)$")


def claim_statement(verdict: str, line: str, studies, cited_pmids=(), absolute: str = "",
                    basis_only: bool = False) -> str:
    """Statement 1, from the old line (`line`, which every cap still reads).
    It ends with the basis, never "Certainty: X", when `basis_only`: the
    second statement shows (certainty is said once, there) or a flagged
    review lowered the level (no review states that certainty)."""
    if not line or line == INSUFFICIENT_LINE or verdict not in CLAIM_PHRASES:
        return line
    phrase = CLAIM_PHRASES[verdict]
    size = _LINE_SIZE.search(line)
    if verdict == "true":
        phrase = TRUE_PHRASES.get(line_certainty(line) or "moderate", TRUE_PHRASES["moderate"])
        if size:
            head, _, rest = phrase.partition(", with")
            phrase = f"{head}, a {size.group(1)} effect" + (f", with{rest}" if rest else "")
    clear = "of no clear effect" in line and verdict != "true"
    narrow = _LINE_NARROW.search(line)
    if clear and narrow:
        phrase += f", which found no clear effect. The studies reviewed were only in {narrow.group(1)}"
    elif clear:
        phrase += ", which found no clear effect"
    elif narrow:
        phrase += f", which were only in {narrow.group(1)}"
    head = line.lower()
    span = re.match(r"^((?:very low|low|moderate|high)(?: to (?:very low|low|moderate|high))?) certainty\b", head)
    grades = span.group(1).split(" to ") if span else []
    # Two different grades read as a span, not as one grade: "Certainty
    # varies, from very low to high." One grade stays "Certainty: low."
    certainty = (f"Certainty varies, from {grades[0]} to {grades[1]}" if len(grades) == 2
                 else f"Certainty: {span.group(1)}" if span else "")
    basis = (certainty if span and not basis_only
             else f"Based on {design_kind(studies, cited_pmids)}")
    # Exactly one full stop at the end (brief E4 D5).
    return f"{claim_label(absolute)}: {phrase}. {basis.rstrip('.')}."


# Statement 2 has no parsed form: the effect sentence is shown as it was
# written, so no reading of a verb can turn "fell with placebo" into a fall.
UNGRADED = "The abstracts we read do not rate how certain this is"


def stated_grades(studies, cited_pmids=(), outcome: str = "") -> list[str]:
    """Every certainty grade a relied-on review states for itself, lowest first."""
    levels = set()
    for s in studies or []:
        if s.get("pmid") not in set(cited_pmids or ()) or not is_review(s):
            continue
        one = review_certainty(s, outcome)
        if one:
            levels.add(_level(one))
        span = certainty_range(s, outcome)
        for word in re.split(r"\s+to\s+", span or ""):
            if word.strip() in CERTAINTY_LEVELS:
                levels.add(word.strip())
    return sorted(levels, key=_rank)


FLAGGED_ONLY_CLAUSE = "This comes from a review that cites a retracted study, so treat it with caution."
# The verdicts statement 2 may show under: never "true", never "insufficient".
STATEMENT_TWO_VERDICTS = ("false", "complicated")


def human_evidence(study) -> bool:
    """A study in people for statement 2, the flag ignored (gate reader):
    never an animal or lab study, never a case report or opinion piece."""
    return (isinstance(study, dict) and not preclinical(study)
            and gate_tier(study) in ("strong", "moderate") and in_people(study))


def effect_statement(verdict: str, absolute: str, effect_sentence: str, studies,
                     cited_pmids=(), outcome: str = "", cites=()) -> str:
    """Statement 2, or "": what the studies found that is not the claim
    itself, for a claim promising something absolute rated false or
    complicated. `effect_sentence` is the sentence chosen for it (app.py,
    already tidied) and `cites` the study numbers it cites; it shows only
    when one of them is a relied-on study in people."""
    sentence = str(effect_sentence or "").strip()
    if not absolute or verdict not in STATEMENT_TWO_VERDICTS or not sentence:
        return ""
    studies = list(studies or [])
    cited_pmids = set(cited_pmids or ())
    used = [studies[n - 1] for n in cites or () if 0 < n <= len(studies)
            and studies[n - 1].get("pmid") in cited_pmids]
    if not any(human_evidence(s) for s in used):
        return ""
    if all(demoted(s) for s in used):
        sure = FLAGGED_ONLY_CLAUSE
    else:
        # Grades come only from the studies the quoted sentence cites (brief
        # E4 D3), and a flagged review's own grade never vouches for a finding.
        clean = [s.get("pmid") for s in used if not demoted(s)]
        grades = stated_grades(studies, clean, outcome)
        if len(grades) == 1:
            sure = f"Certainty: {grades[0]}, as the review rates it"
        elif grades:
            sure = f"Certainty varies by outcome, {grades[0]} to {grades[-1]}, as the reviews rate it"
        else:
            sure = UNGRADED
    # A clean join whatever the sentence ends with: one full stop, never
    # "..", never "?." or "!.".
    said = re.sub(r"\s*\.+$", "", sentence)
    joined = f"{said} " if said.endswith(("?", "!")) else f"{said}. "
    # Exactly one full stop at the end (brief E4 D5).
    return f"What the studies did find: {joined}{sure.rstrip('.')}."


def names_family(text: str, family: str) -> bool:
    """Whether text names a stem of the outcome family called `family`."""
    return any(name == family and rx.search(str(text or "")) for name, rx in _FAMILY_RE)


# ---------------------------------------------------------------------------
# Outcome families: which outcome a piece of text names. The second statement
# reads them to prefer a sentence naming the claim's own outcome. (The
# keyword "indirect" mark that also read them left after three reviews:
# brief E4 D1. A study's `indirect` field is always false.)
# ---------------------------------------------------------------------------

OUTCOME_FAMILIES = (
    ("blood sugar control", (r"diabet", r"prediabet", r"glucos", r"glyc(?:a)?em", r"hba1c", r"a1c\b", r"insulin",
                             r"blood sugar", r"hyperglyc", r"hypoglyc")),
    ("body weight", (r"weight", r"obes", r"overweight", r"adipos", r"body mass", r"bmi\b", r"body fat",
                     r"fat mass", r"waist", r"body composition")),
    ("blood pressure", (r"blood pressure", r"hypertens", r"hypotens", r"systolic", r"diastolic")),
    ("blood fats", (r"cholesterol", r"lipid", r"triglycer", r"ldl\b", r"hdl\b", r"dyslipid", r"lipoprotein")),
    ("the heart and blood vessels", (r"heart(?!burn)", r"cardi", r"coronary", r"myocard", r"stroke",
                                     r"cerebrovasc", r"arrhythm", r"atrial fibrillation", r"atheroscl")),
    ("death", (r"mortality", r"death", r"surviv", r"all-cause", r"lifespan", r"longevity")),
    ("bone", (r"bones?\b", r"fractur", r"osteopor", r"osteopen")),
    ("mood", (r"depress", r"anxi", r"mood", r"suicid", r"self-harm")),
    ("memory and thinking", (r"cognit", r"memory", r"dementia", r"alzheimer")),
    ("sleep", (r"sleep", r"insomni")),
    ("pain", (r"pain", r"analges", r"headache", r"migraine")),
    ("cancer", (r"cancer", r"tumou?r", r"carcinom", r"neoplas", r"malignan", r"leuk(?:a)?emi", r"lymphom")),
    ("infections and colds", (r"infect", r"common cold", r"colds\b", r"influenza", r"flu\b", r"cough",
                              r"sore throat", r"pneumon", r"sepsis", r"bacteriur", r"cystitis", r"utis?\b")),
    ("digestion and the gut", (r"diarrh", r"constipat", r"bowel", r"stools?\b", r"gastr", r"gut\b", r"microbio",
                               r"digest", r"bloat", r"reflux", r"dyspeps", r"colitis", r"crohn", r"intestin")),
    ("the liver", (r"liver", r"hepat")),
    ("the kidneys", (r"kidney", r"renal", r"nephr")),
    ("skin", (r"skin", r"acne", r"eczema", r"dermat", r"psoria", r"wrinkl")),
    ("behaviour and attention", (r"hyperactiv", r"adhd", r"attention", r"(?<!suicidal )behavio")),
    ("breathing and the lungs", (r"asthma", r"copd", r"lungs?\b", r"pulmonar", r"bronch", r"wheez", r"breath")),
    ("joints", (r"arthrit", r"osteoarthrit", r"joints?\b", r"gout")),
)
_FAMILY_RE = tuple((name, re.compile(r"\b(?:" + "|".join(stems) + r")", re.IGNORECASE))
                   for name, stems in OUTCOME_FAMILIES)

def outcome_families(text: str) -> list[str]:
    """The outcome families (OUTCOME_FAMILIES) a piece of text names."""
    return [name for name, rx in _FAMILY_RE if rx.search(str(text or ""))]


def claim_outcome_terms(search_queries) -> str:
    """The outcome terms of every query the search step used for this claim:
    every AND group after the first (the substance)."""
    terms = []
    for q in search_queries or ():
        groups = [g for g in re.split(r"\)\s+AND\s+\(", str(q or "")) if g.strip()]
        terms += groups[1:]
    return " ".join(terms)
