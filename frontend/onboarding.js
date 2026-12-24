// First-run assistant: what VLO does, password, ffmpeg, TMDB key, first scan.
// Shown once (setting `onboarding_done`); "Réglages" can replay it.
// Uses app.js helpers (api, esc, icon, toast, navigate, state).
"use strict";

const ONB_STEPS = ["welcome", "password", "ffmpeg", "tmdb", "library"];
const onb = { step: 0, auth: null, ff: null, settings: null, libKind: "nas" };

async function showOnboarding() {
  if (document.getElementById("onb")) return;
  const el = document.createElement("div");
  el.id = "onb";
  el.className = "onb";
  el.setAttribute("role", "dialog");
  el.setAttribute("aria-modal", "true");
  document.body.appendChild(el);
  document.body.classList.add("onb-open");
  onb.step = 0;
  try { onb.auth = await (await fetch("/api/auth/status")).json(); } catch (_) { onb.auth = {}; }
  try { onb.settings = await api("/api/settings"); } catch (_) { onb.settings = {}; }
  onb.libKind = onb.settings?.encoding?.copy_to_work === false ? "local" : "nas";
  onb.ff = null;
  loadOnbFfmpeg();  // slow (version check): fetched in the background
  renderOnb();
}

async function loadOnbFfmpeg() {
  onb.ff = null;
  try { onb.ff = await api("/api/ffmpeg"); } catch (e) { onb.ff = { error: e.message }; }
  if (ONB_STEPS[onb.step] === "ffmpeg") renderOnb();
}

async function closeOnboarding(goTo) {
  try { await api("/api/settings", { method: "PUT", body: JSON.stringify({ onboarding_done: true }) }); } catch (_) {}
  document.getElementById("onb")?.remove();
  document.body.classList.remove("onb-open");
  if (goTo) navigate(goTo);
}

function onbNav({ next = t("Continuer"), nextId = "onb-next", disabled = false, back = true } = {}) {
  return `<div class="onb-nav">
    ${back && onb.step > 0 ? `<button class="btn ghost" id="onb-back">${icon("back")}${t("Retour")}</button>` : "<span></span>"}
    <button class="btn" id="${nextId}" ${disabled ? "disabled" : ""}>${next}</button>
  </div>`;
}

function renderOnb() {
  const el = document.getElementById("onb");
  if (!el) return;
  const step = ONB_STEPS[onb.step];
  const dots = ONB_STEPS.map((_, i) => `<span class="${i === onb.step ? "on" : i < onb.step ? "done" : ""}"></span>`).join("");
  el.innerHTML = `<div class="onb-card">
      <div class="onb-top"><div class="onb-dots" aria-label="${t("Étape {n} sur {total}", { n: onb.step + 1, total: ONB_STEPS.length })}">${dots}</div>
        <button class="onb-skip" id="onb-skip">${t("Passer l'assistant")}</button></div>
      <div class="onb-body">${ONB_RENDER[step]()}</div>
    </div>`;
  el.querySelector("#onb-skip").addEventListener("click", () => closeOnboarding());
  el.querySelector("#onb-back")?.addEventListener("click", () => { onb.step--; renderOnb(); });
  el.querySelector("#onb-next")?.addEventListener("click", () => { onb.step++; renderOnb(); });
  ONB_BIND[step]?.(el);
  el.querySelector(".onb-card").scrollTop = 0;
  el.querySelector("input:not([type=radio])")?.focus({ preventScroll: true });
}

