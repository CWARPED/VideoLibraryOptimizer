"use strict";
// Simple mode, automation (time window, pause while the PC is in use,
// automatic confirmation), integrations and notifications.
// Loaded after app.js and uses its helpers (api, t, toast, state, …).

// ---------- simple mode: a goal + a time budget, the app picks the files ----------
const SIMPLE_BUDGETS = [2, 8, 24, 72];  // hours
function simpleBudgetLabel(h) {
  if (h === 8) return t("Cette nuit · 8 h");
  return h >= 48 ? t("{n} jours", { n: h / 24 }) : t("{n} h", { n: h });
}
function simpleCard() {
  return `<div class="panel simple-card">
    <div><h3>${t("Mode simple")}</h3>
      <div class="section-hint">${t("Choisis qualité ou espace et un temps : l'app prend les fichiers qui libèrent le plus de place.")}</div></div>
    <button class="btn go" data-simple>${icon("play")}${t("Mode simple")}</button>
  </div>`;
}
function simpleResultHtml(p) {
  if (!p.count) {
    let why;
    if (!p.candidates) why = t("Rien à traiter pour l'instant.");
    else if (p.queue_s >= p.budget_s) why = t("La file en cours occupe déjà tout ce temps.");
    else why = t("Aucun fichier ne tient dans ce temps : choisis plus long.");
    return `<div class="muted">${why}</div>`;
  }
  const kinds = [p.n_movies ? plural(p.n_movies, "film") : "", p.n_episodes ? plural(p.n_episodes, "épisode") : ""].filter(Boolean).join(" · ");
  const codec = p.codec === "SVTAV1" ? "AV1" : "HEVC";
  return `<div class="sm-main"><strong>${plural(p.count, "fichier")}</strong> · <span title="${t("Temps d'encodage estimé")}">${fmtEst(p.est_s, p.approx)}</span> · <span class="g">−${fmtBytes(p.gain_bytes)}</span></div>
    <div class="muted small">${kinds} · ${t("profil {profile}", { profile: esc(p.profile) })} (${codec})</div>
    ${p.queue_s > 60 ? `<div class="muted small">${t("File en cours ({time}) comptée dans le temps.", { time: fmtEst(p.queue_s, false) })}</div>` : ""}`;
}
function openSimpleMode() {
  const saved = LS.get("simple", {});
  const sm = { goal: saved.goal === "space" ? "space" : "quality", hours: saved.hours > 0 ? saved.hours : 8, plan: null, seq: 0 };
  const dlg = document.createElement("dialog");
  dlg.className = "ask simple";
  const goalBtn = (g, title, hint) => `<button type="button" data-goal="${g}"><strong>${title}</strong><small>${hint}</small></button>`;
  dlg.innerHTML = `<h3>${t("Mode simple")}</h3>
    <div class="sm-label">${t("Priorité")}</div>
    <div class="sm-choices two">
      ${goalBtn("quality", t("Qualité"), t("image quasi identique"))}
      ${goalBtn("space", t("Espace gagné"), t("fichiers plus petits"))}
    </div>
    <div class="sm-label">${t("Temps d'encodage")}</div>
    <div class="sm-choices">
      ${SIMPLE_BUDGETS.map(h => `<button type="button" data-hours="${h}">${simpleBudgetLabel(h)}</button>`).join("")}
      <label class="sm-other"><input type="number" inputmode="numeric" id="sm-hours" min="1" max="2000" step="1" aria-label="${t("Autre durée en heures")}" placeholder="${t("Autre")}"><span>h</span></label>
    </div>
    <div class="sm-result" id="sm-result" aria-live="polite"></div>
    <div class="ask-btns">
      <button class="btn good" id="sm-go" disabled>${t("Ajouter et lancer")}</button>
      <button class="btn ghost" id="sm-add" disabled>${t("Ajouter à la file")}</button>
      <button class="btn ghost" data-i="-1">${t("Annuler")}</button>
    </div>`;
  document.body.appendChild(dlg);
  const result = dlg.querySelector("#sm-result");
  const other = dlg.querySelector("#sm-hours");
  const setBusy = (on) => dlg.querySelectorAll("#sm-go, #sm-add").forEach(b => { b.disabled = on || !(sm.plan && sm.plan.count); });
  const paint = () => {
    dlg.querySelectorAll("[data-goal]").forEach(b => b.classList.toggle("on", b.dataset.goal === sm.goal));
    dlg.querySelectorAll("[data-hours]").forEach(b => b.classList.toggle("on", +b.dataset.hours === sm.hours));
    if (!SIMPLE_BUDGETS.includes(sm.hours)) other.value = sm.hours; else if (document.activeElement !== other) other.value = "";
  };
  const refresh = async () => {
    paint();
    LS.set("simple", { goal: sm.goal, hours: sm.hours });
    const seq = ++sm.seq;
    sm.plan = null; setBusy(true);
    result.innerHTML = `<div class="muted">${t("Calcul…")}</div>`;
    try {
      const p = await api("/api/plan", { method: "POST", body: JSON.stringify({ goal: sm.goal, budget_s: sm.hours * 3600, codec: state.codec }) });
      if (seq !== sm.seq) return;
      sm.plan = p;
      result.innerHTML = simpleResultHtml(p);
    } catch (e) {
      if (seq !== sm.seq) return;
      result.innerHTML = `<div class="bad-txt">${esc(e.message)}</div>`;
    }
    setBusy(false);
  };
  const submit = async (launch) => {
    const p = sm.plan;
    if (!p || !p.count) return;
    setBusy(true);
    try {
      const r = await api("/api/jobs/batch", { method: "POST", body: JSON.stringify({ codec: p.codec, profile_name: p.profile, eight_bit: state.eight_bit, file_ids: p.file_ids }) });
      const added = tn(r.count, "{n} fichier ajouté", "{n} fichiers ajoutés");
      if (launch) { await api("/api/jobs/resume-all", { method: "POST" }); toast(t("{what} · file lancée", { what: added })); }
      else toast(addedMsg(added));
      dlg.close();
      fetchJobs(); reloadLibrary();
    } catch (e) { toast(e.message, true); setBusy(false); }
  };
  let typing;
  other.addEventListener("input", () => {
    clearTimeout(typing);
    const h = Math.round(+other.value);
    if (h >= 1 && h <= 2000) typing = setTimeout(() => { sm.hours = h; refresh(); }, 400);
  });
  dlg.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) { if (e.target === dlg) dlg.close(); return; }
    if (b.dataset.goal) { sm.goal = b.dataset.goal; refresh(); }
    else if (b.dataset.hours) { sm.hours = +b.dataset.hours; other.value = ""; refresh(); }
    else if (b.id === "sm-go") submit(true);
    else if (b.id === "sm-add") submit(false);
    else if (b.dataset.i === "-1") dlg.close();
  });
  dlg.addEventListener("close", () => { sm.seq++; dlg.remove(); });
  dlg.showModal();
  refresh();
}
document.addEventListener("click", (e) => { if (e.target.closest("[data-simple]")) openSimpleMode(); });

