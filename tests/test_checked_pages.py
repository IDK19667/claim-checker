"""
Held source-checked pages (checked_pages.py, checked_pages.json). No network,
no key, no model, and the app is never imported. Run:

    .venv/bin/python tests/test_checked_pages.py

The entries built below are FIXTURES made for these tests. They are not
checked by anyone and are never written to checked_pages.json.
"""
import copy
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
for k in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "LLM_PROVIDER", "TURSO_DATABASE_URL", "TURSO_AUTH_TOKEN",
          "CHECKED_LIBRARY"):
    os.environ.pop(k, None)
_tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(_tmp, "t.db")

import breakdown  # noqa: E402
import checked_pages  # noqa: E402
import db  # noqa: E402
import library  # noqa: E402

results = []


def t(label, cond, extra=""):
    results.append(bool(cond))
    print(f"{'PASS' if cond else 'FAIL'} {label} {extra if not cond else ''}")


def fixture(**over):
    """A valid held page about a made-up claim. The reading grades are the code's own figures."""
    e = {
        "id": "fixture-tea-cures-colds",
        "claim": "Fixture tea cures colds",
        "about": {"who": "Adults with a cold", "what": "Drinking fixture tea", "result": "The cold goes away"},
        "verdict": "false",
        "label": "Likely false",
        "short_answer": "Fixture tea does not cure a cold.",
        "plain_answer": "The fixture body says no tea cures a cold. Rest and fluids help you feel better.",
        "careful": "Some teas do not mix with some medicines.",
        "see_doctor": "See a doctor if you have a high fever or trouble breathing.",
        "still_open": "No trial has tested fixture tea on a cold.",
        "sources": [{"body": "NHS", "url": "https://www.nhs.uk/conditions/common-cold/", "checked_on": "2026-12-21"}],
        "reach": ["Does fixture tea cure colds?", "Fixture tea cures a cold", "fixture tea cure colds",
                  "Is it true that fixture tea cures colds", "Fixture tea can cure colds"],
        "miss": [{"text": "Fixture tea does not cure colds", "differs_by": "negation"},
                 {"text": "Fixture tea prevents colds", "differs_by": "outcome verb"},
                 {"text": "Fixture coffee cures colds", "differs_by": "subject"},
                 {"text": "Fixture tea cures flu", "differs_by": "condition"},
                 {"text": "Fixture tea cures colds in children", "differs_by": "group"}],
        "locked_on": "2026-12-22",
        "checks": {"a": "PASS", "b": "PASS"},
    }
    e.update(over)
    if "reading_grade" not in over:
        skip = breakdown.claim_terms(e["claim"])
        e["reading_grade"] = {"short_answer": breakdown.reading_grade(e["short_answer"], skip),
                              "plain_answer": breakdown.reading_grade(e["plain_answer"], skip)}
    return e


def with_(path, value, base=None):
    """A copy of the fixture with one nested value set (path is a tuple of keys and indexes)."""
    e = copy.deepcopy(base or fixture())
    cur = e
    for k in path[:-1]:
        cur = cur[k]
    cur[path[-1]] = value
    return e


def without(key):
    e = fixture()
    del e[key]
    return e


# ---- problems(): the fixture is valid, and each rule refuses what it should --------------------------------------
F = fixture()
t("problems: the fixture page is valid", checked_pages.problems(F) == [], checked_pages.problems(F))
t("problems: a page that is not an object is refused", checked_pages.problems(["x"]) == ["not_an_object"])
for k in checked_pages.KEYS:
    t(f"problems: a page with no {k!r} is refused", f"missing:{k}" in checked_pages.problems(without(k)))
t("problems: an unknown key is refused", "unknown_key:extra" in checked_pages.problems(fixture(extra="x")))
t("problems: an id that is not a lowercase slug is refused",
  all("bad_id" in checked_pages.problems(fixture(id=v)) for v in ("", "Has Space", "UPPER", 7, "-lead")))
t("problems: an empty short answer, plain answer, careful, see doctor or still open is refused",
  all(f"empty:{k}" in checked_pages.problems(fixture(**{k: " "}))
      for k in ("claim", "short_answer", "plain_answer", "careful", "see_doctor", "still_open")))
