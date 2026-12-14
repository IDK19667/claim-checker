"""
A claim worded with "not", answered by its plain claim.

"X does not cure Y" is the plain claim "X cures Y" asked the other way round.
The engine reads a plain claim well and a "not" claim badly: the label and the
short answer can end up on opposite sides. So when a typed claim passes the
strict gate here, the check runs once on the plain claim, and the typed claim
is given the MIRROR of the label the plain claim's page shows.

Pure code: no network, no database read, no model call, and it never imports
app. Three things live here:

    plain_of(claim)   the plain claim, or None (then today's path, unchanged)
    MIRROR            the label a "not" claim takes from its plain claim's
    row_for(...)      the typed claim's saved answer, made from the plain one's
    refusal(claim)    which lines of the gate refused it (for tests and notes)

The gate is direction blind and works from word classes and the readers the
engine already has. No claim, remedy or illness is named in this file.
"""

import re

import breakdown
import db
import display
import evidence
import negation
import safety_lines
import verdict

# As app.MAX_CLAIM_CHARS (a test holds the two together).
MAX_CLAIM_CHARS = 500

# The label a "not" claim takes from the label its plain claim SHOWS. A side
# turns round; an open answer is open however the question was put.
MIRROR = {"true": "false", "false": "true", "complicated": "complicated",
          "insufficient": "insufficient"}

_A = r"(?:'|)"   # the apostrophe, or dropped ("doesnt")
_NT = r"n" + _A + r"t\b"
# The denials that can be rewritten, each with the auxiliary it leaves. A
# denial with any other word ("should not", "would not", "never", "no longer")
# is not in the table, so the gate refuses it.
_DENIAL = re.compile(
    r"\b(?:(?P<does>does)(?:\s+not\b|" + _NT + r")"
    r"|(?P<do>do)(?:\s+not\b|" + _NT + r")"
    r"|(?P<did>did)(?:\s+not\b|" + _NT + r")"
    r"|(?P<be>is|are|was|were)(?:\s+not\b|" + _NT + r")"
    r"|(?P<can>cannot\b|can\s+not\b|can't\b|cant\b)"
    r"|(?P<will>will\s+not\b|won't\b|wont\b)"
    r"|(?P<has>has|have)(?:\s+not\b|" + _NT + r"))",
    re.IGNORECASE)
# Any denial word at all: the plain claim may hold none, and the typed claim
# exactly the one that was rewritten.
_ANY_NOT = re.compile(r"\b(?:not|never|cannot|nor|neither|no longer)\b|\w+n't\b"
                      r"|\b(?:dont|doesnt|didnt|isnt|arent|wasnt|werent|cant|wont|shouldnt|wouldnt|"
                      r"couldnt|aint|hasnt|havent|mustnt|neednt)\b", re.IGNORECASE)
_NEVER = re.compile(r"\b(?:never|no longer|nor|neither)\b", re.IGNORECASE)
# The word after the denial is not the thing denied: "does not always help"
# says less than "does not help", and its plain claim is not "always helps".
_ADVERB = re.compile(r"(?:really|actually|always|ever|necessarily|just|even|only|all|any|much|more|less|as)$",
                     re.IGNORECASE)
_WORD = re.compile(r"\s+([A-Za-z]+)\b")
# Words that only stand beside a denial ("does not help at all", "doesn't do
# anything"): with the denial gone they leave no plain claim.
_POLARITY = re.compile(r"\b(?:any|anything|anyone|anybody|anymore|any more|ever|either|yet|at all|whatsoever)\b",
                       re.IGNORECASE)
# A comparison has two plain claims, not one.
_COMPARES = re.compile(r"\bthan\b|\bas\b.{1,60}\bas\b|\bversus\b|\bvs\b", re.IGNORECASE)
# Advice: what to do, not what is so (the words of safety_lines._STOP_MODAL).
_ADVICE = re.compile(r"\b(?:should|must|need to|needs to|ought to|have to|has to|had better|advised to)\b"
                     r"|\b(?:should|must)n" + _A + r"t\b", re.IGNORECASE)
_JOINED = re.compile(r"\b(?:and|or|but)\b|[;,]", re.IGNORECASE)
# A need denied ("is not necessary", "does not need a doctor"). A wrong "Likely
# true" beside such a claim, or beside one that names a medicine, could lead a
# reader to skip care, so both keep the path they have today.
_NEED = re.compile(r"\b(?:need|needs|needed|necessary|require|requires|required|essential|have to|has to)\b",
                   re.IGNORECASE)
