"use strict";

// ---------- helpers ----------
async function api(path, opts) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  if (res.status === 401 && !path.startsWith("/api/auth/")) {
    showLogin();
    throw new Error(t("Connexion requise"));
  }
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch (_) {}
    // A refused field (422) comes as a list of problems.
    if (Array.isArray(detail)) detail = detail.map(d => d.msg || "").filter(Boolean).join(" · ") || res.statusText;
    throw new Error(tServer(detail));
  }
  return res.status === 204 ? null : res.json();
}

const GB = 1e9;
function fmtBytes(b) {
  if (b == null) return "—";
  if (b >= GB) return (b / GB).toFixed(2) + " " + t("Go");
  if (b >= 1e6) return (b / 1e6).toFixed(0) + " " + t("Mo");
  return (b / 1e3).toFixed(0) + " " + t("Ko");
}
function fmtBitrate(bps) {
  if (!bps) return "—";
  return (bps / 1e6).toFixed(1) + " Mb/s";
}
function fmtDur(s) {
  if (s == null || s < 0) return "—";
  if (s < 60) return t("< 1 min");
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  if (h >= 48) return t("{d} j {h} h", { d: Math.floor(h / 24), h: h % 24 });
  return h > 0 ? `${h}h${String(m).padStart(2, "0")}` : t("{m} min", { m });
}
// Wall-clock time in `inS` seconds: "21:10", "demain 05:30", "jeu. 14:00".
function fmtAt(inS) {
  const d = new Date(Date.now() + Math.max(0, inS) * 1000), now = new Date();
  const hm = d.toLocaleTimeString(I18N.locale, { hour: "2-digit", minute: "2-digit" });
  const days = Math.round((new Date(d.toDateString()) - new Date(now.toDateString())) / 864e5);
  if (days <= 0) return hm;
  if (days === 1) return t("demain {hm}", { hm });
  return d.toLocaleDateString(I18N.locale, { weekday: "short" }) + " " + hm;
}
// Queue estimates are relative to when /api/jobs answered.
function sinceJobs(inS) { return inS - (Date.now() - (state.jobsAt || Date.now())) / 1000; }
// "≈ 6h40" / "~ 6h40" (rough) / "< 1 min".
function fmtEst(sec, approx) {
  return sec < 60 ? t("< 1 min") : `${approx ? "~" : "≈"} ${fmtDur(sec)}`;
}
function fmtRes(w, h) { return w && h ? `${w}×${h}` : "—"; }
// Short resolution label for compact cards (2160p / 1080p / 720p...).
function resLabel(w, h) {
  if (!w || !h) return "—";
  if (h >= 2000 || w >= 3800) return "4K";
  return `${h}p`;
}
function esc(s) { return String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }
// "Dune Part Two (2024)" from the parsed title, falling back to the filename.
function movieTitle(m) {
  if (!m.title) return m.filename || "";
  return m.year ? `${m.title} (${m.year})` : m.title;
}
// plural(n, one, many), t() and tn() come from i18n.js.

let toastTimer;
// `action` = { label, run }: a button in the toast (e.g. "Annuler").
function toast(msg, bad, action) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  if (action) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "toast-act"; b.textContent = action.label;
    b.addEventListener("click", () => { el.classList.add("hidden"); action.run(); });
    el.append(" ", b);
  }
  el.className = "toast" + (bad ? " bad" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), action ? 8000 : 4000);
}

// ---------- icons (inline SVG, stroke = currentColor) ----------
const ICON_PATHS = {
  scan: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  film: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 4v16M17 4v16M3 9h4M17 9h4M3 15h4M17 15h4"/>',
  tv: '<rect x="3" y="6" width="18" height="13" rx="2"/><path d="m8 2 4 4 4-4"/>',
  map: '<rect x="3" y="3" width="8" height="11" rx="1.5"/><rect x="13" y="3" width="8" height="6" rx="1.5"/><rect x="13" y="11" width="8" height="10" rx="1.5"/><rect x="3" y="16" width="8" height="5" rx="1.5"/>',
  queue: '<path d="M4 6h16M4 12h16M4 18h10"/><path d="m17 16 3 2-3 2z" fill="currentColor"/>',
  logs: '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6M8 13h8M8 17h5"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
  more: '<circle cx="5" cy="12" r="1.6" fill="currentColor"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><circle cx="19" cy="12" r="1.6" fill="currentColor"/>',
  disk: '<path d="M4 4h12l4 4v12H4z"/><path d="M8 4v5h7V4M8 20v-6h8v6"/>',
  check: '<path d="m5 12 5 5 9-10"/>',
  pause: '<rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/>',
  play: '<path d="M7 5v14l12-7z"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
  trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  back: '<path d="M15 18l-6-6 6-6"/>',
  chevron: '<path d="m9 6 6 6-6 6"/>',
  sliders: '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
  fold: '<path d="m7 15 5-5 5 5"/>',
  chart: '<path d="M12 3a9 9 0 1 0 9 9h-9z"/><path d="M15 3.5A9 9 0 0 1 20.5 9H15z"/>',
  refresh: '<path d="M20 12a8 8 0 1 1-2.3-5.7L20 8"/><path d="M20 3v5h-5"/>',
  broom: '<path d="M14 4 9 14M5 20l4-6 6 3-2 3z"/>',
  undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-3"/>',
  expand: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
  download: '<path d="M12 4v11"/><path d="m7 10 5 5 5-5"/><path d="M5 20h14"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
};
function icon(name, cls = "") {
  return `<svg class="ic ${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON_PATHS[name] || ""}</svg>`;
}
function emptyState(iconName, title, text, cta) {
  return `<div class="empty">${icon(iconName, "e-icon")}
    <div class="e-title">${esc(title)}</div>
    ${text ? `<div>${esc(text)}</div>` : ""}
    ${cta ? `<a class="btn" href="${cta.href}">${esc(cta.label)}</a>` : ""}</div>`;
}

// ---------- layout mode ----------
const phoneMQ = window.matchMedia("(max-width: 760px)");
const isPhone = () => phoneMQ.matches;
phoneMQ.addEventListener("change", () => { renderNav(); render(); });

// ---------- state ----------
const LS = {
  get(k, d) { try { const v = localStorage.getItem("vlo-" + k); return v == null ? d : JSON.parse(v); } catch (_) { return d; } },
  set(k, v) { try { localStorage.setItem("vlo-" + k, JSON.stringify(v)); } catch (_) {} },
};
const state = {
  view: "scan",
  profiles: [],
  movies: [],
  series: [],
  openSeries: null,      // {slug, ...} detail
  jobs: [],
  queuePaused: false,    // global queue pause (running encodes frozen, no new jobs start)
  queueStopped: false,   // queue stopped: running work finishes, no new jobs start
  queueAuto: null,       // {hold: "schedule"|"busy"|null, override, resume_at}: see extras.js
  queueExpanded: new Set(), // series/season groups unfolded in the queue (folded by default)
  openChecks: new Set(), // job ids whose validation details are expanded
  selMovies: new Set(),
  selEpisodes: new Set(), // episode file ids selected in the open series
  selSeries: new Set(),   // whole series (slugs) selected in the series list
  openSeasons: new Set(), // "slug|season" unfolded in the series view (folded by default)
  movieSort: { key: "yield", dir: "desc" },
  seriesSort: { key: "yield", dir: "desc" },
  movieQuery: "",
  scans: {}, // scan_id -> {scan_id, root, running, done, total, probed, cached, errors, current_path}
  scanRoots: [],
  sys: null,
  encOpen: false,        // phone: encode settings expanded in the selection bar
  // Library map (treemap) view
  mapMode: LS.get("mapMode", "overview"),         // "overview" (volume.js) | "tree" (treemap)
  mapFiles: [],                                   // flat /api/files payload
  mapScans: [],                                   // persisted scan roots from /api/scans
  mapHidden: { scans: new Set(), cats: new Set() },
  mapFocus: null,                                 // node path of the drilled-into folder
  mapSel: null,                                   // selected file (dict) for the detail panel
  mapPanelCollapsed: false,
  mapZoom: { scale: 1, tx: 0, ty: 0 },
  mapLoaded: false,
  codec: LS.get("codec", "X265"),
  eight_bit: LS.get("eight_bit", false),
  profile: LS.get("profile", "Light"),
};

// ---------- websocket ----------
let ws;
function connectWS() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws`);
  ws.onopen = () => setConn(true);
  ws.onclose = (ev) => {
    setConn(false);
    if (ev.code === 4401) return showLogin();  // not logged in: no reconnect loop
    setTimeout(connectWS, 2000);
  };
  ws.onmessage = (ev) => handleWS(JSON.parse(ev.data));
}
function setConn(on) {
  document.getElementById("ws-dot").className = "dot " + (on ? "online" : "offline");
  document.getElementById("ws-label").textContent = on ? t("connecté") : t("hors ligne");
  document.getElementById("conn").title = on ? t("Connecté au serveur") : t("Serveur injoignable — reconnexion…");
}
// Re-render the queue at most ~4x/s: progress messages arrive per job and per
// second; a full re-render each time makes buttons flicker on slow phones.
let queueRenderPending = false;
function renderQueueSoon() {
  if (queueRenderPending) return;
  queueRenderPending = true;
  setTimeout(() => {
    queueRenderPending = false;
    if (state.view !== "queue") return;
    // Don't yank an open action menu from under the user's finger.
    if (document.querySelector(".menu")) return renderQueueSoon();
    renderQueue();
  }, 250);
}
function handleWS(m) {
  switch (m.type) {
    case "snapshot": {
      // Keep the time estimates (only /api/jobs computes them), then refresh.
      const prev = new Map(state.jobs.map(j => [j.id, j]));
      state.jobs = (m.jobs || []).map(j => ({ ...j, est: j.est || prev.get(j.id)?.est,
        media_excluded: j.media_excluded ?? prev.get(j.id)?.media_excluded }));
      fetchJobs();
      if (m.scans) { state.scans = {}; m.scans.forEach((s) => { state.scans[s.scan_id] = s; }); }
      refreshQueueBadge();
      if (state.view === "queue" || state.view === "scan") render();
      break;
    }
    case "scan_progress": {
      const s = state.scans[m.scan_id] || (state.scans[m.scan_id] = { scan_id: m.scan_id });
      Object.assign(s, m, { running: true });
      if (state.view === "scan") renderScanProgress();
      break;
    }
    case "scan_done":
      if (state.scans[m.scan_id]) state.scans[m.scan_id].running = false;
      if (state.view === "scan") { renderScanProgress(); loadExcluded(); loadScanRoots(); }
      state.mapLoaded = false; // the map refetches on next visit
      if (state.view === "map") renderMap();
      reloadLibrary();
      toast(t("Scan terminé — {root}", { root: m.root || "" }));
      break;
    case "job_progress":
      patchJob(m.job_id, { progress: m.progress, speed: m.speed, eta_s: m.eta_s, state: m.state });
      refreshTitle();
      renderQctl();
      renderQueueSoon();
      break;
    case "job_state":
      patchJob(m.job_id, { state: m.state, error_message: m.error });
      // Fetch fresh job for validation / sizes.
      fetchJobs();
      if (m.state === "DONE" || m.state === "RESTORED") loadStats();
      break;
    case "stats":
      setStats(m.total_gain_bytes, m.total_encodes_done);
      break;
    case "queue":
      if (typeof m.paused === "boolean") state.queuePaused = m.paused;
      if (typeof m.stopped === "boolean") state.queueStopped = m.stopped;
      if (m.auto) state.queueAuto = m.auto;
      refreshQueueBadge(m);
      renderQueueSoon();
      break;
    case "system":
      renderSysmon(m);
      break;
    case "media_updated":
      // A processed file was re-probed/re-scored -> refresh the library views.
      reloadLibrary();
      if (state.view === "series" && state.openSeries) {
        refreshSeriesDetail().then(() => { if (state.view === "series") renderSeriesDetail(); });
      }
      break;
  }
}
function patchJob(id, fields) {
  const j = state.jobs.find(j => j.id === id);
  if (j) Object.assign(j, fields);
}
async function fetchJobs() {
  try {
    const r = await api("/api/jobs");
    state.jobs = r.jobs;
    state.queuePaused = !!r.paused;
    state.queueStopped = !!r.stopped;
    state.queueAuto = r.auto || null;
    state.queueEst = r.estimate || null;
    state.jobsAt = Date.now();
    refreshQueueBadge();
    if (state.view === "queue") render();
  } catch (_) {}
}
// Estimates move with time: refresh the queue now and then while it is shown.
setInterval(() => { if (state.view === "queue" && !document.hidden) fetchJobs(); }, 30000);
function setStats(totalGain, count) {
  const el = document.getElementById("gain-total");
  if (!el) return;
  if (!count) { el.classList.add("hidden"); return; }
  el.classList.remove("hidden");
  el.innerHTML = `${icon("disk")}<span>${fmtBytes(totalGain)}</span><span class="gt-long">${tn(count, "économisés · {n} réencodage", "économisés · {n} réencodages")}</span>`;
  el.title = tn(count, "{size} économisés grâce à {n} réencodage validé", "{size} économisés grâce à {n} réencodages validés", { size: fmtBytes(totalGain) });
  fitTopbar();
}
async function loadStats() {
  try {
    const s = await api("/api/stats");
    setStats(s.total_gain_bytes, s.total_encodes_done);
  } catch (_) {}
}
function sysParts(d) {
  return {
    cpu: d && d.cpu_percent != null ? Math.round(d.cpu_percent) : null,
    mem: d && d.mem_percent != null ? Math.round(d.mem_percent) : null,
    temp: d && d.temp_c != null ? Math.round(d.temp_c) : null,
  };
}
function renderSysmon(d) {
  const el = document.getElementById("sysmon");
  if (!el || !d) return;
  state.sys = d;
  const firstShow = el.classList.contains("hidden");
  el.classList.remove("hidden");
  const { cpu, mem, temp } = sysParts(d);
  const hot = cpu != null && cpu >= 85 ? "hot" : "";
  el.innerHTML =
    `<span class="sysmon-item">
       <span class="sysmon-k">CPU</span>
       <span class="sysmon-bar"><span class="${hot}" style="width:${cpu ?? 0}%"></span></span>
       <span class="sysmon-v">${cpu != null ? cpu + "%" : "—"}</span>
     </span>
     <span class="sysmon-item"><span class="sysmon-k">RAM</span>
       <span class="sysmon-v">${mem != null ? mem + "%" : "—"}</span></span>` +
    (temp != null ? `<span class="sysmon-item"><span class="sysmon-v">${temp}°C</span></span>` : "");
  el.title =
    `CPU ${cpu ?? "—"}%` +
    (mem != null ? ` · RAM ${mem}% (${fmtBytes(d.mem_used_bytes)} / ${fmtBytes(d.mem_total_bytes)})` : "") +
    (temp != null ? ` · ${temp}°C (${d.temp_source})` : " · " + t("température indisponible"));
  const sheetSys = document.getElementById("sheet-sys");
  if (sheetSys) sheetSys.innerHTML = sysLine();
  if (firstShow) fitTopbar();
}
function sysLine() {
  const { cpu, mem, temp } = sysParts(state.sys);
  return `<span>CPU <strong>${cpu ?? "—"}%</strong></span><span>RAM <strong>${mem ?? "—"}%</strong></span>` +
    (temp != null ? `<span><strong>${temp}°C</strong></span>` : "");
}
async function loadSysmon() {
  try { renderSysmon(await api("/api/system")); } catch (_) {}
}
function activeJobs() {
  return state.jobs.filter(j => !TERMINAL_STATES.includes(j.state)).length;
}
function refreshQueueBadge() {
  const active = activeJobs();
  document.querySelectorAll(".q-badge").forEach(b => {
    b.textContent = active;
    b.classList.toggle("hidden", active === 0);
  });
  refreshTitle();
  renderQctl();
}

// ---------- queue control (top bar, every page) ----------
// The queue only runs when started: adding files never starts an encode.
function queueStatus() {
  const c = (st) => state.jobs.filter(j => st.includes(j.state)).length;
  const enc = state.jobs.filter(j => j.state === "ENCODING");
  const busy = c(["COPYING_IN", "ENCODING", "VALIDATING"]);
  const waiting = c(["QUEUED", "READY"]);
  let mode;
  if (state.queuePaused) mode = "paused";
  else if (state.queueStopped) mode = busy ? "finishing" : "stopped";
  else mode = busy || waiting ? "running" : "idle";
  // Launched, but waiting for the time window / for the PC to be free.
  if (!state.queuePaused && !state.queueStopped && autoHold() && (waiting || c(["PAUSED"]))) mode = "held";
  const pct = enc.length ? Math.round(Math.min(...enc.map(j => (j.progress || 0) * 100))) : null;
  return { mode, busy, waiting, enc: enc.length, pct, live: c(["COPYING_IN", "ENCODING", "PAUSED"]) };
}
// Queue stopped but work still running: what, and until when. The encodes in
// progress go to their end (hours for a film); a finished encode is then
// checked (the whole file is decoded: ffmpeg keeps the CPU busy for minutes).
function stopProgress() {
  const enc = state.jobs.filter(j => j.state === "ENCODING");
  const left = enc.map(j => j.est && j.est.remaining_s).filter(x => x != null);
  return {
    enc: enc.length,
    val: state.jobs.filter(j => j.state === "VALIDATING").length,
    // Known only when every running encode has an estimate.
    leftS: enc.length && left.length === enc.length ? Math.max(0, sinceJobs(Math.max(...left))) : null,
  };
}
function stopBannerText(nLive) {
  const p = stopProgress();
  if (p.enc && p.leftS != null) {
    const time = fmtAt(p.leftS);
    if (p.val) return t("Arrêt en cours : {enc} en encodage (fin vers {time}), {val} en vérification. Rien de nouveau ne démarre.", { enc: p.enc, val: p.val, time });
    return tn(p.enc, "Arrêt en cours : {n} encodage se termine, fin vers {time}. Rien de nouveau ne démarre.",
      "Arrêt en cours : {n} encodages se terminent, fin vers {time}. Rien de nouveau ne démarre.", { time });
  }
  if (!p.enc && p.val) return tn(p.val, "File arrêtée. Vérification de {n} fichier encodé en cours (quelques minutes).",
    "File arrêtée. Vérification de {n} fichiers encodés en cours (quelques minutes).");
  return tn(nLive, "Arrêt en cours : {n} traitement se termine, aucun nouveau ne démarre.", "Arrêt en cours : {n} traitements se terminent, aucun nouveau ne démarre.");
}
// After adding files: say whether they will start or wait for "Lancer".
function addedMsg(what) {
  return state.queueStopped || state.queuePaused
    ? t("{what} à la file · « Lancer » en haut pour démarrer", { what }) : t("{what} à la file", { what });
}
async function queueCmd(url, msg) {
  try { await api(url, { method: "POST" }); toast(msg); fetchJobs(); }
  catch (e) { toast(e.message, true); }
}
function launchQueue() { return queueCmd("/api/jobs/resume-all", t("File lancée")); }
// Small choice dialog: resolves with the chosen value, or null if dismissed.
function askChoice(title, text, choices) {
  return new Promise((resolve) => {
    const dlg = document.createElement("dialog");
    dlg.className = "ask";
    dlg.innerHTML = `<h3>${esc(title)}</h3>${text ? `<p class="muted">${text}</p>` : ""}
      <div class="ask-btns">${choices.map((c, i) =>
        `<button class="btn ${c.cls || "ghost"}" data-i="${i}">${c.label}${c.hint ? `<small>${c.hint}</small>` : ""}</button>`).join("")}
        <button class="btn ghost" data-i="-1">${t("Annuler")}</button></div>`;
    document.body.appendChild(dlg);
    let val = null;
    dlg.addEventListener("click", (e) => {
      const b = e.target.closest("button[data-i]");
      if (b) { const i = +b.dataset.i; val = i < 0 ? null : choices[i].value; dlg.close(); }
      else if (e.target === dlg) dlg.close();  // tap outside
    });
    dlg.addEventListener("close", () => { dlg.remove(); resolve(val); });
    dlg.showModal();
  });
}
async function askStop(q) {
  const choices = [];
  if (q.mode !== "finishing" && q.busy) choices.push({ value: "after", label: t("Après les encodages en cours"),
    hint: t("ils se terminent, rien de nouveau ne démarre") });
  if (q.live) choices.push({ value: "now", cls: "bad", label: t("Maintenant"),
    hint: tn(q.live, "{n} encodage perdu, remis en file", "{n} encodages perdus, remis en file") });
  if (!choices.length) return;
  const v = await askChoice(t("Arrêter les traitements ?"), "", choices);
  if (v === "after") queueCmd("/api/jobs/stop-after-current", t("Arrêt après les encodages en cours"));
  if (v === "now") queueCmd("/api/jobs/stop-now", t("File arrêtée, encodages remis en attente"));
}
let qctlLast = "";
function renderQctl() {
  const el = document.getElementById("qctl");
  if (!el) return;
  const q = queueStatus();
  if (q.mode === "idle" || (q.mode === "stopped" && !q.waiting)) {
    const was = qctlLast;
    el.classList.add("hidden"); el.innerHTML = ""; qctlLast = "";
    if (was) fitTopbar();
    return;
  }
  el.classList.remove("hidden");
  const pct = q.pct != null ? `<span class="qctl-pct" title="${t("Encodage en cours")}">${t("{pct} %", { pct: q.pct })}</span>` : "";
  const stopBtn = `<button class="btn bad sm icon" data-q="stop" title="${t("Arrêter les traitements…")}" aria-label="${t("Arrêter les traitements")}">${icon("stop")}</button>`;
  let html;
  if (q.mode === "stopped") {
    html = `<button class="btn good sm" data-q="launch" title="${tn(q.waiting, "Lancer la file ({n} fichier en attente)", "Lancer la file ({n} fichiers en attente)")}">${icon("play")}<span>${t("Lancer")}</span><span class="qctl-n">${q.waiting}</span></button>`;
  } else if (q.mode === "running") {
    html = `${pct}<button class="btn ghost sm icon" data-q="pause" ${q.enc ? "" : "disabled"} title="${t("Pause")}" aria-label="${t("Pause")}">${icon("pause")}</button>${stopBtn}`;
  } else if (q.mode === "held") {
    html = `<span class="qctl-pct warn-txt qctl-held" title="${esc(autoHoldTitle())}">${icon("clock")}<span>${esc(autoHoldText())}</span></span><button class="btn good sm icon" data-q="now" title="${t("Lancer maintenant")}" aria-label="${t("Lancer maintenant")}">${icon("play")}</button>${stopBtn}`;
  } else if (q.mode === "paused") {
    html = `<span class="qctl-pct warn-txt">${t("En pause")}</span><button class="btn good sm icon" data-q="launch" title="${t("Reprendre")}" aria-label="${t("Reprendre")}">${icon("play")}</button>${stopBtn}`;
  } else {  // finishing
    const p = stopProgress();
    // Rounded to 5 min so the label (and the bar's layout) does not change every second.
    const left = p.leftS != null ? fmtDurShort(Math.max(300, Math.ceil(p.leftS / 300) * 300)) : null;
    const txt = left ? t("arrêt dans ≈ {dur}", { dur: left }) : !p.enc && p.val ? t("vérification…") : t("arrêt…");
    const short = left ? `≈ ${left}` : !p.enc && p.val ? t("vérif…") : t("arrêt…");
    html = `<span class="qctl-pct muted qctl-fin" title="${esc(stopBannerText(q.busy))}">${icon(left || p.enc ? "stop" : "check")}<span class="qf-long">${txt}</span><span class="qf-short">${short}</span></span>${q.live ? stopBtn : ""}`;
  }
  if (html === qctlLast) return;  // live % updates: no flicker, keeps focus
  qctlLast = html;
  el.innerHTML = html;
  fitTopbar();
  el.querySelectorAll("[data-q]").forEach(b => b.addEventListener("click", (e) => {
    e.stopPropagation();
    const a = b.dataset.q;
    if (a === "launch") launchQueue();
    else if (a === "now") runQueueNow();
    else if (a === "pause") queueCmd("/api/jobs/pause-all", t("File en pause"));
    else askStop(queueStatus());
  }));
}
// Tab title shows live progress, handy when the app sits in a background tab.
function refreshTitle() {
  const enc = state.jobs.filter(j => j.state === "ENCODING");
  const wait = state.jobs.filter(j => j.state === "AWAITING_CONFIRMATION").length;
  let prefix = "";
  if (enc.length) prefix = `${Math.round(Math.min(...enc.map(j => (j.progress || 0) * 100)))}% · `;
  else if (wait) prefix = `${t("{n} à valider", { n: wait })} · `;
  document.title = prefix + "VideoLibraryOptimizer";
}

// ---------- navigation (hash routes: #/view[/param]) ----------
const NAV = [
  { view: "scan", label: t("Scan"), icon: "scan", phone: true },
  { view: "movies", label: t("Films"), icon: "film", phone: true },
  { view: "series", label: t("Séries"), icon: "tv", phone: true },
  { view: "map", label: t("Carte"), icon: "map" },
  { view: "queue", label: t("File d'attente"), short: t("File"), icon: "queue", phone: true, badge: true },
  { view: "logs", label: t("Logs"), icon: "logs" },
  { view: "settings", label: t("Réglages"), icon: "settings" },
];
const VIEWS = new Set([...NAV.map(n => n.view), "preview"]);
// Sub-pages highlight their parent tab.
function navView() { return state.view === "preview" ? "queue" : state.view; }
function href(view, param) { return `#/${view}${param ? "/" + encodeURIComponent(param) : ""}`; }
function navigate(view, param) {
  const h = href(view, param);
  if (location.hash === h) route(); else location.hash = h;
}
function renderNav() {
  const badge = n => n.badge ? ` <span class="badge q-badge hidden">0</span>` : "";
  document.getElementById("tabs").innerHTML = NAV.map(n =>
    `<a class="tab ${navView() === n.view ? "active" : ""}" href="${href(n.view)}" title="${n.label}">${icon(n.icon)}<span class="${n.short ? "t-long" : ""}">${n.label}</span>${n.short ? `<span class="t-short">${n.short}</span>` : ""}${badge(n)}</a>`).join("");
  const moreActive = !NAV.find(n => n.view === navView() && n.phone);
  document.getElementById("bottomnav").innerHTML = NAV.filter(n => n.phone).map(n =>
    `<a class="bnav-item ${navView() === n.view ? "active" : ""}" href="${href(n.view)}">${icon(n.icon)}<span>${n.short || n.label}</span>${badge(n)}</a>`).join("") +
    `<button class="bnav-item ${moreActive ? "active" : ""}" id="bnav-more" type="button">${icon("more")}<span>${t("Plus")}</span></button>`;
  document.getElementById("bnav-more").addEventListener("click", openMoreSheet);
  refreshQueueBadge();
  fitTopbar();
}
// The top bar holds the tabs plus live controls whose width changes (queue
// state, language): when the tabs no longer fit, drop the least useful parts
// one by one (tab icons, app name, system monitor), then show the tabs as icons.
const TOPBAR_STEPS = ["tb-1", "tb-2", "tb-3", "tb-4"];
function fitTopbar() {
  const bar = document.querySelector(".topbar"), tabs = document.getElementById("tabs");
  if (!bar || !tabs) return;
  bar.classList.remove(...TOPBAR_STEPS);
  if (isPhone()) return;
  for (const step of TOPBAR_STEPS) {
    if (tabs.scrollWidth <= tabs.clientWidth + 1) break;
    bar.classList.add(step);
  }
}
window.addEventListener("resize", fitTopbar);

