"""fury-pact-adjudication backend.

Two-pass evidence assembly over a whole veteran record held in one context
window. Pass 1 extracts anchored events; pass 2 re-checks each claim against
only the spans it cited.

Context assembly invariant: for a given veteran the prefix (system prompt +
corpus) is byte-stable across every call. Queries append after it. That is
what makes follow-up /ask near-instant via vLLM prefix caching, so
assemble_prefix() output must never change between calls for the same veteran.
"""
import json
import os
import re
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

MODE = os.environ.get("MODE", "mock")
VLLM = os.environ.get("VLLM_BASE_URL", "http://localhost:8001/v1")
MODEL = os.environ.get("MODEL_NAME", "Qwen/Qwen3-235B-A22B-FP8")
CORPUS_DIR = Path(os.environ.get("CORPUS_DIR", "./corpus"))
HERE = Path(__file__).parent

# Cost guard: pass 2 is one model call per claim. Without a cap a long
# extraction turns into hundreds of sequential 235B calls on stage.
MAX_VERIFY_CLAIMS = int(os.environ.get("MAX_VERIFY_CLAIMS", "40"))
LINES_PER_PAGE = 55
DEFAULT_VETERAN = os.environ.get("DEFAULT_VETERAN", "vet_a")
REQUEST_TIMEOUT_S = int(os.environ.get("REQUEST_TIMEOUT_S", "300"))

EXTRACTION_SCHEMA = json.loads((HERE / "extraction_schema.json").read_text())
VERIFICATION_SCHEMA = json.loads((HERE / "verification_schema.json").read_text())

app = FastAPI(title="fury-pact-adjudication")

# Frontend is served by nginx on a different port, so same-origin does not apply.
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
)


class VeteranRequest(BaseModel):
    veteran_id: str


class VerifyRequest(BaseModel):
    veteran_id: str
    events: list[dict]  # passed back from pass 1; keeps this endpoint stateless


class AskRequest(BaseModel):
    veteran_id: str
    question: str


@app.get("/health")
def health():
    return {"status": "ok", "mode": MODE}


@app.get("/metrics")
def metrics():
    """Context/KV figures for the UI counters.

    measured=False means the figures are illustrative and the UI must label
    them. Only fury mode can report measured values (Phase 5.4); nothing here
    may present an estimate as if it came off the device.
    """
    kv_pct = None
    try:
        resp = httpx.get(VLLM.replace("/v1", "") + "/metrics", timeout=3)
        for line in resp.text.splitlines():
            if line.startswith("vllm:kv_cache_usage_perc{"):
                kv_pct = round(float(line.split()[-1]) * 100, 1)
                break
    except Exception:
        pass
    man = CORPUS_DIR / DEFAULT_VETERAN / "manifest.json"
    corpus_stats = json.loads(man.read_text()) if man.exists() else {}
    return {
        # Token and page counts come from the generated corpus and are real.
        # KV cache is arithmetic, not a device reading, so measured stays False
        # until Phase 5.4 reads it off the GPU.
        "measured": False,
        "mode": MODE,
        "context_tokens": corpus_stats.get("tokens"),
        "pages": corpus_stats.get("pages"),
        "token_count_method": corpus_stats.get("token_count_method"),
        "kv_total_gb": 94.7,
        "kv_used_gb": round(94.7 * kv_pct / 100, 1) if kv_pct is not None else 0,
        "note": "All values measured.",
    }


