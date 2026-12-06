"""
Which way a claim points, and whether a shown answer agrees with its label.

Every code step that writes or chooses words from the claim's own words (the
fixed-answer rows, the firm "False" label, the settled still open line, the
guidance rule, the stopping read) needs to know whether the claim says yes
("Saunas detox your body") or no ("Saunas do not detox your body"): fixed
words written for the plain claim can say the opposite of the label on a
claim that denies it. Main's behaviour on every wording is the baseline: a
step acts differently only on a claim that surely says no (surely_denies,
no_subject_harm), and where code cannot tell it behaves exactly as on main.

claim_direction(claim) gives one of three answers:
  "plain"    the claim states something, or asks it ("Do saunas detox you?").
  "negated"  the claim itself says no: not, never, cannot, n't, "is a myth",
             "it is false that", "fails to", "no evidence that", "has no
             effect", "no better than".
  "unclear"  code cannot be sure: a double negative, a question with a
             negation in it, a subject that is itself a "no" ("No amount of
             alcohol is safe", "Nothing cures a cold faster than rest", "Not
             all fats are bad"), or a word that only half denies (hardly,
             rarely).
A "not" that belongs to a part of the claim, not to the claim, is not a
denial: "Not eating breakfast causes weight gain" (about not eating), "People
who don't sleep gain weight" (about who), "not only ... but also" (says
more, not less), "no more than 200mg" (a limit). "Non-stick" and "unsafe" are
words, not denials.

agreement(verdict, claim, text) reads a shown answer against its label with
breakdown.stance, the reading the engine already uses to hold a stamp and
its takeaway together. It is a check, not a proof: see its own notes.

Code only. Nothing here changes a label, and nothing here is in a prompt.
"""
import re

PLAIN, NEGATED, UNCLEAR = "plain", "negated", "unclear"

_A = r"['’]"


def _normal(claim) -> str:
    text = str(claim or "").replace("’", "'").replace("‘", "'")
    text = re.sub(r"(?<=\w)[-‐‑](?=\w)", " ", text)
    return re.sub(r"\s+", " ", text).strip().lower()


# Frames that only ask: they point nowhere and are taken off first.
_ASK_LEAD = re.compile(r"^(?:is it (?:really )?true(?: or false)? that|is it true|true or false|fact or (?:myth|fiction)|"
                       r"myth or fact)\s*[:,]?\s*")
_ASK_TRAIL = re.compile(r"[\s,]*(?:or not|true or false|fact or (?:myth|fiction)|myth or fact)\s*[?.!]*$")

# The claim as a whole is denied by a frame around it.
_FRAME = re.compile(
    r"^is it (?:just |really |all )?(?:a )?(?:myth|hoax|lie|false|untrue)\b"
    r"|^(?:it(?:'s| is| was) (?:just |only |all |simply )?(?:a )?(?:myth|hoax|lie|false|untrue|wrong|nonsense)"
    r"(?: that)?|myth\s*:|false\s*:|debunked\s*:)\b"
    r"|\b(?:is|are|was|were|'s|'re) (?:just |only |all |simply |really )?(?:an? )?(?:total |complete |big |urban |"
    r"old wives' |health )?(?:myths?|hoax(?:es)?|lies|false|untrue|nonsense|bogus|a scam|scams)\b"
    r"|\b(?:has|have) been (?:debunked|disproven|disproved)\b|\bis (?:debunked|disproven|disproved)\b"
    r"|\b(?:there(?:'s| is| are)? )?no (?:good |real |scientific |strong |solid |clinical )?"
    r"(?:evidence|proof|data|research|studies|study) (?:that|for|to show|shows?|showing|proving|backing)\b")

# A verb said with a "not": not, never, cannot, no longer, n't, and the
# apostrophe dropped ("dont", "doesnt").
_NOT = re.compile(r"\b(?:not|never|cannot|nor|neither)\b|\bno longer\b|\w+n" + _A + r"t\b"
                  r"|\b(?:dont|doesnt|didnt|isnt|arent|wasnt|werent|cant|wont|shouldnt|wouldnt|couldnt|"
                  r"aint|hasnt|havent|mustnt|neednt)\b")

# Saying no without a "not".
_DENY = re.compile(
    r"\bfail(?:s|ed|ing)? to\b|\b(?:does|do|did) nothing\b"
    r"|\b(?:is|are|was|were) (?:completely |totally |largely )?(?:useless|ineffective|pointless|worthless)\b"
    r"|\bno (?:better|worse|more effective|less effective|safer|healthier|different)\b")