function openMoreSheet() {
  const items = NAV.filter(n => !n.phone).map(n =>
    `<a class="sheet-item ${state.view === n.view ? "active" : ""}" href="${href(n.view)}">${icon(n.icon)}${n.label}</a>`).join("");
  openSheet(`<div class="grip"></div>${items}<div class="sheet-sys" id="sheet-sys">${sysLine()}</div>`);
}
function openSheet(html) {
  const sheet = document.getElementById("sheet");
  sheet.innerHTML = html;
  sheet.classList.remove("hidden");
  document.getElementById("sheet-backdrop").classList.remove("hidden");
  sheet.querySelectorAll("a").forEach(a => a.addEventListener("click", closeSheet));
}
function closeSheet() {
  document.getElementById("sheet").classList.add("hidden");
  document.getElementById("sheet-backdrop").classList.add("hidden");
}
document.getElementById("sheet-backdrop").addEventListener("click", closeSheet);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeSheet(); closeMenus(); } });

async function route() {
  const [, view, param] = (location.hash || "").split("/");
  let v = VIEWS.has(view) ? view : (LS.get("view", "scan"));
  if (v === "preview" && !param) v = "queue";
  const changed = v !== state.view;
  if (state.view === "preview") pvStop();  // leaving or reloading: close the stream
  state.view = v;
  if (v !== "preview") LS.set("view", v);
  closeSheet(); closeMenus();
  renderNav();
  if (v === "series") {
    const slug = param ? decodeURIComponent(param) : null;
    if (slug && (!state.openSeries || state.openSeries.slug !== slug)) {
      try { state.openSeries = await api(`/api/series/${encodeURIComponent(slug)}?${cp()}`); state.selEpisodes = new Set(); }
      catch (e) { toast(e.message, true); state.openSeries = null; }
    } else if (!slug) {
      state.openSeries = null;
      try { await loadSeries(); } catch (_) {}  // counts change after an encode
    }
  }
  if (v === "preview") {
    if (changed) window.scrollTo(0, 0);
    return openPreview(+param);
  }
  render();
  if (changed) window.scrollTo(0, 0);
}
window.addEventListener("hashchange", route);

// Simple dropdown menus (overflow actions).
function closeMenus() {
  document.querySelectorAll(".menu").forEach(m => m.remove());
}
document.addEventListener("click", (e) => { if (!e.target.closest(".menu-wrap")) closeMenus(); });
function openMenu(anchor, items) {
  closeMenus();
  const menu = document.createElement("div");
  menu.className = "menu";
  menu.innerHTML = items.map((it, i) => it === "-" ? "<hr>" :
    `<button type="button" data-i="${i}" class="${it.danger ? "danger" : ""}" ${it.disabled ? "disabled" : ""}>${icon(it.icon)}${esc(it.label)}</button>`).join("");
  anchor.closest(".menu-wrap").appendChild(menu);
  // Not enough room below (last rows of a page): open upwards. Phones show a fixed sheet.
  if (!isPhone()) {
    const r = menu.getBoundingClientRect(), ar = anchor.getBoundingClientRect();
    if (r.bottom > window.innerHeight - 8 && ar.top - r.height - 12 > 0) menu.classList.add("up");
  }
  menu.querySelectorAll("button[data-i]").forEach(b => b.addEventListener("click", (e) => {
    e.stopPropagation(); closeMenus(); items[+b.dataset.i].run();
  }));
}

// ---------- data loads ----------
function cp() { return `codec=${state.codec}&profile=${encodeURIComponent(state.profile)}`; }

async function loadMovies() {
  state.movies = (await api(`/api/movies?${cp()}`)).movies;
}
async function loadSeries() {
  state.series = (await api(`/api/series?${cp()}`)).series;
}
async function loadScanRoots() {
  try { state.scanRoots = (await api("/api/scans")).scans || []; } catch (_) { state.scanRoots = []; }
  if (state.view === "scan") renderRecent();
}
async function clearCache(kind) {
  if (!confirm((kind === "movies" ? t("Vider le cache films ?") : t("Vider le cache séries ?")) + "\n" + t("Les fichiers sur le disque ne sont pas touchés ; un nouveau scan régénère le cache."))) return;
  try {
    const r = await api(`/api/${kind}`, { method: "DELETE" });
    toast(kind === "movies" ? t("Cache films vidé ({n} entrée(s))", { n: r.removed }) : t("Cache séries vidé ({n} entrée(s))", { n: r.removed }));
    if (kind === "movies") { state.selMovies = new Set(); await loadMovies(); renderMovies(); }
    else { state.openSeries = null; state.selEpisodes = new Set(); await loadSeries(); renderSeries(); }
  } catch (e) { toast(e.message, true); }
}
async function refreshSeriesDetail() {
  if (!state.openSeries) return;
  state.openSeries = await api(`/api/series/${encodeURIComponent(state.openSeries.slug)}?${cp()}`);
}
async function reloadLibrary() {
  try {
    await Promise.all([loadMovies(), loadSeries()]);
    if (state.view === "movies" || (state.view === "series" && !state.openSeries)) render();
  } catch (e) { toast(e.message, true); }
}

// Re-fetch the current view's gains/order when codec or profile changes.
async function onEncodeParamsChanged() {
  LS.set("codec", state.codec); LS.set("eight_bit", state.eight_bit); LS.set("profile", state.profile);
  try {
    if (state.view === "movies") { await loadMovies(); renderMovies(); }
    else if (state.view === "series") {
      if (state.openSeries) { await refreshSeriesDetail(); renderSeriesDetail(); }
      else { await loadSeries(); renderSeries(); }
    }
  } catch (e) { toast(e.message, true); }
}

// ---------- render dispatch ----------
const app = document.getElementById("app");
function render() {
  if (state.view === "scan") return renderScan();
  if (state.view === "movies") return renderMovies();
  if (state.view === "series") return renderSeries();
  if (state.view === "map") return renderMap();
  if (state.view === "queue") return renderQueue();
  if (state.view === "logs") return renderLogs();
  if (state.view === "settings") return renderSettings();
  if (state.view === "preview") return renderPreview();
}

// ---------- shared encode controls ----------
// Position-based quality descriptor (profiles are ordered quality -> compressed).
function profileTier(i, n) {
  if (i === 0) return t("qualité max");
  if (i === n - 1) return t("compression max");
  return t("intermédiaire");
}
function codecLabel() {
  return `${state.codec === "SVTAV1" ? "AV1" : "HEVC"} ${state.eight_bit ? "8-bit" : "10-bit"}`;
}
function encodeControls() {
  const n = state.profiles.length;
  const opts = state.profiles.map((p, i) =>
    `<option value="${esc(p.name)}" ${p.name === state.profile ? "selected" : ""}>${esc(p.name)} — ${profileTier(i, n)}</option>`).join("");
  return `
    <label class="field">
      <span>${t("Codec")}</span>
      <select id="sel-codec">
        <option value="X265" ${state.codec === "X265" && !state.eight_bit ? "selected" : ""}>HEVC x265 10-bit</option>
        <option value="X265-8" ${state.codec === "X265" && state.eight_bit ? "selected" : ""}>HEVC x265 8-bit</option>
        <option value="SVTAV1" ${state.codec === "SVTAV1" && !state.eight_bit ? "selected" : ""}>AV1 (SVT) 10-bit</option>
        <option value="SVTAV1-8" ${state.codec === "SVTAV1" && state.eight_bit ? "selected" : ""}>AV1 (SVT) 8-bit</option>
      </select>
    </label>
    <label class="field">
      <span>${t("Profil")}</span>
      <select id="sel-profile">${opts}</select>
    </label>`;
}
// Sticky action bar shared by Films and Séries: encode settings + summary + CTA.
// On a phone the two selects fold behind a one-line summary button.
function selectionBar(sumHtml, btnId, n) {
  return `<div class="selbar ${state.encOpen ? "open" : ""}" id="selbar">
    <div class="enc-fields order-0" style="display:contents">${encodeControls()}</div>
    <button type="button" class="enc-toggle order-1" id="enc-toggle">${icon("sliders")}<span>${codecLabel()}<br><span class="muted">${esc(state.profile)}</span></span></button>
    <div class="spacer"></div>
    <div class="sel-sum order-2" id="sel-sum">${sumHtml}</div>
    <button class="btn go order-3" id="${btnId}" ${n === 0 ? "disabled" : ""}>${t("Ajouter")}${n ? ` (${n})` : ""}</button>
  </div>`;
}
function bindSelectionBar() {
  const bar = document.getElementById("selbar");
  if (!bar) return;
  const fields = bar.querySelector(".enc-fields");
  // Desktop: selects inline (display:contents). Phone: a real grid row toggled open.
  if (isPhone()) fields.removeAttribute("style");
  document.getElementById("enc-toggle").addEventListener("click", () => {
    state.encOpen = !state.encOpen;
    bar.classList.toggle("open", state.encOpen);
  });
  const c = document.getElementById("sel-codec");
  const p = document.getElementById("sel-profile");
  c.addEventListener("change", () => {
    state.codec = c.value.startsWith("X265") ? "X265" : "SVTAV1";
    state.eight_bit = c.value.endsWith("-8");
    onEncodeParamsChanged();
  });
  p.addEventListener("change", () => { state.profile = p.value; onEncodeParamsChanged(); });
}
function selSummary(n, gain, unit, ids) {
  if (!n) return `<span class="muted">${unit === "film" ? t("Coche des films") : t("Coche des épisodes")}</span>`;
  const key = selEstKey(ids || []);
  const est = selEst.key === key ? selEst.html : "";
  return `<strong>${unit === "film" ? plural(n, "film") : plural(n, "épisode")}</strong><span class="g">−${fmtBytes(gain)}</span> <span class="sel-word">${t("estimés")}</span><span class="sel-est" id="sel-est">${est}</span>`;
}
// Encode time of the selected lot, computed by the server file by file.
const selEst = { key: "", html: "", seq: 0, timer: null };
function selEstKey(ids) { return `${state.codec}|${state.profile}|${[...ids].map(String).sort().join(",")}`; }
// `body` overrides the default {file_ids: ids} (e.g. whole series by slug).
function refreshSelEstimate(ids, body) {
  clearTimeout(selEst.timer);
  if (!ids.length) return;
  const key = selEstKey(ids);
  if (selEst.key === key) return;
  selEst.timer = setTimeout(async () => {
    const seq = ++selEst.seq;
    try {
      const r = await api("/api/jobs/estimate", {
        method: "POST",
        body: JSON.stringify({ codec: state.codec, profile_name: state.profile, eight_bit: state.eight_bit, ...(body || { file_ids: ids }) }),
      });
      if (seq !== selEst.seq) return;
      let html = "";
      if (r.count) {
        const tip = r.approx
          ? t("Estimation grossière : pas encore assez d'encodages mesurés avec ce réglage.")
          : tn(r.parallel, "Temps mesuré sur tes encodages précédents ({n} encodage en parallèle).", "Temps mesuré sur tes encodages précédents ({n} encodages en parallèle).");
        const after = r.queue_ahead ? (r.held ? " · " + t("après la file") : ` · ${t("fin vers {time}", { time: fmtAt(r.finish_in_s) })}`) : "";
        html = `<span class="est ${r.approx ? "approx" : ""}" title="${esc(tip)}">${fmtEst(r.lot_s, r.approx)}</span><span class="sel-fin">${after}</span>`;
      }
      selEst.key = key; selEst.html = html;
      const el = document.getElementById("sel-est");
      if (el) el.innerHTML = html;
    } catch (_) {}
  }, 300);
}
async function encodeIds(ids, label) {
  const r = await api("/api/jobs/batch", {
    method: "POST",
    body: JSON.stringify({ codec: state.codec, profile_name: state.profile, eight_bit: state.eight_bit, file_ids: ids }),
  });
  toast(addedMsg(label === "film" ? tn(r.count, "{n} film ajouté", "{n} films ajoutés") : tn(r.count, "{n} épisode ajouté", "{n} épisodes ajoutés")));
  fetchJobs();
  return r;
}

// Take files out of the proposals (or put them back). The toast offers to undo.
async function excludeMedia(body, excluded = true) {
  try {
    const r = await api("/api/media/exclude", { method: "POST", body: JSON.stringify({ ...body, excluded }) });
    for (const id of r.file_ids) { state.selMovies.delete(id); state.selEpisodes.delete(id); }
    if (excluded && body.series_slugs) body.series_slugs.forEach(s => state.selSeries.delete(s));
    await afterExclusionChange();
    const msg = excluded
      ? tn(r.count, "{n} fichier exclu des propositions", "{n} fichiers exclus des propositions")
      : tn(r.count, "{n} fichier réinclus", "{n} fichiers réinclus");
    toast(msg, false, r.count ? { label: t("Annuler"), run: () => excludeMedia({ file_ids: r.file_ids }, !excluded) } : null);
  } catch (e) { toast(e.message, true); }
}
async function afterExclusionChange() {
  await Promise.all([loadMovies(), loadSeries(), state.openSeries ? refreshSeriesDetail() : null]);
  fetchJobs();
  if (state.view === "movies" || state.view === "series") render();
  if (state.view === "scan") loadExcluded();
}
// "Fichiers exclus…": the Scan page, its excluded groups unfolded.
function showExcluded() {
  state.openExcl = new Set(["user", "no_gain"]);
  state.scrollExcl = true;
  if (state.view === "scan") loadExcluded(); else navigate("scan");
}