# A measure word after the denial ("not enough", "not very", "does not help
# most people"), a quantity word that opens the claim ("Some", "Most", "All")
# or a limit word anywhere ("alone", "only", "by itself"): the claim and its
# plain claim can both be partly right, so neither is the mirror of the other.
_MEASURE = re.compile(
    r"\b(?:enough|sufficient|sufficiently|adequate|adequately|plenty|ample|too|very|quite|fairly|entirely|"
    r"completely|fully|totally|wholly|purely|mainly|mostly|largely|usually|often|generally|normally|typically|"
    r"sometimes|always|rarely|seldom|occasionally|frequently|commonly|every|each|all|most|many|much|some|few|"
    r"several|both|half|a lot|lots)\b", re.IGNORECASE)
# A quantity that opens the claim: a quantity word, one with "nearly" or the
# like before it, a share ("the majority of", "a handful of", "lots of"), a
# word that picks some out of many ("certain", "various"), or a proportion
# ("nine in ten", "1 in 3").
_COUNT = (r"(?:\d[\d,.]*|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|"
          r"fifty|a hundred|one hundred|hundred|a thousand|thousand)")
_QUANTITY_OPENS = re.compile(
    r"(?:(?:nearly|almost|virtually|practically|roughly|about|around)\s+)?"
    r"(?:some|most|many|few|several|all|every|each|both|half|numerous|certain|various|countless|"
    r"(?:the|a)\s+(?:(?:vast|great|large|small|slim|narrow|clear)\s+)?(?:majority|minority)\s+of|"
    r"(?:lots|loads|plenty)\s+of|a\s+(?:lot|couple|handful|number|bunch|few|good\s+many|great\s+many)(?:\s+of)?)\b(?!-)"
    r"|" + _COUNT + r"\s+(?:in|out\s+of)\s+(?:every\s+)?" + _COUNT + r"\b",
    re.IGNORECASE)
# A quantity anywhere before the denial, not only as the opener: a word of
# how many or how much ("Two thirds of", "Seventy percent of", "Hundreds of",
# "The bulk of", "Supplements mostly", "For most people,"), a figure with a
# per cent sign, or a hedge on how often or how generally ("Usually,",
# "Generally,", "By and large,", "On the whole,", "As a rule,"). Each makes a
# claim whose plain claim can be partly right too. A word joined on by a
# hyphen is a name or a compound, not a quantity ("All-Bran"). "much" is not
# here: "Too much salt is not bad for you" and "Too much salt is bad for
# you" are opposites. It is a list of words, so a quantity worded outside it
# still mirrors.
# Since the fourth grade (B2c) the list also holds the fractions fifth to
# tenth with "of" after them ("One fifth of", "A tenth of", "Four fifths of";
# not "Fifth disease"), "in general" and "overall" as hedges (not "general
# practice" or "overall diet quality", where the word names the thing),
# "multiple" (not the illnesses named with it), "tons of" and "a ton of", a
# sized "portion of" or "chunk of" ("A large portion of", "A good chunk of";
# not "Portion control" or "A portion of oily fish", which is a serving), and
# the rarer "a slew of", "a host of", "a range of", "a variety of", "a myriad
# of", "myriad", "innumerable", "predominantly", "primarily", "chiefly",
# "oftentimes" (not "a range of motion"). "part of" is left out: "Being part of a choir does not lower
# stress" has a fair opposite.
_SIZE = r"(?:large|larger|small|smaller|big|bigger|good|fair|great|greater|huge|significant|substantial|considerable|sizeable|sizable|major|minor|tiny|high|higher|low)"
_QUANTITY_BEFORE = re.compile(
    r"\b(?:most|mostly|majority|minority|half|halves|thirds?|quarters?|percent|per\s+cent|percentage|proportion|"
    r"fraction|hundreds|thousands|millions|dozens|scores|bulk|share|number\s+of|deal\s+of|any|many|"
    r"some|few|fewer|several|all|every|each|numerous|countless|generally|usually|typically|largely|mainly|"
    r"often|normally|commonly|frequently|sometimes|rarely|seldom|occasionally|"
    r"by\s+and\s+large|on\s+the\s+whole|as\s+a\s+rule|"
    r"(?:fifth|sixth|seventh|eighth|ninth|tenth)s?\s+of|"
    r"in\s+general(?=\s*,|\s*$|\s+(?!(?:practice|practitioners?|population|anaesthe\w*|anesthe\w*|surgery|"
    r"medicine|hospitals?|wards?|health|terms)\b))|"
    r"overall(?=\s*,|\s*$)|"
    r"multiple(?!\s+(?:sclerosis|myeloma|personalit\w*|chemical|endocrine|organ|system)\b)|"
    r"tons?\s+of|" + _SIZE + r"\s+(?:portion|chunk)s?\s+of|"
    r"a\s+(?:slew|host|range|variety|myriad)\s+of(?!\s+motion)|myriad|innumerable|predominantly|primarily|chiefly|"
    r"oftentimes)\b(?!-)|\d\s*%",
    re.IGNORECASE)