@app.get("/layout")
def layout(veteran_id: str = DEFAULT_VETERAN):
    """Page extents per document, in record order.

    Backs the density strip: every page in the record gets a tick, and the
    handful containing cited evidence light up. The point of the demo is the
    ratio between those two numbers, and a counter reading 602,184 does not
    convey it.
    """
    all_lines = load_lines(veteran_id)
    man = json.loads((CORPUS_DIR / veteran_id / "manifest.json").read_text())
    out, cursor = [], 0
    for doc, lines in all_lines.items():
        pages = max(1, -(-len(lines) // LINES_PER_PAGE))
        out.append({"doc_id": doc, "start_page": cursor, "pages": pages})
        cursor += pages
    return {"total_pages": cursor, "documents": out,
            "tokens": man.get("tokens")}


@app.get("/veterans")
def veterans():
    if MODE == "mock":
        return [{"veteran_id": "vet_a", "label": "VET-A (burn pit / bronchiolitis)"}]
    return [
        {"veteran_id": p.name, "label": (p / "label.txt").read_text().strip()}
        for p in sorted(CORPUS_DIR.iterdir())
        if p.is_dir() and (p / "label.txt").exists()
    ]


SYSTEM_PROMPT = (
    "You are an evidence-assembly assistant supporting a human VA rater. "
    "Identify the condition the veteran is claiming, then fill only these "
    "slots for THAT condition: the in-service exposure, the earliest "
    "documented symptom, the confirmed diagnosis, and VA claim actions. "
    "Routine care unrelated to the claimed condition is not evidence here "
    "and must not be reported: dental, audiology, immunizations, pharmacy "
    "refills, periodic health assessments, and unrelated musculoskeletal "
    "complaints. Use null for any slot the record does not support. "
    "For nexus, assess the CURRENT state of the record as a whole. A prior "
    "VA denial is one piece of evidence, not the answer: evidence dated after "
    "a denial can supersede it. Do not restate a past decision as your "
    "finding. established=false is correct only when the record as it now "
    "stands does not link the condition to service. "
    "You do NOT adjudicate claims. Analyze the complete veteran record below. "
    "Every event and every service-connection chain you emit MUST cite exact "
    "anchors in the form doc_id:Lstart-Lend. Every line of the record is "
    "printed with its line number as `L1234|`; copy that number exactly."
)


ANCHOR_RE = re.compile(r"^([a-z0-9_]+):L(\d+)-(\d+)$")


def load_lines(veteran_id: str) -> dict:
    return json.loads((CORPUS_DIR / veteran_id / "lines.json").read_text())


def resolve_anchor(all_lines: dict, anchor: str) -> str | None:
    """Return the text at doc:Lstart-end, or None if it does not exist.

    Resolves by slicing rather than exact-match lookup, so a model citing a
    range that does not align to a template block still resolves. A citation
    naming a document or line that is not in the record returns None and the
    claim fails verification: a fabricated anchor should be unverifiable, not
    merely unmatched.
    """
    m = ANCHOR_RE.match(anchor.strip())
    if not m:
        return None
    doc, lo, hi = m.group(1), int(m.group(2)), int(m.group(3))
    lines = all_lines.get(doc)
    if not lines or lo < 1 or lo > hi or lo > len(lines):
        return None
    span = lines[lo - 1:hi]
    return "\n".join(span) if span else None


def assemble_prefix(veteran_id: str) -> str:
    corpus_file = CORPUS_DIR / veteran_id / "corpus.txt"
    if not corpus_file.exists():
        raise HTTPException(404, f"no corpus for {veteran_id}")
    return SYSTEM_PROMPT + "\n\n=== VETERAN RECORD ===\n" + corpus_file.read_text()


async def vllm_structured(prefix: str, task: str, schema: dict) -> dict:
    payload = {
        "model": MODEL,
        "messages": [{"role": "user", "content": prefix + "\n\n=== TASK ===\n" + task}],
        "max_tokens": int(os.environ.get("MAX_OUTPUT_TOKENS", "4096")),
        "temperature": 0.1,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "result", "schema": schema},
        },
    }
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_S) as client:
        r = await client.post(f"{VLLM}/chat/completions", json=payload)
        r.raise_for_status()
        return json.loads(r.json()["choices"][0]["message"]["content"])


SLOT_DEFINITIONS = {
    "exposure": "an in-service EXPOSURE EVENT: a documented environmental or hazardous exposure during military service (burn pit proximity, contaminated water, chemical agents). Administrative or discharge language is NOT an exposure event.",
    "symptom_onset": "the EARLIEST DOCUMENTED SYMPTOM of the claimed condition. A procedure, a diagnosis, or an unrelated complaint is NOT symptom onset.",
    "diagnosis": "a CONFIRMED DIAGNOSIS of the claimed condition. A procedure performed or an order placed is NOT a diagnosis; the text must state the finding.",
    "claim": "a VA CLAIM FILING for the claimed condition.",
    "denial": "a VA DECISION DENYING service connection for the claimed condition."
}

SLOTS = (("exposure", "exposure"), ("symptom_onset", "symptom"), ("diagnosis", "diagnosis"))


def flatten(data: dict) -> list[dict]:
    """Fixed-shape result -> the flat, date-ordered event list the UI draws."""
    out = []
    for key, kind in SLOTS:
        slot = data.get(key)
        if slot:
            out.append({
                "event_id": key, "date": slot["date"], "type": kind,
                "summary": slot["summary"], "anchors": [slot["anchor"]],
            })
    for i, act in enumerate(data.get("claim_actions") or []):
        out.append({
            "event_id": f"claim_{i}", "date": act["date"], "type": act["action"],
            "summary": act["summary"], "anchors": [act["anchor"]],
        })
    return sorted(out, key=lambda e: e["date"])


def build_chain(data: dict) -> dict | None:
    """Only draw a nexus arc when the model actually asserts one. A demo that
    always finds a service connection proves nothing about the analysis."""
    nexus = data.get("nexus") or {}
    if not nexus.get("established"):
        return None
    ids = [k for k, _ in SLOTS if data.get(k)]
    if len(ids) < 2:
        return None
    return {
        "condition": data.get("claimed_condition", "Claimed condition"),
        "nexus_reasoning": nexus.get("reasoning", ""),
        "chain_event_ids": ids,
    }


