"""
Read saved answers and say, for each, which way its claim points and whether
the short answer it shows agrees with its label (negation.agreement), and
flag a "Likely false" on a claim that says no beside an answer that says yes
to the thing denied (negation.reads_opposite). A screen, not a proof: see
the limits in negation.py. Reads files only; no model, no network, no
database.

    .venv/bin/python scripts/negation_check.py ANSWERS.json [more.json ...]

Each file is a JSON list of objects with "claim", "verdict" (true, false,
complicated, insufficient) and the shown short answer in "tldr",
"shown_tldr" or "short_answer". Rows without them are skipped.
"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import negation  # noqa: E402

LABELS = {"Likely true": "true", "Likely false": "false", "False": "false", "It's complicated": "complicated",
          "Not enough evidence": "insufficient"}


def rows(path):
    data = json.loads(pathlib.Path(path).read_text())
    for x in data if isinstance(data, list) else data.values():
        if not isinstance(x, dict):
            continue
        claim = x.get("claim")
        verdict = x.get("verdict") or LABELS.get(x.get("label") or "")
        text = x.get("shown_tldr") or x.get("tldr") or x.get("short_answer")
        if claim and verdict and text:
            yield claim, verdict, text


def main(paths):
    seen, flagged = 0, []
    for path in paths:
        for claim, verdict, text in rows(path):
            seen += 1
            said = negation.agreement(verdict, claim, text)
            opposite = negation.reads_opposite(verdict, claim, text)
            if said in ("contradicts", "surer", "unknown") or opposite or negation.claim_direction(claim) != negation.PLAIN:
                flagged.append((negation.claim_direction(claim), verdict, said, opposite, claim, text))
    for direction, verdict, said, opposite, claim, text in flagged:
        print(f"{direction:8} {verdict:12} {said:11} {'READS OPPOSITE' if opposite else '':14} {claim!r}: {text[:140]!r}")
    print(f"\n{seen} answers read; {len(flagged)} listed (every claim that is not plain, and every answer that does not "
          f"plainly agree with its label)")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
