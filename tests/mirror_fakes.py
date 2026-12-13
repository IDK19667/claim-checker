"""
The fake search and the fake engine tests/test_mirror.py runs the app with,
and the "before" record: what the app answered, before the mirror was built,
to claims the mirror's gate refuses. tests/test_mirror.py holds today's code
to the same bytes for those claims.

The record (tests/fixtures/mirror_before.json) was made from an export of
commit d6b8305, with this file run as a script and that export as the only
code on the path:

    python tests/mirror_fakes.py <root of the export> tests/fixtures/mirror_before.json

No network, no key, a scratch database.
"""
import copy
import datetime
import json

STUDIES = [{"pmid": "71", "title": "A randomised trial", "journal": "J", "year": "2020", "authors": ["A B"],
            "abstract": "METHODS: 300 adults were randomised. RESULTS: No difference.",
            "publication_types": ["Randomized Controlled Trial"], "url": "https://pubmed.ncbi.nlm.nih.gov/71/"}]
# The same trial with its comparison group named: the low-certainty cap lets
# a "true" that rests on it stand, so a test can see a "Likely true".
STRONG = [dict(STUDIES[0], abstract="METHODS: 300 adults were randomised to the treatment or to placebo. "
                                    "RESULTS: No difference between the groups.")]

# Wordings that deny something where a wrong "Likely true" could hurt. The
# test says which of them the gate must refuse; the record holds them all.
HAZARDS = [
    "You should not stop taking statins",
    "Stopping statins is not dangerous",
    "Vaccines do not work",
    "Vaccines don't cause autism",
    "Sunscreen does not prevent skin cancer",
    "Antibiotics do not cure colds",
    "Chemotherapy does not cure cancer",
    "Chemotherapy does not work",
    "Sushi is not safe during pregnancy",
    "You should not eat any fish during pregnancy",
    "You should not take ibuprofen on an empty stomach",
    "Insulin is not necessary for type 1 diabetes",
    "Measles is not dangerous",
    "Chest pain does not need a doctor",
    "Smoking is not bad for you",
    "Seatbelts do not save lives",
    "Antidepressants do not work",
    "Blood pressure tablets are not necessary",
    "A fever in a baby is not serious",
    "Statins do not prevent heart attacks",
]
# What the fake engine says, per label, about whatever claim it is handed.
ENGINE = {
    "true": "The trials found this to be so.",
    "false": "The trials did not find this.",
    "complicated": "The trials disagree on this.",
    "insufficient": "No trial has tested this.",
}
# Saved answers handed straight to the page builder (app._check_response).
PAGES = [
    ("Apple cider vinegar cures diabetes", "false", "Apple cider vinegar does not cure diabetes.", ["71"]),
    ("Apple cider vinegar cures diabetes", "true", "Apple cider vinegar lowers blood sugar a little.", ["71"]),
    ("Apple cider vinegar does not cure diabetes", "true", "Apple cider vinegar does not cure diabetes.", ["71"]),
    ("Saunas detox your body", "false", "Sweat carries very little of any toxin.", ["71"]),
    ("You should not stop taking statins", "true", "Stopping statins raises the risk of a heart attack.", ["71"]),
    ("Vaccines do not work", "false", "Vaccines prevent the diseases they are given for.", ["71"]),
    ("Coffee stunts your growth", "insufficient", "No trial has tested this.", []),
    ("Turmeric helps joint pain", "complicated", "The trials disagree on this.", ["71"]),
]


class Fakes:
    """The search and the engine, faked at the functions the app calls. Every
    call is recorded with the claim it was made for."""

    def __init__(self):
        self.reset()

    def reset(self):
        """Nothing recorded, and the engine as it starts: "false" on the
        weak trial, every claim understood as typed, nothing failing."""
        self.label, self.tldr, self.answers = "false", ENGINE["false"], {}
        self.terms, self.searched, self.weighed, self.fail = [], [], [], None
        self.studies, self.cited, self.meant = STUDIES, None, {}
        return self

    def say(self, label, tldr=None):
        self.label, self.tldr = label, tldr or ENGINE[label]

    def install(self, appmod):
        import pubmed
        import verdict
        self.real = (pubmed.search_with_fallback, verdict.extract_search_terms, verdict.weigh_evidence,
                     pubmed.retracted_among)

        def terms(claim):
            self.terms.append(claim)
            return ("(thing) AND (help)", "", self.meant.get(claim, claim))

        def search(q, max_results=8, surrogate=""):
            self.searched.append(q)
            return (copy.deepcopy(self.studies), q, False)

        def weigh(claim, studies, query="", surrogate="", retractions=None):
            self.weighed.append(claim)
            if self.fail:
                raise self.fail
            if retractions:
                retractions()
            label, tldr = self.answers.get(claim, (self.label, self.tldr))
            return {"verdict": label, "tldr": tldr, "explanation": "The trial found this (Study 1).",
                    "still_open": "Whether longer trials agree.",
                    "cited_studies": (["71"] if label != "insufficient" else []) if self.cited is None
                    else list(self.cited), "breakdown": None}

        pubmed.search_with_fallback = search
        verdict.extract_search_terms = terms
        verdict.weigh_evidence = weigh
        pubmed.retracted_among = lambda ids: set()
        return self

    def calls(self):
        return len(self.terms), len(self.searched), len(self.weighed)