_LIMIT = re.compile(r"\b(?:alone|only|solely|merely|by itself|by themselves|on its own|on their own)\b",
                    re.IGNORECASE)
# A condition ("if", "when", "unless"): the denial may be about the condition
# and not about the thing, and the plain claim would carry the condition over.
_CONDITION = re.compile(r"\b(?:if|when|whenever|unless|as long as|so long as|provided|providing|until|while|whilst)\b",
                        re.IGNORECASE)
# A comparative after the denial with the other side left out ("is not better
# for you"): better than what is not said, so the plain claim is not the
# opposite. "lower" is not here: it is the verb of "does not lower".
_COMPARATIVE = re.compile(
    r"\b(?:better|worse|best|worst|more|most|less|least|fewer|healthier|safer|stronger|weaker|faster|slower|"
    r"longer|shorter|higher|greater|bigger|smaller|larger|easier|harder|quicker|sooner|earlier|younger|older|"
    r"lighter|heavier|cheaper|richer|poorer|fitter|leaner|slimmer|thinner|smarter|sharper|deeper|calmer|"
    r"happier|sicker|superior|inferior|further)\b", re.IGNORECASE)
# A second negative on the word denied ("is not harmless", "is not non-toxic",
# "is not ineffective", "does not lack"): the plain claim is itself a negative
# claim. The word is the first after the denial, an article aside. After
# "is not" it is a word made negative by its start or its end; words in "un"
# that are not negatives (under, unit, unique, universal, until) are kept out.
_NEGATIVE_WORD = re.compile(
    r"\s+(?:(?:a|an|the)\s+)?(?:un(?!der|it|ion|ique|ivers|iform|isex|cle|til|less)[a-z]{3,}|non-?[a-z]{3,}"
    r"|[a-z]{3,}less|[a-z]+-free|free\s+(?:of|from)"
    r"|in(?:effective|effectual|efficient|adequate|sufficient|accurate|correct|capable|active|appropriate|"
    r"complete|conclusive|consistent|curable|digestible|essential|frequent|advisable|edible|significant|valid|"
    r"visible|soluble)|ir(?:relevant|reversible|regular|rational|responsible)|il(?:legal|logical|legitimate)"
    r"|im(?:possible|probable|practical|perfect|pure|balanced|mature)"
    r"|dis(?:proven|proved|credited|honest|similar|advantageous)|mis(?:taken|leading)|devoid|absent)\b",
    re.IGNORECASE)
_LACKS = re.compile(r"\s+(?:lack|lacks|lacking)\b", re.IGNORECASE)
# A number together with an amount or need word ("8 hours", "5 mg", "two
# drinks a day"): the denial may be about the amount, and both the claim and
# its plain claim can be partly right. A figure inside a name ("B12", "5G",
# "-19") is not a number here; a unit written onto a figure is lower case.
_UNIT = r"(?:mg|mcg|kg|ml|iu|IU|oz|lbs?|g|l)"
_NUMBER = re.compile(
    r"(?<![A-Za-z\d-])\d[\d,.]*(?![A-Za-z\d])|(?<![A-Za-z\d-])\d[\d,.]*(?=" + _UNIT + r"\b|%)"
    r"|(?i:\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|"
    r"hundred|thousand|dozen|half|twice|double)\b)")
_AMOUNT = re.compile(
    r"(?:(?<=\d)|\b)" + _UNIT + r"\b|%"
    r"|(?i:\b(?:milligrams?|micrograms?|grams?|kilos?|litres?|liters?|ounces?|pounds?|percent|cups?|glass(?:es)?|"
    r"hours?|minutes?|steps?|drinks?|units?|servings?|portions?|doses?|times|calories|kcal|tablets?|capsules?|"
    r"pills?|drops?|spoons?|teaspoons?|tablespoons?|a day|per day|daily|a week|per week|weekly|a night|"
    r"per night|nightly|a month|monthly|a year|at least|at most|up to|minimum|maximum|enough)\b)")


def _typed(claim) -> str:
    """The claim as typed, with straight apostrophes and single spaces. Case
    is kept: the plain claim is shown to nobody, but it is saved."""
    text = str(claim or "")
    for curly in "’‘‛′`":
        text = text.replace(curly, "'")
    return re.sub(r"\s+", " ", text).strip()


