"use strict";
// Library overview: where the volume is and what can be recovered.
// Loaded after app.js and uses its helpers (api, t, state, loadMapData, …);
// drawn with d3 (vendor/d3.v7.min.js). Shares the map's data (/api/files).

const VOL_SLATE = "#2f384b", VOL_GOOD = "#34d399";
const VOL_FULL = 0.6;         // share recoverable drawn in full green
const VOL_RINGS = 3;          // levels shown around the centre (2 on a small disc)
const VOL_ROWS = 40;          // rows listed before "show the rest"
const VOL_STATES = [
  { key: "efficient", label: t("Déjà efficaces"), color: "#3a4459" },
  { key: "reencoded", label: t("Réencodés"), color: "#3d6ef2" },
  { key: "excluded", label: t("Exclus"), color: "#232a37" },
  { key: "kept", label: t("À réencoder : taille après"), color: "#6b9bff" },
  { key: "gain", label: t("Gain estimé"), color: VOL_GOOD },
];
const vol = { root: null, focus: null, sort: "size", all: false, obs: null };

function volBytes(b) {
  const u = b >= 1e12 ? [1e12, t("To")] : b >= 1e9 ? [1e9, t("Go")] : [1e6, t("Mo")];
  const v = b / u[0];
  return v.toLocaleString(I18N.locale, { maximumFractionDigits: v >= 100 ? 0 : v >= 10 ? 1 : 2 }) + " " + u[1];
}
function volPct(part, whole) { return whole > 0 ? Math.round(part / whole * 100) : 0; }
function volGainOf(f) { return f.category === "candidate" ? (f.est_gain_bytes || 0) : 0; }
function volResLabel(f) {
  // A cropped 1920×800 film is still "1080p": judge on both sides.
  const h = Math.max(f.height || 0, Math.round((f.width || 0) * 9 / 16));
  if (!h) return t("Inconnue");
  return h > 1300 ? "4K" : h > 800 ? "1080p" : h > 576 ? "720p" : "SD";
}

// --- data ------------------------------------------------------------------
function volNode(name, extra) { return Object.assign({ name, size: 0, gain: 0, n: 0, kids: new Map(), files: [] }, extra); }
function volChild(node, key, name, extra) {
  let c = node.kids.get(key);
  if (!c) { c = volNode(name, extra); node.kids.set(key, c); }
  return c;
}
function volBuild(files) {
  const root = volNode(t("Bibliothèque"));
  const films = volChild(root, "films", t("Films")), series = volChild(root, "series", t("Séries"));
  for (const f of files) {
    if (!f.size_bytes) continue;
    const path = [root];
    if (f.kind === "EPISODE" && f.series_title) {
      // Keyed by slug (two spellings of a title are one series); a backend not
      // restarted yet sends no slug: fall back to the title.
      const s = volChild(series, f.series_slug || f.series_title, f.series_title, { slug: f.series_slug });
      path.push(series, s, volChild(s, f.season ?? -1, f.season == null ? t("Sans saison")
        : f.season === 0 ? t("Spéciaux") : t("Saison {n}", { n: f.season }), { order: f.season ?? 999 }));
    } else {
      const dec = f.year ? Math.floor(f.year / 10) * 10 : 0;
      const d = volChild(films, dec, dec ? `${dec}–${dec + 9}` : t("Sans date"), dec ? { short: dec + "s" } : null);
      path.push(films, d, volChild(d, f.id, f.title ? (f.year ? `${f.title} (${f.year})` : f.title) : f.filename));
    }
    const g = volGainOf(f);
    for (const n of path) { n.size += f.size_bytes; n.gain += g; n.n += 1; n.files.push(f); }
  }
  for (const k of [...root.kids.keys()]) if (!root.kids.get(k).size) root.kids.delete(k);
  return root;
}
function volTotals(files) {
  const by = { candidate: 0, efficient: 0, excluded: 0, reencoded: 0 };
  let size = 0, gain = 0, dur = 0, nCand = 0;
  for (const f of files) {
    size += f.size_bytes || 0; dur += f.duration_s || 0;
    by[f.category] = (by[f.category] || 0) + (f.size_bytes || 0);
    if (f.category === "candidate") { nCand += 1; gain += f.est_gain_bytes || 0; }
  }
  return { size, gain, dur, nCand, n: files.length, by,
    parts: { efficient: by.efficient, reencoded: by.reencoded, excluded: by.excluded, kept: by.candidate - gain, gain } };
}
function volGroups(files, keyOf, order) {
  const m = new Map();
  for (const f of files) {
    const k = keyOf(f);
    const g = m.get(k) || { name: k, size: 0, gain: 0, n: 0 };
    g.size += f.size_bytes || 0; g.gain += volGainOf(f); g.n += 1;
    m.set(k, g);
  }
  const out = [...m.values()].filter(g => g.size > 0);
  return order ? out.sort((a, b) => order.indexOf(a.name) - order.indexOf(b.name)) : out.sort((a, b) => b.size - a.size);
}