t("problems: about needs who, what and result, each written",
  all("bad_about" in checked_pages.problems(fixture(about=v))
      for v in ({"who": "a", "what": "b"}, {"who": "a", "what": "b", "result": ""}, "text",
                {"who": "a", "what": "b", "result": "c", "more": "d"})))

# Sources: https, and only the official hosts (the host itself or a subdomain of it).
for url in ("https://www.nhs.uk/x", "https://nhs.uk/x", "https://www.cdc.gov/x", "https://www.nccih.nih.gov/x",
            "https://www.who.int/x", "https://www.cochrane.org/x", "https://www.cochranelibrary.com/x",
            "https://medlineplus.gov/x", "https://WWW.NHS.UK/x"):
    t(f"problems: source {url} is official", checked_pages.problems(with_(("sources", 0, "url"), url)) == [])
for url in ("http://www.nhs.uk/x", "https://fakenhs.uk/x", "https://nhs.uk.evil.com/x", "https://example.org/x",
            "https://www.nhs.uk@evil.com/x", "https://user@www.nhs.uk/x", "https://www.nhs.uk:8443/x", "ftp://nhs.uk/x",
            "https://mayoclinic.org/x", "https://fda.gov/x", "www.nhs.uk/x", "", None):
    t(f"problems: source {url!r} is refused as not official",
      "source_not_official:0" in checked_pages.problems(with_(("sources", 0, "url"), url)))
t("problems: a page with no sources is refused", "no_sources" in checked_pages.problems(fixture(sources=[])))
t("problems: a source missing its body or with an extra key is refused",
  "bad_source:0" in checked_pages.problems(fixture(sources=[{"url": "https://www.nhs.uk/", "checked_on": "2026-12-21"}]))
  and "bad_source:0" in checked_pages.problems(with_(("sources", 0, "extra"), "x")))
# A source may carry the review date printed on it (owner's rule b: NHS pages past their review date are allowed, and
# the page shows the date), written as printed or exactly "not stated". Optional: a source without it stays valid.
t("problems: a review date written as printed on the source is accepted",
  checked_pages.problems(with_(("sources", 0, "review_date"),
                               "Page last reviewed: 5 October 2022. Next review due: 5 October 2025")) == [])
t("problems: a review date of 'not stated' is accepted",
  checked_pages.problems(with_(("sources", 0, "review_date"), "not stated")) == [])
t("problems: a source without a review date is still valid", "review_date" not in fixture()["sources"][0]
  and checked_pages.problems(fixture()) == [])
for bad in ("", "   ", "\u3164", None, 20251005, ["5 October 2025"], {"date": "5 October 2025"}):
    _p = checked_pages.problems(with_(("sources", 0, "review_date"), bad))
    t(f"problems: review date {bad!r} is refused", _p == ["bad_review_date:0"], _p)
t("problems: a bad review date on the second source names that source",
  checked_pages.problems(fixture(sources=fixture()["sources"] + [
      {"body": "NHS", "url": "https://www.nhs.uk/x", "checked_on": "2026-12-21", "review_date": " "}]))
  == ["bad_review_date:1"])
t("problems: a dash in a review date is refused, as in any text a reader sees",
  "dash_in:sources" in checked_pages.problems(with_(("sources", 0, "review_date"), "5 October 2022 \u2013 2025")))
for bad in ("2026-13-01", "22/12/2026", "2026-12-1", "2026-02-30", "", 20261222):
    t(f"problems: checked_on {bad!r} is refused", "bad_date:sources.0.checked_on" in
      checked_pages.problems(with_(("sources", 0, "checked_on"), bad)))
    t(f"problems: locked_on {bad!r} is refused", "bad_date:locked_on" in checked_pages.problems(fixture(locked_on=bad)))

# Labels: one the app shows, and the one for the verdict ("False" only beside a false verdict).
for verdict, label in (("true", "Likely true"), ("false", "Likely false"), ("false", "False"),
                       ("complicated", "It's complicated"), ("insufficient", "Not enough evidence")):
    t(f"problems: {verdict} with {label!r} is allowed", checked_pages.problems(fixture(verdict=verdict, label=label)) == [])
t("problems: the allowed labels are library.py's own", set(library.LABELS.values()) | {library.FIRM_FALSE}
  == {"Likely true", "Likely false", "It's complicated", "Not enough evidence", "False"})
