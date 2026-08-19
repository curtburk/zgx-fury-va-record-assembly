# Veterans' Affairs Disability Claims Evidence Assembly
**Status: proof of concept.** This is a demo, not a product, and is not affiliated with or endorsed by the US Department of Veterans Affairs. See
"Productionizing this" below for what a real deployment would require.


A veteran's complete claims file (602,184 tokens across 971 pages spanning
25 years) is loaded into a single context window and analyzed in one pass.
No retrieval, no chunking, nothing skipped. The system identifies the
exposure, symptom onset, diagnosis, and claim history relevant to a
service-connection determination, traces every statement to an exact document
and line number, then runs a second pass that re-checks each statement and
flags the ones that don't hold up.

The finding that decides this case is a routine 2006 sick-call note buried
582,570 tokens deep in the record, formatted identically to the hundreds of
dental exams and pharmacy refills around it.

The output is evidence assembled for a human rater to review. The system does
not decide claims.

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

Three things make it different from a typical document-AI demo:

**1. The whole file goes in at once.** Most systems can't fit a file this
large, so they search it for relevant-looking excerpts and feed the model only
those. That search can miss things, and when it does, nobody finds out. Here
there is no search step. The model reads everything.

**2. Every statement is traced to a source line, then checked twice.** The
model can't say "the veteran reported a cough in 2006" without naming the
document and line numbers. A second pass then pulls up only that text and asks
two questions: does the text say what the summary claims (citation accuracy),
and is the summary actually the right kind of evidence for the slot it's
filling (slot relevance). A claim where the answer should be "exposure event"
but the model cited discharge boilerplate will be caught, even though the
citation itself is accurate. Anything that fails shows up flagged in the
interface with a rationale, rather than quietly disappearing.

**3. The system states a determination and shows its reasoning.** At the top
of the screen the verdict reads SERVICE CONNECTION SUPPORTED or NOT SUPPORTED,
with the reasoning behind it. When the record contains a prior VA denial that
was later superseded by new evidence (as in the PACT Act scenario this demo
portrays), the system is instructed to assess the current state of the record
rather than restate a stale decision.

### Terms used below

| Term | Meaning |
|---|---|
| C-file | The VA's name for everything it holds on one veteran |
| Service connection | The legal test for whether an illness is tied to military service |
| Anchor | A pointer to an exact line in the file: `str_2004_2008:L349-357` means document `str_2004_2008`, lines 349 through 357 |
| Context window | How much text the model can hold in mind at one time |
| KV cache | The GPU memory the model uses to hold that text |

## Measured performance

Everything below is measured on a ZGX Fury (GB300, 743 GiB coherent memory)
running NVIDIA-Nemotron-3-Super-120B-A12B-FP8 under vLLM 0.23.0. Figures come
from vLLM startup logs, the model's tokenizer, and the corpus manifest.

| | Measured |
|---|---|
| Model weights (FP8) | 119.5 GiB |
| Prefill throughput | 60,229 tokens/s |
| Generation throughput | 179 tokens/s |
| KV cache pool | 23,123,333 tokens |
| Concurrent 700K-token sessions | 33.0 |
| Record analyzed per request | 602,184 tokens / 971 pages |
| Evidence separation (buried finding to diagnosis) | 582,570 tokens across 834 documents |

**The argument is concurrency, not a memory ceiling.** One Fury holds the
model resident and still has room for roughly thirty complete veteran files
under simultaneous analysis. That is a regional office's caseload on one box,
in one room, with nothing leaving the building.

**Full-fidelity weights.** The FP8 checkpoint is 119.5 GiB. A 128 GB ZGX Nano
cannot hold it and must drop to the NVFP4 quantization. NVIDIA publishes a
working NVFP4-on-GB10 recipe, so a Nano can run this workload at reduced
precision, one record at a time. Fury runs the checkpoint as shipped.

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
| fury | Nemotron-3-Super-120B-A12B-FP8 | 700K | ZGX Fury (GB300) |

### vLLM launch (fury mode)

The GPU index, structured-outputs backend, and context extension flag are all
required and all have non-obvious failure modes documented in `tasks/lessons.md`.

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
  --served-model-name nemotron \
  --trust-remote-code \
  --tensor-parallel-size 1 \
  --enable-prefix-caching \
  --structured-outputs-config '{"backend": "xgrammar", "disable_any_whitespace": true}' \
  --max-model-len 700000 \
  --gpu-memory-utilization 0.85 \
  --max-num-seqs 8 \
  --host 0.0.0.0 --port 8000
