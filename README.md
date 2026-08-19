# Veterans' Affairs Record Assembly
**Status: proof of concept.** This is a demo, not a product, and is not affiliated with or endorsed by the US Department of Veterans Affairs. See
"Productionizing this" below for what a real deployment would require.

## What this does

When a veteran files a disability claim, a VA rater has to decide whether the
illness is connected to military service. To decide that, they read the
veteran's entire file: service records, deployment history, decades of medical
notes, and every prior claim and denial. For a 20-year career that can run
thousands of pages, and the evidence that decides the case is often a single
line buried in the middle of it.

This demo loads one veteran's complete file into the model at once and asks it
to build a timeline: when the exposure happened, when symptoms first appeared,
when the diagnosis came, and what the VA decided along the way.

Two things make it different from a typical document-AI demo:

**1. The whole file goes in at once.** Most systems can't fit a file this
large, so they search it for relevant-looking excerpts and feed the model only
those. That search can miss things, and when it does, nobody finds out. Here
there is no search step. The model reads everything.

**2. Every statement points back to a page and line, and then gets checked.**
The model can't say "the veteran reported a cough in 2006" without naming the
document, page, and line numbers it read that from. A second pass pulls up that
exact text and asks a fresh question: does this text actually support that
statement? Anything that fails shows up flagged in the interface rather than
quietly disappearing.

The output is evidence assembled for a human rater to review. The system does
not decide claims.

### Terms used below

| Term | Meaning |
|---|---|
| C-file | The VA's name for everything it holds on one veteran |
| Service connection | The legal test for whether an illness is tied to military service. Claims are approved or denied on it. |
| Anchor | A pointer to an exact spot in the file: `str_2006_03:14:22-31` means document `str_2006_03`, page 14, lines 22-31 |
| Span | The actual text sitting at an anchor |
| Context window | How much text the model can hold in mind at one time |
| KV cache | The GPU memory the model uses to hold that text. Bigger file, more memory. |

## Why this needs a Fury

Everything below is measured on a ZGX Fury (GB300, 743 GiB coherent memory)
running NVIDIA-Nemotron-3-Super-120B-A12B-FP8 under vLLM 0.23.0. Figures come
from vLLM startup output and the corpus manifest, not from arithmetic.

| | Measured |
|---|---|
| Model weights (FP8) | 119.5 GiB |
| KV cache pool | 23,123,333 tokens |
| Concurrent 700K-token requests | 33.0 |
| Record analyzed per request | 602,064 tokens / 1,508 pages |

**The argument is concurrency, not a memory ceiling.** One Fury holds the
model resident and still has room for roughly thirty complete veteran files
under simultaneous analysis. That is a regional office's caseload on one box,
in one room, with nothing leaving the building.

Two supporting points:

**Full-fidelity weights.** The FP8 checkpoint is 119.5 GiB. A 128 GB ZGX Nano
cannot hold it and must drop to the NVFP4 quantization. NVIDIA publishes a
working NVFP4-on-GB10 recipe, so a Nano can run this workload — at reduced
precision, one record at a time. Fury runs the checkpoint as shipped.

**No retrieval step.** Whole-record analysis needs no search stage, and a
search stage that drops the page that mattered leaves no record of having
done so. GAO has asked VA to close exactly this kind of auditability gap on
AI-assisted claims tooling. Removing the search removes the gap.

### A note on the architecture

Nemotron-3-Super is a Mamba2/LatentMoE hybrid: of 88 layers, 40 are Mamba,
40 are MoE, and 8 are attention, with 2 KV heads. Mamba state is constant-size
regardless of sequence length, so KV cost per token is far lower than a
dense-attention model of similar size. This is why the concurrency number is
high. If you are comparing against a dense model, the per-record memory cost
is not equivalent and the comparison needs stating carefully.

## Modes

| Mode | Model | Context | Hardware |
|------|-------|---------|----------|
| mock | none (canned JSON) | n/a | anywhere |
| nano | existing small instance | ~100K | ZGX Nano (GB10) |
| fury | Nemotron-3-Super-120B-A12B-FP8 | 700K | ZGX Fury (GB300) |

vLLM launch used for the measurements above:

```bash
docker run -d --name vllm-nemotron \
  --gpus '"device=1"' --ipc=host -p 8091:8000 \
  -e HF_HOME=/root/.cache/huggingface \
  -e VLLM_ALLOW_LONG_MAX_MODEL_LEN=1 \
  -e VLLM_FLOAT32_MATMUL_PRECISION=high \
  -v ~/.cache/huggingface:/root/.cache/huggingface \
  -v ~/.cache/vllm:/root/.cache/vllm \
  vllm/vllm-openai:latest \
  --model nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-FP8 \
  --served-model-name nemotron --trust-remote-code \
  --tensor-parallel-size 1 --enable-prefix-caching \
  --max-model-len 700000 --gpu-memory-utilization 0.85 \
  --max-num-seqs 8 --host 0.0.0.0 --port 8000
```

`device=1` because the Fury has a second GPU (RTX 4000 SFF Ada) at index 0.
`VLLM_ALLOW_LONG_MAX_MODEL_LEN=1` extends past the 262,144 native window;
NVIDIA documents the model as supporting 1M context via this flag.

```bash
cp .env.example .env    # set MODE, and VLLM_BASE_URL for nano/fury
./start.sh
```

`mock` runs with no GPU and no model, and is the intended fallback if the
model backend misbehaves during a live demo. UI counters are labelled
ILLUSTRATIVE in any mode where the figures are not read off the device.

Replace `<YOUR_FURY_IP>` / `<YOUR_ZGX_NANO_IP>` in your local `.env` only.
`start.sh` refuses to launch if a real IP is found in a tracked file.

## Data

All records are synthetic: Synthea plus template-composed military documents.
No PHI, PII, or real VA/DoD records exist anywhere in this repository. See
`corpus/ATTESTATION.md`.

## Pipeline

```
generator → anchor-indexed corpus
  → context assembler
      Builds one prompt: instructions + the entire file. Byte-identical every
      time for a given veteran, so follow-up questions reuse the cached prompt
      instead of re-reading 600K tokens.
  → pass 1: extraction
      Output is forced to match a JSON schema that requires at least one
      anchor per statement. An uncited claim is not merely discouraged, it
      cannot be generated.
  → pass 2: verification
      Each statement is re-checked against only the text it cited. It does not
      get to see the rest of the file and reinterpret its way out.
  → streamed to the timeline UI as results arrive
```

## Known gaps

- Document viewer (`showAnchor`) is not implemented; the panel says so rather
  than showing placeholder text. Phase 3.3.
- Corpus generator (`generator/build_corpus.py`) is a spec-bearing stub. The
  anchor scheme and interface are fixed; the implementation is Phase 1.
- **Extraction quality at 600K is not yet measured.** Structured output via
  XGrammar is confirmed working on this model, but a full-corpus run has not
  been scored against ground truth. Use `scripts/eval_extraction.py`.
- **FP8 KV cache ships without calibrated scaling factors.** vLLM defaults to
  1.0 and warns of possible accuracy loss. On a task that turns on finding one
  line in 600K tokens this is the first thing to suspect if extraction misses
  the buried STR entry. Override with `--kv-cache-dtype auto` to test.
- **Prefix caching on Mamba layers is flagged experimental by vLLM.** The
  fast-follow-up-question behaviour depends on it and is unverified.

## Productionizing this

A production deployment would add, at minimum:

- **Authentication and audit logging.** Every query against a veteran record is
  a Privacy Act event and needs an attributable, immutable log entry.
- **Human-in-the-loop workflow.** Rater accept/reject per claim, with
  disagreements captured as training signal rather than discarded.
- **Bias evaluation.** GAO's outstanding recommendation on AI-assisted
  adjudication requires measured disparate-impact testing across demographic
  and condition cohorts before deployment, not after.
- **Real record ingestion.** VBMS/JLV connectors, OCR for scanned C-files, and
  anchor stability across document revisions — the hardest unsolved piece.
- **Extraction accuracy benchmarking** against rater-adjudicated ground truth,
  with a published error profile. The demo's eval harness scores against
  synthetic ground truth, which is a much weaker claim.
- **Error handling breadth, model-failure fallback, and observability**, none
  of which this repo attempts.