for verdict, label, code in (("true", "Likely false", "label_not_the_verdicts"), ("true", "False", "label_not_the_verdicts"),
                             ("complicated", "Likely true", "label_not_the_verdicts"),
                             ("false", "Mostly false", "label_not_the_apps"), ("true", "True", "label_not_the_apps"),
                             ("maybe", "Likely true", "bad_verdict")):
    t(f"problems: {verdict} with {label!r} is refused ({code})", code in checked_pages.problems(fixture(verdict=verdict, label=label)))

# Exactly five reach wordings and five near misses.
t("problems: four or six reach wordings, or an empty one, is refused",
  all("reach_not_five_wordings" in checked_pages.problems(fixture(reach=v))
      for v in (F["reach"][:4], F["reach"] + ["Fixture tea cures colds fast"], F["reach"][:4] + [""], "x")))
t("problems: four or six near misses, or one without differs_by, is refused",
  all("miss_not_five_near_misses" in checked_pages.problems(fixture(miss=v))
      for v in (F["miss"][:4], F["miss"] + [{"text": "a b", "differs_by": "c"}],
                F["miss"][:4] + [{"text": "Fixture tea cures nothing"}])))
t("problems: a near miss that folds to one of the page's own wordings is refused",
  "miss_reaches_page" in checked_pages.problems(with_(("miss", 0, "text"), "Does fixture tea cure a cold?")))
t("problems: a reach wording that folds to nothing is refused",
  "empty_fold" in checked_pages.problems(with_(("reach", 0), "!!!")))

# Reader text: no long dash; no reviewed wording anywhere.
for k in checked_pages.READER_TEXT:
    if k == "label":
        continue
    t(f"problems: an em dash in {k} is refused", f"dash_in:{k}" in checked_pages.problems(fixture(**{k: "Tea \u2014 no."})))
t("problems: an en dash in about or in a source body is refused",
  "dash_in:about" in checked_pages.problems(with_(("about", "result"), "1\u20132 days"))
  and "dash_in:sources" in checked_pages.problems(with_(("sources", 0, "body"), "NHS \u2013 UK")))
for k, v in (("careful", "This page is doctor-reviewed."), ("plain_answer", "Doctor reviewed for you."),
             ("see_doctor", "Reviewed by a nurse."), ("still_open", "Medically reviewed in 2026.")):
    t(f"problems: {v!r} in {k} is refused", "reviewed_wording" in checked_pages.problems(fixture(**{k: v})))
t("problems: reviewed wording in a source body is refused",
  "reviewed_wording" in checked_pages.problems(with_(("sources", 0, "body"), "NHS, reviewed by doctors")))
t("problems: 'AI-checked against sources' is fine",
  checked_pages.problems(fixture(still_open="AI-checked against sources. No trial has tested fixture tea.")) == [])

# Reading grade: the code's own figure, at or under the engine's target.
t("problems: a reading grade that is not the code's own figure is refused",
  "reading_grade_not_the_codes" in checked_pages.problems(with_(("reading_grade", "short_answer"),
                                                                F["reading_grade"]["short_answer"] + 1)))
_hard = ("Notwithstanding considerable methodological heterogeneity, investigators characterised "
         "the intervention as demonstrating negligible therapeutic effectiveness.")
t("problems: a reading grade above the engine's target is refused",
  "reading_grade_above_target" in checked_pages.problems(fixture(plain_answer=_hard)))
t("problems: a malformed reading grade is refused",
  all("bad_reading_grade" in checked_pages.problems(fixture(reading_grade=v))
      for v in ({"short_answer": 3.0}, {"short_answer": "3", "plain_answer": 4.0}, 5.0,
                {"short_answer": True, "plain_answer": 4.0})))

# Two independent checks, both PASS.
for v in ({"a": "PASS", "b": "FAIL"}, {"a": "PASS"}, {"a": "pass", "b": "PASS"}, {"a": "PASS", "b": "PASS", "c": "PASS"}):
    t(f"problems: checks {v} is refused", "checks_not_both_pass" in checked_pages.problems(fixture(checks=v)))

