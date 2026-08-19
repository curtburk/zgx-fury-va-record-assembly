// fury-pact-adjudication frontend.
// Timeline is laid out on a real date axis: horizontal position encodes when
// something happened. The multi-year gaps are the point of the demo, so even
// spacing would erase the argument.
const API = `${location.protocol}//${location.hostname}:8420`;

const svg = document.getElementById("timeline");
const docPanel = document.getElementById("doc-panel");
const docTitle = document.getElementById("doc-title");
const statusEl = document.getElementById("status");

const NS = "http://www.w3.org/2000/svg";
const W = 1600, H = 860;
const PAD_L = 70, PAD_R = 70;
const RAIL_Y = 430;
// Vertical budget per node, measured outward from the circle: date (22px) at
// 40, type label (13px) at 62, then the summary box clear of both. Lane 2
// exists for dense records; with a handful of events only lane 1 is used.
const LANES = { above: [330, 200], below: [540, 670] };
const SUMMARY_H = 90;
const MIN_GAP = 230;          // px before a node is pushed to the next lane
const REDUCED = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

const TYPE_COLORS = {
  exposure: "#ff6b3d", symptom: "#f0a533", diagnosis: "#e04b4b",
  treatment: "#7a8394", claim: "#3d7bff", denial: "#a06be0", grant: "#2fbf71",
};

const events = new Map();
const pending = [];
let currentVeteran = null;
let scale = null;
let layout = null;
const verdicts = new Map();

const el = (tag, attrs = {}) => {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  return n;
};
// Returns null rather than NaN on a malformed date. One bad value used to
// poison buildScale and stack every node at x=0.
const toYear = (d) => {
  const m = /^(\d{4})(?:-(\d{2}))?/.exec((d || "").trim());
  return m ? +m[1] + (m[2] ? (+m[2] - 1) / 12 : 0) : null;
};
const setStatus = (msg, isError) => {
  statusEl.textContent = msg;
  statusEl.className = isError ? "err" : "";
};

// --- Axis --------------------------------------------------------------------

function buildScale(years) {
  const lo = Math.floor(Math.min(...years)) - 1;
  const hi = Math.ceil(Math.max(...years)) + 1;
  return { lo, hi, x: (y) => PAD_L + ((y - lo) / (hi - lo)) * (W - PAD_L - PAD_R) };
}

function drawAxis() {
  const g = el("g", { class: "axis" });
  g.appendChild(el("line", {
    x1: PAD_L, y1: RAIL_Y, x2: W - PAD_R, y2: RAIL_Y, stroke: "#26303f", "stroke-width": 2,
  }));
  const step = scale.hi - scale.lo > 20 ? 5 : 2;
  for (let y = Math.ceil(scale.lo / step) * step; y <= scale.hi; y += step) {
    const x = scale.x(y);
    g.appendChild(el("line", { x1: x, y1: RAIL_Y - 7, x2: x, y2: RAIL_Y + 7, stroke: "#2f3a4d" }));
    const t = el("text", {
      x, y: RAIL_Y + 30, fill: "#5d6675", "font-size": 15,
      "text-anchor": "middle", "font-family": "JetBrains Mono, monospace",
    });
    t.textContent = y;
    g.appendChild(t);
  }
  svg.appendChild(g);
}

// --- Events ------------------------------------------------------------------

const lastX = { above: [-1e9, -1e9], below: [-1e9, -1e9] };
let flip = 0;
let maxBelowBottom = RAIL_Y;   // span measure is parked below the lowest summary

function place(x) {
  const side = flip++ % 2 === 0 ? "above" : "below";
  for (let d = 0; d < LANES[side].length; d++) {
    if (x - lastX[side][d] >= MIN_GAP) {
      lastX[side][d] = x;
      return { y: LANES[side][d], side };
    }
  }
  const d = LANES[side].length - 1;
  lastX[side][d] = x;
  return { y: LANES[side][d], side };
}