# A "no" or "nothing" after the subject, before a noun: "has no effect on",
# "makes no difference", "helps nothing".
_NO_LATER = re.compile(r"(?<=\S)\s+(?:no|none|nothing|nobody|no one)\b")
# "no doubt", "no question", "no wonder": they affirm, they do not deny.
_AFFIRM = re.compile(r"\b(?:no doubt|no question|no wonder|no matter|without (?:a |any )?doubt|no surprise)\b")
# "no more than 200mg", "no less than 2 litres": a limit, not a denial.
_LIMIT = re.compile(r"\bno (?:more|less|fewer|later|earlier|longer|sooner) than (?:a |an |one |two |three |"
                    r"four |five |six |seven |eight |nine |ten |twelve |\d)")

# Words with a "no" or "not" in them that leave the claim pointing its own
# way: a contrast after the claim ("Vaccines cause autism, not genetics"), a
# "no" that only adds a condition or a reassurance ("with no side effects",
# "no chemo needed", "nothing to worry about", "there's no denying it"), and
# "nothing but" (only).
_KEEPS_WAY = re.compile(
    r",\s*(?:and |but )?not (?:\w+ ){0,2}\w+(?=\s*(?:,|$))"
    r"|\bwith (?:no|zero)\b"
    r"|\b(?:no|zero) (?:\w+ ){0,2}?(?:needed|required|necessary)\b"
    r"|\bnothing (?:to (?:worry|fear) about|but)\b|\bno (?:need to worry|worries)\b"
    r"|\b(?:there's |there is )?no denying(?: it)?\b|\bno questions? asked\b")
# A "not" on a word that already says no ("Coffee is not unhealthy"): a
# double negative, so unclear.
_NOT_UN = re.compile(r"(?:\bnot|\bnever|n't)\s+(?:\w+ly\s+)?un(?!til\b|der|less\b|it|ion|iver)\w{3,}")

# A subject that is itself a "no": code cannot say which plain claim it
# denies, so it is unclear.
_NO_SUBJECT = re.compile(r"^(?:no|none|nothing|nobody|no one|neither|not (?:all|every|everyone|everybody|many|"
                         r"much|most|any|always|necessarily all))\b")
# A "not" that opens the claim before a verb in -ing is part of the subject:
# "Not eating breakfast causes weight gain".
_NOT_GERUND = re.compile(r"^not \w+ing\b")
# Words that only half deny.
_HALF = re.compile(r"\b(?:hardly|barely|rarely|seldom|scarcely)\b")
# "not only ... but", "not just": says more, not less.
_NOT_ONLY = re.compile(r"\bnot (?:only|just|merely|simply)\b")
# A negation inside a clause about who or when belongs to that clause:
# "people who don't sleep", "if you do not eat".
_SUBORDINATE = frozenset("who whom whose that which if when whenever because unless until while where".split())


def _cues(text: str) -> tuple[int, bool]:
    """(denials, unclear) in the normalised claim `text`. Each denial is one
    span of the claim; spans that overlap ("no evidence that", "no better
    than") count once."""
    kept, unclear = _spans(text)
    return len(kept), unclear


def _spans(text: str) -> tuple[list[tuple[int, int]], bool]:
    """The denial spans in the normalised claim `text`, and whether it is
    unclear (_cues)."""
    unclear = bool((_NO_SUBJECT.search(text) and not _FRAME.match(text)) or _HALF.search(text)
                   or _NOT_UN.search(text))
    blank = lambda m: " " * len(m.group(0))
    body = _KEEPS_WAY.sub(blank, _AFFIRM.sub(blank, _NOT_ONLY.sub(blank, _LIMIT.sub(blank, text))))
    if _NOT_GERUND.search(body):
        body = "   " + body[3:]
    spans = [m.span() for m in _FRAME.finditer(body)]
    framed = bool(spans)

    def denied_before(at: int) -> bool:
        return any(b <= at for _, b in spans)

    for m in _NOT.finditer(body):
        head = body[:m.start()].split()[-3:]
        # A "not" inside a clause about who or when is the clause's, unless
        # the claim has already said no before it: then it is a double
        # negative ("It is not true that saunas don't detox you").
        if _SUBORDINATE.intersection(head) and not framed and not denied_before(m.start()):
            continue
        spans.append(m.span())
    spans += [m.span() for m in _DENY.finditer(body)]
    for m in _NO_LATER.finditer(body):
        a, b = m.start() + len(m.group(0)) - len(m.group(0).lstrip()), m.end()
        # "Stop statins if you have no side effects": the clause's, as above.
        if _SUBORDINATE.intersection(body[:a].split()[-3:]) and not framed and not denied_before(a):
            continue
        spans.append((a, b))
    kept = []
    for a, b in sorted(spans):
        if kept and a < kept[-1][1]:
            kept[-1] = (kept[-1][0], max(b, kept[-1][1]))
        else:
            kept.append((a, b))
    return kept, unclear