def _third_person(verb: str) -> str:
    """"cure" as it stands after a singular subject: "cures"."""
    low = verb.lower()
    if low == "have":
        return "has"
    if re.search(r"(?:s|x|z|ch|sh|o)$", low):
        return verb + "es"
    if re.search(r"[^aeiou]y$", low):
        return verb[:-1] + "ies"
    return verb + "s"


def _life_stage(claim: str) -> bool:
    """A pregnancy, a child or another life stage is named: those claims keep
    the path built for them."""
    if verdict.vulnerable_group(claim) or safety_lines.stage_avoid(claim):
        return True
    if verdict._PREGNANCY.search(claim) or verdict._CHILD.search(claim):
        return True
    text = safety_lines.normalise(claim)
    return any(person.search(text) or when.search(text)
               for person, when in safety_lines._STAGE_FOLD.values())


_CURATED = {}


def _canonical(plain: str) -> str:
    """The site's own wording of this plain claim, when it lists one: the
    same words in the same order after db.claim_fold."""
    if not _CURATED:
        for listed in display.CURATED_CLAIMS:
            key = db.claim_fold(listed)
            if key:
                _CURATED.setdefault(key, listed)
    key = db.claim_fold(plain)
    return _CURATED.get(key, plain) if key else plain


def _rewrite(text: str) -> tuple[str | None, str]:
    """(plain claim, "") from the typed text, or (None, why)."""
    found = list(_DENIAL.finditer(text))
    if len(found) != 1 or len(_ANY_NOT.findall(text)) != 1:
        return None, "no single denial from the table"
    m = found[0]
    after = _WORD.match(text, m.end())
    if not after:
        return None, "no word follows the denial"
    word = after.group(1)
    # Any word in "-ly" right after the denial is read as an adverb, so no
    # list of adverbs has to be whole: "does not significantly shorten" would
    # build "significantlies shorten", and "does not reliably build" says
    # less than its plain claim denies. A few verbs (apply, rely, fly) and
    # adjectives (deadly, costly) go too; those wordings are checked as typed.
    if _ADVERB.match(word) or word.lower().endswith("ly"):
        return None, "an adverb follows the denial"
    if _POLARITY.search(text[m.end():]):
        return None, "a word that only stands beside a denial"
    if m.group("does"):
        keep, tail = "", " " + _third_person(word) + text[after.end():]
    elif m.group("do"):
        keep, tail = "", text[m.end():]
    else:
        keep = (m.group("did") or m.group("be") or m.group("has")
                or ("can" if m.group("can") else "will")).lower()
        tail = " " + keep + text[m.end():]
    plain = re.sub(r"\s+", " ", text[:m.start()].rstrip() + tail).strip()
    plain = plain[:1].upper() + plain[1:]
    if negation.claim_direction(plain) != negation.PLAIN or _ANY_NOT.search(plain):
        return None, "the rewrite is not a plain claim"
    # The same words in the same order as the typed claim with its denial
    # taken out (negation.plain_form), the kept auxiliary put back where the
    # denial swallowed it ("can't", "won't", "didn't"). An inflection that
    # made another word fails here.
    asked = negation._asked(text)
    spans, _unclear = negation._spans(asked)
    if len(spans) != 1:
        return None, "the rewrite is not a plain claim"
    a, b = spans[0]
    back = "" if asked[a:b] == "not" else keep
    without = re.sub(r"\s+", " ", asked[:a] + " " + back + " " + asked[b:]).strip()
    key = db.claim_fold(plain)
    if not key or key != db.claim_fold(without):
        return None, "the rewrite changed the claim's words"
    plain = _canonical(plain)
    if len(plain) > MAX_CLAIM_CHARS:
        return None, "too long"
    return plain, ""