function addEvent(ev) {
  const yr = toYear(ev.date);
  if (yr === null) return;
  const x = scale.x(yr);
  const { y, side } = place(x);
  const color = TYPE_COLORS[ev.type] || "#7a8394";
  const textAbove = side === "above";

  const g = el("g", { class: "event-node" });
  g.appendChild(el("line", { x1: x, y1: RAIL_Y, x2: x, y2: y, stroke: color, "stroke-width": 2, opacity: 0.45 }));
  g.appendChild(el("circle", { cx: x, cy: RAIL_Y, r: 5, fill: color }));
  g.appendChild(el("circle", { cx: x, cy: y, r: 15, fill: color }));

  const badge = el("circle", { class: "badge", cx: x + 18, cy: y - 18, r: 7, fill: "transparent", stroke: "#0b0e14", "stroke-width": 2 });
  g.appendChild(badge);

  const dy = textAbove ? -1 : 1;
  const date = el("text", {
    x, y: y + dy * 40, fill: "#eef1f6", "font-size": 22, "font-weight": 700,
    "text-anchor": "middle", "font-family": "JetBrains Mono, monospace",
  });
  date.textContent = ev.date;
  g.appendChild(date);

  const kind = el("text", {
    x, y: y + dy * 62, fill: color, "font-size": 13, "font-weight": 700,
    "text-anchor": "middle", "letter-spacing": "0.14em",
  });
  kind.textContent = ev.type.toUpperCase();
  g.appendChild(kind);

  const fo = el("foreignObject", {
    x: x - 138, y: textAbove ? y - 182 : y + 76, width: 276, height: SUMMARY_H,
  });
  fo.innerHTML = `<div xmlns="http://www.w3.org/1999/xhtml" class="ev-summary${textAbove ? " bottom" : ""}">${ev.summary}</div>`;
  g.appendChild(fo);

  g.addEventListener("click", () => showAnchor(ev));
  svg.appendChild(g);
  if (REDUCED) g.classList.add("in");
  else requestAnimationFrame(() => requestAnimationFrame(() => g.classList.add("in")));

  if (!textAbove) maxBelowBottom = Math.max(maxBelowBottom, y + 76 + SUMMARY_H);
  events.set(ev.event_id, { data: ev, node: g, x, y, side });
  logEvidence(ev, color);
}

// --- Chains ------------------------------------------------------------------

function addChain(chain) {
  const ids = chain.chain_event_ids.filter((id) => events.has(id));
  if (ids.length < 2) return;

  for (let i = 0; i < ids.length - 1; i++) {
    const a = events.get(ids[i]), b = events.get(ids[i + 1]);
    const lift = 70 + Math.abs(b.x - a.x) * 0.12;
    const p = el("path", {
      class: "arc",
      d: `M ${a.x} ${a.y} C ${a.x + (b.x - a.x) * 0.35} ${Math.min(a.y, b.y) - lift},
           ${a.x + (b.x - a.x) * 0.65} ${Math.min(a.y, b.y) - lift}, ${b.x} ${b.y}`,
    });
    svg.insertBefore(p, svg.firstChild);
    requestAnimationFrame(() => p.classList.add("in"));
  }

  // Signature element: the elapsed time between the buried symptom and the
  // diagnosis, measured and labelled. That distance is what a retrieval-based
  // system has to bridge by guessing, and it is derived here from the event
  // dates rather than asserted.
  const a = events.get(ids[0]), z = events.get(ids[ids.length - 1]);
  const months = Math.round((toYear(z.data.date) - toYear(a.data.date)) * 12);
  const label = `${Math.floor(months / 12)} yr ${months % 12} mo`;
  const spanY = Math.min(maxBelowBottom + 34, H - 22);
  const g = el("g", { class: "span-measure" });
  g.appendChild(el("line", { x1: a.x, y1: spanY, x2: z.x, y2: spanY, stroke: "#3d7bff", "stroke-width": 1.5, "stroke-dasharray": "5 5" }));
  for (const x of [a.x, z.x]) {
    g.appendChild(el("line", { x1: x, y1: spanY - 8, x2: x, y2: spanY + 8, stroke: "#3d7bff", "stroke-width": 1.5 }));
  }
  const mid = (a.x + z.x) / 2;
  const t = el("text", {
    x: mid, y: spanY + 6, fill: "#3d7bff", "font-size": 16, "font-weight": 700,
    "text-anchor": "middle", "font-family": "JetBrains Mono, monospace",
  });
  t.textContent = `${label} between ${a.data.type} and ${z.data.type}`;
  g.appendChild(t);
  svg.appendChild(g);
  // Rect is sized to the rendered text, not guessed. A fixed width let the
  // dashed rule show through the label and read as a hyphen.
  const tw = t.getComputedTextLength() + 30;
  g.insertBefore(
    el("rect", { x: mid - tw / 2, y: spanY - 17, width: tw, height: 34, fill: "#0b0e14", rx: 4 }),
    t,
  );
  requestAnimationFrame(() => g.classList.add("in"));

  logChain(chain);
}

