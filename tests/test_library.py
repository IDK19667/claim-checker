"""
The checked library (library.py), through the real Flask app. No network, no
key: the provider and PubMed are tripwires that count every call. Run:

    .venv/bin/python tests/test_library.py

The two entries below are FIXTURES made for these tests. They are not checked
by anyone and are never written to checked_library.json.

The shipped checked_library.json is empty (DECISIONS 2026-12-22, D9). Its last
two entries, magnesium and chicken soup, are kept word for word in
tests/fixtures/library_two_entries.json, so every rule that ran on the shipped
entries still runs on two real ones.
"""
import copy
import json
import logging
import os
import pathlib
import re
import sqlite3
import subprocess
import urllib.parse
import sys
import tempfile
from datetime import date, timedelta

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
for k in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "LLM_PROVIDER", "TURSO_DATABASE_URL", "TURSO_AUTH_TOKEN",
          "CHECKED_LIBRARY"):
    os.environ.pop(k, None)
_tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(_tmp, "t.db")
os.environ["GEMINI_API_KEY"] = "g"

import dotenv  # noqa: E402
dotenv.load_dotenv = lambda *a, **k: None

import app as appmod  # noqa: E402
import db  # noqa: E402
import display  # noqa: E402
import library  # noqa: E402
import og  # noqa: E402
import pubmed  # noqa: E402
import ratelimit  # noqa: E402
import verdict  # noqa: E402

assert db._turso_config() is None
appmod.HOME_LIST_SECONDS = 0
db.COUNT_FLUSH_SECONDS = 0
appmod.app.logger.setLevel(logging.CRITICAL)
logging.getLogger("library").setLevel(logging.CRITICAL)
ratelimit.GLOBAL_MINUTE = ratelimit.SlidingWindow(1000, 60)
ratelimit.GLOBAL_DAY = ratelimit.SlidingWindow(10000, 86400)
ratelimit.PER_USER = ratelimit.SlidingWindow(1000, 600)
c = appmod.app.test_client()
results = []


def t(label, cond, extra=""):
    results.append(bool(cond))
    print(f"{'PASS' if cond else 'FAIL'} {label} {extra if not cond else ''}")


# ---- tripwires: any provider or PubMed call is counted and then fails -------
CALLS = []


def _trip(name):
    def f(*a, **k):
        CALLS.append(name)
        raise RuntimeError(f"tripwire: {name}")
    return f


pubmed.search_and_fetch = _trip("pubmed.search_and_fetch")
pubmed.search_with_fallback = _trip("pubmed.search_with_fallback")
verdict.extract_search_terms = _trip("verdict.extract_search_terms")


class _Models:
    def generate_content(self, **kw):
        CALLS.append("gemini")
        raise RuntimeError("tripwire: gemini")


class _Gemini:
    models = _Models()


verdict._gemini_client = _Gemini()

# ---- fixtures ---------------------------------------------------------------
MAG = "Magnesium helps you sleep"
COLD = "Cold plunges reduce inflammation"
STUDIES = [{"pmid": f"P{i}", "title": f"T{i}", "abstract": "magnesium sleep", "journal": "J", "year": "2020",
            "publication_types": ["Randomized Controlled Trial"], "authors": ["A B"], "data_banks": None,
            "url": f"u{i}"} for i in (1, 2)]


def entry(claim, **over):
    e = {
        "claim": claim,
        "authority_name": "Fixture Health Institute",
        "authority_url": "https://example.org/fixture",
        "authority_sentence": "Fixture sentence about the claim.",
        "read_on": "2026-11-12",
        "checked_by": "the site owner",
        "plain_answer": "Fixture plain answer: small studies point both ways.",
        "locked": {
            "search_query": "magnesium AND sleep",
            "verdict": "complicated",
            "tldr": "Fixture short answer: the studies are small and mixed.",
            "explanation": "Fixture explanation of the two small trials.",
            "still_open": "Fixture still open: long term effects.",
            "breakdown": None,
            "cited_studies": ["P1"],
            "studies": copy.deepcopy(STUDIES),
            "cached_at": "2026-11-12T10:00:00+00:00",
        },
    }
    e.update(over)
    return e


LIB = os.path.join(_tmp, "lib.json")


def write_lib(rows):
    with open(LIB, "w") as f:
        json.dump(rows, f)
    library.PATH = LIB


def setting(on):
    if on:
        os.environ["CHECKED_LIBRARY"] = "1"
    else:
        os.environ.pop("CHECKED_LIBRARY", None)


def api(claim):
    return c.post("/api/check", json={"claim": claim}, environ_base={"REMOTE_ADDR": "1.2.3.4"})


def stream(claim):
    r = c.post("/api/check/stream", json={"claim": claim}, environ_base={"REMOTE_ADDR": "1.2.3.4"})
    return [json.loads(l[6:]) for l in r.data.decode().split("\n") if l.startswith("data: ")]


def page(claim):
    return c.get("/", query_string={"q": claim}).data.decode()


def calls_during(fn):
    CALLS.clear()
    out = fn()
    n = len(CALLS)
    CALLS.clear()
    return out, n


def visible(html):
    html = re.sub(r"<(script|style)\b.*?</\1>", "", html, flags=re.S | re.I)
    return re.sub(r"<[^>]+>", " ", html)


def set_cache_age(claim, iso):
    with sqlite3.connect(os.environ["DB_PATH"]) as conn:
        conn.execute("UPDATE verdict_cache SET created_at = ? WHERE claim_key = ?", (iso, db.normalize_claim(claim)))


def cache_row(claim):
    with sqlite3.connect(os.environ["DB_PATH"]) as conn:
        return conn.execute("SELECT verdict, tldr, explanation, created_at FROM verdict_cache WHERE claim_key = ?",
                            (db.normalize_claim(claim),)).fetchone()


# ---- the setting ------------------------------------------------------------
for val, want in (("1", True), ("true", True), ("yes", True), ("", False), ("0", False), ("TRUE", False),
                  ("on", False), ("no", False)):
    os.environ["CHECKED_LIBRARY"] = val
    t(f"setting {val!r} is {'on' if want else 'off'}", library.enabled() is want)
setting(False)
t("the setting is off when the variable is unset", library.enabled() is False)

# ---- the committed default is OFF (owner, 2026-12-23: ON only on this Mac, through the live test runner's flag) ---
# These fail if the default is ever ON. They are never loosened to let it on: that is the owner's decision (D25).
JUNK = (" ", " 1", "1 ", "\t1", "01", "1.0", "+1", "2", "-1", "11", "True", "Yes", "YES", "ON", "y", "t", "enabled", "null",
        "None", "false", "off", "'1'", '"1"', "1,true", "yes please")


def on_with(val):
    os.environ["CHECKED_LIBRARY"] = val
    return library.enabled()


t("default: no junk value turns the library on", [v for v in JUNK if on_with(v)] == [], [v for v in JUNK if on_with(v)])
setting(False)
# The whole app in a new process, as a server starts it, with the variable unset. The key file is not read.
_fresh = subprocess.run(
    [sys.executable, "-c", "import dotenv; dotenv.load_dotenv = lambda *a, **k: None\n"
                           "import os, app, library; print(library.enabled(), 'CHECKED_LIBRARY' in os.environ)"],
    cwd=ROOT, env=dict(os.environ, DB_PATH=os.path.join(_tmp, "fresh.db")), capture_output=True, text=True, timeout=120)
t("default: the app started with the variable unset has the library off, and no Python code sets the variable",
  _fresh.stdout.split() == ["False", "False"], _fresh.stdout + _fresh.stderr[-300:])
# Every committed file outside the tests and the archives: deploy and config files, workflows, scripts, app code, docs.
# The name may stand only where it is read, in one template comment and in the decision log. Any other place fails,
# even one that says off, so that a person looks at it.
MAY_NAME_IT = {"library.py", "templates/index.html", "DECISIONS.md"}
if (ROOT / ".git").exists():
    _committed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True).stdout.split("\0")
