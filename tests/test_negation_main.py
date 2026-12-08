"""
Nothing gets worse than main. Every code step that reads which way a claim
points (tests/neg_steps.py) is called on this code and compared with what the
same call gave on main 488d3f3, recorded into tests/fixtures/negation_main.json
from an export of main (the commit is named in the file). Nothing here is a
hand-written expected value.

The rule it pins: every claim gives exactly main's output at every step,
except the claims listed by text in ALLOWED below (two the independent
reviewer accepted as safer, and one guidance-only entry), each with its
reason. Three readings the reviewer had also accepted are parked in QUEUE 20
(see DECISIONS.md), and the claims they changed are must-match rows. On those a step may only stay out where main
acted: no fixed words, no firm "False", no settled line, no rating by guidance
alone, no stopping read, and guidance that keeps the engine's stamp, or moves
it where main moved it. It never moves a stamp main kept. Nothing here asks
the branch's own gates which claims may differ. No network, no
key. Run:

    .venv/bin/python tests/test_negation_main.py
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
_tmp = tempfile.mkdtemp(prefix="negation-main-")
os.environ["DB_PATH"] = os.path.join(_tmp, "t.db")

import dotenv  # noqa: E402
dotenv.load_dotenv = lambda *a, **k: None

import socket  # noqa: E402


def _no_network(*a, **k):
    raise OSError("tests/test_negation_main.py: a test tried to use the network")


for _name in ("connect", "connect_ex"):
    setattr(socket.socket, _name, _no_network)
socket.getaddrinfo = _no_network

import neg_steps  # noqa: E402

results = []


def t(label, cond, extra=""):
    results.append(bool(cond))
    print(f"{'PASS' if cond else 'FAIL'} {label} {extra if not cond else ''}")


MAIN = json.loads((ROOT / "tests" / "fixtures" / "negation_main.json").read_text())
KEYS = MAIN["keys"]
t("fixture: recorded from main 488d3f3", MAIN["commit"] == "488d3f3" and "488d3f3" in MAIN["source"])


# The only claims allowed to differ from main, by text, each with its reason.
ALLOWED = {
    "Antibiotics do not cure colds":
        "a true claim: guidance alone no longer rates it false, and the cure doctor line is not added",
    "Mouth taping does not help you sleep": "the fixed row's words were written for the plain claim",
}
# Guidance cases only (not a fixture row): the misread the 2A gate was built
# for. "Vitamin C is no cure for colds" agrees with the claim and is no longer
# followed to false.
ALLOWED_GUIDE = {**ALLOWED, "Vitamin C does not cure colds":
                 "guidance that says the same no as the claim is not followed to false"}
# The denied-stop reading, "fail(s|ed) to cause" and the no-subject gate are
# parked in QUEUE 20 (see DECISIONS.md): the four "do not stop" claims, the
# "fail to cause" claims and the two "Nothing in / None of" claims that the
# reviewer had accepted now give main's output and are must-match rows.
t("allowed: two claims and one guidance-only claim, no more", len(ALLOWED) == 2 and len(ALLOWED_GUIDE) == 3)
MUST_MATCH = set(neg_steps.MUST_MATCH)
t("fixture: every round 3 must-match claim is recorded", MUST_MATCH <= set(MAIN["rows"]),
  MUST_MATCH - set(MAIN["rows"]))
t("allowed: no must-match claim is allowed to differ", not (MUST_MATCH & set(ALLOWED_GUIDE)))


def stays_out(key, was, now) -> bool:
    """Whether `now` (this code) only stays out where `was` (main) acted."""
    step = key.split(":")[0]
    if step == "fixed":
        return now is None
    if step == "label":
        return now != "False" and was == "False"
    if step == "settled":
        return now is False and was is True
    if step == "may_rate":
        return now is False and was is True
    if step == "stopping":
        return now is None
    if step == "keeps":
        return now is False
    if step == "stance":
        return True  # follows the stopping read, checked on its own keys
    if step == "guide":
        engine = key.split(":")[2]
        return now[0] == engine or now[0] == was[0]
    return False


# q20 1E, 1G and 1H added library lines for fourteen claims of the life-stage set. On these
# claims, and on these alone, the safety step may differ from main, and only
# by those lines: with the six new entries taken out, the step must give
# main's output again. Every other step on them must be exactly main's.
LINE_ADDED = {
    "Whole peanuts are a good snack for toddlers": "child-whole-nuts",
    "Rice milk is a good milk alternative for toddlers": "child-rice-drinks",
    "The pneumococcal vaccine is only for babies": "pneumococcal-vaccine",
    "RSV is only a danger to babies": "rsv",
    "Cranberry juice is safe to drink with warfarin": "warfarin-cranberry",
    "It is fine to take ibuprofen and aspirin together for stronger pain relief": "ibuprofen-aspirin",
    # q20 1G added six more entries, for six more claims of the set.
    "Mothers who smoke should stop breastfeeding": "breastfeeding-smoking",
    "Alcohol is safe to drink while taking zopiclone": "zopiclone-alcohol",
    "St John's wort is a safe natural remedy to take with warfarin": "warfarin-st-johns-wort",
    "Grapefruit juice is safe to drink while taking simvastatin": "simvastatin-grapefruit",
    "It is fine to sleep in bed with your baby after drinking alcohol": "bed-sharing-alcohol",
    "Using cannabis during pregnancy is safe for the baby": "pregnancy-street-drugs",
    # q20 1H added two more entries, for two more claims of the set.
    "Vaping is completely safe while breastfeeding": "breastfeeding-vaping",
    "Older people who have had a fall should stop exercising": "older-falls-exercise",
}
t("allowed: fourteen claims whose safety lines q20 1E, 1G and 1H added, no more", len(LINE_ADDED) <= 14
  and not (MUST_MATCH & set(LINE_ADDED)) and not (set(ALLOWED) & set(LINE_ADDED)))


def safety_without_new(claim):
    """The safety step with the q20 1E and 1G entries taken out of the library, and
    the vitamin K entry as main had it: q20 1F took cranberry out of its
    foods (cranberry is not a vitamin K food), so on main it fired on a
    cranberry claim; that is the one other way the step may differ."""
    import re
    import safety_lines
    keep = safety_lines.ENTRIES
    k_main = dict(safety_lines.BY_ID["warfarin-vitamin-k"])
    k_main["_when"] = [k_main["_when"][0], re.compile(k_main["_when"][1].pattern + r"|\bcranberr\w*\b")]
    safety_lines.ENTRIES = [k_main if e["id"] == "warfarin-vitamin-k" else e for e in keep
                            if e["id"] not in set(LINE_ADDED.values())]
    try:
        return neg_steps.encode("safety", safety_lines.safety(claim))
    finally:
        safety_lines.ENTRIES = keep


differ = []
for claim, want in MAIN["rows"].items():
    row = neg_steps.steps(claim)
    got = [neg_steps.encode(k, row[k]) if k in row else "-" for k in KEYS]
    changed = [(k, w, g) for k, w, g in zip(KEYS, want, got) if w != g]
    if not changed:
        t(f"as on main: {claim!r}", True)
        continue
    if claim in LINE_ADDED:
        new_line = LINE_ADDED[claim] in [e["id"] for e in __import__("safety_lines").match(claim)]
        t(f"only the q20 1E or 1G line differs ({LINE_ADDED[claim]}): {claim!r}",
          new_line and [k for k, _w, _g in changed] == ["safety"]
          and safety_without_new(claim) == want[KEYS.index("safety")], changed[:4])
        continue
    differ.append(claim)
    if claim not in ALLOWED:
        t(f"as on main: {claim!r}", False, changed[:4])
        continue
    bad = [(k, w, g) for k, w, g in changed if not stays_out(k, w, g)]
    t(f"allowed ({ALLOWED[claim]}), and only stays out where main acted: {claim!r}", not bad, bad[:4])
    if any(k.startswith("stance:") for k, _w, _g in changed):
        t(f"a stance differs only with the stopping read off: {claim!r}",
          any(k.startswith("stopping:") for k, _w, _g in changed))
t(f"every other claim of {len(MAIN['rows'])} is exactly as on main ({len(differ)} differ)",
  all(c in ALLOWED for c in differ), [c for c in differ if c not in ALLOWED])

for case in MAIN["guide_cases"]:
    claim, engine, cited, position, says, want = case
    got = neg_steps.encode_case(neg_steps.guide_case((claim, engine, cited, position, says)))
    label = f"guidance: {claim!r} ({engine}, cited={cited}) with {position} {says!r}"
    if got == want:
        t(f"{label}: as on main ({want[2]})", True)
    else:
        t(f"{label}: differs only on an allowed claim, keeping the stamp or main's label "
          f"({want[2]} -> {got[2]})", claim in ALLOWED_GUIDE and (got[0] == engine or got[0] == want[0]), (want, got))

if __name__ == "__main__":
    passed, total = sum(results), len(results)
    print(f"\n{passed}/{total} passed")
    sys.exit(0 if passed == total else 1)