const ONB_RENDER = {
  welcome: () => `
    <img src="icon.svg" alt="" class="onb-logo">
    <h2>${t("Bienvenue dans VideoLibraryOptimizer")}</h2>
    <p>${t("VLO fait de la place dans ta bibliothèque de films et séries en réencodant les fichiers trop lourds, sans perte visible.")}</p>
    <ol class="onb-how">
      <li>${t("<strong>Analyse</strong> — VLO lit tes dossiers et repère les fichiers trop lourds pour leur qualité. Rien n'est modifié.")}</li>
      <li>${t("<strong>Encodage</strong> — tu choisis quoi réencoder (HEVC ou AV1) et tu lances la file.")}</li>
      <li>${t("<strong>Vérification</strong> — chaque résultat est contrôlé (durée, pistes, image) et tu peux le regarder dans l'aperçu.")}</li>
      <li>${t("<strong>Remplacement</strong> — seulement quand tu valides. L'original reste 14 jours dans une corbeille.")}</li>
    </ol>
    <p class="muted">${t("Quatre réglages rapides et c'est parti.")}</p>
    ${onbNav({ next: t("Commencer") })}`,

  password: () => {
    if (onb.auth?.password_set) return `
      <h2>${icon("lock")} ${t("Accès depuis tes autres appareils")}</h2>
      <p class="onb-ok">${t("✓ Un mot de passe protège déjà l'accès.")}</p>
      <p class="muted">${t("Tu peux le changer dans Réglages.")}</p>
      ${onbNav()}`;
    return `
      <h2>${icon("lock")} ${t("Accès depuis tes autres appareils")}</h2>
      <p>${t("Choisis un mot de passe : il sera demandé sur ton téléphone ou un autre PC. Sur ce PC, VLO s'ouvre sans mot de passe.")}</p>
      <form id="onb-pw-form" autocomplete="on">
        <input type="text" name="username" value="vlo" autocomplete="username" hidden>
        <input type="password" id="onb-pw" autocomplete="new-password" placeholder="${t("Mot de passe (6 caractères ou plus)")}" minlength="6">
        <input type="password" id="onb-pw2" autocomplete="new-password" placeholder="${t("Confirme")}">
        <div class="onb-err" id="onb-err"></div>
      </form>
      <div class="onb-nav">
        <button class="btn ghost" id="onb-back">${icon("back")}${t("Retour")}</button>
        <button class="btn" id="onb-pw-save">${t("Enregistrer")}</button>
      </div>
      <button class="onb-later" id="onb-next">${t("Plus tard (accès depuis ce PC seulement)")}</button>`;
  },

  ffmpeg: () => {
    const f = onb.ff;
    let body;
    if (!f) body = `<p class="muted"><span class="spin"></span> ${t("Recherche de ffmpeg…")}</p>`;
    else if (f.found && f.encoders_ok) body = `<p class="onb-ok">${t("✓ ffmpeg {version} est prêt (HEVC et AV1).", { version: esc(f.version || "") })}</p>`;
    else if (f.found) body = `
      <p class="onb-warn">${t("ffmpeg {version} est installé mais il lui manque l'encodeur HEVC (libx265) ou AV1 (libsvtav1).", { version: esc(f.version || "") })}</p>
      ${f.update_supported ? `<button class="btn" id="onb-ff-dl">${t("Télécharger un ffmpeg complet (~80 Mo)")}</button>`
        : `<p>${t("Installe la version complète :")}</p><pre class="onb-cmd">${esc(f.install_hint || "")}</pre>`}`;
    else body = f.update_supported ? `
      <p>${t("ffmpeg n'est pas encore là. VLO peut le télécharger pour toi (une seule fois).")}</p>
      <button class="btn" id="onb-ff-dl">${icon("download")}${t("Télécharger ffmpeg (~80 Mo)")}</button>` : `
      <p class="onb-warn">${t("ffmpeg est introuvable.")}</p>
      <p>${t("Installe-le dans un terminal :")}</p><pre class="onb-cmd">${esc(f.install_hint || "")}</pre>
      <p class="muted small">${t("Puis clique sur « Revérifier ».")}</p>`;
    const ok = f && f.found && f.encoders_ok;
    return `
      <h2>${icon("settings")} ${t("ffmpeg, le moteur d'encodage")}</h2>
      <p class="muted">${t("VLO s'appuie sur ffmpeg pour analyser et réencoder les vidéos.")}</p>
      ${body}
      <div class="onb-err" id="onb-err"></div>
      ${f && !ok ? `<button class="btn ghost sm" id="onb-ff-recheck">${icon("refresh")}${t("Revérifier")}</button>` : ""}
      ${onbNav({ next: ok || !f ? t("Continuer") : t("Continuer sans ffmpeg"), disabled: !f })}`;
  },

  tmdb: () => {
    const key = onb.settings?.content_detection?.tmdb_api_key || "";
    return `
      <h2>${icon("film")} ${t("Reconnaître les dessins animés")} <span class="chip">${t("facultatif")}</span></h2>
      <p>${t("Les dessins animés et les animes se compressent beaucoup mieux que les films classiques : VLO adapte ses calculs s'il les reconnaît. Pour ça il interroge <strong>TMDB</strong>, une base de films gratuite. Sans clé, il devine d'après les noms de fichiers.")}</p>
      <ol class="onb-how">
        <li>${t("Crée un compte gratuit sur {link}.", { link: `<a href="https://www.themoviedb.org/signup" target="_blank" rel="noopener">themoviedb.org</a>` })}</li>
        <li>${t("Ouvre {a}Paramètres → API{enda} et demande une clé (type « Developer », usage personnel).", { a: `<a href="https://www.themoviedb.org/settings/api" target="_blank" rel="noopener">`, enda: "</a>" })}</li>
        <li>${t("Copie la <strong>Clé d'API</strong> (32 caractères, pas le long « jeton d'accès ») et colle-la ici :")}</li>
      </ol>
      <div class="onb-row">
        <input type="text" id="onb-tmdb" value="${esc(key)}" placeholder="${t("Clé d'API TMDB")}" autocomplete="off" spellcheck="false">
        <button class="btn" id="onb-tmdb-test">${t("Vérifier")}</button>
      </div>
      <div class="onb-err" id="onb-err"></div>
      ${onbNav({ next: key ? t("Continuer") : t("Passer") })}`;
  },

  library: () => {
    const win = onb.ff?.platform === "windows";
    const ph = t("{a}  ou  {b}", win ? { a: "D:\\Films", b: "\\\\NAS\\video\\Films" } : { a: "/mnt/nas/Films", b: t("/home/moi/Vidéos") });
    const recent = (state.scanRoots || []).map(r => r.display_path);
    return `
      <h2>${icon("scan")} ${t("Ta bibliothèque")}</h2>
      <p>${t("Où sont tes vidéos ?")}</p>
      <div class="onb-choice">
        <label><input type="radio" name="onb-kind" value="nas" ${onb.libKind === "nas" ? "checked" : ""}>
          <span><strong>${t("Sur un NAS ou un partage réseau")}</strong><small>${t("VLO copie chaque fichier sur ce PC avant de l'encoder : plus rapide et plus sûr qu'à travers le réseau.")}</small></span></label>
        <label><input type="radio" name="onb-kind" value="local" ${onb.libKind === "local" ? "checked" : ""}>
          <span><strong>${t("Sur un disque de ce PC")}</strong><small>${t("Pas de copie : l'encodage lit directement l'original.")}</small></span></label>
      </div>
      <label class="onb-label" for="onb-path">${t("Dossier qui contient tes films ou tes séries (sous-dossiers inclus)")}</label>
      <input type="text" id="onb-path" placeholder="${esc(ph)}" value="${esc(recent[0] || "")}" autocomplete="off" spellcheck="false">
      <div class="onb-err" id="onb-err"></div>
      <p class="muted small">${t("L'analyse lit chaque fichier sans le modifier : compte quelques minutes pour un millier de fichiers sur un NAS. Ensuite, les onglets Films et Séries listent ce qui vaut le coup, triés par place gagnée. Tu pourras ajouter d'autres dossiers depuis Scan.")}</p>
      <div class="onb-nav">
        <button class="btn ghost" id="onb-back">${icon("back")}${t("Retour")}</button>
        <button class="btn good" id="onb-scan">${icon("scan")}${t("Lancer l'analyse")}</button>
      </div>
      <button class="onb-later" id="onb-finish">${t("Terminer sans analyser")}</button>`;
  },
};