# ---- match(): only the page's own folds reach it ---------------------------------------------------------------
P = [F]
t("match: the claim returns its page", checked_pages.match(F["claim"], P) is F)
for r in F["reach"]:
    t(f"match: reach {r!r} returns its page", checked_pages.match(r, P) is F)
for m in F["miss"]:
    t(f"match: miss {m['text']!r} returns None", checked_pages.match(m["text"], P) is None)
t("match: an empty or foldless claim, or not a string, matches nothing",
  all(checked_pages.match(x, P) is None for x in ("", "!!!", None, 3)))
_bad = fixture(checks={"a": "PASS", "b": "FAIL"})
t("match: an invalid page is never matched", checked_pages.match(_bad["claim"], [_bad]) is None)
_twin = fixture(id="fixture-twin", reach=["Fixture twin one", "Fixture twin two", "Fixture twin three",
                                          "Fixture twin four", "Fixture tea cures a cold"])
_twin["claim"] = "Fixture twin page"
_twin.update(reading_grade=fixture(claim="Fixture twin page")["reading_grade"])
t("match: the twin fixture is valid on its own", checked_pages.problems(_twin) == [], checked_pages.problems(_twin))
_shared = checked_pages.set_problems([F, _twin])
t("set_problems: a fold shared by two pages is a validation error",
  any("fold_shared_with_entry_0" in p for p in _shared), _shared)
t("match: a fold two pages share matches neither", checked_pages.match("Fixture tea cures a cold", [F, _twin]) is None)
t("set_problems: a repeated id is a validation error",
  any("id_repeated:fixture-tea-cures-colds" in p for p in checked_pages.set_problems([F, fixture(claim="Other fixture claim",
      reach=["Other a", "Other b", "Other c", "Other d", "Other e"])])))
t("set_problems: one valid page has no problems", checked_pages.set_problems([F]) == [])
t("load: a missing or broken file, or one that is not a list, is an empty list",
  checked_pages.load(os.path.join(_tmp, "none.json")) == []
  and (pathlib.Path(_tmp, "b.json").write_text("{") and checked_pages.load(os.path.join(_tmp, "b.json")) == [])
  and (pathlib.Path(_tmp, "d.json").write_text("{}") and checked_pages.load(os.path.join(_tmp, "d.json")) == []))
pathlib.Path(_tmp, "one.json").write_text(json.dumps([F]))
t("load: a file of pages loads, and match reads the module's file by default",
  checked_pages.load(os.path.join(_tmp, "one.json")) == [F] and checked_pages.PATH == str(ROOT / "checked_pages.json"))

# A badly formed entry is reported and skipped. It never raises, because match() reads every entry, so one that
# raised would stop every other page matching.
_good = fixture(id="fixture-soup-mends-bones", claim="Fixture soup mends bones",
                reach=["Fixture soup one", "Fixture soup two", "Fixture soup three", "Fixture soup four",
                       "Fixture soup five"])
WRONG_TYPES = (None, True, 7, float("nan"), [], ["x"], [["x"]], {}, {"a": 1})


def places(v, path=()):
    """The path to every value inside an entry, however nested."""
    for k, x in v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, list) else ():
        yield path + (k,)
        yield from places(x, path + (k,))


def malformed_result(entry):
    """'ok' when the entry is reported and skipped and the good page beside it still matches, else what went wrong."""
    try:
        if not checked_pages.problems(entry):
            return "not reported by problems"
        if not any(p.startswith("entry 0: ") for p in checked_pages.set_problems([entry, _good])):
            return "not reported by set_problems"
        if checked_pages.match(F["claim"], [entry, _good]) is not None:
            return "matched"
        return "ok" if checked_pages.match(_good["claim"], [entry, _good]) is _good else "stopped the good page"
    except Exception as x:
        return f"raised {type(x).__name__}"


t("malformed: the good page beside the bad ones is valid", checked_pages.problems(_good) == [], checked_pages.problems(_good))
for k, code in (("verdict", "bad_verdict"), ("label", "label_not_the_apps"), ("reach", "reach_not_five_wordings")):
    _wrong = [(v, r) for v in WRONG_TYPES if (r := malformed_result(fixture(**{k: v}))) != "ok"]
    t(f"malformed: any wrong type in {k} is reported and skipped, and the good page still matches", _wrong == [], _wrong)
    t(f"malformed: a list in {k} is reported as {code}",
      malformed_result(fixture(**{k: ["x"]})) == "ok" and code in checked_pages.problems(fixture(**{k: ["x"]})))
