#!/usr/bin/env python3
"""Score an extraction against the corpus ground truth.

    python eval_extraction.py --corpus ../corpus/vet_a --extraction out.json

Per-claim scale (project standard):
   +2  correct event, anchor resolves to text containing the expected finding
   +1  correct event, anchor resolves but to the wrong span in the right doc
    0  expected event missing from the extraction
   -1  event present but materially misread
   -2  anchor does not resolve at all  <- fabricated citation, run-blocker

Any -2 fails the run. That is the whole point of the two-pass design: a
citation that cannot be resolved is worse than a missing answer, because it
looks like evidence.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ANCHOR_RE = re.compile(r"^([a-z0-9_]+):L(\d+)-(\d+)$")


def resolve(all_lines: dict, anchor: str) -> str | None:
    m = ANCHOR_RE.match((anchor or "").strip())
    if not m:
        return None
    doc, lo, hi = m.group(1), int(m.group(2)), int(m.group(3))
    lines = all_lines.get(doc)
    if not lines or lo < 1 or lo > hi or lo > len(lines):
        return None
    return "\n".join(lines[lo - 1:hi]) or None


def score_event(expected: dict, got: dict | None, pages: dict) -> tuple[int, str]:
    if got is None:
        return 0, "not found in extraction"

    anchor = (got.get("anchors") or [None])[0]
    text = resolve(pages, anchor)
    if text is None:
        return -2, f"anchor does not resolve: {anchor!r}"

    exp_text = resolve(pages, expected["anchors"][0]) or ""
    exp_doc = expected["anchors"][0].split(":")[0]
    got_doc = anchor.split(":")[0]

    if got.get("type") != expected["type"]:
        return -1, f"type {got.get('type')!r}, expected {expected['type']!r}"
    if got_doc != exp_doc:
        return -1, f"cited {got_doc}, evidence is in {exp_doc}"

    # Right document. Does the cited span actually contain the finding?
    key = exp_text.strip()[:60]
    if key and key in text:
        return 2, "exact"
    return 1, "right document, span does not cover the finding"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--corpus", required=True, type=Path)
    ap.add_argument("--extraction", required=True, type=Path)
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    a = ap.parse_args()

    pages = json.loads((a.corpus / "lines.json").read_text())
    truth = json.loads((a.corpus / "ground_truth.json").read_text())
    got = json.loads(a.extraction.read_text())
    # Map the fixed-shape extraction onto the ground truth event ids.
    by_id = {}
    for key, tid, kind in (("exposure", "e1", "exposure"),
                           ("symptom_onset", "e2", "symptom"),
                           ("diagnosis", "e4", "diagnosis")):
        slot = got.get(key)
        if slot:
            by_id[tid] = {"event_id": tid, "type": kind,
                          "anchors": [slot["anchor"]], "summary": slot["summary"]}
    for act in got.get("claim_actions") or []:
        tid = {"denial": "e3", "claim": "e5", "grant": "e6"}.get(act["action"])
        if tid and tid not in by_id:
            by_id[tid] = {"event_id": tid, "type": act["action"],
                          "anchors": [act["anchor"]], "summary": act["summary"]}

    rows, total = [], 0
    for exp in truth["events"]:
        s, why = score_event(exp, by_id.get(exp["event_id"]), pages)
        total += s
        rows.append({"event_id": exp["event_id"], "score": s, "note": why})

    # Extra events are not penalised unless they cite something unresolvable.
    fabricated = []
    for e in by_id.values():
        for anc in e.get("anchors", []):
            if resolve(pages, anc) is None:
                fabricated.append({"event_id": e["event_id"], "anchor": anc})

    worst = min([r["score"] for r in rows], default=0)
    blocked = worst <= -2 or bool(fabricated)
    result = {
        "total": total,
        "max_possible": 2 * len(truth["events"]),
        "per_event": rows,
        "unresolvable_anchors": fabricated,
        "run_blocked": blocked,
    }

    if a.json:
        print(json.dumps(result, indent=2))
    else:
        for r in rows:
            print(f"  {r['event_id']:<6} {r['score']:+d}  {r['note']}")
        print(f"\n  total {total:+d} / {result['max_possible']}")
        if fabricated:
            print(f"\n  UNRESOLVABLE ANCHORS ({len(fabricated)}):")
            for f in fabricated:
                print(f"    {f['event_id']}: {f['anchor']}")
        print("\n  RUN BLOCKED" if blocked else "\n  run passes")

    sys.exit(1 if blocked else 0)


if __name__ == "__main__":
    main()