// --- shared bar row --------------------------------------------------------
// One bar per item on a common scale: grey = what stays, green = what a
// re-encode would free. Length compares volumes, the green part the gains.
function volRow(g, max, attrs, cls) {
  const w = max > 0 ? g.size / max * 100 : 0, gw = g.size > 0 ? g.gain / g.size * 100 : 0;
  return `<div class="vol-row${attrs ? " link" : ""} ${cls || ""}" ${attrs || ""}>
    <div class="vol-row-top"><span class="vol-name" title="${esc(g.name)}">${esc(g.name)}</span>
      <span class="vol-val">${volBytes(g.size)}${g.gain > 0 ? ` <b>−${volBytes(g.gain)}</b>` : ""}</span></div>
    <div class="vol-track"><div class="vol-fill" style="width:${w.toFixed(2)}%"><i style="width:${gw.toFixed(2)}%"></i></div></div>
  </div>`;
}
function volMini(title, groups) {
  const max = Math.max(...groups.map(g => g.size), 0);
  const where = vol.focus && vol.focus.parent ? ` <span class="muted">${esc(vol.focus.data.name)}</span>` : "";
  return `<div class="panel vol-mini"><h3>${title}${where}</h3>${groups.map(g => volRow(g, max)).join("")}</div>`;
}

// --- view ------------------------------------------------------------------
function mapModeSeg() {
  const on = state.mapMode === "tree" ? "tree" : "overview";
  return `<div class="seg small-seg" id="map-mode">
    <button data-mode="overview" class="${on === "overview" ? "on" : ""}">${icon("chart")}${t("Synthèse")}</button>
    <button data-mode="tree" class="${on === "tree" ? "on" : ""}">${icon("map")}${t("Carte")}</button></div>`;
}
function mapBindModeSeg() {
  document.querySelectorAll("#map-mode button").forEach(b => b.addEventListener("click", () => {
    if (b.classList.contains("on")) return;
    state.mapMode = b.dataset.mode; LS.set("mapMode", state.mapMode);
    renderMap();
  }));
}

function renderVolume() {
  if (vol.obs) { vol.obs.disconnect(); vol.obs = null; }
  app.innerHTML = `
    <div class="page-head">
      <h2>${t("Carte")}</h2>
      <div class="actions">${mapModeSeg()}<button class="btn ghost sm" id="map-reload" aria-label="${t("Recharger")}">${icon("refresh")}<span class="vol-lbl">${t("Recharger")}</span></button></div>
    </div>
    <div id="vol-body"><div class="panel muted">${t("Chargement…")}</div></div>`;
  mapBindModeSeg();
  document.getElementById("map-reload").addEventListener("click", () => { state.mapLoaded = false; renderVolume(); });
  const ready = () => { if (state.view === "map" && state.mapMode !== "tree") volRenderBody(); };
  if (state.mapLoaded) ready();
  else loadMapData().then(ready).catch(e => toast(e.message, true));
}