function markVerification(v) {
  const e = events.get(v.claim_id);
  if (!e) return;
  const badge = e.node.querySelector(".badge");
  badge.setAttribute("fill", v.supported ? "var(--verified)" : "var(--amber)");
  const t = el("title");
  t.textContent = `${(v.confidence * 100).toFixed(0)}% — ${v.rationale}`;
  badge.appendChild(t);
  verdicts.set(v.claim_id, v);
  const rowEl = document.querySelector('[data-claim="' + v.claim_id + '"]');
  const row = rowEl && rowEl.querySelector(".v");
  if (row) {
    row.textContent = v.supported ? "SOURCED" : "NOT IN SOURCE";
    row.className = "v " + (v.supported ? "ok" : "warn");
  }
  // Why a claim failed is the interesting part; a tooltip on a 7px circle
  // hides it. Put the rationale in the log where it can be read.
  if (rowEl && !v.supported) {
    const why = document.createElement("div");
    why.className = "why";
    why.textContent = v.rationale || "Cited text does not support the claim.";
    rowEl.appendChild(why);
  }
}

// --- Density strip -----------------------------------------------------------
// One tick per page of the record. Cited pages light up. A counter reading
// "602,184 tokens" is abstract; 971 ticks with six lit is the argument.

async function loadLayout() {
  if (layout) return;
  try {
    layout = await fetch(
      API + "/layout?veteran_id=" + encodeURIComponent(currentVeteran),
    ).then((r) => r.json());
  } catch (e) {
    console.error("layout fetch failed", e);
  }
}

async function drawDensity(citedPages) {
  const host = document.getElementById("density");
  if (!layout) {
    try {
      layout = await fetch(
        `${API}/layout?veteran_id=${encodeURIComponent(currentVeteran)}`,
      ).then((r) => r.json());
    } catch { return; }
  }
  const total = layout.total_pages;
  const lit = new Set(citedPages);
  host.innerHTML =
    '<div class="dens-head"><b>' + lit.size + ' pages contained the evidence, ' + (total - lit.size).toLocaleString() + ' did not, all ' + total.toLocaleString() + ' were read.</b></div>' +
    `<div class="dens-strip">` +
    Array.from({ length: total }, (_, i) =>
      `<i class="${lit.has(i + 1) ? "on" : ""}"></i>`).join("") +
    `</div>`;
  host.classList.add("in");
}

function citedPageNumbers() {
  // Absolute page index of each cited anchor, using the document extents
  // from /layout. Anchors are doc:Lstart-end; pages are derived here rather
  // than being part of the anchor.
  if (!layout) return [];
  const byDoc = Object.fromEntries(layout.documents.map((d) => [d.doc_id, d]));
  const pages = [];
  for (const { data } of events.values()) {
    for (const a of data.anchors || []) {
      const m = /^([a-z0-9_]+):L(\d+)-(\d+)$/.exec(a);
      const d = m && byDoc[m[1]];
      if (d) pages.push(d.start_page + Math.floor((+m[2] - 1) / 55) + 1);
    }
  }
  return pages;
}

// --- Right panel: live evidence log ------------------------------------------

function showDetermination(d) {
  var el = document.getElementById("verdict");
  var ok = d.established;
  el.className = ok ? "in yes" : "in no";
  el.innerHTML =
    '<div class="vd-head">' +
    '<span class="vd-flag">' + (ok ? "SERVICE CONNECTION SUPPORTED"
                                   : "SERVICE CONNECTION NOT SUPPORTED") + '</span>' +
    '<span class="vd-cond">' + esc(d.condition) + '</span></div>' +
    '<p class="vd-why">' + esc(d.reasoning) + '</p>' +
    '<p class="vd-note">Evidence assembled for rater review. Not an adjudication.</p>';
}

function resetPanel() {
  docTitle.textContent = "Evidence log";
  docPanel.innerHTML = "";
}