def _gate(claim, every: bool = False) -> tuple[str | None, list[str]]:
    """(plain claim or None, the lines of the gate that refused). With
    `every` all the lines are read; without it the first refusal ends it."""
    text = _typed(claim)
    refused = []

    def no(line: str) -> bool:
        refused.append(line)
        return not every

    if not text or len(text) > MAX_CLAIM_CHARS:
        return None, ["10 too long or empty"]
    if not negation.surely_denies(text) and no("1 not surely a denial"):
        return None, refused
    if evidence.denies_harm(text) and no("2 denies a harm"):
        return None, refused
    if evidence.protective_practice(text) and no("3 protective practice"):
        return None, refused
    if verdict.forgoes_treatment(text) and no("4 treatment or named medicine"):
        return None, refused
    if _life_stage(text) and no("5 pregnancy, child or life stage"):
        return None, refused
    if verdict.says_safe(text) and no("6 says safe"):
        return None, refused
    if (breakdown._COMPARATIVE_CLAIM.search(text) or _COMPARES.search(text)) and no("7 comparison"):
        return None, refused
    found = _DENIAL.search(text)
    # An order ("Do not eat eggs") has no subject before its denial.
    bare = bool(found) and not text[:found.start()].strip()
    if (_ADVICE.search(text) or negation.no_subject(text) or bare) and no("8 advice or no subject"):
        return None, refused
    # Nothing may be joined on after the denial, and the denied verb (or the
    # word after "is not") is the last verb of the claim.
    said = _WORD.match(text, found.end()) if found else None
    rest = text[said.end() if said else (found.end() if found else 0):]
    if found and (_JOINED.search(text[found.end():]) or negation._CLAUSE_VERB.search(rest.lower())):
        if no("9 joined, or a second verb, after the denial"):
            return None, refused
    if (negation._FRAME.search(negation._normal(text)) or negation._DENY.search(negation._normal(text))
            or negation._NO_LATER.search(negation._normal(text)) or _NEVER.search(text)):
        if no("10 frame, soft denial or never"):
            return None, refused
    after = text[found.end():] if found else ""
    if (verdict._FORGO_NAMES.search(text) or _NEED.search(after)) and no("11 names a medicine, or denies a need"):
        return None, refused
    before = text[:found.start()] if found else ""
    if (_MEASURE.search(after) or _QUANTITY_OPENS.match(text) or _QUANTITY_BEFORE.search(before)
            or _LIMIT.search(text)) \
            and no("12 a measure, quantity or limit word"):
        return None, refused
    if _CONDITION.search(text) and no("13 a condition"):
        return None, refused
    if _COMPARATIVE.search(after) and not _COMPARES.search(text) \
            and no("14 a comparative with the other side left out"):
        return None, refused
    if found and (found.group("be") and _NEGATIVE_WORD.match(text, found.end())
                  or _LACKS.match(text, found.end())) and no("15 a second negative on the word denied"):
        return None, refused
    if _NUMBER.search(text) and (_AMOUNT.search(text) or _NEED.search(text)) \
            and no("16 a number with an amount or need word"):
        return None, refused
    plain, why = _rewrite(text)
    if plain is None:
        refused.append("10 " + why)
    return (None if refused else plain), refused


def plain_of(claim) -> str | None:
    """The plain claim a typed "not" claim denies ("X does not cure Y" gives
    "X cures Y"), or None. None means: nothing new happens, the claim is
    checked as it is today. A claim gets a plain claim only when every line
    of the gate passes (module notes, and DECISIONS.md 2026-12-13)."""
    try:
        return _gate(claim)[0]
    except Exception:
        return None   # a reader that cannot read the claim refuses it


def refusal(claim) -> list[str]:
    """Every line of the gate that refuses this claim, in the gate's order;
    empty when the claim has a plain claim. For tests and for the notes."""
    return _gate(claim, every=True)[1]


# ---- the typed claim's answer, from the plain claim's -------------------------
# Words that take a side on "the claim". Written about the plain claim, they
# point the wrong way under the typed one.
_SIDE = re.compile(r"\b(?:true|false|untrue|correct|incorrect|accurate|inaccurate|myths?|debunk\w*|overstat\w*|"
                   r"exaggerat\w*)\b", re.IGNORECASE)
_CLAIM_WORD = re.compile(r"\bclaims?\b", re.IGNORECASE)

# The short answer when the plain claim's own cannot stand under the typed
# claim. Each says only which way the studies point for the claim as typed.
SAME_WAY = "The studies found point the same way as this claim."
OTHER_WAY = "The studies found point the other way from this claim."
NO_PLAIN_ANSWER = "The studies found do not give a plain yes or no on this claim."


def fixed_sentence(stamp: str, studies) -> str:
    """The fixed short answer for a typed claim stamped `stamp`."""
    if stamp == "true":
        return SAME_WAY
    if stamp == "false":
        return OTHER_WAY
    if stamp == "complicated":
        return NO_PLAIN_ANSWER
    return verdict.UNTESTED_TLDR if studies else verdict.NO_STUDIES_TLDR


def _takes_side(text: str) -> bool:
    return bool(_CLAIM_WORD.search(text or "") or _SIDE.search(text or ""))


