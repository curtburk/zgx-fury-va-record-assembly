# Lessons

## SSE frames are CRLF-delimited, not LF
**Wrong:** `buf.split("\n\n")` to separate SSE frames in the browser.
**Why:** sse-starlette emits `\r\n\r\n` per the SSE spec. `\r\n\r\n` contains
no consecutive `\n\n`, so the split matched nothing, `frames.pop()` discarded
the whole buffer, and not one event ever rendered. Backend smoke tests all
passed — the bug lived entirely in the browser, which the curl-based smoke
test never exercised.
**Replaced by:** `buf.split(/\r?\n\r?\n/)`, verified against real server bytes.
**Generalization:** a backend smoke test that curls an endpoint proves the
endpoint works, not that the demo works. Trace the happy path through the
consumer, not just the producer.

## A preflight guard that blocks the demo is worse than no guard
**Wrong:** IP regex in `start.sh` matching `([0-9]{1,3}\.){3}[0-9]{1,3}`.
**Why:** matched `0.0.0.0` in the Dockerfile's uvicorn bind. Guard fired FATAL,
exit 1, on every clean clone. The security control became the outage.
**Replaced by:** same regex with bind addresses excluded, and the guard is now
run as part of the smoke test rather than assumed correct.

## /verify read a file nothing writes, from a read-only mount
**Wrong:** pass 2 loaded `last_extraction.json` from `CORPUS_DIR`, which is
mounted `:ro` in compose.
**Why:** carried state between two endpoints via the filesystem without
checking that anything wrote it, or could. Mock mode masked it because mock
short-circuits before the read.
**Replaced by:** `/verify` takes the events in the request body. Stateless,
and the read-only mount stays read-only.
**Generalization:** mock mode hides bugs in exactly the code paths mock skips.
Every branch guarded by `if MODE == "mock"` is untested by definition.

## Do not display a number the device did not produce
**Wrong:** frontend animated 598,420 tokens / 109.6 GB KV in mock mode, with a
code comment reminding myself not to do this.
**Why:** the whole demo argument is that the memory figures are real and a
128GB device cannot reach them. One unlabelled fabricated counter at a booth
destroys that argument permanently. A comment is not an enforcement mechanism.
**Replaced by:** `/metrics` returns `measured: false`, the UI shows an
ILLUSTRATIVE badge whenever it is false, and README marks the KV table as
calculated estimates pending Phase 5.2 measurement.

## KV cache math is architecture-specific, and I did not check the architecture
**Wrong:** estimated ~110GB KV at 600K tokens and built the demo's central
claim ("no 128GB device can hold this") on it.
**Why:** the number was computed for a dense-attention model. Nemotron-3-Super
is a Mamba2/LatentMoE hybrid: of 88 layers, `hybrid_override_pattern` gives 40
Mamba, 40 MoE, and only 8 attention, with `num_key_value_heads: 2`. Mamba state
is constant-size regardless of sequence length. Measured KV per token is ~45x
smaller than estimated.
**Measured on GB300:** `GPU KV cache size: 23,123,333 tokens`, `Maximum
concurrency for 700,000 tokens per request: 33.03x`.
**Replaced by:** read `config.json` (`hybrid_override_pattern`,
`num_key_value_heads`, `num_hidden_layers`) BEFORE doing KV arithmetic, and
prefer the `GPU KV cache size` line from vLLM startup over any arithmetic.
**Generalization:** the pitch improved when the real number replaced the
invented one. 33 concurrent whole-record analyses on one box is a better
federal argument than a memory ceiling, and it survives scrutiny.

## "No 128GB device can do this" was falsifiable by the vendor's own docs
**Wrong:** planned to claim a 128GB Nano could not run whole-record analysis.
**Why:** NVIDIA publishes a recipe running Nemotron-3-Super NVFP4 on a single
DGX Spark (GB10, 128GB) at TP=1, full 262K context, `--gpu-memory-utilization
0.8`. Making that claim to an NVIDIA-partner audience would have been
corrected in the room.
**Replaced by:** Fury runs the full-fidelity FP8 checkpoint (119.5 GiB of
weights) which a 128GB Nano cannot hold; a Nano must drop to NVFP4. Fidelity
argument plus the concurrency number above.
**Generalization:** check the vendor's own published recipes for the hardware
you are claiming can't do the thing.