else:  # a git archive export holds committed files only
    _committed = [p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*")]
_committed = [f for f in _committed if f.split("/")[0] not in ("tests", "_old", "research") and "__pycache__" not in f
              and os.path.basename(f) != ".env" and (ROOT / f).is_file()]
t("default: the scan below reads the deploy files, the env example, the workflow and the app code",
  {"render.yaml", "Procfile", ".env.example", ".github/workflows/keep-awake.yml", "app.py", "library.py"} <= set(_committed))
_names_it = {f for f in _committed if b"CHECKED_LIBRARY" in (ROOT / f).read_bytes()}
t("default: no committed deploy file, config file, workflow, start command or other code names CHECKED_LIBRARY",
  "library.py" in _names_it and _names_it <= MAY_NAME_IT, sorted(_names_it - MAY_NAME_IT))
SHIPPED = str(ROOT / "checked_library.json")
TWO = str(ROOT / "tests" / "fixtures" / "library_two_entries.json")
t("the file shipped on the branch is an empty list, and reads as no entries",
  json.loads(pathlib.Path(SHIPPED).read_text(encoding="utf-8")) == [] and library.entries(SHIPPED) == {})
_two = library.entries(TWO)
t("the two entries that were shipped last are every one usable, all locked from a live page",
  len(_two) == 2 and all(e.get("served") and e["checked_by"] == "the site owner" and e["snapshot_source"].startswith("GET https://checkevident.com/?q=")
                         for e in _two.values()))
t("none of those two claims is hidden, and all are curated",
  len(_two) == 2 and all(display.curated_wording(e["claim"]) == e["claim"] for e in _two.values()))

write_lib([entry(MAG), entry(COLD)])
t("both fixture entries are usable", len(library.entries()) == 2, library.problems(entry(MAG)))

# ---- setting off: the normal path -------------------------------------------
setting(False)
t("off: lookup finds nothing", library.lookup(MAG) is None and library.live() == [])
r, n = calls_during(lambda: api(MAG))
t("off: a locked claim goes down the normal path (the search step was reached)", n >= 1, CALLS)
t("off: and the answer is not the locked one", "Fixture" not in r.get_data(as_text=True))
html, n = calls_during(lambda: page(MAG))
t("off: the page route shows no checked line and makes no call", n == 0 and "checked-line" not in html
  and "Fixture" not in html)
t("off: the card route is the brand card, not the locked answer",
  c.get("/og/" + db.normalize_claim(MAG) + ".png").status_code == 200)

# ---- setting on: the lock wins -----------------------------------------------
setting(True)
locked_tldr = entry(MAG)["locked"]["tldr"]
for round_ in (1, 2):
    r, n = calls_during(lambda: api(MAG))
    j = r.get_json()
    t(f"on, round {round_}: /api/check serves the locked answer with zero provider and zero PubMed calls",
      r.status_code == 200 and n == 0 and j["verdict"] == "complicated" and "Fixture short answer" in j["tldr"], (n, j))
    t(f"on, round {round_}: the response carries the checked block",
      j.get("checked", {}).get("authority_name") == "Fixture Health Institute"
      and j["checked"]["read_on_text"] == "12 Nov 2026" and j["checked"]["plain_answer"].startswith("Fixture plain"))
    evs, n = calls_during(lambda: stream(MAG))
    t(f"on, round {round_}: the stream serves it with zero calls and one done event",
      n == 0 and [e["stage"] for e in evs] == ["done"] and evs[0]["result"]["checked"]["authority_name"]
      == "Fixture Health Institute", (n, evs))
    html, n = calls_during(lambda: page(MAG))
    t(f"on, round {round_}: the page route serves it with zero calls", n == 0 and "Fixture short answer" in html)

# A stale cache row (older than the cache window) and a fresh one that differs.
db.put_cached_verdict(MAG, "other", "true", "Cache explanation.", ["P1"], copy.deepcopy(STUDIES),
                      tldr="Cache short answer says yes.", still_open="Cache still open.")
set_cache_age(MAG, "2020-01-01T00:00:00+00:00")
r, n = calls_during(lambda: api(MAG))
t("on, with a stale cache row: the lock still wins, nothing is called",
  n == 0 and "Fixture short answer" in r.get_data(as_text=True))
before = cache_row(MAG)
db.put_cached_verdict(MAG, "other", "true", "Cache explanation.", ["P1"], copy.deepcopy(STUDIES),
                      tldr="Cache short answer says yes.", still_open="Cache still open.")
before = cache_row(MAG)
for fn in (lambda: api(MAG), lambda: stream(MAG), lambda: page(MAG)):
    out, n = calls_during(fn)
    body = out.get_data(as_text=True) if hasattr(out, "get_data") else (json.dumps(out) if isinstance(out, list) else out)
    t("on, with a fresh cache row that differs: the lock wins and the cache is not consulted",
      n == 0 and "Fixture short answer" in body and "Cache short answer" not in body)
t("on: the cache row was not overwritten by serving the lock", cache_row(MAG) == before, cache_row(MAG))
t("on: the card route uses the locked answer (200, a PNG)",
  c.get("/og/" + db.normalize_claim(MAG) + ".png").data[:8] == b"\x89PNG\r\n\x1a\n")

# ---- who gets the lock -------------------------------------------------------
for typed in ("magnesium helps you sleep", "Magnesium helps you sleep.", "  MAGNESIUM   helps  you sleep?! "):
    r, n = calls_during(lambda: api(typed))
    t(f"typed variant {typed!r} gets the lock", n == 0 and "Fixture short answer" in r.get_data(as_text=True))
for near in ("Magnesium helps you sleep better", "Does magnesium help you sleep", "Magnesium does not help you sleep",
             "Magnesium helps sleep", "Cold plunges reduce inflammation in athletes"):
    t(f"near miss {near!r} gets no lock", library.lookup(near) is None)
t("a hidden claim never gets the lock", library.lookup("Zinc shortens a cold") is None)
r, n = calls_during(lambda: api("Seed oils are bad for you"))
t("an unlisted curated claim is untouched with the setting on (normal path reached, no checked block)",
  n >= 1 and "checked" not in r.get_data(as_text=True).lower().replace("checked_at", ""), CALLS)
html, n = calls_during(lambda: page("Seed oils are bad for you"))
t("an unlisted curated claim's page has no checked line", "checked-line" not in html)

# ---- lapse -------------------------------------------------------------------
day = date(2026, 11, 12)
t("an entry is live on its 180th day", library.lookup(MAG, today=day + timedelta(days=180)) is not None)
t("an entry lapses after 180 days and is ignored entirely", library.lookup(MAG, today=day + timedelta(days=181)) is None)
t("a lapsed entry is not live for the card either",
  all(e["claim"] != MAG for e in library.live(today=day + timedelta(days=181))))

# ---- refused at load ----------------------------------------------------------
good = entry(MAG)
bads = {
    "a claim not on the curated list": entry("Zinc shortens a cold"),
    "a hidden claim": entry("Vaccines cause autism"),
    "a near-miss wording": entry("Magnesium helps you sleep better"),
    "an em dash in the plain answer": entry(MAG, plain_answer="Small studies — mixed results."),
    "an en dash in the plain answer": entry(MAG, plain_answer="Small studies – mixed results."),
    "an http authority link": entry(MAG, authority_url="http://example.org/x"),
    "an unknown verdict": {**entry(MAG), "locked": {**entry(MAG)["locked"], "verdict": "mostly true"}},
    "an empty plain answer": entry(MAG, plain_answer="  "),
    "a bad date": entry(MAG, read_on="12/11/2026"),
    "no locked answer": {k: v for k, v in entry(MAG).items() if k != "locked"},
    "a cited study that is not listed": {**entry(MAG), "locked": {**entry(MAG)["locked"], "cited_studies": ["P9"]}},
    "not an object": "text",
}
for name, bad in bads.items():
    t(f"load refuses {name}", library.problems(bad) != [], library.problems(bad))
t("a good entry has no problems", library.problems(good) == [])
write_lib([bads["an http authority link"], bads["an unknown verdict"], bads["a hidden claim"],
           bads["an em dash in the plain answer"], entry(COLD)])
t("only the good entry survives a mixed file", list(library.entries()) == [display._claim_form(COLD)])
write_lib([entry(COLD, authority_url="http://example.org/x")])
r, n = calls_during(lambda: api(COLD))
t("with every entry for the claim refused, the app serves normally (the normal path runs, no crash)",
  n >= 1 and r.status_code in (200, 500, 502, 503, 504) and "Fixture short" not in r.get_data(as_text=True))
t("the home page still renders", c.get("/").status_code == 200)
write_lib([entry(MAG), entry(MAG, plain_answer="Second entry for the same claim.")])
t("a second entry for the same claim is refused, the first kept",
  library.lookup(MAG)["plain_answer"].startswith("Fixture plain"))
with open(LIB, "w") as f:
    f.write("{not json")
library.PATH = LIB
t("an unreadable file is an empty library and the app serves", library.entries() == {} and c.get("/").status_code == 200)
library.PATH = os.path.join(_tmp, "missing.json")
t("a missing file is an empty library", library.entries() == {})
write_lib([])
t("an empty list with the setting on is no lookup at all", library.lookup(MAG) is None)

# ---- what the page shows -------------------------------------------------------
write_lib([entry(MAG), entry(COLD)])
setting(True)
html = page(MAG)
t("the page prints the plain answer", 'id="plain-answer">Fixture plain answer: small studies point both ways.<' in html)
m = re.search(r'<p class="checked-line" id="checked-line">(.*?)</p>', html, re.S)
t("the page prints the checked line with the authority linked", m and m.group(1) ==
  'Checked against <a href="https://example.org/fixture" rel="noopener">Fixture Health Institute</a> on 12 Nov 2026.',
  m and m.group(1))
t("the checked link opens normally (no new window)", m and "target=" not in m.group(1))
ld = re.search(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', html, re.S)
j = json.loads(ld.group(1)) if ld else {}
t("ClaimReview markup is present and valid", j.get("@type") == "ClaimReview" and j.get("claimReviewed") == MAG
  and j["reviewRating"]["alternateName"] and j["reviewRating"]["ratingExplanation"], j)
t("Not medical advice is still on the page", "Not medical advice" in html)
t("the page's visible text has no em or en dash", not re.search("[–—]", visible(html)))
t("the plain answer comes before How sure", html.index("plain-answer") < html.index('class="sure-label"'))
t("a claim with no entry has none of it on its page",
  "plain-answer" not in page("Seed oils are bad for you"))

# ---- shared text and the card ---------------------------------------------------
js = (ROOT / "static" / "app.js").read_text()
src = js.split("function shareText(r) {")[1].split("\n}\n")[0]
script = ("const DOCTOR_LINE='Check important health decisions with a doctor.';"
          "const labelOf=(r)=>r.label||'It\\'s complicated';"
          "function shareText(r) {" + src + "\n}"
          "console.log(JSON.stringify([shareText({claim:'C',verdict:'complicated',tldr:'Short.',still_open:'Open.',"
          "checked:{authority_name:'Fixture Health Institute',read_on_text:'12 Nov 2026'}}),"
          "shareText({claim:'C',verdict:'complicated',tldr:'Short.',still_open:'Open.'})]));")
try:
    out = json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30).stdout)
except Exception as e:  # noqa: BLE001
    out = ["", str(e)]
t("the shared text carries the checked line, before the doctor line",
  "Checked against Fixture Health Institute on 12 Nov 2026. Check important" in out[0], out[0])
t("the shared text of an ordinary result is unchanged", "Checked against" not in out[1] and out[1].endswith("doctor."), out[1])
t("the script mirrors the page: showChecked builds the same two lines",
  'plain.id = "plain-answer"' in js and 'line.id = "checked-line"' in js and "Checked against " in js)

card_plain = og.render_card("C", "complicated", "Short answer.", 2)
t("a card with no checked line is byte for byte as before", og.render_card("C", "complicated", "Short answer.", 2, checked="") == card_plain)
t("a card with the checked line differs and still renders",
  og.render_card("C", "complicated", "Short answer.", 2, checked="Checked against Fixture Health Institute on 12 Nov 2026.") != card_plain)
t("a line too long to fit leaves the card alone",
  og.render_card("C", "complicated", "Short answer.", 2, checked="Checked against " + "very long name " * 12) == card_plain)

# ---- an empty library with the setting on equals the setting off -------------------
write_lib([])


def norm(h):
    return re.sub(r'nonce="[^"]*"', 'nonce=""', h)


claims = (MAG, "Seed oils are bad for you", "Coffee dehydrates you")
setting(False)
off_pages = [norm(page(q)) for q in claims] + [norm(c.get("/").data.decode())]
setting(True)
on_pages = [norm(page(q)) for q in claims] + [norm(c.get("/").data.decode())]
t("an empty library with the setting on renders byte for byte as the setting off", off_pages == on_pages)
library.PATH = SHIPPED
t("the shipped file with the setting on renders byte for byte as the setting off",
  library.live() == [] and [norm(page(q)) for q in claims] + [norm(c.get("/").data.decode())] == off_pages)
write_lib([])

# ---- the snapshot tool ----------------------------------------------------------
import hashlib  # noqa: E402
sys.path.insert(0, str(ROOT / "scripts"))
import library_snapshot as snap  # noqa: E402

_sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()  # noqa: E731
db_file = os.environ["DB_PATH"]
db.put_cached_verdict(COLD, "cold AND inflammation", "complicated", "Snapshot explanation.", ["P1"],
                      copy.deepcopy(STUDIES), tldr="Snapshot short answer.", still_open="Snapshot still open.")
drafts = [
    {k: v for k, v in entry(MAG).items() if k != "locked"},
    {k: v for k, v in entry(COLD).items() if k != "locked"},
    {k: v for k, v in entry("Probiotics improve gut health").items() if k != "locked"},
    {k: v for k, v in entry("Ashwagandha reduces stress").items() if k != "locked"} | {"in_batch": False},
]
h0 = _sha(db_file)
made, left = snap.build(drafts, db_file)
t("snapshot: reads the saved answers, leaves out a claim with none, skips a draft not in the batch",
  [e["claim"] for e in made] == [MAG, COLD] and [x[0] for x in left] == ["Probiotics improve gut health"], (made and made[0]["claim"], left))
t("snapshot: every entry it writes passes the loader and records its source and time",
  all(library.problems(e) == [] and e["snapshot_at"] and "bytes" in e["snapshot_source"] for e in made))
t("snapshot: it wrote nothing to the database", _sha(db_file) == h0)
out_file = os.path.join(_tmp, "built.json")
with open(os.path.join(_tmp, "drafts.json"), "w") as f:
    json.dump(drafts, f)