def claim_direction(claim) -> str:
    """"plain", "negated" or "unclear" (module notes)."""
    text = _normal(claim)
    if not text:
        return UNCLEAR
    # "Is it true that eggs don't raise cholesterol?" only asks about the
    # statement after its lead: that statement is read, not the question.
    question = text.rstrip().endswith("?") and not _ASK_LEAD.match(text)
    text = _asked(text)
    if not text:
        return UNCLEAR
    denials, unclear = _cues(text)
    if unclear:
        return UNCLEAR
    if denials == 0:
        return PLAIN
    if denials == 1 and not question:
        return NEGATED
    return UNCLEAR


def _asked(claim) -> str:
    """The normalised claim with the frames that only ask taken off."""
    text = _normal(claim)
    return _ASK_TRAIL.sub("", _ASK_LEAD.sub("", text)).strip().rstrip("?.! ")


def plain_form(claim) -> str | None:
    """For a claim that says no, the claim with its one denial taken out, in
    lower case ("Vaccines don't work" gives "vaccines work"; "It's a myth
    that saunas detox you" gives "saunas detox you"). Not always good
    English: it is for word readers that ask what the plain claim would be,
    never for a reader to see. None for any other claim."""
    if claim_direction(claim) != NEGATED:
        return None
    text = _asked(claim)
    spans, _unclear = _spans(text)
    if len(spans) != 1:
        return None
    a, b = spans[0]
    return re.sub(r"\s+", " ", text[:a] + " " + text[b:]).strip()


def no_subject(claim) -> bool:
    """Whether the claim's subject is itself a "no" ("Nothing in vaccines
    causes autism", "No amount of alcohol is safe"): a reader of the claim's
    words cannot tell which plain claim it denies."""
    text = _asked(claim)
    return bool(_NO_SUBJECT.search(text)) and not _FRAME.match(text)


def is_plain(claim) -> bool:
    """Whether code may treat the claim as the plain claim, pointing the way
    its words say."""
    return claim_direction(claim) == PLAIN


def is_negated(claim) -> bool:
    return claim_direction(claim) == NEGATED


# ---- What a code step may act on ---------------------------------------------
# Main's behaviour on every wording is the baseline, and a step keeps it
# unless the claim SURELY says no to the thing the step reads. Unclear means
# main's behaviour. A plain claim with a "no" or "not" somewhere in it
# ("Vaccines cause autism and doctors won't admit it", "Fluoride is poison and
# no one should drink it") must reach every step exactly as on main, so a
# misread here can only ever cost a fix on a claim that says no, never add a
# change to one that does not.
#
# surely_denies needs three things: this reader calls the claim negated, the
# engine's own reader (breakdown.claim_denies) agrees, and the one denial
# sits in the claim's first clause, where its main verb is. A later clause
# that has a verb before it, or that starts a new subject ("you", "doctors",
# "no one", "there"), is a clause of its own: "Mouth taping fixes snoring and
# you won't need a CPAP" says yes to mouth taping. "Garlic and honey do not
# fight the flu" has no verb before its "and", so the denial is in the
# first clause.
_CLAUSE_VERB = re.compile(
    r"\b(?:is|are|was|were|be|been|has|have|had|do|does|did|can|could|will|would|should|must|may|might|"
    r"causes?|caused|cures?|cured|treats?|stops?|quit|skip|helps?|fix(?:es)?|works?|makes?|needs?|takes?|"
    r"eats?|drinks?|prevents?|gives?|lowers?|raises?|reduces?|increases?|improves?|boosts?|detox(?:es)?|"
    r"fights?|kills?|burns?|protects?|heals?|leads?|beats?|avoid)\b|'s\b|'re\b")