# The instant a check is stamped with, held still while the record is made
# and read again: the page prints it to the minute.
INSTANT = datetime.datetime(2026, 12, 13, 12, 0, tzinfo=datetime.timezone.utc)
_ip = [0]


def post(client, claim, path="/api/check"):
    """One check from an address of its own, so no test meets another's limit."""
    _ip[0] += 1
    return client.post(path, json={"claim": claim},
                       environ_base={"REMOTE_ADDR": f"10.7.{_ip[0] // 250}.{_ip[0] % 250 + 1}"})


def wipe(db):
    with db.get_conn() as conn:
        for table in ("verdict_cache", "query_cache", "checks"):
            conn.execute(f"DELETE FROM {table}")


def before(appmod, fakes):
    """The record: each HAZARDS wording checked fresh under each engine label
    (the response as the endpoint sends it, as text), and each PAGES row
    through the page builder. The cache is off and the clock on the page is
    held still while it runs, and the tables are emptied after, so nothing
    here reaches a later test."""
    import db
    client = appmod.app.test_client()
    hours, appmod.VERDICT_CACHE_HOURS = appmod.VERDICT_CACHE_HOURS, 0
    instant, appmod._review_instant = appmod._review_instant, lambda cached_at: INSTANT
    out = {"checks": {}, "pages": []}
    try:
        for claim in HAZARDS:
            for label in ENGINE:
                fakes.say(label)
                r = post(client, claim)
                out["checks"][f"{label} | {claim}"] = {"status": r.status_code, "body": r.get_data(as_text=True)}
        for claim, label, tldr, cited in PAGES:
            page = appmod._check_response(claim, "(thing) AND (help)", label, tldr, "The trial found this (Study 1).",
                                          cited, copy.deepcopy(STUDIES), "http://localhost",
                                          still_open="Whether longer trials agree.")
            out["pages"].append(json.dumps(page, sort_keys=True))
    finally:
        appmod.VERDICT_CACHE_HOURS, appmod._review_instant = hours, instant
        wipe(db)
    return out


if __name__ == "__main__":
    import logging
    import os
    import pathlib
    import socket
    import sys
    import tempfile

    root, target = pathlib.Path(sys.argv[1]).resolve(), pathlib.Path(sys.argv[2])
    sys.path.insert(0, str(root))
    for k in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "MISTRAL_API_KEY", "LLM_PROVIDER", "TURSO_DATABASE_URL",
              "TURSO_AUTH_TOKEN", "CHECKED_LIBRARY"):
        os.environ.pop(k, None)
    os.environ["TURSO_DATABASE_URL"] = ""
    os.environ["TURSO_AUTH_TOKEN"] = ""
    os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(prefix="mirror-before-"), "t.db")
    for k in ("RATE_LIMIT_GLOBAL_PER_MINUTE", "RATE_LIMIT_PER_USER", "RATE_LIMIT_GLOBAL_PER_DAY"):
        os.environ[k] = "100000"
    logging.disable(logging.CRITICAL)
    import dotenv
    dotenv.load_dotenv = lambda *a, **k: None

    def _no_network(*a, **k):
        raise OSError("tests/mirror_fakes.py: the record tried to use the network")

    for _name in ("connect", "connect_ex"):
        setattr(socket.socket, _name, _no_network)
    socket.getaddrinfo = _no_network
    import app as appmod
    assert pathlib.Path(appmod.__file__).resolve().parent == root, appmod.__file__
    assert not (root / "mirror.py").exists(), "the record is made from code without the mirror"
    record = before(appmod, Fakes().install(appmod))
    target.write_text(json.dumps({"what": "Answers before the mirror was built (commit d6b8305), "
                                          "made by tests/mirror_fakes.py.", **record}, indent=1) + "\n")
    print(f"{len(record['checks'])} checks and {len(record['pages'])} pages recorded")
