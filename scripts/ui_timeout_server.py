"""
A local copy of the app whose model never answers its verdict call, for
scripts/ui_timeout.mjs. No key, no network, no real PubMed, scratch database.
The limits are short so the page can be watched reaching the server's message.

    TURSO_DATABASE_URL= TURSO_AUTH_TOKEN= PORT=5711 .venv/bin/python scripts/ui_timeout_server.py
"""
import os
import pathlib
import sys
import tempfile
import threading

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
for k in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "LLM_PROVIDER"):
    os.environ.pop(k, None)
os.environ["GEMINI_API_KEY"] = "fixture"
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "timeout.db")
os.environ["TURSO_DATABASE_URL"] = ""
os.environ["TURSO_AUTH_TOKEN"] = ""

import dotenv  # noqa: E402
dotenv.load_dotenv = lambda *a, **k: None

import app as appmod  # noqa: E402
import db  # noqa: E402
import pubmed  # noqa: E402
import verdict  # noqa: E402

assert db._turso_config() is None

STUDIES = [{"pmid": f"T{i}", "title": f"Vinegar and blood sugar {i}", "abstract": "a trial", "journal": "J",
            "year": "2020", "publication_types": ["Randomized Controlled Trial"], "authors": ["A B"],
            "data_banks": None, "url": f"u{i}"} for i in (1, 2, 3)]
pubmed.search_with_fallback = lambda q, max_results=8, surrogate="": ([dict(s) for s in STUDIES], q, False)
pubmed.search_and_fetch = lambda q, max_results=8, surrogate="": [dict(s) for s in STUDIES]
verdict.guideline_view = lambda claim: None

verdict.VERDICT_CALL_SECONDS = 3
verdict.DEFAULT_CALL_SECONDS = 3
appmod.STREAM_QUIET_SECONDS = 1


class _Models:
    calls = 0

    def generate_content(self, **kw):
        _Models.calls += 1
        if _Models.calls == 1:
            return type("R", (), {"text": "vinegar AND blood sugar", "candidates": []})()
        threading.Event().wait(60)      # the provider never answers in time
        raise RuntimeError("late")


verdict._gemini_client = type("C", (), {"models": _Models()})()

if __name__ == "__main__":
    appmod.app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5711")), threaded=True)