_wrong = [(p, v, r) for p in places(F) for v in WRONG_TYPES if (r := malformed_result(with_(p, v))) != "ok"]
t("malformed: any wrong type at any place in an entry is reported and skipped, and the good page still matches",
  _wrong == [] and len(list(places(F))) > 30, _wrong[:5])
t("malformed: a whole entry of the wrong type is reported and skipped, and the good page still matches",
  all(malformed_result(v) == "ok" for v in WRONG_TYPES))

# Characters a reader cannot see: control characters, zero width ones, a byte order mark, direction marks, a soft hyphen,
# fillers and blanks that Unicode calls letters or symbols, a variation selector, half of a surrogate pair.
UNSEEN = ("\x00", "\x07\x1b", "\x7f", "\u200b", "\u200d\u2060", "\ufeff", "\u200e\u202e", "\u00ad", "\u3164", "\u115f\u1160",
          "\uffa0", "\u2800", "\ufe0f", "\U000e0041", "\ud800", " \u200b\n\u00a0 ")
_wrong = [(p, ascii(v), r) for p in places(F) for v in UNSEEN if (r := malformed_result(with_(p, v))) != "ok"]
t("malformed: a field of only invisible or control characters, at any place, is reported and skipped, and the good page "
  "still matches", _wrong == [], _wrong[:5])
t("problems: a field of only invisible or control characters is reported as empty",
  all(f"empty:{k}" in checked_pages.problems(fixture(**{k: v})) for v in UNSEEN
      for k in ("claim", "short_answer", "plain_answer", "careful", "see_doctor", "still_open")))
t("problems: text with an invisible character in it, or in another script, still counts as text",
  all("empty:careful" not in checked_pages.problems(fixture(careful=v))
      for v in ("Soft\u00adhyphen.", "\u200bTea", "\u8336", "\u091a\u093e\u092f", "\ucc28", "7", "?")))


def nested(depth, kind):
    """Lists or objects inside each other, depth levels deep."""
    v = "x"
    for _ in range(depth):
        v = [v] if kind is list else {"a": v}
    return v


_deep = [(d, kind) for d in (1000, 5000) for kind in (list, dict)]
_wrong = [(p, d, kind.__name__, r) for d, kind in _deep for p in list(places(F)) + [("extra",)]
          if (r := malformed_result(with_(p, nested(d, kind)))) != "ok"]
t("malformed: lists or objects nested very deep, at any place or in an unknown key, are reported and skipped, and the "
  "good page still matches", _wrong == [], _wrong[:5])
t("malformed: a whole entry nested very deep is reported and skipped, and the good page still matches",
  all(malformed_result(nested(d, kind)) == "ok" for d, kind in _deep))
pathlib.Path(_tmp, "deep.json").write_text(
    "[" + json.dumps(F)[:-1] + ', "extra": ' + "[" * 1000 + "]" * 1000 + "}, " + json.dumps(_good) + "]")
_from_file = checked_pages.load(os.path.join(_tmp, "deep.json"))
t("malformed: read from a file, an entry nested 1,000 deep is skipped and the good page still matches",
  len(_from_file) == 2 and malformed_result(_from_file[0]) == "ok" and checked_pages.match(_good["claim"], _from_file) == _good)

# ---- the data file -----------------------------------------------------------------------------------------------
os.environ["CHECKED_LIBRARY"] = "1"
library.PATH = str(ROOT / "checked_library.json")
_raw = json.loads((ROOT / "checked_pages.json").read_text(encoding="utf-8"))
PAGES = checked_pages.load()
t("data: checked_pages.json is a JSON list", isinstance(_raw, list) and PAGES == _raw)
t("data: every held page is valid, with no repeated id and no shared fold", checked_pages.set_problems(PAGES) == [],
  checked_pages.set_problems(PAGES))
_HELD_BEFORE_REVIEW_DATE = {"kava-liver", "horse-chestnut-veins", "garcinia-cambogia-weight-loss", "mistletoe-cancer",
                            "evening-primrose-pms", "licorice-digestion", "stretch-mark-creams"}
