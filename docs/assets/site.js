/* =============================================================================
 * site.js — Djibouti Telecom RA Academy portal chrome + i18n (EN / FR).
 *   - EN|FR language engine: elements carry French in data-fr; English is the
 *     in-DOM default. translateTree() swaps innerHTML per language.
 *   - injects the top nav, the cluster sub-nav, and the footer (all bilingual)
 *   - openInEditor / renderQueries / renderStatus / highlightSQL
 * ========================================================================== */
(function (global) {
  "use strict";

  const EDITOR = "/viewer/sql.html";
  const LANG_KEY = "cdr_lang";
  let LANG = "en";
  try { LANG = localStorage.getItem(LANG_KEY) === "fr" ? "fr" : "en"; } catch (e) {}

  // ---- top-level navigation (order matters) ----
  const NAV = ["index.html", "platform.html", "decoders.html", "academy.html", "dashboard.html", "fraud.html"];
  const NAV_LABEL = {
    "index.html":     { en: "Home",      fr: "Accueil" },
    "platform.html":  { en: "Platform",  fr: "Plateforme" },
    "decoders.html":  { en: "Decoding",  fr: "Décodage" },
    "academy.html":   { en: "SQL & Data",fr: "SQL & Données" },
    "dashboard.html": { en: "Dashboard", fr: "Tableau de bord" },
    "fraud.html":     { en: "Fraud",     fr: "Fraude" },
  };

  // ---- clusters (each renders its own sub-nav; entry = which NAV item lights up) ----
  const CLUSTERS = {
    decoding: { entry: "decoders.html", label: { en: "Decoding", fr: "Décodage" }, pages: [
      ["decoders.html", { en: "CDR Decoding",   fr: "Décodage CDR" }],
      ["pycrate.html",  { en: "pycrate Library",fr: "Bibliothèque pycrate" }],
    ]},
    sqldata: { entry: "academy.html", label: { en: "SQL & Data", fr: "SQL & Données" }, pages: [
      ["academy.html",            { en: "Overview",         fr: "Aperçu" }],
      ["sql-foundations.html",    { en: "Foundations",      fr: "Fondations" }],
      ["sql-basics.html",         { en: "SQL Basics",       fr: "SQL — Bases" }],
      ["sql-intermediate.html",   { en: "SQL Intermediate", fr: "SQL — Intermédiaire" }],
      ["sql-reconciliation.html", { en: "RA Reconciliation",fr: "Réconciliation RA" }],
      ["storage.html",            { en: "Storage",          fr: "Stockage" }],
      ["polyglot.html",           { en: "Polyglot",         fr: "Polyglotte" }],
      ["lab.html",                { en: "Hands-on Lab",     fr: "Atelier pratique" }],
    ]},
  };

  const UI = {
    brandSub:   { en: "Revenue Assurance Academy", fr: "Académie Revenue Assurance" },
    editorCta:  { en: "SQL Editor ▸",              fr: "Éditeur SQL ▸" },
    openEditor: { en: "Open in SQL editor ▸",      fr: "Ouvrir dans l'éditeur ▸" },
    copySql:    { en: "Copy SQL",                  fr: "Copier le SQL" },
    copied:     { en: "Copied ✓",                  fr: "Copié ✓" },
    expect:     { en: "Expect:",                   fr: "Attendu :" },
    footer:     { en: "<b>Djibouti Telecom</b> · Revenue Assurance & Fraud Academy — training portal. " +
                      "Data: Ericsson AIR refill CDRs decoded with pycrate (ASN.1 BER), queried with DuckDB.",
                  fr: "<b>Djibouti Telecom</b> · Académie Revenue Assurance & Fraude — portail de formation. " +
                      "Données : CDR de recharge AIR (Ericsson) décodés avec pycrate (ASN.1 BER), interrogés avec DuckDB." },
    statusLive: { en: "Live from the DuckDB engine · updates when you decode more files.",
                  fr: "En direct depuis le moteur DuckDB · se met à jour quand vous décodez d'autres fichiers." },
    statusOff:  { en: "⚠ Start the data server to see live numbers: run <code>make train</code> then reload.",
                  fr: "⚠ Démarrez le serveur de données pour les chiffres en direct : lancez <code>make train</code> puis rechargez." },
  };

  function tr(obj) { return (obj && (obj[LANG] || obj.en)) || ""; }
  function esc(s) { return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }
  function escAttr(s) { return String(s).replace(/&/g, "&amp;").replace(/"/g, "&quot;"); }
  function currentPage() { const f = (global.location.pathname.split("/").pop() || "index.html"); return f === "" ? "index.html" : f; }
  function clusterOf(page) { for (const k in CLUSTERS) if (CLUSTERS[k].pages.some(p => p[0] === page)) return k; return null; }

  // ---- i18n core: swap [data-fr] innerHTML; cache English in data-en ----
  function translateTree(root) {
    (root || document).querySelectorAll("[data-fr]").forEach(el => {
      if (!el.hasAttribute("data-en")) el.setAttribute("data-en", el.innerHTML);
      el.innerHTML = LANG === "fr" ? el.getAttribute("data-fr") : el.getAttribute("data-en");
    });
  }

  const KEYWORDS = ("select from where group by order having limit offset join left right inner outer full on " +
    "as and or not in is null like between case when then else end distinct union all with over partition " +
    "asc desc count sum avg min max round coalesce nullif cast try_cast date_trunc hour lag row_number filter " +
    "extract substr length regexp_full_match using").split(" ");
  const KWSET = new Set(KEYWORDS);
  function highlightSQL(code) {
    const re = /(--[^\n]*)|('(?:[^']|'')*')|(\b\d+(?:\.\d+)?\b)|([A-Za-z_][A-Za-z0-9_]*)|([\s\S])/g;
    let out = "", m;
    while ((m = re.exec(code))) {
      if (m[1]) out += '<span class="c">' + esc(m[1]) + "</span>";
      else if (m[2]) out += '<span class="s">' + esc(m[2]) + "</span>";
      else if (m[3]) out += '<span class="n">' + esc(m[3]) + "</span>";
      else if (m[4]) out += KWSET.has(m[4].toLowerCase()) ? '<span class="k">' + esc(m[4]) + "</span>" : esc(m[4]);
      else out += esc(m[5]);
    }
    return out;
  }
  function openInEditor(sql) { global.location.href = EDITOR + "?q=" + encodeURIComponent(sql) + "&run=1"; }

  // ---- chrome rendering (re-rendered on language switch) ----
  let navEl, footEl;
  function navHTML() {
    const here = currentPage(), cl = clusterOf(here);
    const links = NAV.map(href => {
      const active = href === here || (cl && CLUSTERS[cl].entry === href);
      return `<a class="navlink${active ? " active" : ""}" href="${href}">${tr(NAV_LABEL[href])}</a>`;
    }).join("");
    return `<div class="nav-inner">
       <a class="brand" href="index.html" style="text-decoration:none">
         <span class="logo">DT</span>
         <span class="bt"><b>Djibouti Telecom</b><small>${tr(UI.brandSub)}</small></span>
       </a>
       <span class="spacer"></span>
       ${links}
       <span class="langsw" id="langsw">
         <button data-l="en" class="${LANG === "en" ? "on" : ""}">EN</button>
         <button data-l="fr" class="${LANG === "fr" ? "on" : ""}">FR</button>
       </span>
       <a class="cta" href="${EDITOR}">${tr(UI.editorCta)}</a>
     </div>`;
  }
  function subnavHTML(cl, here) {
    const c = CLUSTERS[cl];
    const idx = c.pages.findIndex(p => p[0] === here);
    const links = c.pages.map(([href, lab]) => `<a class="${href === here ? "active" : ""}" href="${href}">${tr(lab)}</a>`).join("");
    return `<div class="subnav-inner"><span class="lbl">${tr(c.label)}</span>${links}<span class="step">${idx >= 0 ? (idx + 1) + " / " + c.pages.length : ""}</span></div>`;
  }
  function wireLangSwitch() {
    const sw = document.getElementById("langsw");
    if (sw) sw.querySelectorAll("button").forEach(b => b.addEventListener("click", () => setLang(b.getAttribute("data-l"))));
  }
  function setLang(l) {
    LANG = (l === "fr") ? "fr" : "en";
    try { localStorage.setItem(LANG_KEY, LANG); } catch (e) {}
    document.documentElement.lang = LANG;
    navEl.innerHTML = navHTML();
    const cl = clusterOf(currentPage());
    const sub = document.querySelector(".subnav");
    if (sub && cl) sub.innerHTML = subnavHTML(cl, currentPage());
    if (footEl) footEl.innerHTML = tr(UI.footer);
    wireLangSwitch();
    translateTree(document.body);
    global.dispatchEvent(new CustomEvent("cdrlang", { detail: { lang: LANG } }));
  }

  function injectNav() {
    const here = currentPage(), cl = clusterOf(here);
    navEl = document.createElement("div"); navEl.className = "nav"; navEl.innerHTML = navHTML();
    document.body.insertBefore(navEl, document.body.firstChild);
    if (cl) {
      const bar = document.createElement("div"); bar.className = "subnav"; bar.innerHTML = subnavHTML(cl, here);
      navEl.insertAdjacentElement("afterend", bar);
    }
    wireLangSwitch();
  }
  function injectFooter() {
    footEl = document.createElement("div"); footEl.className = "footer"; footEl.innerHTML = tr(UI.footer);
    document.body.appendChild(footEl);
  }

  // ---- DuckDB API ----
  async function query(sql) {
    const r = await fetch("/api/query", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ sql }) });
    const j = await r.json().catch(() => ({ error: "bad response" }));
    if (!r.ok || j.error) throw new Error(j.error || ("HTTP " + r.status));
    return j;
  }
  function fmtInt(n) { return (n == null) ? "—" : Number(n).toLocaleString(LANG === "fr" ? "fr-FR" : "en-US"); }
  function fmtMoney(n) { return (n == null) ? "—" : Number(n).toLocaleString(LANG === "fr" ? "fr-FR" : "en-US", { maximumFractionDigits: 0 }); }

  async function renderStatus(elId) {
    const el = document.getElementById(elId); if (!el) return;
    const tiles = [
      { k: { en: "Refill records (A6)", fr: "Recharges (A6)" }, id: "s-refills" },
      { k: { en: "Total refill value", fr: "Valeur totale des recharges" }, id: "s-total", sub: "DJF" },
      { k: { en: "Distinct subscribers", fr: "Abonnés distincts" }, id: "s-subs" },
      { k: { en: "Unattributed revenue", fr: "Revenu non attribué" }, id: "s-unattr", sub: { en: "DJF at risk", fr: "DJF à risque" } },
    ];
    el.innerHTML = tiles.map(t =>
      `<div class="stat"><div class="v pending" id="${t.id}">…</div>` +
      `<div class="k" data-fr="${escAttr(t.k.fr)}">${esc(t.k.en)}</div>` +
      (t.sub ? `<div class="sub" data-fr="${escAttr(typeof t.sub === "object" ? t.sub.fr : t.sub)}">${esc(typeof t.sub === "object" ? t.sub.en : t.sub)}</div>` : "") +
      `</div>`).join("");
    translateTree(el);
    try {
      const j = await query("SELECT count(*) AS refills, round(sum(amount),2) AS total_djf, count(DISTINCT msisdn) AS subs, round(sum(amount) FILTER (WHERE channel='' OR channel IS NULL),2) AS unattr FROM air_a6");
      const [refills, total, subs, unattr] = j.rows[0];
      const set = (id, txt) => { const n = document.getElementById(id); if (n) { n.textContent = txt; n.classList.remove("pending"); } };
      set("s-refills", fmtInt(refills)); set("s-total", fmtMoney(total)); set("s-subs", fmtInt(subs)); set("s-unattr", fmtMoney(unattr));
      const note = document.getElementById("status-note");
      if (note) { note.innerHTML = tr(UI.statusLive); }
    } catch (e) {
      const note = document.getElementById("status-note");
      if (note) { note.innerHTML = tr(UI.statusOff); }
    }
  }

  // ---- Try-it query cards (bilingual via data-fr on note/title/expect) ----
  function renderQueries(elId, list) {
    const el = document.getElementById(elId); if (!el || !list) return;
    el.innerHTML = list.map(q => {
      const titleEn = q.title, titleFr = q.title_fr || q.title;
      const noteEn = q.note || "", noteFr = q.note_fr || q.note || "";
      const expEn = q.expect ? `<b>${UI.expect.en}</b> ${esc(q.expect)}` : "";
      const expFr = q.expect ? `<b>${UI.expect.fr}</b> ${esc(q.expect_fr || q.expect)}` : "";
      return `<div class="qcard">
         <div class="qhead"><span class="qtitle" data-fr="${escAttr(titleFr)}">${esc(titleEn)}</span></div>
         <div class="qnote" data-fr="${escAttr(noteFr)}">${esc(noteEn)}</div>
         <pre><code>${highlightSQL(q.sql)}</code></pre>
         ${q.expect ? `<div class="qexpect" data-fr="${escAttr(expFr)}">${expEn}</div>` : ""}
         <div class="qbar">
           <button class="btn sm" data-run="${escAttr(q.id)}" data-fr="${escAttr(UI.openEditor.fr)}">${esc(UI.openEditor.en)}</button>
           <button class="copybtn" data-copy="${escAttr(q.id)}" data-fr="${escAttr(UI.copySql.fr)}">${esc(UI.copySql.en)}</button>
         </div>
       </div>`;
    }).join("");
    const byId = Object.fromEntries(list.map(q => [q.id, q.sql]));
    el.querySelectorAll("[data-run]").forEach(b => b.addEventListener("click", () => openInEditor(byId[b.getAttribute("data-run")])));
    el.querySelectorAll("[data-copy]").forEach(b => b.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(byId[b.getAttribute("data-copy")]); const t0 = b.getAttribute("data-en") || b.textContent; b.textContent = tr(UI.copied); setTimeout(() => b.textContent = t0, 1200); } catch (e) {}
    }));
    translateTree(el);
  }

  function boot() {
    document.documentElement.lang = LANG;
    injectNav();
    injectFooter();
    translateTree(document.body);
    document.querySelectorAll("pre[data-sql] code, code[data-sql]").forEach(c => { c.innerHTML = highlightSQL(c.textContent); });
  }

  global.CDRPortal = { openInEditor, renderQueries, renderStatus, highlightSQL, query, translateTree, get lang() { return LANG; }, setLang };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})(window);