# ---- a short answer that leans on the claim it was written for ----------------
# The plain claim's short answer was written to the plain claim. Three kinds
# of words in it answer the QUESTION and not the matter, so beside the typed
# claim they read the wrong way round.
_STOP_AT = r"(?=\s*(?:[.,;:!?)]|$))"
_SAYS = r"(?:(?:well|so|in short|in brief|short answer|the short answer is|the answer is)\s*[,:]?\s+)?"
# 1. An opener. A yes or a no, plain or hedged, opens an answer to the plain
# claim; a neutral one ("partly", "it depends") reads the same either way.
_YES_NO = (r"(?:yes|yep|yeah|yup|no|nope|nah|not really|not quite|not exactly|not necessarily|not at all|"
           r"(?:very |most |quite |almost certainly |almost )?(?:probably|likely|unlikely|certainly|definitely)"
           r"(?: not| so| yes| no)?|mostly(?: yes| no| not)?|largely(?: yes| no| not)?|"
           r"absolutely(?: not)?|of course(?: not)?|sadly(?: not| no)?|indeed|correct|right|wrong)")
_NEITHER = (r"(?:partly|partially|in part|maybe|perhaps|possibly|it depends|that depends|sort of|kind of|somewhat|"
            r"sometimes|to a degree|up to a point|it varies|unclear|not clear|not sure|hard to say)")
_OPENS = r"^\s*" + _SAYS + r"(?:%s)\s*(?:[.,:;!]+\s*|\s-\s+|$)"
_POLAR_OPENER = re.compile(_OPENS % _YES_NO, re.IGNORECASE)
_ANY_OPENER = re.compile(_OPENS % (_YES_NO + "|" + _NEITHER), re.IGNORECASE)
# What an opener leaves when the sentence only went on from it ("Yes, but
# only a little"): not an answer by itself.
_GOES_ON = re.compile(r"^(?:but|and|though|although|however|so|or|yet|because|since|while|whereas|except|unless|"
                      r"only|at least|at most|just|even|if|when|as)\b", re.IGNORECASE)
# 2. A pointer: "this" or "that" standing for the claim, with no noun of its
# own ("this trial" names a thing; "this is" and "found this." point).
_NO_NOUN = (r"(?=\s*(?:[.,;:!?)]|$)|\s+(?:is|isn't|was|wasn't|does|doesn't|did|didn't|has|hasn't|had|can|cannot|"
            r"can't|will|won't|would|may|might|could|should|holds?|held|stands?|stood|works?|worked|checks?|seems?|"
            r"appears?|looks?|remains?|happens?|to|in|on|at|for|by|from|with|as|so|but|and|or|either|too|yet|up|"
            r"out|well|directly|clearly|fully|much|more|less|only|not)\b)")
_POINTS = re.compile(r"\bthis\b" + _NO_NOUN + r"|(?:^|[.!?]\s+)that\b" + _NO_NOUN + r"|\bthat" + _STOP_AT
                     + r"|\b(?:idea|belief|notion|statement|assertion|theory)\b", re.IGNORECASE)
# 3. Words that lean to one side of the claim without saying what was found:
# a verb left out ("it does", "it doesn't"), a yes or no anywhere, backing or
# finding "it", and "is so", "holds up", "the opposite".
_SO = r"\s+(?:so(?=\s*(?:[.,;:!?)]|$)|\s+(?:in|for|but|and|or|only|when|if)\b)|the case\b)"
_LEANS = re.compile(
    r"\b(?:it|they|that|this)\s+(?:(?:does|do|did|is|are|was|were|can|could|will|would|has|have|may|might)"
    r"(?:\s+not|n't)?|cannot|can't|won't)(?:\s+so)?" + _STOP_AT
    + r"|\b(?:yes|no)" + _STOP_AT
    + r"|\b(?:back(?:s|ed)?|support(?:s|ed)?|confirm(?:s|ed)?|contradict(?:s|ed)?|refut(?:e|es|ed)|"
    r"bears?|bore|borne|agree(?:s|d)?\s+with|disagree(?:s|d)?\s+with|"
    r"point(?:s|ed)?\s+(?:to|towards|toward|against)|(?:go|goes|went)\s+against|"
    r"evidence\s+(?:for|against|behind)|against|behind|favou?r(?:s|ed)?)\s+"
    r"(?:it\b|this\b" + _NO_NOUN + r"|that" + _STOP_AT + r")"
    + r"|\b(?:find|finds|found|show(?:s|ed|n)?|suggest(?:s|ed)?|prov(?:e|es|ed|en))\s+"
    r"(?:it" + _STOP_AT + r"|it\s+to\s+be\b|this\b" + _NO_NOUN + r"|that" + _STOP_AT + r")"
    + r"|\b(?:it|this|that)\s+(?:holds|held|stands|stood|checks|checked)\b"
    + r"|\b(?:holds?|held|stands?|stood|checks?|checked|bears?|borne)\s+(?:up|out)\b"
    + r"|\b(?:to be|is|are|was|were|not|isn't|wasn't)" + _SO
    + r"|\bthe\s+(?:opposite|reverse|other way|contrary)\b|\b(?:either|other)\s+way\s+round\b",
    re.IGNORECASE)
