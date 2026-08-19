# fury-pact-adjudication — Build Plan

Decisions locked:
- Model: Qwen3-235B-A22B (FP8), 1M YaRN config, target 600K context
- Two-pass: XGrammar-constrained extraction → per-claim anchor verification
- Demo input: pre-built corpus (3-5 veterans) + unscripted live Q&A
- Run modes: mock / nano-degraded / fury

---

## Phase 1 — Corpus generator (no GPU required)

- [x] 1.1 Template-composed clinical record, 1998-2023, PACT presumptive
      (constrictive bronchiolitis; onset AFTER exposure window).
      NOTE: built without Synthea. Synthea is a Java dependency and a network
      fetch; templates give determinism, which the prefix cache requires.
- [x] 1.2 Military overlay: DD-214 supplement (Balad 2004-2005, burn pit
      proximity), two STR bundles with the finding buried at 70% depth in
      the 2004-2008 bundle, 2015 denial letter, 2019 pulmonary consult with
      biopsy, 2023 PACT claim. Key docs interleave by date with padding.
- [x] 1.3 Anchor scheme {doc_id}:{page}:{line_start}-{line_end}, 55 lines/page.
      pages.json supports slicing arbitrary ranges, not just exact-match
      lookup, so a near-miss citation resolves and a fabricated one does not.
- [x] 1.4 Token accounting with pluggable counter; method recorded in the
      manifest. VET-A: 602,064 tokens / 1,508 pages / 1,244 documents.
- [x] 1.4b Measured separation between the buried finding and the diagnosis:
      588,053 tokens across 1,239 intervening documents. This is the demo's
      central claim and it is computed from the built corpus.
- [x] 1.5a VET-A hero profile complete and verified.
- [ ] 1.5b VET-B: Camp Lejeune water → cancer presumptive
- [ ] 1.5c VET-C: negative control, condition NOT service-connectable.
      Skeptic bait: the model must correctly find no nexus. Highest value
      of the three remaining, because a demo that only ever says yes
      proves nothing.
- [x] 1.6 Attestation: template-only provenance, no external data source,
      [SYNTHETIC RECORD] marker in every document header.
- [x] 1.7 Determinism verified: same profile+seed byte-identical, different
      seed produces a different corpus.
- [x] 1.8 Eval harness with -2..+2 scale, self-tested against a perfect
      extraction (+10/10, exit 0) and a fabricated anchor (blocked, exit 1).

## Phase 2 — Backend + mock mode (no GPU required)

- [ ] 2.1 FastAPI service: /ingest, /extract (SSE stream), /verify, /ask
- [ ] 2.2 Context assembler: system prompt + anchor-indexed corpus + task,
      byte-stable prefix (corpus early, query last) for prefix cache hits
- [ ] 2.3 XGrammar schema (extraction): events[] + service_connection_chains[];
      grammar makes anchor-less events structurally impossible
- [x] 2.4 Verification pass: per-claim, spans-only context, yes/no + confidence;
      failures surface as amber, never dropped. Anchor resolver added; an
      unresolvable citation forces supported=false.
- [x] 2.7 /page endpoint backs the document viewer, returns line-numbered
      page text with the cited span flagged.
- [x] 2.8 /metrics reads token and page counts from the corpus manifest
      instead of carrying hardcoded numbers.
- [ ] 2.5 Mock mode: canned extraction/verification JSON for VET-A,
      SSE replay with realistic timing
- [ ] 2.6 Preflight in start.sh: mode check, vLLM /health poll before banner,
      grep-guard: fail build if any file matches IP regex

## Phase 3 — Frontend (no GPU required)

- [ ] 3.1 Single-page HTML/CSS/JS, dark Federal theme, HP Blue #024AD8,
      JetBrains Mono for anchors/stats
- [ ] 3.2 Timeline canvas (left 70%): events stream in via SSE, arcs draw
      exposure→symptom→diagnosis chains
- [ ] 3.3 Document viewer: wire the panel to /page (endpoint done, UI is
      still the "not yet implemented" placeholder)
