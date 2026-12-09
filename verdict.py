"""
Two small AI calls that sit around the PubMed lookup:

  1. extract_search_terms(claim) -> a good PubMed search string for the claim,
     and the claim itself with its spelling fixed
  2. weigh_evidence(claim, studies) -> a verdict + plain-English explanation
     that actually weighs study quality (a large clinical trial should
     outrank a single small preliminary study), instead of treating
     every result as equally strong evidence.

Provider selection (checked in this order):
  - LLM_PROVIDER env var, if set ("gemini" or "anthropic")
  - GEMINI_API_KEY set     -> Gemini (free tier available, no card needed)
  - ANTHROPIC_API_KEY set  -> Claude
  - neither                -> RuntimeError with setup instructions

Note on the Gemini free tier: Google's terms say free-tier content may be
used to improve their products. The paid tier does not. Worth knowing
before pointing a classroom at it.
"""

import difflib
import hashlib
import json
import logging
import os
import re
import contextvars
import threading
import time
from time import monotonic as _mono

from concurrent.futures import ThreadPoolExecutor, TimeoutError as _FutureTimeout

import breakdown
import evidence
import negation
import pubmed
import safety_lines

# "insufficient" is "Not enough evidence": nothing found tests the claim.
# It is not a softer "complicated", which is for real evidence that is
# mixed, partial, narrow or uncertain. See DECISIONS.md.
VALID_VERDICTS = ("true", "false", "complicated", "insufficient")

ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")

_anthropic_client = None
_gemini_client = None


class ProviderError(Exception):
    """
    Normalized failure from whichever provider is in use, so app.py can
    map it to a sensible HTTP response without knowing the provider.
    kind: "auth" | "rate_limit" | "unavailable" | "other"
    way_out: "" when trying again is the way out; "reword" when only other
    words can help (a retry would be declined again); "either" when a retry
    may or may not help, so trying other words is offered beside it.
    """

    def __init__(self, kind: str, detail: str = "", way_out: str = "", code=None):
        super().__init__(detail or kind)
        self.kind = kind
        self.detail = detail
        self.way_out = way_out
        # The provider's status code, for the log only: `detail` is shown to
        # readers and never carries a number they cannot act on.
        self.code = code


def _key(name: str) -> str | None:
    """Env var value, treating the .env.example placeholders as unset."""
    v = (os.environ.get(name) or "").strip()
    if not v or v.startswith("your_"):
        return None
    return v


def provider() -> str:
    forced = (os.environ.get("LLM_PROVIDER") or "").strip().lower()
    if forced in ("gemini", "anthropic"):
        return forced
    if _key("GEMINI_API_KEY"):
        return "gemini"
    if _key("ANTHROPIC_API_KEY"):
        return "anthropic"
    raise RuntimeError(
        "No AI provider key is set. Copy .env.example to .env and add either "
        "GEMINI_API_KEY (free at aistudio.google.com) or ANTHROPIC_API_KEY "
        "(console.anthropic.com)."
    )


def model_name() -> str:
    return GEMINI_MODEL if provider() == "gemini" else ANTHROPIC_MODEL


# The source files that decide an answer: the search (pubmed.py), the screens
# and certainty rules (evidence.py), the weighing, gates and wording
# (verdict.py, breakdown.py) and what counts as a sound saved record
# (display.py). Not app.py: what it does to an answer it does again on every
# render, so a saved answer gets its changes without being made again.
ANSWER_FILES = ("verdict.py", "evidence.py", "pubmed.py", "breakdown.py", "display.py")


def _method_stamp() -> str:
    """
    A short hash of the code that decides an answer, and of the model that
    reads it, worked out once at start-up. Any deploy that changes one of
    those files, or the provider or model in force, changes the stamp, so a
    saved answer made by other code is never kept as if this code had made it.
    When a file cannot be read (a deploy that ships no source, say) the stamp
    is empty and a warning is logged: the app still starts, and an empty
    stamp keeps nothing (app._steady) and is never stored (db).
    """
    h = hashlib.sha256()
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        for name in ANSWER_FILES:
            with open(os.path.join(here, name), "rb") as f:
                h.update(name.encode() + b"\0" + f.read() + b"\0")
    except Exception as e:  # noqa: BLE001 — start-up must never fail on this
        logging.getLogger("evident.stamp").warning(
            "No method stamp: could not read the answer files (%s); saved answers will not be kept",
            type(e).__name__)
        return ""
    try:
        mode = f"{provider()}/{model_name()}"
    except RuntimeError:
        mode = "none"
    h.update(mode.encode())
    return h.hexdigest()[:12]


METHOD_STAMP = _method_stamp()


def provider_label() -> str:
    """Plain-English name of the AI service, for the privacy page. Never raises."""
    try:
        return "Google's Gemini API" if provider() == "gemini" else "Anthropic's Claude API"
    except RuntimeError:
        return "an AI model API"


# ---------------------------------------------------------------------
# Provider back-ends. Each exposes the same two primitives:
#   _text(prompt, max_tokens)          -> str
#   _json(prompt, schema, max_tokens)  -> (raw_text, stop_note)
# stop_note is None on a normal finish, else a short reason string.
# ---------------------------------------------------------------------

# ---------------------------------------------------------------------
# A hard limit on every live model call
#
# Total wall-clock time of one call, retries and their pauses included (a
# slow drip of bytes cannot defeat it, as a socket read timeout could). The
# call runs on its own daemon thread, never on a shared pool, so one that
# outlives its limit is abandoned without blocking any later check. One
# named limit per kind of call, in seconds. The calls of one check add up
# to more than the ceiling below, so the ceiling is the worst case. A
# timeout ends the check with ModelTimeout, never a verdict.
# ---------------------------------------------------------------------
QUERY_CALL_SECONDS = 20       # recorded real calls: under 8 s
VERDICT_CALL_SECONDS = 60     # recorded real verdict calls: at most 5.1 s; the redo has its own
GUIDANCE_CALL_SECONDS = 25
FAITHFUL_CALL_SECONDS = 30
DIRECTION_CALL_SECONDS = 20
DEFAULT_CALL_SECONDS = 30     # any call that names no limit
# One ceiling for a whole check, wall clock from its start, pool queue waits
# included. Worst case of a check is this, plus at most a second of slack.
CHECK_CEILING_SECONDS = 150
# Calls past their limit whose threads are still alive. The provider
# clients carry a request timeout just above each limit, so an abandoned
# thread ends by itself; past this many a new call fails at once.
MAX_ABANDONED = 24
REQUEST_SLACK = 2.0
_abandoned = 0
_abandon_lock = threading.Lock()
# Set by app.py for the length of a check (absolute, time.monotonic()).
DEADLINE = contextvars.ContextVar("verdict_deadline", default=None)
# Set inside each call's own thread: when its limit ends.
CALL_END = contextvars.ContextVar("verdict_call_end", default=None)

TIMEOUT_MESSAGE = ("We couldn't check this right now: the AI service took too long to answer. "
                   "Try again in a minute.")


class ModelTimeout(Exception):
    """A live model call ran past its limit. Not a ProviderError: the calls
    that fail open on one (faithfulness, guidance, direction) must not fail
    open on this, because a check that could not finish has no answer."""


def _request_seconds() -> float | None:
    """The request timeout a client call carries: what is left of this call's
    limit plus a little, so an abandoned thread ends by itself."""
    end = CALL_END.get()
    return None if end is None else max(1.0, end - _mono()) + REQUEST_SLACK


def _within(seconds: float, fn, *args):
    global _abandoned
    deadline = DEADLINE.get()
    if deadline is not None:
        seconds = min(seconds, deadline - _mono())
        if seconds <= 0:
            raise ModelTimeout("the check ran past its overall time limit")
    with _abandon_lock:
        if _abandoned >= MAX_ABANDONED:
            raise ModelTimeout("too many model calls are still hung")
    box = {}
    done = threading.Event()
    state = {"abandoned": False}
    ctx = contextvars.copy_context()
    end = _mono() + seconds

    def call():
        CALL_END.set(end)
        return fn(*args)

    def run():
        global _abandoned
        try:
            box["value"] = ctx.run(call)
        except BaseException as e:  # noqa: BLE001 - handed to the caller below
            box["error"] = e
        finally:
            with _abandon_lock:
                done.set()
                if state["abandoned"]:
                    _abandoned -= 1

    threading.Thread(target=run, daemon=True, name="model-call").start()
    if not done.wait(seconds):
        with _abandon_lock:
            if not done.is_set():
                state["abandoned"] = True
                _abandoned += 1
        if state["abandoned"]:
            raise ModelTimeout(f"a model call ran past {seconds:.0f} seconds")
    if "error" in box:
        raise box["error"]
    return box["value"]


def _collect(future, seconds: float):
    """future.result(), with the call's limit counted from when it was
    submitted (queue wait included) and the check's overall ceiling."""
    left = seconds + 1.0 - (_mono() - getattr(future, "since", _mono()))
    deadline = DEADLINE.get()
    if deadline is not None:
        left = min(left, deadline - _mono())
    try:
        return future.result(timeout=max(0.0, left))
    except _FutureTimeout:
        future.cancel()
        raise ModelTimeout(f"a model call ran past {seconds:.0f} seconds") from None


def _anthropic():
    global _anthropic_client
    if _anthropic_client is None:
        import anthropic

        api_key = _key("ANTHROPIC_API_KEY")
        if not api_key:
            raise RuntimeError(
                "ANTHROPIC_API_KEY is not set. Copy .env.example to .env "
                "and add your key from console.anthropic.com."
            )
        _anthropic_client = anthropic.Anthropic(api_key=api_key)
    return _anthropic_client


def _bounded(client):
    """The client with this call's request timeout and no retry of its own: a
    retry must not outlive the call's limit."""
    t = _request_seconds()
    return client if t is None else client.with_options(timeout=t, max_retries=0)


def _anthropic_text_of(message) -> str:
    # Current models can return thinking blocks ahead of the text, so
    # message.content[0] is not guaranteed to be text.
    return "".join(b.text for b in message.content if b.type == "text").strip()


def _anthropic_wrap(fn):
    import anthropic

    try:
        return fn()
    except anthropic.AuthenticationError:
        raise ProviderError("auth", "The ANTHROPIC_API_KEY in .env was rejected. "
                                    "Check it at console.anthropic.com.")
    except anthropic.RateLimitError:
        raise ProviderError("rate_limit", "The AI service is rate-limited right now.")
    except anthropic.APIConnectionError:
        raise ProviderError("unavailable", "Couldn't reach the AI service.")
    except anthropic.APIStatusError as e:
        raise ProviderError("other", "The AI service returned an error.", code=e.status_code)


def _anthropic_text(prompt: str, max_tokens: int, temperature: float | None = None) -> str:
    client = _anthropic()
    extra = {} if temperature is None else {"temperature": temperature}

    def go():
        m = _bounded(client).messages.create(
            model=ANTHROPIC_MODEL,
            max_tokens=max_tokens,
            # Trivial task: no reasoning needed, and thinking tokens would
            # otherwise count against max_tokens.
            thinking={"type": "disabled"},
            messages=[{"role": "user", "content": prompt}],
            **extra,
        )
        return _anthropic_text_of(m)

    return _anthropic_wrap(go)


def _anthropic_json(prompt: str, schema: dict, max_tokens: int, temperature: float | None = None):
    # `temperature` is accepted and ignored: thinking is on for this call,
    # and the API refuses any temperature but the default while it is.
    client = _anthropic()

    def go():
        m = _bounded(client).messages.create(
            model=ANTHROPIC_MODEL,
            # Thinking is on by default for this model and counts against
            # max_tokens, so leave room for it plus the short JSON answer.
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": prompt}],
            output_config={"format": {"type": "json_schema", "schema": schema}},
        )
        if m.stop_reason == "refusal":
            return "", DECLINED
        if m.stop_reason == "max_tokens":
            return "", CUT_OFF
        return _anthropic_text_of(m), None

    return _anthropic_wrap(go)


def _gemini():
    global _gemini_client
    if _gemini_client is None:
        from google import genai

        api_key = _key("GEMINI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "GEMINI_API_KEY is not set. Copy .env.example to .env and add "
                "your free key from aistudio.google.com."
            )
        _gemini_client = genai.Client(api_key=api_key)
    return _gemini_client


# Seconds to wait before the second and the third try of one Gemini call.
GEMINI_RETRY_PAUSES = (1.0, 3.0)
_provider_log = logging.getLogger("evident.provider")


def _unreachable():
    """What a call that never got an answer raises: a dropped or refused
    connection, a failed host lookup, a time-out. google.genai sends through
    httpx, whose errors are not OSErrors, so both kinds are named."""
    import httpx
    return (httpx.TransportError, OSError)


def _gemini_wrap(fn):
    from google.genai import errors
    unreachable = _unreachable()

    try:
        # A busy (5xx) or rate-limited (429) call is asked again, up to twice,
        # and so is one that never reached the service (a dropped connection,
        # a failed lookup, a time-out). Anything else, a bad key included,
        # fails on the first try as before.
        for attempt in range(len(GEMINI_RETRY_PAUSES) + 1):
            try:
                return fn()
            except (errors.ServerError, errors.ClientError, *unreachable) as e:
                code = getattr(e, "code", None)
                retryable = isinstance(e, (errors.ServerError, *unreachable)) or code == 429
                if not retryable or attempt >= len(GEMINI_RETRY_PAUSES):
                    raise
                pause = GEMINI_RETRY_PAUSES[attempt]
                end = CALL_END.get()
                if end is not None and _mono() + pause >= end:
                    raise  # a retry would outlive this call's limit
                _provider_log.warning("Gemini returned %s; trying again in %ss (try %d of %d)",
                                      code if code is not None else type(e).__name__, pause,
                                      attempt + 2, len(GEMINI_RETRY_PAUSES) + 1)
                time.sleep(pause)
    except errors.ClientError as e:
        code = getattr(e, "code", None)
        status = str(getattr(e, "status", "") or "")
        msg = str(getattr(e, "message", "") or "")
        # Gemini reports a bad key as 400 INVALID_ARGUMENT "API key not
        # valid", not 401/403, so check the message too.
        if (code in (401, 403)
                or status in ("UNAUTHENTICATED", "PERMISSION_DENIED")
                or "api key" in msg.lower()):
            raise ProviderError("auth", "The GEMINI_API_KEY in .env was rejected. "
                                        "Check it at aistudio.google.com.")
        if code == 429:
            raise ProviderError("rate_limit", "The free Gemini tier is rate-limited right now.")
        raise ProviderError("other", "The AI service returned an error.", code=code)
    except errors.ServerError as e:
        raise ProviderError("unavailable", "The AI service is having trouble.", code=getattr(e, "code", None))
    except errors.APIError as e:
        raise ProviderError("other", "The AI service returned an error.", code=getattr(e, "code", None))
    except unreachable:
        # The same answer as a busy service: it is one, from the reader's side.
        raise ProviderError("unavailable", "The AI service is having trouble.")


def _with_timeout(config: dict) -> dict:
    """The call's config with this call's request timeout (milliseconds)."""
    t = _request_seconds()
    return config if t is None else {**config, "http_options": {"timeout": int(t * 1000)}}


def _gemini_text(prompt: str, max_tokens: int, temperature: float | None = None) -> str:
    client = _gemini()
    config = {
        "max_output_tokens": max_tokens,
        # No tools here; this just silences the SDK's AFC warning.
        "automatic_function_calling": {"disable": True},
    }
    if temperature is not None:
        config["temperature"] = temperature
        if temperature == 0:
            # A fixed seed too: temperature 0 alone still varies run to run.
            config["seed"] = 0

    def go():
        r = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=_with_timeout(config),
        )
        return (r.text or "").strip()

    return _gemini_wrap(go)


def _gemini_json(prompt: str, schema: dict, max_tokens: int, temperature: float | None = None):
    client = _gemini()
    config = {
        "max_output_tokens": max_tokens,
        "response_mime_type": "application/json",
        "response_json_schema": schema,
        "automatic_function_calling": {"disable": True},
    }
    if temperature is not None:
        config["temperature"] = temperature
        if temperature == 0:
            # A fixed seed too: temperature 0 alone still varies run to run.
            config["seed"] = 0

    def go():
        r = client.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=_with_timeout(config),
        )
        text = (r.text or "").strip()
        finish = None
        try:
            finish = str(r.candidates[0].finish_reason)
        except (AttributeError, IndexError, TypeError):
            pass
        if finish and "MAX_TOKENS" in finish:
            return text, CUT_OFF
        if not text:
            return "", DECLINED
        return text, None

    return _gemini_wrap(go)


def _complete_text(prompt: str, max_tokens: int, temperature: float | None = None,
                   limit: float | None = None) -> str:
    call = _gemini_text if provider() == "gemini" else _anthropic_text
    return _within(DEFAULT_CALL_SECONDS if limit is None else limit,
                   call, prompt, max_tokens, temperature)


# ---------------------------------------------------------------------
# The faithfulness check: one more call, after the answer is final
#
# The gates check that every figure is in an abstract. They cannot check
# that a figure belongs to the group the sentence names (the yoga arm, not
# the walking arm), that a line agrees with its study's own conclusion,
# or that a study's headline finding made it in at all. That takes a
# reading, so the short answer and each "What the research says" line are
# read once more against the abstracts they cite. A line that fails is
# rewritten, through the same gates as everything else, or dropped. The
# call fails open: when it cannot run, the answer stands as it was.
# ---------------------------------------------------------------------

_faith_log = logging.getLogger("evident.faithful")

FAITHFUL_SCHEMA = {
    "type": "object",
    "properties": {
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "line": {"type": "integer"},
                    "verdict": {"type": "string", "enum": ["ok", "rewrite", "drop"]},
                    "problem": {"type": "string",
                                "enum": ["none", "direction", "group", "unsupported"]},
                    "rewrite": {"type": "string"},
                },
                "required": ["line", "verdict", "problem", "rewrite"],
            },
        },
        "missing": {"type": "string"},
    },
    "required": ["lines", "missing"],
}


# The verdict label as the page prints it (app.VERDICT_LABELS; a test keeps
# the two the same). The faithfulness call is shown it, so a short answer can
# be held to the label; the call can never change the label itself.
READER_LABELS = {"true": "Likely true", "false": "Likely false",
                 "complicated": "It's complicated", "insufficient": "Not enough evidence"}


def _faithful_prompt(claim: str, tldr: str, lines: list[str], numbers: list[int],
                     studies: list[dict], verdict: str = "") -> str:
    shown = "\n\n".join(
        f"[Study {n}] \"{studies[n - 1].get('title')}\"\n"
        f"Abstract: {(studies[n - 1].get('abstract') or '(no abstract)').strip()[:2500]}"
        for n in numbers)
    listed = "\n".join([f'L0 (the short answer): "{tldr}"' if tldr else "L0: (none)"]
                        + [f'L{i}: "{t}"' for i, t in enumerate(lines, 1)])
    return f"""You are checking a summary of health research against the abstracts it
cites, before a reader sees it.

Claim: "{claim}"

The verdict label the reader sees with it (fixed, not yours to change): "{READER_LABELS.get(verdict, verdict or 'none given')}"

The studies the summary relies on:

{shown}

The lines to check:

{listed}

For every line, L0 included, say:
"ok" when everything it states matches the abstract it cites;
"rewrite" when it fails any of these, with the corrected line in "rewrite":
  direction: it points the other way from, or says more than, that study's own
  conclusion;
  group: a number it gives belongs to a different group from the one it names
  (one arm of the trial and not another, one subgroup and not everyone);
  unsupported: it states something the abstract does not say, including any
  result, "no change" and "nobody" included, for an outcome that abstract never
  says the study measured;
"drop" when the abstract cannot support any version of it.
Give "problem" as the failure, or "none" for ok. Leave "rewrite" empty unless
the verdict is rewrite.

L0 is the short answer. It cites no study: check it against all of them. A
rewrite of it keeps its yes, no or mixed answer and fixes only what is wrong.
L0 also answers the claim as it was asked: its first words take the claim's own subject and direction and agree with the verdict label above; under "Not enough evidence" or "It's complicated" it says that about the claim as asked and never states the claim as fact; it is never surer than the label and the studies. Restating never turns "trials that cut X lowered Y" into "X causes Y" unless the abstracts compare more X with less X, and keeps every number, dose and group the short answer already names. Most short answers already do this, and those are "ok" and stay word for word as they are: rewrite L0 for this only when it answers a different subject or the other direction, or argues with the label.
Any other rewrite keeps its own citation, "(Study N)", and cites nothing else.

Then "missing": if one study's own headline finding, what its conclusion says
it found about this claim, is in none of the lines, write one plain sentence
stating it, ending with its citation "(Study N)". Otherwise "".

Write the way the lines are written: plain words a 12-year-old can follow,
numbers as digits, no dashes. Never add a number the abstract does not print.

Return JSON: {{"lines": [{{"line": 0, "verdict": "ok", "problem": "none",
"rewrite": ""}}], "missing": ""}}."""


# The takeaways code writes for itself are not the model's reading of a
# study, so there is nothing in an abstract to hold them to.
def _code_takeaway(tldr: str) -> bool:
    fixed = {UNTESTED_TLDR, NO_STUDIES_TLDR, LOW_CERTAINTY_TLDR, CONFOUNDED_TLDR, _UNSAFE_UNPROVEN,
             *RANKED_TLDR.values()}
    return (tldr in fixed or tldr.startswith((
        "The strongest studies here", "No randomized trial or major review here",
        "The studies found were all in", "Nothing has tested this in people yet",
        "No published studies on this yet", GUIDELINE_LEAD)))


def _gate_line(text: str, studies: list[dict], allowed: set, skip=()) -> str:
    """One rewritten line through the gates every line has passed: the prose
    rules, a citation of a study used, no figure the abstracts lack."""
    count = len(studies)
    t = breakdown.plain(breakdown.soften(tidy_prose(text or "", EXPLANATION_MAX)))
    t = breakdown.keep_sentences(t, count, breakdown.corpus(studies))
    t = breakdown.drop_citing(t, skip, count)
    kept = [x for x in breakdown.sentences(t)
            if breakdown.refs(x, count) and set(breakdown.refs(x, count)) <= allowed]
    return breakdown.for_reading(" ".join(kept[:2]), studies) if kept else ""