```

**Why these specific flags:**

- `device=1` — the Fury has an RTX 4000 SFF Ada at index 0 and the GB300 at
  index 1. Without this, vLLM may pick the wrong GPU.
- `--structured-outputs-config '{"backend": "xgrammar", ...}'` — `backend='auto'`
  silently resolves to a different backend that enforces `maxLength` on strings
  but ignores `maxItems` on arrays. This caused generation to run unbounded
  (30,000+ tokens, 3+ minutes) and the model to get stuck emitting whitespace
  when `maxLength` truncated mid-value. Naming `xgrammar` explicitly fixes both.
  `disable_any_whitespace: true` prevents the whitespace stall.
- `VLLM_ALLOW_LONG_MAX_MODEL_LEN=1` — extends past the 262,144 native window.
  NVIDIA documents the model as supporting 1M context via this flag.
- `--enable-prefix-caching` — makes follow-up `/ask` calls near-instant by
  reusing the cached corpus prefix. Flagged experimental for Mamba layers by
  vLLM; confirmed working at 50-66% hit rates.

First startup is slow (model load + FlashInfer autotuning + CUDA graph capture).
Subsequent restarts are faster unless flags change, which invalidates the
autotuning cache. Lock the launch config once you're happy with it.

### Running the demo

```bash
cp .env.example .env   # set MODE=fury and VLLM_BASE_URL
./start.sh
# or manually:
docker compose up -d --build backend
```

Frontend: `http://<YOUR_HOST>:8421`
Backend API: `http://<YOUR_HOST>:8420`

Replace `<YOUR_HOST>` in your local `.env` only. Never commit network details.
`start.sh` refuses to launch if a real IP is found in a tracked file.

## Pipeline

```
generator → anchor-indexed corpus
  → context assembler
      Builds one prompt: instructions + the entire file. Byte-identical every
      time for a given veteran, so follow-up questions reuse the cached prompt
      instead of re-reading 602K tokens.
  → pass 1: extraction (fixed-shape schema)
      Output has named slots — exposure, symptom_onset, diagnosis,
      claim_actions (max 4), nexus — rather than an unbounded events array.
      XGrammar enforces maxLength on strings but ignores maxItems on arrays,
      so an unbounded array runs until it hits the token cap. The fixed shape
      bounds worst-case output to ~800 tokens regardless.
  → pass 2: two-question verification
      Each statement is checked against only the text it cited. Two booleans:
      (1) does the cited text say what the summary claims (citation accuracy),
      (2) is the summary a valid instance of the requested slot (slot relevance).
      Both must be true. An accurately-cited irrelevant answer is caught by
      the second check. Failures are flagged with a rationale, not hidden.
  → determination banner
      SERVICE CONNECTION SUPPORTED or NOT SUPPORTED, with reasoning. Emitted
      regardless of outcome — a negative finding is the one result a skeptical
      room most wants to see stated. The system is prompted to assess the
      current state of the record, not restate prior VA decisions.
  → density strip + source viewer
      One tick per page of the record; cited pages glow. "5 pages contained
      the evidence, 966 did not, all 971 were read." Source viewer shows the
      cited lines with surrounding context. The buried finding is formatted
      identically to the routine entries around it.
```

## Anchor scheme

Anchors are `doc_id:Lstart-end`, with lines numbered continuously from 1
within each document. Every line of the rendered corpus is printed as `L1234|`,
so the model copies a number it can see directly on the line being cited.

An earlier scheme used `doc_id:page:line_start-line_end`, requiring the model
to assemble a page from a document header and a line from a row. It
systematically put the line number in the page slot, making every citation
unresolvable. One number, visible on the line, is one number it gets right.

Anchors resolve by slicing `lines.json`. A citation naming a document or line
that does not exist returns nothing, and the claim fails verification. Pages
are derived for the document viewer but are not part of the anchor.

## Data

All records are synthetic, generated by `generator/build_corpus.py` from
templates in `generator/templates.py` and profile definitions in
`generator/profiles/`. The corpus is committed for clone-and-run convenience.

**No PHI, PII, or real VA/DoD records exist anywhere in this repository.**
Every document header carries `[SYNTHETIC RECORD - GENERATED TEST DATA -
NOT A REAL VETERAN]`. See `corpus/ATTESTATION.md`.

To regenerate with exact token counts (requires the model tokenizer):

```bash
pip install transformers PyYAML --break-system-packages
cd generator
python3 build_corpus.py --profile profiles/vet_a.yaml --out ../corpus \
  --tokenizer nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-FP8
```

Output is deterministic for a given profile and seed. The corpus is the cached
prompt prefix, so a corpus that changes between runs silently invalidates the
prefix cache and costs every `/ask` its speed advantage.

## Known limitations

- **Extraction quality varies between runs.** The `exposure` slot consistently
  cites discharge boilerplate (L39-41) instead of the burn pit line (L22). The
  two-question verification catches this (slot relevance fails), so it shows
  as NOT IN SOURCE rather than passing silently.
- **FP8 KV cache ships without calibrated scaling factors.** vLLM defaults to
  1.0 and warns of possible accuracy loss. If extraction misses the buried
  STR entry, this is the first thing to suspect. Override with
  `--kv-cache-dtype auto` to test.
- **Prefix caching on Mamba layers is flagged experimental by vLLM.** Confirmed
  working at 50-66% hit rates in practice. The byte-stable-prefix discipline
  in `assemble_prefix()` depends on it.
- **Generation is the bottleneck, not reading.** Prefill runs at 60K tok/s;
  decode at 179 tok/s. Every 1,000 output tokens costs 5.6 seconds. The
  fixed-shape schema exists primarily to bound output size, not to improve
  extraction quality.
- **The 109.6 GB KV cache figure in the UI is arithmetic, not measured.** It
  displays with an "est." label. All other numbers on screen are measured.