function volRenderBody() {
  const files = state.mapFiles, body = document.getElementById("vol-body");
  if (!files.length) {
    body.innerHTML = `<div class="panel muted">${t("Aucun fichier : lance un scan pour voir la bibliothèque.")}</div>`;
    return;
  }
  const T = volTotals(files);
  const gph = b => T.dur > 0 ? (b / 1e9 / (T.dur / 3600)).toLocaleString(I18N.locale, { maximumFractionDigits: 2 }) : "—";
  const kpi = (label, value, sub, cls) => `<div class="panel vol-kpi ${cls || ""}"><span>${label}</span><strong>${value}</strong><em>${sub}</em></div>`;
  const hero = VOL_STATES.filter(s => T.parts[s.key] > 0);
  body.innerHTML = `
    <div class="vol-kpis">
      ${kpi(t("Volume total"), volBytes(T.size), tn(T.n, "{n} fichier", "{n} fichiers"))}
      ${kpi(t("Récupérable"), "−" + volBytes(T.gain), t("{pct} % du volume", { pct: volPct(T.gain, T.size) }), "good")}
      ${kpi(t("À réencoder"), volBytes(T.by.candidate), tn(T.nCand, "{n} fichier", "{n} fichiers"))}
      ${kpi(t("Poids par heure de vidéo"), t("{n} Go/h", { n: gph(T.size) }), t("{n} Go/h après réencodage", { n: gph(T.size - T.gain) }))}
    </div>
    <div class="panel vol-hero">
      <h3>${t("{now} aujourd'hui, {after} après réencodage", { now: volBytes(T.size), after: volBytes(T.size - T.gain) })}</h3>
      <div class="vol-stack">${hero.map(s => `<i style="flex:${T.parts[s.key]} 0 0;background:${s.color}" title="${esc(s.label)} : ${volBytes(T.parts[s.key])}"></i>`).join("")}</div>
      <div class="vol-note">${state.mapGainSamples
        ? tn(state.mapGainSamples, "Gain calibré sur {n} encodage terminé.", "Gain calibré sur {n} encodages terminés.")
        : t("Gain théorique : il sera calibré sur tes premiers encodages.")}</div>
      <div class="vol-legend">${hero.map(s => `<span><i style="background:${s.color}"></i>${s.label} <b>${volBytes(T.parts[s.key])}</b></span>`).join("")}</div>
    </div>
    <div class="vol-grid">
      <div class="panel vol-sun"><div class="map-crumb" id="vol-crumb"></div>
        <div class="vol-sun-wrap" id="vol-sun-wrap"><svg id="vol-svg"></svg><div class="vol-center" id="vol-center"></div></div>
        <div class="vol-scale"><span>${t("Part récupérable")}</span><span>0 %</span><i></i><span>${t("{pct} % et plus", { pct: VOL_FULL * 100 })}</span></div>
      </div>
      <div class="panel vol-list" id="vol-list"></div>
    </div>
    <div class="vol-minis" id="vol-minis"></div>`;
  vol.root = d3.hierarchy(volBuild(files), d => d.kids.size ? [...d.kids.values()] : null)
    .sort((a, b) => b.data.size - a.data.size);
  vol.root.sum(d => d.kids.size ? 0 : d.size);
  d3.partition().size([2 * Math.PI, vol.root.height + 1])(vol.root);
  vol.root.each(d => { d.current = { x0: d.x0, x1: d.x1, y0: d.y0, y1: d.y1 }; });
  vol.focus = volFind(vol.focusPath) || vol.root;
  volDrawSun();
  volZoom(vol.focus, false);
  const wrap = document.getElementById("vol-sun-wrap");
  let lastW = wrap.clientWidth;
  vol.obs = new ResizeObserver(() => {
    if (Math.abs(wrap.clientWidth - lastW) < 4) return;
    lastW = wrap.clientWidth; volDrawSun(); volZoom(vol.focus, false);
  });
  vol.obs.observe(wrap);
}

