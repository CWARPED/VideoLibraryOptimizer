"use strict";
// ---------- i18n ----------
// Source strings are French and are their own keys (gettext style):
//   t("Aucun film à traiter")            -> "No movie to process" in English
//   t("{n} à traiter", { n: 3 })         -> placeholders are {name}
// A language file calls i18nRegister("en", { "<french>": "<english>", ... }).
// A missing entry falls back to the French source (and is listed in
// I18N.missing, which tools/i18n_check.py and the UI tests read).
const I18N_LANGS = { fr: "Français", en: "English" };
const I18N = {
  lang: "fr",
  locale: "fr-FR",
  dict: {},
  missing: new Set(),
};

function i18nDetect() {
  let saved = null;
  try { saved = localStorage.getItem("vlo-lang"); } catch (_) {}
  if (saved && I18N_LANGS[saved]) return saved;
  const nav = (navigator.language || "en").toLowerCase();
  return nav.startsWith("fr") ? "fr" : "en";
}
(function i18nInit() {
  I18N.lang = i18nDetect();
  const nav = navigator.language || "";
  // Dates and times follow the browser's region when it matches the language.
  I18N.locale = nav.toLowerCase().startsWith(I18N.lang) ? nav : (I18N.lang === "fr" ? "fr-FR" : "en-GB");
  document.documentElement.lang = I18N.lang;
})();

function i18nRegister(lang, entries) {
  I18N.dict[lang] = Object.assign(I18N.dict[lang] || {}, entries);
}

function t(s, vars) {
  let out = s;
  if (I18N.lang !== "fr") {
    const d = I18N.dict[I18N.lang];
    if (d && Object.prototype.hasOwnProperty.call(d, s)) out = d[s];
    else if (s) I18N.missing.add(s);
  }
  if (vars) out = out.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m));
  return out;
}

// Messages written by the server (API errors, a job's error message) are
// French sentences, some with a variable part ("… réessaie dans 12 s"). They
// are translated on display: exact entry first, then the patterns registered
// with i18nRegisterPatterns("en", [[/^regex (.+)$/, "text $1"], ...]). Parts
// captured by a group are themselves translated when they are known messages.
function i18nRegisterPatterns(lang, patterns) {
  I18N.patterns = I18N.patterns || {};
  I18N.patterns[lang] = (I18N.patterns[lang] || []).concat(patterns);
}
function tServer(msg) {
  if (!msg || I18N.lang === "fr") return msg;
  const s = String(msg);
  const d = I18N.dict[I18N.lang] || {};
  if (Object.prototype.hasOwnProperty.call(d, s)) return d[s];
  for (const [re, out] of ((I18N.patterns || {})[I18N.lang] || [])) {
    const m = s.match(re);
    if (m) return out.replace(/\$(\d)/g, (_, i) => tServer(m[+i] ?? ""));
  }
  return s;
}

// French: plural above 1 ("0 film", "2 films"); English: plural unless 1.
function i18nIsPlural(n) { return I18N.lang === "fr" ? n > 1 : n !== 1; }
// "3 films": `one` / `many` are French source words, each translated on its own.
function plural(n, one, many) { return `${n} ${t(i18nIsPlural(n) ? (many || one + "s") : one)}`; }
// Whole sentence that depends on a count: tn(n, "{n} fichier ajouté", "{n} fichiers ajoutés").
function tn(n, one, many, vars) { return t(i18nIsPlural(n) ? many : one, { n, ...(vars || {}) }); }

// Static markup (index.html): data-i18n = text, data-i18n-title / -aria / -placeholder = attributes.
function i18nApplyStatic(root) {
  const r = root || document;
  r.querySelectorAll("[data-i18n]").forEach(e => { e.textContent = t(e.dataset.i18n); });
  r.querySelectorAll("[data-i18n-title]").forEach(e => { e.title = t(e.dataset.i18nTitle); });
  r.querySelectorAll("[data-i18n-aria]").forEach(e => { e.setAttribute("aria-label", t(e.dataset.i18nAria)); });
  r.querySelectorAll("[data-i18n-placeholder]").forEach(e => { e.placeholder = t(e.dataset.i18nPlaceholder); });
}

// Switch language: remembered in this browser, told to the server (it writes
// the notifications), then the page reloads so every screen is rebuilt.
async function setLang(lang) {
  if (!I18N_LANGS[lang] || lang === I18N.lang) return;
  try { localStorage.setItem("vlo-lang", lang); } catch (_) {}
  try {
    await fetch("/api/settings", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ language: lang }) });
  } catch (_) {}
  location.reload();
}