t("data: the seven pages held before the optional review date are unchanged by it: each source keeps its three keys",
  _HELD_BEFORE_REVIEW_DATE <= {e["id"] for e in PAGES}
  and all(set(s) == set(checked_pages.SOURCE_KEYS) for e in PAGES if e["id"] in _HELD_BEFORE_REVIEW_DATE
          for s in e["sources"]))
# match reads the file again on each call, so its page is equal to the one held here and never the same object. The
# whole page is compared, and against the list held here it must be the very same one.
_reach_wrong = [(e["id"], r) for e in PAGES for r in [e["claim"]] + e["reach"]
                if checked_pages.match(r) != e or checked_pages.match(r, PAGES) is not e]
t("data: every claim and reach wording returns its own page", _reach_wrong == [], _reach_wrong)
_miss_hit = [(e["id"], m["text"]) for e in PAGES for m in e["miss"]
             if checked_pages.match(m["text"]) is not None or library.lookup(m["text"]) is not None
             or library.lookup_fold(m["text"]) is not None]
t("data: every near miss returns None from match, library.lookup and library.lookup_fold", _miss_hit == [], _miss_hit)
# The same rule on the fixture and on a library that is not empty (the two entries shipped last, kept as a test
# fixture), so the check itself is shown to work whatever the two data files hold.
library.PATH = str(ROOT / "tests" / "fixtures" / "library_two_entries.json")
t("data rule on the fixture: its near misses reach no held page and no library page",
  len(library.live()) == 2 and all(checked_pages.match(m["text"], P) is None and library.lookup(m["text"]) is None
                                   and library.lookup_fold(m["text"]) is None for m in F["miss"]))
t("data rule on the fixture: a near miss that is a library entry's claim would be caught, by wording and by fold",
  library.lookup("Magnesium helps you sleep") is not None
  and library.lookup_fold("Does magnesium help you sleep?") is not None)
library.PATH = str(ROOT / "checked_library.json")


def _claims(name, field="claim"):
    d = json.loads((ROOT / "tests" / name).read_text(encoding="utf-8"))
    rows = d["claims"] if isinstance(d, dict) else d
    return [r[field] for r in rows]


# Development sets only: the safety, life-stage, regression and negated files. Sealed sets are never opened.
DEV = (_claims("safety_claims.json") + _claims("lifestage_claims.json") + _claims("regression_claims.json")
       + _claims("negated_claims.json", "negated"))
t("dev sets: 15 safety, 35 life-stage, 21 regression and 47 negated claims are read", len(DEV) == 118, len(DEV))
_dev_hit = [(c, checked_pages.match(c)["id"]) for c in DEV if checked_pages.match(c) is not None]
t("data: no development claim reaches a held page", _dev_hit == [], _dev_hit)
_lib_claims = [e["claim"] for e in json.loads((ROOT / "checked_library.json").read_text(encoding="utf-8"))]


def claim_clash(pages, claims):
    return [e["id"] for e in pages if any(e["claim"] == c or db.claim_fold(e["claim"]) == db.claim_fold(c) for c in claims)]


def reach_clash(pages, claims):
    folds = {db.claim_fold(c) for c in claims}
    return [(e["id"], r) for e in pages for r in e["reach"] if db.claim_fold(r) in folds]


t("data: no held page's claim is a library entry's claim, by wording or fold", claim_clash(PAGES, _lib_claims) == [],
  claim_clash(PAGES, _lib_claims))
t("data: no held page's reach wording folds to a library entry's claim", reach_clash(PAGES, _lib_claims) == [],
  reach_clash(PAGES, _lib_claims))
t("library rule on the fixture: a library entry with the page's claim or with a reach wording would be caught",
  claim_clash([F], ["Does fixture tea cure colds?"]) == [F["id"]]
  and reach_clash([F], ["Fixture tea can cure colds"]) == [(F["id"], "Fixture tea can cure colds")]
  and claim_clash([F], ["Magnesium helps you sleep"]) == reach_clash([F], ["Magnesium helps you sleep"]) == [])
t("dev rule on the fixture: a development claim given as a reach wording would be caught",
  checked_pages.match(DEV[0], [fixture(reach=F["reach"][:4] + [DEV[0]])]) is not None)
os.environ.pop("CHECKED_LIBRARY", None)