# The words of a claim that carry nothing of what it is about.
_EMPTY = frozenset(
    "a an the of in on at to for from by with about into over under and or but if so than then as that this these "
    "those it its they them their you your yours we our us i my me he she his her him one ones do does did done "
    "doing is are was were be been being am can cannot could will would shall should may might must has have had "
    "having not no nor never there here what which who whom whose when where why how all any some each every both "
    "either neither more most less least much many few very too also just only even still really actually".split())


def _stem(word: str) -> str:
    low = word.lower()
    for end in ("ing", "ies", "ed", "es", "s", "e", "y"):
        if low.endswith(end) and len(low) - len(end) >= 3:
            return low[:-len(end)]
    return low


def _content(text: str) -> set:
    """The words of a sentence that say what it is about, each cut to a stem."""
    text = _ANY_NOT.sub(" ", _DENIAL.sub(" ", _typed(text)))
    return {_stem(w) for w in re.findall(r"[A-Za-z]{3,}", text) if w.lower() not in _EMPTY}


def _names(asked: str, sentence: str) -> bool:
    """The sentence names something the typed claim is about: one word of
    the claim, or a word that starts as one does ("sleep", "sleeping")."""
    mine, theirs = _content(asked), _content(sentence)
    for a in mine:
        for b in theirs:
            short, long = sorted((a, b), key=len)
            if a == b or (len(short) >= 4 and long.startswith(short)) or (len(short) >= 5 and a[:5] == b[:5]):
                return True
    return False


def _without_opener(short: str, opener) -> str:
    """The short answer with its openers taken off, however many, and the
    capital put back ("No. Not really: trials found nothing" gives "Trials
    found nothing")."""
    rest = short
    while True:
        m = opener.match(rest)
        if not m or not m.end():
            break
        rest = rest[m.end():]
    rest = rest.strip()
    return rest[:1].upper() + rest[1:]


# 4. A short lead part ("Doubtful.", "Sure:", "Wishful thinking,") that names
# nothing the claim is about. An opener outside the table above answers the
# plain claim just as "No." does, and no list of openers is ever whole, so
# beside a turned label any such lead gives the fixed sentence. Short: at
# most three words once the filler words are left out, six in all.
_LEAD = re.compile(r"^\s*([^.,:;!?]+?)\s*[.,:;!?]")


def _short_lead(asked: str, rest: str) -> bool:
    m = _LEAD.match(rest)
    if not m:
        return False
    words = re.findall(r"[A-Za-z']+", m.group(1))
    if not words or len(words) > 6 or len([w for w in words if w.lower() not in _EMPTY]) > 3:
        return False
    return not _names(asked, m.group(1))


# 5. A stance word anywhere in what is left, or a bracket. The lead part is
# not the only place an answer to the plain claim can stand: it can close the
# sentence (", so doubtful."), open it at any length ("Highly doubtful based
# on current trials, ..."), or sit in brackets ("(Doubtful) ..."). The words
# are a closed class that say how sure, or which way, and not what was
# found: likelihood (doubt, likely, probably, seems, looks), right or wrong,
# yes, backing, proof and myth, and "so" as a reply ("Apparently so",
# "suggest so"), with a word of its own before it and nothing after it but a
# stop or a source. "no" counts only as a reply, as rule 3 reads it: "showed
# no effect" says what was found. A sentence that opens with "Not" ("Not
# according to the trials, ...") answers the plain claim before it says
# anything of its own.
_STANCE = re.compile(
    r"[(\[{]"
    r"|^\s*not\b"
    r"|\b(?:doubt\w*|likely|likelier|unlikely|probabl\w*|apparently|seem\w*|appears|evidently|looks|"
    r"right|wrong|correct|incorrect|true|false|yes|nope|sure|indeed|negative|affirmative|otherwise|"
    r"really|hardly|afraid|wishful|thumbs?|spot\s+on|back(?:s|ed)?\s+up|borne\s+out|"
    r"supported|unsupported|proven|unproven|myths?)\b"
    r"|\b(?!(?:even|and|or|but|if)\b)[A-Za-z']+\s+so\b"
    r"(?=\s*(?:[.,;:!?)\]]|$)|\s+(?:according|given|from|per|based|by|in)\b)",
    re.IGNORECASE)