// ---------- queue held by the automation (time window / PC in use) ----------
// state.queueAuto = { hold: "schedule" | "busy" | null, override, resume_at }.
function autoHold() { return (state.queueAuto && state.queueAuto.hold) || null; }
function autoHoldText() {
  const a = state.queueAuto || {};
  if (a.hold === "schedule") return t("Reprise à {time}", { time: a.resume_at || "?" });
  if (a.hold === "busy") return t("PC utilisé");
  return "";
}
function autoHoldTitle() {
  const a = state.queueAuto || {};
  if (a.hold === "schedule") return t("Hors de la plage horaire : les encodages reprennent à {time}.", { time: a.resume_at || "?" });
  if (a.hold === "busy") return t("Le PC est utilisé : les encodages reprennent quand il est de nouveau calme.");
  return "";
}
function runQueueNow() { return queueCmd("/api/jobs/run-now", t("File lancée maintenant")); }

// ---------- settings: language, automation, integrations, notifications ----------
const INTEGRATIONS = [
  { id: "plex", name: "Plex", url: "plex_url", key: "plex_token", keyLabel: () => t("Jeton (X-Plex-Token)"), ph: "http://nas:32400" },
  { id: "jellyfin", name: "Jellyfin / Emby", url: "jellyfin_url", key: "jellyfin_api_key", keyLabel: () => t("Clé API"), ph: "http://nas:8096" },
  { id: "sonarr", name: "Sonarr", url: "sonarr_url", key: "sonarr_api_key", keyLabel: () => t("Clé API"), ph: "http://nas:8989" },
  { id: "radarr", name: "Radarr", url: "radarr_url", key: "radarr_api_key", keyLabel: () => t("Clé API"), ph: "http://nas:7878" },
];
const NOTIFIERS = [
  { id: "ntfy", name: "ntfy", fields: [["notify_ntfy_url", () => t("Adresse du sujet"), "https://ntfy.sh/mon-sujet"]] },
  { id: "discord", name: "Discord", fields: [["notify_discord_webhook", () => t("Adresse du webhook"), "https://discord.com/api/webhooks/…"]] },
  { id: "telegram", name: "Telegram", fields: [["notify_telegram_token", () => t("Jeton du bot"), "123456:ABC…"], ["notify_telegram_chat", () => t("Identifiant du chat"), "123456789"]] },
];
function integrationError(r) {
  const texts = {
    missing: t("Remplis les champs d'abord."),
    invalid_url: t("Adresse invalide (elle commence par http:// ou https://)."),
    unreachable: t("Injoignable : vérifie l'adresse et que le service tourne."),
    unauthorized: t("Refusé : clé ou jeton incorrect."),
    not_found: t("Introuvable à cette adresse."),
    http_error: t("Le service a répondu par une erreur."),
    bad_response: t("Réponse inattendue : est-ce la bonne adresse ?"),
  };
  return (texts[r.error] || texts.bad_response) + (r.detail && r.error !== "missing" ? ` (${r.detail})` : "");
}
function onChips(list, ig) {
  const on = list.filter(x => x.fields ? x.fields.every(([k]) => ig[k]) : (ig[x.url] && ig[x.key]));
  return on.length ? on.map(x => `<span class="chip good">${x.name}</span>`).join("") : `<span class="chip">${t("aucun")}</span>`;
}
function settingsAutomationPanel(data) {
  const a = data.automation || {};
  const noTrash = !(data.trash_days > 0);
  const sens = [["low", t("faible")], ["normal", t("normale")], ["high", t("élevée")]];
  return `<div class="panel">
      <h3>${t("Automatisation")}</h3>
      <label class="check-line"><input type="checkbox" id="au-confirm" ${a.auto_confirm && !noTrash ? "checked" : ""} ${noTrash ? "disabled" : ""}> <span>${t("Valider automatiquement les encodages réussis")}</span></label>
      <div class="section-hint sub">${noTrash ? t("Indisponible sans corbeille : règle « Garder les originaux » à 1 jour ou plus.") : t("L'original part à la corbeille : il reste récupérable depuis la file.")}</div>
      <label class="check-line"><input type="checkbox" id="au-sched" ${a.schedule_enabled ? "checked" : ""}> <span>${t("Encoder seulement pendant une plage horaire")}</span></label>
      <div class="au-times sub"><label>${t("de")} <input type="time" id="au-start" value="${esc(a.schedule_start || "23:00")}"></label><label>${t("à")} <input type="time" id="au-end" value="${esc(a.schedule_end || "07:00")}"></label></div>
      <label class="check-line"><input type="checkbox" id="au-busy" ${a.pause_when_busy ? "checked" : ""}> <span>${t("Mettre en pause quand le PC est utilisé")}</span></label>
      <div class="au-times sub"><label>${t("Sensibilité")} <select id="au-sens">${sens.map(([v, l]) => `<option value="${v}" ${(a.busy_sensitivity || "normal") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label></div>
      <div class="section-hint sub">${t("Détecté quand d'autres programmes chargent le processeur ou la carte graphique (jeu, montage…). Les encodages sont figés puis reprennent seuls.")}</div>
      <button class="btn" id="au-save">${t("Enregistrer")}</button>
    </div>`;
}
function settingsIntegrationsPanels(data) {
  const ig = data.integrations || {};
  const inp = (k, label, ph, secret) => `<label class="field"><span>${label}</span><input type="${secret ? "password" : "text"}" data-ig="${k}" value="${esc(ig[k] || "")}" placeholder="${esc(ph || "")}" autocomplete="${secret ? "new-password" : "off"}" spellcheck="false"></label>`;
  const testRow = (id) => `<div class="row ig-test"><button class="btn ghost sm" data-igtest="${id}">${t("Tester")}</button><span class="small" data-igres="${id}"></span></div>`;
  return `<details class="panel fold">
      <summary><h3>${t("Plex, Jellyfin, Sonarr, Radarr")}</h3><span class="chips-line">${onChips(INTEGRATIONS, ig)}</span></summary>
      <div class="section-hint">${t("Après un remplacement, ils sont prévenus pour relire le fichier (nouvelle taille, nouveau codec). Laisse vide ce que tu n'utilises pas.")}</div>
      ${INTEGRATIONS.map(x => `<div class="ig-block"><div class="ig-name">${x.name}</div>
        <div class="fields">${inp(x.url, t("Adresse"), x.ph)}${inp(x.key, x.keyLabel(), "", true)}</div>${testRow(x.id)}</div>`).join("")}
      <button class="btn" data-igsave>${t("Enregistrer")}</button>
    </details>
    <details class="panel fold">
      <summary><h3>${t("Notifications")}</h3><span class="chips-line">${onChips(NOTIFIERS, ig)}</span></summary>
      <div class="section-hint">${t("Un message quand la file est terminée ou qu'un encodage échoue.")}</div>
      ${NOTIFIERS.map(x => `<div class="ig-block"><div class="ig-name">${x.name}</div>
        <div class="fields">${x.fields.map(([k, label, ph], i) => inp(k, label(), ph, x.id === "telegram" && i === 0)).join("")}</div>${testRow(x.id)}</div>`).join("")}
      <label class="check-line"><input type="checkbox" data-igbool="notify_on_done" ${ig.notify_on_done !== false ? "checked" : ""}> <span>${t("Fin de la file")}</span></label>
      <label class="check-line"><input type="checkbox" data-igbool="notify_on_failure" ${ig.notify_on_failure !== false ? "checked" : ""}> <span>${t("Échec d'un encodage")}</span></label>
      <button class="btn" data-igsave>${t("Enregistrer")}</button>
    </details>`;
}
function settingsLanguagePanel() {
  return `<div class="panel">
      <h3>${t("Langue")}</h3>
      <label class="field" style="max-width:220px"><select id="set-lang" aria-label="${t("Langue")}">${Object.entries(I18N_LANGS).map(([k, l]) => `<option value="${k}" ${k === I18N.lang ? "selected" : ""}>${l}</option>`).join("")}</select></label>
    </div>`;
}
// `save(payload, message)` is the settings page's own helper (PUT + toast).
function bindSettingsExtras(save) {
  const $ = (id) => document.getElementById(id);
  const igValues = () => {
    const v = {};
    app.querySelectorAll("[data-ig]").forEach(i => { v[i.dataset.ig] = i.value.trim(); });
    return v;
  };
  $("au-save").addEventListener("click", async () => {
    await save({
      auto_confirm: $("au-confirm").checked,
      schedule_enabled: $("au-sched").checked,
      schedule_start: $("au-start").value || "23:00",
      schedule_end: $("au-end").value || "07:00",
      pause_when_busy: $("au-busy").checked,
      busy_sensitivity: $("au-sens").value,
    }, t("Automatisation enregistrée"));
    fetchJobs();
  });
  app.querySelectorAll("[data-igsave]").forEach(b => b.addEventListener("click", async () => {
    const bools = {};
    app.querySelectorAll("[data-igbool]").forEach(c => { bools[c.dataset.igbool] = c.checked; });
    await save({ ...igValues(), ...bools }, t("Enregistré"));
    // Refresh the "on" chips without folding the panel the user is in.
    const ig = igValues();
    const [a, b2] = app.querySelectorAll("details.fold > summary .chips-line");
    if (a) a.innerHTML = onChips(INTEGRATIONS, ig);
    if (b2) b2.innerHTML = onChips(NOTIFIERS, ig);
  }));
  app.querySelectorAll("[data-igtest]").forEach(b => b.addEventListener("click", async () => {
    const id = b.dataset.igtest;
    const out = app.querySelector(`[data-igres="${id}"]`);
    b.disabled = true; out.className = "small muted"; out.textContent = t("Test…");
    try {
      const r = await api("/api/integrations/test", { method: "POST", body: JSON.stringify({ target: id, values: igValues() }) });
      out.className = "small " + (r.ok ? "good-txt" : "bad-txt");
      if (r.ok) out.textContent = r.detail ? t("Connecté à {name}", { name: r.detail }) : t("Message envoyé");
      else out.textContent = integrationError(r);
    } catch (e) { out.className = "small bad-txt"; out.textContent = e.message; }
    b.disabled = false;
  }));
  $("set-lang").addEventListener("change", (e) => setLang(e.target.value));
}