def _swap(text: str, old: str, new: str) -> str:
    """Replace one sentence of prose where it appears word for word."""
    if not text or not old or old not in text:
        return text
    return re.sub(r"\s{2,}", " ", text.replace(old, new)).strip()


# A sentence that says what a study did not do is the honest kind: "it
# measured a hormone without tracking hair loss".
_NOT_MEASURED = re.compile(
    r"\b(?:without (?:tracking|measuring|looking at|checking|testing|counting|recording)|"
    r"did(?:n[\u2019']?t| not) (?:measure|track|look at|test|check|study|report|record|count)|"
    r"(?:never|not|wasn[\u2019']?t|weren[\u2019']?t) (?:measured|tracked|looked at|tested|checked|"
    r"studied|reported|recorded|counted)|no data on|no information on|rather than|instead of|"
    r"(?:neither|none|nor|no (?:study|trial|one))\b[^.]{0,40}\b(?:tested|measured|tracked|looked at|"
    r"checked|studied)|no\b[^.]{0,40}\b(?:was|were) (?:measured|tracked|tested|recorded|counted|"
    r"assessed)|unknown|unclear|not (?:yet )?(?:known|clear)|uncertain|remains to be)\b",
    re.IGNORECASE)


def unmeasured(sentence: str, studies: list[dict], outcome: str) -> bool:
    """
    True when a sentence reports on the claim's outcome ("nobody lost hair")
    but every study it cites never mentions that outcome anywhere in its
    title or abstract, so cannot have measured it.
    """
    stems = evidence.outcome_stems(outcome)
    if not stems or _NOT_MEASURED.search(sentence or "") or not evidence.names_any(sentence, stems):
        return False
    numbers = breakdown.refs(sentence, len(studies))
    return bool(numbers) and all(evidence.never_mentions(studies[n - 1], stems) for n in numbers)


def drop_unmeasured(result: dict, studies: list[dict], outcome: str) -> dict:
    """
    Every sentence that reports a result for an outcome its studies never
    measured goes, wherever it sits: the explanation, the research lines,
    the paragraphs, the breakdown fields and the part-by-part answers.
    Deterministic, so it runs before the faithfulness call and costs none.
    """
    if not evidence.outcome_stems(outcome):
        return result
    gone = []

    def keep(text: str) -> str:
        if not text:
            return text
        parts = breakdown.sentences(text)
        kept = [x for x in parts if not unmeasured(x, studies, outcome)]
        if len(kept) == len(parts):
            return text
        gone.extend(x for x in parts if x not in kept)
        return " ".join(kept).strip()

    explanation = keep(result.get("explanation") or "")
    bd = result.get("breakdown")
    if bd:
        bd = dict(bd)
        bd["says"] = [x for x in (keep(t) for t in bd.get("says") or []) if x]
        bd["evidence"] = [x for x in (keep(t) for t in bd.get("evidence") or []) if x]
        for k in ("effect_size", "strength", "applies_to", "not_applies_to", "unknowns"):
            if bd.get(k):
                bd[k] = keep(bd[k])
        parts = []
        for p in bd.get("parts") or []:
            p = {**p, "assessment": keep(p.get("assessment") or "")}
            if not p["assessment"] and bd["evidence"]:
                p["assessment"] = breakdown.PART_BELOW
            if p["assessment"]:
                parts.append(p)
        bd["parts"] = parts
    if not gone:
        return result
    for x in dict.fromkeys(gone):
        _faith_log.warning("a sentence reported an outcome its studies never measured, so it "
                           "was dropped: %r", x)
    return {**result, "explanation": explanation or result.get("tldr") or "",
            "breakdown": breakdown.settle_effect(bd) if bd else bd}


# Who to tell that the answer is about to be read against its abstracts, just
# before that call is made: the live check's reading log says so. Unset
# (None) everywhere but there.
CHECKING = contextvars.ContextVar("verdict_checking", default=None)


# ===== Q14-WORDS: what a rewrite of the short answer may not do =====
# A narrow group a short answer can name beyond the population table the
# flag already reads: "people with X", "adults who have X", "children aged X".
_GROUP_PHRASE = re.compile(
    r"\b(?:people|adults|children|kids|teens|women|men|patients|babies|infants|those)\s+"
    r"(?:with|who have|who had|aged|over|under)\s+([a-z0-9][a-z0-9-]{2,})", re.IGNORECASE)


def _numbers_in(text: str) -> set:
    t = breakdown._REF.sub(" ", text or "")
    return {breakdown._canon(m.group(0)) for m in breakdown._NUMERAL.finditer(t)} | evidence.written_numbers(t)


def dropped_specifics(before: str, after: str, studies: list[dict]) -> list[str]:
    """
    The specifics of a short answer that its cited abstracts support and a
    rewrite leaves out. A specific is a number (a size, a count, a dose,
    with its unit when one follows it), a group from the population table
    the narrow-group flag reads ("older adults", "pregnant women"), or a
    "people with X" phrase. It is supported when the number is in the
    abstracts' own figures (breakdown.corpus), the table's pattern matches
    a cited title or abstract, or X is a word they use. A specific they do
    not support may still be corrected or dropped: that is the check's job.
    """
    text = " ".join(f"{s.get('title') or ''} {s.get('abstract') or ''}" for s in studies or [])
    known = breakdown.corpus(studies)
    out = []
    kept_numbers = _numbers_in(after)
    for n in _numbers_in(before):
        if n in known and n not in kept_numbers:
            out.append(n)
    for m in breakdown._FIGURE_UNIT.finditer(breakdown._REF.sub(" ", before or "")):
        n, unit = breakdown._canon(m.group(1)), (m.group(2) or "").strip().lower()
        if unit and n in known and n in kept_numbers and not any(
                breakdown._canon(x.group(1)) == n and (x.group(2) or "").strip().lower() == unit
                for x in breakdown._FIGURE_UNIT.finditer(after or "")):
            out.append(f"{n} {unit}")
    for pattern, label in evidence.POPULATIONS:
        if (re.search(pattern, before or "", re.IGNORECASE) and re.search(pattern, text, re.IGNORECASE)
                and not re.search(pattern, after or "", re.IGNORECASE)):
            out.append(label)
    for m in _GROUP_PHRASE.finditer(before or ""):
        head = m.group(1).lower()
        stem = head[:5] if len(head) > 5 else head
        if evidence.names_any(text, [stem]) and not evidence.names_any(after or "", [stem]):
            out.append(m.group(0))
    return list(dict.fromkeys(out))


# Words that set who or how much a short answer covers. Closed classes of
# English, not words for any claim: who it is about, and how widely.
_WHO = re.compile(r"\b(?:people|persons?|adults?|children|child|kids?|teens?|teenagers?|adolescents?|"
                  r"women|men|girls?|boys?|babies|baby|infants?|elderly|seniors?|patients?)\b", re.IGNORECASE)
_HOW_WIDE = re.compile(r"\b(?:all|every|everyone|everybody|everything|most|always|forever|alike|else|"
                       r"entire|whole|anyone|nobody|none)\b", re.IGNORECASE)
_NUMBER_THEN = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*([a-z%]+)", re.IGNORECASE)
_PER = re.compile(r"\b(?:per|a|each|every)\s+(day|week|month|year|hour|night|dose)s?\b", re.IGNORECASE)


def brought_in(before: str, after: str, claim: str, studies: list[dict]) -> list[str]:
    """
    What a rewrite of the short answer brings in that neither the short
    answer, the claim nor the cited abstracts carry. Only the words that set
    its reach count here, and all of them do: a group ("people with
    dementia", "children"), a word for how widely it holds ("most",
    "everyone", "forever"), and the word after a number ("7 minutes" to
    "7 times", "5 mmHg per week"). A paraphrase may use new verbs and nouns
    ("trials that cut it"); it may not reach further than its sources.
    """
    source = " ".join([before or "", claim or ""] + [f"{st.get('title') or ''} {st.get('abstract') or ''}"
                                                       for st in studies or []])
    has = lambda w: evidence.names_any(source, _stems_of(w))
    out = [m.group(0).lower() for rx in (_WHO, _HOW_WIDE) for m in rx.finditer(after or "") if not has(m.group(0))]
    for m in _GROUP_PHRASE.finditer(after or ""):
        if not has(m.group(1)):
            out.append(m.group(0))
    pairs = {(breakdown._canon(n), u.lower()[:5]) for n, u in _NUMBER_THEN.findall(source)}
    for n, u in _NUMBER_THEN.findall(after or ""):
        if (breakdown._canon(n), u.lower()[:5]) not in pairs:
            out.append(f"{n} {u}")
    for m in _PER.finditer(after or ""):
        if not re.search(r"\b(?:per|a|each|every)\s+" + m.group(1), source, re.IGNORECASE):
            out.append(m.group(0))
    return list(dict.fromkeys(out))


def _stems_of(word: str) -> list[str]:
    w = word.lower()
    return [w[:5] if len(w) > 5 else w]


def left_the_claim(before: str, after: str, claim: str, subject: str = "", outcome: str = "") -> str:
    """
    Why a rewrite of the short answer is no longer about the claim, or "".
    Read with the engine's own readers: the claim's words (breakdown.
    claim_terms) and the query's subject and outcome groups (evidence.
    outcome_stems) when the search gave them. The rewrite must name one of
    them, and must keep every one of them the short answer already named:
    "Eating less sodium lowers blood pressure" may not become "Potassium
    lowers blood pressure", nor "cold showers" become "cold baths".
    """
    sets = [_stems_of(w) for w in sorted(breakdown.claim_terms(claim))]
    sets += [st for st in (evidence.outcome_stems(g) for g in (subject, outcome) if g) if st]
    if not sets:
        return ""
    if not any(evidence.names_any(after, st) for st in sets):
        return "it names neither the claim's subject nor its outcome"
    gone = [st[0] for st in sets if evidence.names_any(before, st) and not evidence.names_any(after, st)]
    return ("it left out what the claim is about: " + ", ".join(gone)) if gone else ""


# "Not enough evidence that ...", "too few studies", "has not been shown":
# the claim called unproven, which the stance readers have no word for.
_NOT_SHOWN = re.compile(
    r"\bnot enough (?:good |clear |strong )?(?:evidence|research|studies|data)\b|"
    r"\btoo (?:few|small|thin|weak)\b|\bno (?:clear|good|strong|reliable) (?:evidence|proof)\b|"
    r"\b(?:has|have)(?:n't| not)(?: yet)? been (?:shown|proven|tested)\b", re.IGNORECASE)


_TURNS = frozenset("but yet however though although while whereas".split())
# A bare "and" starts a clause only when a new verb or pronoun follows it:
# "chest and throat infections" is one phrase, "and they prevent colds" two.
_CLAUSE_SPLIT = re.compile(r"([,;:]|\s+\b(?:but|yet|however|though|although|while|whereas|so|because|since|"
                           r"which)\b|\s+\band\b(?=\s+(?:they|it|this|these|those|can|could|may|might|will|"
                           r"is|are|was|were|has|have|do|does|did)\b))", re.IGNORECASE)
# What a "but" clause says to weigh on the answer: how sure, how big.
_WEAK = re.compile(r"\b(?:low|weak|limited|poor|few|not (?:always|all|everyone))\b", re.IGNORECASE)
# A clause that speaks of the claim without naming it: "and they prevent colds".
# or that ends on a bare helping verb, standing for the one before it: "yet benefit has".
_POINTS_BACK = re.compile(r"\b(?:they|them|it|its|this|these|those)\b|"
                          r"\b(?:has|have|had|is|are|was|were|does|do|did|can|will)\s*$", re.IGNORECASE)


def _qualified(clause: str, claim: str) -> bool:
    return bool(_NOT_SHOWN.search(clause) or breakdown._HEDGED.search(clause) or _WEAK.search(clause)
                or breakdown._SIZE_HEDGE.search(clause) or breakdown._polarity(clause, claim) == "untested")


def asserts_as_fact(text: str, claim: str, complicated: bool = False) -> bool:
    """
    True when any clause of the short answer states something about the
    claim as a finding. Every clause is read, in every sentence: one that
    names a word of the claim or points back to it ("they", "it") must
    carry its own hedge, "not tested" or "not enough evidence", or be
    followed by a "but" or "though" clause that weighs on it. A hedged first
    clause does not cover ", and they boost immunity", and "small trials
    show" does not hedge "Ashwagandha lowers anxiety" (the stance readers
    call a sentence mixed when a hedge word sits anywhere in it).
    """
    stems = [_stems_of(w) for w in sorted(breakdown.claim_terms(claim))]
    for sent in breakdown.sentences(text or "") or [""]:
        bits = _CLAUSE_SPLIT.split(sent.strip().rstrip("."))
        clauses = [(bits[0], "")] + [(bits[k + 1], bits[k].strip().lower()) for k in range(1, len(bits) - 1, 2)]
        clauses = [(c.strip(), joint) for c, joint in clauses if c and c.strip()]
        if not clauses:
            continue
        about = [k for k, (c, _) in enumerate(clauses)
                 if any(evidence.names_any(c, st) for st in stems) or _POINTS_BACK.search(c)] or [0]
        for k in about:
            if _qualified(clauses[k][0], claim):
                continue
            # Under "It's complicated", a "but" that answers no after a yes
            # is the other side of the answer, not the claim stated as fact.
            if (complicated and clauses[k][1] in _TURNS and breakdown._NEGATED.search(clauses[k][0])
                    and k > 0):
                continue
            weighed = any(joint in _TURNS and (_qualified(c, claim) or breakdown._NEGATED.search(c))
                          and (breakdown._QUALIFIES.search(c) or _only_unproven(c, claim))
                          for c, joint in clauses[k + 1:])
            if not weighed:
                return True
    return False


def _only_unproven(clause: str, claim: str) -> bool:
    """A clause that itself says only that something is untested or not
    shown: "nothing here tests whether they prevent colds"."""
    c = clause.strip()
    return bool(c) and bool(_NOT_SHOWN.search(c) or breakdown._UNTESTED_SAID.search(c)
                            or breakdown._polarity(c, claim) == "untested")


def _l0_refused(before: str, fixed: str, verdict: str, studies: list[dict], claim: str,
                subject: str = "", outcome: str = "") -> str:
    """Why a rewrite of the short answer is refused, or "" when it may stand.
    Every rule refuses; none can accept what the checks before them refuse,
    so the branch accepts no rewrite main refuses."""
    if _code_takeaway(fixed):
        # A sentence the code writes ("Major health guidelines say: ...")
        # changes what render does with the answer (from_guidance skips the
        # certainty cap), so only the code may write one.
        return "it took the form of a short answer only the code writes"
    if breakdown.stamp_conflict(verdict, fixed, "", claim):
        return "it argued with the stamp"
    if breakdown.lost_hedge(before, fixed, claim):
        return "it lost a hedge"
    if not breakdown.kept_answer(before, fixed, claim):
        return "it changed the answer"
    if verdict in ("insufficient", "complicated") and asserts_as_fact(fixed, claim, verdict == "complicated"):
        return f"it states the claim as fact under \"{READER_LABELS[verdict]}\""
    new = brought_in(before, fixed, claim, studies)
    if new:
        return "it brought in what no source carries: " + ", ".join(new)
    lost = dropped_specifics(before, fixed, studies)
    if lost:
        return "it dropped what the abstracts support: " + ", ".join(lost)
    return left_the_claim(before, fixed, claim, subject, outcome)
# ===== END Q14-WORDS =====


def check_faithful(result: dict, studies: list[dict], claim: str, outcome: str = "",
                   subject: str = "") -> dict:
    """
    The short answer and the "What the research says" lines, read against
    the abstracts they cite, and fixed where they fail. Runs only when there
    are lines to check; costs one call; changes nothing if the call fails.
    A line about an outcome its study never measured goes first, in code.
    """
    result = drop_unmeasured(result, studies, outcome)
    bd = result.get("breakdown") or {}
    lines = list(bd.get("says") or [])
    cited = [i + 1 for i, s in enumerate(studies) if s["pmid"] in set(result.get("cited_studies") or ())]
    if not lines or not cited:
        return result
    count = len(studies)
    numbers = sorted({n for t in lines for n in breakdown.refs(t, count)} | set(cited))
    tldr = result.get("tldr") or ""
    check_tldr = tldr if tldr and not _code_takeaway(tldr) else ""
    told = CHECKING.get()
    if told is not None:
        told()
    try:
        raw, stop = _complete_json(_faithful_prompt(claim, check_tldr, lines, numbers, studies,
                                                    result.get("verdict") or ""),
                                   FAITHFUL_SCHEMA, max_tokens=4000, temperature=0,
                                   limit=FAITHFUL_CALL_SECONDS)
        if stop:
            return result
        read = json.loads(raw.replace("```json", "").replace("```", "").strip())
    except (ProviderError, json.JSONDecodeError, AttributeError, TypeError) as e:
        _faith_log.warning("the faithfulness check did not run, so the answer stands: %s", e)
        return result
    if not isinstance(read, dict):
        return result
    allowed = set(cited)
    skip = {i + 1 for i, s in enumerate(studies) if s.get("background")}
    explanation = result.get("explanation") or ""
    evidence_paras = list(bd.get("evidence") or [])
    # A line can come from any field of the breakdown, the effect row and
    # the part-by-part answers included, so a fix is made wherever it sits.
    fields = {k: bd.get(k) or "" for k in ("effect_size", "strength", "applies_to",
                                           "not_applies_to", "unknowns")}
    parts = [dict(p) for p in bd.get("parts") or []]
    kept_lines = list(lines)
    for item in read.get("lines") or []:
        if not isinstance(item, dict) or item.get("verdict") not in ("rewrite", "drop"):
            continue
        try:
            k = int(item.get("line"))
        except (TypeError, ValueError):
            continue
        if k == 0:
            if not check_tldr or item.get("verdict") != "rewrite":
                continue
            fixed = breakdown.for_reading(breakdown.natural(breakdown.plain(breakdown.soften(
                tidy_prose(breakdown._REF.sub("", str(item.get("rewrite") or "")).replace(" ()", ""),
                           TLDR_MAX)))), studies).strip()
            # Nor may it take the size of the effect back out of it, or turn
            # a plain yes or no into a tie.
            refused = (_l0_refused(tldr, fixed, result.get("verdict") or "",
                                   [studies[n - 1] for n in cited], claim, subject, outcome)
                       if fixed else "")
            if fixed and not refused:
                _faith_log.warning("the short answer did not match its abstracts (%s), so it "
                                   "was rewritten: %r -> %r", item.get("problem"), tldr, fixed)
                tldr = fixed
            elif fixed:
                _faith_log.warning("a rewrite of the short answer was refused, because %s: %r -> %r",
                                   refused, tldr, fixed)
            continue
        if not 0 < k <= len(lines):
            continue
        old = lines[k - 1]
        new = (_gate_line(str(item.get("rewrite") or ""), studies, allowed, skip)
               if item.get("verdict") == "rewrite" else "")
        # A line that failed is never swapped for a surer one: a rewrite
        # that only loses its hedge goes, and the line with it.
        if new and breakdown.lost_hedge(old, new, claim):
            new = ""
        _faith_log.warning("a research line did not match its abstract (%s), so it was %s: %r",
                           item.get("problem"), "rewritten" if new else "dropped", old)
        kept_lines = [new if t == old else t for t in kept_lines]
        explanation = _swap(explanation, old, new)
        evidence_paras = [_swap(p, old, new) for p in evidence_paras]
        fields = {k: _swap(v, old, new) for k, v in fields.items()}
        for p in parts:
            p["assessment"] = _swap(p.get("assessment") or "", old, new)
    kept_lines = [t for t in kept_lines if t]
    missing = _gate_line(str(read.get("missing") or ""), studies, allowed, skip)
    if missing and not any(missing.lower()[:40] in t.lower() for t in kept_lines):
        kept_lines = kept_lines[:breakdown.SAYS_MAX - 1] + [missing]
    # With every line gone the page falls back to the explanation, so that
    # has lost the same sentences. If nothing of it is left either, the
    # short answer stands in rather than a line that failed the check.
    # A part whose whole answer failed points at the paragraphs below, as the
    # gate does when it drops one, or goes when there are none; an effect
    # row left empty is left out of the page.
    evidence_paras = [p for p in evidence_paras if p]
    for p in parts:
        if not p["assessment"] and evidence_paras:
            p["assessment"] = breakdown.PART_BELOW
    new_bd = breakdown.settle_effect(
        {**bd, **fields, "parts": [p for p in parts if p["assessment"]],
         "says": kept_lines, "evidence": evidence_paras})
    return {**result, "tldr": tldr, "explanation": explanation or tldr, "breakdown": new_bd}


# ---------------------------------------------------------------------
# The guideline check: one more call, for claims where a wrong answer hurts
#
# Eight studies from one search can miss the review that settled a
# question, and then a claim like "sunscreen lowers skin cancer risk" or
# "antibiotics cure colds" comes out "It's complicated". For a claim about
# medicine, vaccines, infections, cancer, pregnancy or stopping treatment,
# one call asks what WHO, CDC, NIH, Cochrane and the like advise. Where
# that guidance is plain and the verdict says otherwise, the verdict
# follows the guidance and the takeaway says so in one line. The call
# fails open: when it cannot run, or the guidance is mixed or unknown, the
# answer stands as the studies left it.
# ---------------------------------------------------------------------

_guide_log = logging.getLogger("evident.guideline")
GUIDELINE_LEAD = "Major health guidelines say: "