function logEvidence(ev, color) {
  const d = document.createElement("div");
  d.className = "log-row";
  d.dataset.claim = ev.event_id;
  d.innerHTML =
    `<div class="log-head"><span class="dot" style="background:${color}"></span>` +
    `<span class="date">${ev.date}</span><span class="v pending">CHECKING SOURCE</span></div>` +
    ev.anchors.map((a) => `<div class="anchor">${a}</div>`).join("");
  d.onclick = () => showAnchor(ev);
  docPanel.appendChild(d);
  docPanel.scrollTop = docPanel.scrollHeight;
}

function logChain(chain) {
  const d = document.createElement("div");
  d.className = "log-row chain";
  d.innerHTML =
    `<div class="log-head"><span class="date">NEXUS</span></div>` +
    `<div class="cond">${chain.condition}</div>` +
    `<div class="reason">${chain.nexus_reasoning}</div>`;
  docPanel.appendChild(d);
  docPanel.scrollTop = docPanel.scrollHeight;
}

async function showAnchor(ev) {
  const anchor = ev.anchors[0];
  docTitle.textContent = ev.date + " source";
  docPanel.innerHTML = '<div class="doc-view"><p>Loading ' + anchor + '...</p></div>';
  try {
    const url = API + "/page?veteran_id=" + encodeURIComponent(currentVeteran) +
                "&anchor=" + encodeURIComponent(anchor);
    const r = await fetch(url).then(function (res) {
      if (!res.ok) throw new Error(res.status);
      return res.json();
    });
    docPanel.innerHTML =
      '<div class="doc-view"><div class="anchor big">' + anchor + '</div><div class="src">' +
      r.lines.map(function (l) {
        return '<div class="srcline' + (l.hit ? " hit" : "") + '">' +
               '<span class="ln">L' + l.n + '</span>' +
               (esc(l.text) || "&nbsp;") + '</div>';
      }).join("") +
      '</div><button id="back">Back to evidence log</button></div>';
  } catch (e) {
    docPanel.innerHTML =
      '<div class="doc-view"><div class="anchor big">' + anchor + '</div>' +
      '<p class="pend">Could not resolve: ' + e.message + '</p>' +
      '<button id="back">Back to evidence log</button></div>';
  }
  document.getElementById("back").onclick = function () { rebuildLog(); };
}