function volPath(d) { return d.ancestors().reverse().slice(1).map(a => a.data.name); }
function volFind(path) {
  let d = vol.root;
  for (const name of path || []) {
    d = (d.children || []).find(c => c.data.name === name);
    if (!d) return null;
  }
  return d;
}

// --- sunburst --------------------------------------------------------------
const volColor = d => d3.interpolateRgb(VOL_SLATE, VOL_GOOD)(Math.min(1, (d.data.size ? d.data.gain / d.data.size : 0) / VOL_FULL));
const volVisible = c => c.y1 <= vol.rings + 1 && c.y0 >= 1 && c.x1 > c.x0;
// A label needs its own height along the arc, measured at the ring's middle.
const volLabelOk = c => volVisible(c) && (c.x1 - c.x0) * (c.y0 + c.y1) / 2 * (vol.rT || vol.r) > 13;

function volDrawSun() {
  const wrap = document.getElementById("vol-sun-wrap");
  const size = Math.max(260, Math.min(wrap.clientWidth, 560));
  vol.size = size; vol.rings = size < 420 ? VOL_RINGS - 1 : VOL_RINGS;
  vol.r = volRadius(vol.focus);
  vol.arc = d3.arc().startAngle(d => d.x0).endAngle(d => d.x1)
    .padAngle(d => d.x1 - d.x0 > 0.02 ? 0.004 : 0).padRadius(() => vol.r * 1.5)   // hairline arcs stay joined
    .innerRadius(d => d.y0 * vol.r).outerRadius(d => Math.max(d.y0 * vol.r, d.y1 * vol.r - 1));
  const svg = d3.select("#vol-svg").attr("viewBox", [-size / 2, -size / 2, size, size])
    .attr("width", size).attr("height", size);
  svg.selectAll("*").remove();
  const nodes = vol.root.descendants().slice(1);
  vol.paths = svg.append("g").selectAll("path").data(nodes).join("path")
    .attr("fill", volColor)
    .attr("stroke", volColor)
    .attr("d", d => vol.arc(d.current))
    .on("click", (ev, d) => volZoom(d.children ? d : d.parent, true))
    .on("mouseenter", (ev, d) => volCenter(d))
    .on("mouseleave", () => volCenter(vol.focus));
  vol.labels = svg.append("g").attr("pointer-events", "none").attr("text-anchor", "middle")
    .selectAll("text").data(nodes.filter(d => d.depth <= 3 || d.value / vol.root.value > 0.002)).join("text")
    .attr("dy", "0.35em");
  svg.append("circle").attr("r", vol.r).attr("fill", "transparent").attr("class", "vol-hole")
    .on("click", () => { if (vol.focus.parent) volZoom(vol.focus.parent, true); });
}

// Ring width: the levels really present under the centre share the disc (a
// series only has its seasons: one wide ring instead of a small one).
function volRadius(p) { return vol.size / 2 / (Math.max(1, Math.min(vol.rings, p.height)) + 1); }

function volLabelPos(c) {
  const a = (c.x0 + c.x1) / 2 * 180 / Math.PI, y = (c.y0 + c.y1) / 2 * vol.r;
  return `rotate(${a - 90}) translate(${y},0) rotate(${a < 180 ? 0 : 180})`;
}