// ---------- SCAN ----------
function renderScan() {
  app.innerHTML = `
    <div class="page-head"><h2>${t("Scanner la bibliothèque")}</h2></div>
    ${state.movies.length || state.series.some(x => x.n_candidates) ? simpleCard() : ""}
    <div class="panel">
      <label class="field" style="margin-bottom:8px"><span>${t("Dossier à analyser (sous-dossiers inclus)")}</span></label>
      <div class="scan-form">
        <input type="text" id="scan-path" placeholder="/mnt/nas/films  ·  D:\\Films  ·  \\\\nas\\media" autocomplete="off" spellcheck="false" />
        <button class="btn" id="scan-btn">${icon("scan")}${t("Analyser")}</button>
      </div>
      <div class="recent" id="recent"></div>
      <label class="check-line" style="margin-top:6px"><input type="checkbox" id="scan-force" /> <span>${t("Tout ré-analyser")} <span class="muted">${t("(ignorer le cache)")}</span></span></label>
    </div>
    <div id="scan-prog"></div>
    <div id="excluded-panel"></div>`;
  document.getElementById("scan-btn").addEventListener("click", () => startScan());
  document.getElementById("scan-path").addEventListener("keydown", (e) => { if (e.key === "Enter") startScan(); });
  const saved = localStorage.getItem("vlo-path");
  if (saved) document.getElementById("scan-path").value = saved;
  renderRecent();
  renderScanProgress();
  loadExcluded();
}
// Previously scanned roots: one tap re-scans them (the common case on a phone).
function renderRecent() {
  const el = document.getElementById("recent");
  if (!el) return;
  const roots = (state.scanRoots || []).slice(0, 8);
  if (!roots.length) { el.innerHTML = ""; return; }
  el.innerHTML = `<span class="muted small" style="align-self:center">${t("Récents :")}</span>` + roots.map(r =>
    `<button type="button" data-root="${esc(r.display_path)}" title="${t("Ré-analyser {path}", { path: esc(r.display_path) })}">${icon("refresh", "small")} ${esc(shortPath(r.display_path))}</button>`).join("");
  el.querySelectorAll("[data-root]").forEach(b => b.addEventListener("click", () => {
    document.getElementById("scan-path").value = b.dataset.root;
    startScan(b.dataset.root);
  }));
}
function shortPath(p) {
  const parts = String(p).split(/[\\/]+/).filter(Boolean);
  return parts.length > 2 ? "…/" + parts.slice(-2).join("/") : p;
}
async function startScan(pathArg) {
  const input = document.getElementById("scan-path");
  const path = (pathArg || (input ? input.value : "")).trim();
  if (!path) return toast(t("Indique un dossier"), true);
  localStorage.setItem("vlo-path", path);
  const force = document.getElementById("scan-force")?.checked || false;
  try {
    const r = await api("/api/scan", { method: "POST", body: JSON.stringify({ root_path: path, force }) });
    state.scans[r.scan_id] = {
      scan_id: r.scan_id, root: path, running: true,
      done: 0, total: 0, probed: 0, cached: 0, errors: 0, current_path: "",
    };
    renderScanProgress();
    toast(t("Analyse démarrée"));
  } catch (e) { toast(e.message, true); }
}
async function cancelScan(id) {
  try { await api(`/api/scan/cancel/${id}`, { method: "POST" }); toast(t("Annulation…")); }
  catch (e) { toast(e.message, true); }
}
function renderScanProgress() {
  const el = document.getElementById("scan-prog");
  if (!el) return;
  // Running scans first, then the most recent finished ones.
  const sessions = Object.values(state.scans).sort((a, b) => (b.running - a.running));
  if (sessions.length === 0) { el.innerHTML = ""; return; }
  el.innerHTML = sessions.map((s) => {
    const pct = s.total ? Math.round(s.done / s.total * 100) : 0;
    return `
    <div class="panel scan-card">
      <div class="sc-head">
        <span class="chip ${s.running ? "hdr" : "good"}">${s.running ? t("Analyse…") : t("Terminé")}</span>
        <strong style="font-variant-numeric:tabular-nums">${s.done || 0}/${s.total || 0}</strong>
        <span class="spacer"></span>
        ${s.running ? `<button class="btn ghost sm" data-cancel-scan="${s.scan_id}">${t("Annuler")}</button>` : ""}
      </div>
      <div class="sc-root">${esc(s.root || "")}</div>
      <div class="bigprogress" style="margin-top:10px"><span style="width:${pct}%"></span></div>
      <div class="sc-stats">
        <span class="chip good">${t("{n} analysés", { n: s.probed || 0 })}</span>
        <span class="chip">${t("{n} en cache", { n: s.cached || 0 })}</span>
        ${s.errors ? `<span class="chip warn" title="${t("Fichiers que ffprobe n'a pas pu lire")}">${t("{n} illisibles", { n: s.errors })}</span>` : ""}
      </div>
      ${s.running && s.current_path ? `<div class="sc-cur">${esc(s.current_path)}</div>` : ""}
    </div>`;
  }).join("");
  el.querySelectorAll("[data-cancel-scan]").forEach((b) =>
    b.addEventListener("click", () => cancelScan(b.dataset.cancelScan)));
}

const EXCL_GROUPS = [
  { key: "user", label: t("Exclus par toi"), cls: "warn", hint: t("Plus proposés, même par le mode simple."), reinclude: true },
  { key: "no_gain", label: t("Sans gain à l'encodage"), cls: "bad", hint: t("L'encodage ne gagnait presque rien (ou grossissait le fichier)."), reinclude: true },
  { key: "reencoded", label: t("Déjà réencodés"), cls: "good", hint: t("Traités par l'application.") },
  { key: "incomplete", label: t("Incomplets"), cls: "bad", hint: t("La vidéo s'arrête avant la fin (téléchargement interrompu ?) : à retélécharger.") },
  { key: "unreadable", label: t("Illisibles"), cls: "bad", hint: t("Fichier corrompu ou tronqué : à remplacer.") },
  { key: "dolby_vision", label: "Dolby Vision", cls: "hdr", hint: t("Exclus par défaut (réglable).") },
  { key: "hdr10_plus", label: "HDR10+", cls: "hdr", hint: t("Exclus par défaut (réglable).") },
  { key: "efficient", label: t("Déjà efficaces"), cls: "", hint: t("Rien à gagner.") },
  { key: "other", label: t("Autres"), cls: "" },
];

async function loadExcluded() {
  const el = document.getElementById("excluded-panel");
  if (!el) return;
  let items;
  try { items = (await api("/api/excluded")).excluded; }
  catch (e) { el.innerHTML = ""; return; }
  if (!items.length) { el.innerHTML = ""; return; }

  const groups = EXCL_GROUPS
    .map(g => ({ ...g, files: items.filter(i => i.category === g.key) }))
    .filter(g => g.files.length);

  const open = state.openExcl || (state.openExcl = new Set());
  el.innerHTML = `<h3 style="margin:22px 0 10px">${t("Fichiers ignorés")} <span class="muted">(${items.length})</span></h3>` +
    groups.map(g => `
      <div class="season" id="excl-group-${g.key}">
        <div class="shead" data-excl="${g.key}">
          <span class="chip ${g.cls}">${g.files.length}</span>
          <span class="s-title">${g.label}</span>
          ${g.hint ? `<span class="muted small">${esc(g.hint)}</span>` : ""}
          <span class="spacer"></span><span class="muted">${icon("chevron")}</span>
        </div>
        <div class="body ${open.has(g.key) ? "" : "hidden"}" id="excl-${g.key}">
          ${g.reinclude && g.files.length > 1 ? `<div class="excl-row"><button class="btn ghost sm" data-reinc-all="${g.key}">${icon("undo")}${t("Tout réinclure ({n})", { n: g.files.length })}</button></div>` : ""}
          ${g.files.map(f => `
            <div class="excl-row${g.reinclude ? " with-act" : ""}">
              <div class="excl-txt">
                <div class="name">${esc(f.filename)}</div>
                <div class="path">${esc(f.path)}</div>
                ${f.reason && !g.reinclude ? `<div class="chip ${g.cls}" style="margin-top:6px">${esc(tServer(f.reason))}</div>` : ""}
              </div>
              ${g.reinclude ? `<button class="btn ghost sm" data-reinc="${f.id}">${icon("undo")}${t("Réinclure")}</button>` : ""}
            </div>`).join("")}
        </div>
      </div>`).join("");

  el.querySelectorAll("[data-excl]").forEach(h => h.addEventListener("click", () => {
    const k = h.dataset.excl;
    open.has(k) ? open.delete(k) : open.add(k);
    document.getElementById(`excl-${k}`).classList.toggle("hidden", !open.has(k));
  }));
  el.querySelectorAll("[data-reinc]").forEach(b => b.addEventListener("click", () =>
    excludeMedia({ file_ids: [+b.dataset.reinc] }, false)));
  el.querySelectorAll("[data-reinc-all]").forEach(b => b.addEventListener("click", () =>
    excludeMedia({ file_ids: items.filter(i => i.category === b.dataset.reincAll).map(i => i.id) }, false)));
  if (state.scrollExcl) {
    state.scrollExcl = false;
    const first = groups.find(g => g.reinclude);
    const target = first ? document.getElementById(`excl-group-${first.key}`) : el;
    target.scrollIntoView({ block: "start", behavior: "smooth" });
  }
}

// ---------- content type badge + manual override ----------
function typeBadge(item) {
  const ty = item.content_type === "animation"
    ? (item.is_anime ? { c: "hdr", l: t("Anime") } : { c: "warn", l: t("Animation") })
    : { c: "", l: t("Film") };
  return `<button type="button" class="chip ${ty.c} type-badge" data-type="${item.id}"
    title="${t("Type : {type} — toucher pour corriger", { type: ty.l })}">${ty.l}</button>`;
}
// Read-only type chip (e.g. for the series list, where there's no single file id).
function typeChip(content_type, is_anime, liveLabel = t("Film")) {
  const ty = content_type === "animation"
    ? (is_anime ? { c: "hdr", l: t("Anime") } : { c: "warn", l: t("Animation") })
    : { c: "", l: liveLabel };
  return `<span class="chip ${ty.c}" title="${t("Type : {type}", { type: ty.l })}">${ty.l}</span>`;
}
async function cycleContentType(id) {
  const item = state.movies.find(m => m.id === id)
    || (state.openSeries ? state.openSeries.seasons.flatMap(s => s.episodes).find(e => e.id === id) : null);
  if (!item) return;
  let payload;
  if (item.content_type !== "animation") payload = { content_type: "animation", is_anime: false };
  else if (!item.is_anime) payload = { content_type: "animation", is_anime: true };
  else payload = { content_type: "live_action", is_anime: false };
  try {
    await api(`/api/media/${id}/content_type`, { method: "POST", body: JSON.stringify(payload) });
    if (state.view === "movies") { await loadMovies(); renderMovies(); }
    else if (state.view === "series" && state.openSeries) { await refreshSeriesDetail(); renderSeriesDetail(); }
  } catch (e) { toast(e.message, true); }
}
function bindTypeBadges() {
  app.querySelectorAll("[data-type]").forEach(b =>
    b.addEventListener("click", (e) => { e.stopPropagation(); cycleContentType(+b.dataset.type); }));
}
function gainBar(bytes, maxBytes) {
  const pct = maxBytes > 0 ? Math.round((bytes || 0) / maxBytes * 100) : 0;
  // Nothing measurable to gain (the finished encodes of this kind kept their
  // size): say so rather than a green "−0 Ko".
  if (!bytes) return `<div class="gain-cell"><div class="gain-bar"></div>
    <span class="muted" title="${t("D'après les encodages terminés, ce type de fichier ne rétrécit presque pas.")}">${t("gain faible")}</span></div>`;
  return `<div class="gain-cell"><div class="gain-bar"><span style="width:${pct}%"></span></div>
    <span class="gain-val">−${fmtBytes(bytes)}</span></div>`;
}

// ---------- sortable tables (client-side) ----------
// Yield = estimated bytes saved per second of encoding: the default order
// (most disk space freed per hour of work first). 0 when either is unknown.
function yieldOf(x) { return x.est_s > 0 && x.est_gain_bytes > 0 ? x.est_gain_bytes / x.est_s : 0; }
function fmtYield(x) {
  const y = yieldOf(x) * 3600;
  if (!y) return "—";
  if (y >= 10 * GB) return (y / GB).toFixed(0) + " " + t("Go/h");
  if (y >= GB / 10) return (y / GB).toFixed(1) + " " + t("Go/h");
  return y >= 1e6 ? (y / 1e6).toFixed(0) + " " + t("Mo/h") : t("<1 Mo/h");
}
const YIELD_TITLE = t("Rendement : gain estimé par heure d'encodage");
function sortVal(x, key) { return key === "yield" ? yieldOf(x) : (x[key] ?? 0); }
function sortRows(arr, key, dir) {
  // Stable, so ties (e.g. no time estimate yet) keep the server order.
  const sign = dir === "asc" ? 1 : -1;
  return [...arr].sort((a, b) => sign * (sortVal(a, key) - sortVal(b, key)));
}
function sortArrow(st, key) {
  return st.key === key ? (st.dir === "desc" ? " ▼" : " ▲") : "";
}
function applySort(st, key, rerender) {
  if (st.key === key) st.dir = st.dir === "desc" ? "asc" : "desc";
  else { st.key = key; st.dir = "desc"; }
  rerender();
}
// Phone: a select replaces the sortable headers.
function sortSelect(id, st, options) {
  return `<select class="sort-select" id="${id}" aria-label="${t("Trier")}">
    ${options.map(([k, l]) => `<option value="${k}" ${st.key === k ? "selected" : ""}>${t("Trier : {by}", { by: l })}</option>`).join("")}
  </select>`;
}
// Selection by tapping anywhere on a row/card (not only the tiny checkbox).
function bindRowToggle(selector, attr, onToggle) {
  app.querySelectorAll(selector).forEach(row => row.addEventListener("click", (e) => {
    if (e.target.closest("button, a, select")) return;
    const cb = row.querySelector(`input[${attr}]`);
    if (!cb || cb.disabled) return;
    if (e.target !== cb) cb.checked = !cb.checked;
    onToggle(+cb.getAttribute(attr), cb.checked, row);
  }));
}

// ---------- MOVIES ----------
const MOVIE_SORTS = [["yield", t("rendement")], ["score", t("priorité")], ["est_gain_bytes", t("gain")], ["overhead_ratio", t("surdébit")], ["size_bytes", t("taille")], ["est_s", t("temps d'encodage")]];
// "≈ 3h20" ("~" = rough: not enough measured encodes of this kind yet).
function estText(x) { return x.est_s ? fmtEst(x.est_s, x.est_approx) : "—"; }
function estTitle(x) { return x.est_approx ? t("Temps d'encodage estimé (grossier : pas encore de mesure)") : t("Temps d'encodage estimé"); }
function filteredMovies() {
  const q = state.movieQuery.trim().toLowerCase();
  const ms = sortRows(state.movies, state.movieSort.key, state.movieSort.dir);
  return q ? ms.filter(m => `${m.title || ""} ${m.filename || ""}`.toLowerCase().includes(q)) : ms;
}
function renderMovies() {
  const all = state.movies;
  if (all.length === 0) {
    app.innerHTML = `<div class="page-head"><h2>${t("Films")}</h2></div>` +
      emptyState("film", t("Aucun film à traiter"), t("Lance un scan pour repérer les fichiers trop lourds."), { href: href("scan"), label: t("Scanner") });
    return;
  }
  const ms = filteredMovies();
  const maxGain = ms.reduce((a, m) => Math.max(a, m.est_gain_bytes || 0), 0);
  const allSel = ms.length > 0 && ms.every(m => state.selMovies.has(m.id));
  const ar = (k) => sortArrow(state.movieSort, k);
  const hdr = (m) => m.is_hdr ? `<span class="chip hdr">${m.is_hdr10_plus ? "HDR10+" : "HDR"}</span>` : "";

  let list;
  if (isPhone()) {
    list = `<div class="cards">${ms.map(m => {
      const sel = state.selMovies.has(m.id);
      return `<div class="mcard ${sel ? "sel" : ""}" data-row>
        <input type="checkbox" data-mid="${m.id}" ${sel ? "checked" : ""} aria-label="${t("Sélectionner")}">
        <div>
          <div class="mc-title">${esc(movieTitle(m))}</div>
          <div class="mc-sub">${esc(m.filename)}</div>
          <div class="mc-chips">${typeBadge(m)}${codecBadge(m.vcodec)}<span class="chip">${resLabel(m.width, m.height)}</span>${hdr(m)}
            ${m.overhead_ratio ? `<span class="chip warn" title="${t("Débit actuel / débit cible")}">${m.overhead_ratio.toFixed(1)}×</span>` : ""}</div>
        </div>
        <div class="mc-foot${yieldOf(m) ? " tight" : ""}"><span class="mc-size">${fmtBytes(m.size_bytes)}${m.est_s ? ` · <span class="mc-est" title="${estTitle(m)}">${estText(m)}</span>` : ""}</span>${gainBar(m.est_gain_bytes, maxGain)}${yieldOf(m) ? `<span class="mc-yield" title="${YIELD_TITLE}">${fmtYield(m)}</span>` : ""}</div>
      </div>`;
    }).join("")}</div>`;
  } else {
    const rows = ms.map(m => {
      const sel = state.selMovies.has(m.id);
      return `<tr class="${sel ? "sel" : ""}" data-row>
        <td><input type="checkbox" data-mid="${m.id}" ${sel ? "checked" : ""} aria-label="${t("Sélectionner")}"></td>
        <td class="cell-file" title="${esc(m.filename)}"><strong>${esc(movieTitle(m))}</strong> ${hdr(m)}<span class="sub">${esc(m.filename)}</span></td>
        <td>${typeBadge(m)}</td>
        <td>${codecBadge(m.vcodec)}</td>
        <td title="${fmtRes(m.width, m.height)}">${resLabel(m.width, m.height)}</td>
        <td class="num col-sec">${fmtDur(m.duration_s)}</td>
        <td class="num">${fmtBytes(m.size_bytes)}</td>
        <td class="num" title="${t("Débit actuel : {rate}", { rate: fmtBitrate(m.video_bitrate_bps) })}">${m.overhead_ratio ? m.overhead_ratio.toFixed(1) + "×" : "—"}</td>
        <td>${gainBar(m.est_gain_bytes, maxGain)}</td>
        <td class="num" style="white-space:nowrap" title="${estTitle(m)}">${estText(m)}</td>
        <td class="num yield" title="${YIELD_TITLE}">${fmtYield(m)}</td>
      </tr>`;
    }).join("");
    list = `<div class="panel flush"><div class="table-wrap"><table class="movies">
        <thead><tr>
          <th style="width:40px"><input type="checkbox" id="m-all" ${allSel ? "checked" : ""} aria-label="${t("Tout sélectionner")}"></th>
          <th>${t("Film")}</th><th>${t("Type")}</th><th>${t("Codec")}</th><th>${t("Image")}</th><th class="num col-sec">${t("Durée")}</th>
          <th class="num sortable" data-msort="size_bytes">${t("Taille")}${ar("size_bytes")}</th>
          <th class="num sortable" data-msort="overhead_ratio" title="${t("Débit actuel / débit cible")}">${t("Surdébit")}${ar("overhead_ratio")}</th>
          <th class="sortable" data-msort="est_gain_bytes">${t("Gain estimé")}${ar("est_gain_bytes")}</th>
          <th class="num sortable" data-msort="est_s" title="${t("Temps d'encodage estimé")}">${t("Temps")}${ar("est_s")}</th>
          <th class="num sortable" data-msort="yield" title="${YIELD_TITLE}">${t("Rendement")}${ar("yield")}</th>
        </tr></thead>
        <tbody>${rows}</tbody>
      </table></div></div>`;
  }

  app.innerHTML = `
    <div class="page-head">
      <h2>${t("Films")} <span class="count">${all.length}</span></h2>
      <div class="actions"><button class="btn ghost sm" data-simple>${icon("play")}${t("Mode simple")}</button><div class="menu-wrap"><button class="btn ghost sm icon" id="m-more" title="${t("Plus d'actions")}" aria-label="${t("Plus d'actions")}">${icon("more")}</button></div></div>
    </div>
    <div class="toolbar">
      <div class="search">${icon("scan")}<input type="search" id="m-q" placeholder="${t("Rechercher un film")}" value="${esc(state.movieQuery)}" autocomplete="off"></div>
      ${sortSelect("m-sort", state.movieSort, MOVIE_SORTS)}
      ${isPhone() ? `<button class="btn ghost sel-all" id="m-all-btn">${allSel ? t("Aucun") : t("Tout")}</button>` : ""}
    </div>
    ${ms.length ? list : emptyState("scan", t("Aucun résultat"), t("Aucun film ne contient « {q} ».", { q: state.movieQuery }))}
    ${selectionBar("", "m-encode", 0)}`;

  document.getElementById("m-more").addEventListener("click", (e) => openMenu(e.currentTarget, [
    { icon: "x", label: t("Exclure la sélection ({n})", { n: state.selMovies.size }), disabled: state.selMovies.size === 0,
      run: () => excludeMedia({ file_ids: [...state.selMovies] }) },
    { icon: "undo", label: t("Fichiers exclus…"), run: showExcluded },
    "-",
    { icon: "trash", label: t("Vider le cache films"), danger: true, run: () => clearCache("movies") },
  ]));
  const q = document.getElementById("m-q");
  q.addEventListener("input", () => {
    state.movieQuery = q.value;
    const pos = q.selectionStart;
    renderMovies();
    const nq = document.getElementById("m-q"); nq.focus(); nq.setSelectionRange(pos, pos);
  });
  document.getElementById("m-sort").addEventListener("change", (e) => {
    state.movieSort = { key: e.target.value, dir: "desc" }; renderMovies();
  });
  const toggleAll = (on) => {
    if (on) ms.forEach(m => state.selMovies.add(m.id)); else ms.forEach(m => state.selMovies.delete(m.id));
    renderMovies();
  };
  const mAll = document.getElementById("m-all");
  if (mAll) mAll.addEventListener("change", e => toggleAll(e.target.checked));
  const mAllBtn = document.getElementById("m-all-btn");
  if (mAllBtn) mAllBtn.addEventListener("click", () => toggleAll(!allSel));
  bindSelectionBar();
  bindTypeBadges();
  app.querySelectorAll("[data-msort]").forEach(h => h.addEventListener("click",
    () => applySort(state.movieSort, h.dataset.msort, renderMovies)));
  bindRowToggle("[data-row]", "data-mid", (id, on, row) => {
    on ? state.selMovies.add(id) : state.selMovies.delete(id);
    row.classList.toggle("sel", on);
    updateMovieSum();
  });
  document.getElementById("m-encode").addEventListener("click", encodeMovies);
  updateMovieSum();
}
function updateMovieSum() {
  const sel = state.movies.filter(m => state.selMovies.has(m.id));
  const gain = sel.reduce((a, m) => a + (m.est_gain_bytes || 0), 0);
  const el = document.getElementById("sel-sum");
  if (el) el.innerHTML = selSummary(sel.length, gain, "film", sel.map(m => m.id));
  refreshSelEstimate(sel.map(m => m.id));
  const btn = document.getElementById("m-encode");
  if (btn) { btn.disabled = sel.length === 0; btn.textContent = `${t("Ajouter")}${sel.length ? ` (${sel.length})` : ""}`; }
}
async function encodeMovies() {
  const ids = [...state.selMovies];
  if (!ids.length) return;
  try {
    await encodeIds(ids, "film");
    state.selMovies = new Set();
    renderMovies();
  } catch (e) { toast(e.message, true); }
}

// ---------- SERIES ----------
function episodeStateBadge(e) {
  if (e.reencoded) return `<span class="chip good" title="${t("Déjà réencodé par l'application")}">✓ ${t("réencodé")}</span>`;
  if (e.in_queue) return `<span class="chip hdr" title="${t("Déjà dans la file d'attente")}">${t("en file")}</span>`;
  if (e.user_excluded === "no_gain") return `<span class="chip bad" title="${t("L'encodage ne gagnait presque rien (ou grossissait le fichier).")}">${t("sans gain")}</span>`;
  if (e.user_excluded) return `<span class="chip warn" title="${t("Exclu par toi")}">${t("exclu")}</span>`;
  if (e.excluded_reason) return `<span class="chip" title="${esc(e.excluded_reason)}">${t("ignoré")}</span>`;
  return `<span class="chip warn">${t("à traiter")}</span>`;
}
const _CODEC_LABELS = {
  hevc: "HEVC", h265: "HEVC", av1: "AV1", h264: "H.264", avc: "H.264",
  vc1: "VC-1", mpeg2video: "MPEG-2", mpeg4: "MPEG-4", vp9: "VP9", vp8: "VP8",
  msmpeg4v3: "DivX", wmv3: "WMV3",
};
function codecBadge(vcodec) {
  if (!vcodec) return "";
  const key = String(vcodec).toLowerCase();
  const label = _CODEC_LABELS[key] || vcodec.toUpperCase();
  // HEVC/AV1 are the efficient targets -> highlight as "good", legacy codecs neutral.
  const cls = (key === "hevc" || key === "h265" || key === "av1") ? "good" : "";
  return `<span class="chip ${cls}" title="${t("Codec vidéo : {codec}", { codec: esc(label) })}">${esc(label)}</span>`;
}
function epLabel(e) {
  const sn = e.season != null ? "S" + String(e.season).padStart(2, "0") : "";
  const en = e.episode != null ? "E" + String(e.episode).padStart(2, "0") : "";
  return sn + en || "—";
}

const SERIES_SORTS = [["yield", t("rendement")], ["est_gain_bytes", t("gain")], ["n_candidates", t("épisodes à traiter")]];
function renderSeries() {
  if (state.openSeries) return renderSeriesDetail();
  const ss = sortRows(state.series, state.seriesSort.key, state.seriesSort.dir);
  if (ss.length === 0) {
    app.innerHTML = `<div class="page-head"><h2>${t("Séries")}</h2></div>` +
      emptyState("tv", t("Aucune série détectée"), t("Lance un scan sur ton dossier de séries."), { href: href("scan"), label: t("Scanner") });
    return;
  }
  // Drop selected series that vanished or have nothing left to process.
  for (const slug of [...state.selSeries]) {
    const s = ss.find(x => x.series_slug === slug);
    if (!s || !s.n_candidates) state.selSeries.delete(slug);
  }
  const maxGain = ss.reduce((a, s) => Math.max(a, s.est_gain_bytes || 0), 0);
  const ar = (k) => sortArrow(state.seriesSort, k);
  const cb = (s) => `<input type="checkbox" data-sslug="${esc(s.series_slug)}" ${state.selSeries.has(s.series_slug) ? "checked" : ""}
      ${s.n_candidates ? "" : "disabled"} aria-label="${t("Sélectionner toute la série")}" title="${s.n_candidates ? t("Toute la série") : t("Rien à traiter")}">`;
  let list;
  if (isPhone()) {
    list = `<div class="cards">${ss.map(s => `
      <div class="mcard nav3 ${state.selSeries.has(s.series_slug) ? "sel" : ""}" data-srow>
        ${cb(s)}
        <a class="mc-link" href="${href("series", s.series_slug)}">
          <div class="mc-title">${esc(s.series_title || s.series_slug)}</div>
          <div class="mc-chips">${progressChips(s)}</div>
        </a>
        <a class="chev" href="${href("series", s.series_slug)}" aria-label="${t("Ouvrir")}">${icon("chevron")}</a>
        ${s.est_gain_bytes ? `<div class="mc-foot">${gainBar(s.est_gain_bytes, maxGain)}${yieldOf(s) ? `<span class="mc-yield" title="${YIELD_TITLE}">${fmtYield(s)}</span>` : ""}</div>` : ""}
      </div>`).join("")}</div>`;
  } else {
    const rows = ss.map(s => `
      <tr data-slug="${esc(s.series_slug)}" class="srow ${state.selSeries.has(s.series_slug) ? "sel" : ""}">
        <td style="width:40px">${cb(s)}</td>
        <td class="cell-file">${esc(s.series_title || s.series_slug)} ${s.content_type === "animation" ? typeChip(s.content_type, s.is_anime, t("Série")) : ""}</td>
        <td><div class="chips-line">${progressChips(s)}</div></td>
        <td class="num col-sec">${fmtBytes(s.size_bytes)}</td>
        <td>${s.est_gain_bytes ? gainBar(s.est_gain_bytes, maxGain) : ""}</td>
        <td class="num yield" title="${YIELD_TITLE}">${fmtYield(s)}</td>
        <td class="num"><span class="muted">${icon("chevron")}</span></td>
      </tr>`).join("");
    list = `<div class="panel flush"><div class="table-wrap"><table class="series-list">
      <thead><tr><th></th><th>${t("Série")}</th>
      <th class="sortable" data-ssort="n_candidates">${t("Épisodes")}${ar("n_candidates")}</th>
      <th class="num col-sec sortable" data-ssort="size_bytes">${t("Taille")}${ar("size_bytes")}</th>
      <th class="sortable" data-ssort="est_gain_bytes">${t("Gain estimé")}${ar("est_gain_bytes")}</th>
      <th class="num sortable" data-ssort="yield" title="${YIELD_TITLE}">${t("Rendement")}${ar("yield")}</th>
      <th style="width:40px"></th></tr></thead>
      <tbody>${rows}</tbody>
    </table></div></div>`;
  }
  app.innerHTML = `
    <div class="page-head">
      <h2>${t("Séries")} <span class="count">${ss.length}</span></h2>
      <div class="actions"><button class="btn ghost sm" data-simple>${icon("play")}${t("Mode simple")}</button><div class="menu-wrap"><button class="btn ghost sm icon" id="s-more" title="${t("Plus d'actions")}" aria-label="${t("Plus d'actions")}">${icon("more")}</button></div></div>
    </div>
    ${isPhone() ? `<div class="toolbar">${sortSelect("s-sort", state.seriesSort, SERIES_SORTS)}</div>` : ""}
    ${list}
    ${selectionBar("", "sl-encode", 0)}`;
  document.getElementById("s-more").addEventListener("click", (e) => openMenu(e.currentTarget, [
    { icon: "check", label: t("Sélectionner toutes les séries à traiter"), disabled: !ss.some(s => s.n_candidates),
      run: () => { ss.forEach(s => s.n_candidates && state.selSeries.add(s.series_slug)); renderSeries(); } },
    { icon: "x", label: t("Tout désélectionner"), disabled: state.selSeries.size === 0,
      run: () => { state.selSeries.clear(); renderSeries(); } },
    "-",
    { icon: "x", label: tn(state.selSeries.size, "Exclure la série cochée", "Exclure les {n} séries cochées"), disabled: state.selSeries.size === 0,
      run: () => excludeMedia({ series_slugs: [...state.selSeries] }) },
    { icon: "undo", label: t("Fichiers exclus…"), run: showExcluded },
    "-",
    { icon: "trash", label: t("Vider le cache séries"), danger: true, run: () => clearCache("series") },
  ]));
  const sSort = document.getElementById("s-sort");
  if (sSort) sSort.addEventListener("change", (e) => { state.seriesSort = { key: e.target.value, dir: "desc" }; renderSeries(); });
  app.querySelectorAll("[data-ssort]").forEach(h => h.addEventListener("click", (e) => {
    e.stopPropagation(); applySort(state.seriesSort, h.dataset.ssort, renderSeries);
  }));
  app.querySelectorAll("input[data-sslug]").forEach(c => {
    c.addEventListener("click", (e) => e.stopPropagation());
    c.addEventListener("change", () => {
      c.checked ? state.selSeries.add(c.dataset.sslug) : state.selSeries.delete(c.dataset.sslug);
      c.closest("tr, .mcard").classList.toggle("sel", c.checked);
      updateSeriesListSum();
    });
  });
  app.querySelectorAll(".srow").forEach(tr => tr.addEventListener("click", (e) => {
    if (e.target.closest("input, button, a")) return;
    navigate("series", tr.dataset.slug);
  }));
  bindSelectionBar();
  document.getElementById("sl-encode").addEventListener("click", encodeSelectedSeries);
  updateSeriesListSum();
}
// "12 à traiter · 3 en file · 20 ✓" (only the non-zero parts).
// Phone season header: one line, most useful first (cut with … if too long).
function seasonLine(x) {
  const out = [];
  if (x.n_candidates) out.push(`<b class="warn-txt">${t("{n} à faire", { n: x.n_candidates })}</b>`);
  else if (!x.n_queued) out.push(`<span class="good-txt">${x.n_done ? t("✓ fait") : t("rien à faire")}</span>`);
  if (x.n_candidates && x.est_s) out.push(`${x.est_approx ? "~" : "≈"}${fmtDurShort(x.est_s)}`);
  if (x.est_gain_bytes) out.push(`<span class="gain-val">−${fmtBytes(x.est_gain_bytes)}</span>`);
  if (x.n_queued) out.push(`<span class="hdr-txt" title="${tn(x.n_queued, "{n} épisode en file", "{n} épisodes en file")}">${icon("queue")}${x.n_queued}</span>`);
  return out.join(" · ");
}
// "45 min", "3h20", "12 h", "5 j"
function fmtDurShort(s) {
  if (s < 3600) return t("{m} min", { m: Math.max(1, Math.round(s / 60)) });
  const h = s / 3600;
  if (h < 10) return `${Math.floor(h)}h${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}`;
  if (h < 48) return t("{h} h", { h: Math.round(h) });
  return t("{d} j", { d: Math.round(h / 24) });
}
function progressChips(x) {
  const out = [];
  if (x.n_candidates) out.push(`<span class="chip warn">${t("{n} à traiter", { n: x.n_candidates })}</span>`);
  if (x.n_candidates && x.est_s) out.push(`<span class="chip est" title="${x.est_approx ? t("Temps d'encodage estimé (grossier : pas encore de mesure)") : t("Temps d'encodage estimé")}">${icon("clock")}${fmtEst(x.est_s, x.est_approx)}</span>`);
  if (x.n_queued) out.push(`<span class="chip hdr">${t("{n} en file", { n: x.n_queued })}</span>`);
  if (x.n_done) out.push(`<span class="chip good" title="${t("Déjà réencodés")}">${x.n_done} ✓</span>`);
  if (!out.length) out.push(`<span class="chip">${t("rien à traiter")}</span>`);
  const total = x.n_episodes ?? (x.episodes ? x.episodes.length : null);
  if (total != null) out.push(`<span class="muted small">${plural(total, "ép.", "ép.")}</span>`);
  return out.join("");
}
function updateSeriesListSum() {
  const sel = state.series.filter(s => state.selSeries.has(s.series_slug));
  const n = sel.reduce((a, s) => a + (s.n_candidates || 0), 0);
  const gain = sel.reduce((a, s) => a + (s.est_gain_bytes || 0), 0);
  const slugs = sel.map(s => s.series_slug);
  const el = document.getElementById("sel-sum");
  if (el) {
    if (!sel.length) el.innerHTML = `<span class="muted">${t("Coche des séries")}</span>`;
    else {
      const key = selEstKey(slugs);
      el.innerHTML = `<strong><span class="nw">${plural(sel.length, "série")} ·</span> <span class="nw">${isPhone() ? plural(n, "ép.", "ép.") : plural(n, "épisode")}</span></strong><span class="g">−${fmtBytes(gain)}</span> <span class="sel-word">${t("estimés")}</span><span class="sel-est" id="sel-est">${selEst.key === key ? selEst.html : ""}</span>`;
    }
  }
  refreshSelEstimate(slugs, { series_slugs: slugs });
  const btn = document.getElementById("sl-encode");
  if (btn) { btn.disabled = n === 0; btn.textContent = `${t("Ajouter")}${n ? ` (${n})` : ""}`; }
}
async function encodeSelectedSeries() {
  const sel = state.series.filter(s => state.selSeries.has(s.series_slug));
  const n = sel.reduce((a, s) => a + (s.n_candidates || 0), 0);
  if (!n) return;
  if (!confirm(t("Ajouter à la file {episodes} de {series} ({codec}, {profile}) ?", { episodes: plural(n, "épisode"), series: plural(sel.length, "série"), codec: codecLabel(), profile: state.profile }))) return;
  try {
    const r = await api("/api/jobs/batch", {
      method: "POST",
      body: JSON.stringify({ codec: state.codec, profile_name: state.profile, eight_bit: state.eight_bit,
                             series_slugs: sel.map(s => s.series_slug) }),
    });
    toast(addedMsg(tn(r.count, "{n} épisode ajouté", "{n} épisodes ajoutés")));
    state.selSeries.clear();
    fetchJobs();
    await loadSeries();
    if (state.view === "series" && !state.openSeries) renderSeries();
  } catch (e) { toast(e.message, true); }
}

// An episode that can still be enqueued.
function epEligible(e) { return !e.excluded_reason && !e.reencoded && !e.in_queue; }
function seasonKey(s, se) { return `${s.slug}|${se.season ?? "x"}`; }
function renderSeriesDetail() {
  const s = state.openSeries;
  const allEps = s.seasons.flatMap(se => se.episodes);
  const maxGain = allEps.reduce((a, e) => Math.max(a, e.est_gain_bytes || 0), 0);
  const phone = isPhone();
  const eligAll = allEps.filter(epEligible);
  const allSeriesSel = eligAll.length > 0 && eligAll.every(e => state.selEpisodes.has(e.id));
  const single = s.seasons.length === 1;  // a lone season is shown unfolded

  const seasons = s.seasons.map((se, idx) => {
    const open = single || state.openSeasons.has(seasonKey(s, se));
    let body = "";
    if (open && phone) {
      body = `<div class="cards">${se.episodes.map(e => {
        const sel = state.selEpisodes.has(e.id);
        return `<div class="mcard compact ${sel ? "sel" : ""} ${epEligible(e) ? "" : "dim"}" data-row>
          <input type="checkbox" data-ep="${e.id}" ${sel ? "checked" : ""} ${epEligible(e) ? "" : "disabled"} aria-label="${t("Sélectionner")}">
          <div>
            <div class="mc-title">${epLabel(e)} <span class="muted" style="font-weight:400">· ${fmtBytes(e.size_bytes)}${e.est_gain_bytes && epEligible(e) ? ` · <span class="gain-val">−${fmtBytes(e.est_gain_bytes)}</span>` : ""}</span></div>
            <div class="mc-chips">${episodeStateBadge(e)}${codecBadge(e.vcodec)}<span class="chip">${resLabel(e.width, e.height)}</span></div>
          </div>
        </div>`;
      }).join("")}</div>`;
    } else if (open) {
      const eps = se.episodes.map(e => `
        <tr class="${state.selEpisodes.has(e.id) ? "sel" : ""} ${epEligible(e) ? "" : "dim"}" data-row>
          <td style="width:40px"><input type="checkbox" data-ep="${e.id}" ${state.selEpisodes.has(e.id) ? "checked" : ""} ${epEligible(e) ? "" : "disabled"}></td>
          <td>${epLabel(e)}</td>
          <td class="cell-file" title="${esc(e.filename)}">${esc(e.filename)}</td>
          <td>${codecBadge(e.vcodec)} <span class="chip">${resLabel(e.width, e.height)}</span></td>
          <td class="num">${fmtBytes(e.size_bytes)}</td>
          <td>${epEligible(e) ? gainBar(e.est_gain_bytes, maxGain) : ""}</td>
          <td>${episodeStateBadge(e)}</td>
        </tr>`).join("");
      body = `<div class="table-wrap"><table>
          <thead><tr><th></th><th>${t("Ép.")}</th><th>${t("Fichier")}</th><th>${t("Vidéo")}</th>
          <th class="num">${t("Taille")}</th><th>${t("Gain")}</th><th>${t("État")}</th></tr></thead>
          <tbody>${eps}</tbody></table></div>`;
    }
    const elig = se.episodes.filter(epEligible);
    const nSel = elig.filter(e => state.selEpisodes.has(e.id)).length;
    return `
      <div class="season ${open ? "" : "collapsed"}">
        <div class="shead" data-season="${idx}">
          <input type="checkbox" data-season-all="${idx}" ${elig.length && nSel === elig.length ? "checked" : ""}
            ${elig.length ? "" : "disabled"} data-partial="${nSel > 0 && nSel < elig.length ? 1 : 0}"
            aria-label="${t("Sélectionner la saison")}" title="${elig.length ? t("Les {n} épisodes à traiter", { n: elig.length }) : t("Rien à traiter")}">
          ${single ? "" : `<span class="chev">▾</span>`}
          ${isPhone() ? `
          <span class="s-title">${se.season != null ? "S" + se.season : t("Autres")}</span>
          <span class="s-line">${seasonLine(se)}</span>` : `
          <span class="s-title">${se.season != null ? t("Saison {n}", { n: se.season }) : t("Autres")}</span>
          <span class="muted small">${fmtBytes(se.size_bytes)}${se.est_gain_bytes ? ` · <span class="gain-val">−${fmtBytes(se.est_gain_bytes)}</span>` : ""}</span>
          <span class="s-chips">${progressChips(se)}</span>`}
        </div>
        ${open ? `<div class="body">${body}</div>` : ""}
      </div>`;
  }).join("");

  const tot = (k) => s.seasons.reduce((a, se) => a + (se[k] || 0), 0);
  app.innerHTML = `
    <div class="page-head">
      <a class="btn ghost sm icon" href="${href("series")}" aria-label="${t("Retour aux séries")}">${icon("back")}</a>
      <h2>${esc(s.series_title)}</h2>
      <div class="actions"><div class="menu-wrap"><button class="btn ghost sm icon" id="sd-more" title="${t("Plus d'actions")}" aria-label="${t("Plus d'actions")}">${icon("more")}</button></div></div>
    </div>
    <div class="series-sum">
      <label class="check-line"><input type="checkbox" id="series-all" ${allSeriesSel ? "checked" : ""} ${eligAll.length ? "" : "disabled"}>
        <span>${t("Toute la série")} <span class="muted">(${tn(eligAll.length, "{n} épisode à traiter", "{n} épisodes à traiter")}${s.est_s ? ` · ${fmtEst(s.est_s, s.est_approx)}` : ""})</span></span></label>
      <span class="muted small">${plural(s.seasons.length, "saison")} · ${fmtBytes(tot("size_bytes"))}${tot("n_queued") ? ` · ${t("{n} en file", { n: tot("n_queued") })}` : ""}${tot("n_done") ? ` · ${tot("n_done")} ✓` : ""}</span>
      ${single ? "" : `<button class="btn ghost sm" id="seasons-toggle">${s.seasons.every(se => state.openSeasons.has(seasonKey(s, se))) ? t("Tout replier") : t("Tout déplier")}</button>`}
    </div>
    ${seasons}
    ${selectionBar("", "s-encode", 0)}`;

  app.querySelectorAll("input[data-partial='1']").forEach(cb => { cb.indeterminate = true; });
  document.getElementById("sd-more").addEventListener("click", (e) => {
    const selIds = allEps.filter(x => state.selEpisodes.has(x.id)).map(x => x.id);
    const exclIds = allEps.filter(x => x.user_excluded).map(x => x.id);
    openMenu(e.currentTarget, [
      { icon: "x", label: t("Exclure la sélection ({n})", { n: selIds.length }), disabled: !selIds.length,
        run: () => excludeMedia({ file_ids: selIds }) },
      { icon: "undo", label: t("Réinclure les épisodes exclus ({n})", { n: exclIds.length }), disabled: !exclIds.length,
        run: () => excludeMedia({ file_ids: exclIds }, false) },
    ]);
  });
  bindSelectionBar();
  bindTypeBadges();
  bindRowToggle("[data-row]", "data-ep", (id, on, row) => {
    on ? state.selEpisodes.add(id) : state.selEpisodes.delete(id);
    row.classList.toggle("sel", on);
    renderSeriesDetail();
  });
  app.querySelectorAll("input[data-season-all]").forEach(cb => {
    cb.addEventListener("click", (e) => e.stopPropagation());
    cb.addEventListener("change", () => {
      const se = s.seasons[+cb.dataset.seasonAll];
      for (const e of se.episodes.filter(epEligible)) cb.checked ? state.selEpisodes.add(e.id) : state.selEpisodes.delete(e.id);
      renderSeriesDetail();
    });
  });
  app.querySelectorAll(".shead[data-season]").forEach(h => h.addEventListener("click", (e) => {
    if (single || e.target.closest("input, button, a")) return;
    const k = seasonKey(s, s.seasons[+h.dataset.season]);
    state.openSeasons.has(k) ? state.openSeasons.delete(k) : state.openSeasons.add(k);
    renderSeriesDetail();
  }));
  const all = document.getElementById("series-all");
  all.addEventListener("change", () => {
    for (const e of eligAll) all.checked ? state.selEpisodes.add(e.id) : state.selEpisodes.delete(e.id);
    renderSeriesDetail();
  });
  const tog = document.getElementById("seasons-toggle");
  if (tog) tog.addEventListener("click", () => {
    const allOpen = s.seasons.every(se => state.openSeasons.has(seasonKey(s, se)));
    s.seasons.forEach(se => allOpen ? state.openSeasons.delete(seasonKey(s, se)) : state.openSeasons.add(seasonKey(s, se)));
    renderSeriesDetail();
  });
  document.getElementById("s-encode").addEventListener("click", encodeSeriesSelection);
  updateSeriesSum();
}
function updateSeriesSum() {
  const s = state.openSeries;
  if (!s) return;
  const sel = s.seasons.flatMap(se => se.episodes).filter(e => state.selEpisodes.has(e.id));
  const gain = sel.reduce((a, e) => a + (e.est_gain_bytes || 0), 0);
  const el = document.getElementById("sel-sum");
  if (el) el.innerHTML = selSummary(sel.length, gain, "épisode", sel.map(e => e.id));
  refreshSelEstimate(sel.map(e => e.id));
  const btn = document.getElementById("s-encode");
  if (btn) { btn.disabled = sel.length === 0; btn.textContent = `${t("Ajouter")}${sel.length ? ` (${sel.length})` : ""}`; }
}
async function encodeSeriesSelection() {
  const ids = [...state.selEpisodes];
  if (!ids.length) return;
  try {
    await encodeIds(ids, "épisode");
    state.selEpisodes = new Set();
    await refreshSeriesDetail();  // the episodes now show "en file"
    renderSeriesDetail();
  } catch (e) { toast(e.message, true); }
}

// ---------- MAP (treemap type WinDirStat) ----------
// Palette aligned with the site variables (accent/warn/bad/good, dark panels).
const MAP_SCORE_STOPS = [[107, 155, 255], [245, 184, 61], [242, 107, 127]]; // accent -> warn -> bad
const MAP_OUT_COLOR = "#34d399";            // estimated size after compression (site --good)
const MAP_SCORE_GRADIENT = "linear-gradient(90deg,#6b9bff,#f5b83d,#f26b7f)";
const MAP_CAT_COLORS = { efficient: "#323a4c", excluded: "#262d3b", reencoded: "#22314f" };
const MAP_CATS = [
  { key: "candidate", label: t("Candidats"), swatch: "score" },
  { key: "efficient", label: t("Déjà efficaces"), swatch: MAP_CAT_COLORS.efficient },
  { key: "excluded", label: t("Exclus"), swatch: MAP_CAT_COLORS.excluded },
  { key: "reencoded", label: t("Réencodés"), swatch: MAP_CAT_COLORS.reencoded },
];
const MAP_OTHER_ROOT = t("Autres");
// Node-id separator: must never occur in a path (Linux roots contain "/").
const MAP_SEP = "\u241F";

let mapTree = null;      // built forest (root node)
let mapLayout = null;    // {leaves:[{x,y,w,h,f}], dirs:[{x,y,w,h,node}]}
let mapResizeObs = null;
let mapSelIds = new Set(); // ids of the currently highlighted files (single or group)

async function loadMapData() {
  const [f, s] = await Promise.all([api(`/api/files?${cp()}`), api("/api/scans")]);
  state.mapFiles = f.files;
  state.mapGainSamples = f.gain_samples || 0;
  state.mapScans = s.scans;
  state.mapLoaded = true;
}

// --- tree construction (respects the scan/category filters) --------------
function mapChild(node, name) {
  let c = node.dirs.get(name);
  if (!c) {
    c = { name, id: node.id + MAP_SEP + name, dirs: new Map(), leaves: [], size: 0, gain: 0 };
    node.dirs.set(name, c);
  }
  return c;
}
function mapSumNode(node) {
  let size = 0, gain = 0;
  for (const d of node.dirs.values()) { mapSumNode(d); size += d.size; gain += d.gain; }
  for (const l of node.leaves) { size += l.size; gain += l.gain; }
  node.size = size; node.gain = gain;
}
function mapBuildTree() {
  const hidden = state.mapHidden;
  const root = { name: t("Bibliothèque"), id: "", dirs: new Map(), leaves: [], size: 0, gain: 0 };
  for (const f of state.mapFiles) {
    const rootLabel = f.root || MAP_OTHER_ROOT;
    if (hidden.scans.has(rootLabel) || hidden.cats.has(f.category)) continue;
    if (!f.size_bytes) continue;
    let rel = f.path;
    if (f.root && f.path.toLowerCase().startsWith(f.root.toLowerCase())) {
      rel = f.path.slice(f.root.length);
    }
    const segs = rel.split(/[\\/]+/).filter(Boolean);
    let node = mapChild(root, rootLabel);
    for (let i = 0; i < segs.length - 1; i++) node = mapChild(node, segs[i]);
    const name = segs.length ? segs[segs.length - 1] : f.filename;
    node.leaves.push({
      name, id: node.id + MAP_SEP + name, file: f,
      size: f.size_bytes,
      gain: f.category === "candidate" ? (f.est_gain_bytes || 0) : 0,
    });
  }
  mapSumNode(root);
  return root;
}
function mapFindNode(node, id) {
  if (node.id === id) return node;
  for (const d of node.dirs.values()) {
    if (id === d.id || id.startsWith(d.id + MAP_SEP)) return mapFindNode(d, id);
  }
  return null;
}

// --- squarified treemap layout -------------------------------------------
function squarifyLayout(items, rect) {
  const total = items.reduce((s, n) => s + n.size, 0);
  items.forEach(n => { n._rect = null; });
  if (total <= 0 || rect.w <= 1 || rect.h <= 1) return;
  const scale = (rect.w * rect.h) / total;
  const sorted = items.slice().sort((a, b) => b.size - a.size);
  let x = rect.x, y = rect.y, w = rect.w, h = rect.h;

  const worst = (areas, len) => {
    const sum = areas.reduce((a, b) => a + b, 0);
    const s2 = sum * sum, l2 = len * len;
    return Math.max((l2 * areas[0]) / s2, s2 / (l2 * areas[areas.length - 1]));
  };

  let i = 0;
  while (i < sorted.length) {
    const len = Math.min(w, h);
    const row = [sorted[i]];
    let areas = [sorted[i].size * scale];
    i++;
    while (i < sorted.length) {
      const trial = [...areas, sorted[i].size * scale];  // sorted desc already
      if (worst(trial, len) > worst(areas, len)) break;
      row.push(sorted[i]); areas = trial; i++;
    }
    const rowArea = areas.reduce((a, b) => a + b, 0);
    const thickness = rowArea / len;
    let off = 0;
    for (let k = 0; k < row.length; k++) {
      const l = areas[k] / thickness;
      row[k]._rect = w >= h
        ? { x, y: y + off, w: thickness, h: l }
        : { x: x + off, y, w: l, h: thickness };
      off += l;
    }
    if (w >= h) { x += thickness; w -= thickness; }
    else { y += thickness; h -= thickness; }
  }
}

function mapComputeLayout(focusNode, W, H) {
  const leaves = [], dirs = [];
  function place(node, rect, depth) {
    const items = [...node.dirs.values(), ...node.leaves].filter(n => n.size > 0);
    squarifyLayout(items, rect);
    for (const it of items) {
      const r = it._rect;
      if (!r || r.w < 1 || r.h < 1) continue;
      if (it.file) { leaves.push({ ...r, f: it.file, name: it.name, gain: it.gain, size: it.size }); continue; }
      dirs.push({ ...r, node: it, depth });
      const header = r.w > 80 && r.h > 44 ? 15 : 2;
      const inner = { x: r.x + 2, y: r.y + header, w: r.w - 4, h: r.h - header - 2 };
      if (inner.w > 3 && inner.h > 3) place(it, inner, depth + 1);
    }
  }
  place(focusNode, { x: 0, y: 0, w: W, h: H }, 0);
  return { leaves, dirs };
}

// --- colors ----------------------------------------------------------------
function scoreColor(score) {
  const s = Math.max(0, Math.min(100, score || 0)) / 100;
  const [c1, c2, c3] = MAP_SCORE_STOPS;
  const [a, b, t] = s < 0.5 ? [c1, c2, s * 2] : [c2, c3, (s - 0.5) * 2];
  const lerp = (u, v) => Math.round(u + (v - u) * t);
  return `rgb(${lerp(a[0], b[0])},${lerp(a[1], b[1])},${lerp(a[2], b[2])})`;
}
function mapFileColor(f) {
  if (f.category === "candidate") return scoreColor(f.score);
  return MAP_CAT_COLORS[f.category] || MAP_CAT_COLORS.excluded;
}

// --- drawing ----------------------------------------------------------------
function mapCanvas() { return document.getElementById("map-canvas"); }

function mapDraw() {
  const cv = mapCanvas();
  if (!cv || !mapLayout) return;
  const ctx = cv.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  const z = state.mapZoom;
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = "#0a0d12";
  ctx.fillRect(0, 0, cv.width, cv.height);
  ctx.setTransform(dpr * z.scale, 0, 0, dpr * z.scale, dpr * z.tx, dpr * z.ty);
  const px = 1 / z.scale; // 1 screen pixel in world units

  // Leaves first, then folder borders/titles on top.
  for (const l of mapLayout.leaves) {
    // Background of the cell = score (candidates) / neutral tone (the rest).
    ctx.fillStyle = mapFileColor(l.f);
    ctx.fillRect(l.x, l.y, l.w, l.h);
    // Corner (bottom-right) = estimated size after compression, area
    // proportional to est_out/size. The L-shaped remainder keeps the score
    // colour and represents the reclaimable gain.
    if (l.f.category === "candidate" && l.size > 0) {
      const out = Math.max(0, l.f.est_out_bytes != null ? l.f.est_out_bytes : l.size - l.gain);
      const k = Math.sqrt(Math.min(1, out / l.size));
      const cw = l.w * k, ch = l.h * k;
      ctx.fillStyle = MAP_OUT_COLOR;
      ctx.fillRect(l.x + l.w - cw, l.y + l.h - ch, cw, ch);
    }
    ctx.strokeStyle = "rgba(0,0,0,.45)";
    ctx.lineWidth = px;
    ctx.strokeRect(l.x, l.y, l.w, l.h);
    if (mapSelIds.has(l.f.id)) {
      ctx.strokeStyle = "#e6e9ef";
      ctx.lineWidth = 2 * px;
      ctx.strokeRect(l.x + px, l.y + px, l.w - 2 * px, l.h - 2 * px);
    }
    // Label (with a soft shadow so it stays legible over any colour).
    const sw = l.w * z.scale, sh = l.h * z.scale;
    if (sw > 72 && sh > 30) {
      const fs = 11 / z.scale;
      ctx.save();
      ctx.beginPath(); ctx.rect(l.x, l.y, l.w, l.h); ctx.clip();
      ctx.font = `${fs}px system-ui, sans-serif`;
      ctx.fillStyle = "rgba(246,248,251,.96)";
      ctx.shadowColor = "rgba(0,0,0,.85)";
      ctx.shadowBlur = 2.5 / z.scale;
      ctx.fillText(l.name, l.x + 4 * px, l.y + 13 * px);
      if (l.gain > 0 && sh > 44) ctx.fillText(`−${fmtBytes(l.gain)}`, l.x + 4 * px, l.y + 26 * px);
      ctx.restore();
    }
  }
  for (const d of mapLayout.dirs) {
    ctx.strokeStyle = "rgba(139,147,167,.7)";
    ctx.lineWidth = Math.max(px, (d.depth === 0 ? 2 : 1) * px);
    ctx.strokeRect(d.x, d.y, d.w, d.h);
    if (d.w > 80 && d.h > 44) { // matches the header band reserved in the layout
      ctx.save();
      ctx.beginPath(); ctx.rect(d.x, d.y, d.w, 15); ctx.clip();
      ctx.font = "bold 11px system-ui, sans-serif";
      ctx.fillStyle = "#aeb6c8";
      ctx.fillText(`${d.depth === 0 ? shortPath(d.node.name) : d.node.name} — ${fmtBytes(d.node.size)}`, d.x + 4, d.y + 11);
      ctx.restore();
    }
  }
}

function mapRebuild() {
  const cv = mapCanvas();
  if (!cv) return;
  mapTree = mapBuildTree();
  let focus = state.mapFocus ? mapFindNode(mapTree, state.mapFocus) : null;
  if (!focus || focus.size <= 0) { focus = mapTree; state.mapFocus = null; }
  const wrap = cv.parentElement;
  const dpr = window.devicePixelRatio || 1;
  const W = Math.max(50, wrap.clientWidth), H = Math.max(50, wrap.clientHeight);
  cv.width = Math.round(W * dpr);
  cv.height = Math.round(H * dpr);
  cv.style.width = W + "px";
  cv.style.height = H + "px";
  mapLayout = focus.size > 0 ? mapComputeLayout(focus, W, H) : { leaves: [], dirs: [] };
  mapDraw();
  mapRenderBreadcrumb();
}

// --- interactions ------------------------------------------------------------
function mapToWorld(ev) {
  const cv = mapCanvas();
  const r = cv.getBoundingClientRect();
  const z = state.mapZoom;
  return {
    x: (ev.clientX - r.left - z.tx) / z.scale,
    y: (ev.clientY - r.top - z.ty) / z.scale,
  };
}
function mapHitLeaf(p) {
  if (!mapLayout) return null;
  for (let i = mapLayout.leaves.length - 1; i >= 0; i--) {
    const l = mapLayout.leaves[i];
    if (p.x >= l.x && p.x <= l.x + l.w && p.y >= l.y && p.y <= l.y + l.h) return l;
  }
  return null;
}
function mapHitDir(p) {
  if (!mapLayout) return null;
  let best = null;
  for (const d of mapLayout.dirs) {
    if (p.x >= d.x && p.x <= d.x + d.w && p.y >= d.y && p.y <= d.y + d.h) {
      if (!best || d.depth > best.depth) best = d;
    }
  }
  return best;
}
function mapResetZoom() { state.mapZoom = { scale: 1, tx: 0, ty: 0 }; mapDraw(); }

// --- selection (single file / folder subtree / whole series) ---------------
function mapSetSel(sel) {
  state.mapSel = sel;
  const ids = !sel ? [] : sel.kind === "file" ? [sel.file.id] : sel.files.map(f => f.id);
  mapSelIds = new Set(ids.filter(id => id != null));
}
function mapSelectFile(f) { mapSetSel({ kind: "file", file: f }); }
function mapCollectFiles(node) {
  const out = [];
  (function walk(n) {
    for (const l of n.leaves) out.push(l.file);
    for (const d of n.dirs.values()) walk(d);
  })(node);
  return out;
}
function mapSelectFolder(node) {
  mapSetSel({ kind: "group", label: node.name, files: mapCollectFiles(node) });
}
function mapSelectSeries(title) {
  const files = state.mapFiles.filter(f => f.series_title && f.series_title === title);
  if (files.length) mapSetSel({ kind: "group", label: title, files });
}

// Pointer interactions (mouse, pen and touch share one code path):
// drag = pan, pinch = zoom, tap = select, double-tap/double-click = open folder.
const mapPtr = { pts: new Map(), moved: false, pinch: null, lastTap: 0, lastTapX: 0, lastTapY: 0, scrollTimer: 0 };

function mapZoomAt(mx, my, ns) {
  const z = state.mapZoom;
  ns = Math.min(60, Math.max(1, ns));
  const k = ns / z.scale;
  z.tx = mx - (mx - z.tx) * k;
  z.ty = my - (my - z.ty) * k;
  z.scale = ns;
  if (ns === 1) { z.tx = 0; z.ty = 0; }
  mapDraw();
}
function mapOpenAt(p) {
  const dir = mapHitDir(p);
  if (dir) {
    state.mapFocus = dir.node.id;
  } else if (state.mapFocus) {
    // Double-tap outside any folder -> go up one level.
    const parts = state.mapFocus.split(MAP_SEP);
    parts.pop();
    state.mapFocus = parts.length > 1 ? parts.join(MAP_SEP) : null;
  }
  mapResetZoom();
  mapRebuild();
}
function mapTapAt(ev) {
  const p = mapToWorld(ev);
  const leaf = mapHitLeaf(p);
  if (leaf) {
    mapSelectFile(leaf.f);
  } else {
    // Tapping a folder's frame/header selects its whole subtree.
    const dir = mapHitDir(p);
    if (dir) mapSelectFolder(dir.node); else mapSetSel(null);
  }
  mapRenderDetail();
  mapDraw();
  // Phone: bring the detail panel into view, but only once a double-tap is
  // ruled out (scrolling between the two taps would move the target).
  clearTimeout(mapPtr.scrollTimer);
  if (isPhone() && state.mapSel) {
    mapPtr.scrollTimer = setTimeout(() => {
      const d = document.getElementById("map-detail");
      if (d) d.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }, 360);
  }
}

function mapBindCanvas() {
  const cv = mapCanvas();
  if (!cv) return;

  cv.addEventListener("wheel", (ev) => {
    ev.preventDefault();
    const r = cv.getBoundingClientRect();
    mapZoomAt(ev.clientX - r.left, ev.clientY - r.top, state.mapZoom.scale * Math.pow(1.0015, -ev.deltaY));
  }, { passive: false });

  cv.addEventListener("pointerdown", (ev) => {
    try { cv.setPointerCapture(ev.pointerId); } catch (_) { /* pointer already gone */ }
    mapPtr.pts.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
    if (mapPtr.pts.size === 1) mapPtr.moved = false;
    if (mapPtr.pts.size === 2) {
      const [a, b] = [...mapPtr.pts.values()];
      mapPtr.pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), scale: state.mapZoom.scale };
      mapPtr.moved = true; // a pinch is never a tap
    }
  });
  cv.addEventListener("pointermove", (ev) => {
    const prev = mapPtr.pts.get(ev.pointerId);
    if (!prev) {
      // Mouse hover (no button pressed): tooltip + cursor.
      if (ev.pointerType === "mouse") {
        const leaf = mapHitLeaf(mapToWorld(ev));
        cv.title = leaf
          ? `${leaf.f.path}\n${fmtBytes(leaf.f.size_bytes)}${leaf.gain ? ` · ${t("gain estimé {size}", { size: fmtBytes(leaf.gain) })}` : ""}`
          : "";
        cv.style.cursor = leaf ? "pointer" : "default";
      }
      return;
    }
    const cur = { x: ev.clientX, y: ev.clientY };
    mapPtr.pts.set(ev.pointerId, cur);
    if (mapPtr.pts.size >= 2 && mapPtr.pinch) {
      const [a, b] = [...mapPtr.pts.values()];
      const d = Math.hypot(a.x - b.x, a.y - b.y);
      const r = cv.getBoundingClientRect();
      mapZoomAt((a.x + b.x) / 2 - r.left, (a.y + b.y) / 2 - r.top, mapPtr.pinch.scale * d / mapPtr.pinch.d);
      return;
    }
    const dx = cur.x - prev.x, dy = cur.y - prev.y;
    if (!mapPtr.moved && Math.abs(dx) + Math.abs(dy) < (ev.pointerType === "touch" ? 8 : 3)) {
      mapPtr.pts.set(ev.pointerId, prev); // below the drag threshold: keep the origin
      return;
    }
    mapPtr.moved = true;
    if (state.mapZoom.scale > 1) {
      state.mapZoom.tx += dx; state.mapZoom.ty += dy;
      mapDraw();
    }
  });
  const end = (ev) => {
    if (!mapPtr.pts.has(ev.pointerId)) return;
    mapPtr.pts.delete(ev.pointerId);
    if (mapPtr.pts.size < 2) mapPtr.pinch = null;
    if (ev.type !== "pointerup" || mapPtr.pts.size > 0 || mapPtr.moved) return;
    // A tap. Two taps close together in time and space = "open".
    const now = Date.now();
    const dbl = now - mapPtr.lastTap < 320 &&
      Math.abs(ev.clientX - mapPtr.lastTapX) < 24 && Math.abs(ev.clientY - mapPtr.lastTapY) < 24;
    mapPtr.lastTap = dbl ? 0 : now;
    mapPtr.lastTapX = ev.clientX; mapPtr.lastTapY = ev.clientY;
    if (dbl) { clearTimeout(mapPtr.scrollTimer); mapOpenAt(mapToWorld(ev)); } else mapTapAt(ev);
  };
  cv.addEventListener("pointerup", end);
  cv.addEventListener("pointercancel", end);
}

