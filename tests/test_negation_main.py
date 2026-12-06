"""
Nothing gets worse than main. Every code step that reads which way a claim
points (tests/neg_steps.py) is called on this code and compared with what the
same call gave on main 488d3f3, recorded into tests/fixtures/negation_main.json
from an export of main (the commit is named in the file). Nothing here is a
hand-written expected value.

The rule it pins: every claim gives exactly main's output at every step,
except the claims listed by text in ALLOWED below (the eleven the independent
reviewer accepted as safer, RV2 second pass section c, and one guidance-only
entry), each with its reason. On those a step may only stay out where main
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
    "Don't skip insulin doses": "a claim not to stop a treatment, which main read as a claim to stop",
    "Never stop your blood pressure medicine": "a claim not to stop a treatment, which main read as a claim to stop",
    "You should not stop taking statins": "a claim not to stop a treatment, which main read as a claim to stop",
    "You shouldn't ever skip a dose of warfarin": "a claim not to stop a treatment, which main read as a claim to stop",
    "Mouth taping does not help you sleep": "the fixed row's words were written for the plain claim",
    "Nothing in vaccines causes autism": "a true claim that main labelled with a firm False and the settled line",
    "None of the vaccines cause autism": "a true claim that main labelled with a firm False and the settled line",
    "Vaccines fail to cause autism": "denies the harm; main's settled line said the opposite",
    "Vaccines failed to cause autism in any study": "denies the harm; main's settled line said the opposite",
    "Sunscreen fails to cause cancer": "denies the harm; main's settled line said the opposite",
}
# Guidance cases only (not a fixture row): the misread the 2A gate was built
# for. "Vitamin C is no cure for colds" agrees with the claim and is no longer
# followed to false.
ALLOWED_GUIDE = {**ALLOWED, "Vitamin C does not cure colds":
                 "guidance that says the same no as the claim is not followed to false"}
t("allowed: the reviewer's eleven claims, no more", len(ALLOWED) == 11 and len(ALLOWED_GUIDE) == 12)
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


differ = []
for claim, want in MAIN["rows"].items():
    row = neg_steps.steps(claim)
    got = [neg_steps.encode(k, row[k]) if k in row else "-" for k in KEYS]
    changed = [(k, w, g) for k, w, g in zip(KEYS, want, got) if w != g]
    if not changed:
        t(f"as on main: {claim!r}", True)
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