function volZoom(p, animate) {
  vol.focus = p; vol.focusPath = volPath(p); vol.all = false;
  const span = p.x1 - p.x0;
  vol.root.each(d => {
    d.target = {
      x0: Math.max(0, Math.min(1, (d.x0 - p.x0) / span)) * 2 * Math.PI,
      x1: Math.max(0, Math.min(1, (d.x1 - p.x0) / span)) * 2 * Math.PI,
      y0: Math.max(0, d.y0 - p.depth), y1: Math.max(0, d.y1 - p.depth),
    };
  });
  const show = d => volVisible(d.target), clickable = d => show(d);
  const r0 = vol.r, r1 = vol.rT = volRadius(p), hole = d3.select("#vol-svg .vol-hole");
  document.getElementById("vol-center").style.width = (r1 * 2 - 14) + "px";
  const maxChars = Math.max(5, Math.floor(r1 / 6.3));   // a label stays inside its ring
  vol.labels.text(d => { const n = d.data.short || d.data.name; return n.length > maxChars ? n.slice(0, maxChars - 1) + "…" : n; });
  // Arcs thinner than 2 px would fade out (anti-aliasing): a stroke of their
  // own colour keeps a ring of 1400 films solid; wider arcs keep their gap.
  vol.paths.attr("stroke-width", d => (d.target.x1 - d.target.x0) * d.target.y0 * r1 < 2 ? 0.8 : 0);
  if (animate && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    const tr = d3.select("#vol-svg").transition().duration(600)
      .tween("ring", () => { const i = d3.interpolateNumber(r0, r1); return k => { vol.r = i(k); hole.attr("r", vol.r); }; });
    vol.paths.transition(tr)
      .tween("data", d => { const i = d3.interpolate(d.current, d.target); return k => { d.current = i(k); }; })
      .filter(function (d) { return +this.getAttribute("fill-opacity") || show(d); })
      .attr("fill-opacity", d => show(d) ? 1 : 0).attr("stroke-opacity", d => show(d) ? 1 : 0)
      .attr("pointer-events", d => clickable(d) ? "auto" : "none")
      .attrTween("d", d => () => vol.arc(d.current));
    vol.labels.filter(function (d) { return +this.getAttribute("opacity") || volLabelOk(d.target); })
      .transition(tr).attr("opacity", d => +volLabelOk(d.target))
      .attrTween("transform", d => () => volLabelPos(d.current));
  } else {
    vol.r = r1; hole.attr("r", r1);
    vol.root.each(d => { d.current = d.target; });
    vol.paths.attr("d", d => vol.arc(d.current)).attr("fill-opacity", d => show(d) ? 1 : 0)
      .attr("stroke-opacity", d => show(d) ? 1 : 0)
      .attr("pointer-events", d => clickable(d) ? "auto" : "none");
    vol.labels.attr("opacity", d => +volLabelOk(d.current)).attr("transform", d => volLabelPos(d.current));
  }
  hole.style("cursor", p.parent ? "pointer" : "default");
  volCenter(p); volCrumb(); volList(); volMinis();
}

function volCenter(d) {
  const x = d.data, el = document.getElementById("vol-center");
  if (!el) return;
  const small = (vol.rT || vol.r) < 60;     // phone, at the root: the essentials only
  el.classList.toggle("small", small);
  el.innerHTML = `<span class="vc-name">${esc(x.name)}</span><strong>${volBytes(x.size)}</strong>
    ${x.gain > 0 ? `<b>−${volBytes(x.gain)}${small ? "" : ` · ${volPct(x.gain, x.size)} %`}</b>` : `<em>${t("rien à gagner")}</em>`}
    ${small ? "" : `<em>${tn(x.n, "{n} fichier", "{n} fichiers")}${d === vol.focus && d.parent ? " · " + t("retour") + " ↑" : ""}</em>`}`;
}
function volCrumb() {
  const chain = vol.focus.ancestors().reverse();
  document.getElementById("vol-crumb").innerHTML = chain.map((d, i) =>
    i === chain.length - 1 ? `<strong>${esc(d.data.name)}</strong>` : `<a href="#" data-i="${i}">${esc(d.data.name)}</a>`).join(" › ");
  document.querySelectorAll("#vol-crumb a").forEach(a => a.addEventListener("click", ev => {
    ev.preventDefault(); volZoom(chain[+a.dataset.i], true);
  }));
}