// --- UI pieces ---------------------------------------------------------------
function mapRenderBreadcrumb() {
  const el = document.getElementById("map-crumb");
  if (!el) return;
  const parts = (state.mapFocus || "").split(MAP_SEP).filter(Boolean);
  let acc = "";
  const items = [`<a href="#" data-crumb="">${t("Bibliothèque")}</a>`];
  parts.forEach((p, i) => {
    acc += MAP_SEP + p;
    items.push(`<a href="#" data-crumb="${esc(acc)}">${esc(i === 0 ? shortPath(p) : p)}</a>`);
  });
  el.innerHTML = items.join(`<span class="muted"> › </span>`);
  el.querySelectorAll("[data-crumb]").forEach(a => a.addEventListener("click", (ev) => {
    ev.preventDefault();
    state.mapFocus = a.dataset.crumb || null;
    mapResetZoom();
    mapRebuild();
  }));
}

const row = (k, v) => `<div class="map-kv"><span>${k}</span><strong>${v}</strong></div>`;

async function mapEncodeIds(ids, label) {
  if (!ids.length) return;
  try {
    await api("/api/jobs/batch", {
      method: "POST",
      body: JSON.stringify({
        codec: state.codec, profile_name: state.profile,
        eight_bit: state.eight_bit, file_ids: ids,
      }),
    });
    toast(addedMsg(t("{label} ajouté(s)", { label })));
    fetchJobs();
  } catch (e) { toast(e.message, true); }
}

