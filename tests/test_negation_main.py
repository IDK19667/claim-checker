"""
Nothing gets worse than main. Every code step that reads which way a claim
points (tests/neg_steps.py) is called on this code and compared with what the
same call gave on main 488d3f3, recorded into tests/fixtures/negation_main.json
from an export of main (the commit is named in the file). Nothing here is a
hand-written expected value.

The rule it pins: on a claim that does not surely say no (negation.surely_denies,
negation.no_subject_harm, or a harm evidence.denies_harm reads as denied), every
step gives exactly main's output. On one that does, a step may only stay out
where main acted: no fixed words, no firm "False", no settled line, no rating by
guidance alone, no stopping read, and guidance that keeps the engine's stamp, or
moves it where main moved it. It never moves a stamp main kept. No network, no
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

import evidence  # noqa: E402
import negation  # noqa: E402
import neg_steps  # noqa: E402

results = []


def t(label, cond, extra=""):
    results.append(bool(cond))
    print(f"{'PASS' if cond else 'FAIL'} {label} {extra if not cond else ''}")


MAIN = json.loads((ROOT / "tests" / "fixtures" / "negation_main.json").read_text())
KEYS = MAIN["keys"]
t("fixture: recorded from main 488d3f3", MAIN["commit"] == "488d3f3" and "488d3f3" in MAIN["source"])


def may_differ(claim) -> bool:
    """A claim this reader reads as plain never differs, whatever the gates
    say: "Parents who fail to vaccinate cause outbreaks" once lost its
    settled line to a "fails to" read as a denied harm."""
    if negation.claim_direction(claim) == negation.PLAIN:
        return False
    return bool(negation.surely_denies(claim) or negation.no_subject_harm(claim) or evidence.denies_harm(claim))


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
    if not may_differ(claim):
        t(f"as on main: {claim!r}", False, changed[:4])
        continue
    bad = [(k, w, g) for k, w, g in changed if not stays_out(k, w, g)]
    t(f"surely says no, and only stays out where main acted: {claim!r}", not bad, bad[:4])
    if any(k.startswith("stance:") for k, _w, _g in changed):
        t(f"a stance differs only with the stopping read off: {claim!r}",
          any(k.startswith("stopping:") for k, _w, _g in changed))
t(f"every other claim of {len(MAIN['rows'])} is exactly as on main ({len(differ)} differ)",
  all(may_differ(c) for c in differ), [c for c in differ if not may_differ(c)])

for case in MAIN["guide_cases"]:
    claim, engine, cited, position, says, want = case
    got = neg_steps.encode_case(neg_steps.guide_case((claim, engine, cited, position, says)))
    label = f"guidance: {claim!r} ({engine}, cited={cited}) with {position} {says!r}"
    if got == want:
        t(f"{label}: as on main ({want[2]})", True)
    else:
        t(f"{label}: differs only on a claim that surely says no, keeping the stamp or main's label "
          f"({want[2]} -> {got[2]})", may_differ(claim) and (got[0] == engine or got[0] == want[0]), (want, got))

if __name__ == "__main__":
    passed, total = sum(results), len(results)
    print(f"\n{passed}/{total} passed")
    sys.exit(0 if passed == total else 1)