_NEW_SUBJECT = re.compile(r"(?:you|they|we|i|he|she|it|there|doctors?|people|experts?|scientists?|nobody|no one|"
                          r"nothing|none|everyone|everybody|anyone)\b")
_BREAK = re.compile(r"\s*[,;:]\s*(?:and |but |so |yet )?|\s+(?:and|but|so|yet|because|or|while)\s+")


def _first_clause_end(text: str) -> int:
    """Where the first clause of the normalised claim `text` ends."""
    for m in _BREAK.finditer(text):
        if _CLAUSE_VERB.search(text[:m.start()]) or _NEW_SUBJECT.match(text[m.end():]):
            return m.start()
    return len(text)


def surely_denies(claim) -> bool:
    """Whether the claim surely says no to its own main statement (notes
    above). The one test every code step uses before it acts differently
    from main on a claim that says no."""
    import breakdown  # late: breakdown reads this module
    if claim_direction(claim) != NEGATED or not breakdown.claim_denies(str(claim or "")):
        return False
    text = _asked(claim)
    spans, _unclear = _spans(text)
    # Nothing may follow the denied clause: a second clause after the denial
    # ("Don't skip insulin, skip the doctor instead", "Do not stop taking
    # statins; they cause dementia") can carry the claim's real point.
    if len(spans) == 1 and _BREAK.search(text[spans[0][0]:].rstrip(" .!?")):
        return False
    return len(spans) == 1 and spans[0][0] < _first_clause_end(text)


# A subject that is a "no", then a harm word as its verb: "Nothing in vaccines
# causes autism", "No vaccine is linked to autism". The only no-subject shape
# that surely denies a harm; "No child needs vaccines" and "No vaccine is safe"
# are claims against the practice and are read as on main.
_HARM_VERB = re.compile(r"(?:causes?|caused|causing|leads? to|led to|gives?|gave|triggers?|triggered|"
                        r"(?:is|are|was|were) (?:linked|connected|associated|tied|related|a cause|the cause))\b")
_SUBJECT_ENDS = frozenset("is are was were be has have had do does did can could will would should must may might "
                          "need needs get gets make makes that which who , ; :".split())
# A "no" that is not the subject's denial: "Nothing but vaccines cause
# autism", "Nothing causes autism like vaccines", "Nothing else causes autism,
# it is the vaccines", "Nobody talks about how vaccines cause autism", "No doubt
# vaccines cause autism". Any of these words in the first stretch of the claim
# (up to a comma, colon, semicolon or full stop) and the claim is read as on main.
_NO_SUBJECT_TURNS = re.compile(r"\b(?:but|else|other|except|like|than|how|about|doubt|wonder)\b")


def no_subject_harm(claim) -> bool:
    """Whether the claim is a "no" subject whose verb is a harm word (above).
    A closed shape only: it starts "Nothing in", "None of", or "No <one word>"
    straight followed by a harm verb ("No vaccine is linked to autism"), and
    is one clause (no _BREAK). "Nothing causes autism besides vaccines",
    "Nobody admits vaccines cause autism" and "Nothing causes autism, except
    vaccines" are read as on main. The turn words above still apply inside
    the shape: "Nothing in the world causes autism like vaccines" starts
    "Nothing in" and is a claim that vaccines cause autism."""
    text = _asked(claim)
    if (not re.match(r"(?:nothing in|none of|no \w+ (?:is |are |was |were )?(?:causes?|caused|leads? to|led to|gives?|"
                     r"triggers?|linked|connected|associated|tied|related)\b)", text)
            or _BREAK.search(text.rstrip(" .!?"))):
        return False
    m = re.match(r"(?:no one|nobody|nothing|none|no)\b", text)
    if not m or _FRAME.match(text):
        return False
    if _NO_SUBJECT_TURNS.search(re.split(r"[,;:.]", text[m.end():])[0]):
        return False
    words = re.findall(r"[\w']+|[,;:]", text[m.end():])
    for i, word in enumerate(words[:6]):
        if _HARM_VERB.match(" ".join(words[i:i + 3])):
            return True
        if word in _SUBJECT_ENDS:
            return False
    return False