- [ ] 3.4 Verification badges: green verified / amber unconfirmed
- [ ] 3.5 Header counters: context tokens, pages analyzed, KV cache GB
      (fury mode reads real metrics; mock/nano modes show mode-appropriate
      numbers — never fake Fury numbers on Nano)
- [ ] 3.6 Live Q&A input: free-text question → /ask → answer with anchors,
      answer events highlight on timeline

## Phase 4 — Nano-degraded validation (GB10, existing vLLM instance)

- [ ] 4.1 Truncated corpus (~100K tok) for VET-A
- [ ] 4.2 Point backend at EXISTING running vLLM (Qwen3-27B) — do not launch
      a second instance; driver 580.x rules out new 26.01 containers anyway
- [ ] 4.3 End-to-end: ingest → extract → verify → timeline renders
- [ ] 4.4 Eval harness: score extraction vs corpus ground truth
      (-2 to +2 scale; fabricated anchor = -2), log to gotchas if surprises
- [ ] 4.5 Prefix cache validation: second /ask must be near-instant; if not,
      diff the assembled prefixes byte-for-byte

## Phase 5 — Fury bring-up  [MODEL CHANGED: Nemotron-3-Super, not Qwen3-235B]

Chosen for the HP/NVIDIA partnership story and because it was already in the
local HF cache (no 235GB download). Trade-off recorded in lessons.md: it is a
Mamba hybrid, so the KV-ceiling argument does not apply and the pitch moved to
concurrency.

- [x] 5.1 Model loads. vLLM 0.23.0, `vllm/vllm-openai:latest`, TP=1 on GB300
      (device=1; index 0 is an RTX 4000 SFF Ada). 700K context accepted via
      VLLM_ALLOW_LONG_MAX_MODEL_LEN=1, no clamp to 262144.
- [x] 5.2 KV measured: 23,123,333 tokens, 33.03x concurrency at 700K/request.
      Weights 119.5 GiB. Replaces the ~110GB estimate, which was wrong by ~45x.
- [x] 5.3a Structured output confirmed: XGrammar json_schema returns clean
      conforming JSON with correct enums and anchors. `reasoning: null`, so no
      reasoning-parser flag needed. The Qwen3.6-35B hybrid tool-calling failure
      does NOT reproduce here.
- [ ] 5.3b Full-corpus /extract at 602K. Measure TTFT and total. If prefill is
      slow enough to stall the room, pre-warm the corpus prefix before the
      audience arrives.
- [ ] 5.3c Score that extraction with scripts/eval_extraction.py against
      ground_truth.json. This is the real gate: does it find the buried 2006
      STR entry 588,053 tokens deep, and does it cite a resolvable anchor?
- [ ] 5.4 Wire real metrics into the frontend counters; flip /metrics
      `measured: true` only for values actually read from the device.
- [ ] 5.5 Verify prefix caching does anything on Mamba layers (vLLM flags it
      experimental). Test: /extract, then two identical /ask calls, compare
      latency. If the second is not dramatically faster, the byte-stable
      prefix discipline buys nothing here.
- [ ] 5.6 If extraction misses the buried entry, suspect the uncalibrated FP8
      KV scaling factors first. Retest with `--kv-cache-dtype auto`.
- [ ] 5.7 Lock the vLLM launch config. Changing flags invalidates the
      FlashInfer autotune cache and costs several minutes per restart.
- [ ] 5.8 Dry run: full VET-A plus 10 unscripted questions.

## Phase 6 — Demo hardening

- [ ] 6.1 Rehearsal script + fallback: if Fury misbehaves live, mock mode
      is one env var away (practiced, not improvised)
- [ ] 6.2 One-pager: "Compliance by Architecture" framing, KV math slide
      (Nano 128GB vs required ~350GB), GAO auditability tie-in
- [ ] 6.3 VET-C negative-control walkthrough scripted for skeptics
- [ ] 6.4 README: placeholders only (<YOUR_FURY_IP>), zero network details

---

## Standing rules (apply to every phase)
- No IPs/hostnames in any committed file (CI grep-guard, 2.6)
- One vLLM instance on Nano, always
- Corrections → tasks/lessons.md as they happen
- Prefix (system + corpus) is immutable per veteran; queries append only