function mapRenderDetail() {
  const el = document.getElementById("map-detail-body");
  const aside = document.getElementById("map-detail");
  if (!el || !aside) return;
  aside.classList.toggle("collapsed", state.mapPanelCollapsed);
  if (state.mapPanelCollapsed) return;
  const sel = state.mapSel;
  if (!sel) {
    el.innerHTML = `<div class="empty" style="padding:24px 8px">${t("Touche un fichier pour ses détails, ou le cadre d'un dossier pour tout sélectionner.")}</div>`;
    return;
  }
  if (sel.kind === "group") return mapRenderGroupDetail(el, sel);
  mapRenderFileDetail(el, sel.file);
}

function mapRenderGroupDetail(el, sel) {
  const files = sel.files;
  const candidates = files.filter(f => f.category === "candidate" && f.id != null);
  const sizeTotal = files.reduce((s, f) => s + (f.size_bytes || 0), 0);
  const gainTotal = candidates.reduce((s, f) => s + (f.est_gain_bytes || 0), 0);
  const codecLabel = `${state.codec}${state.eight_bit ? " 8-bit" : ""} · ${esc(state.profile)}`;
  el.innerHTML = `
    <div class="map-file-title">${esc(sel.label)}</div>
    <div class="muted" style="margin-bottom:10px">${t("Sélection multiple")}</div>
    ${row(t("Fichiers"), `${files.length}`)}
    ${row(t("Candidats à encoder"), `${candidates.length}`)}
    ${row(t("Taille totale"), fmtBytes(sizeTotal))}
    ${row(t("Gain estimé total"), `<span style="color:var(--good)">−${fmtBytes(gainTotal)}</span>`)}
    ${candidates.length ? `
      <button class="btn" id="map-encode-group" style="margin-top:12px;width:100%">
        ${t("Ajouter {n} fichier(s) à la file ({codec})", { n: candidates.length, codec: codecLabel })}
      </button>`
      : `<div class="muted" style="margin-top:12px">${t("Aucun candidat à encoder dans cette sélection.")}</div>`}`;
  const btn = document.getElementById("map-encode-group");
  if (btn) btn.addEventListener("click", () =>
    mapEncodeIds(candidates.map(f => f.id), t("{n} fichier(s)", { n: candidates.length })));
}

function mapRenderFileDetail(el, f) {
  const catLabel = (MAP_CATS.find(c => c.key === f.category) || {}).label || f.category;
  el.innerHTML = `
    <div class="map-file-title">${esc(f.filename)}</div>
    <div class="muted" style="word-break:break-all;margin-bottom:10px">${esc(f.path)}</div>
    ${row(t("Catégorie"), esc(catLabel))}
    ${f.excluded_reason ? row(t("Raison"), esc(f.excluded_reason)) : ""}
    ${row(t("Taille"), fmtBytes(f.size_bytes))}
    ${f.category === "candidate" ? row(t("Sortie estimée"), fmtBytes(f.est_out_bytes)) : ""}
    ${f.category === "candidate" ? row(t("Gain estimé"), `<span style="color:var(--good)">−${fmtBytes(f.est_gain_bytes)}</span>`) : ""}
    ${row(t("Score"), f.score != null ? f.score.toFixed(0) : "—")}
    ${row(t("Surdébit"), f.overhead_ratio ? f.overhead_ratio.toFixed(1) + "×" : "—")}
    ${row(t("Codec"), esc(f.vcodec || "—"))}
    ${row(t("Résolution"), fmtRes(f.width, f.height))}
    ${row(t("Durée"), fmtDur(f.duration_s))}
    ${f.is_hdr ? row("HDR", f.is_hdr10_plus ? "HDR10+" : t("oui")) : ""}
    ${f.root ? row(t("Scan"), esc(f.root)) : ""}
    ${f.category === "candidate" && f.id != null ? `
      <button class="btn" id="map-encode" style="margin-top:12px;width:100%">
        ${t("Ajouter à la file ({codec})", { codec: `${state.codec}${state.eight_bit ? " 8-bit" : ""} · ${esc(state.profile)}` })}
      </button>` : ""}
    ${f.series_title ? `
      <button class="btn ghost sm" id="map-sel-series" style="margin-top:8px;width:100%">
        ⧉ ${t("Sélectionner la série « {title} »", { title: esc(f.series_title) })}
      </button>` : ""}`;
  const btn = document.getElementById("map-encode");
  if (btn) btn.addEventListener("click", () => mapEncodeIds([f.id], t("1 fichier")));
  const sser = document.getElementById("map-sel-series");
  if (sser) sser.addEventListener("click", () => {
    mapSelectSeries(f.series_title);
    mapRenderDetail();
    mapDraw();
  });
}

function mapRenderFilters() {
  const el = document.getElementById("map-filters");
  if (!el) return;
  // Group visible stats by scan root.
  const byRoot = new Map();
  for (const f of state.mapFiles) {
    const label = f.root || MAP_OTHER_ROOT;
    const g = byRoot.get(label) || { n: 0, size: 0 };
    g.n++; g.size += f.size_bytes || 0;
    byRoot.set(label, g);
  }
  const roots = [...byRoot.keys()].sort((a, b) =>
    a === MAP_OTHER_ROOT ? 1 : b === MAP_OTHER_ROOT ? -1 : a.localeCompare(b));
  const scanRows = roots.map(rt => {
    const g = byRoot.get(rt);
    return `<label class="map-check">
      <input type="checkbox" data-map-scan="${esc(rt)}" ${state.mapHidden.scans.has(rt) ? "" : "checked"}>
      <span class="map-check-label" title="${esc(rt)}">${esc(rt)}</span>
      <span class="muted">${g.n} · ${fmtBytes(g.size)}</span>
    </label>`;
  }).join("") || `<div class="muted">${t("Aucun scan enregistré — lance un scan.")}</div>`;

  const catRows = MAP_CATS.map(c => `<label class="map-check">
      <input type="checkbox" data-map-cat="${c.key}" ${state.mapHidden.cats.has(c.key) ? "" : "checked"}>
      <span class="map-swatch" style="background:${c.swatch === "score" ? MAP_SCORE_GRADIENT : c.swatch}"></span>
      <span class="map-check-label">${c.label}</span>
    </label>`).join("");

  el.innerHTML = `
    <h3 style="margin-top:0">${t("Scans")}</h3>
    ${scanRows}
    <h3>${t("Catégories")}</h3>
    ${catRows}
    <h3>${t("Légende")}</h3>
    <div class="map-legend">
      <div><span class="map-swatch" style="background:${MAP_SCORE_GRADIENT}"></span> ${t("partie en L = gain (couleur = score)")}</div>
      <div><span class="map-swatch" style="background:${MAP_OUT_COLOR}"></span> ${t("coin = taille estimée après compression")}</div>
      <div class="muted" style="font-size:12px;margin-top:6px">${t("Aire d'un pavé = taille du fichier. Clique un dossier pour tout sélectionner.")}</div>
    </div>`;

  el.querySelectorAll("[data-map-scan]").forEach(cb => cb.addEventListener("change", () => {
    const key = cb.dataset.mapScan;
    if (cb.checked) state.mapHidden.scans.delete(key); else state.mapHidden.scans.add(key);
    mapRebuild();
  }));
  el.querySelectorAll("[data-map-cat]").forEach(cb => cb.addEventListener("change", () => {
    const key = cb.dataset.mapCat;
    if (cb.checked) state.mapHidden.cats.delete(key); else state.mapHidden.cats.add(key);
    mapRebuild();
  }));
}

function renderMap() {
  if (state.mapMode !== "tree") return renderVolume();   // volume.js
  const phone = isPhone();
  app.innerHTML = `
    <div class="page-head">
      <h2>${t("Carte")}</h2>
      <div class="actions">${mapModeSeg()}<button class="btn ghost sm" id="map-reload">${icon("refresh")}${t("Recharger")}</button></div>
    </div>
    <div class="map-layout" id="map-layout">
      <aside class="panel map-side"><details ${phone ? "" : "open"}><summary>${icon("sliders")}${t("Filtres et légende")}</summary>
        <div id="map-filters"></div></details></aside>
      <div class="panel map-main">
        <div class="map-toolbar">
          <div id="map-crumb" class="map-crumb"></div>
          <div class="spacer"></div>
          <button class="btn ghost sm icon" id="map-zoom-out" aria-label="${t("Dézoomer")}">−</button>
          <button class="btn ghost sm icon" id="map-zoom-in" aria-label="${t("Zoomer")}">+</button>
          <button class="btn ghost sm" id="map-zoom-reset">1:1</button>
        </div>
        <div class="map-canvas-wrap"><canvas id="map-canvas"></canvas></div>
        <div class="map-hint">${phone ? t("Glisser : déplacer · pincer : zoomer · double-tap : ouvrir un dossier")
          : t("Molette : zoomer · glisser : déplacer · double-clic : ouvrir un dossier")}</div>
      </div>
      <aside class="panel map-detail" id="map-detail">
        <button class="map-collapse" id="map-collapse" title="${t("Replier / déplier")}">${state.mapPanelCollapsed ? "«" : "»"}</button>
        <div id="map-detail-body"></div>
      </aside>
    </div>`;

  mapBindModeSeg();
  document.getElementById("map-reload").addEventListener("click", async () => {
    state.mapLoaded = false;
    renderMap();
  });
  document.getElementById("map-collapse").addEventListener("click", () => {
    state.mapPanelCollapsed = !state.mapPanelCollapsed;
    document.getElementById("map-collapse").textContent = state.mapPanelCollapsed ? "«" : "»";
    mapRenderDetail();
    // The canvas area changed width -> recompute the layout.
    requestAnimationFrame(mapRebuild);
  });
  const zoomBtn = (id, f) => document.getElementById(id).addEventListener("click", f);
  zoomBtn("map-zoom-in", () => { state.mapZoom.scale = Math.min(60, state.mapZoom.scale * 1.4); mapDraw(); });
  zoomBtn("map-zoom-out", () => {
    state.mapZoom.scale = Math.max(1, state.mapZoom.scale / 1.4);
    if (state.mapZoom.scale === 1) { state.mapZoom.tx = 0; state.mapZoom.ty = 0; }
    mapDraw();
  });
  zoomBtn("map-zoom-reset", mapResetZoom);

  mapRenderDetail();
  mapBindCanvas();

  if (mapResizeObs) mapResizeObs.disconnect();
  mapResizeObs = new ResizeObserver(() => { if (state.view === "map") mapRebuild(); });
  mapResizeObs.observe(document.querySelector(".map-canvas-wrap"));

  if (!state.mapLoaded) {
    document.getElementById("map-filters").innerHTML = `<div class="muted">${t("Chargement…")}</div>`;
    loadMapData()
      .then(() => { if (state.view === "map") { mapRenderFilters(); mapRebuild(); } })
      .catch(e => toast(e.message, true));
  } else {
    mapRenderFilters();
    mapRebuild();
  }
}

// ---------- QUEUE ----------
const TERMINAL_STATES = ["DONE", "REJECTED", "CANCELLED", "FAILED", "RESTORED"];
const STOPPABLE_STATES = ["QUEUED", "COPYING_IN", "READY", "ENCODING", "PAUSED", "STOPPED"];
const RUNNING_STATES = ["COPYING_IN", "ENCODING", "PAUSED", "VALIDATING", "COPYING_BACK", "REPLACING"];

// Derive series + season + episode from a filename ("Series - S04E05 - Title",
// "Series.Name.S01E02", "Series 1x04"). Returns null for movies / no match.
function parseEpisode(filename) {
  const name = filename || "";
  let m = name.match(/^(.*?)[ ._\-]+s(\d{1,3})e(\d{1,4})/i);
  if (!m) m = name.match(/^(.*?)[ ._\-]+(\d{1,2})x(\d{1,3})/i);
  if (!m) return null;
  const series = m[1].replace(/[._]+/g, " ").replace(/[\s\-]+$/, "").trim();
  if (!series) return null;
  return { series, season: parseInt(m[2], 10), episode: parseInt(m[3], 10) };
}
function episodeGroupKey(ep) { return `${ep.series.toLowerCase()}|${ep.season}`; }

// Group keys (series+season) that hold >=2 queued jobs -> worth a foldable header.
function queueGroupKeys() {
  const counts = new Map();
  for (const j of state.jobs) {
    const ep = parseEpisode(j.filename);
    if (!ep) continue;
    const k = episodeGroupKey(ep);
    counts.set(k, (counts.get(k) || 0) + 1);
  }
  return [...counts.entries()].filter(([, n]) => n >= 2).map(([k]) => k);
}

// One line per episode being worked on, shown in the folded group header so
// the block holding the current encode stands out without unfolding it.
function groupLiveLine(jobsArr) {
  const live = jobsArr.filter(j => RUNNING_STATES.includes(j.state));
  if (!live.length) return "";
  return `<div class="job-group-live">${live.map(j => {
    const ep = parseEpisode(j.filename);
    const pct = Math.round((j.progress || 0) * 100);
    const what = j.state === "ENCODING" ? `${t("{pct} %", { pct })}${j.eta_s != null ? ` · ${t("reste {time}", { time: fmtDur(j.eta_s) })}` : ""}` : stateLabel(j.state);
    const bar = ["ENCODING", "PAUSED"].includes(j.state)
      ? `<div class="progress ${j.state === "PAUSED" ? "paused" : ""}"><span style="width:${pct}%"></span></div>` : "";
    return `<div class="jgl-row"><span class="jgl-ep">${ep ? "E" + String(ep.episode).padStart(2, "0") : ""}</span>${bar}<span class="jgl-what">${esc(what)}</span></div>`;
  }).join("")}</div>`;
}
function groupCard(g) {
  const collapsed = !state.queueExpanded.has(g.key);
  const jobsArr = g.jobs.slice().sort((a, b) => a.episode - b.episode).map(e => e.job);
  const n = jobsArr.length;
  const cnt = states => jobsArr.filter(j => states.includes(j.state)).length;
  const nAwait = cnt(["AWAITING_CONFIRMATION"]);
  const nSendQ = cnt(["CONFIRMED"]);
  const nStopped = cnt(["STOPPED"]);
  const nRunning = cnt(RUNNING_STATES);
  const nWaiting = cnt(["QUEUED", "READY"]);
  const nDone = cnt(["DONE"]);
  const nFail = cnt(["FAILED", "REJECTED"]);
  const nCancelled = cnt(["CANCELLED"]);
  const gain = jobsArr.filter(j => j.state === "DONE").reduce((s, j) => s + (j.gain_bytes || 0), 0);
  const ends = jobsArr.map(j => j.est && j.est.end_in_s).filter(x => x != null);
  const qe = state.queueEst;
  const endChip = ends.length && qe && !qe.held
    ? `<span class="chip" title="${t("Fin estimée du dernier épisode de ce bloc")}">${t("fin ≈ {time}", { time: fmtAt(sinceJobs(Math.max(...ends))) })}</span>` : "";
  const chips = [
    nRunning ? `<span class="chip hdr">${t("{n} en cours", { n: nRunning })}</span>` : "",
    nWaiting ? `<span class="chip">${t("{n} en attente", { n: nWaiting })}</span>` : "",
    nAwait ? `<span class="chip warn">${t("{n} à valider", { n: nAwait })}</span>` : "",
    nStopped ? `<span class="chip warn">${tn(nStopped, "{n} arrêté", "{n} arrêtés")}</span>` : "",
    nSendQ ? `<span class="chip good">${tn(nSendQ, "{n} validé · à renvoyer", "{n} validés · à renvoyer")}</span>` : "",
    nDone ? `<span class="chip good">${tn(nDone, "{n} terminé", "{n} terminés")}${gain ? ` · −${fmtBytes(gain)}` : ""}</span>` : "",
    nFail ? `<span class="chip bad">${tn(nFail, "{n} échec", "{n} échecs")}</span>` : "",
    nCancelled ? `<span class="chip">${tn(nCancelled, "{n} annulé", "{n} annulés")}</span>` : "",
    endChip,
  ].join("");
  const body = collapsed ? "" : `<div class="job-group-body">${jobsArr.map(jobCard).join("")}</div>`;
  return `<div class="job-group ${collapsed ? "collapsed" : ""} ${nRunning ? "live" : ""}">
    <div class="job-group-head" data-group="${esc(g.key)}">
      <span class="chev">▾</span>
      <div class="job-group-title">${esc(g.series)} <span class="muted">· ${t("Saison {n}", { n: g.season })}</span></div>
      <span class="muted job-group-count">${plural(n, "épisode")}</span>
      ${cnt(STOPPABLE_STATES) || cnt(["CANCELLED"]) ? `<div class="menu-wrap job-group-more"><button class="btn ghost sm icon" data-group-more="${esc(g.key)}" title="${t("Actions sur la saison")}" aria-label="${t("Actions sur la saison")}">${icon("more")}</button></div>` : ""}
      <div class="job-group-chips">${chips}
        ${nAwait ? `<button class="btn good sm" data-group-confirm="${esc(g.key)}">${icon("check")}${t("Valider ({n})", { n: nAwait })}</button>` : ""}</div>
      ${groupLiveLine(jobsArr)}
    </div>
    ${body}
  </div>`;
}