## `--kv-cache-dtype` came from the checkpoint, not the command line
**Wrong:** removed `--kv-cache-dtype fp8` expecting BF16 KV to avoid the
uncalibrated scaling warning.
**Why:** the ModelOpt FP8 checkpoint specifies FP8 KV itself. Startup still
logged `kv_cache_dtype=fp8_e4m3`. Requires explicit `--kv-cache-dtype auto`
to override.
**Open risk:** checkpoint ships no calibrated q/k/v scaling factors, so vLLM
defaults to 1.0 and warns `Using uncalibrated q_scale 1.0 and/or prob_scale
1.0 with fp8 attention. This may cause accuracy issues.` On a task that turns
on finding one buried line in 600K tokens, this is suspect #1 if extraction
misses the STR entry. Test before assuming it is fine.

## Prefix caching on Mamba layers is experimental
**Observed:** enabling `--enable-prefix-caching` logs `Mamba cache mode is set
to 'all' for NemotronHForCausalLM by default when prefix caching is enabled`
and `Prefix caching in Mamba cache 'all' mode is currently enabled. Its
support for Mamba layers is experimental.`
**Why it matters:** the byte-stable-prefix discipline in `assemble_prefix()`
exists entirely to make follow-up /ask calls fast via prefix reuse. On this
architecture that is unproven.
**To verify:** run /extract, then two identical /ask calls, compare latency.
If the second is not dramatically faster, the prefix discipline buys nothing
here and the live-Q&A demo beat needs rethinking.

## `huggingface-cli` is deprecated and exits silently
**Wrong:** ran `huggingface-cli scan-cache` to check for hollow cache entries.
Got no output and briefly treated an empty result as an empty cache.
**Why:** the command now only prints a deprecation notice. With stderr
redirected it produces nothing at all — a silent no-op from the exact command
used to detect silent failures.
**Replaced by:** `hf cache list`, `hf cache prune` (removes detached revisions
and incomplete downloads), `hf cache verify` (checksums a revision — run this
after any long weight download).

## RSC and host are different machines on the same subnet
**Wrong:** spent 45 minutes on "Connection refused" against 15.31.165.192.
**Why:** that is the Remote System Controller's address. The host OS is
15.31.165.141 — same /22, one digit group apart. sshd was healthy the whole
time and the successful-login source IPs in its log were inbound clients, not
the host's own address.
**Replaced by:** get the host address from the box itself with
`ip -4 addr show`, and note it is `dynamic` (DHCP), so it can move. Worth a
reservation request before writing it into any doc.

## Two GPUs on the Fury
`nvidia-smi -L` reports GPU 0 as an RTX 4000 SFF Ada (20GB) and GPU 1 as the
GB300. vLLM must be pinned with `--gpus '"device=1"'` or it may pick the wrong
one. Also: `nvidia-smi` reports 256,703 MiB for the GB300, which is its FB
allocation, not the coherent pool. `free -h` shows the real 743Gi.

## `structured_outputs_config backend='auto'` was not XGrammar
**Wrong:** assumed vLLM's default `backend='auto'` resolved to XGrammar and
spent an hour treating its behaviour as an XGrammar limitation.
**Why:** `auto` picked a different backend that enforces `maxLength` on strings
but ignores `maxItems` on arrays. That asymmetry is what made the diagnosis so
misleading — partial enforcement looks like a schema bug, not a backend bug.
It produced three symptoms that each looked like separate problems:
  1. `maxItems: 25` ignored, so the events array ran until the token cap
  2. output truncating at ~16K characters every run regardless of prompt
  3. when `maxLength` DID fire, the model got stranded emitting whitespace
     forever, because the grammar had closed the string but the model still
     wanted to write and only whitespace tokens remained legal
**Replaced by:** name the backend explicitly and disable filler whitespace:
```
--structured-outputs-config '{"backend": "xgrammar", "disable_any_whitespace": true}'
```
Note `disable_any_whitespace` is rejected unless the backend is explicitly
xgrammar or guidance — the error message is what revealed `auto` was neither.
**Generalization:** when a config dump shows `auto`, that is an unknown, not a
default. Grep the startup log for what it actually resolved to before building
on its behaviour. Selective constraint enforcement is the signature of a
backend mismatch.