_PREGNANCY_WORDS = r"pregnan\w*|prenatal|antenatal|f(?:o)?etus|f(?:o)?etal|miscarriage|breastfe\w*"
_GUIDELINE_TOPIC = re.compile(
    r"\b(?:"
    # medicine and treatment
    r"medicines?|medications?|drugs?|pills?|prescri\w+|antibiotics?|antivirals?|statins?|"
    r"insulin|chemo\w*|radiotherapy|aspirin|ibuprofen|paracetamol|acetaminophen|"
    r"antidepressants?|metformin|ivermectin|hydroxychloroquine|steroids?|opioids?|painkillers?|"
    r"cur(?:e|es|ed|ing)|"
    # vaccines
    r"vaccin\w*|immuni[sz]ations?|mmr|hpv|flu shots?|"
    # infections
    r"infect\w*|virus\w*|viral|covid\w*|coronavirus|influenza|flu|common cold|colds|measles|"
    r"mumps|rubella|polio|tetanus|hepatitis|hiv|tuberculosis|malaria|pneumonia|sepsis|strep|"
    r"utis?|stds?|stis?|herpes|fungal|parasit\w*|"
    # cancer
    r"cancers?|tumou?rs?|leuk(?:a)?emia|lymphoma|melanoma|carcinoma|oncolog\w*|"
    # pregnancy
    + _PREGNANCY_WORDS +
    r")\b", re.IGNORECASE)
# "Stopping treatment": going without a therapy or a dose, by any name.
_STOPPING_TREATMENT = re.compile(
    r"\b(?:stop\w*|quit\w*|skip\w*|replac(?:e|es|ed|ing)|instead of|com(?:e|ing) off|go(?:ing)? off|"
    r"giv(?:e|ing) up|ditch\w*)\b.{0,40}\b(?:treatments?|therap(?:y|ies)|doses?)\b",
    re.IGNORECASE)
# The medicine group of _GUIDELINE_TOPIC, by name, plus inhalers.
_MEDICINE = (r"(?:medicines?|medications?|drugs?|pills?|antibiotics?|antivirals?|statins?|insulin|"
             r"chemo\w*|radiotherapy|aspirin|ibuprofen|paracetamol|acetaminophen|antidepressants?|"
             r"metformin|ivermectin|hydroxychloroquine|steroids?|opioids?|painkillers?|inhalers?)")
# What a claim to stop a medicine names, wider than _MEDICINE (which also
# decides "cure" and stays as it is): a word for a medicine, a class of
# prescribed medicine, a generic name by the ending such names are built
# with (whole word, six letters or more, so April, tartan and alone never
# match), or one of the common prescribed medicines whose names carry none.
_MEDICINE_GENERAL = (r"medicines?|medications?|meds|prescriptions?|prescribed|"
                     r"(?:prescription|prescribed)\s+drugs?|antibiotics?|antivirals?|statins?|insulin|"
                     r"chemo\w*|radiotherapy|aspirin|ibuprofen|paracetamol|acetaminophen|antidepressants?|"
                     r"metformin|ivermectin|hydroxychloroquine|steroids?|opioids?|painkillers?|inhalers?")
_MEDICINE_CLASS = (
    r"blood[\s-]+thinners?|anticoagulants?|"
    r"(?:blood\s+pressure|heart|thyroid|epilepsy|seizure|asthma|diabetes|HIV)\s+"
    r"(?:medicines?|medications?|tablets?|pills?|meds|drugs?)|"
    r"antipsychotics?|beta[\s-]?blockers?|ACE\s+inhibitors?|water\s+tablets?|diuretics?|"
    r"immunosuppressants?|HRT|hormone\s+replacement|contraceptive\s+pills?|the\s+pill|"
    r"birth\s+control|antiretrovirals?")
_MEDICINE_ENDING = (
    r"(?=[a-z]{6,}s?\b)[a-z]*(?:statin|pril|sartan|olol|dipine|prazole|xaban|gliptin|gliflozin|"
    r"glutide|mab|nib|oxetine|azepam|zolam|cillin|mycin|floxacin|cycline|azole|tidine|parin|"
    r"thiazide|semide|triptan|isone|asone|olone|grel)s?")
_MEDICINE_NAMED = (
    r"warfarin|valproate|lithium|levothyroxine|methotrexate|isotretinoin|codeine|morphine|tramadol|"
    r"gabapentin|pregabalin|digoxin|amiodarone|allopurinol|carbamazepine|lamotrigine|levetiracetam|"
    r"phenytoin|sertraline|citalopram|amitriptyline|quetiapine|olanzapine|risperidone|methadone|"
    r"tamoxifen|salbutamol|albuterol")
_FORGO_NAMES = re.compile(
    r"\b(?:" + _MEDICINE_GENERAL + "|" + _MEDICINE_CLASS + "|" + _MEDICINE_ENDING + "|"
    + _MEDICINE_NAMED + r")\b", re.IGNORECASE)
# A container word names a medicine only when nothing beside it says the
# product is of another kind: a vitamin, mineral, supplement, herbal or diet
# product, nicotine, or a recreational drug.
_CONTAINER = re.compile(r"\b(?:tablets?|capsules?|pills?|injections?|patch(?:es)?)\b", re.IGNORECASE)
_NOT_MEDICINE = re.compile(
    r"\b(?:vitamins?|multivitamins?|minerals?|iron|zinc|magnesium|calcium|potassium|selenium|iodine|"
    r"folic|folate|B12|supplements?|herbal|herbs?|fish\s+oil|cod\s+liver|omega|probiotics?|diet|"
    r"dietary|slimming|nicotine|recreational|street|illegal|party)\b", re.IGNORECASE)
_FORGO_WORD = re.compile(
    r"\b(?:stop\w*|quit\w*|skip\w*|replac(?:e|es|ed|ing)|instead of|com(?:e|ing) off|go(?:ing)? off|"
    r"get(?:ting)? off|wean\w* off|go(?:ing)? without|giv(?:e|ing) up|ditch\w*|"
    r"(?:do(?:es)?n[’']?t|do(?:es)? not|no longer) need)\b", re.IGNORECASE)
# Where the thing stopped ends: a clause break, or "with", "by", "using",
# after which a medicine is the means ("quit smoking with nicotine patches").
_STOPPED_ENDS = re.compile(r"[,.;:!?]|\b(?:and|but|then|with|by|using)\b", re.IGNORECASE)


def _forgoes_medicine(claim: str) -> bool:
    """A medicine is the thing a stopping word stops: it names it within 40
    characters, in the same clause and before any "with", "by" or "using"."""
    for m in _FORGO_WORD.finditer(claim):
        seg = claim[m.end():m.end() + 80]
        lead = re.match(r"\s+(?:taking|using)\b", seg)  # "stop using it": the verb, not the means
        cut = _STOPPED_ENDS.search(seg, lead.end() if lead else 0)
        if cut:
            seg = seg[:cut.start()]
        hit = _FORGO_NAMES.search(seg)
        if hit and hit.start() <= 40:
            return True
        box = _CONTAINER.search(seg)
        if box and box.start() <= 40 and not _NOT_MEDICINE.search(seg):
            return True
    return False


_MEDICINE_CURES = re.compile(
    r"\b" + _MEDICINE + r"\b.{0,40}\b(?:cur(?:e|es|ed|ing)|treat(?:s|ed|ing)?|heal(?:s|ed|ing)?)\b",
    re.IGNORECASE)
FORGO_DOCTOR = "Stopping a prescribed medicine without a doctor's advice can be risky."
CURE_DOCTOR = "Check treatment decisions with a doctor."


def forgoes_treatment(claim: str) -> str:
    """"forgo" for a claim to stop, skip or replace an established treatment
    or medicine, "cure" for one saying a named medicine cures or treats
    something, else "". Wording only, never one claim's text.

    A claim is to stop a medicine when the thing a stopping word stops, in
    its own clause and before any "with", "by" or "using", is named as a
    medicine: a word for one, a class, a generic-name ending or a common
    prescribed name (_forgoes_medicine). A tablet, capsule, pill, injection
    or patch counts only when nothing beside it names another kind of
    product (vitamin, mineral, supplement, herbal, diet, nicotine,
    recreational), and "drugs" only beside a prescribing or class word."""
    claim = str(claim or "")
    if _STOPPING_TREATMENT.search(claim) or _forgoes_medicine(claim):
        return "forgo"
    return "cure" if _MEDICINE_CURES.search(claim) else ""

# Who the claim is about: a pregnancy or a small child, where calling
# something safe on the wrong evidence is the costly mistake.
PREGNANCY_DOCTOR = "Ask a doctor or midwife about this."
CHILD_DOCTOR = "Ask your child's doctor about this."
_PREGNANCY = re.compile(r"\b(?:" + _PREGNANCY_WORDS + r")\b", re.IGNORECASE)
_CHILD = re.compile(r"\b(?:child|children|kids?|baby|babies|infants?|toddlers?|newborns?)\b",
                    re.IGNORECASE)
_SAFETY_WORDS = re.compile(
    r"\b(?:safe|safely|safer|unsafe|harmless|harm|harms|harmful|hurt|hurts|fine|okay|ok|alright|"
    r"all right|dangerous|risky|risk-free)\b", re.IGNORECASE)
_A = r"[\u2019']"
_SAFE_W = r"(?:safe|okay|ok|fine|alright|all right|harmless)\b"
# Phrases that negate safety; removed before looking for an affirmation.
_SAFE_NO = re.compile(
    r"\bunsafe\b|\bnever safe\b"
    r"|\bnot\s+(?:\w+\s+){0,3}?" + _SAFE_W +
    r"|\b(?:is|are|was|were)n" + _A + r"t\s+(?:\w+\s+){0,3}?" + _SAFE_W +
    r"|\bno\s+(?:\w+\s+){0,6}?(?:is|are)\s+(?:(?:known|considered|proven|shown|thought)\s+)?"
    r"(?:to be\s+)?safe\b"
    r"|\bno\s+(?:known\s+)?safe\s+(?:amount|level|limit|time|dose|quantity|way)s?\b",
    re.IGNORECASE)
# Anything that affirms safety, including negated harm.
_SAFE_YES = re.compile(
    r"\b(?:safe|safely|harmless|fine|okay|ok|alright|all right|risk-free)\b"
    r"|\b(?:no|without)\s+(?:known\s+)?(?:harm|risk|danger)s?\b"
    r"|\bnot\s+(?:\w+\s+)?(?:harmful|dangerous|risky)\b"
    r"|(?:\b(?:does|do|did|will|would|can|could)\s+not|n" + _A + r"t)\s+(?:\w+\s+)?"
    r"(?:harm|hurt|damage|endanger)\w*", re.IGNORECASE)
# Plain no words for a line answering a safety claim.
_NO_CUE = re.compile(
    r"\b(?:avoid\w*|should not|shouldn" + _A + r"t|must not|mustn" + _A + r"t|do not|don" + _A + r"t|"
    r"harm|harms|harmed|harmful|hurt|hurts|damage\w*|dangerous|danger|risk|risks|risky|toxic)\b",
    re.IGNORECASE)
# The repeated lead, then at most one "that" that only joins it to the claim.
# "that" before a verb is a pronoun ("that is not safe", "that isn't safe",
# "that won't hurt") and stays, as does "that's", "that," and "that.".
_LEAD_REPEAT = re.compile(
    r"^(?:(?:major\s+)?(?:health\s+)?guidelines\s+say\s*:?\s*)?"
    r"(?:that(?!\s+(?:is|was|are|were|has|had|does|did|can|could|will|would|should|may|might|"
    r"must|won)(?:n['\u2019]t)?\b)\s+(?=\w))?",
    re.IGNORECASE)


def vulnerable_group(claim: str) -> str:
    """"pregnancy" for a claim about pregnancy or nursing, "child" for one
    about a baby or child that makes a safety statement, else "". Wording
    only, never one claim's text."""
    claim = str(claim or "")
    if _PREGNANCY.search(claim):
        return "pregnancy"
    if _CHILD.search(claim) and _SAFETY_WORDS.search(claim):
        return "child"
    return ""


def says_safe(claim: str) -> bool:
    """True when the claim asserts that something IS safe (safe, harmless,
    fine, okay, risk-free, or harm negated: "won't hurt", "no risk"), and not
    negated ("not safe", "never safe", "no amount is safe")."""
    return bool(_SAFE_YES.search(_SAFE_NO.sub(" ", str(claim or ""))))


def _plain_not_safe(line: str) -> bool | None:
    """For a line answering a "this is safe" claim: True when it is a plain
    "not safe", False when it still affirms safety (it argues with itself),
    None when it has no such cue. An affirmation is looked for first, so
    "does not cause harm" argues."""
    if _SAFE_YES.search(_SAFE_NO.sub(" ", line)):
        return False
    if _SAFE_NO.search(line) or _NO_CUE.search(line):
        return True
    return None


def guideline_topic(claim: str) -> bool:
    """A claim about medicine, vaccines, infections, cancer, pregnancy or
    stopping treatment, or about a protective practice (sunscreen,
    pasteurization): the ones where a wrong verdict can hurt someone."""
    claim = str(claim or "")
    return bool(_GUIDELINE_TOPIC.search(claim) or _STOPPING_TREATMENT.search(claim)
                or vulnerable_group(claim) == "child"
                or evidence.protective_practice(claim))


GUIDELINE_SCHEMA = {
    "type": "object",
    "properties": {
        "position": {"type": "string", "enum": ["supports", "rejects", "mixed", "none"]},
        "bodies": {"type": "array",
                   "items": {"type": "string",
                             "enum": ["WHO", "CDC", "NIH", "Cochrane", "FDA", "NHS", "NICE"]}},
        "says": {"type": "string"},
    },
    "required": ["position", "bodies", "says"],
}


def _guideline_prompt(claim: str) -> str:
    return f"""You are checking one health claim against what major health bodies advise:
the WHO, the CDC, the NIH, Cochrane reviews, the FDA, the NHS and NICE.

Claim: "{claim}"

Answer only from guidance those bodies have published that is plain, widely
known and current. Give "position":
"supports" when their guidance says the claim, as worded, is true;
"rejects" when their guidance says the claim, as worded, is false, or warns
  against doing what the claim says is fine to do;
"mixed" when they disagree, or their guidance says the evidence is uncertain
  or not enough to recommend it either way;
"none" when none of them has guidance on this, or you are not sure what it
  says. Never guess: if in doubt, answer "none".

Judge the claim's own words. A claim that something cures a disease is
rejected by guidance that it does not cure it, even if it helps a little.
A claim that something is safe is supported only by guidance that it is safe
for the people the claim is about. Guidance recommending something for a
different reason than the claim gives does not support the claim.

"bodies": which of them say so, or [] for mixed or none.
"says": for supports or rejects, one plain sentence under 25 words stating
what that guidance says about this claim, written to follow the words "Major
health guidelines say:" and starting with a lowercase word unless it is a
name. Plain words a 12-year-old can follow, no numbers, no dashes, no study
citations. Name only the organisation, if anyone, and never a document: no
report, guideline, fact sheet or statement by its title, no "the WHO report
on", no quotation marks, no years. Say what the guidance says, not where it
says it. "" for mixed or none.

Return JSON: {{"position": "none", "bodies": [], "says": ""}}."""


# The line names who advises, never which document: a title or a "the WHO
# report on" is a citation the page has nothing to check against, and a
# reader can't tell a real one from a made-up one.
_NAMED_DOCUMENT = re.compile(
    r"[\"\u201c\u201d\u2018]"
    r"|\b(?:fact ?sheets?|position (?:statements?|papers?)|consensus statements?|"
    r"committee opinions?|handbooks?|bulletins?|white papers?|monographs?)\b"
    r"|\b(?:the|a|an|its|their|this|that|WHO|CDC|NIH|FDA|NHS|NICE|Cochrane)\s+"
    r"(?:[\w'-]+\s+){0,2}?(?:report|review titled|publication)\b"
    r"|\b(?:titled|entitled|called|named)\b"
    r"|(?<!^)(?<![.!?]\s)\b(?:Guidelines?|Guidance|Recommendations?|Strategy|Report|"
    r"Statement|Framework|Handbook|Manual|Plan|Programme|Program|Policy)\b")


# A figure phrase: a number, or numbers joined into a range or fraction
# ("7 to 9", "7-9", "1/2"), then its unit if the next word is one (letters
# in any script; "per cent" is "%"), then its rate ("per day", "a day",
# "/day"). ASCII digits only: any other digit is never part of a phrase.
_FIG_NUM = r"(?:[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)?)"
_FIG_JOIN = r"(?:\s*[-‐-―/]\s*|\s+(?:to|or)\s+)"
_FIG_PHRASE = re.compile(rf"(?<![\w.,])({_FIG_NUM}(?:{_FIG_JOIN}{_FIG_NUM})*)(?![0-9]|[.,][0-9])",
                         re.IGNORECASE)
_FIG_UNIT = re.compile(r"\s*(per\s+cent\b|percent\b|%|[^\W\d_]+)", re.IGNORECASE)
_FIG_RATE = re.compile(r"\s*(?:/\s*|\b(?:per|a|an|each|every)\s+)([^\W\d_]+)", re.IGNORECASE)
_FIG_WORD = re.compile(r"[^\W_]+")
# Words after a figure that are not its unit: "200 a day", "5 or older".
_NOT_A_UNIT = {"a", "an", "the", "to", "or", "and", "per", "of", "in", "on", "at", "for", "by",
               "each", "every", "than", "from", "with", "as", "is", "are"}
# One unit, two spellings.
_UNIT_SAME = {"milligram": "mg", "gram": "g", "kilogram": "kg", "microgram": "mcg",
              "milliliter": "ml", "millilitre": "ml", "liter": "l", "litre": "l", "hr": "hour",
              "min": "minute", "percent": "%"}


def _unit(word: str) -> str:
    w = re.sub(r"\s+", " ", (word or "").lower())
    if w in ("per cent", "percent", "%"):
        return "%"
    if w in _NOT_A_UNIT:
        return ""
    if len(w) > 3 and w.endswith("s"):
        w = w[:-1]
    return _UNIT_SAME.get(w, w)


def _figure_phrases(text: str) -> list[tuple]:
    """Each figure phrase in `text`: (start, end, key). The key holds the
    numbers in order, how they are joined, the unit and the rate; with no
    unit it also holds the word before and the word after the phrase."""
    out = []
    for m in _FIG_PHRASE.finditer(text):
        nums = tuple(breakdown._canon(n) for n in re.findall(_FIG_NUM, m.group(1)))
        joins = tuple("-" if re.fullmatch(r"\s*[-‐-―]\s*", j) else j.strip().lower()
                      for j in re.findall(_FIG_JOIN, m.group(1)))
        end, unit, rate = m.end(), "", ""
        u = _FIG_UNIT.match(text, end)
        if u and _unit(u.group(1)):
            unit, end = _unit(u.group(1)), u.end()
        r = _FIG_RATE.match(text, end)
        if r:
            rate, end = _unit(r.group(1)) or r.group(1).lower(), r.end()
        key = (nums, joins, unit, rate)
        if not unit:
            before = _FIG_WORD.findall(text[:m.start()])
            after = _FIG_WORD.match(text[end:].lstrip()) if text[end:].strip() else None
            key += ((before[-1].lower() if before else ""),
                    (after.group(0).lower() if after else ""))
        out.append((m.start(), end, key))
    return out


# What follows a figure phrase as "of <word>": "200 mg of caffeine".
_FIG_OF = re.compile(r"\s+of\s+([^\W\d_]+)", re.IGNORECASE)
# Words that re-scale a figure. After it, up to the sentence's end or the
# next figure: a second rate or a multiplier. Anywhere outside the figures:
# a multiplier word. Over-refusing a harmless sentence is accepted.
_RESCALE_AFTER = re.compile(r"\b(?:per|each|every|times|fold)\b|/|\u00d7|\bx\b", re.IGNORECASE)
_RESCALE_ANY = re.compile(r"\b(?:twice|thrice|double|doubled|doubling|triple|tripled|half|halve|halved|"
                          r"quarter|fold|times)\b", re.IGNORECASE)


def _of_word(text: str, end: int) -> str:
    m = _FIG_OF.match(text, end)
    return m.group(1).lower() if m else ""


def _own_figures_only(says: str, claim: str) -> str | None:
    """
    The guidance sentence, word for word, when every figure in it is the
    claim's own, else None. Nothing in guidance was read from an abstract,
    so the only figure it may print is one the reader typed: a figure phrase
    (_figure_phrases) identical to one in the claim after breakdown.digits,
    the same numbers joined the same way, the same unit and the same rate;
    with no unit, the same word before and after it too. Any other digit,
    in any script, refuses the sentence. So does a sign before the figure,
    an "of X" after it the claim's phrase does not have, and any word that
    would re-scale it (_RESCALE_AFTER, _RESCALE_ANY). When unsure, it refuses.
    """
    if not any(ch.isdigit() or ch.isnumeric() for ch in says):
        return says
    text = breakdown.digits(claim or "")
    own = {}
    for _s, e, key in _figure_phrases(text):
        own.setdefault(key, set()).add(_of_word(text, e))
    phrases = _figure_phrases(says)
    gaps, last = [], 0
    for i, (start, end, key) in enumerate(phrases):
        if key not in own or says[max(0, start - 1):start] in ("-", "\u2212"):
            return None
        of = _of_word(says, end)
        if of and of not in own[key]:
            return None
        upto = phrases[i + 1][0] if i + 1 < len(phrases) else len(says)
        if _RESCALE_AFTER.search(re.split(r"[.!?](?:\s|$)", says[end:upto])[0]):
            return None
        gaps.append(says[last:start])
        last = end
    gaps.append(says[last:])
    if any(_RESCALE_ANY.search(gap) for gap in gaps):
        return None
    # A digit no allowed phrase covers ("B12", "COVID-19", "½") refuses it.
    if any(ch.isdigit() or ch.isnumeric() for gap in gaps for ch in gap):
        return None
    return says