function renderQueue() {
  const jobs = [...state.jobs].reverse();
  const count = states => jobs.filter(j => states.includes(j.state)).length;
  const nTerminal = count(TERMINAL_STATES);
  const nStoppable = count(STOPPABLE_STATES);
  const nAwaiting = count(["AWAITING_CONFIRMATION"]);
  const nRunning = count(RUNNING_STATES);
  const nQueued = count(["QUEUED", "READY"]);
  const doneGain = jobs.filter(j => j.state === "DONE").reduce((s, j) => s + (j.gain_bytes || 0), 0);
  const groupKeys = queueGroupKeys();
  const allSeriesCollapsed = groupKeys.every(k => !state.queueExpanded.has(k));
  const paused = state.queuePaused;
  const qe = state.queueEst;
  const stopped = state.queueStopped && !paused;
  const nLive = count(["COPYING_IN", "ENCODING", "VALIDATING"]);
  const nLiveEnc = count(["COPYING_IN", "ENCODING", "PAUSED"]);
  const nRetry = count(["STOPPED", "CANCELLED"]);

  const header = `
    <div class="page-head">
      <h2>${t("File d'attente")}</h2>
      <div class="actions">
        ${nAwaiting ? `<button class="btn good" id="q-confirm-all">${icon("check")}${t("Tout valider ({n})", { n: nAwaiting })}</button>` : ""}
        ${paused || stopped
          ? `<button class="btn ${paused ? "ghost" : "good"}" id="q-resume-all" ${!paused && !nLive && !nQueued ? "disabled" : ""}>${icon("play")}${paused ? t("Reprendre") : nLive ? t("Relancer") : `${t("Lancer la file")}${nQueued ? ` (${nQueued})` : ""}`}</button>`
          : `<button class="btn ghost" id="q-pause-all" ${nStoppable === 0 ? "disabled" : ""}>${icon("pause")}${t("Pause")}</button>`}
        <div class="menu-wrap"><button class="btn ghost icon" id="q-more" aria-label="${t("Plus d'actions")}" title="${t("Plus d'actions")}">${icon("more")}</button></div>
      </div>
    </div>
    ${paused ? `<div class="banner">${icon("pause")}${t("File en pause : encodages figés, aucun ne démarre.")}</div>` : ""}
    ${!paused && !stopped && autoHold() && (nQueued || count(["PAUSED"])) ? `<div class="banner">${icon("clock")}<span>${esc(autoHoldTitle())}</span><button class="btn ghost sm" id="q-run-now">${t("Lancer maintenant")}</button></div>` : ""}
    ${stopped && nLive ? `<div class="banner">${icon("stop")}${stopBannerText(nLive)}</div>` : ""}
    ${stopped && !nLive && nQueued ? `<div class="banner">${icon("stop")}${tn(nQueued, "File arrêtée : {n} fichier attend. « Lancer la file » quand tu veux.", "File arrêtée : {n} fichiers attendent. « Lancer la file » quand tu veux.")}</div>` : ""}
    ${jobs.length ? `<div class="qsummary">
      <div class="qstat accent"><div class="k">${t("En cours")}</div><div class="v">${nRunning}</div></div>
      <div class="qstat"><div class="k">${t("Reste")}${nQueued ? ` · ${t("{n} en attente", { n: nQueued })}` : ""}</div><div class="v">${qe && qe.finish_in_s > 0 ? fmtEst(sinceJobs(qe.finish_in_s), qe.approx) : "—"}</div>${qe && qe.finish_in_s > 0 ? `<div class="sub">${qe.held ? t("file arrêtée") : t("fin vers {time}", { time: fmtAt(sinceJobs(qe.finish_in_s)) })}</div>` : ""}</div>
      <div class="qstat warn"><div class="k">${t("À valider")}</div><div class="v">${nAwaiting}</div></div>
      <div class="qstat good"><div class="k">${t("Gagné")}</div><div class="v">${doneGain ? fmtBytes(doneGain) : "—"}</div></div>
    </div>` : ""}`;

  if (jobs.length === 0) {
    app.innerHTML = header + emptyState("queue", t("File vide"),
      t("Sélectionne des films ou des épisodes puis « Ajouter »."), { href: href("movies"), label: t("Voir les films") });
  } else {
    // Group episodes of the same series+season under a foldable header; movies and
    // lone episodes render as standalone cards. Order follows the newest-first list.
    const order = [];
    const groupMap = new Map();
    for (const j of jobs) {
      const ep = parseEpisode(j.filename);
      const key = ep ? episodeGroupKey(ep) : null;
      if (key) {
        let g = groupMap.get(key);
        if (!g) { g = { key, series: ep.series, season: ep.season, jobs: [] }; groupMap.set(key, g); order.push({ group: g }); }
        g.jobs.push({ job: j, episode: ep.episode });
      } else {
        order.push({ job: j });
      }
    }
    // Read from the top: what runs now, what waits for the user, then what is
    // waiting in the order it will be encoded (next one first), then the rest
    // (stopped, cancelled, failed, done), most recent first.
    const rankOf = j => RUNNING_STATES.includes(j.state) ? 0
      : ["AWAITING_CONFIRMATION", "CONFIRMED"].includes(j.state) ? 1
      : ["QUEUED", "READY"].includes(j.state) ? 2 : 3;
    const keyOf = item => {
      const js = item.job ? [item.job] : item.group.jobs.map(e => e.job);
      const rank = Math.min(...js.map(rankOf));
      const ids = js.filter(j => rankOf(j) === rank).map(j => j.id);
      return [rank, rank === 3 ? -Math.max(...ids) : Math.min(...ids)];
    };
    const keys = new Map(order.map(item => [item, keyOf(item)]));
    order.sort((a, b) => keys.get(a)[0] - keys.get(b)[0] || keys.get(a)[1] - keys.get(b)[1]);
    app.innerHTML = header + order.map(item => {
      if (item.job) return jobCard(item.job);
      return item.group.jobs.length === 1 ? jobCard(item.group.jobs[0].job) : groupCard(item.group);
    }).join("");
  }

  const onClick = (id, fn) => { const b = document.getElementById(id); if (b) b.addEventListener("click", fn); };
  const bulk = async (url, msg) => {
    try { await api(url, { method: "POST" }); toast(msg); fetchJobs(); }
    catch (e) { toast(e.message, true); }
  };
  onClick("q-confirm-all", confirmAllJobs);
  onClick("q-pause-all", () => bulk("/api/jobs/pause-all", t("File en pause")));
  onClick("q-resume-all", launchQueue);
  onClick("q-run-now", runQueueNow);
  onClick("q-more", (e) => openMenu(e.currentTarget, [
    { icon: "fold", label: allSeriesCollapsed ? t("Déplier les séries") : t("Replier les séries"), disabled: groupKeys.length === 0,
      run: () => {
        if (allSeriesCollapsed) groupKeys.forEach(k => state.queueExpanded.add(k));
        else state.queueExpanded.clear();
        renderQueue();
      } },
    { icon: "refresh", label: t("Relancer les arrêtés et annulés ({n})", { n: nRetry }), disabled: nRetry === 0,
      run: async () => {
        try { const r = await api("/api/jobs/retry-all", { method: "POST" }); toast(tn(r.retried, "{n} job remis dans la file", "{n} jobs remis dans la file")); fetchJobs(); }
        catch (e) { toast(e.message, true); }
      } },
    { icon: "broom", label: t("Retirer les terminés ({n})", { n: nTerminal }), disabled: nTerminal === 0,
      run: async () => {
        try { const r = await api("/api/jobs/clear", { method: "POST" }); toast(t("{n} job(s) retiré(s)", { n: r.removed })); fetchJobs(); }
        catch (e) { toast(e.message, true); }
      } },
    "-",
    { icon: "stop", label: t("Arrêter après les encodages en cours"), disabled: paused || stopped || nStoppable === 0,
      run: () => bulk("/api/jobs/stop-after-current", t("File arrêtée : les encodages en cours vont se terminer")) },
    { icon: "stop", label: t("Arrêter maintenant"), disabled: nLiveEnc === 0,
      run: () => {
        if (!confirm(tn(nLiveEnc, "Arrêter maintenant ? {n} encodage en cours est perdu mais reste dans la file : « Reprendre » le relance depuis le début.", "Arrêter maintenant ? {n} encodages en cours sont perdus mais restent dans la file : « Reprendre » les relance depuis le début."))) return;
        bulk("/api/jobs/stop-now", t("File arrêtée : encodages interrompus, remis en attente"));
      } },
    { icon: "x", label: t("Tout annuler ({n})", { n: nStoppable }), danger: true, disabled: nStoppable === 0,
      run: () => {
        if (!confirm(tn(nStoppable, "Annuler {n} job ? Ils ne seront pas encodés et la progression en cours sera perdue.", "Annuler {n} jobs ? Ils ne seront pas encodés et la progression en cours sera perdue."))) return;
        bulk("/api/jobs/stop-all", t("Tous les jobs annulés"));
      } },
  ]));
  jobs.forEach(j => {
    const root = document.getElementById(`job-${j.id}`);
    if (!root) return;
    root.querySelectorAll("[data-act]").forEach(b => b.addEventListener("click", () => jobAction(j.id, b.dataset.act)));
    const del = root.querySelector("[data-del]");
    if (del) del.addEventListener("click", () => deleteJob(j.id));
    const tog = root.querySelector("[data-checks]");
    if (tog) tog.addEventListener("click", () => {
      state.openChecks.has(j.id) ? state.openChecks.delete(j.id) : state.openChecks.add(j.id);
      renderQueue();
    });
  });
  // Series/season group headers: toggle fold; the confirm button acts on the group.
  app.querySelectorAll("[data-group]").forEach(h => h.addEventListener("click", () => {
    const key = h.getAttribute("data-group");
    if (state.queueExpanded.has(key)) state.queueExpanded.delete(key); else state.queueExpanded.add(key);
    renderQueue();
  }));
  app.querySelectorAll("[data-group-confirm]").forEach(b => b.addEventListener("click", (ev) => {
    ev.stopPropagation();
    confirmGroup(b.getAttribute("data-group-confirm"));
  }));
  app.querySelectorAll("[data-group-more]").forEach(b => b.addEventListener("click", (ev) => {
    ev.stopPropagation();
    openGroupMenu(b, b.getAttribute("data-group-more"));
  }));
}
// Whole-season actions from a group header: cancel what is not finished yet
// (reversible: "Relancer" puts the cancelled/stopped episodes back in the queue).
function groupJobs(key, states) {
  return state.jobs.filter(j => {
    if (!states.includes(j.state)) return false;
    const ep = parseEpisode(j.filename);
    return ep && episodeGroupKey(ep) === key;
  });
}
async function groupAction(key, act) {
  const jobs = groupJobs(key, act === "cancel" ? STOPPABLE_STATES : ["STOPPED", "CANCELLED"]);
  if (!jobs.length) return;
  if (act === "cancel") {
    const live = jobs.filter(j => ["COPYING_IN", "ENCODING", "PAUSED"].includes(j.state)).length;
    const msg = tn(jobs.length, "Annuler {n} épisode de cette saison ?", "Annuler {n} épisodes de cette saison ?")
      + (live ? "\n" + tn(live, "{n} encodage en cours sera perdu.", "{n} encodages en cours seront perdus.") : "")
      + "\n" + t("Tu pourras les relancer depuis ce menu.");
    if (!confirm(msg)) return;
  }
  let ok = 0, fail = 0;
  for (const j of jobs) {
    try { await api(`/api/jobs/${j.id}/${act}`, { method: "POST" }); ok++; }
    catch (_) { fail++; }
  }
  const done = act === "cancel" ? tn(ok, "{n} épisode annulé", "{n} épisodes annulés") : tn(ok, "{n} épisode remis dans la file", "{n} épisodes remis dans la file");
  toast(fail ? `${done} · ${tn(fail, "{n} échec", "{n} échecs")}` : done, fail > 0);
  fetchJobs();
}
function openGroupMenu(anchor, key) {
  const nCancel = groupJobs(key, STOPPABLE_STATES).length;
  const nRetry = groupJobs(key, ["STOPPED", "CANCELLED"]).length;
  const items = [];
  if (nRetry) items.push({ icon: "refresh", label: t("Relancer ({n})", { n: nRetry }), run: () => groupAction(key, "retry") });
  if (nCancel) items.push({ icon: "x", label: t("Annuler la saison ({n})", { n: nCancel }), danger: true, run: () => groupAction(key, "cancel") });
  if (items.length) openMenu(anchor, items);
}
// Sequential confirm: each triggers a copy-back + in-place replace (I/O heavy),
// so we never fire them in parallel.
async function confirmSeq(ids) {
  let ok = 0, fail = 0;
  for (const id of ids) {
    try { await api(`/api/jobs/${id}/confirm`, { method: "POST" }); ok++; }
    catch (_) { fail++; }
  }
  toast(fail ? t("{ok} validé(s), {fail} en échec", { ok, fail }) : tn(ok, "{n} fichier validé : remplacement en file", "{n} fichiers validés : remplacement en file"), fail > 0);
  fetchJobs();
}
async function confirmAllJobs() {
  const ids = state.jobs.filter(j => j.state === "AWAITING_CONFIRMATION").map(j => j.id);
  if (!ids.length) return;
  if (!confirm(tn(ids.length, "Remplacer {n} original par la version réencodée ?", "Remplacer {n} originaux par la version réencodée ?") + "\n" + t("(Les originaux restent récupérables dans la corbeille.)"))) return;
  await confirmSeq(ids);
}
async function confirmGroup(key) {
  const ids = state.jobs.filter(j => {
    if (j.state !== "AWAITING_CONFIRMATION") return false;
    const ep = parseEpisode(j.filename);
    return ep && episodeGroupKey(ep) === key;
  }).map(j => j.id);
  if (!ids.length) return;
  if (!confirm(tn(ids.length, "Remplacer {n} épisode de cette saison ?", "Remplacer {n} épisodes de cette saison ?"))) return;
  await confirmSeq(ids);
}
async function deleteJob(id) {
  try {
    await api(`/api/jobs/${id}`, { method: "DELETE" });
    fetchJobs();
  } catch (e) { toast(e.message, true); }
}
function jobCard(j) {
  const pct = Math.round((j.progress || 0) * 100);
  let body = "", actions = "";
  if (j.state === "ENCODING") {
    body = `<div class="progress"><span style="width:${pct}%"></span></div>
      <div class="meta" style="margin-top:6px"><strong style="color:var(--text)">${pct}%</strong> · ${esc(j.speed || "—")} · ${t("reste {time}", { time: fmtDur(j.eta_s) })}</div>`;
    actions = `<button class="btn ghost sm" data-act="pause">${icon("pause")}${t("Pause")}</button>
      <button class="btn bad sm" data-act="forcestop">${icon("stop")}${t("Arrêter")}</button>`;
  } else if (j.state === "PAUSED") {
    body = `<div class="progress paused"><span style="width:${pct}%"></span></div>
      <div class="meta" style="margin-top:6px">${t("En pause à {pct}%", { pct })}</div>`;
    actions = `<button class="btn good sm" data-act="resume">${icon("play")}${t("Reprendre")}</button>
      <button class="btn bad sm" data-act="forcestop">${icon("stop")}${t("Arrêter")}</button>`;
  } else if (j.state === "AWAITING_CONFIRMATION") {
    body = (j.error_message ? `<div class="err-box" style="margin-bottom:8px">${esc(tServer(j.error_message))}</div>` : "")
      + validationBlock(j);
    actions = `<a class="btn ghost sm" href="${href("preview", j.id)}">${icon("play")}${t("Aperçu")}</a>
      <button class="btn good sm" data-act="confirm">${icon("check")}${t("Valider et remplacer")}</button>
      <button class="btn bad sm" data-act="reject">${t("Rejeter")}</button>`;
  } else if (j.state === "CONFIRMED") {
    const line = state.jobs.filter(x => x.state === "CONFIRMED").sort((a, b) => a.id - b.id);
    const rank = line.findIndex(x => x.id === j.id) + 1;
    const sending = state.jobs.some(x => ["COPYING_BACK", "REPLACING"].includes(x.state));
    body = `<div class="muted small">${t("Validé.")} ${rank === 1 && !sending ? t("Renvoi vers la bibliothèque imminent.") : (rank === 1 ? t("En attente de renvoi ({rank}er dans la file).", { rank }) : t("En attente de renvoi ({rank}e dans la file).", { rank }))}</div>`;
    actions = `<button class="btn ghost sm" data-act="unconfirm">${icon("undo")}${t("Annuler la validation")}</button>`;
  } else if (j.state === "STOPPED") {
    body = `<div class="muted small">${t("Arrêté : la progression est perdue.")}${j.media_excluded ? " " + t("Fichier exclu des propositions.") : ""}</div>`;
    actions = `<button class="btn good sm" data-act="retry">${icon("refresh")}${t("Relancer")}</button>
      <button class="btn ghost sm" data-act="cancel">${t("Annuler")}</button>`;
  } else if (j.state === "CANCELLED") {
    if (j.media_excluded) body = `<div class="muted small">${t("Fichier exclu des propositions.")}</div>`;
    actions = `<button class="btn ghost sm" data-act="retry">${icon("refresh")}${t("Relancer")}</button>`;
  } else if (j.state === "FAILED") {
    body = failureBlock(j);
    const lowGain = /^low gain:/.test(j.error_message || "");
    actions = (lowGain
      ? `<button class="btn ghost sm" data-act="force">${icon("refresh")}${t("Encoder quand même")}</button>`
      : `<button class="btn ghost sm" data-act="retry">${icon("refresh")}${t("Réessayer")}</button>`)
      + (j.media_file_id == null ? "" : j.media_excluded
        ? `<button class="btn ghost sm" data-act="include">${icon("undo")}${t("Réinclure")}</button>`
        : `<button class="btn ghost sm" data-act="exclude">${icon("x")}${t("Exclure")}</button>`);
  } else if (j.state === "DONE") {
    body = `<div class="vsum"><span class="gain">−${fmtBytes(j.gain_bytes)}</span><span class="muted">${fmtBytes(j.size_src_bytes)} → ${fmtBytes(j.size_out_bytes)}</span></div>`;
    if (j.restorable) actions = `<button class="btn ghost sm" data-act="restore">${icon("undo")}${t("Remettre l'original")}</button>`;
  } else if (j.state === "RESTORED") {
    body = `<div class="muted small">${t("Original remis en place.")}</div>`;
  } else if (j.state === "COPYING_BACK") {
    body = `<div class="muted small">${t("Copie vers le NAS puis vérification octet par octet…")}</div>`;
  } else if (!TERMINAL_STATES.includes(j.state) && ["QUEUED", "COPYING_IN", "READY"].includes(j.state)) {
    if (j.est) {
      const qe = state.queueEst;
      body = `<div class="muted small">${t("Encodage {time}", { time: fmtEst(j.est.remaining_s) })}${qe && !qe.held ? ` · ${t("fin vers {time}", { time: fmtAt(sinceJobs(j.est.end_in_s)) })}` : ""}</div>`;
    }
    actions = `<button class="btn ghost sm" data-act="cancel">${t("Annuler")}</button>`;
  }
  const terminal = TERMINAL_STATES.includes(j.state);
  const cls = j.state === "AWAITING_CONFIRMATION" ? "await" : j.state === "FAILED" ? "fail" : "";
  return `<div class="job ${cls}" id="job-${j.id}">
    <div class="head">
      <div style="min-width:0">
        <div class="name">${esc(j.filename)}</div>
        <div class="meta">${j.codec === "SVTAV1" ? "AV1" : "HEVC"} ${j.eight_bit ? "8-bit" : "10-bit"} · ${esc(j.profile_name)} · CRF ${j.crf}</div>
      </div>
      <div class="j-side">
        <span class="state ${j.state}">${stateLabel(j.state)}</span>
        ${terminal ? `<button class="btn ghost sm icon" data-del="${j.id}" title="${t("Retirer de la liste")}" aria-label="${t("Retirer")}">${icon("x")}</button>` : ""}
      </div>
    </div>
    ${body ? `<div class="j-body">${body}</div>` : ""}
    ${actions ? `<div class="j-actions">${actions}</div>` : ""}
  </div>`;
}
const CHECK_LABELS = {
  readable: t("Lisible"), duration: t("Durée"), audio_tracks: t("Pistes audio"), subtitle_tracks: t("Sous-titres"),
  size_gain: t("Gain de taille"), video_codec: t("Codec vidéo"), pixel_format: t("Format de pixel"), audio_complete: t("Audio complet"),
};
function validationBlock(j) {
  let report;
  try { report = JSON.parse(j.validation_json); } catch (_) { return ""; }
  const checks = report.checks || [];
  const ko = checks.filter(c => !c.passed);
  const open = state.openChecks.has(j.id) || ko.length > 0;
  const list = checks.map(c =>
    `<span class="check ${c.passed ? "ok" : "ko"}" title="${esc(c.passed ? c.detail : explainCheck(c, report))}">${esc(CHECK_LABELS[c.name] || c.name)}</span>`).join("");
  return `<div class="vsum">
      <span class="gain">−${fmtBytes(report.gain_bytes)}</span>
      <span class="muted">${fmtBytes(report.size_src_bytes)} → ${fmtBytes(report.size_out_bytes)}</span>
      <button type="button" class="checks-toggle" data-checks>${ko.length
        ? `<span style="color:var(--bad)">✗ ${tn(ko.length, "{n} contrôle échoué", "{n} contrôles échoués")}</span>`
        : `<span style="color:var(--good)">✓</span> ${t("{ok}/{total} contrôles", { ok: checks.length, total: checks.length })}`} ${open ? "▴" : "▾"}</button>
    </div>
    ${open ? `<div class="checks">${list}</div>` : ""}`;
}
// ---------- failures in plain words ----------
// Reads the validation report written by backend/vlo/encode/validate.py
// (keep the regexes below in sync with its `detail` strings).
function explainCheck(c, report) {
  const d = c.detail || "";
  const m = (re) => d.match(re);
  let x;
  switch (c.name) {
    case "size_gain":
      return t("Le fichier encodé ({out}) est plus gros que l'original ({src}) : rien à gagner.",
        { out: fmtBytes(report.size_out_bytes), src: fmtBytes(report.size_src_bytes) });
    case "duration":
      return (x = m(/src=([\d.]+)s out=([\d.]+)s/))
        ? t("Durée différente : {src} pour l'original, {out} après encodage.", { src: fmtClock(+x[1]), out: fmtClock(+x[2]) })
        : t("Durée différente de l'original.");
    case "audio_complete":
      return (x = m(/audio ends at (\d+)s \/ (\d+)s/))
        ? t("Le son s'arrête à {at} sur {total}.", { at: fmtClock(+x[1]), total: fmtClock(+x[2]) })
        : t("Le son s'arrête avant la fin.");
    case "audio_tracks":
      return (x = m(/src=(\d+) out=(\d+)/))
        ? t("Pistes audio : {src} dans l'original, {out} après encodage.", { src: x[1], out: x[2] })
        : t("Pistes audio manquantes.");
    case "subtitle_tracks":
      return (x = m(/src=(\d+) out=(\d+)/))
        ? t("Sous-titres : {src} pistes dans l'original, {out} après encodage.", { src: x[1], out: x[2] })
        : t("Sous-titres manquants.");
    case "readable": return t("Le fichier encodé contient des erreurs de lecture.");
    case "video_codec":
      return (x = m(/expected=(\S+) got=(\S+)/))
        ? t("Codec vidéo inattendu : {got} au lieu de {expected}.", { got: x[2], expected: x[1] })
        : t("Codec vidéo inattendu.");
    case "pixel_format":
      return (x = m(/expected (\S+), got=(\S+)/))
        ? t("Profondeur de couleur inattendue : {got} au lieu de {expected}.", { got: x[2], expected: x[1] })
        : t("Profondeur de couleur inattendue.");
  }
  return d;
}
// What to do, by failed check (most telling first).
const CHECK_HINTS = [
  ["duration", t("La source est sans doute mal horodatée ou abîmée : réessayer donnera le même résultat. Exclus-la ou remplace-la par une autre version.")],
  ["audio_complete", t("La source est sans doute abîmée : réessayer donnera le même résultat. Exclus-la ou remplace-la par une autre version.")],
  ["readable", t("Réessaie ; si ça recommence, la source est sans doute abîmée.")],
  ["audio_tracks", t("Une piste n'a pas pu être recopiée. Exclus le fichier, et signale-le avec les détails techniques.")],
  ["subtitle_tracks", t("Une piste n'a pas pu être recopiée. Exclus le fichier, et signale-le avec les détails techniques.")],
  ["video_codec", t("Réessaie ; si ça recommence, signale-le avec les détails techniques.")],
  ["pixel_format", t("Réessaie ; si ça recommence, signale-le avec les détails techniques.")],
  ["size_gain", t("Ce fichier est déjà bien compressé pour ce réglage.")],
];
// Errors raised while copying / encoding: [pattern, title, hint, original untouched?]
const FAILURE_PATTERNS = [
  [/No space left on device|Errno 28/i, () => t("Plus de place sur le disque de travail."), t("Libère de la place, puis réessaie."), true],
  [/ffmpeg exited with (-?\d+)/, (x) => t("ffmpeg s'est arrêté sur une erreur (code {code}).", { code: x[1] }),
    t("Réessaie. Si ça recommence, la source est sans doute abîmée : exclus-la ou remplace-la."), true],
  [/source file not found/, () => t("Fichier original introuvable."),
    t("Il a été déplacé ou renommé, ou le NAS est déconnecté. Relance un scan du dossier."), true],
  [/copy from source failed/, () => t("Copie depuis la bibliothèque impossible."),
    t("Vérifie que le NAS est accessible, puis réessaie."), true],
  [/could not probe/, () => t("ffprobe n'a pas pu lire le fichier."),
    t("La source est peut-être abîmée. Réessaie, sinon exclus-la."), true],
  [/local output missing|staged local copy missing/, () => t("Le fichier de travail a disparu."),
    t("Le dossier de travail a peut-être été vidé. Réessaie."), true],
  [/ffmpeg not found/, () => t("ffmpeg introuvable."), t("Vérifie ffmpeg dans les réglages."), true],
  [/low gain: projected saving (-?\d+)% \(minimum (\d+)%\)/,
    (x) => t("Gain trop faible : environ {p} % de place gagnée (minimum {m} %).", { p: x[1], m: x[2] }),
    t("Arrêté après quelques minutes plutôt qu'au bout de plusieurs heures. « Encoder quand même » le traite en entier."), true],
  [/incomplete source: video ends at ([\d.]+)s of ([\d.]+)s/,
    (x) => t("Source incomplète : la vidéo s'arrête à {end} sur {dur} annoncées.", { end: fmtClock(+x[1]), dur: fmtClock(+x[2]) }),
    t("Le fichier de la bibliothèque est coupé (téléchargement interrompu ?). Retélécharge-le ; il n'est plus proposé d'ici là."), true],
];
function explainFailure(j) {
  const raw = j.error_message || "";
  let report = null;
  try { report = JSON.parse(j.validation_json); } catch (_) { /* no report */ }
  const ko = report && report.checks ? report.checks.filter(c => !c.passed) : [];
  if (raw.startsWith("validation failed") && ko.length) {
    const names = new Set(ko.map(c => c.name));
    const hint = CHECK_HINTS.find(([n]) => names.has(n));
    return {
      title: tn(ko.length, "Le fichier encodé n'a pas passé le contrôle :", "Le fichier encodé n'a pas passé {n} contrôles :"),
      lines: ko.map(c => explainCheck(c, report)), hint: hint ? hint[1] : "", safe: true,
      tech: ko.map(c => `${c.name}: ${c.detail}`).join("\n"),
    };
  }
  const msg = raw.replace(/^[A-Za-z]+(?:Error|Exception): /, "");
  for (const [re, title, hint, safe] of FAILURE_PATTERNS) {
    const x = msg.match(re);
    if (x) return { title: title(x), lines: [], hint, safe, tech: raw };
  }
  const first = msg.split("\n")[0];
  return { title: tServer(first) || t("échec"), lines: [], hint: "", safe: false, tech: raw !== first ? raw : "" };
}
function failureBlock(j) {
  const f = explainFailure(j);
  const note = [f.safe ? t("L'original n'a pas été modifié.") : "", f.hint].filter(Boolean).join(" ");
  return `<div class="err-box rich"><strong>${esc(f.title)}</strong>${f.lines.length
      ? `<ul class="err-lines">${f.lines.map(l => `<li>${esc(l)}</li>`).join("")}</ul>` : ""}</div>`
    + (note ? `<div class="err-hint">${esc(note)}</div>` : "")
    + (j.media_excluded
      ? `<div class="err-hint">${t("Il n'est plus proposé (listes, mode simple).")}</div>` : "")
    + (f.tech ? `<details class="err-tech"><summary>${t("Détails techniques")}</summary><pre>${esc(f.tech)}</pre></details>` : "");
}
function stateLabel(s) {
  return ({
    QUEUED: t("En attente"), COPYING_IN: t("Copie…"), READY: t("Prêt"),
    ENCODING: t("Encodage"), PAUSED: t("En pause"), VALIDATING: t("Vérification…"),
    AWAITING_CONFIRMATION: t("À valider"), CONFIRMED: t("Validé · à renvoyer"),
    COPYING_BACK: t("Renvoi…"), REPLACING: t("Remplacement…"), DONE: t("Terminé"), RESTORED: t("Restauré"),
    REJECTED: t("Rejeté"), CANCELLED: t("Annulé"), FAILED: t("Échec"), STOPPED: t("Arrêté"),
  })[s] || s;
}
async function jobAction(id, act) {
  if (act === "exclude" || act === "include") {
    const j = state.jobs.find(x => x.id === id);
    if (j && j.media_file_id != null) await excludeMedia({ file_ids: [j.media_file_id] }, act === "exclude");
    return;
  }
  try {
    if (act === "force") {
      await api(`/api/jobs/${id}/retry?force=true`, { method: "POST" });
      toast(t("Remis dans la file, encodé en entier"));
      fetchJobs();
      return;
    }
    if (act === "forcestop") {
      if (!confirm(t("Arrêter cet encodage ? La progression est perdue ; tu pourras le relancer ou l'annuler."))) return;
      await api(`/api/jobs/${id}/stop`, { method: "POST" });
      toast(t("Encodage arrêté"));
      fetchJobs();
      return;
    }
    if (act === "reject" && !confirm(t("Rejeter ce réencodage ? L'original est conservé."))) return;
    if (act === "restore" && !confirm(t("Remettre l'original à la place de la version réencodée ?"))) return;
    await api(`/api/jobs/${id}/${act}`, { method: "POST" });
    if (act === "confirm") toast(t("Validé : le remplacement est en file"));
    if (act === "unconfirm") toast(t("Validation annulée"));
    if (act === "retry") toast(t("Remis dans la file"));
    if (act === "cancel") toast(t("Job annulé"));
    if (act === "restore") toast(t("Original remis en place"));
    if (act === "reject") toast(t("Réencodage rejeté, original conservé"));
    if (act === "pause") toast(t("Encodage en pause"));
    if (act === "resume") toast(t("Encodage repris"));
    fetchJobs();
  } catch (e) { toast(e.message, true); }
}