def short_answer(stamp: str, short: str, asked: str, studies) -> str:
    """
    The short answer shown beside `stamp` for the typed claim `asked`, from
    the plain claim's own short answer `short`.

    Beside a turned label ("true" or "false") a sentence is kept only when it
    stands on its own: any opener is taken off, and what is left must be one
    sentence, must not start with a short lead part that names nothing the
    claim is about (an opener the table does not hold, such as "Doubtful."
    or "Sure,"), must hold no stance word and no bracket anywhere ("so
    doubtful", "Apparently so", "(Doubtful)"), must not take a side on "the
    claim", must not point at the
    claim or lean on it,
    must name something the claim is about, and must not argue with the
    label. Anything else gives the fixed sentence for the label.

    Beside an open label the plain claim's sentence reads the same under
    either wording unless it leans: a yes or no opener is taken off (a
    neutral one stays), and a side word or leaning words give the fixed
    sentence. A pointer that takes no side ("no trial has tested this") stays.
    """
    short = str(short or "").strip()
    fixed = fixed_sentence(stamp, studies)
    if not short:
        return fixed
    if stamp in ("true", "false"):
        if _takes_side(short):
            return fixed
        rest = _without_opener(short, _ANY_OPENER)
        if (not rest or len(breakdown.sentences(rest)) > 1 or _short_lead(asked, rest) or _STANCE.search(rest)
                or _GOES_ON.match(rest) or _POINTS.search(rest) or _LEANS.search(rest)
                or not _names(asked, rest) or breakdown.stamp_conflict(stamp, rest, "", asked) is not None):
            return fixed
        return rest
    if short in (verdict.THIN_TLDR, verdict.UNTESTED_TLDR, verdict.NO_STUDIES_TLDR):
        return short   # code's own, and it takes no side
    # Code's own "point towards yes" is a yes to the plain claim.
    if short == verdict.LOW_CERTAINTY_TLDR or _SIDE.search(short):
        return fixed
    rest = _without_opener(short, _POLAR_OPENER)
    if not rest or (rest != short and _GOES_ON.match(rest)) or _LEANS.search(rest):
        return fixed
    return rest


def row_for(asked: str, plain_row: dict, shown_plain: dict) -> dict | None:
    """
    The answer saved for `asked` (the claim as typed, a "not" wording), made
    from its plain claim's answer: `plain_row` is the plain claim's saved
    answer and `shown_plain` what its page shows (app._check_response, without
    the joined safety line). The label is the MIRROR of the label the plain
    claim's page SHOWS, so it is never surer than that page. The studies, the
    citations and the search are the plain claim's.

    The sentences were written about the plain claim. A sentence of fact
    reads the same under either wording; one that takes a side on "the claim"
    does not, so it goes from the explanation and the deeper layer. The short
    answer is the plain claim's own only where it stands on its own beside
    the typed claim's label (short_answer); otherwise it is a fixed sentence.
    None when the answer cannot be mirrored (the caller then checks the typed
    claim as it always was).
    """
    shown_plain = shown_plain or {}
    seen = shown_plain.get("verdict")
    if not plain_row or seen not in MIRROR:
        return None
    stamp = MIRROR[seen]
    short = str(shown_plain.get("tldr") or "").strip()
    # A doctor line belongs to a claim the gate refuses. One here means the
    # gate and the engine disagree about the claim: do not mirror.
    if any(short.endswith(line) for line in verdict._GUIDE_DOCTORS):
        return None
    studies = plain_row.get("studies") or []
    short = short_answer(stamp, short, asked, studies)
    explanation = str(plain_row.get("explanation") or "")
    # A page that shows no deeper layer for the plain claim (an answer resting
    # on no study) shows none for the typed one.
    deeper = plain_row.get("breakdown") if shown_plain.get("breakdown") else None
    # Under a plain yes or no every sentence about "the claim" took that side.
    # Under an open answer only a side word can turn round ("the claim is
    # overstated"); "no study tests this claim" reads the same either way.
    rated = plain_row.get("verdict") in ("true", "false")
    sided = _takes_side if rated else (lambda text: bool(_SIDE.search(text or "")))
    unsided = lambda text: " ".join(s for s in breakdown.sentences(text or "") if not sided(s))
    explanation = unsided(explanation)
    if deeper:
        deeper = {**deeper, "says": [t for t in (unsided(x) for x in deeper.get("says") or []) if t]}
    out = verdict._restamp(
        {"verdict": plain_row.get("verdict"), "tldr": short, "explanation": explanation, "breakdown": deeper,
         "still_open": plain_row.get("still_open") or ""}, stamp, short, "", asked)
    return {"verdict": stamp, "tldr": out["tldr"], "explanation": out["explanation"],
            "still_open": out["still_open"], "breakdown": out["breakdown"],
            "cited_studies": list(plain_row.get("cited_studies") or []), "studies": studies,
            "search_query": plain_row.get("search_query") or ""}