# What a reader would see on each held page is pinned to the text its two independent checkers passed, by the
# sha256 of these fields and by the date it was locked. If this fails, the page's text is not the checked text:
# put the text back. Changing a fingerprint here means the page needs its two checks again (DECISIONS.md,
# 2026-12-22, D4), and only then the new figure.
PINNED = ("claim", "about", "verdict", "label", "short_answer", "plain_answer", "careful", "see_doctor", "still_open",
          "sources")
APPROVED = {
    "kava-liver": ("2026-12-23",
        "267674ccc2490d5cc86f96b2300e43b744d832bb624ad75f78c1a1d977fd5366"),
    "horse-chestnut-veins": ("2026-12-23",
        "8059d43fd07e4d8957f817e7b712a825afb930470e2237bfcc6352d4737319a4"),
    "garcinia-cambogia-weight-loss": ("2026-12-23",
        "2f6b53e13080b85418d012fb7019a25350838a2d19fb820177623e4ec7a4fab8"),
    "mistletoe-cancer": ("2026-12-23",
        "5632abb4db4f04f66e4c2fe88b09df28fc85f976c0ef270f1bc07929d0aa7225"),
    "evening-primrose-pms": ("2026-12-23",
        "675db0467785d3bb2f611d9f03905fde3afa901b5a790d7d1d653718cbeb06d9"),
    "licorice-digestion": ("2026-12-23",
        "19579c4a974d407f3a74170cd857ed27f2791ca29e0bd064dd651314969eaa59"),
    "stretch-mark-creams": ("2026-12-23",
        "ffefef51fdfe1fccd309ef329d8cd8cc81066552054ff67f51e34b41f87ceedd"),
    "sage-hot-flashes": ("2026-12-25",
        "2432a2d37202caacb66ac0147ef181ee068ee0fced2db9d7d0e1a7eabad326a3"),
    "lipoma-removal": ("2026-12-25",
        "8529c13f26b7da4d57a9e7973bab05d6a5e03efe861855c668158e1ace6f2dcf"),
    "hypnosis-quit-smoking": ("2026-12-25",
        "f9fb6429dc5b1a64b583c3268f47bd084547cd09d5995d6aa4153ba3a66eabf3"),
    "reiki-effective": ("2026-12-25",
        "14584a1777dc6f572185158578648763fb3e9836579724f240c2e2bf9f4bccdf"),
    "presbyopia-normal-aging": ("2026-12-25",
        "af8cedd622815d4f8c47f88909f4b5109e1b4194cb67032fd9ac40517ae3f0f5"),
}
# The wordings that reach a page and the near misses that must not are pinned the same way: they decide which question
# gets which answer. If this fails, put the wording back. A changed wording can bring the page's answer to a question it
# does not answer, so a new figure goes in here only after someone has read the wording against the page.
PINNED_WORDINGS = ("reach", "miss")
APPROVED_WORDINGS = {
    "kava-liver": "cdbb352afc3e6204335551e2a1bbbcb2796511a7c2accabca5b7002b8d6198b9",
    "horse-chestnut-veins": "c3b6a7d04d109587245ea4c09f015cfb98f50e8e5457d130bf65c8251143bc23",
    "garcinia-cambogia-weight-loss": "b4a1c2f16598caa9a26cdde33fc74635d026bd7e6b5049a0fdf1e50587e5668b",
    "mistletoe-cancer": "a2dd2c52661d1c9da260743d1a7f5a5a3c9c9a57b5e2eb4c2da6d18ab4607da4",
    "evening-primrose-pms": "7f861857119eabd960e6d547b0105da30acc96c513151e61dd0ef7398e16b945",
    "licorice-digestion": "1c39dfb9ba66ab8f1067650abb8c35a4469b6a68edcf54d1fcd2ddf095a78d4f",
    "stretch-mark-creams": "27e76bf82fd023e4bbd9a366bceb0f226318e5d70918a56618067ae7cac1d4c5",
    "sage-hot-flashes": "f61c4a3ecc9aa0dd8e50d3de23f4080dd2083c0deb9789659401c153ad279152",
    "lipoma-removal": "bd65528bf46727b4d4ccd12dc9b8f31804a262d81ea5d4af13557beede8546f6",
    "hypnosis-quit-smoking": "095336e9ae98f45867aa3ef63b91ef7ab2607e6cea8bdbe856877290cf10ad5b",
    "reiki-effective": "6ca03a6ee7661ed893d31052e5eb75ac26a9c35a988a65377b7b6b1ed91b5cb3",
    "presbyopia-normal-aging": "981dd4b9766e1a067d9d8904e9c450204785ace2a90a2935c54585d53ad4ffb2",
}