## Constrain generation with schema SHAPE, not array caps or prompt text
**Wrong:** tried to bound extraction size first with prompt instructions
("fewer than 25 events", "brevity is required"), then with `maxItems: 25`.
**Why:** the prompt was ignored outright — the model catalogued knee pain,
shoulder strain, and wrist sprains as `type: "claim"`. `maxItems` was ignored
by the backend in use. Generation is the bottleneck at 179 tok/s, so an
unbounded array is an unbounded demo runtime.
**Replaced by:** a fixed-shape schema with named slots — `exposure`,
`symptom_onset`, `diagnosis`, `claim_actions` (max 4), `nexus` — instead of
an open `events[]`. The model cannot report a shoulder strain because the
schema has nowhere to put one. Worst-case output is bounded by the shape.
**Bonus:** `nexus.established: false` is now expressible, so a record with no
service connection produces a timeline with no arc. That is the VET-C negative
control nearly for free.

## `maxLength` on a date field produced a malformed date that broke the axis
**Wrong:** `date: {maxLength: 10}`.
**Why:** the model wanted to write "2004-06 to 2005-05" (a deployment range).
The grammar truncated it to `"2004-06 to"`. `toYear()` parsed the month as
NaN, `buildScale()` inherited the NaN, and every node stacked at x=0 — one bad
character destroyed the entire render.
**Replaced by:** constrain dates by `pattern` (`^[0-9]{4}(-[0-9]{2}){0,2}$`)
rather than length, so a range is ungrammatical and cannot be emitted; plus
`toYear()` returns null instead of NaN and bad events are skipped rather than
poisoning the scale.
**Generalization:** `maxLength` truncates mid-value and produces *invalid*
data. `pattern` makes invalid data unemittable. Prefer pattern for anything
that gets parsed downstream.

## Character-ratio token heuristics fail badly on structured text
**Wrong:** `chars/3.6` in the corpus generator, reported in the manifest and
displayed in the UI as if measured.
**Why:** 48% under the true count (602,064 estimated vs 894,550 actual). The
corpus is number-dense — line numbers on every line, dates, vitals — and the
tokenizer splits digits individually. The error surfaced as a 400 from vLLM
at runtime, not as a wrong number anywhere visible.
**Replaced by:** `--tokenizer <model_id>` on the generator; manifest records
`token_count_method`. Generator and vLLM `/tokenize` now agree exactly
(601,414). Verify with `/tokenize` against the live server, not by trusting
the generator.

## Line numbers beat page:line for model-emitted citations
**Wrong:** anchors as `doc_id:page:line_start-line_end`.
**Why:** the model had to take a page number from a document header and a line
number from a row and combine them. It systematically put the line number in
the page slot (`dd214_supp:18:18-23` for a one-page document), so every anchor
failed to resolve and every claim came back UNCONFIRMED.
**Replaced by:** continuous per-document line numbers printed on every line as
`L1234|`, anchors as `doc_id:L1234-1240`. One number, visible on the line being
cited, copied directly. Pages are still derived for the viewer but are not part
of the anchor. Anchors resolved correctly on the first run after the change.
**Generalization:** if a citation format requires the model to assemble a value
from two places on screen, it will assemble it wrong. Make the correct thing
copyable.

## Measured on GB300 (VET-A, 601,414 tokens)
- Prefill: 60,229 tok/s. Full 601K record read in ~10 seconds.
- Generation: 179 tok/s sustained. **Generation is the bottleneck, not reading.**
  Every 1,000 output tokens costs 5.6s, which is why output shape is the
  single biggest lever on demo runtime.
- Prefix cache hit rate 50-66% across runs; changing the system prompt or the
  corpus invalidates it and costs a full re-prefill.
- KV pool 23,123,333 tokens; 33x concurrency at 700K/request.
- First working end-to-end run: 6 events extracted, 5 verified against source,
  buried 2006 STR entry found at `str_2004_2008:L349-357`, 582,570 tokens deep.