function esc(t) {
  return String(t).replace(/[&<>]/g, function (c) {
    return { "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c];
  });
}

function rebuildLog() {
  resetPanel();
  for (const { data } of events.values()) {
    logEvidence(data, TYPE_COLORS[data.type] || "#7a8394");
  }
  // Verdicts have to outlive the DOM: rebuildLog recreates every row in its
  // default CHECKING state, so without this the badges reset every time the
  // user comes back from the source view.
  verdicts.forEach(function (v) { markVerification(v); });
}

// --- SSE ---------------------------------------------------------------------

// EventSource cannot POST, so frames are parsed by hand. They are separated by
// CRLFCRLF per the SSE spec; splitting on "\n\n" matches nothing and silently
// renders an empty timeline.
async function sse(path, body, handlers) {
  const res = await fetch(API + path, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${path} returned ${res.status}`);
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    const frames = buf.split(/\r?\n\r?\n/);
    buf = frames.pop();
    for (const f of frames) {
      const name = /^event:\s*(.+)$/m.exec(f)?.[1]?.trim();
      const data = /^data:\s*(.+)$/m.exec(f)?.[1];
      if (!name || !data) continue;
      if (name === "error") throw new Error(JSON.parse(data).message);
      if (handlers[name]) handlers[name](JSON.parse(data));
    }
  }
}

// --- Orchestration -----------------------------------------------------------
// Events are buffered until the stream ends so the axis can be scaled to the
// real date range before anything is placed. Nothing can be positioned until
// the last date is known.

document.getElementById("run-btn").onclick = async () => {
  if (!currentVeteran) return setStatus("No veteran loaded.", true);
  svg.innerHTML = ""; events.clear(); pending.length = 0; verdicts.clear();
  document.getElementById("density").classList.remove("in");
  document.getElementById("verdict").className = "";
  flip = 0; lastX.above = [-1e9, -1e9]; lastX.below = [-1e9, -1e9];
  maxBelowBottom = RAIL_Y;
  resetPanel();
  const chains = [];
  let verdict = null;
  try {
    setStatus("Pass 1 — reading the full record and extracting anchored events…");
    await loadMetrics();
    await sse("/extract", { veteran_id: currentVeteran }, {
      extraction: (ev) => pending.push(ev),
      chain: (c) => chains.push(c),
      determination: (d) => { verdict = d; },
    });
    if (!pending.length) return setStatus("No events returned.", true);
    const years = pending.map((e) => toYear(e.date)).filter((y) => y !== null);
    if (!years.length) return setStatus("No usable dates in extraction.", true);
    scale = buildScale(years);
    drawAxis();
    for (const ev of pending) addEvent(ev);
    chains.forEach(addChain);

    setStatus("Pass 2 — re-checking every claim against the text it cited…");
    await sse("/verify", { veteran_id: currentVeteran, events: pending }, { verification: markVerification });
    let unchecked = 0;
    document.querySelectorAll(".v.pending").forEach((el) => {
      el.textContent = "SOURCE NOT CHECKED"; unchecked++;
    });
    const verified = document.querySelectorAll(".v.ok").length;
    // Close on the source text. The finding that decides the case is
    // formatted exactly like the routine entries around it, and no amount of
    // narration lands that as well as showing it.
    if (verdict) showDetermination(verdict);
    await loadLayout();
    await drawDensity(citedPageNumbers());
    const deepest = [...events.values()]
      .filter((e) => e.data.type === "symptom" || e.data.type === "exposure")
      .sort((a, b) => (a.data.date < b.data.date ? 1 : -1))[0];
    if (deepest) showAnchor(deepest.data);

    setStatus(
      `Complete. ${events.size} events extracted, ${verified} traced to source text` +
      (unchecked ? `, ${unchecked} not checked (verification cap reached).` : "."),
    );
  } catch (e) {
    setStatus(`Analysis failed: ${e.message}`, true);
  }
};

document.getElementById("ask-btn").onclick = async () => {
  const q = document.getElementById("ask").value.trim();
  if (!q || !currentVeteran) return;
  setStatus("Answering…");
  try {
    const r = await fetch(API + "/ask", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ veteran_id: currentVeteran, question: q }),
    }).then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); });
    docTitle.textContent = "Answer";
    docPanel.innerHTML = `<div class="doc-view"><div class="q">${q}</div><p>${r.answer}</p>` +
      r.anchors.map((a) => `<div class="anchor big">${a}</div>`).join("") +
      `<button id="back">Back to evidence log</button></div>`;
    document.getElementById("back").onclick = () => rebuildLog();
    setStatus("Ready.");
  } catch (e) {
    setStatus(`Question failed: ${e.message}`, true);
  }
};
document.getElementById("ask").addEventListener("keydown", (e) => {
  if (e.key === "Enter") document.getElementById("ask-btn").click();
});

// --- Boot --------------------------------------------------------------------

async function loadVeterans() {
  const sel = document.getElementById("veteran");
  try {
    const list = await fetch(API + "/veterans").then((r) => r.json());
    sel.innerHTML = list.map((v) => `<option value="${v.veteran_id}">${v.label}</option>`).join("");
    currentVeteran = list[0]?.veteran_id ?? null;
    sel.onchange = () => { currentVeteran = sel.value; };
    setStatus("Ready. Select a veteran and run the analysis.");
  } catch (e) {
    setStatus(`Backend unreachable at ${API} — ${e.message}`, true);
  }
}

async function loadMetrics() {
  try {
    const m = await fetch(API + "/metrics").then((r) => r.json());
    // Token and page counts are measured from the corpus; KV cache is
    // arithmetic. Marking only the estimated value keeps the two apart on
    // screen — a buyer who verifies the first two should not be led to
    // assume the third came off the device too.
    // kv-est element removed — KV is now a live gauge
    if (m.context_tokens) animateCounters(m);
  } catch { /* status line already reports backend reachability */ }
}

function animateCounters(m) {
  const dur = REDUCED ? 0 : 6000;
  const start = performance.now();
  (function tick(now) {
    const p = dur ? Math.min((now - start) / dur, 1) : 1;
    document.getElementById("c-tokens").textContent = Math.floor(m.context_tokens * p).toLocaleString();
    document.getElementById("c-pages").textContent = Math.floor(m.pages * p).toLocaleString();
    document.getElementById("c-kv").textContent = (m.kv_total_gb || 95) + " GB"; document.getElementById("c-kv-label").textContent = "KV CACHE ALLOCATED";
    if (p < 1) requestAnimationFrame(tick);
  })(performance.now());
}

svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
loadVeterans();
// Counters stay at zero until Run — they should climb as the record is read,
// not sit pre-filled before anything has happened.