// Breakdowns of what the centre holds (they follow the zoom).
function volMinis() {
  const files = vol.focus.data.files;
  document.getElementById("vol-minis").innerHTML = `
      ${volMini(t("Par résolution"), volGroups(files, volResLabel, ["4K", "1080p", "720p", "SD", t("Inconnue")]))}
      ${volMini(t("Par codec"), volGroups(files, f => _CODEC_LABELS[String(f.vcodec || "").toLowerCase()] || (f.vcodec ? f.vcodec.toUpperCase() : t("Inconnu"))))}
      ${volMini(t("Par contenu"), volGroups(files, f => f.kind === "EPISODE"
        ? (f.content_type === "animation" ? t("Séries d'animation") : t("Séries"))
        : (f.content_type === "animation" ? t("Films d'animation") : t("Films"))))}`;
}

// --- ranked list of what the centre holds ------------------------------------
function volList() {
  const el = document.getElementById("vol-list"), f = vol.focus;
  const kids = (f.children || []).slice();
  const seasons = kids.length && kids[0].data.order != null;
  if (vol.sort === "gain") kids.sort((a, b) => b.data.gain - a.data.gain);
  else if (seasons) kids.sort((a, b) => a.data.order - b.data.order);
  const max = Math.max(...kids.map(k => k.data.size), 0);
  const shown = vol.all ? kids : kids.slice(0, VOL_ROWS), rest = kids.slice(shown.length);
  // Few entries (Films / Séries): each one also lists its biggest items.
  const outline = kids.length <= 3, targets = [];
  const top = k => (k.children || []).slice().sort((a, b) => vol.sort === "gain" ? b.data.gain - a.data.gain : b.data.size - a.data.size).slice(0, 6);
  // The indented rows have their own scale (the biggest of them): on the
  // parents' scale they would all be a few pixels long.
  const subMax = outline ? Math.max(...kids.flatMap(k => top(k).map(g => g.data.size)), 0) : 0;
  const rowOf = (k, cls) => {
    const m = cls ? subMax : max;
    if (!k.children) return volRow(k.data, m, "", cls);
    targets.push(k);
    return volRow(k.data, m, `data-k="${targets.length - 1}" role="button" tabindex="0"`, cls);
  };
  el.innerHTML = `
    <div class="vol-list-head"><h3>${esc(f.data.name)} <span class="muted">${kids.length}</span></h3>
      <div class="seg small-seg" id="vol-sort">
        <button data-sort="size" class="${vol.sort === "size" ? "on" : ""}">${seasons ? t("Ordre") : t("Volume")}</button>
        <button data-sort="gain" class="${vol.sort === "gain" ? "on" : ""}">${t("Gain")}</button></div></div>
    ${f.data.slug ? `<a class="vol-open" href="#/series/${encodeURIComponent(f.data.slug)}">${t("Ouvrir la série")} →</a>` : ""}
    <div class="vol-rows">${shown.map(k => rowOf(k) + (outline ? top(k).map(g => rowOf(g, "sub")).join("") : "")).join("")}
    ${rest.length ? `<button class="btn ghost sm block" id="vol-more">${t("Afficher les {n} autres ({size})", { n: rest.length, size: volBytes(d3.sum(rest, k => k.data.size)) })}</button>` : ""}</div>`;
  el.querySelectorAll(".vol-row.link").forEach(r => {
    const go = () => volZoom(targets[+r.dataset.k], true);
    r.addEventListener("click", go);
    r.addEventListener("keydown", ev => { if (ev.key === "Enter") go(); });
  });
  el.querySelectorAll("#vol-sort button").forEach(b => b.addEventListener("click", () => { vol.sort = b.dataset.sort; volList(); }));
  const more = document.getElementById("vol-more");
  if (more) more.addEventListener("click", () => { vol.all = true; volList(); });
}
