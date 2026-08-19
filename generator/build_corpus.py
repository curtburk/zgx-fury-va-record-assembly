#!/usr/bin/env python3
"""Compose a synthetic veteran claims file into an anchor-indexed corpus.

    python build_corpus.py --profile profiles/vet_a.yaml --out ../corpus

Output per veteran, written to <out>/<veteran_id>/:
    corpus.txt        the assembled record, paginated and line-numbered
    pages.json        {doc_id: {page: [lines]}} for resolving any anchor range
    ground_truth.json the events a correct extraction should find
    manifest.json     token count, method, page count, seed, document order
    label.txt         display label for the UI

Anchor scheme: {doc_id}:L{start}-{end}, lines numbered continuously from 1
within each document and printed on every line as `L1234|`. Anchors resolve by
slicing lines.json, so a model citing a range that does not exactly match a
template block still resolves; a range naming a document or line that does not
exist does not. Page numbers are still derived for the document viewer but are
not part of the anchor — requiring the model to combine a page from a header
with a line from a row produced systematically wrong citations.

Determinism: everything derives from --seed (default from the profile). The
same profile and seed produce a byte-identical corpus, which matters because
the corpus is the cached prompt prefix — a corpus that changes between runs
silently invalidates the cache and destroys /ask latency.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

import yaml

import templates as T

LINES_PER_PAGE = 55


# --- Token counting ----------------------------------------------------------

def make_counter(model: str | None):
    """Return (count_fn, method_name).

    Prefers the real tokenizer for the target model. Falls back to a character
    heuristic, and the method used is recorded in the manifest so nobody
    later mistakes an estimate for a measurement.
    """
    if model:
        try:
            from transformers import AutoTokenizer
            tok = AutoTokenizer.from_pretrained(model)
            return (lambda s: len(tok.encode(s, add_special_tokens=False)),
                    f"tokenizer:{model}")
        except Exception as exc:
            print(f"  tokenizer unavailable ({exc.__class__.__name__}), "
                  f"falling back to heuristic", file=sys.stderr)
    # ~3.6 chars/token is a reasonable average for structured clinical English.
    return (lambda s: int(len(s) / 3.6), "heuristic:chars/3.6")


# --- Document assembly -------------------------------------------------------

class Corpus:
    """Accumulates documents, paginates them, and records where everything sat."""

    def __init__(self, count_tokens=None) -> None:
        self.docs: list[tuple[str, list[str]]] = []
        self.pages: dict[str, dict[str, list[str]]] = {}
        self.lines: dict[str, list[str]] = {}
        self._count = count_tokens

    def _render_doc(self, doc_id: str) -> str:
        out = [f"\n<<< DOCUMENT {doc_id} >>>"]
        for i, line in enumerate(self.lines[doc_id], start=1):
            out.append(f"L{i}|{line}")
        return "\n".join(out)

    def add(self, doc_id: str, lines: list[str]) -> int:
        """Append a document. Returns its rendered token count so the caller
        can track the running total without re-rendering the whole corpus."""
        if doc_id in self.pages:
            raise ValueError(f"duplicate doc_id: {doc_id}")
        self.docs.append((doc_id, lines))
        self.lines[doc_id] = lines
        # Pages are still derived for the document viewer, but they are no
        # longer part of the anchor. The renderer never shows them.
        self.pages[doc_id] = {
            str(i // LINES_PER_PAGE + 1): lines[i:i + LINES_PER_PAGE]
            for i in range(0, len(lines), LINES_PER_PAGE)
        }
        return self._count(self._render_doc(doc_id)) if self._count else 0

    def find(self, doc_id: str, needle: str) -> str | None:
        """Anchor for the first line containing `needle`. Built from the
        rendered text rather than from what we intended to render, so ground
        truth cannot drift from the corpus."""
        for i, line in enumerate(self.lines[doc_id], start=1):
            if needle in line:
                return f"{doc_id}:L{i}-{i}"
        return None

    def render(self) -> str:
        return "\n".join(self._render_doc(d) for d, _ in self.docs) + "\n"

    @property
    def page_count(self) -> int:
        return sum(len(p) for p in self.pages.values())


# --- Profile -> corpus -------------------------------------------------------

def build(profile: dict, seed: int, count_tokens, verbose: bool) -> tuple[Corpus, dict]:
    rng = random.Random(seed)
    vet = profile["veteran"]
    svc = profile["service"]
    vet = {**vet, "branch": svc["branch"], "entry": svc["entry"],
           "separation": svc["separation"]}

    c = Corpus(count_tokens)
    running = 0
    key = {d["doc_id"]: d for d in profile["key_documents"]}

    # 1. DD-214 supplement. Exposure evidence lives here.
    running += c.add("dd214_supp", T.dd214_supplement(vet, svc["deployments"], rng))

    # 2. In-service STR bundles. One carries the buried finding.
    buried_cfg = key.get(profile["buried_evidence"]["doc_id"])
    for i, bundle in enumerate(profile["str_bundles"]):
        is_target = bundle["doc_id"] == profile["buried_evidence"]["doc_id"]
        n = bundle.get("encounters", 40)
        dates = T.date_seq(bundle["start"], bundle["end"], n, rng)
        encounters = [T.random_encounter(rng, d) for d in dates]
        running += c.add(bundle["doc_id"], T.service_treatment_record(
            bundle["doc_id"], vet, f"{bundle['start']} to {bundle['end']}",
            encounters,
            profile["buried_evidence"] if is_target else None,
            rng,
        ))

    # 3. Padding across the post-service gap. This is the whole point: the
    #    finding and the diagnosis must be genuinely far apart in the record,
    #    not merely labelled as such.
    pad = profile["padding"]
    builders = {
        "dental": T.dental_exam, "audiology": T.audiology_exam,
        "pharmacy": T.pharmacy_record, "annual_pha": T.annual_pha,
        "routine": T.routine_encounter,
    }
    kinds = pad["document_types"]
    pad_dates = T.date_seq(pad["start"], pad["end"], pad["max_documents"], rng)

    # Post-service key documents, keyed by date so they can be dropped into
    # the padding stream in chronological order. A C-file is filed by date;
    # a 2015 denial sitting behind 2017 paperwork would be an obvious tell.
    post = sorted(
        [
            ("vba_denial_2015", key["vba_denial_2015"]["date"],
             lambda k: T.denial_letter("vba_denial_2015", vet, k["date"], k["claim"])),
            ("pulm_consult_2019", key["pulm_consult_2019"]["date"],
             lambda k: T.specialty_consult("pulm_consult_2019", vet, k["date"], k["consult"])),
            ("vba_claim_2023", key["vba_claim_2023"]["date"],
             lambda k: T.pact_claim("vba_claim_2023", vet, k["date"], k["claim"])),
        ],
        key=lambda t: t[1],
    )
    post_i = 0
    added = 0
    for i, when in enumerate(pad_dates):
        while post_i < len(post) and post[post_i][1] <= when:
            did, _, fn = post[post_i]
            running += c.add(did, fn(key[did]))
            post_i += 1
        kind = kinds[i % len(kinds)]
        doc_id = f"{kind}_{when.replace('-', '')}_{i:03d}"
        running += c.add(doc_id, builders[kind](doc_id, vet, when, rng))
        added += 1
        if verbose and added % 100 == 0:
            print(f"  {added} padding docs, ~{running:,} tokens")
        if running >= profile["target_total_tokens"]:
            if verbose:
                print(f"  target reached at {added} padding docs")
            break
    else:
        if running < profile["target_total_tokens"]:
            print(f"  WARNING: exhausted max_documents at ~{running:,} tokens, "
                  f"target was {profile['target_total_tokens']:,}. Raise "
                  f"padding.max_documents in the profile.", file=sys.stderr)

    # 4. Any key document dated after the last padding record.
    while post_i < len(post):
        did, _, fn = post[post_i]
        running += c.add(did, fn(key[did]))
        post_i += 1

    # 5. Ground truth, resolved against the rendered text.
    gt = {"veteran_id": profile["veteran_id"], "events": [], "chains": []}
    for ev in profile["ground_truth"]["events"]:
        anchor = c.find(ev["doc_id"], ev["locate"])
        if anchor is None:
            raise SystemExit(
                f"ground truth for {ev['event_id']} not found in "
                f"{ev['doc_id']}: {ev['locate']!r}")
        gt["events"].append({
            "event_id": ev["event_id"], "date": ev["date"], "type": ev["type"],
            "summary": ev["summary"], "anchors": [anchor],
        })
    gt["chains"] = profile["ground_truth"].get("chains", [])

    sep = profile["ground_truth"].get("measure_separation")
    if sep:
        a_doc, z_doc = sep["from_doc"], sep["to_doc"]
        order = [d for d, _ in c.docs]
        between = order[order.index(a_doc) + 1: order.index(z_doc)]
        gt["_separation"] = sum(count_tokens(c._render_doc(d)) for d in between)
        gt["_separation_docs"] = len(between)
    return c, gt


# --- Main --------------------------------------------------------------------

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--profile", required=True, type=Path)
    ap.add_argument("--out", default=Path("../corpus"), type=Path)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--tokenizer", help="HF model id for exact token counts")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    profile = yaml.safe_load(a.profile.read_text())
    seed = a.seed if a.seed is not None else profile.get("seed", 20260818)
    count_tokens, method = make_counter(a.tokenizer)

    if not a.quiet:
        print(f"Building {profile['veteran_id']} (seed={seed}, tokens via {method})")

    corpus, gt = build(profile, seed, count_tokens, not a.quiet)
    text = corpus.render()
    tokens = count_tokens(text)

    d = a.out / profile["veteran_id"]
    d.mkdir(parents=True, exist_ok=True)
    (d / "corpus.txt").write_text(text)
    (d / "pages.json").write_text(json.dumps(corpus.pages))
    (d / "lines.json").write_text(json.dumps(corpus.lines))
    (d / "ground_truth.json").write_text(json.dumps(gt, indent=2))
    (d / "label.txt").write_text(profile["label"])
    (d / "manifest.json").write_text(json.dumps({
        "veteran_id": profile["veteran_id"],
        "seed": seed,
        "tokens": tokens,
        "token_count_method": method,
        "pages": corpus.page_count,
        "documents": len(corpus.docs),
        "characters": len(text),
        # Full order lives in pages.json; the manifest records only the
        # documents that carry evidence, which is what anyone reads it for.
        "key_document_pages": {
            d: len(corpus.pages[d]) for d, _ in corpus.docs
            if not d.split("_")[0] in ("dental", "audiology", "pharmacy", "annual", "routine")
        },
        "evidence_separation_tokens": gt.get("_separation"),
    }, indent=2))

    if not a.quiet:
        print(f"  {corpus.page_count:,} pages / {len(corpus.docs)} documents "
              f"/ ~{tokens:,} tokens")
        print(f"  wrote {d}/")


if __name__ == "__main__":
    main()
