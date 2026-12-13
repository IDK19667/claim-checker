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
    if _ADVERB.match(word):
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