// ---------- PREVIEW (check an encode before replacing) ----------
// Route #/preview/<jobId>. "Lecture" streams the file through the server
// (fragmented MP4, restarted at each seek); "Comparer" shows the same frame of
// the original and of the encode, lossless PNG, with a draggable curtain.
const pv = { id: null, info: null, tab: "play", which: "out", audio: 0, sub: -1, mode: null,
             start: 0, t: 0, zoom: "fit", cmpT: null, wipe: 50, seeking: false };

function pvStop() {
  const v = document.getElementById("pv-video");
  if (v) { v.pause(); v.removeAttribute("src"); v.load(); }  // closes the server stream
}
function fmtClock(s) {
  s = Math.max(0, Math.floor(s || 0));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
  return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(x).padStart(2, "0");
}
const LANGS = { fre: t("Français"), fra: t("Français"), fr: t("Français"), eng: t("Anglais"), en: t("Anglais"), ger: t("Allemand"),
  deu: t("Allemand"), spa: t("Espagnol"), ita: t("Italien"), jpn: t("Japonais"), por: t("Portugais"), und: "" };
function trackLabel(tr, i, kind) {
  const lang = tr.language ? (LANGS[tr.language] ?? tr.language) : "";
  const codec = { hdmv_pgs_subtitle: "PGS", dvd_subtitle: "VobSub", subrip: "SRT", ass: "ASS", ac3: "AC3", eac3: "E-AC3",
    dts: "DTS", truehd: "TrueHD", aac: "AAC", opus: "Opus", flac: "FLAC" }[tr.codec] || (tr.codec || "").toUpperCase();
  const ch = kind === "audio" && tr.channels ? ` ${tr.channels > 2 ? (tr.channels - 1) + ".1" : tr.channels === 2 ? t("stéréo") : t("mono")}` : "";
  const bits = [lang || t("Piste {n}", { n: i + 1 }), codec + ch];
  if (tr.title) bits.push(tr.title);
  if (tr.forced) bits.push(t("forcés"));
  return bits.filter(Boolean).join(" · ");
}
// Can this browser decode the file's video as is (no re-encode)?
function browserPlays(v) {
  const hi = v.bit_depth > 8;
  const types = {
    hevc: hi ? 'video/mp4; codecs="hvc1.2.4.L153.B0"' : 'video/mp4; codecs="hvc1.1.6.L153.B0"',
    av1: `video/mp4; codecs="av01.0.12M.${hi ? "10" : "08"}"`,
    h264: hi ? null : 'video/mp4; codecs="avc1.640033"',
    vp9: `video/mp4; codecs="vp09.00.51.${hi ? "10" : "08"}"`,
  };
  const t = types[v.codec];
  if (!t) return false;
  if (window.MediaSource && MediaSource.isTypeSupported) return MediaSource.isTypeSupported(t);
  return document.createElement("video").canPlayType(t) !== "";
}
function pvFile() { return pv.info[pv.which]; }
function pvCodecName(v) { return ({ hevc: "HEVC", av1: "AV1", h264: "H.264", vp9: "VP9", mpeg2video: "MPEG-2" }[v.codec] || v.codec.toUpperCase()) + ` ${v.bit_depth}-bit`; }

async function openPreview(id) {
  if (pv.id !== id || !pv.info) {
    Object.assign(pv, { id, info: null, tab: pv.tab, which: "out", audio: 0, sub: -1, mode: null, start: 0, t: 0, cmpT: null, wipe: 50 });
    app.innerHTML = `<div class="muted" style="padding:20px">${t("Analyse des fichiers…")}</div>`;
    try { pv.info = await api(`/api/jobs/${id}/preview`); }
    catch (e) {
      app.innerHTML = `<div class="page-head"><a class="btn ghost sm" href="${href("queue")}">${icon("back")}${t("File")}</a></div>
        <div class="err-box">${esc(e.message)}</div>`;
      return;
    }
    pv.cmpT = Math.round(pv.info.out.duration_s / 3);
  }
  renderPreview();
}

function renderPreview() {
  if (!pv.info) return;
  pvStop();
  const job = state.jobs.find(j => j.id === pv.id);
  const o = pv.info.out, s = pv.info.src;
  const gain = s.size_bytes - o.size_bytes;
  app.innerHTML = `
    <div class="page-head pv-head">
      <a class="btn ghost sm icon" href="${href("queue")}" aria-label="${t("Retour à la file")}">${icon("back")}</a>
      <div style="min-width:0;flex:1">
        <div class="pv-title">${esc(job ? job.filename : t("Aperçu"))}</div>
        <div class="muted small">${pvCodecName(s.video)} ${fmtBytes(s.size_bytes)} → ${pvCodecName(o.video)} ${fmtBytes(o.size_bytes)}
          ${gain > 0 ? `<span class="gain">−${fmtBytes(gain)}</span>` : ""}</div>
      </div>
    </div>
    <div class="seg" role="tablist">
      <button type="button" data-tab="play" class="${pv.tab === "play" ? "on" : ""}">${icon("play")}${t("Lecture")}</button>
      <button type="button" data-tab="cmp" class="${pv.tab === "cmp" ? "on" : ""}">${icon("sliders")}${t("Comparer l'image")}</button>
    </div>
    <div id="pv-body"></div>
    ${job && job.state === "AWAITING_CONFIRMATION" ? `<div class="pv-actions">
      <button class="btn good" id="pv-confirm">${icon("check")}${t("Valider et remplacer")}</button>
      <button class="btn bad" id="pv-reject">${t("Rejeter")}</button></div>` : ""}`;
  const onClick = (id, fn) => { const b = document.getElementById(id); if (b) b.addEventListener("click", fn); };
  app.querySelectorAll("[data-tab]").forEach(b => b.addEventListener("click", () => { pv.tab = b.dataset.tab; renderPreview(); }));
  onClick("pv-confirm", async () => { pvStop(); await jobAction(pv.id, "confirm"); navigate("queue"); });
  onClick("pv-reject", async () => {
    if (!confirm(t("Rejeter ce réencodage ? L'original est conservé."))) return;
    pvStop();
    try { await api(`/api/jobs/${pv.id}/reject`, { method: "POST" }); toast(t("Réencodage rejeté, original conservé")); fetchJobs(); navigate("queue"); }
    catch (e) { toast(e.message, true); }
  });
  if (pv.tab === "play") renderPlayer(); else renderCompare();
}

// --- Lecture ---------------------------------------------------------------
function renderPlayer() {
  const f = pvFile();
  if (pv.mode === null) pv.mode = browserPlays(f.video) ? "copy" : "h264";
  const sub = pv.sub >= 0 ? f.subs[pv.sub] : null;
  const burned = sub && !sub.text;
  const reencoded = pv.mode === "h264" || burned;
  const audioOpts = f.audio.length
    ? f.audio.map((a, i) => `<option value="${i}" ${i === pv.audio ? "selected" : ""}>${esc(trackLabel(a, i, "audio"))}</option>`).join("")
    : `<option value="-1">${t("Aucune piste audio")}</option>`;
  const subOpts = `<option value="-1">${t("Aucun")}</option>` + f.subs.map((tr, i) =>
    `<option value="${i}" ${i === pv.sub ? "selected" : ""}>${esc(trackLabel(tr, i, "sub"))}${tr.text ? "" : ` ${t("(incrusté)")}`}</option>`).join("");
  document.getElementById("pv-body").innerHTML = `
    <div class="seg small-seg">
      <button type="button" data-which="out" class="${pv.which === "out" ? "on" : ""}">${t("Encodé")}</button>
      <button type="button" data-which="src" class="${pv.which === "src" ? "on" : ""}">${t("Original")}</button>
    </div>
    <div class="pv-player" id="pv-player">
      <video id="pv-video" playsinline preload="auto"></video>
      <div class="pv-loading hidden" id="pv-loading">${t("Chargement…")}</div>
    </div>
    <div class="pv-controls">
      <button class="btn ghost icon" id="pv-play" aria-label="${t("Lecture")}">${icon("play")}</button>
      <span class="pv-time" id="pv-time">0:00</span>
      <input type="range" id="pv-seek" min="0" max="${Math.floor(f.duration_s)}" step="1" value="${Math.floor(pv.t)}" aria-label="${t("Position")}">
      <span class="pv-time muted">${fmtClock(f.duration_s)}</span>
      <button class="btn ghost icon" id="pv-full" aria-label="${t("Plein écran")}">${icon("expand")}</button>
    </div>
    <div class="fields pv-tracks">
      <label class="field"><span>${t("Audio")}</span><select id="pv-audio">${audioOpts}</select></label>
      <label class="field"><span>${t("Sous-titres")}</span><select id="pv-sub">${subOpts}</select></label>
    </div>
    <div class="pv-note ${reencoded ? "warn" : ""}">${reencoded
      ? `${burned ? t("Vidéo convertie en H.264 pour le navigateur (sous-titres image incrustés) : elle ne montre pas la qualité exacte.") : t("Vidéo convertie en H.264 pour le navigateur : elle ne montre pas la qualité exacte.")} ${t("Pour juger l'image, utilise {link}.", { link: `<a href="#" id="pv-to-cmp">${t("Comparer l'image")}</a>` })}`
      : t("Image d'origine ({codec}), sans conversion. Audio converti en stéréo pour le navigateur.", { codec: pvCodecName(f.video) })}</div>`;

  const v = document.getElementById("pv-video");
  const seek = document.getElementById("pv-seek");
  const timeEl = document.getElementById("pv-time");
  const playBtn = document.getElementById("pv-play");
  const loading = document.getElementById("pv-loading");
  const pos = () => pv.start + (v.currentTime || 0);
  const setPlayIcon = () => { playBtn.innerHTML = icon(v.paused ? "play" : "pause"); };
  v.addEventListener("timeupdate", () => {
    pv.t = pos();
    timeEl.textContent = fmtClock(pv.t);
    if (!pv.seeking) seek.value = Math.floor(pv.t);
  });
  v.addEventListener("play", setPlayIcon);
  v.addEventListener("pause", setPlayIcon);
  v.addEventListener("waiting", () => loading.classList.remove("hidden"));
  v.addEventListener("playing", () => loading.classList.add("hidden"));
  v.addEventListener("canplay", () => loading.classList.add("hidden"));
  v.addEventListener("error", () => {
    loading.classList.add("hidden");
    if (!v.getAttribute("src")) return;
    if (pv.mode === "copy") {  // the browser claimed support but can't decode: convert
      pv.mode = "h264";
      toast(t("Lecture directe impossible : vidéo convertie pour le navigateur"));
      renderPlayer();
      pvLoad(true);
    } else toast(t("Lecture impossible"), true);
  });
  playBtn.addEventListener("click", () => {
    if (!v.getAttribute("src")) return pvLoad(true);
    v.paused ? v.play() : v.pause();
  });
  seek.addEventListener("input", () => { pv.seeking = true; timeEl.textContent = fmtClock(+seek.value); });
  seek.addEventListener("change", () => { pv.seeking = false; pv.t = +seek.value; pvLoad(true); });
  document.getElementById("pv-full").addEventListener("click", () => {
    const el = document.getElementById("pv-player");
    if (document.fullscreenElement) document.exitFullscreen();
    else if (el.requestFullscreen) el.requestFullscreen().catch(() => {});
    else if (v.webkitEnterFullscreen) v.webkitEnterFullscreen();  // iPhone
  });
  v.addEventListener("click", () => playBtn.click());
  app.querySelectorAll("[data-which]").forEach(b => b.addEventListener("click", () => {
    if (pv.which === b.dataset.which) return;
    const wasPlaying = !!v.getAttribute("src") && !v.paused;
    pv.which = b.dataset.which;
    pv.mode = null;
    const nf = pvFile();
    if (pv.audio >= nf.audio.length) pv.audio = 0;
    if (pv.sub >= nf.subs.length) pv.sub = -1;
    renderPlayer();
    if (wasPlaying) pvLoad(true);
  }));
  const reload = () => { const playing = !!v.getAttribute("src") && !v.paused; renderPlayer(); if (playing || pv.t > 0) pvLoad(playing); };
  document.getElementById("pv-audio").addEventListener("change", e => { pv.audio = +e.target.value; reload(); });
  document.getElementById("pv-sub").addEventListener("change", e => { pv.sub = +e.target.value; reload(); });
  const toCmp = document.getElementById("pv-to-cmp");
  if (toCmp) toCmp.addEventListener("click", e => { e.preventDefault(); pv.cmpT = Math.floor(pv.t); pv.tab = "cmp"; renderPreview(); });
  timeEl.textContent = fmtClock(pv.t);
}

// (Re)start the stream at pv.t with the current tracks.
async function pvLoad(autoplay) {
  const v = document.getElementById("pv-video");
  if (!v) return;
  const f = pvFile();
  const sub = pv.sub >= 0 ? f.subs[pv.sub] : null;
  const burn = sub && !sub.text ? pv.sub : -1;
  const mode = burn >= 0 ? "h264" : pv.mode;
  document.getElementById("pv-loading").classList.remove("hidden");
  let start = pv.t;
  try {
    const r = await api(`/api/jobs/${pv.id}/preview/seek?which=${pv.which}&t=${pv.t.toFixed(2)}&mode=${mode}`);
    start = r.start;
  } catch (_) {}
  if (document.getElementById("pv-video") !== v) return;  // re-rendered meanwhile
  pv.start = start;
  const te = document.getElementById("pv-time");
  if (te) te.textContent = fmtClock(start);
  const q = `which=${pv.which}&start=${start.toFixed(3)}`;
  v.querySelectorAll("track").forEach(t => t.remove());
  v.src = `/api/jobs/${pv.id}/preview/stream?${q}&audio=${f.audio.length ? pv.audio : -1}&mode=${mode}&burn=${burn}`;
  if (sub && sub.text) {
    const tr = document.createElement("track");
    tr.kind = "subtitles"; tr.default = true; tr.srclang = (sub.language || "und").slice(0, 2);
    tr.label = trackLabel(sub, pv.sub, "sub");
    tr.src = `/api/jobs/${pv.id}/preview/subs?${q}&sub=${pv.sub}`;
    v.appendChild(tr);
    tr.addEventListener("load", () => { tr.track.mode = "showing"; });
    tr.track.mode = "showing";
  }
  if (autoplay) v.play().catch(() => {});
}

// --- Comparer --------------------------------------------------------------
function renderCompare() {
  const dur = pv.info.out.duration_s;
  const ct = Math.min(Math.max(0, pv.cmpT ?? Math.round(dur / 3)), Math.max(0, Math.floor(dur) - 1));
  pv.cmpT = ct;
  const zooms = [["fit", t("Ajusté")], ["1", t("100 %")], ["2", t("200 %")]];
  document.getElementById("pv-body").innerHTML = `
    <div class="pv-controls">
      <button class="btn ghost sm" id="cmp-prev" aria-label="${t("10 secondes avant")}">−10 s</button>
      <input type="range" id="cmp-seek" min="0" max="${Math.max(0, Math.floor(dur) - 1)}" step="1" value="${ct}" aria-label="${t("Instant")}">
      <button class="btn ghost sm" id="cmp-next" aria-label="${t("10 secondes après")}">+10 s</button>
      <span class="pv-time" id="cmp-time">${fmtClock(ct)}</span>
    </div>
    <div class="row pv-cmp-bar">
      <div class="seg small-seg">${zooms.map(([z, l]) => `<button type="button" data-zoom="${z}" class="${pv.zoom === z ? "on" : ""}">${l}</button>`).join("")}</div>
      <button class="btn ghost sm" id="cmp-rand">${icon("refresh")}${t("Autre moment")}</button>
    </div>
    <div class="cmp-box">
      <div class="cmp-wrap zoom-${pv.zoom}" id="cmp-wrap">
        <div class="cmp-stage" id="cmp-stage">
          <img id="cmp-out" alt="${t("Encodé")}" draggable="false">
          <div class="cmp-top" id="cmp-top"><img id="cmp-src" alt="${t("Original")}" draggable="false"></div>
        </div>
      </div>
      <div class="cmp-line" id="cmp-line"><span class="cmp-handle" id="cmp-handle" aria-label="${t("Glisser pour comparer")}"></span></div>
      <span class="cmp-tag left">${t("Original")}</span><span class="cmp-tag right">${t("Encodé")}</span>
      <div class="pv-loading" id="cmp-loading">${t("Extraction des images…")}</div>
    </div>
    <div class="pv-note">${t("Même image de l'original (à gauche) et de l'encodé (à droite), sans perte. Fais glisser la barre ; en 100 % ou 200 %, fais défiler pour te déplacer.")}</div>`;

  const stage = document.getElementById("cmp-stage");
  const wrap = document.getElementById("cmp-wrap");
  const top = document.getElementById("cmp-top");
  const line = document.getElementById("cmp-line");
  // The curtain sits at a fixed place of the visible area (pv.wipe % of it),
  // so it stays on screen while a zoomed image is scrolled under it.
  const setWipe = (p) => {
    pv.wipe = Math.min(100, Math.max(0, p));
    const sr = stage.getBoundingClientRect(), wr = wrap.getBoundingClientRect();
    const x = wr.left + wrap.clientWidth * pv.wipe / 100;  // viewport x of the curtain
    const inStage = Math.min(sr.width, Math.max(0, x - sr.left));
    top.style.clipPath = `inset(0 ${sr.width - inStage}px 0 0)`;
    line.style.left = (x - wr.left) + "px";
    line.style.height = wrap.clientHeight + "px";
  };
  setWipe(pv.wipe);
  wrap.addEventListener("scroll", () => setWipe(pv.wipe), { passive: true });
  // Drag the curtain from the handle (touch or mouse); elsewhere the zoomed
  // view scrolls normally. On desktop a plain click anywhere moves it too.
  let dragging = false;
  const fromEvent = (e) => { const r = wrap.getBoundingClientRect(); setWipe((e.clientX - r.left) / wrap.clientWidth * 100); };
  const handle = document.getElementById("cmp-handle");
  handle.addEventListener("pointerdown", (e) => { dragging = true; handle.setPointerCapture(e.pointerId); e.preventDefault(); });
  handle.addEventListener("pointermove", (e) => { if (dragging) fromEvent(e); });
  handle.addEventListener("pointerup", () => { dragging = false; });
  handle.addEventListener("pointercancel", () => { dragging = false; });
  stage.addEventListener("click", (e) => { if (e.pointerType !== "touch" && !e.target.closest(".cmp-handle")) fromEvent(e); });

  const load = () => {
    const tt = pv.cmpT;
    document.getElementById("cmp-time").textContent = fmtClock(tt);
    const loading = document.getElementById("cmp-loading");
    loading.classList.remove("hidden");
    const imgs = ["out", "src"].map(w => {
      const img = document.getElementById(`cmp-${w}`);
      return new Promise(res => {
        img.onload = () => res(true); img.onerror = () => res(false);
        img.src = `/api/jobs/${pv.id}/preview/frame?which=${w}&t=${tt}`;
      });
    });
    Promise.all(imgs).then(ok => {
      if (pv.cmpT !== tt) return;
      loading.classList.add("hidden");
      if (!ok.every(Boolean)) toast(t("Impossible d'extraire l'image à cet instant"), true);
    });
  };
  const seek = document.getElementById("cmp-seek");
  const go = (nt) => { pv.cmpT = Math.min(+seek.max, Math.max(0, Math.round(nt))); seek.value = pv.cmpT; load(); };
  seek.addEventListener("input", () => { document.getElementById("cmp-time").textContent = fmtClock(+seek.value); });
  seek.addEventListener("change", () => go(+seek.value));
  document.getElementById("cmp-prev").addEventListener("click", () => go(pv.cmpT - 10));
  document.getElementById("cmp-next").addEventListener("click", () => go(pv.cmpT + 10));
  document.getElementById("cmp-rand").addEventListener("click", () => go(Math.random() * +seek.max));
  app.querySelectorAll("[data-zoom]").forEach(b => b.addEventListener("click", () => {
    pv.zoom = b.dataset.zoom;
    app.querySelectorAll("[data-zoom]").forEach(x => x.classList.toggle("on", x === b));
    wrap.className = `cmp-wrap zoom-${pv.zoom}`;
    applyZoom();
  }));
  const applyZoom = () => {
    const img = document.getElementById("cmp-out");
    const w = img.naturalWidth;
    if (w) stage.style.setProperty("--ar", w / img.naturalHeight);
    // 100 % = one image pixel per screen pixel (devicePixelRatio-aware).
    stage.style.width = pv.zoom === "fit" || !w ? "" : (w * +pv.zoom / (window.devicePixelRatio || 1)) + "px";
    if (pv.zoom !== "fit") { wrap.scrollLeft = (wrap.scrollWidth - wrap.clientWidth) / 2; wrap.scrollTop = (wrap.scrollHeight - wrap.clientHeight) / 2; }
    setWipe(pv.wipe);
  };
  document.getElementById("cmp-out").addEventListener("load", applyZoom);
  load();
}