# ---- Code's own words ------------------------------------------------------------
# Fixed words (a fixed-answer row, the firm "False", the settled still open
# line) are written for the plain claim. Words for a label that takes a side
# (true, false) agree with that label only on a claim that points the way its
# words say; words for complicated and insufficient say the question is open,
# which is true however it was asked. This is the deterministic agreement
# check: exact for code's words, because their direction is known when they
# are written.
SIDES = ("true", "false")


def fixed_words_fit(verdict: str, claim) -> bool:
    """Whether words written for the plain claim under `verdict` may stand
    beside that label on `claim`: always, unless the label takes a side and
    the claim surely says no to its own main statement, the row's subject
    and verb (surely_denies). Any other wording is read as on main."""
    return verdict not in SIDES or not surely_denies(claim)


# ---- Does a shown answer agree with its label? --------------------------------
# "agrees"      the answer says what the label says, or hedges (mixed).
# "weaker"      the answer says less than the label ("not enough good research
#               to say" under "Likely false"): never surer, so never a
#               contradiction.
# "surer"       a plain yes or no under "It's complicated" or "Not enough
#               evidence": surer than the label.
# "contradicts" a plain no under "Likely true", a plain yes under "Likely
#               false" (yes and no are to the claim as written, so on a claim
#               that says no they swap places).
# "unknown"     the answer is a plain yes or no, but code cannot be sure
#               which way the claim points (claim_direction is "unclear", or
#               it and breakdown.claim_denies, the engine's own reader,
#               disagree), so it cannot say which way the answer points
#               either.
#
# Limits, stated plainly: it reads the first sentence only, through
# breakdown.stance, which reads words, not meaning. A hedge word anywhere
# ("may", "some") makes a sentence "mixed", which agrees with every label;
# a sentence about other words than the claim's is "mixed" too. So "agrees"
# means no contradiction was found, never that there is none. And stance
# misses some ways of saying "untested": "Not enough good research has
# tested whether saunas detox you" reads as a yes, because only "no studies",
# "not tested" and the like are known. It is not
# reliable enough to act on: it reads the mouth taping row's own "Studies have
# not shown a clear benefit of mouth taping for sleep" as a yes to "Mouth
# taping helps you sleep". So code steps gate on claim_direction, which is
# narrow and tested, and this check only reports: tests and
# scripts/negation_check.py use it as a screen that finds plain cases.
_TABLE = {
    "true": {"yes": "agrees", "mixed": "agrees", "untested": "weaker", "no": "contradicts"},
    "false": {"no": "agrees", "mixed": "agrees", "untested": "weaker", "yes": "contradicts"},
    "complicated": {"mixed": "agrees", "untested": "weaker", "yes": "surer", "no": "surer"},
    "insufficient": {"untested": "agrees", "mixed": "agrees", "yes": "surer", "no": "surer"},
}


def agreement(verdict: str, claim, text) -> str:
    """How `text` (a short answer) stands to the label for `verdict` on
    `claim`: agrees, weaker, surer, contradicts or unknown (notes above)."""
    import breakdown  # late: breakdown reads this module
    if verdict not in _TABLE or not str(text or "").strip():
        return "unknown"
    said = breakdown.stance(str(text), str(claim or ""))
    if said in ("yes", "no"):
        direction = claim_direction(claim)
        if direction == UNCLEAR or breakdown.claim_denies(str(claim or "")) != (direction == NEGATED):
            return "unknown"
    return _TABLE[verdict].get(said, "unknown")


def contradicts(verdict: str, claim, text) -> bool:
    return agreement(verdict, claim, text) == "contradicts"


def reads_opposite(verdict: str, claim, text) -> bool:
    """A "Likely false" on a claim that says no, beside a short answer whose
    first sentence speaks of the claim's subject and says yes without a
    single "not" ("Saunas do not detox your body": "Likely false", "Studies
    show saunas do help remove some toxins from your body"). The two agree
    in logic, and agreement() says so, but a reader who takes the label as
    being about saunas and detox reads them as opposite. A hedge ("some")
    does not clear it: the sentence still points the other way from the
    claim. Reported, never acted on."""
    import breakdown  # late
    if verdict != "false" or claim_direction(claim) != NEGATED or not str(text or "").strip():
        return False
    first = (breakdown.sentences(str(text)) or [""])[0].strip().rstrip(".")
    if not first or claim_direction(first) != PLAIN or not breakdown._echoes(first, str(claim or "")):
        return False
    return breakdown._plain_stance(first, str(claim or "")) not in ("no", "untested")