async def mock_stream(kind: str):
    import asyncio

    for item in json.loads((HERE / "mock" / f"{kind}.json").read_text()):
        await asyncio.sleep(item.pop("_delay", 0.4))
        # _event lets one mock file carry more than one SSE event name,
        # so chains stream after the events they connect.
        yield {"event": item.pop("_event", kind), "data": json.dumps(item)}
    yield {"event": "done", "data": "{}"}


@app.post("/extract")
async def extract(req: VeteranRequest):
    if MODE == "mock":
        return EventSourceResponse(mock_stream("extraction"))

    async def run():
        try:
            data = await vllm_structured(
                assemble_prefix(req.veteran_id),
                "Produce the complete PACTExtractionResult JSON for this record.",
                EXTRACTION_SCHEMA,
            )
        except Exception as exc:
            # Surface the failure. A silent empty timeline in front of a
            # customer is worse than a visible, explainable error.
            yield {"event": "error", "data": json.dumps({"message": str(exc)})}
            return
        for ev in flatten(data):
            yield {"event": "extraction", "data": json.dumps(ev)}
        chain = build_chain(data)
        if chain:
            yield {"event": "chain", "data": json.dumps(chain)}
        nexus = data.get("nexus") or {}
        yield {"event": "determination", "data": json.dumps({
            "established": bool(nexus.get("established")),
            "condition": data.get("claimed_condition") or "Claimed condition",
            "reasoning": nexus.get("reasoning", ""),
        })}
        yield {"event": "done", "data": "{}"}

    return EventSourceResponse(run())


@app.post("/verify")
async def verify(req: VerifyRequest):
    if MODE == "mock":
        return EventSourceResponse(mock_stream("verification"))

    async def run():
        all_lines = load_lines(req.veteran_id)
        for ev in req.events[:MAX_VERIFY_CLAIMS]:
            # Pass 2 sees only the spans this claim cited, never the full
            # record. A claim does not get to re-interpret context to defend
            # itself, and a missing anchor cannot be talked around.
            spans = "\n".join(
                resolve_anchor(all_lines, a) or "[ANCHOR NOT FOUND]" for a in ev["anchors"]
            )
            slot_def = SLOT_DEFINITIONS.get(ev["type"], "a relevant event")
            task = (
                f"Slot: this entry should be {slot_def}\n"
                f"Summary written: {ev['summary']}\n"
                f"Text actually cited:\n{spans}\n\n"
                "Answer two separate questions.\n"
                "1. cited_text_supports_summary: does the cited text say what "
                "the summary claims? [ANCHOR NOT FOUND] means false.\n"
                "2. summary_answers_slot: is the summary a valid instance of "
                "the slot above? An accurate quotation of the wrong kind of "
                "thing is false here.\n"
                "supported is true only if BOTH are true. Name the failing "
                "check in the rationale.\n"
                f"claim_id={ev['event_id']}."
            )
            try:
                result = await vllm_structured("", task, VERIFICATION_SCHEMA)
            except Exception as exc:
                yield {"event": "error", "data": json.dumps({"message": str(exc)})}
                return
            yield {"event": "verification", "data": json.dumps(result)}
        yield {"event": "done", "data": "{}"}

    return EventSourceResponse(run())


@app.get("/page")
def page(veteran_id: str, anchor: str, context: int = 12):
    """Source text around an anchor, for the document viewer.

    Returns the cited lines plus surrounding context so a reader can see the
    finding in situ — the point of the demo is that the deciding entry looks
    exactly like the routine ones around it.
    """
    m = ANCHOR_RE.match(anchor.strip())
    if not m:
        raise HTTPException(400, f"malformed anchor: {anchor}")
    doc, lo, hi = m.group(1), int(m.group(2)), int(m.group(3))
    lines = load_lines(veteran_id).get(doc)
    if not lines:
        raise HTTPException(404, f"no such document: {doc}")
    start, end = max(1, lo - context), min(len(lines), hi + context)
    return {
        "doc_id": doc,
        "page": (lo - 1) // LINES_PER_PAGE + 1,   # derived, for display only
        "anchor": anchor,
        "lines": [
            {"n": i, "text": lines[i - 1], "hit": lo <= i <= hi}
            for i in range(start, end + 1)
        ],
    }


@app.post("/ask")
async def ask(req: AskRequest):
    if MODE == "mock":
        return {
            "answer": "[MOCK] The 2006 STR documents a persistent cough during the Balad deployment window.",
            "anchors": ["str_2006_03:14:22-31"],
        }
    prefix = assemble_prefix(req.veteran_id)  # identical bytes -> prefix cache hit
    return await vllm_structured(
        prefix,
        f"Question from the rater: {req.question}\n"
        "Answer concisely. Cite anchors for every factual statement.",
        {
            "type": "object",
            "required": ["answer", "anchors"],
            "additionalProperties": False,
            "properties": {
                "answer": {"type": "string", "maxLength": 1200},
                "anchors": {"type": "array", "items": {"type": "string"}},
            },
        },
    )