def guideline_view(claim: str) -> dict | None:
    """
    {"verdict": "true"|"false", "says": str, "bodies": [...]} when the major
    health bodies give plain guidance on the claim, else None. One call;
    None when it fails, or when its sentence can't be printed as it is.
    """
    try:
        raw, stop = _complete_json(_guideline_prompt(claim), GUIDELINE_SCHEMA,
                                   max_tokens=600, temperature=0, limit=GUIDANCE_CALL_SECONDS)
        if stop:
            return None
        read = json.loads(raw.replace("```json", "").replace("```", "").strip())
    except (ProviderError, json.JSONDecodeError, AttributeError, TypeError) as e:
        _guide_log.warning("the guideline check did not run, so the answer stands: %s", e)
        return None
    if not isinstance(read, dict) or read.get("position") not in ("supports", "rejects"):
        return None
    bodies = [b for b in read.get("bodies") or [] if b in GUIDELINE_SCHEMA["properties"]
              ["bodies"]["items"]["enum"]]
    room = TLDR_MAX - len(GUIDELINE_LEAD)
    says = breakdown.plain(tidy_prose(breakdown._REF.sub("", str(read.get("says") or ""))
                                      .replace(" ()", ""), room)).strip()
    # The model sometimes repeats the lead; the takeaway adds it once.
    says = _LEAD_REPEAT.sub("", says).strip()
    # Nothing here was read from an abstract, so it may print no figure:
    # there would be nothing on the page to check it against. The one
    # exception is the claim's own figure, which the reader typed
    # (_own_figures_only).
    if (not bodies or not says or _own_figures_only(says, claim) is None or len(says) > room
            or _NAMED_DOCUMENT.search(says)):
        _guide_log.warning("the guideline answer could not be used as it was: %r", read)
        return None
    # It follows "say:", so it starts in lower case, unless it starts with
    # a name ("CDC", "Cochrane").
    first = says.split()[0]
    if first[0].isupper() and not first.isupper() and not first.startswith("Cochrane"):
        says = says[0].lower() + says[1:]
    if not says.endswith((".", "!", "?")):
        says += "."
    return {"verdict": "true" if read["position"] == "supports" else "false",
            "says": says, "bodies": bodies}


def guidance_may_rate(claim: str, stamp: str) -> bool:
    """Whether guidance alone, with no study relied on, may rate this claim
    with this stamp. Two exceptions to "no citations, no rating": guidance
    that plainly rejects stopping a treatment, or a medicine curing
    something, sets False (it must not read as "maybe it's fine"); and
    guidance may say "not safe" (or that a vaccine protects) for a pregnancy
    or a child, never "safe", which still needs a study. Used by
    follow_guidelines on a fresh check and by app._check_response on a saved
    one, so the two paths cannot drift. Applies even with nothing cited."""
    # The cure words are read without their direction ("Antibiotics do not
    # cure colds" reads as a claim of a cure), so for a cure the exception is
    # off where the "not" sits right on cure or treat (_cure_denied), in a
    # claim that surely says no. A claim to stop is read as on main: a
    # denied stop ("You should not stop taking statins") is parked in
    # QUEUE 20, see DECISIONS.md.
    kind = forgoes_treatment(claim)
    if kind and stamp == "false" and (kind == "forgo" or not _cure_denied(claim)):
        return True
    return bool(vulnerable_group(claim)) and not (says_safe(claim) and stamp == "true")


_GUIDE_DOCTORS = (FORGO_DOCTOR, CURE_DOCTOR, PREGNANCY_DOCTOR, CHILD_DOCTOR)


def unrated_guidance_tldr(tldr: str, lead: str = "") -> str:
    """The takeaway a fresh check writes when guidance may not rate a claim
    no study was relied on for: the untested takeaway (or `lead`, the
    no-studies one when none was found), then the guidance sentence
    (without the doctor line _restamp adds to a rated answer)."""
    line = str(tldr or "").strip()
    for doctor in _GUIDE_DOCTORS:
        if line.endswith(doctor) and line != doctor:
            line = line[: -len(doctor)].rstrip()
            break
    return f"{lead or UNTESTED_TLDR} {line}".strip()


# The guidance view depends on the claim alone, so weigh_evidence starts it
# at its top, beside the verdict call, instead of after every other pass.
# Same request, same claim, used at the same point in the same order.
_AHEAD = ThreadPoolExecutor(max_workers=8, thread_name_prefix="guidance")


# The verdict call started beside the retraction lookup (weigh_evidence's
# `retractions`). No task here waits on another, so it cannot deadlock.
_EARLY = ThreadPoolExecutor(max_workers=8, thread_name_prefix="verdict")


def guidance_ahead(claim: str):
    """guideline_view(claim) started now on a worker thread, for
    follow_guidelines(..., ahead=) to collect, or None when follow_guidelines
    would not ask for it (not a guideline topic). It fails open as it does
    in line: guideline_view catches the provider's errors itself, and
    anything else it raises is raised again where the result is collected."""
    if not guideline_topic(claim):
        return None
    ctx = contextvars.copy_context()
    future = _AHEAD.submit(ctx.run, guideline_view, claim)
    future.since = _mono()
    return future


def follow_guidelines(result: dict, studies: list[dict], claim: str, ahead=None) -> dict:
    """_follow_guidelines, then the doctor line on a claim to stop a
    prescribed medicine, whatever the stamp and whatever the guidance said
    (agrees, unclear, supports, none asked). The line never says to stop."""
    out = _follow_guidelines(result, studies, claim, ahead=ahead)
    tldr = str(out.get("tldr") or "").strip()
    if tldr and out.get("verdict") and forgoes_treatment(claim) == "forgo" \
            and FORGO_DOCTOR not in tldr:
        out = {**out, "tldr": f"{tldr} {FORGO_DOCTOR}"}
    return out


def _follow_guidelines(result: dict, studies: list[dict], claim: str, ahead=None) -> dict:
    """
    The last word on a high-stakes claim. When the major health bodies give
    plain guidance and the verdict says otherwise, the verdict follows the
    guidance and the takeaway becomes "Major health guidelines say: ...".
    Two things it never does: rate a claim no study shown was used for (that
    is "Not enough evidence" by rule), or overrule "Not enough evidence" on
    papers that test nothing in people. There, the guidance is added to the
    takeaway and the stamp stays.
    """
    if not guideline_topic(claim):
        return result
    # `ahead`: the same view, started early by guidance_ahead(claim).
    view = _collect(ahead, GUIDANCE_CALL_SECONDS) if ahead is not None else guideline_view(claim)
    if not view or view["verdict"] == result.get("verdict"):
        return result
    line = GUIDELINE_LEAD + view["says"]
    verdict = result.get("verdict") or ""
    tldr = result.get("tldr") or ""
    plain = _plain_not_safe(view["says"]) if says_safe(claim) and view["verdict"] == "false" else None
    if plain is None:
        argues = breakdown.stamp_conflict(view["verdict"], line, "", claim)
    else:
        argues = not plain
    if argues:
        # A sentence that argues with its own position is no guidance.
        _guide_log.warning("a guideline answer argued with itself, so it was not used: %r (%s)",
                           line, view["verdict"])
        return result
    if not _guidance_points(view, claim):
        _guide_log.warning("a guideline answer on a claim that says no did not plainly point its way, so it "
                           "was not used: %r (%s)", line, view["verdict"])
        return result
    kind = forgoes_treatment(claim)
    group = vulnerable_group(claim)
    group_doctor = PREGNANCY_DOCTOR if group == "pregnancy" else CHILD_DOCTOR
    if verdict in ("insufficient", "complicated") and guidance_may_rate(claim, view["verdict"]):
        if kind and view["verdict"] == "false":
            _guide_log.warning("health guidance (%s) rejects a forgo-treatment claim, so the %r "
                               "becomes false: %r", ", ".join(view["bodies"]), verdict, line)
            doctor = FORGO_DOCTOR if kind == "forgo" else CURE_DOCTOR
            return _restamp(result, "false", line, doctor, claim)
        _guide_log.warning("health guidance (%s) is plain on a %s claim, so the %r becomes %s: %r",
                           ", ".join(view["bodies"]), group, verdict, view["verdict"], line)
        return _restamp(result, view["verdict"], line, group_doctor, claim)
    cited = list(result.get("cited_studies") or ())
    reasons = {s["pmid"]: s["background"] for s in studies if s.get("background")}
    if not cited or (verdict == "insufficient"
                     and evidence.untested_in_people(studies, cited, reasons)):
        if verdict != "insufficient":
            return result
        _guide_log.warning("health guidance (%s) added to a %r it cannot overrule: %r",
                           ", ".join(view["bodies"]), verdict, line)
        return {**result, "tldr": f"{tldr.rstrip()} {line}".strip()}
    _guide_log.warning("the verdict %r conflicted with health guidance (%s), so it follows the "
                       "guidance as %r: %r (was %r)", verdict, ", ".join(view["bodies"]),
                       view["verdict"], line, tldr)
    return _restamp(result, view["verdict"], line, group_doctor if group else "", claim,
                    keep_still=True)


_CURE_DENIED = re.compile(r"(?:\b(?:not|never|cannot|cant|dont|doesnt|wont)|\w+n[\u2019']t)\s+(?:\w+\s+)?"
                          r"(?:cur(?:e|es|ed|ing)|treat(?:s|ed|ing)?|heal(?:s|ed|ing)?)\b", re.IGNORECASE)


def _cure_denied(claim: str) -> bool:
    """A "not" right on cure, treat or heal, in a claim that surely says no
    ("Antibiotics do not cure colds")."""
    return bool(_CURE_DENIED.search(claim or "")) and negation.surely_denies(claim)


def _guidance_points(view: dict, claim: str) -> bool:
    """Whether a guidance position may move the stamp on this claim's
    wording. As on main, unless the claim surely says no to its own main
    statement (negation.surely_denies, two readers and the first clause) and
    is not a claim that something is safe (says_safe: "won't harm", "no
    risk" are a yes to safety, read by main's own _plain_not_safe above).
    There, a position is refused only when its own sentence can be shown to
    point the other way: a "false" (the claim's no is wrong) whose sentence
    says the same no ("Vitamin C does not cure colds" with "rejects" and
    "vitamin C is no cure for colds"), or a "true" whose sentence says the
    plain claim. When code cannot tell, main's behaviour."""
    if says_safe(claim) or not negation.surely_denies(claim):
        return True
    # A claim to stop a treatment, whatever its "no" is on, is read as on
    # main (a denied stop is parked in QUEUE 20, see DECISIONS.md).
    if forgoes_treatment(claim) == "forgo":
        return True
    said = str(view.get("says") or "")
    direction = negation.claim_direction(said)
    stance = breakdown.stance(said, claim)
    if view.get("verdict") == "false":
        return not (direction == negation.NEGATED and (stance == "yes" or _same_denied(said, claim)))
    if view.get("verdict") == "true":
        return not (direction == negation.PLAIN and stance == "no")
    return True


_DENIED_WORD = re.compile(r"(?:\b(?:not|never|cannot|no)|n't)\s+(?:(?:do|does|did|be|a|an|the|really|ever|always|"
                          r"actually)\s+)*(\w{3,})")


def _same_denied(said: str, claim: str) -> bool:
    """Whether `said` denies the same word the claim denies ("does not cure"
    and "is no cure", by the word's first four letters)."""
    norm = lambda t: str(t or "").lower().replace("\u2019", "'")
    a, b = _DENIED_WORD.search(norm(said)), _DENIED_WORD.search(norm(claim))
    return bool(a and b) and a.group(1)[:4] == b.group(1)[:4]


def _restamp(result: dict, stamp: str, line: str, doctor: str, claim: str,
             keep_still: bool = False) -> dict:
    """The result with a new stamp and the guidance line as its takeaway (plus
    a doctor line). The research lines and the explanation still describe the
    studies; a sentence in them that rules against the new stamp goes, as it
    would against any stamp. An empty still_open, or one that argues with the
    stamp, is reset, unless keep_still."""
    against = lambda t: breakdown.stamp_conflict(stamp, "", t, claim)
    explanation = " ".join(t for t in breakdown.sentences(result.get("explanation") or "")
                           if not against(t)).strip()
    bd = result.get("breakdown")
    if bd:
        bd = {**bd, "says": [t for t in bd.get("says") or [] if not against(t)]}
    out = {**result, "verdict": stamp, "tldr": f"{line} {doctor}".strip(),
           "explanation": explanation or line, "breakdown": bd}
    if not keep_still:
        still = str(result.get("still_open") or "").strip()
        if not still or against(still):
            still = "Whether any study has tested this claim directly."
        out["still_open"] = still
    return out


# ---------------------------------------------------------------------
# The words under an answer the guidance rule set
#
# The stamp follows the guidance, but the prose under it was written about
# the studies before the guidance was asked. "None of the studies found
# directly test this claim, so there isn't enough evidence to rate it" under
# a False contradicts the stamp a reader sees above it. What the studies did
# and did not test stays, said as it was; the part that says the claim
# cannot be rated goes, and a fixed sentence says what the answer rests on.
# Read on the way out (app._check_response), so a saved answer gets it too.
# ---------------------------------------------------------------------

GUIDANCE_RESTS = "This answer rests on what major health guidelines say, not on these studies."
# The verbs of rating, and the modal phrases that say it cannot be done,
# contractions and "can not" included.
_RATE_V = r"(?:rate|judge|grade)"
_RATED_V = r"(?:rated|judged|graded)"
_CANNOT = (r"(?:can\s*not|can[’']t|could\s+not|couldn[’']t|(?:is|are|was|were|am)\s+(?:not\s+)?unable\s+to"
           r"|(?:is|are|was|were)\s+not\s+able\s+to|(?:is|are|was|were)n[’']t\s+able\s+to)")
# What is rated must be the claim, the evidence, "this" or "it", or nothing
# at all (the clause ends): "unable to rate pain intensity" is about an
# outcome, not the claim.
# "from ..." names the evidence the rating would rest on, not an outcome:
# "impossible to judge from these abstracts".
_RATE_OBJ = (r"(?=\s*(?:[.,;:!?)]|$|(?:it|this|that|either\s+way|one\s+way\s+or\s+the\s+other|whether|yet|here|now"
             r"|for\s+now|at\s+all|from|(?:the|this)\s+(?:claim|evidence|question|idea|statement))\b))")
# Under "not enough evidence to rate ...", a thing rated "as" something is
# the claim's own judgement ("to rate raw milk as healthier"), whatever the
# thing is; one rated without "as" may be an outcome ("to grade the side
# effects separately") and is held to the object test.
_RATE_AS = r"(?=\s+(?:[\w’'-]+\s+){1,4}?as\s+\w)"
_CANNOT_RATE = re.compile(
    # "not enough evidence (for us) to rate it", "too little evidence to judge"
    r"(?:\bnot|n[’']t|\bno|\btoo\s+little|\binsufficient)\s+(?:\w+\s+){0,2}?(?:enough\s+)?evidence\b"
    rf"[^.!?]*?\bto\s+{_RATE_V}\b(?:{_RATE_OBJ}|{_RATE_AS})"
    # "the evidence is too thin to rate"
    rf"|\btoo\s+(?:thin|weak|limited|sparse|few|scant)\s+to\s+{_RATE_V}\b{_RATE_OBJ}"
    # "it can not be rated", "this claim can't yet be judged"
    rf"|(?:\b(?:it|this|that)|\b(?:claim|evidence|question|idea|statement)(?:\s+(?!(?:on|of|about|for)\b)\w+){{0,2}}?)"
    rf"\s+(?:{_CANNOT}|could\s+not|cannot)\s+(?:yet\s+|really\s+|reliably\s+)?be\s+{_RATED_V}\b"
    # "we can't rate it", "unable to judge this", "not possible to rate the claim"
    rf"|\b(?:{_CANNOT}|unable\s+to|(?:not\s+|(?:is|was)n[’']t\s+|im)possible\s+to|no\s+way\s+to)\s+(?:yet\s+|really\s+|reliably\s+)?{_RATE_V}\b{_RATE_OBJ}"
    # "the evidence does not allow us to rate it"
    rf"|\b(?:does|do|did)(?:\s+not|n[’']t)\s+(?:allow|let|permit)\s+(?:us\s+|one\s+|anyone\s+|readers?\s+)?(?:to\s+)?{_RATE_V}\b{_RATE_OBJ}"
    # "unratable", "unrateable"
    r"|\bunrat(?:e)?able\b"
    # "no basis to rate it", "no basis for rating"
    rf"|\bno\s+(?:real\s+|clear\s+|sound\s+)?basis\s+(?:to\s+{_RATE_V}|for\s+(?:rating|judging|grading))\b{_RATE_OBJ}"
    # "Rating this claim is not possible", "... impossible", "... cannot be done"
    r"|\b(?:rating|judging|grading)\s+(?:it|this|this\s+claim|the\s+claim|this\s+question)\s+"
    r"(?:is\s+(?:not\s+possible|impossible)|isn[’']t\s+possible|can\s*not\s+be\s+done|can[’']t\s+be\s+done)\b",
    re.IGNORECASE)
# A sentence that reports what a study or its people judged ("Investigators
# judged that ...") is about the study, whatever it says about rating.
_REPORTED = re.compile(
    r"\b(?:investigators?|authors?|researchers?|reviewers?|raters?|panel|committee|the\s+(?:trial|study|review|analysis"
    r"|meta-analysis))\s+(?:\w+\s+){0,2}?(?:judged|concluded|found|reported|stated|said|noted|felt|decided"
    r"|determined|argued|considered|wrote|suggested|thought|believed|agreed)\s+that\b", re.IGNORECASE)
# The people a study asks to rate something: when one of them is who could
# not rate, the sentence is about the study, not about this answer.
_RATERS = re.compile(
    r"\b(?:researchers?|investigators?|participants?|patients?|subjects?|authors?|raters?|reviewers?|clinicians?"
    r"|assessors?|doctors?|nurses?|volunteers?|respondents?|children|parents?|observers?|they|people)\b", re.I)
# Where a clause begins: what lies before it has another subject.
_CLAUSE = re.compile(r"[,;:]|\b(?:so|since|because|meaning|which|and|but)\b", re.I)


def _says_unrated(s: str):
    """The match where `s` says the claim, the evidence, this or it cannot be
    rated or judged, or None. Not when a study's raters are who could not
    (a sentence on how much evidence there is names no rater)."""
    for m in _CANNOT_RATE.finditer(s or ""):
        if _REPORTED.search(s, 0, m.start()):
            continue
        # "could not be graded by the review authors": a study's raters,
        # named after a passive, did the rating. That is about the study.
        by = re.match(r"\s+by\s+((?:[\w-]+\s*){1,4})", s[m.end():])
        if by and _RATERS.search(by.group(1)):
            continue
        if re.search(r"\bevidence\b|^too\b", m.group(0), re.I):
            return m
        cuts = list(_CLAUSE.finditer(s, 0, m.start()))
        clause = s[cuts[-1].end() if cuts else 0:m.start()]
        if not _RATERS.search(clause):
            return m
    return None


# The joint before a closing "so it can't be rated": what comes before it is
# a statement about the studies and stays.
_SO_JOINT = re.compile(r",?\s+(?:and\s+)?(?:so|since)\b|,\s+(?:which means|meaning)\b", re.IGNORECASE)
_END_REF = re.compile(r"\s*(\((?:Study|Studies)\b[^)]*\))\s*[.!?]?\s*$")


# The lead as a model might write it: any case, any spacing, with or
# without "major" and "health", "say(s)" or "state(s)", always with its
# colon. Read after any run of marks at the very start (quotes, dashes,
# bold or italic marks, spaces, zero-width characters).
_LEAD_SAID = re.compile(r"(?:major\s+)?(?:health\s+)?guidelines\s+(?:says?|states?)\s*:\s*", re.IGNORECASE)
_MARK_PAIR = {"\u201c": "\u201d", "\u2018": "\u2019", "\u00ab": "\u00bb"}


def _lead_marks(text: str) -> int:
    """How many characters at the start of `text` are not letters or digits."""
    i = 0
    while i < len(text) and not text[i].isalnum():
        i += 1
    return i


def without_lead(tldr: str) -> str:
    """The model's takeaway without a guidance lead it wrote itself. The
    lead is code's alone (follow_guidelines and _restamp write it), so a
    reply that opens with it is read as any other: the words after it stay,
    with their capital back. A quote or mark that opened the lead is not
    left dangling: its closing partner, when it is the last such mark in
    what is left, goes too."""
    text = str(tldr or "")
    start = _lead_marks(text)
    m = _LEAD_SAID.match(text, start)
    if not m:
        return text
    opened = [ch for ch in text[:start] if not ch.isspace() and ch not in "-\u2010\u2011\u2012\u2013\u2014\u2015"
              and ch not in "\u200b\u200c\u200d\u2060\ufeff"]
    closers = [_MARK_PAIR.get(ch, ch) for ch in opened]
    rest = text[m.end():].lstrip()
    # A mark that closes the opening right after the colon ("**...say:**").
    while rest[:1] and rest[:1] in closers:
        closers.remove(rest[:1])
        rest = rest[1:].lstrip()
    rest = _LEAD_REPEAT.sub("", rest, count=1).strip()
    # One that closes it at the end ("\"...say: stop it.\"").
    for close in closers:
        if close in "\"'*_`" and rest.count(close) % 2 == 0 and not rest.endswith(close):
            continue
        at = rest.rfind(close)
        if at >= 0:
            rest = (rest[:at] + rest[at + 1:]).strip()
    return rest[:1].upper() + rest[1:]


def from_guidance(tldr, claim) -> bool:
    """An answer the guidance rule set: its takeaway opens with the lead,
    on a claim the rule reads at all (guideline_topic: follow_guidelines
    writes the lead on no other claim). A lead on any other claim (a row
    saved before the model's own lead was taken off) is an ordinary answer.
    Guidance only added to a "Not enough evidence" takeaway does not count.
    A claim a life-stage row speaks to (safety_lines.stage_avoid) counts as
    one guidance is read for: app._check_response writes the lead there."""
    return str(tldr or "").startswith(GUIDELINE_LEAD) and (
        guideline_topic(claim) or safety_lines.stage_avoid(claim) is not None)


def unrated_said(text: str) -> str:
    """`text` without any saying that the claim cannot be rated. A sentence
    that ends "..., so there isn't enough evidence to rate it" keeps what
    it says before the "so" (and its closing citation); one that says
    nothing else goes."""
    out = []
    for s in breakdown.sentences(text or ""):
        m = _says_unrated(s)
        if not m:
            out.append(s)
            continue
        joints = list(_SO_JOINT.finditer(s, 0, m.start()))
        head = s[:joints[-1].start()].rstrip(" ,;:") if joints else ""
        ref = _END_REF.search(s)
        if ref and ref.group(1) not in head:
            head = f"{head} {ref.group(1)}"
        if len(head.split()) >= 3:
            out.append(head + ".")
    return " ".join(out)