// ---------- LOGS ----------
let logsTimer;
function renderLogs() {
  clearInterval(logsTimer);
  app.innerHTML = `
    <div class="page-head">
      <h2>${t("Logs")}</h2>
      <div class="actions">
        <select id="log-level" aria-label="${t("Niveau")}">
          <option value="">${t("Tout")}</option>
          <option value="INFO">${t("Info et +")}</option>
          <option value="WARNING" selected>${t("Avertissements et +")}</option>
          <option value="ERROR">${t("Erreurs")}</option>
        </select>
        <button class="btn ghost icon" id="log-refresh" title="${t("Rafraîchir")}" aria-label="${t("Rafraîchir")}">${icon("refresh")}</button>
        <button class="btn ghost icon" id="log-clear" title="${t("Vider")}" aria-label="${t("Vider")}">${icon("trash")}</button>
      </div>
    </div>
    <div class="panel flush"><div id="log-list" class="logs"></div></div>`;
  document.getElementById("log-level").addEventListener("change", loadLogs);
  document.getElementById("log-refresh").addEventListener("click", loadLogs);
  document.getElementById("log-clear").addEventListener("click", async () => {
    await api("/api/logs/clear", { method: "POST" }); loadLogs();
  });
  loadLogs();
  logsTimer = setInterval(() => { if (state.view === "logs") loadLogs(); else clearInterval(logsTimer); }, 3000);
}
async function loadLogs() {
  const levelSel = document.getElementById("log-level");
  const list = document.getElementById("log-list");
  if (!levelSel || !list) return;
  const level = levelSel.value;
  try {
    const { logs } = await api(`/api/logs?limit=500${level ? "&level=" + level : ""}`);
    if (!logs.length) { list.innerHTML = emptyState("logs", t("Aucun log"), level ? t("Rien à ce niveau.") : ""); return; }
    list.innerHTML = logs.slice().reverse().map(r => `
      <div class="logline ${r.level}">
        <span class="lt">${new Date(r.ts * 1000).toLocaleTimeString()}</span>
        <span class="ll ${r.level}">${r.level}</span>
        <span class="ln">${esc(r.logger)}</span>
        <span class="lm">${esc(r.message)}</span>
      </div>`).join("");
  } catch (e) { toast(e.message, true); }
}

// ---------- SETTINGS ----------
function bandRows(bands, prefix) {
  return bands.map((b) => {
    const hi = b.height_max >= 100000 ? "∞" : b.height_max + "px";
    return `<tr><td>${b.height_min}–${hi}</td>
      <td><input type="number" step="0.001" inputmode="decimal" class="bpp-in" data-grp="${prefix}" data-hmin="${b.height_min}"
        data-hmax="${b.height_max}" value="${b.bpp_target}" style="width:110px"></td></tr>`;
  }).join("");
}
function collectBands(prefix) {
  return [...document.querySelectorAll(`.bpp-in[data-grp="${prefix}"]`)]
    .map(el => [+el.dataset.hmin, +el.dataset.hmax, +el.value]);
}

async function renderSettings() {
  let data;
  try { data = await api("/api/settings"); } catch (e) { return toast(e.message, true); }
  if (state.view !== "settings") return;
  const sc = data.scoring;
  const cd = data.content_detection;
  const enc = data.encoding;
  const np = state.profiles.length;
  const profiles = state.profiles.map((p, i) => `
    <tr>
      <td><strong>${esc(p.name)}</strong></td>
      <td><span class="chip">${profileTier(i, np)}</span></td>
      <td class="num">${p.crf_x265}</td><td>${esc(p.preset_x265)}</td>
      <td class="num">${p.crf_av1}</td><td class="num">${p.preset_av1}</td>
    </tr>`).join("");
  const num = (id, v, attrs = "") => `<input type="number" inputmode="decimal" id="${id}" value="${v}" ${attrs}>`;

  app.innerHTML = `
    <div class="page-head"><h2>${t("Réglages")}</h2></div>

    <div class="panel">
      <h3>${t("Encodage")}</h3>
      <div class="fields">
        <label class="field"><span>${t("Encodages simultanés")}</span>${num("set-par", enc.max_parallel_encodes, 'min="1" step="1"')}</label>
        <label class="field"><span>${t("Analyses simultanées (scan)")}</span>${num("set-scan-workers", enc.scan_workers ?? 8, 'min="1" max="32" step="1"')}</label>
        <label class="field"><span>${t("Tag ajouté au nom")}</span><input type="text" id="set-tag" value="${esc(enc.filename_tag || "")}" placeholder="${t("vide = aucun")}"></label>
        <label class="field"><span>${t("Gain minimum (%)")}</span>${num("set-min-saving", enc.min_saving_pct ?? 15, 'min="0" max="90" step="1"')}</label>
      </div>
      <div class="section-hint" style="margin:-2px 0 8px">${t("Après 3 minutes encodées, un fichier qui gagnerait moins est arrêté et n'est plus proposé (0 = jamais).")}</div>
      <label class="check-line"><input type="checkbox" id="set-rw" ${enc.rewrite_codec_tags ? "checked" : ""}> <span>${t("Renommer le codec dans le nom")} <span class="muted">(x264 → x265)</span></span></label>
      <label class="check-line"><input type="checkbox" id="set-copy" ${enc.copy_to_work !== false ? "checked" : ""}> <span>${t("Copier dans le dossier de travail avant l'encodage")}</span></label>
      <div class="section-hint" style="margin:-2px 0 8px 30px">${t("Conseillé pour une bibliothèque sur NAS ou réseau. Décoche si elle est sur un disque de ce PC : l'encodage lit directement l'original (pas de copie, moins de place utilisée).")}</div>
      <div class="section-hint" style="margin:6px 0 12px">${t("L'audio et les sous-titres sont toujours copiés tels quels.")}</div>
      <button class="btn" id="set-enc-save">${t("Enregistrer")}</button>
    </div>

    ${settingsAutomationPanel(data)}

    <div class="panel">
      <h3>${t("Corbeille")}</h3>
      <div class="section-hint">${t("Après un remplacement, l'original est déplacé dans {dir} à la racine du dossier scanné, puis supprimé après ce délai. On peut le remettre en place depuis la file.", { dir: "<code>.vlo-corbeille</code>" })}</div>
      <div class="fields">
        <label class="field"><span>${t("Garder les originaux (jours)")}</span>${num("set-trash-days", data.trash_days ?? 14, 'min="0" max="365" step="1"')}</label>
      </div>
      <div class="muted small" id="trash-info" style="margin:2px 0 12px">…</div>
      <div class="row">
        <button class="btn" id="set-trash-save">${t("Enregistrer")}</button>
        <button class="btn bad ghost" id="trash-empty" hidden>${icon("trash")}${t("Vider maintenant")}</button>
      </div>
      <div class="section-hint" style="margin-top:8px">${t("0 = pas de corbeille : l'original est supprimé dès la validation.")}</div>
    </div>

    ${settingsIntegrationsPanels(data)}

    <div class="panel" id="sec-panel">
      <h3>${t("Accès depuis les autres appareils")}</h3>
      <div id="sec-info" class="section-hint">…</div>
      <div class="fields" id="sec-fields">
        <label class="field" id="sec-cur-wrap"><span>${t("Mot de passe actuel")}</span><input type="password" id="sec-cur" autocomplete="current-password"></label>
        <label class="field"><span>${t("Nouveau mot de passe")}</span><input type="password" id="sec-new" autocomplete="new-password" minlength="6"></label>
      </div>
      <div class="row">
        <button class="btn" id="sec-save">${icon("lock")}${t("Changer le mot de passe")}</button>
        <button class="btn ghost" id="sec-logout" hidden>${t("Se déconnecter")}</button>
      </div>
    </div>

    <div class="panel">
      <h3>${t("Score de priorité")}</h3>
      <div class="fields">
        <label class="field"><span>${t("Poids surdébit")}</span>${num("set-wo", sc.weight_overhead, 'step="0.1"')}</label>
        <label class="field"><span>${t("Poids gain")}</span>${num("set-wg", sc.weight_gain, 'step="0.1"')}</label>
        <label class="field"><span>${t("Gain de référence (Go)")}</span>${num("set-gr", sc.gain_ref_gb, 'step="0.5"')}</label>
        <label class="field"><span>${t("Surdébit minimum")}</span>${num("set-mo", sc.min_overhead_ratio, 'step="0.1"')}</label>
      </div>
      <label class="check-line"><input type="checkbox" id="set-dv" ${sc.exclude_dolby_vision ? "checked" : ""}> <span>${t("Exclure le Dolby Vision")} <span class="muted">${t("(recommandé)")}</span></span></label>
      <label class="check-line"><input type="checkbox" id="set-hp" ${sc.exclude_hdr10_plus !== false ? "checked" : ""}> <span>${t("Exclure le HDR10+")} <span class="muted">${t("(perdu au réencodage)")}</span></span></label>
      <div class="row" style="margin-top:10px"><button class="btn" id="set-save">${t("Enregistrer")}</button>
      <span class="muted small">${t("Pris en compte au prochain scan.")}</span></div>
    </div>

    <div class="panel">
      <h3>${t("Détection animation / anime")}</h3>
      <label class="field"><span>${t("Clé API TMDB (gratuite sur themoviedb.org)")}</span>
        <input type="text" id="set-tmdb-key" value="${esc(cd.tmdb_api_key || "")}" placeholder="${t("vide = désactivé")}" autocomplete="off" spellcheck="false"></label>
      <label class="check-line"><input type="checkbox" id="set-tmdb-on" ${cd.tmdb_enabled ? "checked" : ""}> <span>${t("Utiliser TMDB")}</span></label>
      <label class="field" style="margin-top:8px"><span>${t("Mots-clés de repli (un par ligne)")}</span>
        <textarea id="set-kw" rows="3">${esc((cd.animation_keywords || []).join("\n"))}</textarea></label>
      <div class="row"><button class="btn" id="set-cd-save">${t("Enregistrer")}</button>
      <span class="muted small">${t("Pris en compte au prochain scan.")}</span></div>
    </div>

    <div class="panel">
      <h3>${t("Dossier de travail local")}</h3>
      <div class="section-hint">${t("Les fichiers y sont copiés, encodés puis renvoyés. Choisis un disque local rapide.")}</div>
      <label class="field"><input type="text" id="set-wd" value="${esc(data.work_dir)}" spellcheck="false"></label>
      <div class="row"><button class="btn" id="set-wd-save">${t("Enregistrer")}</button>
      <span class="muted small">${t("Tolérance de durée : {pct}%", { pct: data.duration_tolerance_pct })}</span></div>
    </div>

    <div class="panel">
      <h3>${t("Cibles bits/pixel")}</h3>
      <div class="section-hint">${t("Plus bas = on attend un fichier plus compressé. L'animation compresse mieux.")}</div>
      <div class="row" style="align-items:flex-start;gap:24px">
        <div style="flex:1;min-width:220px"><div class="muted small" style="margin-bottom:6px">${t("Films et séries")}</div>
          <table><thead><tr><th>${t("Hauteur")}</th><th>bpp</th></tr></thead>
          <tbody>${bandRows(data.reference_bands, "live")}</tbody></table></div>
        <div style="flex:1;min-width:220px"><div class="muted small" style="margin-bottom:6px">${t("Animation / anime")}</div>
          <table><thead><tr><th>${t("Hauteur")}</th><th>bpp</th></tr></thead>
          <tbody>${bandRows(data.animation_bands, "anim")}</tbody></table></div>
      </div>
      <div class="row" style="margin-top:14px"><button class="btn" id="set-bands-save">${t("Enregistrer")}</button>
      <span class="muted small">${t("Relance un scan pour recalculer.")}</span></div>
    </div>

    <div class="panel">
      <h3>${t("Profils d'encodage")}</h3>
      <div class="section-hint">${t("Du plus qualitatif au plus compressé. CRF plus bas = meilleure qualité.")}</div>
      <div class="table-wrap"><table><thead><tr><th>${t("Profil")}</th><th>${t("Niveau")}</th><th class="num">CRF x265</th><th>Preset x265</th>
      <th class="num">CRF AV1</th><th class="num">Preset AV1</th></tr></thead>
      <tbody>${profiles}</tbody></table></div>
    </div>

    <div class="panel">
      <h3>ffmpeg</h3>
      <div id="ffmpeg-info" class="muted">${t("Chargement…")}</div>
      <div class="row" style="margin-top:12px">
        <button class="btn ghost" id="ff-check">${icon("refresh")}${t("Vérifier")}</button>
        <button class="btn" id="ff-update">${t("Mettre à jour ffmpeg")}</button>
      </div>
    </div>

    ${settingsLanguagePanel()}

    <div class="panel">
      <h3>${t("Assistant de démarrage")}</h3>
      <div class="section-hint">${t("Revoir l'explication et refaire les réglages de base (mot de passe, ffmpeg, TMDB, bibliothèque).")}</div>
      <button class="btn ghost" id="set-onb">${t("Relancer l'assistant")}</button>
    </div>`;
  document.getElementById("set-onb").addEventListener("click", () => showOnboarding());

  const save = async (payload, msg) => {
    try { await api("/api/settings", { method: "PUT", body: JSON.stringify(payload) }); toast(msg); return true; }
    catch (e) { toast(e.message, true); return false; }
  };
  bindSettingsExtras(save);
  document.getElementById("set-wd-save").addEventListener("click", () =>
    save({ work_dir: document.getElementById("set-wd").value.trim() }, t("Dossier de travail enregistré")));
  document.getElementById("set-save").addEventListener("click", () => save({
    weight_overhead: +document.getElementById("set-wo").value,
    weight_gain: +document.getElementById("set-wg").value,
    gain_ref_gb: +document.getElementById("set-gr").value,
    min_overhead_ratio: +document.getElementById("set-mo").value,
    exclude_dolby_vision: document.getElementById("set-dv").checked,
    exclude_hdr10_plus: document.getElementById("set-hp").checked,
  }, t("Score enregistré")));
  document.getElementById("set-cd-save").addEventListener("click", () => {
    const kws = document.getElementById("set-kw").value.split(/[\n,]/).map(s => s.trim()).filter(Boolean);
    save({
      tmdb_api_key: document.getElementById("set-tmdb-key").value.trim(),
      tmdb_enabled: document.getElementById("set-tmdb-on").checked,
      animation_keywords: kws,
    }, t("Détection enregistrée"));
  });
  document.getElementById("set-enc-save").addEventListener("click", () => {
    const par = parseInt(document.getElementById("set-par").value, 10);
    const sw = parseInt(document.getElementById("set-scan-workers").value, 10);
    save({
      max_parallel_encodes: Number.isFinite(par) && par > 0 ? par : 1,
      scan_workers: Number.isFinite(sw) && sw > 0 ? Math.min(sw, 32) : 8,
      filename_tag: document.getElementById("set-tag").value,
      rewrite_codec_tags: document.getElementById("set-rw").checked,
      copy_to_work: document.getElementById("set-copy").checked,
      min_saving_pct: (() => { const v = parseFloat(document.getElementById("set-min-saving").value); return Number.isFinite(v) && v >= 0 ? Math.min(v, 90) : 15; })(),
    }, t("Encodage enregistré"));
  });
  document.getElementById("set-bands-save").addEventListener("click", () => save({
    reference_bands: collectBands("live"),
    animation_bands: collectBands("anim"),
  }, t("Tables enregistrées — relance un scan")));

  document.getElementById("set-trash-save").addEventListener("click", async () => {
    const d = parseFloat(document.getElementById("set-trash-days").value);
    await save({ trash_days: Number.isFinite(d) && d >= 0 ? Math.min(d, 365) : 14 }, t("Corbeille enregistrée"));
    loadTrashInfo();
  });
  document.getElementById("trash-empty").addEventListener("click", async () => {
    if (!confirm(t("Supprimer définitivement tous les originaux de la corbeille ? Ils ne pourront plus être remis en place."))) return;
    try {
      const r = await api("/api/trash/empty", { method: "POST" });
      toast(tn(r.deleted, "{n} original supprimé · {size} libérés", "{n} originaux supprimés · {size} libérés", { size: fmtBytes(r.freed_bytes) }));
      loadTrashInfo(); fetchJobs();
    } catch (e) { toast(e.message, true); }
  });
  loadTrashInfo();
  loadSecurity();

  loadFfmpegInfo();
  document.getElementById("ff-check").addEventListener("click", () => loadFfmpegInfo());
  document.getElementById("ff-update").addEventListener("click", async () => {
    const btn = document.getElementById("ff-update");
    btn.disabled = true; btn.textContent = t("Téléchargement…");
    try {
      const r = await api("/api/ffmpeg/update", { method: "POST" });
      toast(t("ffmpeg mis à jour") + (r.version ? ` (${r.version})` : ""));
      await loadFfmpegInfo();
    } catch (e) { toast(e.message, true); }
    finally { btn.disabled = false; btn.textContent = t("Mettre à jour ffmpeg"); }
  });
}

async function loadTrashInfo() {
  const el = document.getElementById("trash-info");
  if (!el) return;
  try {
    const tr = await api("/api/trash");
    el.textContent = tr.count
      ? tn(tr.count, "{n} original en corbeille · {size}", "{n} originaux en corbeille · {size}", { size: fmtBytes(tr.size_bytes) })
      : t("Corbeille vide.");
    document.getElementById("trash-empty").hidden = !tr.count;
  } catch (e) { el.textContent = e.message; }
}

async function loadSecurity() {
  const info = document.getElementById("sec-info");
  if (!info) return;
  let st;
  try { st = await api("/api/auth/status"); } catch (e) { info.textContent = e.message; return; }
  info.textContent = st.trusted
    ? (st.password_set
      ? t("Les autres appareils (téléphone…) se connectent avec un mot de passe. Ce PC n'en a pas besoin.")
      : t("Aucun mot de passe : les autres appareils ne peuvent rien faire tant qu'il n'est pas choisi."))
    : t("Tu es connecté avec le mot de passe. Le changer déconnecte les autres appareils.");
  document.getElementById("sec-cur-wrap").hidden = st.trusted || !st.password_set;
  document.getElementById("sec-save").lastChild.textContent = st.password_set ? t("Changer le mot de passe") : t("Définir le mot de passe");
  const out = document.getElementById("sec-logout");
  out.hidden = st.trusted;
  out.onclick = async () => { await api("/api/auth/logout", { method: "POST" }); location.reload(); };
  document.getElementById("sec-save").onclick = async () => {
    const cur = document.getElementById("sec-cur").value;
    const nw = document.getElementById("sec-new").value;
    if (nw.length < 6) return toast(t("6 caractères minimum"), true);
    try {
      await api("/api/auth/password", { method: "POST", body: JSON.stringify({ current: cur || null, new: nw }) });
      toast(t("Mot de passe enregistré"));
      document.getElementById("sec-cur").value = document.getElementById("sec-new").value = "";
      loadSecurity();
    } catch (e) { toast(e.message, true); }
  };
}

// ---------- login ----------
let loginShown = false;
async function showLogin() {
  if (loginShown) return;
  loginShown = true;
  let st = { password_set: true };
  try { st = await (await fetch("/api/auth/status")).json(); } catch (_) {}
  const setup = !st.password_set;
  document.body.classList.add("locked");
  const el = document.createElement("div");
  el.className = "login";
  el.innerHTML = `<form class="login-card" autocomplete="on">
      <img src="icon.svg" alt="" class="login-logo">
      <h2>VideoLibraryOptimizer</h2>
      <p class="muted">${setup
        ? t("Première connexion depuis un autre appareil : choisis le mot de passe qui protégera l'application.")
        : t("Mot de passe requis.")}</p>
      <input type="text" name="username" value="vlo" autocomplete="username" hidden>
      <input type="password" id="login-pw" autocomplete="${setup ? "new-password" : "current-password"}"
        placeholder="${setup ? t("Nouveau mot de passe (6+ caractères)") : t("Mot de passe")}" required minlength="${setup ? 6 : 1}">
      ${setup ? `<input type="password" id="login-pw2" autocomplete="new-password" placeholder="${t("Confirme")}" required>` : ""}
      <div class="login-err" id="login-err"></div>
      <button class="btn" type="submit">${setup ? t("Enregistrer") : t("Se connecter")}</button>
    </form>`;
  document.body.appendChild(el);
  const pw = el.querySelector("#login-pw");
  pw.focus();
  el.querySelector("form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const err = el.querySelector("#login-err");
    err.textContent = "";
    if (setup && pw.value !== el.querySelector("#login-pw2").value) { err.textContent = t("Les deux saisies diffèrent."); return; }
    try {
      const r = await fetch(setup ? "/api/auth/setup" : "/api/auth/login", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password: pw.value }),
      });
      if (!r.ok) {
        let d = t("Erreur"); try { d = tServer((await r.json()).detail) || d; } catch (_) {}
        err.textContent = d.charAt(0).toUpperCase() + d.slice(1);
        pw.select();
        return;
      }
      location.reload();
    } catch (e) { err.textContent = t("Serveur injoignable"); }
  });
}

async function loadFfmpegInfo() {
  const el = document.getElementById("ffmpeg-info");
  if (!el) return;
  el.textContent = t("Chargement…");
  let d;
  try { d = await api("/api/ffmpeg"); } catch (e) { el.textContent = t("Erreur : {msg}", { msg: e.message }); return; }
  const btn = document.getElementById("ff-update");
  if (btn) btn.hidden = d.update_supported === false;
  let status;
  if (!d.version) status = `<span class="chip bad">${t("ffmpeg introuvable")}</span>`;
  else if (d.update_supported === false) status = `<span class="chip good">✓ ${t("ffmpeg du système")}</span>`;
  else if (d.update_available === true) status = `<span class="chip warn">${t("Mise à jour disponible")}</span>`;
  else if (d.update_available === false) status = `<span class="chip good">✓ ${t("À jour")}</span>`;
  else status = `<span class="chip">${t("Vérification impossible (hors ligne)")}</span>`;
  const ver = d.version ? esc(d.version) : "—";
  const date = d.build_date ? ` · build ${esc(d.build_date)}` : "";
  el.innerHTML = `${status}<div style="margin-top:8px;color:var(--text)">${t("Version")} <strong>${ver}</strong>${date}</div>`
    + `<div class="muted small" style="margin-top:2px;word-break:break-all">${esc(d.path || "")}</div>`;
}

// ---------- boot ----------
(async function boot() {
  try {
    const st = await (await fetch("/api/auth/status")).json();
    if (!st.authenticated) return showLogin();
  } catch (_) {}
  try { state.profiles = (await api("/api/profiles")).profiles; } catch (_) {}
  // Defensive: order quality -> most compressed (lower CRF = higher quality).
  state.profiles.sort((a, b) => a.crf_x265 - b.crf_x265);
  if (state.profiles.length && !state.profiles.find(p => p.name === state.profile))
    state.profile = state.profiles[0].name;
  connectWS();
  await Promise.all([reloadLibrary(), fetchJobs(), loadScanRoots()]);
  loadStats();
  loadSysmon();
  await route();
  try { if ((await api("/api/settings")).onboarding_done === false) showOnboarding(); } catch (_) {}
})();