def fingerprint(e, keys=PINNED):
    return hashlib.sha256(json.dumps([e[k] for k in keys], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


_now = {e["id"]: (e["locked_on"], fingerprint(e)) for e in PAGES}
t("data: the held pages are the approved ones, no more and no fewer", set(_now) == set(APPROVED) and len(PAGES) == len(APPROVED),
  set(_now) ^ set(APPROVED))
for i, approved in APPROVED.items():
    t(f"data: {i} says word for word what its two checkers passed", _now.get(i) == approved, _now.get(i))
_wordings = {e["id"]: fingerprint(e, PINNED_WORDINGS) for e in PAGES}
for i, approved in APPROVED_WORDINGS.items():
    t(f"data: {i} lists the approved reach wordings and near misses, unchanged", _wordings.get(i) == approved, _wordings.get(i))
_table = json.loads((ROOT / "tests" / "library_matching.json").read_text(encoding="utf-8"))
_table_wrong = [e["id"] for e in PAGES
                if _table.get(e["claim"]) != {"reach": e["reach"], "miss": [m["text"] for m in e["miss"]]}]
t("data: every held page has pinned wordings, and tests/library_matching.json lists the same ones",
  set(_wordings) == set(APPROVED_WORDINGS) and _table_wrong == [], (set(_wordings) ^ set(APPROVED_WORDINGS), _table_wrong))
t("pin rule on the fixture: a change at any place in any pinned field changes the fingerprint",
  all(fingerprint(with_(p, "changed")) != fingerprint(F) for p in places(F) if p[0] in PINNED)
  and fingerprint(fixture()) == fingerprint(F))
t("pin rule on the fixture: a change at any place in a reach or miss wording changes the fingerprint",
  all(fingerprint(with_(p, "changed"), PINNED_WORDINGS) != fingerprint(F, PINNED_WORDINGS)
      for p in places(F) if p[0] in ("reach", "miss")))

# ---- the app does not import or read them ------------------------------------------------------------------------
# Every Python file in the repo, found on disk so a new module is covered the day it is added. Left out: the held
# pages' own module, the tests, the archive in _old, and hidden folders (.venv, .claude).
_python = sorted(p for top in ROOT.iterdir() if not top.name.startswith(".") and top.name not in ("tests", "_old")
                 for p in ([top] if top.is_file() else top.rglob("*.py"))
                 if p.suffix == ".py" and p != ROOT / "checked_pages.py")
t("app: the files searched for checked_pages include the engine, not only the serving files",
  {"app.py", "breakdown.py", "db.py", "display.py", "evidence.py", "library.py", "og.py", "pubmed.py", "verdict.py"}
  <= {p.name for p in _python if p.parent == ROOT}, [p.name for p in _python])
_serving = _python + sorted((ROOT / "templates").rglob("*")) + sorted((ROOT / "static").glob("*.js"))
_mentions = [str(p.relative_to(ROOT)) for p in _serving if p.is_file() and "checked_pages" in p.read_text(encoding="utf-8")]
t("app: no Python file outside the tests, no template and no static script mentions checked_pages",
  _mentions == [] and (ROOT / "templates" / "index.html").is_file(), _mentions)
_probe = subprocess.run([sys.executable, "-c", "import sys, checked_pages; print('app' in sys.modules)"],
                        cwd=str(ROOT), capture_output=True, text=True,
                        env={**os.environ, "DB_PATH": os.path.join(_tmp, "p.db"), "TURSO_DATABASE_URL": "",
                             "TURSO_AUTH_TOKEN": "", "GEMINI_API_KEY": ""})
t("app: importing checked_pages does not import the app", _probe.stdout.strip() == "False", _probe.stderr[-300:])

passed, total = sum(results), len(results)
print(f"\n{passed}/{total} passed")
sys.exit(0 if passed == total else 1)