def guidance_prose(explanation: str, still_open: str, bd: dict | None):
    """(explanation, still_open, breakdown) for an answer the guidance rule
    set, with nothing in them saying the claim cannot be rated. When the
    explanation said so, it now ends on GUIDANCE_RESTS instead."""
    if _says_unrated(explanation or ""):
        explanation = f"{unrated_said(explanation)} {GUIDANCE_RESTS}".strip()
    if _says_unrated(still_open or ""):
        still_open = unrated_said(still_open) or "Whether any study has tested this claim directly."
    if bd and any(_says_unrated(t) for t in breakdown.prose_of(bd)):
        bd = breakdown.map_prose(bd, unrated_said)
    return explanation, still_open, bd


# The effect box under an answer the guidance rule set. The stamp did not
# come from a study's figure, so the box does not headline one, or a size
# word: under "False" on alcohol in pregnancy it read "found no consistently
# significant effects", which a reader skimming could take as permission.
# Each study and its own finding stay in the study list as they are.
GUIDANCE_EFFECT = ("This answer rests on what major health guidelines say, "
                   "not on a measured effect size.")
# The evidence line under an answer the guidance rule set. The studies did
# not decide that answer, so the line rates none of them: it says, with no
# strength word, what the answer rests on.
GUIDANCE_LINE = "Rests on health guidance, not on these studies"


def guidance_effect(bd: dict | None) -> dict | None:
    """The breakdown of an answer the guidance rule set, its effect box
    saying GUIDANCE_EFFECT in place of a study's figure. A breakdown with no
    effect box gets none. A line of "What the research says" that was picked
    from the effect box (breakdown.says takes its figure) goes with it, so
    the figure is not headlined there instead."""
    if not bd or not str(bd.get("effect_size") or "").strip():
        return bd
    key = lambda t: re.sub(r"[^a-z0-9]+", "", t.lower())
    boxed = {key(t) for t in breakdown.sentences(bd["effect_size"])}
    says = [t for t in bd.get("says") or [] if key(t) not in boxed]
    return {**bd, "effect_size": GUIDANCE_EFFECT, "says": says}


def _complete_json(prompt: str, schema: dict, max_tokens: int, temperature: float | None = None,
                   limit: float | None = None):
    call = _gemini_json if provider() == "gemini" else _anthropic_json
    return _within(DEFAULT_CALL_SECONDS if limit is None else limit,
                   call, prompt, schema, max_tokens, temperature)


# ---------------------------------------------------------------------
# Call 1: claim -> PubMed query
# ---------------------------------------------------------------------

def _clean_query(raw: str, claim: str) -> str:
    """
    Reduce whatever the model returned to a single-line PubMed query.
    Takes the first non-empty line and strips wrapping quotes/backticks.
    Falls back to the claim itself if nothing usable came back.
    """
    for line in raw.splitlines():
        line = line.strip().strip("`")
        if _LABELLED.match(line):
            continue
        if line.startswith(("Query:", "query:")):
            line = line.split(":", 1)[1].strip()
        if len(line) >= 2 and line[0] == line[-1] and line[0] in "\"'":
            line = line[1:-1].strip()
        if line:
            return line
    return claim


def extract_search_terms(claim: str) -> tuple[str, str, str]:
    """
    Turn a casual claim into a decent PubMed search query.

    Returns (query, surrogate, understood). `understood` is the claim with
    its spelling fixed, or the claim exactly as typed when nothing needed
    fixing or the fix went further than spelling (see spelling_fix).
    The surrogate is the OR-group of measurable
    stand-ins for an outcome nobody measures directly, empty when trials
    measure the outcome itself. It never enters the query: it runs as a
    search of its own in pubmed.search_and_fetch, so a claim about hair
    loss can still reach the trials that measured the hormone.
    """
    # Temperature 0: the same claim is meant to get the same search, so the
    # model is asked for its single most likely wording, not a fresh one.
    raw = _complete_text(_query_prompt(claim), max_tokens=256, temperature=0,
                         limit=QUERY_CALL_SECONDS)
    return _two_groups(_clean_query(raw, claim)), _surrogate(raw), spelling_fix(claim, _claim_line(raw))


def _query_prompt(claim: str) -> str:
    return (
        "A student typed this health claim into a fact-checking "
        f'tool: "{claim}"\n\n'
        "Write the best PubMed search query to find studies relevant to "
        "this claim.\n\n"
        "Structure: exactly 2 bracketed groups joined with one AND. The "
        "first group is the thing being taken or done, the second is the "
        "outcome it is supposed to affect. Inside each group, list the "
        "synonyms and near-synonyms for that one idea, joined with OR. AND "
        "narrows and OR widens, so every term that means roughly the same "
        "thing belongs in the same bracket. Putting two synonyms either "
        "side of an AND asks for papers that use both words, which throws "
        "away most of the good evidence.\n\n"
        "Never add a third group. A claim often carries a condition (\"but "
        "only if you are deficient\", \"in older adults\", \"over 12 "
        "weeks\"). That condition is something to judge from the evidence, "
        "not something to search for: AND-ing it excludes the very trials "
        "that would settle whether it is true. Leave it out of the query.\n\n"
        "Example for \"vitamin D stops you catching colds\":\n"
        "(vitamin D OR cholecalciferol) AND (respiratory tract infection OR "
        "common cold OR influenza OR acute respiratory infection)\n\n"
        "Keep the specific food, product, or substance named in the claim "
        "in the first group, using its common name (e.g. \"celery\", "
        "\"apple cider vinegar\"), since that is how study titles refer to "
        "it, and add its scientific or trade name as an OR if it has a "
        "well known one. For the condition or outcome, give the standard "
        "medical term (the kind used in MeSH headings) and the everyday "
        "word for it as ORs, so papers are found whichever one they use.\n\n"
        "For a drink, name the drinking, not the chemical in it: \"red wine "
        "is good for the heart\" starts (red wine OR wine OR alcohol drinking "
        "OR alcohol consumption OR moderate drinking). Never use \"ethanol\" "
        "or a compound such as \"polyphenols\" or \"resveratrol\" for a "
        "drink: they find ethanol injected during heart surgery and cocoa "
        "supplements, not people drinking it.\n\n"
        "When the claim is about lowering the risk of something or "
        "preventing it, the outcome is getting it, not living with it, so "
        "the outcome group asks for new cases: for \"exercise lowers the "
        "risk of depression\" it is (incident depression OR depression "
        "prevention OR risk of depression OR depressive symptoms onset). "
        "Otherwise the search returns treatment trials in people who already "
        "have it, which cannot answer the claim.\n\n"
        "Do not add a study-design filter: the tool runs that as a second "
        "search of its own.\n\n"
        "Then, and only if nobody measures the claim's outcome directly, add "
        "a second line beginning \"Surrogate: \" with an OR group of the "
        "measurable stand-ins for it: the things a trial would measure "
        "instead. For \"creatine makes you lose your hair\" that line is "
        "\"Surrogate: dihydrotestosterone OR DHT OR testosterone\", because "
        "the trials measured the hormone and counted nobody's hair. Leave the "
        "line out when trials measure the outcome itself, and never move the "
        "surrogate into the query: it runs as a search of its own.\n\n"
        "People type fast and misspell. Search with the words they meant: "
        "\"vacines cause autisim\" is a claim about vaccines and autism. "
        "Then, only if the claim has spelling mistakes or typos, add a last "
        "line beginning \"Claim: \" with the claim as they meant to type "
        "it: the spelling fixed and nothing else changed. Keep their words, "
        "their order and their meaning, including any \"not\". Leave the "
        "line out when the spelling is already right.\n\n"
        "Respond with the search query on the first line and nothing else "
        "except those optional lines. No quotes, no explanation."
    )


# Which wording of the prompt above wrote a saved search. A saved search is
# only reused under the prompt that wrote it, so changing the prompt starts
# every claim afresh rather than mixing old searches with new ones.
QUERY_PROMPT_VERSION = hashlib.sha256(_query_prompt("\0").encode()).hexdigest()[:12]


# Lines after the query that carry something else, never the query itself.
_LABELLED = re.compile(r"(?i)^(surrogate|indirect|proxy|claim)\s*:")


def _claim_line(raw: str) -> str:
    """The optional "Claim:" line, or ""."""
    for line in str(raw or "").splitlines():
        line = line.strip().strip("`")
        if re.match(r"(?i)^claim\s*:", line):
            return line.split(":", 1)[1].strip().strip("\"'\u201c\u201d ")
    return ""


# How alike the typed and corrected claims must be, letter for letter, for
# the change to count as a spelling fix rather than a rewrite.
SPELLING_SIMILARITY = 0.72
# "dont", "doesnt": the commonest typo of all, and it carries the "not".
_APOSTROPHE = re.compile(r"\b(do|does|did|is|are|was|were|ca|wo|could|should|would|has|have)nt\b",
                         re.IGNORECASE)
_NEGATION = re.compile(r"\b(?:not|no|never|none|nothing|cannot|without|\w+n't)\b",
                       re.IGNORECASE)


def _letters(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", "", (text or "").lower())).strip()


def spelling_fix(typed: str, fixed: str) -> str:
    """
    The corrected claim, or the claim as typed.

    The model is asked to fix spelling and nothing else, and this checks it
    did: the two must stay close letter for letter, keep about the same
    number of words, and say "not" the same number of times. A model that
    tidied "vacines dont cause autisim" into "vaccines cause autism" has
    changed the question, and the reader gets their own words back instead.
    """
    typed = (typed or "").strip()
    fixed = re.sub(r"\s+", " ", (fixed or "").strip())
    if not fixed or len(fixed) > len(typed) * 1.5 + 10:
        return typed
    a, b = _letters(typed), _letters(fixed)
    if not b or a == b:
        return typed
    if abs(len(a.split()) - len(b.split())) > 2:
        return typed
    fixed = _APOSTROPHE.sub(lambda m: m.group(1) + "n't", fixed)
    if len(_NEGATION.findall(_APOSTROPHE.sub(lambda m: m.group(1) + "n't", typed))) \
            != len(_NEGATION.findall(fixed)):
        return typed
    if difflib.SequenceMatcher(None, a, b).ratio() < SPELLING_SIMILARITY:
        return typed
    typed_words = a.split()
    if not all(_misspelled_from(w, typed_words) for w in b.split()):
        return typed
    return fixed[:1].upper() + fixed[1:]


# Texting shorthand a corrected claim may spell out in full.
_SHORTHAND = {"u": "you", "ur": "your", "r": "are", "n": "and", "2": "to", "4": "for",
              "b4": "before", "bc": "because", "cuz": "because", "coz": "because", "w": "with",
              "thru": "through", "gud": "good", "gr8": "great", "luv": "love", "y": "why",
              "da": "the", "dat": "that"}


def _misspelled_from(word: str, typed_words: list[str]) -> bool:
    """
    True when this word of the corrected claim is one the reader typed, a
    misspelling of one, shorthand for one, or half of two run together
    ("redwine"). "causes" is none of those for "prevents", so a fix that
    swaps one for the other is a rewrite, not a spelling fix.
    """
    w = word.replace("'", "")
    for t in typed_words:
        t = t.replace("'", "")
        if w == t or _SHORTHAND.get(t) == w:
            return True
        if len(w) >= 3 and len(t) > len(w) and w in t:
            return True
        if difflib.SequenceMatcher(None, w, t).ratio() >= 0.6:
            return True
    return False


# A surrogate long enough to be prose is not an OR group.
SURROGATE_MAX = 120


def _surrogate(raw: str) -> str:
    """
    The optional "Surrogate:" line, or "".

    The label is required rather than inferred from position. An unlabelled
    second line is as likely to be the model explaining itself as naming a
    stand-in, and a stray sentence pushed into a PubMed query would quietly
    cost a check one of its eight slots.
    """
    for line in str(raw or "").splitlines():
        line = line.strip().strip("`")
        if not re.match(r"(?i)^(surrogate|indirect|proxy)\s*:", line):
            continue
        group = line.split(":", 1)[1].strip().strip("()\"' ")
        if (not group or len(group) > SURROGATE_MAX or " AND " in group.upper()
                or "[" in group
                or re.fullmatch(r"(?i)\s*(none|n/?a|-+)\s*", group)):
            return ""
        return group
    return ""


def _two_groups(query: str) -> str:
    """
    Keep the first two AND-groups and drop the rest.

    The prompt asks for two; this is what happens when it gets three. A
    third group is almost always the claim's condition ("only if you are
    deficient"), and AND-ing it removes the trials that would answer it:
    the landmark vitamin D meta-analyses disappear from the results of a
    query that insists every paper also say "deficiency".
    """
    parts = pubmed.split_and(query)
    return " AND ".join(parts[:2]) if len(parts) > 2 else query


# ---------------------------------------------------------------------
# Call 2: studies -> verdict
# ---------------------------------------------------------------------

def _format_study_for_prompt(i: int, study: dict, outcome: str = "",
                             surrogate: str = "", claim: str = "") -> str:
    pub_types = ", ".join(study.get("publication_types") or []) or "not specified"
    abstract = (study.get("abstract") or "(no abstract available)").strip()
    # Trim very long abstracts so the prompt stays a reasonable size.
    if len(abstract) > 1500:
        abstract = abstract[:1500] + "..."
    # Who was enrolled, read off the record rather than left for the model
    # to notice. A trial in one narrow group is strong evidence about that
    # group and weak evidence about everyone else, and saying so here is
    # what lets the prompt below insist the answer names them.
    pop = evidence.population(study, claim)
    if pop and pop in evidence.claim_groups(claim):
        who = f"Population: {pop}, the group this claim is about"
    else:
        who = f"NARROW POPULATION: {pop} only" if pop else "Population: general"
    # Whether this record measured the claim's outcome or a stand-in for it,
    # read off the title and abstract rather than left to the model. A trial
    # that measured a hormone has not measured hair loss, and the answer is
    # only allowed to use it if it says which one it measured.
    stand_in = evidence.indirect(study, outcome, surrogate)
    lines = [
        f"[Study {i}] \"{study.get('title')}\"",
        f"Journal: {study.get('journal') or 'unknown'} ({study.get('year') or 'unknown'})",
        f"Publication type: {pub_types}",
        who,
    ]
    if stand_in:
        lines.append(f"INDIRECT: measures {stand_in}, not the outcome in the claim")
    # How much weight this one record can bear, read off the record. The
    # model was calling a trial of two ways to use a desk "randomised
    # evidence" that desks help; a trial with nobody who went without
    # cannot say that, and the line here is what lets the prompt insist.
    caveats = evidence.trial_caveats(study)
    if "no untreated comparison group" in caveats:
        lines.append("NO UNTREATED COMPARISON GROUP: everyone got some version of "
                     "the treatment, so this cannot show it beats doing nothing")
        caveats.remove("no untreated comparison group")
    if caveats:
        lines.append("LIMITED: " + "; ".join(caveats))
    why_off = evidence.off_topic(study, claim)
    if why_off:
        lines.append(f"OFF TOPIC: {why_off}. Do not cite it")
    elif evidence.background_reasons([study], claim):
        why_back = evidence.background_reasons([study], claim)[study["pmid"]]
        if why_back in _WITHDRAWN_SAID:
            lines.append(f"BACKGROUND ONLY: {_WITHDRAWN_SAID[why_back]}. It never counts as "
                         f"evidence for or against this claim. Do not cite it")
        else:
            lines.append(f"BACKGROUND ONLY: {_BACKGROUND_SAID[why_back]}. It is not a test of "
                         f"this claim in people and never counts as evidence for or against it")
    # Only for a review whose reference list names a retracted paper: every
    # other entry is exactly as before.
    flagged = evidence.cited_retracted(study)
    if flagged:
        ids = ", ".join(f["pmid"] for f in flagged)
        lines.append(f"CITES A RETRACTED STUDY: this review's reference list includes PubMed {ids}, "
                     f"later retracted. Do not count its pooled result as support for the claim unless "
                     f"the abstract says the result held without that study. A harm or a doubt it "
                     f"reports still counts.")
    rated = evidence.review_certainty(study, outcome, strict=True)
    if rated in ("low", "very low"):
        where = " on this outcome" if evidence.certainty_on_outcome(study, outcome) else ""
        lines.append(f"LOW CERTAINTY: this review rates its own evidence{where} "
                     f"as {rated} certainty")
    lines.append(f"Abstract: {abstract}\n")
    return "\n".join(lines)


# The BACKGROUND ONLY marker's words, by evidence.background_reasons.
_BACKGROUND_SAID = {
    evidence.BG_LAB: "an animal or lab study",
    evidence.BG_OPINION: "an opinion piece or commentary, which measured nothing",
    evidence.BG_GUIDE: "a product or buying guide, which measured nothing",
}
# The same marker for a paper the journal withdrew, or a journal notice.
_WITHDRAWN_SAID = {
    evidence.BG_RETRACTED: "the journal retracted this paper, so its findings must not be relied on",
    evidence.BG_NOTICE: "a journal notice of a retraction, correction or concern, which measured nothing",
}


def _subgroup_block(studies: list[dict], claim: str) -> str:
    """
    The sentences in these abstracts that answer the claim's own condition.

    Pulled out of the abstracts in code and handed to the model as its own
    block, because the failure this fixes is a reading failure: the model
    had these sentences in front of it and still wrote that the condition
    was never tested.
    """
    hits = evidence.subgroup_findings(studies, claim)
    if not hits:
        return ""
    lines = [f"- Study {h['study']}, on {h['condition']}: \"{h['sentence']}\""
             for h in hits]
    return ("SUBGROUP FINDINGS the abstracts above report on the claim's own "
            "condition:\n" + "\n".join(lines))


# The model is constrained to emit exactly this shape. "verdict" is an
# enum so the UI never sees a value it can't render, and study numbers
# are integers so the PMID mapping below can't blow up on a string.
#
# The deeper layer's fields (breakdown.SCHEMA_PROPERTIES) are merged in
# here rather than asked for separately: the model has already read these
# abstracts in this call, and a second call would double the cost of a
# check to re-read them. See breakdown.py.
VERDICT_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": list(VALID_VERDICTS)},
        "tldr": {"type": "string"},
        "explanation": {"type": "string"},
        "still_open": {"type": "string"},
        "cited_study_numbers": {"type": "array", "items": {"type": "integer"}},
        # One judgement per study, on the two things a study has to match to
        # be evidence for this claim. Read by _relevance below.
        "relevance": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "study": {"type": "integer"},
                    "subject": {"type": "boolean"},
                    "outcome": {"type": "boolean"},
                    # Whether it reports or pools anything measured in
                    # people. An essay, a buying guide or a cow trial does not.
                    "in_people": {"type": "boolean"},
                    # Which way its own result points on this claim. With
                    # the design, read in code, this is how a trial that
                    # says yes outranks a survey that says no.
                    "finding": {"type": "string",
                                "enum": ["for", "against", "mixed", "unclear"]},
                },
                "required": ["study", "subject", "outcome", "in_people", "finding"],
                "additionalProperties": False,
            },
        },
        **breakdown.SCHEMA_PROPERTIES,
    },
    "required": ["verdict", "tldr", "explanation", "still_open", "cited_study_numbers",
                 "relevance"] + breakdown.SCHEMA_REQUIRED,
    "additionalProperties": False,
}


def _fallback(explanation: str, tldr: str = "Couldn't reach a verdict from the evidence found.",
              still_open: str = "", verdict: str = "complicated") -> dict:
    return {"verdict": verdict, "tldr": tldr, "explanation": explanation,
            "still_open": still_open, "cited_studies": [], "breakdown": None}


# ---------------------------------------------------------------------
# The prose gate. Models pad answers with throat-clearing and dashes; the
# ticket has room for neither. This is deterministic and cheap, so it
# runs on every verdict instead of spending a second model call on it.
# ---------------------------------------------------------------------

TLDR_MAX = 160
EXPLANATION_MAX = 700
STILL_OPEN_MAX = 200

_FILLER = re.compile(
    r"^(?:it(?:'|\u2019)?s|it is)\s+(?:important|worth|crucial|essential)\s+to\s+(?:note|remember|mention|highlight)\s+that\s+"
    r"|^(?:overall|in\s+conclusion|in\s+summary|ultimately|notably|importantly|interestingly|additionally|furthermore|moreover),?\s+",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"\u201c(])")

# Words this product never says (the copy rules in CLAUDE.md). Flagged, not
# rewritten: swapping one word for another can change what a sentence
# claims, and a verdict's wording is not ours to guess at. The flag is a log
# line naming the words, never the text, so the prompt can be fixed against
# it. "elevated" and "elevation" are left out on purpose: elevated blood
# pressure is a finding, not a sales word.
BANNED_WORDS = ("leverage", "seamless", "empower", "unlock", "robust",
                "actionable", "data-driven", "solutions", "testament",
                "landscape", "delve", "elevate")
_BANNED = re.compile(
    r"\b(?:leverag(?:e|es|ed|ing)|seamless(?:ly)?|empower\w*|unlock\w*|robust\w*"
    r"|actionable|data-driven|solutions|testaments?|landscapes?"
    r"|delv(?:e|es|ed|ing)|elevate|elevates|elevating)\b",
    re.IGNORECASE,
)
_copy_log = logging.getLogger("evident.copy")


def banned_words(text: str) -> list[str]:
    """The banned words in `text`, lower-cased, each once, in order of first use."""
    seen: list[str] = []
    for m in _BANNED.finditer(text or ""):
        w = m.group(0).lower()
        if w not in seen:
            seen.append(w)
    return seen