function onbErr(el, msg) { const e = el.querySelector("#onb-err"); if (e) e.textContent = msg || ""; }

const ONB_BIND = {
  password: (el) => {
    const save = async () => {
      const pw = el.querySelector("#onb-pw").value, pw2 = el.querySelector("#onb-pw2").value;
      if (pw.length < 6) return onbErr(el, t("6 caractères minimum."));
      if (pw !== pw2) return onbErr(el, t("Les deux saisies diffèrent."));
      try {
        await api("/api/auth/password", { method: "POST", body: JSON.stringify({ current: null, new: pw }) });
        onb.auth.password_set = true;
        toast(t("Mot de passe enregistré"));
        onb.step++; renderOnb();
      } catch (e) { onbErr(el, e.message); }
    };
    el.querySelector("#onb-pw-save")?.addEventListener("click", save);
    el.querySelector("#onb-pw-form")?.addEventListener("submit", (e) => { e.preventDefault(); save(); });
    el.querySelector("#onb-pw2")?.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); save(); } });
  },

  ffmpeg: (el) => {
    el.querySelector("#onb-ff-recheck")?.addEventListener("click", () => { onb.ff = null; renderOnb(); loadOnbFfmpeg(); });
    el.querySelector("#onb-ff-dl")?.addEventListener("click", async (ev) => {
      const b = ev.currentTarget;
      b.disabled = true;
      b.innerHTML = `<span class="spin"></span> ${t("Téléchargement… (1 à 2 min)")}`;
      try {
        await api("/api/ffmpeg/update", { method: "POST" });
        toast(t("ffmpeg installé"));
        onb.ff = null; renderOnb(); loadOnbFfmpeg();
      } catch (e) {
        b.disabled = false; b.textContent = t("Réessayer le téléchargement");
        onbErr(el, e.message);
      }
    });
  },

  tmdb: (el) => {
    const input = el.querySelector("#onb-tmdb");
    const next = el.querySelector("#onb-next");
    input.addEventListener("input", () => { next.textContent = input.value.trim() ? t("Continuer") : t("Passer"); onbErr(el, ""); });
    const test = async () => {
      const key = input.value.trim();
      if (!key) return onbErr(el, t("Colle d'abord la clé."));
      const b = el.querySelector("#onb-tmdb-test");
      b.disabled = true; b.textContent = "…";
      try {
        const r = await api("/api/tmdb/test", { method: "POST", body: JSON.stringify({ api_key: key }) });
        if (r.ok === false) { onbErr(el, t("Clé refusée par TMDB : vérifie que c'est bien la « Clé d'API » (32 caractères).")); return false; }
        await api("/api/settings", { method: "PUT", body: JSON.stringify({ tmdb_api_key: key, tmdb_enabled: true }) });
        onb.settings.content_detection = { ...(onb.settings.content_detection || {}), tmdb_api_key: key };
        const e = el.querySelector("#onb-err");
        e.className = "onb-ok";
        e.textContent = r.ok ? t("✓ Clé valide, enregistrée.") : t("Clé enregistrée (TMDB injoignable pour la vérifier).");
        return true;
      } catch (e) { onbErr(el, e.message); return false; }
      finally { b.disabled = false; b.textContent = t("Vérifier"); }
    };
    el.querySelector("#onb-tmdb-test").addEventListener("click", test);
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") test(); });
    // "Continuer" with an unsaved key: check + save it first.
    next.addEventListener("click", async (e) => {
      const key = input.value.trim();
      if (!key || key === (onb.settings?.content_detection?.tmdb_api_key || "")) return;
      e.stopImmediatePropagation();
      if (await test()) { onb.step++; renderOnb(); }
    }, { capture: true });
  },

  library: (el) => {
    el.querySelectorAll("input[name=onb-kind]").forEach(r => r.addEventListener("change", () => { onb.libKind = r.value; }));
    const saveKind = () => api("/api/settings", { method: "PUT", body: JSON.stringify({ copy_to_work: onb.libKind === "nas" }) });
    const go = async () => {
      const path = el.querySelector("#onb-path").value.trim();
      if (!path) return onbErr(el, t("Indique le dossier de ta bibliothèque."));
      const b = el.querySelector("#onb-scan");
      b.disabled = true;
      try {
        await saveKind();
        const r = await api("/api/scan", { method: "POST", body: JSON.stringify({ root_path: path, force: false }) });
        localStorage.setItem("vlo-path", path);
        state.scans[r.scan_id] = { scan_id: r.scan_id, root: path, running: true, done: 0, total: 0 };
        await closeOnboarding("scan");
        toast(t("Analyse lancée"));
      } catch (e) {
        b.disabled = false;
        onbErr(el, /not a directory/i.test(e.message) ? t("Dossier introuvable : vérifie le chemin (et que le NAS est bien connecté).") : e.message);
      }
    };
    el.querySelector("#onb-scan").addEventListener("click", go);
    el.querySelector("#onb-path").addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
    el.querySelector("#onb-finish").addEventListener("click", async () => {
      try { await saveKind(); } catch (_) {}
      closeOnboarding();
    });
  },
};