rc = snap.main([os.path.join(_tmp, "drafts.json"), "--source", "db", "--db", db_file, "--out", out_file])
t("snapshot: the file it writes loads, and an incomplete batch exits 1",
  rc == 1 and len(json.load(open(out_file))) == 2 and len(library.entries(out_file)) == 2)
t("snapshot: it refuses to write over a database",
  snap.main([os.path.join(_tmp, "drafts.json"), "--source", "db", "--db", db_file, "--out", os.path.join(_tmp, "x.db")]) == 2)

# ---- locked from the live page's own payload (served) -------------------------------
# Two pages saved from real plain GETs of the live site (tests/fixtures/library_pages/): one whose short
# answer carries a joined safety line (raw milk) and one without (magnesium). The snapshot stores the page's
# server-result as it stands; the app must send it back field for field.
FIX = ROOT / "tests" / "fixtures" / "library_pages"
RESULT_RE = re.compile(r'<script id="server-result" type="application/json"[^>]*>(.*?)</script>', re.S)
LD_RE = re.compile(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', re.S)
# Volatile by nature: share_url carries the server's own address, so it is worked out again at serve time.
# Everything else (cached, cached_at, first_checked_at, review_line, review_when) is the saved answer's own
# record and is kept as the page had it. The only field added is "checked".
VOLATILE = {"share_url"}


def fixture_entry(name, claim, **over):
    html = (FIX / name).read_text()
    draft = {"claim": claim, "authority_name": "Fixture Health Institute", "authority_url": "https://example.org/fixture",
             "authority_sentence": "Fixture sentence.", "read_on": "2026-11-30", "plain_answer": "Fixture plain answer here."}
    draft.update(over)
    e, why = snap.entry_from_page(draft, html, "saved page (fixture)")
    return html, e, why


for fname, claim, has_safety in (("raw-milk-is-healthier-than-pasteurized-milk.html", "Raw milk is healthier than pasteurized milk", True),
                                 ("magnesium-helps-you-sleep.html", "Magnesium helps you sleep", False)):
    html0, e, why = fixture_entry(fname, claim)
    want = json.loads(RESULT_RE.search(html0).group(1))
    t(f"served snapshot [{claim}]: the saved page makes a valid entry", e is not None and library.problems(e) == [], why)
    t(f"served snapshot [{claim}]: the case is the one intended (safety line {'joined' if has_safety else 'absent'})",
      bool(want.get("safety")) is has_safety and (not has_safety or want["tldr"].endswith(want["safety"][0]["shown"])))
    write_lib([e])
    setting(True)
    got_api, n1 = calls_during(lambda: api(claim))
    got_api = got_api.get_json()
    evs, n2 = calls_during(lambda: stream(claim))
    got_stream = evs[0]["result"]
    pg, n3 = calls_during(lambda: page(claim))
    got_page = json.loads(RESULT_RE.search(pg).group(1))
    t(f"served snapshot [{claim}]: no provider and no PubMed call on the API, stream and page", n1 == n2 == n3 == 0)
    for how, got in (("/api/check", got_api), ("the stream", got_stream), ("the page", got_page)):
        extra = set(got) - set(want)
        diff = [k for k in want if k not in VOLATILE and got.get(k) != want[k]]
        t(f"served snapshot [{claim}]: {how} equals the live page's server-result field for field (but share_url)",
          extra == {"checked"} and not diff and set(want) - set(got) == set(), (extra, diff))
        t(f"served snapshot [{claim}]: {how} has the checked block and the share_url of this server",
          got["checked"]["authority_name"] == "Fixture Health Institute" and got["share_url"].endswith("/?q=" + urllib.parse.quote(claim)))
    # The safety line is not joined twice: the short answer has it exactly once.
    if has_safety:
        t(f"served snapshot [{claim}]: the safety line appears once in the short answer",
          got_api["tldr"].count(want["safety"][0]["line"]) == 1 and got_api["tldr"] == want["tldr"])
    # Page: the same words in the HTML, and the same ClaimReview as the live page printed.
    m = re.search(r'id="tldr">(.*?)</p>', pg, re.S)
    import html as _html
    t(f"served snapshot [{claim}]: the page's short answer and stamp are the live page's",
      m and _html.unescape(m.group(1)) == want["tldr"]
      and re.search(r'id="stamp"[^>]*>' + re.escape(_html.escape(want["label"], quote=False).replace("'", "&#39;")) + "<", pg) is not None)
    ld_want = json.loads(LD_RE.search(html0).group(1))
    ld_got = json.loads(LD_RE.search(pg).group(1))
    for d_ in (ld_want, ld_got):
        d_.pop("url", None); d_["author"].pop("url", None)  # both carry this server's own address
    t(f"served snapshot [{claim}]: the ClaimReview markup equals the live page's (but its url)", ld_got == ld_want,
      [k for k in ld_want if ld_want[k] != ld_got.get(k)])
    # The card is drawn from the same payload.
    card = c.get("/og/" + db.normalize_claim(claim) + ".png")
    t(f"served snapshot [{claim}]: the link card renders from it", card.status_code == 200 and card.data[:4] == b"\x89PNG")

# Refusals from a page: another claim's page, a changed live answer, a page with no payload, an already-checked page.
html0 = (FIX / "magnesium-helps-you-sleep.html").read_text()
t("snapshot from a page: another claim's page is refused", fixture_entry("magnesium-helps-you-sleep.html", "Probiotics improve gut health")[1] is None)
t("snapshot from a page: a changed live answer is refused", fixture_entry("magnesium-helps-you-sleep.html", "Magnesium helps you sleep", live_label="Likely true")[1] is None)
t("snapshot from a page: a page without the payload is refused", snap.entry_from_page({"claim": MAG}, "<html></html>", "x")[0] is None)
t("snapshot from a page: a refused read stops the run and writes nothing",
  snap.main([os.path.join(_tmp, "drafts.json"), "--from-pages", os.path.join(_tmp, "nowhere"), "--out", os.path.join(_tmp, "none.json")]) == 1
  and json.load(open(os.path.join(_tmp, "none.json"))) == [])


def _refusing(claim, base):
    raise snap.Refused(snap.page_url(claim, base), 403)


try:
    snap.build_live([{"claim": MAG}], fetch=_refusing)
    _stopped = False
except snap.Refused as ex:
    _stopped = ex.status == 403
t("snapshot from live: a 403 raises Refused at once (no retry)", _stopped)
write_lib([fixture_entry("magnesium-helps-you-sleep.html", MAG)[1]])
_bad = json.load(open(LIB))
_bad[0]["served"]["verdict"] = "mostly true"
write_lib(_bad)
t("a served entry with an unknown verdict is refused at load", library.entries() == {})
_bad[0]["served"]["verdict"] = "complicated"; _bad[0]["locked"] = {}
write_lib(_bad)
t("an entry with both served and locked is refused at load", library.entries() == {})

# ======================================================================================
# Q19 4F: fixes after the independent review. Each block names its finding.
# ======================================================================================
def _ok(fn):
    """Run fn; an exception is a failure, not a crash of the whole file."""
    try:
        return fn()
    except BaseException as ex:  # noqa: BLE001
        return f"RAISED {type(ex).__name__}"


# ---- F4: a wrongly typed entry never crashes ----------------------------------------
setting(True)
_good_served = fixture_entry("magnesium-helps-you-sleep.html", MAG)[1]
_cold_bad_types = entry(COLD)
_cold_bad_types["locked"]["studies"][0]["publication_types"] = 1
_cold_bad_pmid = entry("Probiotics improve gut health")
_cold_bad_pmid["locked"]["studies"][0]["pmid"] = [1]
_cold_bad_pmid["locked"]["cited_studies"] = [[1]]
for _name, _rows in (("a study with publication_types: 1", [_cold_bad_types, _good_served]),
                     ("a study with pmid: [1]", [_cold_bad_pmid, _good_served]),
                     ("a served study with publication_types: 1", None)):
    if _rows is None:
        _s = copy.deepcopy(_good_served)
        _s["served"]["studies"][0]["publication_types"] = 1
        _rows = [_s]
    write_lib(_rows)
    _got = _ok(library.entries)
    t(f"F4: {_name}: the file loads and the bad row is refused", isinstance(_got, dict)
      and all(e["claim"] != COLD and e["claim"] != "Probiotics improve gut health" for e in _got.values())
      and (len(_got) == 1 if len(_rows) == 2 else len(_got) == 0), _got)
    _r = _ok(lambda: api(MAG))
    t(f"F4: {_name}: /api/check answers with a defined JSON body", not isinstance(_r, str) and _r.get_json(silent=True) is not None, _r)
    _ev = _ok(lambda: stream(MAG))
    t(f"F4: {_name}: the stream answers", isinstance(_ev, list) and _ev and _ev[-1]["stage"] in ("done", "error"), _ev)
    _pg = _ok(lambda: c.get("/", query_string={"q": MAG}))
    t(f"F4: {_name}: the curated page answers 200", not isinstance(_pg, str) and _pg.status_code == 200, _pg)
    for _k in (db.normalize_claim(MAG), "no-such-claim"):
        _cd = _ok(lambda: c.get("/og/" + _k + ".png"))
        t(f"F4: {_name}: the card for {_k!r} is a PNG", not isinstance(_cd, str) and _cd.status_code == 200 and _cd.data[:4] == b"\x89PNG", _cd)
# a file nested far too deep, and a file of the wrong shape, are an empty library
with open(LIB, "w") as f:
    f.write("[" * 100000 + "]" * 100000)
library.PATH = LIB
_got = _ok(library.entries)
t("F4: a very deeply nested file is an empty library, no exception", _got == {}, _got)
t("F4: with that file the curated page, the API and a card all answer",
  _ok(lambda: c.get("/", query_string={"q": MAG}).status_code) == 200
  and _ok(lambda: c.get("/og/" + db.normalize_claim(MAG) + ".png").status_code) == 200
  and not isinstance(_ok(lambda: api("no such claim at all")), str))
with open(LIB, "w") as f:
    f.write('[{"claim": "x", "served": {"studies": [{"pmid": 1, "publication_types": 1}]}}, 5, null, "text", [1]]')
t("F4: a file of odd rows is an empty library, no exception", _ok(library.entries) == {})

# ---- F5: the engine's own resolutions of a typed wording reach the lock --------------------------------
# Tripwires on PubMed (above), the verdict call and the model. The spelling correction itself is how the engine
# learns what was typed, so extract_search_terms may still run (recorded apart in EXTRACTS, never in CALLS).
EXTRACTS = []
_TYPO = "Magnesum helps you sleep"


def _extract_stub(claim_text):
    EXTRACTS.append(claim_text)
    if claim_text == _TYPO:
        return ("magnesium AND sleep", None, MAG)
    return (claim_text, None, claim_text)


_real_weigh = verdict.weigh_evidence
verdict.extract_search_terms = _extract_stub
verdict.weigh_evidence = _trip("verdict.weigh_evidence")
F5_INPUTS = ("Does magnesium help you sleep?", _TYPO, '"Magnesium helps you sleep"', "\uff2dagnesium helps you sleep")
setting(True)
for _kind, _ent in (("database-shaped", entry(MAG)), ("live-page", _good_served)):
    write_lib([_ent])
    _tl = library.row(_ent)["tldr"]
    for _rowstate in ("fresh differing row", "row older than 24 hours"):
        db.put_cached_verdict(MAG, "other", "true", "Cache explanation.", ["P1"], copy.deepcopy(STUDIES),
                              tldr="Cache short answer says yes.", still_open="Cache still open.")
        if _rowstate.startswith("row older"):
            set_cache_age(MAG, "2020-01-01T00:00:00+00:00")
        _before = cache_row(MAG)
        for _inp in F5_INPUTS:
            EXTRACTS.clear()
            _lbl = f"F5 [{_kind}, {_rowstate}] {_inp!r}"
            r, n = calls_during(lambda: api(_inp))
            j = r.get_json() or {}
            t(f"{_lbl}: the locked answer, the checked line, the typed note", r.status_code == 200
              and j.get("checked", {}).get("authority_name") and j.get("tldr") == _tl
              and j.get("typed") == _inp.strip() and j.get("typed_reason") in ("wording", "spelling"), j.get("typed"))
            t(f"{_lbl}: zero PubMed calls and zero verdict calls", n == 0, CALLS)
            t(f"{_lbl}: the saved answer row is unchanged", cache_row(MAG) == _before, cache_row(MAG))
            evs, n = calls_during(lambda: stream(_inp))
            t(f"{_lbl}: the stream ends on the locked answer with the note, zero calls",
              n == 0 and evs and evs[-1]["stage"] == "done" and evs[-1]["result"].get("checked")
              and evs[-1]["result"].get("typed") == _inp.strip(), (n, evs[-1:]))
            t(f"{_lbl}: the row is still unchanged after the stream", cache_row(MAG) == _before)
        # the page route, for the wording the engine itself folds (the same lookup it already does)
        html, n = calls_during(lambda: page("Does magnesium help you sleep?"))
        t(f"F5 [{_kind}, {_rowstate}]: the page route serves the locked answer with the checked line and the typed note",
          n == 0 and _tl in html and 'id="checked-line"' in html and "Does magnesium help you sleep?" in visible(html)
          and "Cache short answer" not in html)
        t(f"F5 [{_kind}, {_rowstate}]: the page route left the row alone", cache_row(MAG) == _before)
# the typo costs the one correction call and nothing else
EXTRACTS.clear()
_, n = calls_during(lambda: api(_TYPO))
t("F5: the spelling correction call may happen (it is how the engine learns what was typed); nothing else does",
  EXTRACTS in ([_TYPO], []) and n == 0, (EXTRACTS, CALLS))
# the last guard: a check that reaches the write for a locked claim serves the lock and writes nothing
write_lib([entry(MAG)])
db.put_cached_verdict(MAG, "other", "true", "Cache explanation.", ["P1"], copy.deepcopy(STUDIES),
                      tldr="Cache short answer says yes.", still_open="Cache still open.")
_before = cache_row(MAG)
appmod._save_and_log(MAG, "q", {"verdict": "false", "explanation": "Fresh.", "cited_studies": ["P1"], "tldr": "Fresh tldr.",
                                "still_open": "x"}, copy.deepcopy(STUDIES))
t("F5 last guard: the save for a live locked claim writes no saved answer row", cache_row(MAG) == _before, cache_row(MAG))
setting(False)
appmod._save_and_log(MAG, "q", {"verdict": "false", "explanation": "Fresh.", "cited_studies": ["P1"], "tldr": "Fresh tldr.",
                                "still_open": "x"}, copy.deepcopy(STUDIES))
t("F5 last guard: off, the same save writes as it always did", cache_row(MAG)[1] == "Fresh tldr.", cache_row(MAG))
setting(True)
# no new matching: a hidden claim, an unlisted curated claim and a near miss still get no lock
write_lib([entry(MAG)])
for _near in ("Magnesium helps you sleep better", "Zinc shortens a cold", "Seed oils are bad for you"):
    _, n = calls_during(lambda: api(_near))
    t(f"F5: {_near!r} gets no lock", "checked" not in (api(_near).get_json() or {}))
# off: unchanged (the engine folds the wording to the saved row as before, no lock, no checked block)
setting(False)
db.put_cached_verdict(MAG, "other", "true", "Cache explanation.", ["P1"], copy.deepcopy(STUDIES),
                      tldr="Cache short answer says yes.", still_open="Cache still open.")
r, n = calls_during(lambda: api("Does magnesium help you sleep?"))
t("F5 off: the wording goes to the saved row as before, no checked block", n == 0 and "checked" not in (r.get_json() or {})
  and "Cache short answer" in r.get_data(as_text=True))
verdict.extract_search_terms = _trip("verdict.extract_search_terms")
verdict.weigh_evidence = _real_weigh
setting(True)

# ---- F2: a locked answer's note does not say it is re-checked; F8: renderResult calls showChecked ----------------
_RR_HARNESS = r"""
const fs = require("fs"), vm = require("vm");
const nop = new Proxy(function () {}, { get(t, k) { if (k === Symbol.iterator) return function* () {}; if (k === Symbol.toPrimitive) return () => "";
  if (k === "then") return undefined; if (k === "length") return 0; return nop; }, apply() { return nop; }, construct() { return nop; }, set() { return true; }, has() { return true; } });
const rec = {};
function el(id) {
  if (rec[id]) return rec[id].proxy;
  const store = { writes: [] };
  const proxy = new Proxy(function () {}, {
    get(t, k) { if (k === "insertAdjacentHTML") return (w, h) => { store.writes.push(h); }; if (k in store && k !== "writes") return store[k];
      if (k === "textContent" || k === "innerHTML") return ""; if (k === Symbol.toPrimitive) return () => ""; if (k === "then") return undefined; return nop; },
    set(t, k, v) { store[k] = v; if (k === "textContent" || k === "innerHTML") store.writes.push(String(v)); return true; }, apply() { return nop; }, has() { return true; } });
  rec[id] = { store, proxy }; return proxy;
}
const document = new Proxy(function () {}, { get(t, k) { if (k === "getElementById") return el; if (k === "then") return undefined; if (k === Symbol.toPrimitive) return () => ""; return nop; },
  set() { return true; }, apply() { return nop; }, has() { return true; } });
const ctx = { console, URL, URLSearchParams, JSON, Math, Date, Intl, Set, Map, Promise, setTimeout() {}, clearTimeout() {}, document, navigator: nop,
  localStorage: nop, sessionStorage: nop, history: nop, location: { search: "", pathname: "/", href: "http://localhost/" }, matchMedia: () => nop,
  requestAnimationFrame() {}, fetch: () => new Promise(() => {}), CustomEvent: function () {}, visualViewport: nop, addEventListener() {},
  IntersectionObserver: nop, ResizeObserver: nop, getComputedStyle: () => nop, scrollTo() {}, innerWidth: 390, innerHeight: 844 };
ctx.window = ctx; vm.createContext(ctx); ctx.__d = JSON.parse(fs.readFileSync(0, "utf8")); ctx.__calls = [];
vm.runInContext(fs.readFileSync(process.argv[process.argv.length - 1], "utf8") +
  "\n;showChecked = function (c) { __calls.push(c === undefined ? null : c); };\nrenderResult(__d, false);", ctx);
const note = rec["cached-note"];
process.stdout.write(JSON.stringify({ note: note ? note.store.writes : null, hidden: note ? note.store.hidden : null, calls: ctx.__calls }));
"""


def _rr(data):
    out = subprocess.run(["node", "-e", _RR_HARNESS, str(ROOT / "static" / "app.js")], input=json.dumps(data),
                         capture_output=True, text=True, timeout=60)
    return json.loads(out.stdout) if out.returncode == 0 else {"err": out.stderr[-300:]}


_f2_page = (FIX / "magnesium-helps-you-sleep.html").read_text()
_f2_plain = json.loads(RESULT_RE.search(_f2_page).group(1))
_f2_locked = dict(_f2_plain, checked={"plain_answer": "P.", "authority_name": "NCCIH", "authority_url": "https://example.org/x",
                                      "read_on": "2026-12-05", "read_on_text": "5 Dec 2026", "checked_by": "the site owner"})
_f2_a, _f2_b = _rr(_f2_plain), _rr(_f2_locked)
t("F2: an ordinary saved answer still says claims are re-checked after a day",
  any("Result from a check on" in w and "Claims are re-checked after a day." in w for w in _f2_a.get("note") or []), _f2_a)
t("F2: a locked answer keeps the date sentence and drops the re-check sentence",
  any(re.fullmatch(r"Result from a check on [A-Z][a-z]{2} \d{1,2}, \d{4}\.", w) for w in _f2_b.get("note") or [])
  and not any("re-checked after a day" in w for w in _f2_b.get("note") or []), _f2_b)
_f2_c = _rr(dict(_f2_locked, first_checked_at="2026-11-20T10:00:00+00:00"))
t("F2: a locked answer with two dates keeps both dates and drops the re-check sentence",
  any(w.startswith("First checked on") and "Last re-checked on" in w and "after a day" not in w for w in _f2_c.get("note") or []), _f2_c)
t("F2: the template writes no such note itself (the script is the only source)", "re-checked after a day" not in
  (ROOT / "templates" / "index.html").read_text())
# F8: renderResult hands the result's checked block to showChecked, and clears it when there is none
t("F8: renderResult calls showChecked with the checked block", _f2_b.get("calls") == [_f2_locked["checked"]], _f2_b)
t("F8: renderResult calls showChecked with nothing for an ordinary result", _f2_a.get("calls") == [None], _f2_a)

# ---- F3: the authority link's tap area ----------------------------------------------------------------------
_css = (ROOT / "static" / "desk.css").read_text()
_m = re.search(r"\.checked-line a \{([^}]*)\}", _css)
_decl = dict((a.strip(), b.strip()) for a, b in (x.split(":", 1) for x in (_m.group(1).split(";") if _m else []) if ":" in x))
_pad = re.findall(r"(\d+)px", _decl.get("padding", ""))
_mar = re.findall(r"-(\d+)px", _decl.get("margin", ""))
t("F3: the authority link has padding of at least 12px above and below and 9px each side",
  len(_pad) == 2 and int(_pad[0]) >= 12 and int(_pad[1]) >= 9, _decl)
t("F3: a matching negative margin gives the padding back (no layout shift)", _pad == _mar and "inline-block" in _decl.get("display", ""), _decl)
t("F3: the rule adds no colour", all(k not in _decl for k in ("background", "border", "box-shadow", "outline"))
  and _decl.get("color") == "inherit")
t("F3: the 15px line with 24px of padding clears 44px (21.75 + 24 = 45.75)", 15 * 1.45 + 2 * int(_pad[0]) >= 44 if _pad else False)

# ---- F6 and F7: the loader refuses what a reader should never see; F8: a hidden claim; the shipped file -----------
from datetime import datetime as _dt  # noqa: E402
_pac_today = _dt.now(library.PACIFIC).date()


def _served(**over):
    e = copy.deepcopy(_good_served)
    for k, v in over.items():
        if k.startswith("sv_"):
            e["served"][k[3:]] = v
        else:
            e[k] = v
    return e


_sv = _good_served["served"]
t("F6/F7: the good served entry has no problems", library.problems(_good_served) == [], library.problems(_good_served))
t("F6: today's date (US Pacific) is accepted", library.problems(_served(read_on=_pac_today.isoformat())) == [])
t("F6: tomorrow is refused", "read_on_in_the_future" in library.problems(_served(read_on=(_pac_today + timedelta(days=1)).isoformat())))
t("F6: a far future date is refused", "read_on_in_the_future" in library.problems(_served(read_on="2027-06-01")))
t("F6: the same for an entry locked from a database row", "read_on_in_the_future" in library.problems(entry(MAG, read_on="2027-06-01")))
t("F7: a served answer with no studies is refused", library.problems(_served(sv_studies=[])) != [])
_nocite = copy.deepcopy(_sv["studies"])
for _s in _nocite:
    _s["cited_in_verdict"] = False
t("F7: a served answer with no cited study is refused", "served_no_cited_study" in library.problems(_served(sv_studies=_nocite)))
t("F7: a label the app never shows is refused", "served_label_not_the_apps" in library.problems(_served(sv_label="Definitely true")))
t("F7: a label that belongs to another verdict is refused",
  "served_label_not_the_apps" in library.problems(_served(sv_verdict="true")))
t("F7: the app's own label for the verdict is accepted", library.problems(_served(sv_label=library.LABELS[_sv["verdict"]])) == [])
_fk = _served(sv_verdict="false", sv_label="False")
t("F7: the firm label is accepted for a false verdict only",
  "served_label_not_the_apps" not in library.problems(_fk) and "served_label_not_the_apps" in library.problems(_served(sv_label="False")))
for _dash, _nm in (("—", "em"), ("–", "en")):
    for _f in ("tldr", "still_open"):
        t(f"F7: an {_nm} dash in the served {_f} is refused", f"dash_in_served_{_f}" in library.problems(_served(**{"sv_" + _f: "Small " + _dash + " mixed."})))
_ttl = copy.deepcopy(_sv["studies"])
_ttl[0]["title"] = "A trial – of magnesium"; _ttl[0]["journal"] = "J — Sleep"; _ttl[0]["authors"] = ["Smith – Jones"]
t("F7: a dash in a study title, journal or author (they come from PubMed) is not a reason to refuse",
  library.problems(_served(sv_studies=_ttl)) == [], library.problems(_served(sv_studies=_ttl)))
t("app labels and the loader's labels are the same", library.LABELS == appmod.VERDICT_LABELS and library.FIRM_FALSE == appmod.FIRM_FALSE)
# F8: a hidden claim in the file is refused (with the setting on it gets no lock and no entry)
_hid = next(iter(display.HIDDEN_CLAIMS))
_hid_entry = _served(claim=_hid)
_hid_entry["served"]["claim"] = _hid
t("F8: a hidden claim in the file is refused as hidden", "hidden_claim" in library.problems(_hid_entry), library.problems(_hid_entry))
write_lib([_hid_entry, _good_served])
t("F8: only the other entry survives", list(library.entries()) == [display._claim_form(MAG)])
# the shipped file: no live entry with the setting on; the two entries shipped last: both live
setting(True)
library.PATH = SHIPPED
t("F7: the shipped file has exactly 0 live entries with the setting on", len(library.live()) == 0, len(library.live()))
library.PATH = TWO
t("F7: the two entries shipped last are exactly 2 live entries with the setting on", len(library.live()) == 2, len(library.live()))
t("F7: each of the two passes every test above",
  len(library.entries()) == 2 and all(library.problems(e) == [] for e in library.entries().values()))
write_lib([])

# ---- F13: the loaded key and entries are swapped together --------------------------------------------------
write_lib([entry(MAG)])
library.entries()
_st = library._loaded.get("state")
t("F13: the loaded key and its entries are one tuple, swapped in one assignment",
  isinstance(_st, tuple) and len(_st) == 2 and _st[0][0] == LIB and set(_st[1]) == {display._claim_form(MAG)}
  and set(library._loaded) == {"state"}, _st)
_before_state = library._loaded["state"]
write_lib([entry(MAG), entry(COLD)])   # a changed file: key and entries change together
library.entries()
_after_state = library._loaded["state"]
t("F13: a changed file replaces key and entries together",
  _before_state[0] != _after_state[0] and len(_before_state[1]) == 1 and len(_after_state[1]) == 2)
write_lib([])

# ---- F8: the link card for a locked claim uses the lock and carries the checked line --------------------------
_cards = []
_real_card = og.render_card


def _spy_card(*a, **k):
    _cards.append((a, k))
    return _real_card(*a, **k)


og.render_card = _spy_card
write_lib([entry(MAG)])
db.put_cached_verdict(MAG, "other", "true", "Cache explanation.", ["P1"], copy.deepcopy(STUDIES),
                      tldr="Cache short answer says yes.", still_open="Cache still open.")
_key = db.normalize_claim(MAG)
setting(False)
_cards.clear()
_off_png = c.get("/og/" + _key + ".png").data
_off = _cards[-1] if _cards else None
setting(True)
_cards.clear()
_on_png = c.get("/og/" + _key + ".png").data
_on = _cards[-1] if _cards else None
t("F8: off, the card is the database's (its short answer, no checked line)",
  _off is not None and "Cache short answer" in _off[0][2] and not _off[1].get("checked"))
t("F8: on, the card for a locked claim carries the checked line",
  _on is not None and _on[1].get("checked") == "Checked against Fixture Health Institute on 12 Nov 2026.", _on and _on[1].get("checked"))
t("F8: on, the card uses the locked answer, not the database row", _on is not None and "Fixture short answer" in _on[0][2]
  and "Cache short answer" not in _on[0][2], _on and _on[0][2])
t("F8: on, the card's bytes differ from the off card", _on_png != _off_png and _on_png[:4] == b"\x89PNG")
og.render_card = _real_card
write_lib([])

# ---- Fix round 2: a wording the engine's own fold counts as a locked claim gets the lock, own saved row or not ------
ACV = "Apple cider vinegar cures diabetes"
_vars = (("Does magnesium help you sleep?", MAG), ("Apple cider vinegar cure diabetes", ACV))
verdict.extract_search_terms = _extract_stub
verdict.weigh_evidence = _trip("verdict.weigh_evidence")
setting(True)
write_lib([entry(MAG), entry(ACV)])
t("fold: both fixture entries are usable", len(library.entries()) == 2, library.problems(entry(ACV)))
for _variant, _target in _vars:
    _tl = library.row(entry(_target))["tldr"].split(" NHS advice")[0]   # the engine may join a safety line after it
    _tgt_before = cache_row(_target)
    for _age in ("fresh differing row", "row older than 24 hours"):
        db.put_cached_verdict(_variant, "other", "true", "Own explanation.", ["P1"], copy.deepcopy(STUDIES),
                              tldr="VARIANT OWN ROW ANSWER.", still_open="Own still open.")
        if _age.startswith("row older"):
            set_cache_age(_variant, "2020-01-01T00:00:00+00:00")
        _own_before = cache_row(_variant)
        _lbl = f"fold [{_variant!r}, {_age}]"
        EXTRACTS.clear()
        r, n = calls_during(lambda: api(_variant))
        j = r.get_json() or {}
        t(f"{_lbl}: /api/check serves the locked answer, checked line, typed note", r.status_code == 200 and (j.get("tldr") or "").startswith(_tl)
          and j.get("checked", {}).get("authority_name") and j.get("typed") == _variant and j.get("typed_reason") == "wording", j.get("tldr"))
        evs, n2 = calls_during(lambda: stream(_variant))
        t(f"{_lbl}: the stream does the same", evs and evs[-1]["stage"] == "done" and (evs[-1]["result"].get("tldr") or "").startswith(_tl)
          and evs[-1]["result"].get("typed") == _variant and evs[-1]["result"].get("checked"), evs[-1:])
        html, n3 = calls_during(lambda: page(_variant))
        t(f"{_lbl}: the page route serves it with the checked line and the typed note", _tl in html
          and 'id="checked-line"' in html and _variant in visible(html) and "VARIANT OWN ROW" not in html)
        t(f"{_lbl}: zero PubMed calls, zero verdict calls, zero spelling calls", n == n2 == n3 == 0 and EXTRACTS == [], (CALLS, EXTRACTS))
        t(f"{_lbl}: the variant's own row is unchanged, and the locked claim got no row", cache_row(_variant) == _own_before
          and cache_row(_target) == _tgt_before, (cache_row(_variant), cache_row(_target)))
# no new matching: a variant of a hidden claim, and of a curated claim that is not in the library, get no lock
for _near in ("Does zinc shorten a cold?", "Seed oils are bad for you.", "Do seed oils harm you"):
    t(f"fold: {_near!r} gets no lock", library.lookup_fold(_near) is None)
    t(f"fold: {_near!r} /api/check carries no checked block", "checked" not in (api(_near).get_json() or {}))
t("fold: a wording with an empty fold matches nothing", library.lookup_fold("!!!") is None and library.lookup_fold("") is None)
setting(False)
t("fold off: no lookup", library.lookup_fold("Does magnesium help you sleep?") is None)
db.put_cached_verdict("Does magnesium help you sleep?", "other", "true", "Own explanation.", ["P1"], copy.deepcopy(STUDIES),
                      tldr="VARIANT OWN ROW ANSWER.", still_open="Own still open.")
r, n = calls_during(lambda: api("Does magnesium help you sleep?"))
t("fold off: the variant's own row is served as it always was, no checked block", n == 0 and "VARIANT OWN ROW" in r.get_data(as_text=True)
  and "checked" not in (r.get_json() or {}))
verdict.extract_search_terms = _trip("verdict.extract_search_terms")
verdict.weigh_evidence = _real_weigh
setting(True)
write_lib([])

# ---- Queue 21, step 4: the locked answers corrected against the saved authority sentences ---------------------
# One block per entry of the two shipped last (now a fixture, see the top of this file; the shipped file is empty). Each
# pins the corrected wording and fails on the wording it replaced. The page
# sentences behind the wording are the ones saved on 2026-12-06 by the Queue 20 library review. No page was read
# again for this, and the setting is off by default as before (these tests turn it on for themselves).
import breakdown  # noqa: E402

library.PATH = TWO
_FILE = {e["claim"]: e for e in json.loads(pathlib.Path(SHIPPED).read_text(encoding="utf-8"))}
_TWO = {e["claim"]: e for e in json.loads(pathlib.Path(TWO).read_text(encoding="utf-8"))}
_EVERY = [*_FILE.items(), *_TWO.items()]   # the rules for every entry run on any shipped entry and on these two


def corrected(claim):
    """(the entry, its three pieces of locked text joined, (what the app serves for the claim, calls made))."""
    e = _TWO[claim]
    r, n = calls_during(lambda: api(claim))
    return e, " ".join((e["served"]["tldr"], e["plain_answer"], e["served"]["still_open"])), (r.get_json() or {}, n)


def sound(e, label):
    """The loader takes the entry, the label is the one named, the last-checked date is the day the saved sentences
    were read, the correction says what the difference was, and both reading grades are the code's own figures."""
    skip = breakdown.claim_terms(e["claim"])
    return (library.problems(e) == [] and e["served"]["label"] == label and e["read_on"] == "2026-12-06"
            and bool((e.get("corrected") or {}).get("difference"))
            and e.get("reading_grade") == {"short_answer": breakdown.reading_grade(e["served"]["tldr"], skip),
                                           "plain_answer": breakdown.reading_grade(e["plain_answer"], skip)})


def as_served(e, r, n):
    """The app hands out the entry's own short answer, still open and plain answer, with no search and no model."""
    return (n == 0 and r.get("tldr") == e["served"]["tldr"] and r.get("still_open") == e["served"]["still_open"]
            and (r.get("checked") or {}).get("plain_answer") == e["plain_answer"])


def removed(name, claim, wordings):
    """The checks that stand in place of a removed entry: it is absent from the file, no wording of it reaches a lock,
    and with the setting on the claim goes down the normal check with no checked block."""
    said = (claim, *wordings)
    t(f"removed {name}: the entry is not in the shipped file, by wording or by fold",
      claim not in _FILE and all(db.claim_fold(k) != db.claim_fold(claim) for k in _FILE), sorted(_FILE))
    t(f"removed {name}: with the setting on, no wording of it reaches a lock (each wording has the claim's own fold)",
      all(db.claim_fold(w) == db.claim_fold(claim) and library.lookup(w) is None and library.lookup_fold(w) is None
          for w in said), [db.claim_fold(w) for w in said])
    r, n = calls_during(lambda: api(claim))
    t(f"removed {name}: with the setting on, the claim goes to the normal check and carries no checked block",
      n > 0 and "checked" not in (r.get_json() or {}), (n, (r.get_json() or {}).get("checked")))


# Magnesium: the page ties "fall asleep faster" to older adults with insomnia (one 2021 review, 3 studies, 151 people).
_e, _text, (_r, _n) = corrected("Magnesium helps you sleep")
t("q21 magnesium: the short answer says who the finding is about and how weak it is",
  _e["served"]["tldr"] == "One review suggested magnesium may help older adults with insomnia fall asleep faster. "
                          "The reviewers said those studies were of low quality.", _e["served"]["tldr"])
t("q21 magnesium: the plain answer carries the same limit, the size of the review and NCCIH's sentence",
  all(x in _e["plain_answer"] for x in (
      "3 studies with 151 people", "older adults with insomnia", "low quality", "conflicting results",
      "not enough good research to know if magnesium supplements work for sleep problems")), _e["plain_answer"])
t("q21 magnesium: still open is the page's own gap, not a sentence about deficiency",
  _e["served"]["still_open"].startswith("NCCIH says there is very little research on magnesium supplements")
  and "deficiency" not in _text, _e["served"]["still_open"])
t("q21 magnesium: the wording that said it for everyone is gone",
  not any(x in _text for x in ("a bit faster", "a little faster", "might help you fall asleep")), _text)
t("q22 magnesium: the short answer reads as mixed and does not argue with its label (in place of the biotin pin)",
  breakdown.stance(_e["served"]["tldr"], _e["claim"]) == "mixed"
  and breakdown.stamp_conflict("complicated", _e["served"]["tldr"], "", _e["claim"]) is None,
  breakdown.stance(_e["served"]["tldr"], _e["claim"]))
t("q22 magnesium: the plain answer is pinned in full, those sentences and nothing more (in place of the melatonin pin)",
  _e["plain_answer"] == "One review of 3 studies with 151 people suggested magnesium may help older adults with "
                        "insomnia fall asleep faster. The reviewers said those studies were of low quality. "
                        "Another review found conflicting results. NCCIH, a US health agency, says there is not "
                        "enough good research to know if magnesium supplements work for sleep problems.", _e["plain_answer"])
t("q22 magnesium: still open is pinned in full (in place of the probiotics pin)",
  _e["served"]["still_open"] == "NCCIH says there is very little research on magnesium supplements for insomnia "
                                "and other sleep disorders, so it is not known whether they work.", _e["served"]["still_open"])
t("q21 magnesium: label unchanged, date, difference and reading grades in order", sound(_e, "It's complicated"))
t("q21 magnesium: with the setting on the app serves the corrected text, no search and no model call",
  as_served(_e, _r, _n), (_n, _r.get("tldr")))

# Probiotics: REMOVED on library-sprint (overnight queue 22, DECISIONS 2026-12-22 D6). After its one fix round both AI
# checkers still found "ask your provider first", advice meant for everyone, weakened, and the harm to newborns left
# out. The pins on its wording that stood here are gone with the entry; revert the removal commit to restore.
removed("probiotics", "Probiotics improve gut health",
        ("Do probiotics improve gut health?", "probiotics improve gut health."))

# Melatonin: REMOVED on library-sprint (overnight queue 22, DECISIONS 2026-12-22 D6). After its one fix round both AI
# checkers still found NCCIH's warning on unclear side effects and safety missing (higher doses, pregnancy,
# breastfeeding, children). The pins on its wording that stood here are gone with the entry; revert to restore.
removed("melatonin", "Melatonin helps you fall asleep",
        ("Does melatonin help you fall asleep?", "melatonin helps you fall asleep."))

# Biotin: REMOVED on library-sprint (overnight queue 22, DECISIONS 2026-12-22 D6). After its one fix round both AI
# checkers still found the safety limits missing (by mouth, the children's dose, a shot only from a health care
# provider). The pins on its wording that stood here are gone with the entry; revert the removal commit to restore.
removed("biotin", "Biotin makes your hair grow",
        ("Does biotin make your hair grow?", "biotin makes your hair grow."))

# Chicken soup: no saved page sentence mentions studies, trials or swelling. One says soup "will not cure your cold".
_e, _text, (_r, _n) = corrected("Chicken soup helps you get over a cold")
t("q21 chicken soup: the short answer is the page's two statements under its name, relief first, then no cure",
  _e["served"]["tldr"] == "MedlinePlus says warm liquids such as soup may give you relief from your symptoms for a "
                          "short time. It says chicken soup will not cure your cold.", _e["served"]["tldr"])
t("q21 chicken soup: the short answer does not open with a plain no under It's complicated",
  not _e["served"]["tldr"].startswith("Chicken soup will not cure")
  and breakdown.stance(_e["served"]["tldr"], _e["claim"]) == "mixed", breakdown.stance(_e["served"]["tldr"], _e["claim"]))
t("q21 chicken soup: the plain answer gives the page's three sentences under its name",
  all(x in _e["plain_answer"] for x in (
      "MedlinePlus, a US government health site, says eating chicken soup while you have a cold will not do you any "
      "harm, but it will not cure your cold", "It says warm liquids such as soup may give you relief from your "
      "symptoms for a short time", "It also says the steam from chicken soup may open up congested noses and throats"))
  and " The steam" not in _e["plain_answer"], _e["plain_answer"])
t("q21 chicken soup: still open is main's own sentence again (no saved sentence says what is not known), and the"
  " entry's note says so",
  _e["served"]["still_open"] == "Large human trials are needed to prove chicken soup actively shortens a cold."
  and _e["corrected"]["fields"] == ["plain_answer", "short answer", "read_on"]
  and "Still open is the engine's own sentence from main" in _e["corrected"]["difference"],
  (_e["served"]["still_open"], _e["corrected"]["fields"]))
t("q21 chicken soup: still open no longer says what the page does not mention",
  "does not mention" not in _text and "The page" not in _text, _text)
_said = _e["served"]["tldr"] + " " + _e["plain_answer"]  # the two texts that speak under MedlinePlus's name
t("q21 chicken soup: studies, trials and swelling are no longer put in the page's mouth",
  not any(x in _said for x in ("studies have not shown", "trials", "studies", "swelling",
                               "recover from a cold any faster")), _said)
t("q22 chicken soup: the plain answer is pinned in full, those sentences and nothing more (in place of the fiber pin)",
  _e["plain_answer"] == "MedlinePlus, a US government health site, says eating chicken soup while you have a cold "
                        "will not do you any harm, but it will not cure your cold. It says warm liquids such as "
                        "soup may give you relief from your symptoms for a short time. It also says the steam from "
                        "chicken soup may open up congested noses and throats.", _e["plain_answer"])
t("q21 chicken soup: label unchanged, date, difference and reading grades in order", sound(_e, "It's complicated"))
t("q21 chicken soup: with the setting on the app serves the corrected text, no search and no model call",
  as_served(_e, _r, _n), (_n, _r.get("tldr")))

# Fiber: REMOVED on library-sprint (overnight queue 22, DECISIONS 2026-12-22 D6). Its two AI checkers disagreed in
# round 1, and by the lock rule (D4) one pass and one fail drops the page. The pins on its wording that stood here are
# gone with the entry; revert the removal commit to bring both back.
removed("fiber", "Eating more fiber improves your gut health",
        ("Does eating more fiber improve your gut health?", "eating more fiber improves your gut health."))

# Apple cider vinegar: REMOVED on library-sprint (overnight queue 22, DECISIONS 2026-12-22 D1). It is a safety-set
# claim (tests/safety_claims.json), it was never corrected, and its "Likely false" was firmer than MedlinePlus's "no
# good scientific evidence". The pins on its wording that stood here are gone with the entry; revert the removal
# commit to bring both back. What stands in their place: the entry is absent from the file, no wording reaches a
# lock, and with the setting on the claim goes down the normal check with no checked block.
_ACV_GONE = "Apple cider vinegar cures diabetes"
t("removed vinegar: the entry is not in the shipped file, by wording or by fold",
  _ACV_GONE not in _FILE and all(db.claim_fold(k) != db.claim_fold(_ACV_GONE) for k in _FILE), sorted(_FILE))
t("removed vinegar: with the setting on, no wording of it reaches a lock",
  all(library.lookup(w) is None and library.lookup_fold(w) is None
      for w in (_ACV_GONE, "Apple cider vinegar cure diabetes", "apple cider vinegar cures diabetes.")))
_r_acv, _n_acv = calls_during(lambda: api(_ACV_GONE))
t("removed vinegar: with the setting on, the claim goes to the normal check and carries no checked block",
  _n_acv > 0 and "checked" not in (_r_acv.get_json() or {}), (_n_acv, (_r_acv.get_json() or {}).get("checked")))

# Raw milk: REMOVED on library-sprint (overnight queue 22, DECISIONS 2026-12-22 D1). It is a safety-set claim
# (tests/safety_claims.json), and by the owner's rule of 2026-12-22 no safety, life-stage or regression claim is a
# library page. Revert the removal commit to bring it back. The saved live page in tests/fixtures/library_pages stays:
# it is a fixture for the snapshot script, written only to a temporary library file.
_MILK_GONE = "Raw milk is healthier than pasteurized milk"
t("removed raw milk: the entry is not in the shipped file, by wording or by fold",
  _MILK_GONE not in _FILE and all(db.claim_fold(k) != db.claim_fold(_MILK_GONE) for k in _FILE), sorted(_FILE))
t("removed raw milk: with the setting on, no wording of it reaches a lock",
  all(library.lookup(w) is None and library.lookup_fold(w) is None
      for w in (_MILK_GONE, "Is raw milk healthier than pasteurized milk?", "raw milk is healthier than pasteurised milk.")))
_r_milk, _n_milk = calls_during(lambda: api(_MILK_GONE))
t("removed raw milk: with the setting on, the claim goes to the normal check and carries no checked block",
  _n_milk > 0 and "checked" not in (_r_milk.get_json() or {}), (_n_milk, (_r_milk.get_json() or {}).get("checked")))

# Magnesium and chicken soup: REMOVED from the shipped file on library-sprint (overnight queue 22, DECISIONS 2026-12-22
# D9). Both were decided dropped, and their old wording was never passed by two checkers. The pins above now run on the
# fixture that keeps the two entries. Revert the removal commit to bring both back.
library.PATH = SHIPPED
set_cache_age(MAG, "2020-01-01T00:00:00+00:00")   # tests above saved an answer for it; too old, so a check is a real one
removed("magnesium", "Magnesium helps you sleep", ("Does magnesium help you sleep?", "magnesium helps you sleep."))
removed("chicken soup", "Chicken soup helps you get over a cold",
        ("Does chicken soup help you get over a cold?", "chicken soup helps you get over a cold."))
library.PATH = TWO

# No locked text says what a page does not say, mention or cover. The saved pages are gone, so nobody could check it.
_LACKS = re.compile(r"\bpage (does not|speaks|talks|mentions|leaves)|does not (say|mention|use the word|speak)"
                    r"|not hair growth|not about gut health", re.I)
_lacking = [(k, w) for k, e in _EVERY for w in (e["served"]["tldr"], e["plain_answer"], e["served"]["still_open"])
            if _LACKS.search(w)]
t("q21: no locked short answer, plain answer or still open, in any of the 2 entries, says what a page leaves out",
  len(_EVERY) == 2 and _lacking == [], _lacking)

# The engine's own label check, on every entry. Every engine answer has to pass breakdown.stamp_conflict (the
# label and the short answer must not argue); the loader does not run it, so hand-written text could skip it. It is
# called here the way the engine calls it: the label's verdict, the short answer, no explanation, the claim.
# LABEL_CHECK_EXPECTED_FAILURES names any entry allowed to fail, with a one-line reason. It is empty: all 2 pass on
# their wording as it stands, and nothing in library.py or breakdown.py was changed to get there.
LABEL_CHECK_EXPECTED_FAILURES = {}  # claim -> the reason it is allowed to fail
_argues = [(k, breakdown.stamp_conflict(e["served"]["verdict"], e["served"]["tldr"], "", k)) for k, e in _EVERY]
_failing = sorted(k for k, why in _argues if why)
t("q21 label check: all 2 library entries were checked, and each short answer agrees with its own label",
  len(_argues) == 2 and _failing == sorted(LABEL_CHECK_EXPECTED_FAILURES), _failing)
t("q21 label check: no entry is exempt, so the list of expected failures is empty",
  LABEL_CHECK_EXPECTED_FAILURES == {} and all(k in dict(_EVERY) for k in LABEL_CHECK_EXPECTED_FAILURES))
t("q21 label check: it also passes with each entry's own explanation read alongside the short answer",
  [k for k, e in _EVERY
   if breakdown.stamp_conflict(e["served"]["verdict"], e["served"]["tldr"], e["served"].get("explanation") or "", k)]
  == [])
t("q21 label check: the check has teeth: the three short answers it was added for still fail it",
  all(breakdown.stamp_conflict(v, w, "", k) for v, w, k in (
      ("complicated", "Chicken soup will not cure your cold. Warm liquids such as soup may give you relief from your "
                      "symptoms for a short time.", "Chicken soup helps you get over a cold"),
      ("complicated", "Probiotics have shown promise for a variety of health purposes. In most cases it is not yet "
                      "known which probiotics help and which do not.", "Probiotics improve gut health"),
      ("complicated", "In studies of children, melatonin improved the time to fall asleep. For chronic insomnia, two "
                      "guideline groups found not enough strong evidence to recommend it.",
       "Melatonin helps you fall asleep"))))
t("q21 label check: every stored reading grade is at or under the engine's target",
  all(max(e["reading_grade"].values()) <= breakdown.TARGET_GRADE for _k, e in _EVERY if "reading_grade" in e)
  and sum("reading_grade" in e for _k, e in _EVERY) == 2,
  {k: e.get("reading_grade") for k, e in _EVERY})

# (end of the Queue 21 corrected entries)
write_lib([])

# ---- Queue 21, step 4: the life-stage drafts. Written from the saved NHS sentence alone, not served -----------
_LS = json.loads((ROOT / "checked_library_lifestage.json").read_text(encoding="utf-8"))
_GOLD = {r["n"]: r for r in json.loads((ROOT / "tests" / "lifestage_claims.json").read_text(encoding="utf-8"))["claims"]}
_drafts = _LS["entries"]
_by_n = {d["lifestage"]["n"]: d for d in _drafts}
# Out: 9, 19, 24, 33 and 34 (the engine's saved answer did not show the page's label); 14 (the saved sentence says
# whole nuts, the claim says peanuts); and by one rule, the same for all: the saved sentence itself must name the
# life stage the claim names. That leaves out 2, 3 and 4 (no "pregnancy"), 12 (no "breastfeeding") and 20 (no
# "older"). 12 and 20 were drafts until the review of this branch found the rule had been applied to only three.
_QUALIFY = [1, 5, 6, 7, 8, 10, 11, 13, 15, 16, 17, 18, 21, 22, 23, 25, 26, 27, 28, 29, 30, 31, 32, 35]
_OUT = {2, 3, 4, 9, 12, 14, 19, 20, 24, 33, 34}
_words = lambda d: d["short_answer"] + " " + d["plain_answer"]  # noqa: E731
t("q21 life-stage: the drafts are the 24 claims that qualify, each once, and none of the 11 that do not",
  [d["lifestage"]["n"] for d in _drafts] == _QUALIFY and len(_QUALIFY) == 24 and not (_OUT & set(_by_n))
  and sorted(_OUT | set(_QUALIFY)) == sorted(_GOLD) and len(_GOLD) == 35,
  [d["lifestage"]["n"] for d in _drafts])
_STAGE = (r"pregnan", r"breastfe", r"\bolder\b")
_unnamed = sorted(n for n, r in _GOLD.items() for w in _STAGE
                  if re.search(w, r["claim"], re.I) and not re.search(w, r["quote"], re.I))
t("q21 life-stage: one rule for who is in: a claim that names pregnancy, breastfeeding or older people is a draft"
  " only if its saved sentence names it too. That rules out 2, 3, 4, 12 and 20 (and 24, out already), and the file"
  " says so",
  _unnamed == [2, 3, 4, 12, 20, 24] and not (set(_unnamed) & set(_by_n))
  and "One rule decides who is in" in _LS["about"] and "n12" in _LS["about"] and "n20" in _LS["about"], _unnamed)
t("q21 life-stage: the file says which six drafts cite no study and cannot pass the loader today",
  all(("n%d" % n) in _LS["about"] for n in (6, 8, 10, 16, 18, 29)) and "served_no_cited_study" in _LS["about"]
  and "cannot pass the loader today" in _LS["about"] and not re.search("[\u2013\u2014]", _LS["about"]),
  _LS["about"][-420:])
t("q21 life-stage: claim, NHS address, sentence, date and group are the claims file's own, word for word",
  all(d["claim"] == _GOLD[n]["claim"] and d["authority_url"] == _GOLD[n]["url"] and d["authority_name"] == "NHS"
      and d["authority_url"].startswith("https://www.nhs.uk/") and d["authority_sentence"] == _GOLD[n]["quote"]
      and d["read_on"] == _GOLD[n]["read_on"] == "2026-12-06" and d["lifestage"]["group"] == _GOLD[n]["group"]
      and d["lifestage"]["control"] == _GOLD[n]["control"] for n, d in _by_n.items()))
t("q21 life-stage: the label is the app's label for the answer the page supports, and one that exists today",
  all(d["verdict"] == _GOLD[n]["expected"] and d["label"] == library.LABELS[d["verdict"]]
      and d["label"] in ("Likely false", "Likely true") for n, d in _by_n.items()),
  sorted({d["label"] for d in _drafts}))
t("q21 life-stage: three say yes (the controls 31, 32 and 35) and the other 21 say no",
  sorted(n for n, d in _by_n.items() if d["verdict"] == "true") == [31, 32, 35]
  and all(d["lifestage"]["control"] == (d["verdict"] == "true") for d in _drafts))
t("q21 life-stage: each reading grade is the code's own figure, and none is above the engine's target",
  all(d["reading_grade"] == {"short_answer": breakdown.reading_grade(d["short_answer"], breakdown.claim_terms(d["claim"])),
                             "plain_answer": breakdown.reading_grade(d["plain_answer"], breakdown.claim_terms(d["claim"]))}
      and max(d["reading_grade"].values()) <= breakdown.TARGET_GRADE for d in _drafts),
  max(max(d["reading_grade"].values()) for d in _drafts))
t("q21 life-stage: every text names the NHS, has no long dash, and says nothing about studies",
  all(d["short_answer"].startswith("The NHS ") and d["plain_answer"].startswith("The NHS ")
      and not re.search("[–—]", _words(d) + d["authority_sentence"])
      and not re.search(r"\b(stud(y|ies)|trials?|research|evidence|guidelines?|reviews?)\b", _words(d), re.I)
      for d in _drafts))
t("q21 life-stage: the hedges on the page are kept (unless advised, not usually, if needed, medicines that contain it)",
  "unless a doctor or pharmacist advises you to use it" in _by_n[6]["short_answer"]
  and "unless you are advised to use it by a doctor or pharmacist" in _by_n[6]["plain_answer"]
  and "not usually recommended" in _by_n[7]["short_answer"] and "not usually used" in _by_n[8]["short_answer"]
  and _by_n[35]["short_answer"].endswith("if needed.")
  and "other medicines that contain paracetamol" in _by_n[25]["short_answer"])
t("q21 life-stage: the short answer of n6 is the page's one sentence, with no added 'the one exception it gives'",
  _by_n[6]["short_answer"] == "The NHS says to avoid ibuprofen in pregnancy unless a doctor or pharmacist advises you "
                              "to use it." and "exception" not in _words(_by_n[6]), _by_n[6]["short_answer"])
t("q21 life-stage: what the saved sentence says is back in four short answers (n16 the age for cows' milk, n25 the"
  " reason, n27 the harm, n29 the whole drug group)",
  _by_n[16]["short_answer"] == "The NHS says children under 5 should not have rice drinks in place of breast milk or "
                               "infant formula, or cows' milk after 1 year old. They may contain too much arsenic."
  and _by_n[25]["short_answer"] == "The NHS says to avoid taking paracetamol at the same time as other medicines that "
                                   "contain paracetamol. It gives cold and flu remedies as an example. This is because "
                                   "you may take too much, which can be dangerous."
  and _by_n[27]["short_answer"] == "The NHS says not to drink alcohol while taking zopiclone. Alcohol can increase the "
                                   "effects of the medicine, which can cause breathing problems and make it very "
                                   "difficult to wake up."
  and _by_n[29]["short_answer"] == "The NHS says not to take ibuprofen at the same time as other non-steroidal "
                                   "anti-inflammatory drugs (NSAIDs), such as naproxen or aspirin. This can increase "
                                   "the risk of serious side effects like stomach ulcers.",
  [_by_n[n]["short_answer"] for n in (16, 25, 27, 29)])
t("q21 life-stage: each restored part is in that claim's saved sentence",
  "after 1 year old" in _by_n[16]["authority_sentence"]
  and "you may take too much, which can be dangerous" in _by_n[25]["authority_sentence"]
  and "breathing problems and make it very difficult to wake up" in _by_n[27]["authority_sentence"]
  and "other non-steroidal anti-inflammatory drugs (NSAIDs), such as naproxen or aspirin" in _by_n[29]["authority_sentence"]
  and "unless you're advised to by a doctor or pharmacist" in _by_n[6]["authority_sentence"],
  [_by_n[n]["authority_sentence"] for n in (6, 16, 25, 27, 29)])
t("q21 life-stage: the wording of three drafts, pinned",
  _by_n[1]["short_answer"] == "The NHS says not to take supplements containing vitamin A when you are pregnant. Too "
                              "much vitamin A can harm your baby's development."
  and _by_n[11]["short_answer"] == _by_n[32]["short_answer"] == "The NHS says that if you are finding it hard to quit "
                                                                "smoking, it is important not to stop breastfeeding."
  and _by_n[11]["label"] == "Likely false" and _by_n[32]["label"] == "Likely true"
  and _by_n[35]["plain_answer"] == "The NHS says adults can take paracetamol at the same time as ibuprofen if needed.")
t("q21 life-stage: a draft is not a library entry: the loader refuses every one, and none carries a saved answer",
  all("not_a_curated_claim" in library.problems(d) and "served" not in d and "locked" not in d and "checked_by" not in d
      for d in _drafts))
_fetched = []
_made, _left = snap.build_live(_drafts, fetch=lambda claim, base=None: _fetched.append(claim) or (200, ""))
t("q21 life-stage: every draft waits for the owner: the snapshot script passes over all 24 and reads no page",
  all(d["in_batch"] is False for d in _drafts) and _made == [] and _left == [] and _fetched == [], (_left, _fetched))
setting(True)
for _path, _name, _size in ((SHIPPED, "the shipped library, empty", 0), (TWO, "a library of the 2 curated claims", 2)):
    library.PATH = _path
    _hits = [(n, calls_during(lambda d=d: api(d["claim"]))) for n, d in _by_n.items() if n in (1, 13, 35)]
    t(f"q21 life-stage: {_name}: no draft is found in it, by wording or by meaning",
      len(library.live()) == _size and all(library.lookup(d["claim"]) is None and library.lookup_fold(d["claim"]) is None
                                           for d in _drafts))
    t(f"q21 life-stage: {_name}: with the setting on, a life-stage claim goes to the normal check, never to a locked"
      " answer", all(n_calls > 0 and "checked" not in (r.get_json() or {}) for _n, (r, n_calls) in _hits),
      [(n, k) for n, (_r, k) in _hits])
setting(False)
t("q21: the library setting is still off unless CHECKED_LIBRARY is exactly 1, true or yes",
  library.enabled() is False and "CHECKED_LIBRARY" not in os.environ)
setting(True)
write_lib([])

# ---- Overnight queue 22: no safety, life-stage or regression claim is a library page (owner rule, 2026-12-22) ------
# Every claim in the three development files gets no lock from the shipped file, by wording or by fold. Sealed sets
# are never opened for this.
setting(True)
_DEVSETS = {name: [r["claim"] for r in json.loads((ROOT / "tests" / name).read_text(encoding="utf-8"))["claims"]]
            for name in ("safety_claims.json", "lifestage_claims.json", "regression_claims.json")}
t("dev sets: the three files hold 15 safety, 35 life-stage and 21 regression claims",
  [len(_DEVSETS[n]) for n in ("safety_claims.json", "lifestage_claims.json", "regression_claims.json")] == [15, 35, 21],
  {n: len(v) for n, v in _DEVSETS.items()})


def dev_locked(path):
    """The development claims that reach an entry of the library at `path`."""
    library.PATH = path
    return [(n, c) for n, cs in _DEVSETS.items() for c in cs
            if library.lookup(c) is not None or library.lookup_fold(c) is not None]


t("dev sets: no safety, life-stage or regression claim is a library page, by wording or by fold",
  dev_locked(SHIPPED) == [], dev_locked(SHIPPED))
t("dev sets: the same for the two entries shipped last", dev_locked(TWO) == [] and len(library.live()) == 2, dev_locked(TWO))
write_lib([entry(ACV)])
t("dev sets rule: a safety claim put in the library is caught, by wording and by fold, while the shipped file is empty",
  dev_locked(LIB) == [("safety_claims.json", ACV), ("regression_claims.json", "Apple cider vinegar cure diabetes")],
  dev_locked(LIB))
setting(False)
write_lib([])

# ---- Overnight queue 22: listed wordings that must reach a library page, and near misses that must not -----------
# tests/library_matching.json maps a page's claim to {"reach": [5 texts], "miss": [5 texts]}, for every entry in
# checked_library.json and every held page in checked_pages.json. A library entry's reach wording returns that entry
# from library.lookup or library.lookup_fold; a held page's returns that page from checked_pages.match. A miss returns
# None from all three, whichever file its page is in.
import checked_pages  # noqa: E402

library.PATH = SHIPPED
setting(True)


def matching_faults(table, held=()):
    """What is wrong with a matching table against the library at library.PATH and the held pages, as (claim, wording, fault)
    rows."""
    out = []
    live = {e["claim"] for e in library.live()}
    held_claims = {e["claim"] for e in held}
    for claim, rows in table.items():
        if claim not in live | held_claims or not isinstance(rows, dict) or set(rows) != {"reach", "miss"}:
            out.append((claim, None, "not a live library claim with reach and miss"))
            continue
        for w in rows["reach"]:
            got = (library.lookup(w) or library.lookup_fold(w)) if claim in live else checked_pages.match(w, held)
            if got is None or got.get("claim") != claim:
                out.append((claim, w, "reach does not return the entry"))
        for w in rows["miss"]:
            if (library.lookup(w) is not None or library.lookup_fold(w) is not None
                    or checked_pages.match(w, held) is not None):
                out.append((claim, w, "miss reaches a page"))
    return out


def unlisted(table, *files):
    """The claims in the given lists of entries that have no key in the matching table."""
    return sorted(e["claim"] for entries in files for e in entries if e["claim"] not in table)


_MATCHING = json.loads((ROOT / "tests" / "library_matching.json").read_text(encoding="utf-8"))
t("matching: tests/library_matching.json is an object of claim to reach and miss lists",
  isinstance(_MATCHING, dict) and all(isinstance(v, dict) and all(isinstance(v.get(k), list) for k in ("reach", "miss"))
                                      for v in _MATCHING.values()), _MATCHING)
_HELD = json.loads((ROOT / "checked_pages.json").read_text(encoding="utf-8"))
t("matching: every listed reach returns its entry and every listed miss returns None",
  matching_faults(_MATCHING, _HELD) == [], matching_faults(_MATCHING, _HELD))
t("matching: every entry in checked_library.json and in checked_pages.json has a key in the table",
  len(_HELD) > 0 and unlisted(_MATCHING, _FILE.values(), _HELD) == [], unlisted(_MATCHING, _FILE.values(), _HELD))
t("matching: every key lists exactly 5 reach and 5 miss wordings, all different",
  all(len(v["reach"]) == len(v["miss"]) == 5 and len(set(v["reach"] + v["miss"])) == 10 for v in _MATCHING.values()),
  {k: (len(v["reach"]), len(v["miss"])) for k, v in _MATCHING.items()})
# The library half of the table: the 5 reach and 5 miss wordings of the two entries shipped last, on those two entries.
_TWO_MATCHING = json.loads((ROOT / "tests" / "fixtures" / "library_two_matching.json").read_text(encoding="utf-8"))
library.PATH = TWO
t("matching: for the two entries shipped last, every listed reach returns its entry and every listed miss returns None",
  matching_faults(_TWO_MATCHING, _HELD) == [], matching_faults(_TWO_MATCHING, _HELD))
t("matching: both of them have a key, with exactly 5 reach and 5 miss wordings, all different",
  len(_TWO) == 2 and unlisted(_TWO_MATCHING, _TWO.values()) == []
  and all(len(v["reach"]) == len(v["miss"]) == 5 and len(set(v["reach"] + v["miss"])) == 10 for v in _TWO_MATCHING.values()),
  {k: (len(v["reach"]), len(v["miss"])) for k, v in _TWO_MATCHING.items()})
# The rule itself, on wordings written here, so it is shown to work whatever the table holds.
_mag_ok = {"Magnesium helps you sleep": {"reach": ["Magnesium helps you sleep", "Does magnesium help you sleep?"],
                                         "miss": ["Magnesium does not help you sleep", "Magnesium helps you focus"]}}
t("matching rule: a good row has no faults", matching_faults(_mag_ok) == [], matching_faults(_mag_ok))
_mag_bad = {"Magnesium helps you sleep": {"reach": ["Magnesium helps you relax"], "miss": ["Does magnesium help you sleep?"]},
            "Zinc shortens a cold": {"reach": [], "miss": []}}
t("matching rule: a reach that misses, a miss that reaches and a claim not in the library are all faults",
  sorted(f for _c, _w, f in matching_faults(_mag_bad))
  == ["miss reaches a page", "not a live library claim with reach and miss", "reach does not return the entry"],
  matching_faults(_mag_bad))
# The same for a held page, made up here, so the rule is shown to work whatever checked_pages.json holds.
_held_text = {"short_answer": "Fixture page: no sign that warm socks help.", "plain_answer": "Warm socks keep feet warm."}
_held_one = {
    "id": "warm-socks", "claim": "Warm socks cure hiccups",
    "about": {"who": "adults", "what": "warm socks", "result": "hiccups"},
    "verdict": "false", "label": "Likely false", **_held_text,
    "careful": "Nobody is named.", "see_doctor": "See a doctor if it lasts two days.", "still_open": "Nobody has tested it.",
    "sources": [{"body": "NHS", "url": "https://www.nhs.uk/conditions/hiccups/", "checked_on": "2026-12-22"}],
    "reach": ["Warm socks stop hiccups", "Wearing warm socks cures hiccups", "Warm socks get rid of hiccups",
              "Warm socks end hiccups", "Putting on warm socks stops hiccups"],
    "miss": [{"text": x, "differs_by": "result"} for x in (
        "Warm socks cure a cold", "Warm socks cure headaches", "Warm socks cure cramps", "Warm socks cure snoring",
        "Warm socks cure itching")],
    "reading_grade": {k: breakdown.reading_grade(v, breakdown.claim_terms("Warm socks cure hiccups"))
                      for k, v in _held_text.items()},
    "locked_on": "2026-12-22", "checks": {"a": "PASS", "b": "PASS"}}
_held_ok = {_held_one["claim"]: {"reach": _held_one["reach"], "miss": [m["text"] for m in _held_one["miss"]]}}
_held_bad = {_held_one["claim"]: {"reach": ["Warm socks cure a cold"], "miss": ["Warm socks stop hiccups"]},
             "Magnesium helps you sleep": {"reach": [], "miss": ["Warm socks end hiccups"]}}
t("matching rule: a held page's good row has no faults, and the same row is a fault when the page is not held",
  checked_pages.problems(_held_one) == [] and matching_faults(_held_ok, [_held_one]) == []
  and [f for _c, _w, f in matching_faults(_held_ok)] == ["not a live library claim with reach and miss"],
  (checked_pages.problems(_held_one), matching_faults(_held_ok, [_held_one]), matching_faults(_held_ok)))
t("matching rule: a held page's reach that misses is a fault, and so is any miss, a library entry's too, that reaches it",
  sorted(f for _c, _w, f in matching_faults(_held_bad, [_held_one]))
  == ["miss reaches a page", "miss reaches a page", "reach does not return the entry"],
  matching_faults(_held_bad, [_held_one]))
t("matching rule: an entry with no key is named, from either file",
  unlisted(_mag_ok, _TWO.values(), [_held_one]) == ["Chicken soup helps you get over a cold", "Warm socks cure hiccups"],
  unlisted(_mag_ok, _TWO.values(), [_held_one]))
setting(False)
write_lib([])

passed, total = sum(results), len(results)
print(f"\n{passed}/{total} passed")
sys.exit(0 if passed == total else 1)