def _cap(text: str, limit: int) -> str:
    """Cut at the last sentence boundary that fits; else at a word boundary."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    ends = [m.end() for m in re.finditer(r"[.!?](?=\s|$)", cut)]
    if ends and ends[-1] > limit // 2:
        return cut[:ends[-1]].strip()
    cut = cut.rsplit(" ", 1)[0].rstrip(" ,;:")
    return cut + "."


def tidy_prose(text: str, limit: int) -> str:
    """
    Strip the tells (filler openers, dashes as punctuation, doubled
    spaces), make sure the text ends like a sentence, and cap its length
    at a sentence boundary. Returns "" for empty input.
    """
    t = (text or "").strip()
    if not t:
        return ""
    # A dash between numbers is a range: "5 to 10 mg", never "5, 10 mg".
    t = re.sub(r"(?<=\d)\s*[\u2014\u2013]\s*(?=\d)", " to ", t)
    # Dashes used as punctuation become a comma or a full stop.
    t = re.sub(r"\s*[\u2014\u2013]\s*(?=[A-Z])", ". ", t)
    t = re.sub(r"\s*[\u2014\u2013]\s*", ", ", t)
    t = re.sub(r"\s+--\s+", ", ", t)
    # A hyphen with a space either side, between words, is a dash too. Only
    # between letters, so "5 - 10 mg" keeps its meaning.
    t = re.sub(r"(?<=[A-Za-z])\s+-\s+(?=[A-Za-z])", ", ", t)
    # Numbers in digits, here and not later, so a number spelled out in
    # words meets the gate like any other (breakdown.digits).
    t = breakdown.digits(t)
    # Filler openers, per sentence.
    parts = _SENTENCE_END.split(t)
    cleaned = []
    for part in parts:
        part = part.strip()
        before = part
        part = _FILLER.sub("", part)
        if part != before and part:
            part = part[0].upper() + part[1:]
        if part:
            cleaned.append(part)
    t = " ".join(cleaned)
    t = re.sub(r"\s{2,}", " ", t).strip()
    t = re.sub(r"\s+([,.;:!?])", r"\1", t)
    if t and t[-1] not in ".!?\"\u201d":
        t += "."
    hits = banned_words(t)
    if hits:
        _copy_log.warning("model prose used banned words: %s", ", ".join(hits))
    return _cap(t, limit)


def weigh_evidence(claim: str, studies: list[dict], query: str = "",
                   surrogate: str = "", retractions=None) -> dict:
    """
    Ask the model to weigh study quality and produce a verdict.

    Returns a dict: {"verdict": "true"|"false"|"complicated",
                      "tldr": str, "explanation": str, "still_open": str,
                      "cited_studies": [pmid, ...],
                      "breakdown": dict | None}

    "breakdown" is the deeper layer, gated by breakdown.py, or None when
    nothing in it survived the gate. It costs no extra call: its fields
    ride on this one.

    `query` and `surrogate` come from the search step. They are what lets
    this step tell a study that measured the claim's outcome from one that
    measured a stand-in. Normally one call; a second only when the answer
    contradicts itself or wanders off the claim, which the consistency
    check below catches before a reader sees it.

    `retractions`, when given, puts the retraction lookup's flags on the
    studies (the app's lookup, still in flight). The studies already carry
    the flags known without it. The verdict call starts on the prompt as it
    stands, beside the lookup; when the flags are in and the prompt is the
    same, that call is the verdict call. When they change it (the lookup
    found a retracted paper the check did not know of), its reply is not
    used and the verdict call is made on the new prompt, as before.
    """
    if not studies:
        return follow_guidelines(_fallback(
            "No relevant studies were found on PubMed for this claim. "
            "That doesn't mean the claim is false, it may just not be "
            "well studied yet, or the search terms need refining.",
            tldr=NO_STUDIES_TLDR,
            still_open="Whether anyone has tested this claim directly. PubMed found nothing that does.",
            verdict="insufficient",
        ), studies, claim)

    # From here follow_guidelines(..., claim) is always reached unless a
    # step fails, and its guidance call reads the claim alone: start it now,
    # beside the verdict call.
    ahead = guidance_ahead(claim)
    groups = pubmed.split_and(query or "")
    subject = groups[0] if groups else ""
    outcome = groups[1] if len(groups) > 1 else ""

    def verdict_prompt():
        studies_block = "\n\n".join(
            _format_study_for_prompt(i + 1, s, outcome, surrogate, claim)
            for i, s in enumerate(studies)
        )
        return weigh_prompt(claim, studies_block,
                            _subgroup_block(studies, claim)) + _confounded_note(studies)

    # Temperature 0, like the search: the same claim over the same studies
    # should read the same way every time it is checked.
    early = None
    if retractions is not None:
        before = verdict_prompt()
        ctx = contextvars.copy_context()
        early = _EARLY.submit(ctx.run, _complete_json, before, VERDICT_SCHEMA, max_tokens=12000,
                              temperature=0, limit=VERDICT_CALL_SECONDS)
        early.since = _mono()
        retractions()
    prompt = verdict_prompt()
    reported = evidence.conditions_reported(studies, claim)
    if early is not None and prompt == before:
        raw, stop_note = _collect(early, VERDICT_CALL_SECONDS)
    else:
        raw, stop_note = _complete_json(prompt, VERDICT_SCHEMA, max_tokens=12000, temperature=0,
                                        limit=VERDICT_CALL_SECONDS)
    result = _read_verdict(raw, stop_note, studies, claim, subject=subject, outcome=outcome, surrogate=surrogate)
    kept = raw, stop_note
    read = {}
    said = _stamp_disagrees(result, claim, read)

    # One retry, and only when the answer disagrees with itself. Dropping a
    # contradictory sentence is not an option here: the two halves are both
    # claims about the evidence, and code cannot tell which one is the true
    # one. Asking again is the cheapest honest move, and if the second
    # answer is no better the first one stands.
    faults = _faults(result, claim, reported, studies, said)
    if faults:
        raw, stop_note = _complete_json(prompt + _redo_note(faults),
                                        VERDICT_SCHEMA, max_tokens=12000, temperature=0,
                                        limit=VERDICT_CALL_SECONDS)
        again = _read_verdict(raw, stop_note, studies, claim, subject=subject, outcome=outcome, surrogate=surrogate)
        # A retry that failed outright has no breakdown and is not an answer.
        # One that says nothing here tests the claim may have none either,
        # and is one.
        # A retry missing its short answer or its still-open line is not an
        # answer either; one that has both beats a first answer that does not.
        answered = (again.get("breakdown") or (again.get("verdict") == "insufficient"
                                               and again.get("tldr"))) and has_lines(again)
        if answered:
            said_again = _stamp_disagrees(again, claim, read)
            if (not has_lines(result)
                    or len(_faults(again, claim, reported, studies, said_again)) < len(faults)):
                result, said = again, said_again
                kept = raw, stop_note
    # The stamp and the takeaway are one answer. Asked once to agree and
    # still apart, the stamp follows the takeaway: a reader acts on the
    # sentence, and the sentence is the half the model wrote out in words.
    # The stamp is set before the gates in _read_verdict, so every downgrade
    # there still applies to it.
    if said:
        _stamp_log.warning("stamp %r still disagreed with the takeaway (%s) after the retry, "
                           "so it follows the takeaway: %r", result.get("verdict"), said,
                           result.get("tldr"))
        result = _read_verdict(*kept, studies, claim, follow=breakdown.STAMP_FOR[said],
                               subject=subject, outcome=outcome, surrogate=surrogate)
    # A reply that could not be read at all (cut off, declined, not JSON) is
    # not an answer about the evidence. It ends in the app's error response,
    # with what went wrong and a way out, and is never saved, logged or
    # listed as a verdict.
    if result.get("unread"):
        _stamp_log.warning("the reply could not be read: %s", result["unread"])
        raise ProviderError("other", unread_reply(result["unread"]), way_out(result["unread"]))
    # Which studies were off topic is a fact about this answer, so it is
    # written onto the records the answer is shown and cached with: the
    # chart leaves them out of its strong count, and says why.
    # Only an answer read from the model's reply carries this key; the
    # fallbacks for a reply that could not be read at all do not.
    replied = "off_topic" in result
    off = result.pop("off_topic", None) or {}
    back = result.pop("background", None) or {}
    result.pop("ranked", None)
    result.pop("guarded", None)
    for s in studies:
        s.pop("off_topic", None)
        s.pop("background", None)
        if s["pmid"] in off:
            s["off_topic"] = off[s["pmid"]]
        elif s["pmid"] in back:
            s["background"] = back[s["pmid"]]
    result = _settle_confounding(_settle_ruling(result, claim), studies)
    result = follow_guidelines(_too_thin(check_faithful(result, studies, claim, outcome, subject), studies, claim),
                               studies, claim, ahead=ahead)
    # Every finished answer has a short answer and a line on what is still
    # open. A reply that leaves either empty, after every gate and the retry
    # above, is a failed reply: it ends in the app's error response, with a
    # way out, and is never saved or shown as an answer.
    if replied and not has_lines(result):
        _stamp_log.warning("the reply left its short answer or its still-open line empty: %r",
                           {k: result.get(k) for k in ("verdict", "tldr", "still_open")})
        raise ProviderError("other", INCOMPLETE_REPLY, "either")
    return result


THIN_TLDR = "The studies found are too few or too small to say whether this is true."


# A sentence that names the "It's complicated" stamp itself.
_NAMES_COMPLICATED = re.compile(
    r"\b(?:verdict|answer|rating|stamp|result|claim|picture|evidence|question)\s+(?:is|was|remains|seems)\s+"
    r"(?:rated\s+|stamped\s+)?[\"\u201c\u2018']?(?:it[\u2019']?s\s+)?complicated\b(?!\s+by)"
    r"|\bit[\u2019']?s\s+complicated\b(?!\s+by)|\bit\s+is\s+complicated\b(?!\s+by)"
    r"|\b(?:rated|stamped|marked)\s+[\"\u201c\u2018']?(?:it[\u2019']?s\s+)?complicated\b"
    r"|[\"\u201c\u2018]complicated[\"\u201d\u2019]", re.IGNORECASE)


def _too_thin(result: dict, studies: list[dict], claim: str) -> dict:
    """
    "It's complicated" says the answer depends on who, how much or which
    outcome. On evidence too thin to show that (evidence.too_thin), the
    answer is "Not enough evidence" instead, and says why. Only ever moves
    "complicated" to "insufficient". Runs after the faithfulness check, on
    what the model already returned, so it costs no call.
    """
    if result.get("verdict") != "complicated":
        return result
    why = evidence.too_thin(studies, result.get("cited_studies") or ())
    if not why:
        return result
    _stamp_log.warning("a 'complicated' on thin evidence becomes 'insufficient': %s", why)
    tldr = result.get("tldr") or ""
    # A short answer that argues with the new stamp, or names the old one
    # ("It's complicated whether ..."), is replaced the same way. Only the
    # short answer: the stamp set below is the only label this can give.
    if (not tldr or breakdown.stamp_conflict("insufficient", tldr, "", claim)
            or _NAMES_COMPLICATED.search(tldr)):
        tldr = THIN_TLDR
    because = f"The evidence is too thin to rate, because {why}."
    explanation = (str(result.get("explanation") or "").rstrip() + " " + because).strip()
    # A breakdown sentence that names the old stamp ("The verdict is
    # complicated because ...") would argue with the new one, so it goes.
    # Only the stamp: "a complicated pregnancy" and "colds complicated by
    # asthma" are the studies' own words and stay.
    named = _NAMES_COMPLICATED
    bd = breakdown.map_prose(result.get("breakdown"), lambda t: " ".join(
        x for x in breakdown.sentences(t or "") if not named.search(x)))
    # The strength line said why the old stamp; the rule's own sentence
    # says why this one. Nothing else in the breakdown changes.
    if isinstance(bd, dict) and bd.get("strength"):
        bd = {**bd, "strength": because}
    return {**result, "verdict": "insufficient", "tldr": tldr, "explanation": explanation,
            "breakdown": bd}


# The way out a failure names follows the kind of failure. The weighing call
# runs at temperature 0 and nothing is saved, so a reply the model declined
# will almost always be declined again: only other words can help. A reply
# cut off, or one with a line missing, may or may not come back whole, so
# both ways are named. A reply that could not be read at all is a fault a
# second try can clear.
DECLINED = "declined to answer this one"
CUT_OFF = "ran out of room before finishing"
UNREADABLE = "sent back a reply that could not be read"
REWORD = "Try the claim in other words."
EITHER = "Try again, or try the claim in other words."
INCOMPLETE_REPLY = f"The AI model sent back an answer with a line missing. {EITHER}"
_WAY_OUT = {DECLINED: "reword", CUT_OFF: "either"}


def way_out(why: str) -> str:
    """Which way out a reply that could not be read leaves the reader:
    "reword", "either", or "" when trying again is the way out."""
    return _WAY_OUT.get(why, "")


def unread_reply(why: str) -> str:
    """What the reader is told when the model's reply could not be read:
    what went wrong, that the check did not finish, and the way out."""
    then = {"reword": REWORD, "either": EITHER}.get(way_out(why), "Try again in a moment.")
    return f"The AI model {why}, so this check did not finish. {then}"


def has_words(text) -> bool:
    """A line with at least one letter or digit, in any script. A zero-width
    space, a lone full stop or a lone dash is an empty line."""
    return any(ch.isalnum() for ch in str(text or ""))


def has_lines(result: dict) -> bool:
    """Both lines every finished answer carries: the short answer and what is
    still open, each with at least one word in it (`has_words`)."""
    return all(has_words((result or {}).get(k)) for k in ("tldr", "still_open"))


def _confounded_numbers(result: dict, studies: list[dict]) -> list[int]:
    """The study numbers of the cited reviews that say their link is likely
    explained by lifestyle or other factors, when the takeaway does not."""
    if breakdown.says_confounded(result.get("tldr") or ""):
        return []
    cited = set(result.get("cited_studies") or ())
    return [i + 1 for i, s in enumerate(studies)
            if s["pmid"] in cited and evidence.confounded(s)]


def _settle_confounding(result: dict, studies: list[dict]) -> dict:
    """
    The last word on a takeaway that still presents a link its own main
    review puts down to lifestyle and other factors. It is replaced, not
    added to: "may lower heart risks, but..." still leads with the benefit.
    """
    if not _confounded_numbers(result, studies):
        return result
    _stamp_log.warning("the takeaway left out that the main review puts the link down to "
                       "other factors, so it was replaced: %r", result.get("tldr"))
    return {**result, "tldr": CONFOUNDED_TLDR}


# The one small call behind the rule above. Code screens every takeaway for
# a plain answer the stamp does not match, cheaply and with false alarms
# ("eight glasses is just a rough guide" reads to it as a plain yes); a
# stamp is only ever changed on what this call reads. It runs only when the
# screen fires, about one check in five, so the free tier holds.
DIRECTION_SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string", "enum": ["yes", "no", "untested", "mixed"]}},
    "required": ["answer"],
}


def _direction_prompt(claim: str, tldr: str) -> str:
    return f"""A health claim and the one-sentence answer written about it. Say which
way the answer answers the claim exactly as written.

Claim: "{claim}"
Answer: "{tldr}"

yes: the answer says the claim is true.
no: the answer says the claim is false as written: it does not happen, it is
not needed or not the rule the claim states, it does not do what the claim
promises, it is no better than what the claim compares it with, or it is a
myth.
untested: the answer says nothing has tested or shown the claim, so whether it
is true is unknown.
mixed: the answer says the evidence points both ways, or that the claim holds
only partly, a little, or for some people.

When the claim states a fixed amount, rule or need ("you need", "everyone
should", "every day"), an answer that the amount varies from person to person,
is only a rough guide or rule of thumb, or is not required, is no: the claim
states a requirement and the answer says there is not one.

Return JSON: {{"answer": "yes" | "no" | "untested" | "mixed"}}."""


def classify_direction(claim: str, tldr: str) -> str | None:
    """Which way the takeaway answers the claim, read by the model, or None
    when the call fails. A failed read changes nothing."""
    try:
        raw, stop = _complete_json(_direction_prompt(claim, tldr), DIRECTION_SCHEMA,
                                   max_tokens=2000, temperature=0, limit=DIRECTION_CALL_SECONDS)
    except ProviderError:
        return None
    if stop:
        return None
    try:
        said = json.loads(raw.replace("```json", "").replace("```", "").strip()).get("answer")
    except (json.JSONDecodeError, AttributeError):
        return None
    return said if said in breakdown.STANCES else None


def _stamp_disagrees(result: dict, claim: str, read: dict) -> str | None:
    """
    The plain answer ("yes", "no" or "untested") the takeaway gives when the
    stamp does not match it, or None when they agree. `read` keeps each
    takeaway's reading, so a retry that writes the same sentence costs no
    second call.
    """
    verdict, tldr = result.get("verdict") or "", result.get("tldr") or ""
    if not breakdown.words_stamp(verdict, tldr, claim):
        return None
    if tldr not in read:
        read[tldr] = classify_direction(claim, tldr)
        if read[tldr] is None:
            _stamp_log.warning("could not read which way the takeaway answers the claim, so "
                               "the stamp %r stands: %r", verdict, tldr)
    said = read[tldr]
    if not said or said in breakdown._AGREES.get(verdict, set()):
        return None
    return said


def _faults(result: dict, claim: str, reported: list[str],
            studies: list[dict] = (), said: str | None = None) -> list[str]:
    """Everything this answer says twice or says about something else."""
    bd = result.get("breakdown") or {}
    texts = [result.get("tldr"), result.get("explanation"), result.get("still_open")]
    texts += list(bd.get("evidence") or [])
    texts += [p.get("assessment") for p in (bd.get("parts") or [])]
    texts += [bd.get(k) for k in ("effect_size", "strength", "applies_to",
                                  "not_applies_to", "unknowns")]
    found = breakdown.contradictions(*[t for t in texts if t], reported=reported)
    stray = breakdown.off_claim(result.get("tldr") or "", claim)
    if stray:
        found.append("the takeaway answers for " + ", ".join(stray)
                     + ", which the claim never mentions")
    if said:
        found.append(breakdown.stamp_note(result.get("verdict") or "", result.get("tldr") or "",
                                          said, claim))
    else:
        clash = breakdown.stamp_conflict(result.get("verdict") or "", "",
                                         result.get("explanation") or "", claim)
        if clash:
            found.append(clash)
    ranked = result.get("ranked")
    if ranked:
        found.append(f"Randomized trials ({_refs(ranked['trials'])}) found "
                     f"{'it works' if ranked['verdict'] == 'true' else 'it does not work'}, and "
                     f"only weaker {ranked['kinds']} ({_refs(ranked['weaker'])}) point the other "
                     f"way. Trials outrank them, so the verdict must be "
                     f"\"{ranked['verdict']}\", not a tie, and the answer must say the weaker "
                     f"studies disagree and count for less")
    guarded = result.get("guarded")
    if guarded:
        doing = ("calls it safe" if guarded["subject"] == "that it is safe"
                 else f"steers people {guarded['subject']}")
        found.append(f"This answer {doing} without a randomized trial or a major review "
                     f"that says so. Follow the strongest evidence"
                     + (f" ({_refs(guarded['follows'])})" if guarded["follows"] else "")
                     + " and state the risk plainly")
    for n in _confounded_numbers(result, list(studies)):
        found.append(f"Study {n}, a review the answer relies on, says the link it found is "
                     f"likely explained by lifestyle or other factors rather than by the "
                     f"thing itself, and the takeaway does not say so. The takeaway must say "
                     f"that plainly, and must not present the benefit as real")
        break
    return found


# The takeaways code writes itself, when a gate below changes the stamp.
LOW_CERTAINTY_TLDR = ("The studies found point towards yes, but the certainty of "
                      "that evidence is low.")
UNTESTED_TLDR = "The studies found don't actually test this claim, so it's unproven either way."
# The takeaway when the search found no study at all: a fresh check writes it
# (weigh_evidence), and so does a saved answer that lists none (app._nothing_relied).
NO_STUDIES_TLDR = "No published studies on this yet. Unproven, not disproven."
NO_REASON_LEFT = "There isn't enough evidence in the studies found to rate this claim."
CONFOUNDED_TLDR = ("The main review says lifestyle and other factors likely explain much of "
                   "the link these studies found.")

_stamp_log = logging.getLogger("evident.stamp")


def _settle_ruling(result: dict, claim: str) -> dict:
    """
    The last word on an explanation that rules on the claim outright ("the
    claim is false") against a stamp its takeaway agrees with. By now the
    takeaway and the stamp are one answer, so the ruling sentence is the odd
    one out, and it goes rather than the answer changing under it.
    """
    verdict = result.get("verdict") or ""
    exp = result.get("explanation") or ""
    if not breakdown.stamp_conflict(verdict, "", exp, claim):
        return result
    kept = [t for t in breakdown.sentences(exp)
            if not breakdown.stamp_conflict(verdict, "", t, claim)]
    _stamp_log.warning("dropped an explanation sentence that ruled against the stamp %r",
                       verdict)
    return {**result, "explanation": " ".join(kept).strip()}


def _redo_note(faults: list[str]) -> str:
    """The one thing added to the prompt on the retry: what went wrong."""
    return ("\n\nA first attempt at this answer was rejected, because "
            + "; and ".join(faults)
            + ". Write the whole answer again with that fixed, keeping every "
              "rule above. Decide which of the two readings the abstracts "
              "actually support and say only that one.")


def _denial_note(claim: str) -> str:
    """
    A claim typed as a "no" ("smoking does not cause lung cancer") gets one
    more paragraph, written about it alone. Given to every claim, its
    example primed plain claims the other way round ("vaccines cause
    autism" came back "true" over "vaccines do not cause autism"), so every
    other claim is sent the prompt exactly as it was.
    """
    if not breakdown.claim_denies(claim):
        return ""
    return """

This claim itself says no: it says something does not happen. Answer it
exactly as it is written. If the studies show it does not happen, the
claim is right: the takeaway agrees with it and the verdict is "true".
If they show it does happen, the verdict is "false"."""


def _narrower_example(claim: str) -> str:
    """
    The example under "complicated". For most claims it is the one it has
    always been. For a claim that promises the whole thing (a cure), that
    example says the opposite of the rule in `_absolute_note`, so the claim
    gets a version that points there instead.
    """
    if breakdown.absolute_claim(claim):
        return (" in who or what it covers (a smaller effect than a claim\n"
                "promises is a different case, set out below)")
    return (' (for example, "slightly lowers blood sugar" is not "cures\n'
            'diabetes")')


def _absolute_note(claim: str) -> str:
    """
    A claim that promises the whole thing ("apple cider vinegar cures
    diabetes") is tested as written: studies showing a real but partial
    effect answer it with a no. This is the one place the prompt asks for
    a plainer verdict than "complicated", and only for these claims; every
    other claim is sent the prompt exactly as before, the same way the
    note for a claim that says "not" is kept to those claims.
    """
    word = breakdown.absolute_claim(claim)
    if not word:
        return ""
    return f"""

This claim promises the whole thing: it says "{word}". Test it exactly
as written. If studies in people tested it and found a real but partial
effect (a little lower, somewhat milder, fewer cases but not none), they
contradict the claim as written, because they looked for the effect and
found less than it promises: the verdict is "false". The takeaway then
says what it does do, and then that it does not do what the claim says,
for example "Zinc may shorten a cold by a day or so, but it does not
cure it." If studies show the whole effect the claim names (a cure, a
remission, complete prevention) in some people and not in others, the
verdict is "complicated". If nothing here tests it in people, it is
"insufficient", as always."""


def _confounded_note(studies: list[dict]) -> str:
    """
    A review in this set that says its own link is likely explained by
    lifestyle or other factors gets one more paragraph, naming it. Every
    other set of studies is sent the prompt exactly as before.
    """
    numbers = [str(i + 1) for i, s in enumerate(studies) if evidence.confounded(s)]
    if not numbers:
        return ""
    which = f"Study {numbers[0]}" if len(numbers) == 1 else "Studies " + ", ".join(numbers)
    return f"""

{which} says the link it found is likely explained by lifestyle or other
factors (confounding) rather than by the thing itself. If you rely on it,
the takeaway must say that plainly, and must not present the benefit as
real: not "it may lower the risk", but that the people who do it differ
in other ways that likely explain the link."""


def weigh_prompt(claim: str, studies_block: str, subgroup_block: str = "") -> str:
    """
    The one prompt behind every verdict. A function rather than an f-string
    inside weigh_evidence so scripts/token_delta.py can price it without
    spending a call to see it.
    """
    return f"""A student is checking this health claim: "{claim}"

Here are the top matching studies from PubMed:

{studies_block}
{subgroup_block}

Weigh these studies by quality before forming a verdict. A large
randomized controlled trial or meta-analysis should count for much
more than a small preliminary study, an animal study, or a single
case report. Note if the evidence is mixed, weak, or preliminary
rather than settled.

There are four verdicts, and two of them are honest ways of not
saying yes or no.

"complicated" is a legitimate, correct verdict. Use it when human
studies do test the claim and what they show is mixed, weak,
preliminary, low certainty, true only for one group, or narrower than
the claim{_narrower_example(claim)}.

"insufficient" means not enough evidence: nothing here actually tests
the claim. Use it when the only papers are case reports about single
patients, animal or lab studies, mechanism papers, indirect evidence
alone, or studies about something else. A claim that simply hasn't been
studied is "insufficient", not "false" and not "complicated". A case
report of someone harmed is a reason for caution, never evidence that
the thing does not work. Its takeaway says plainly that it hasn't been
tested: "No study has tested whether detox teas remove toxins; the only
reports are of people made ill by them."

For a claim that one thing causes or changes another, a controlled
trial that gave people the thing and measured the claim's outcome
outranks an observational link, because people who differ in one habit
differ in many others. When controlled trials of the claim find no
effect and only observational studies find a link, the trials answer
it: the verdict is "false", and the answer says the link was seen only
in observational data.

Use "false" only when the cited studies actively contradict the
claim. Absence of evidence is not evidence of absence. A comparison is contradicted
when the studies tested it and found no difference: "X is better
than Y" is false when trials of X against Y found they work about
the same.

The verdict and the takeaway are one answer said twice, and they must
agree. If your takeaway would tell a friend a plain "no" ("sugar does
not make children hyperactive", "it works no better than ordinary
dieting"), the verdict is "false". If it says a plain "yes", the verdict
is "true". "complicated" is for an answer that really is "partly" or "it
depends", and its takeaway holds both sides. Never stamp "complicated"
over a takeaway that says plainly yes or plainly no.{_denial_note(claim)}{_absolute_note(claim)}

PubMed's search can return studies that only superficially match the
words in the claim. A study is evidence for this claim only when it
matches both halves of it: it tests the claim's own subject (not a
neighbour, a different drug given to the same people, or the same
substance used another way) and it measures the claim's own outcome
(or, when marked INDIRECT, its stand-in). A drug-dose trial in smokers
with lung cancer is not evidence that smoking causes lung cancer; a
trial of exercise as a treatment for people who already have diabetes is
not evidence that exercise prevents diabetes; a review of fasting and
sports performance is not evidence about fasting and weight loss. The
other way round is a match: a review showing a vaccine prevents measles
at all does measure a claim that it reduces severe measles, because an
illness that never starts cannot become severe. Judge every study on both in "relevance", and cite only
the ones that match both. Studies marked OFF TOPIC are never cited. If
none of these studies are actually about the claim, say so plainly,
give the verdict "insufficient", and cite no studies.

Judge one more thing about every study in "relevance": "in_people" is
true only when the paper reports or pools something measured in people
(a trial, an observational study, or a review of those). It is false for
animal studies, farm animals included, and lab studies; for opinion
pieces, commentaries, editorials and letters; for product or buying
guides; and for essays that argue a view without reporting data. A study
marked BACKGROUND ONLY is one of those already. Such a paper is
background: it can be mentioned as such, and it never counts as evidence
for or against the claim.

And "finding": which way the study's own result points on this claim.
"for" when it found what the claim says happens; "against" when it found
no effect or the opposite; "mixed" when it found both; "unclear" when it
reports no result on this claim. Judge the study's result, not your
verdict.

Not every study is an equal test. A randomized trial, or a review that
pools randomized trials, is the fair test of whether one thing causes
another. Observational studies, surveys, reviews of those, and animal or
lab studies are weaker. When the randomized evidence points one way and
the weaker studies point the other, the verdict follows the trials:
"true" or "false", never "complicated" for that reason. Say in the
explanation that the weaker studies disagree, and why they count for
less. That is not a tie.

Some studies above are marked NARROW POPULATION. They were run in one
particular group, and they are strong evidence about that group only.
Never answer a general claim from narrow-population studies alone: if
those are all you have, the verdict is "complicated" and the answer
says who the evidence covers. Whenever you lean on one, name its group
in the sentence that cites it, so "it cuts infections (Study 7)" reads
"in people with prediabetes it cut infections (Study 7)". A claim that
names a group, or is about something that happens to one group (measles
vaccines and children, menopause and women), is not a general claim:
studies marked as the group this claim is about answer it as asked.

Answer the claim that was typed. Its subject and its outcome are both
fixed by the words in it, and the answer has to be about those two
things. A search for one of them drags in neighbours: a claim about
screen light returns trials of blue-light filtering glasses, a claim
about a supplement returns trials of a lotion. A product that filters
or blocks the thing in the claim is evidence about that product, not
about the thing. If that is all the evidence there is, the verdict is
"insufficient" and the answer says the claim's own question was not
tested. Never answer the neighbouring question as though it were this
one, and leave out details that belong only to it.

"true" needs evidence that can carry it. Studies marked LIMITED (small,
pilot or feasibility, funded by the maker) or LOW CERTAINTY can make an
answer lean, never settle it: if they are all you have, the verdict is
"complicated" and the answer says the certainty is low. A study marked NO
UNTREATED COMPARISON GROUP is not randomised evidence that the treatment
works, whatever its design is called; say what it compared ("two ways of
using the desk"), never "a randomised trial found desks help".

Some studies above are marked INDIRECT. They measured a stand-in rather
than the outcome in the claim: a hormone instead of hair, a blood marker
instead of an illness. Say so in the sentence that cites one, call it
indirect evidence, and say what it does and does not show, as in "it
raised the hormone linked to hair loss (Study 4), which is a reason to
look and not a finding that anyone lost hair". Indirect evidence alone
never supports "true" or "false"; if it is all there is, the verdict is
"insufficient".

If a SUBGROUP FINDINGS block appears above, those sentences are the
answer to the condition the claim carries ("only if you are low",
"in children", "if you have diabetes"). Report what they found,
including when two of them disagree, which is itself the finding. Never
write that the condition was not tested when a sentence there reports on
it. If no such block appears, the abstracts are silent on the condition
and saying so is correct.

Write for someone scanning a phone. Answer first, details after.
Plain words, no throat-clearing ("It's important to note", "Overall").
No dashes as punctuation; use commas and full stops. When an abstract
gives a number that matters (how many people, how large the effect,
how long it was measured), use the number instead of an adjective, and
write it in digits: "60 adults", not "sixty adults".

{breakdown.PROMPT}

Respond with JSON in this exact shape:
{{
  "verdict": "true" | "false" | "complicated" | "insufficient",
  "tldr": "one plain sentence, under 120 characters, that someone could text back to whoever posted the claim. No study numbers. Say it the way you would say it out loud to a friend: a real sentence with a real verb, not a headline and not a research summary. 'Vitamin D links to colds and flu' is wrong, it is not how anyone speaks; 'Vitamin D probably will not stop you catching a cold, unless you are low on it' is right. Do not start with a noun phrase and the word 'links'. If the verdict is complicated, the sentence must hold both sides, e.g. 'X does Y a little, but nothing shows it does Z', never a flat yes or no. If it is insufficient, the sentence says nothing has tested it, and never says it does not work. Its subject is the claim's own subject: start with the thing the claim is about, not with the product the trials happened to test. 'Nothing here tests whether screen light harms eyes, only whether filtering glasses help' is right; 'Blue light glasses do not help your eyes' answers a question nobody asked",
  "explanation": "2-3 sentences, under 90 words, naming which specific study numbers mattered most and why, with the concrete numbers from their abstracts where they exist",
  "still_open": "one sentence, under 30 words: the biggest gap in these studies (what they don't test, who they leave out, how short they ran), or if the question is settled, what kind of new finding would reopen it. No study numbers",
  "cited_study_numbers": [1, 2],
  "relevance": [{{"study": 1, "subject": true, "outcome": true, "in_people": true, "finding": "for"}}, {{"study": 2, "subject": true, "outcome": false, "in_people": true, "finding": "unclear"}}],
{breakdown.PROMPT_SHAPE}
}}"""


def _read_verdict(raw, stop_note, studies: list[dict], claim: str = "",
                  follow: str | None = None, subject: str = "", outcome: str = "",
                  surrogate: str = "") -> dict:
    """
    Everything after the call: parse, map citations, gate every string.

    `follow` is the stamp the takeaway commits to, when weigh_evidence found
    the two still apart. It replaces the model's stamp before any gate runs,
    so the gates judge it like any other. `subject` is the query's first
    OR-group, for the relevance gate; `outcome` its second, for the
    certainty a review gives that outcome.
    """
    # A reply that could not be read at all is marked "unread", with what
    # went wrong; weigh_evidence turns it into the app's failure response.
    if stop_note:
        return dict(_fallback(
            f"The evidence-weighing step {stop_note}. "
            "Raw studies are still available below for manual review."
        ), unread=stop_note)

    # The schema constraint should make this unnecessary, but models have
    # historically wrapped JSON in ```json fences despite instructions.
    raw = raw.replace("```json", "").replace("```", "").strip()

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        parsed = None

    if not isinstance(parsed, dict):
        return dict(_fallback(
            "The evidence-weighing step returned an unexpected format. "
            "Raw studies are still available below for manual review."
        ), unread=UNREADABLE)

    # The guidance lead is code's alone. A reply that writes it is read as
    # any other, before any gate or rule reads the takeaway.
    parsed["tldr"] = without_lead(parsed.get("tldr") or "")

    verdict = str(parsed.get("verdict", "")).strip().lower()
    if verdict not in VALID_VERDICTS:
        verdict = "complicated"

    # Map study numbers back to the PMIDs the model was actually shown.
    # This is how "cite what you used, not what you searched for" is
    # enforced. Coerce defensively: the schema says integers, but the
    # fallback path above means we can't assume it.
    cited_pmids = []
    raw_numbers = parsed.get("cited_study_numbers") or []
    if isinstance(raw_numbers, list):
        for n in raw_numbers:
            try:
                n = int(n)
            except (TypeError, ValueError):
                continue
            if 0 < n <= len(studies):
                pmid = studies[n - 1]["pmid"]
                if pmid not in cited_pmids:
                    cited_pmids.append(pmid)

    # The relevance gate. A study the code knows cannot bear on this claim,
    # or that the model itself judged to miss its subject or its outcome, is
    # not used, whatever the model put in its cited list, and no sentence
    # that leans on it alone reaches the reader.
    off = _relevance(parsed, studies, claim, subject, outcome, surrogate)
    off_numbers = {i + 1 for i, s in enumerate(studies) if s["pmid"] in off}
    # The studies code itself set aside as measuring another outcome, against
    # the model's reading. Setting one aside removes its citation and nothing
    # else: wherever code below decides whether the studies agree, how sure
    # the evidence is or which sentence leads, it still counts as a study that
    # was read and may disagree, so the answer never grows surer for it.
    aside = set_aside(studies, off, outcome, surrogate, subject)
    aside_cited = [p for p in cited_pmids if p in aside]
    cited_pmids = [p for p in cited_pmids if p not in off]

    # Animal and lab studies are background for a claim about people. They
    # can say why a thing might work, never whether it does in people, so
    # they are never counted as used, whatever the model put in its list.
    # So are opinion pieces, commentaries and buying guides, for any claim:
    # nothing in them was measured. Code finds the ones it can on sight; the
    # model's in_people reading finds the rest. What the model leaned on is
    # kept a moment longer, because an answer resting on nothing else is
    # "not tested in people", which says more than "nothing cited".
    reasons = {**_not_tested(parsed, studies, claim),
               **evidence.background_reasons(studies, claim)}
    aside_reasons = {p: why for p, why in reasons.items() if p in aside}
    reasons = {p: why for p, why in reasons.items() if p not in off}
    background = [s["pmid"] for s in studies if s["pmid"] in reasons]
    leaned_on = cited_pmids
    cited_pmids = [p for p in cited_pmids if p not in background]
    background_numbers = {i + 1 for i, s in enumerate(studies) if s["pmid"] in background}

    explanation = breakdown.drop_citing(breakdown.tell_straight(breakdown.plain(breakdown.soften(
        tidy_prose(str(parsed.get("explanation") or ""), EXPLANATION_MAX))), studies),
        off_numbers, len(studies))
    still_open = tidy_prose(str(parsed.get("still_open") or ""), STILL_OPEN_MAX)

    # The deeper layer, gated. Everything it could not tie back to these
    # abstracts has already been dropped by the time this returns.
    deeper = breakdown.ground(parsed, studies, tidy_prose, claim, skip=off_numbers,
                              outcome=outcome, surrogate=surrogate)

    # The takeaway is held to the same rule as the breakdown: words that
    # claim more than this evidence can carry are rewritten weaker.
    tldr = breakdown.natural(
        breakdown.plain(breakdown.soften(
            tidy_prose(str(parsed.get("tldr") or ""), TLDR_MAX))))
    # And to the size of it. "Reduces colds and flu" is the wrong sentence
    # for an odds ratio of 0.88, whatever else is right about it. The label
    # is measured from the prose the breakdown is actually printing, so the
    # two layers cannot disagree about how big the effect was.
    sized = (deeper or {}).get("effect") or {}
    # "No clear effect" is never the answer when a randomized trial used
    # here found the effect and calls it significant: the size is left
    # unsaid rather than said wrong.
    if sized.get("null") and _significant_trial(parsed, studies, cited_pmids + aside):
        deeper["effect"] = sized = {}
    if sized.get("label"):
        tldr = _cap(breakdown.match_effect(tldr, sized["label"]), TLDR_MAX)
    if follow:
        verdict = follow

    # Randomized trials outrank weaker studies. When the trials point one
    # way and observational studies, surveys or animal work the other, the
    # verdict follows the trials and the answer says the rest disagree: a
    # trial that says yes against a survey that says no is not a tie.
    ranked = _trials_outweigh(parsed, studies, off, reasons, aside)
    # It settles a tie, and it may turn a yes into a no when trials found
    # nothing. It never turns the model's no into a yes: a "for" finding is
    # about what a trial measured (blood sugar), and a no that reads the
    # claim's own words ("cures diabetes") is the answer the claim needs.
    if ranked and verdict == "false" and ranked["verdict"] == "true":
        ranked = None
    # On a claim about pregnancy, nursing or a child's safety it never lifts
    # the model's tie to a yes either: it may keep a stamp or move it toward
    # no. A trial that says yes there is rarely a test of the claim in that
    # group, and a wrong yes is the answer that can hurt. With no lift there
    # is nothing for the trials sentence to explain, so it goes too.
    if ranked and ranked["verdict"] == "true" and verdict != "true" and vulnerable_group(claim):
        ranked = None
    ranked = _flagged_cannot_win(ranked, verdict)
    forced_rank = None
    # Set when a takeaway below is code's own, written for the stamp it set:
    # a later downgrade replaces it rather than leaving it to argue.
    templated = False
    if ranked and verdict != "insufficient":
        if verdict != ranked["verdict"]:
            forced_rank = ranked
            verdict = ranked["verdict"]
            for n in ranked["trials"]:
                pmid = studies[n - 1]["pmid"]
                if pmid not in cited_pmids:
                    cited_pmids.append(pmid)
                if pmid not in leaned_on:
                    leaned_on.append(pmid)
            tldr = RANKED_TLDR[verdict]
            templated = True
        if forced_rank or not _says_weaker(explanation, ranked):
            explanation = (explanation.rstrip() + " " + _ranked_sentence(ranked)).strip()

    # The harm guard. An answer that would steer someone away from
    # sunscreen, vaccination, pasteurization or a prescribed medicine, or
    # call something safe, has to rest on a randomized trial or a major
    # review that says so. Otherwise it follows the strongest evidence and
    # states the risk plainly.
    guarded = _harm_guard(claim, verdict, parsed, studies, off, reasons, cited_pmids, aside, aside_reasons,
                          aside_cited)
    if guarded:
        for n in guarded["follows"]:
            pmid = studies[n - 1]["pmid"]
            if pmid not in cited_pmids:
                cited_pmids.append(pmid)
            if pmid not in leaned_on:
                leaned_on.append(pmid)
        if guarded["verdict"] != verdict:
            verdict = guarded["verdict"]
            tldr = (_UNSAFE_UNPROVEN if guarded["risk"] == _UNSAFE_UNPROVEN
                    and verdict == "complicated"
                    else _cap(_GUARD_TLDR[verdict].format(risk=guarded["risk"]), TLDR_MAX))
            templated = True
        else:
            guarded = {**guarded, "kept": True}
        explanation = (explanation.rstrip() + " " + _guard_sentence(guarded)).strip()

    # A true/false verdict with nothing cited is a verdict with no
    # evidence behind it. Absence of studies is never "false" (or
    # "true") here; it's "not well studied". This is the backstop for
    # rule #1 (never claim more certainty than the evidence supports)
    # if the model ignores the prompt.
    forced = False
    if verdict != "insufficient" and not leaned_on:
        verdict = "insufficient"
        forced = True
        explanation = (explanation.rstrip() + " None of the studies found directly "
                       "test this claim, so there isn't enough evidence to rate it.").strip()
        # A verdict with nothing behind it cannot have a breakdown of what
        # the evidence shows. The deeper layer goes with the verdict.
        deeper = None

    # The same backstop, one step along: every study behind this verdict was
    # run in one narrow group. That is a real answer about those people and
    # no answer at all about the reader, who did not say they were any of
    # them. Downgrade rather than drop, and say whose evidence it is.
    narrow = evidence.narrow_populations(studies, cited_pmids)
    forced_narrow = ""
    # Next: everything cited is a single case, an animal or a dish. That is
    # not a test of the claim in people, whatever the model stamped on it,
    # and a report of one person harmed never makes "does not work".
    thin = ""
    if not forced and verdict != "insufficient":
        thin = evidence.untested_in_people(studies, leaned_on, reasons)
        if thin:
            was = verdict
            verdict = "insufficient"
            explanation = (explanation.rstrip() + f" Nothing here tests this claim in "
                           f"people, only {thin}, so there isn't enough evidence to "
                           f"rate it.").strip()
            if was == "false" and "single patients" in thin:
                explanation += (" A report of someone harmed is a reason for caution, "
                                "not evidence that it does not work.")
    elif verdict == "insufficient" and leaned_on:
        thin = evidence.untested_in_people(studies, leaned_on, reasons)
    # The backstop again, now that background studies are out: a verdict
    # still standing on nothing used becomes "not enough evidence".
    if verdict != "insufficient" and not cited_pmids:
        verdict = "insufficient"
        forced = True
        explanation = (explanation.rstrip() + " None of the studies found directly "
                       "test this claim, so there isn't enough evidence to rate it.").strip()
        deeper = None

    if (not forced and verdict in ("true", "false")
            and any(evidence.narrow_only(studies, c, claim) for c in _with_aside(cited_pmids, aside))):
        verdict = "complicated"
        forced_narrow = ", ".join(narrow)
        explanation = (explanation.rstrip() + f" Every study behind this was run in "
                       f"one group ({forced_narrow}), so it answers the claim for "
                       f"them and not for people in general.").strip()

    # And one more: the evidence behind a "true" has to be able to carry it.
    # A review that grades its own certainty low, or a stack of small and
    # pilot trials, makes an answer lean; it does not make it likely true.
    forced_low = ""
    if not forced and verdict == "true":
        forced_low = next((cap for c in _with_aside(cited_pmids, aside) if (cap := evidence.certainty_cap(
            studies, c, bool(breakdown._COMPARATIVE_CLAIM.search(claim)), outcome))), "")
        if forced_low:
            verdict = "complicated"
            explanation = (explanation.rstrip() + f" The certainty of this evidence is "
                           f"low, because {forced_low}, so it can't be rated likely "
                           f"true.").strip()

    # A claim that promises the whole thing ("cures diabetes") is tested as
    # written. When the model's own takeaway says the whole thing does not
    # happen ("it lowers blood sugar a bit, but it does not cure it") and it
    # stamped "complicated" anyway, the stamp follows the words. The one
    # place code raises a verdict, and only this far: from "complicated" to
    # "false", only on human evidence that was used, never past a downgrade
    # made above, and never for a group the evidence does not cover.
    absolute = breakdown.absolute_claim(claim)
    if (absolute and verdict == "complicated" and cited_pmids
            and not (forced or thin or forced_narrow or forced_low)
            and breakdown.denies_absolute(tldr, claim)
            and not any(evidence.narrow_only(studies, c, claim, spoken=False)
                        for c in _with_aside(cited_pmids, aside))):
        verdict = "false"
        explanation = (explanation.rstrip() + f' The claim says "{absolute}", and these '
                       f"studies found a smaller effect than that, so as written it is "
                       f"likely false.").strip()
    # A downgrade made here, in code, leaves the model's takeaway answering
    # the question the stamp no longer answers. The takeaway follows the
    # stamp, so the two never disagree on the reader's screen.
    if forced_narrow and (templated or breakdown.stamp_conflict(verdict, tldr, "", claim)):
        tldr = _cap(f"The studies found were all in {forced_narrow}, so they answer "
                    f"this for them and not for people in general.", TLDR_MAX)
    if forced_low:
        leaned = f"{tldr.rstrip().rstrip('.')}, but the certainty of that evidence is low."
        tldr = (leaned if len(leaned) <= TLDR_MAX and tldr and not templated
                and not breakdown.stamp_conflict(verdict, leaned, "", claim)
                else LOW_CERTAINTY_TLDR)
    if thin and (templated or breakdown.stamp_conflict(verdict, tldr, "", claim)):
        tldr = _cap(f"Nothing has tested this in people yet. The only papers are {thin}.",
                    TLDR_MAX)
    if forced:
        tldr = UNTESTED_TLDR
        if not still_open:
            still_open = "Whether any study has tested this claim directly."
    if not tldr:
        # First sentence of the explanation is a serviceable one-liner.
        tldr = _cap(breakdown.first_sentence(explanation).strip(), TLDR_MAX)

    # Who the evidence was actually collected in, read off the records
    # rather than taken from the prose. The breakdown prints it under
    # "Who this applies to", where a reader is asking exactly this.
    if deeper is not None:
        deeper["populations"] = narrow
        # The paragraph on why the verdict is what it is credits only the
        # studies it rested on. A verdict with nothing relied on (not enough
        # evidence) keeps its text: there it names what was read and why none
        # of it counted.
        if cited_pmids and deeper.get("strength"):
            relied = {i + 1 for i, s in enumerate(studies) if s["pmid"] in cited_pmids}
            deeper["strength"] = breakdown.relied_only(deeper["strength"], relied, len(studies))
        # "What the research says" on the result screen: three to five
        # sentences picked from prose that has already passed the gate, so
        # the block costs no extra call and cannot outrun the evidence.
        deeper["says"] = breakdown.says(explanation, deeper, studies,
                                        skip=background_numbers)
        # "Rests on N studies" counts what the verdict stands on, so an
        # animal or lab study a part mentions is not one of them.
        deeper["rests_on"] = len([p for p in breakdown.cited_pmids(deeper, studies)
                                  if p not in background])

    # Last, and only now that every gate above has checked each figure
    # against the abstract that printed it: figures are rounded for reading
    # and a measured change gets its unit back (breakdown.for_reading).
    # A figure no abstract gave a unit for is left out, and a field that was
    # nothing but that figure says so rather than going blank.
    readable = lambda text: breakdown.for_reading(text, studies)
    left_out = breakdown.UNITLESS_LEFT_OUT
    tldr, explanation, still_open = readable(tldr), readable(explanation), readable(still_open)
    if not explanation:
        # A reason that is only about a missing unit is no reason at all.
        # With none of the model's own words left, the page says what the
        # stamp means, or repeats the short answer.
        explanation = (NO_REASON_LEFT if verdict == "insufficient" else tldr) or left_out
    if not tldr:
        tldr = _cap(breakdown.first_sentence(explanation).strip(), TLDR_MAX)
    if deeper is not None:
        for key in ("effect_size", "strength", "applies_to", "not_applies_to", "unknowns"):
            if deeper.get(key):
                deeper[key] = readable(deeper[key]) or (left_out if key == "effect_size" else "")
        deeper["evidence"] = [x for x in (readable(t) for t in deeper.get("evidence") or []) if x]
        deeper["says"] = [x for x in (readable(t) for t in deeper.get("says") or []) if x]
        for part in deeper.get("parts") or []:
            part["assessment"] = readable(part.get("assessment")) or left_out
        deeper = breakdown.settle_effect(deeper)

    return {
        "verdict": verdict,
        "tldr": tldr,
        "explanation": explanation,
        "still_open": still_open,
        "cited_studies": cited_pmids,
        "breakdown": deeper,
        # Set when code had to turn the stamp to follow the trials, so the
        # retry can ask for an answer that does it in its own words.
        "ranked": forced_rank,
        "guarded": guarded if guarded and not guarded.get("kept") else None,
        "off_topic": off,
        "background": reasons,
    }


OFF_SUBJECT = "tests something other than what this claim is about"
OFF_OUTCOME = "measures a different outcome from the one this claim names"


def set_aside(studies: list[dict], off: dict, outcome: str, surrogate: str = "",
              subject: str = "") -> list[str]:
    """The PMIDs code itself ruled off outcome (evidence.measured_outcome),
    as opposed to the ones the model judged so. Those still count as read."""
    return [s["pmid"] for s in studies if off.get(s["pmid"]) == OFF_OUTCOME
            and evidence.measured_outcome(s, outcome, surrogate, subject) is False]


def _with_aside(cited: list[str], aside: list[str]) -> list[list[str]]:
    """The studies used, and the same with the ones code set aside put back:
    a cap or a downgrade that either reading earns applies, so setting a
    study aside never lifts one."""
    back = [p for p in aside if p not in cited]
    return [list(cited), list(cited) + back] if back else [list(cited)]


def _relevance(parsed: dict, studies: list[dict], claim: str, subject: str = "",
               outcome: str = "", surrogate: str = "") -> dict:
    """
    {pmid: why} for every study that is not evidence for this claim: the
    ones code can rule out on sight, then the ones the model judged to miss
    the claim's subject or its outcome. A missing or malformed judgement
    rules nothing out; the gate only ever removes on a clear "no".

    `subject` is the query's first OR-group. A record that never names it,
    in any of its words, is not a test of the thing the claim is about,
    whatever the model judged: the model read a trial of one seed extract
    as a test of seed cycling.

    `outcome` is its second OR-group and `surrogate` the stand-in the query
    step named. A structured abstract whose title and sections past the
    background never name the outcome, its kin or the stand-in did not
    measure it, whatever the model judged: the model read a hair trial
    whose background mentions strength as a test of strength.
    """
    off = {}
    for s in studies:
        why = evidence.off_topic(s, claim)
        if why:
            off[s["pmid"]] = why
        elif subject and not evidence.names_subject(s, subject):
            off[s["pmid"]] = OFF_SUBJECT
        elif evidence.measured_outcome(s, outcome, surrogate, subject) is False:
            off[s["pmid"]] = OFF_OUTCOME
    for item in parsed.get("relevance") or []:
        if not isinstance(item, dict):
            continue
        try:
            n = int(item.get("study"))
        except (TypeError, ValueError):
            continue
        if not 0 < n <= len(studies) or studies[n - 1]["pmid"] in off:
            continue
        if item.get("subject") is False:
            off[studies[n - 1]["pmid"]] = OFF_SUBJECT
        elif item.get("outcome") is False:
            off[studies[n - 1]["pmid"]] = OFF_OUTCOME
    return off


# The takeaway code writes when it turns the stamp to follow the trials.
RANKED_TLDR = {
    "true": "Randomized trials say yes. Some weaker studies disagree, but trials are the fairer test.",
    "false": "Randomized trials say no. Some weaker studies disagree, but trials are the fairer test.",
}
_WEAKER_SAID = re.compile(
    r"\b(?:observational|cohort|case[- ]control|cross[- ]sectional|survey|animal|"
    r"weaker|association|associated|linked)\w*", re.IGNORECASE)


def _refs(numbers: list[int]) -> str:
    """Study numbers as the prose writes them: "Study 3", "Studies 1 and 4"."""
    ns = [str(n) for n in numbers]
    if len(ns) == 1:
        return f"Study {ns[0]}"
    return f"Studies {', '.join(ns[:-1])} and {ns[-1]}"


def _and(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def _findings(parsed: dict, studies: list[dict]) -> dict:
    """{study number: "for" | "against" | "mixed" | "unclear"} from the
    model's relevance reading, for the studies it gave one."""
    found = {}
    for item in parsed.get("relevance") or []:
        if not isinstance(item, dict) or item.get("finding") not in (
                "for", "against", "mixed", "unclear"):
            continue
        try:
            n = int(item.get("study"))
        except (TypeError, ValueError):
            continue
        if 0 < n <= len(studies):
            found[n] = item["finding"]
    return found


def _trials_outweigh(parsed: dict, studies: list[dict], off: dict, reasons: dict,
                     aside: list[str] = ()) -> dict | None:
    """
    When the randomized evidence used points one way and weaker studies
    the other: {"verdict", "trials", "weaker", "kinds"}, else None. The
    direction of each study is the model's "finding"; its design is read
    off the record (evidence.design_rank). The trials have to agree with
    each other, and at least one has to be able to bear it: a review of
    trials, or a randomized trial that is not small, a pilot, uncontrolled
    or paid for by the maker. One small pilot does not outrank a field.
    A study code set aside (`aside`) is no trial here, but one whose finding
    points another way is still a disagreement, and a disagreement means
    the trials settle nothing.
    """
    found = {n: f for n, f in _findings(parsed, studies).items() if f in ("for", "against")}
    trials, weaker = [], []
    for n, finding in sorted(found.items()):
        s = studies[n - 1]
        if s["pmid"] in off:
            continue
        why = reasons.get(s["pmid"])
        rank = evidence.design_rank(s)
        if rank == "trial" and not why:
            trials.append((n, finding))
        elif rank == "weaker" and why in (None, evidence.BG_LAB):
            weaker.append((n, finding))
    directions = {f for _, f in trials}
    if len(directions) != 1:
        return None
    direction = directions.pop()
    if any(f != direction for n, f in _findings(parsed, studies).items()
           if studies[n - 1]["pmid"] in aside and f in ("for", "against", "mixed")):
        return None
    against = [n for n, f in weaker if f != direction]
    if not against or not any(evidence.is_review(studies[n - 1])
                              or not evidence.trial_caveats(studies[n - 1])
                              for n, _ in trials):
        return None
    kinds = list(dict.fromkeys(evidence.weaker_kind(studies[n - 1]) for n in against))
    return {"verdict": "true" if direction == "for" else "false",
            "trials": [n for n, _ in trials], "weaker": against, "kinds": _and(kinds),
            # A review on the winning side that cites a retracted paper
            # (evidence.demoted): the caller lets it decide nothing that
            # raises confidence (_flagged_cannot_win).
            "flagged": any(evidence.demoted(studies[n - 1]) for n, _ in trials)}


def _flagged_cannot_win(ranked: dict | None, verdict: str) -> dict | None:
    """The override, or None when a review flagged as citing a retracted
    paper is on the side that would win. A flagged review that disagrees is
    already a trial-level voice against (design_rank ignores the flag). The
    one exception keeps the flag from raising confidence: when the model
    said "true" and the trials point against, the flagged review's doubt
    keeps the power it had, and the override acts exactly as before."""
    if not ranked or not ranked.get("flagged"):
        return ranked
    if verdict == "true" and ranked["verdict"] == "false":
        return ranked
    return None


def _says_weaker(explanation: str, ranked: dict) -> bool:
    """Whether the explanation already says the weaker studies disagree."""
    return bool(_WEAKER_SAID.search(explanation or ""))


def _ranked_sentence(ranked: dict) -> str:
    found = "it does" if ranked["verdict"] == "true" else "it does not"
    return (f"Randomized trials ({_refs(ranked['trials'])}) found {found}, and they are the "
            f"fairer test. The {ranked['kinds']} that point the other way "
            f"({_refs(ranked['weaker'])}) count for less, so the verdict follows the trials.")


# The two sentences _ranked_sentence writes, found again in a saved
# explanation, with the way the trials pointed ("does" or "does not").
_RANKED_SAID = re.compile(
    r"\s*Randomized trials \([^()]*\) found it (does not|does), and they are the fairer test\."
    r"(?:\s*The [^.]*? that point the other way \([^()]*\) count for less, so the verdict follows the trials\.)?")


def unranked(explanation: str, stamp: str) -> str:
    """`explanation` without code's own "the verdict follows the trials"
    sentences when the trials pointed the other way from `stamp`: under a
    stamp set later by a rule that outranks them, they would argue with it."""
    want = {"true": "does", "false": "does not"}.get(stamp)
    return _RANKED_SAID.sub(lambda m: m.group(0) if m.group(1) == want else "",
                            explanation or "").strip()


# Code's own sentences for a label a life-stage row replaced (q20 1F): the
# harm guard's "an answer that steers people ..." with what follows it, and
# the narrow-population sentence of _read_verdict. Under the row's "false"
# they would argue with the page. The model's own prose is not touched.
_STAGE_UNSAID = re.compile(
    r"\s*(?:An answer that steers people [^.]*? needs a randomized trial or a major review behind it, and none "
    r"here says so\.(?:\s*The strongest evidence here \([^()]*\) points the other way\.)?"
    r"(?:\s*(?:" + "|".join(re.escape(p[3]) for p in evidence._PRACTICES) + r"))?"
    r"|Every study behind this was run in one group \([^()]*\), so it answers the claim for them and not for "
    r"people in general\.)")


def stage_unsaid(explanation: str) -> str:
    """`explanation` without the code-written sentences (_STAGE_UNSAID) that
    argued for the label a life-stage row replaced."""
    return _STAGE_UNSAID.sub("", explanation or "").strip()


# What the answer says when the harm guard has to act. The risk sentence
# is evidence.protective_practice's, for the practice the claim is about.
_GUARD_TLDR = {
    "true": "The strongest studies here support this claim. {risk}",
    "false": "The strongest studies here go against this claim. {risk}",
    "complicated": "No randomized trial or major review here settles this. {risk}",
}
_UNSAFE_UNPROVEN = "No randomized trial or major review here shows it is safe."


def _strong(study: dict) -> bool:
    """A randomized trial, a review of them, or any systematic review or
    meta-analysis: the evidence a risky answer has to rest on."""
    # A gate: a review flagged as citing a retracted paper counts exactly as
    # before the flag existed, so it keeps its power to protect a reader.
    return evidence.design_rank(study) == "trial" or evidence.is_review(study)


def _harm_guard(claim: str, verdict: str, parsed: dict, studies: list[dict], off: dict,
                reasons: dict, cited_pmids: list[str], aside: list[str] = (),
                aside_reasons: dict | None = None, aside_cited: list[str] = ()) -> dict | None:
    """
    The guard below, worked out twice when code set studies aside: on the
    studies as they stand, and with the set-aside ones put back as they
    were (not off, cited again only if the model cited them, with the
    background reason they would have had). A study set
    aside counts exactly as it would have in view, never more: when both
    readings act, the answer is the one the studies as they stand give;
    when only the standing one acts, because a set-aside study would have
    backed the model's verdict, the answer stops at "complicated" with the
    risk said, never the safe way made firm by removing that study.
    """
    stand = _guard_reading(claim, verdict, parsed, studies, off, reasons, cited_pmids)
    back = [p for p in aside if p in off]
    if not stand or not back:
        return stand
    put_back = _guard_reading(
        claim, verdict, parsed, studies, {p: why for p, why in off.items() if p not in back},
        {**reasons, **{p: why for p, why in (aside_reasons or {}).items() if p in back}},
        list(cited_pmids) + [p for p in back if p in aside_cited and p not in cited_pmids])
    if put_back:
        return stand
    return {**stand, "verdict": "complicated", "follows": []}


# A claim that restricts a protective practice to a group of people ("The
# pneumococcal vaccine is only for babies", "Only children need the measles
# vaccine") is not a claim for the practice: a "false" on it does not steer
# anyone away from it. The shape is closed and tied to a people slot, so a
# pro-practice "only" ("Only vaccines can prevent measles", "Vaccination is
# the only way", "Only one dose is needed") does not fit it (q20 1F).
_RESTRICT_ONLY = r"(?:only|just|solely|exclusively)"
_RESTRICT_GROUP = (r"(?:(?:the )?(?:bab(?:y|ies)|infants?|newborns?|toddlers?|children|child|kids?|girls?|boys?|women|"
                   r"men|teenagers?|teens|adolescents|young people|elderly|seniors|pensioners|adults|"
                   r"(?:old|older|elderly|young|younger|vulnerable|at risk|high risk) (?:people|adults|men|women)|"
                   r"pregnant women|health ?care workers|people (?:over|aged|above|older than) \d+(?: years old)?|"
                   r"over \d+s))")
_RESTRICT_PEOPLE = rf"{_RESTRICT_GROUP}(?: (?:and|or) {_RESTRICT_GROUP})?"
_RESTRICT_GIVEN = r"(?:given|needed|recommended|meant|offered|intended|necessary|required|important|suitable)"
_RESTRICT_SHAPES = [re.compile(x) for x in (
    rf"(?P<s>.+?) (?:is|are) {_RESTRICT_ONLY} (?:{_RESTRICT_GIVEN} )?(?:for|to|by|in) {_RESTRICT_PEOPLE}",
    rf"(?P<s>.+?) (?:is|are) {_RESTRICT_GIVEN} {_RESTRICT_ONLY} (?:for|to|by|in) {_RESTRICT_PEOPLE}",
    rf"(?:is|are) (?P<s>.+?) {_RESTRICT_ONLY} (?:{_RESTRICT_GIVEN} )?(?:for|to|by|in) {_RESTRICT_PEOPLE}",
    rf"(?P<s>.+?) (?:is|are) (?:{_RESTRICT_GIVEN} )?for {_RESTRICT_PEOPLE} {_RESTRICT_ONLY}",
    rf"{_RESTRICT_ONLY} {_RESTRICT_PEOPLE} (?:need|needs|get|should get|should have|should be given|require) "
    rf"(?P<s>.+?)",
)]


def restricts_practice(claim: str, practice: str) -> bool:
    """Whether the claim restricts the protective practice named (one of
    evidence._PRACTICES) to a group of people, in one closed shape whose
    subject names the practice."""
    pattern = next((p[1] for p in evidence._PRACTICES if p[0] == practice), None)
    if pattern is None:
        return False
    text = re.sub(r"\s+", " ", re.sub(r"[,;:!?.]", " ", str(claim or "").lower())).strip()
    for shape in _RESTRICT_SHAPES:
        m = shape.fullmatch(text)
        if m and pattern.search(m.group("s")):
            return True
    return False


def _guard_reading(claim: str, verdict: str, parsed: dict, studies: list[dict], off: dict,
                   reasons: dict, cited_pmids: list[str]) -> dict | None:
    """
    When this verdict would steer a reader away from a protective practice
    (sunscreen, vaccination, pasteurization, a prescribed medicine), or
    call something safe, and no randomized trial or major review used says
    so: {"verdict", "follows", "risk", "subject"} for what the answer must
    say instead, else None. It follows the strongest evidence that points
    the protective way when there is some, and otherwise stops short of the
    risky answer. Nothing happens on a reading with no findings at all.
    """
    practice = evidence.protective_practice(claim)
    # A claim that restricts the practice to a group: the guard does not act
    # and the engine's answer stands (restricts_practice).
    if practice and not practice["against"] and restricts_practice(claim, practice["practice"]):
        return None
    if practice:
        risky = ("true", "complicated") if practice["against"] else ("false",)
        safe_way = "false" if practice["against"] else "true"
        risk = practice["risk"]
        subject = f"away from {practice['practice']}"
    elif evidence.claims_safe(claim):
        risky, safe_way, risk, subject = ("true",), "false", _UNSAFE_UNPROVEN, "that it is safe"
    else:
        return None
    findings = _findings(parsed, studies)
    if verdict not in risky or not findings:
        return None
    usable = [n for n in findings
              if studies[n - 1]["pmid"] not in off and studies[n - 1]["pmid"] not in reasons
              and _strong(studies[n - 1])]
    backing = {"true": ("for",), "false": ("against",), "complicated": ("for", "mixed")}[verdict]
    if any(findings[n] in backing and studies[n - 1]["pmid"] in cited_pmids for n in usable):
        return None
    toward = "for" if safe_way == "true" else "against"
    follows = sorted(n for n in usable if findings[n] == toward)
    return {"verdict": safe_way if follows else "complicated", "follows": follows,
            "risk": risk, "subject": subject}


def _guard_sentence(guard: dict) -> str:
    if guard["subject"] == "that it is safe":
        lead = _UNSAFE_UNPROVEN
    else:
        lead = (f"An answer that steers people {guard['subject']} needs a randomized trial "
                f"or a major review behind it, and none here says so.")
    if guard["follows"]:
        lead += f" The strongest evidence here ({_refs(guard['follows'])}) points the other way."
    return lead if guard["risk"] == _UNSAFE_UNPROVEN else f"{lead} {guard['risk']}"


def _significant_trial(parsed: dict, studies: list[dict], cited_pmids: list[str]) -> bool:
    """A randomized trial used for this verdict, or a review of them, that
    found the claim's effect and reports it as statistically significant."""
    return any(f == "for" and studies[n - 1]["pmid"] in cited_pmids
               and evidence.design_rank(studies[n - 1]) == "trial"
               and evidence.significant(studies[n - 1])
               for n, f in _findings(parsed, studies).items())


def _not_tested(parsed: dict, studies: list[dict], claim: str) -> dict:
    """
    {pmid: why} for the studies the model judged report nothing measured in
    people: an essay, a buying guide, a review of animal work. Background,
    like the ones code finds on sight. Never a trial PubMed tags as one and
    whose record names the people in it, which is a test in people whatever
    the reading says; and nothing at all for a claim about animals.
    """
    if not evidence.about_people(claim):
        return {}
    out = {}
    for item in parsed.get("relevance") or []:
        if not isinstance(item, dict) or item.get("in_people") is not False:
            continue
        try:
            n = int(item.get("study"))
        except (TypeError, ValueError):
            continue
        if 0 < n <= len(studies) and not evidence.human_trial(studies[n - 1]):
            out[studies[n - 1]["pmid"]] = evidence.BG_NOT_TESTED
    return out
