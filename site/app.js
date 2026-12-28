import * as M from "./moteur.js";

const $ = id => document.getElementById(id);
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const eur = v => v == null ? "—" : Math.round(v).toLocaleString("fr-FR") + " €";
const dfr = iso => iso ? iso.slice(0, 10).split("-").reverse().join("/") : "—";

const ETAPES = [
  ["adresse", "Adresse", "Géocodage de l'adresse (code INSEE, coordonnées)", "Base adresse nationale, via la Géoplateforme"],
  ["batiment", "Bâtiment", "Emprise du bâtiment qui porte l'adresse, identifiant RNB ; à défaut, point adresse", "BD TOPO (IGN), WFS Géoplateforme"],
  ["plans", "Recensement", "Plans de prévention de la commune, statut et date d'approbation par commune ; servitudes PM1/PM3 au point ; PAPI", "GASPAR (API Géorisques), Géoportail de l'urbanisme (API Carto)"],
  ["zones", "Zonage et croisement", "Zones réglementaires sous l'emprise, part de surface, distance à la limite ; rattachement des zones au plan GASPAR", "Couches CNIG de la Géoplateforme, zonages publiés par les DDT, plans numérisés"],
  ["regles", "Règles", "Les cinq conditions de l'ETPPRN, montant plafonné, sinon orientation RVPAPI ; niveau de confiance", "Fiches citées du règlement, guide FPRNM 2025"],
];
const GLOSSAIRE = [
  ["PPRN", "Plan de prévention des risques naturels prévisibles. Approuvé, il vaut servitude d'utilité publique (PM1) ; prescrit, il n'impose encore rien."],
  ["Zone réglementaire", "Partie du territoire du plan soumise à un même règlement (rouge, bleue…). Code CNIG typereg : 01 prescription hors aléa, 02 prescription, 03 interdiction, 04 interdiction stricte."],
  ["Mesure obligatoire sur l'existant", "Travaux que le règlement impose aux biens déjà construits, dans un délai de 5 ans au plus et pour 10 % au plus de la valeur vénale (R.562-5)."],
  ["ETPPRN", "Études et travaux de prévention imposés par un PPRN approuvé (L.561-3 du code de l'environnement, fiche 7 du guide FPRNM)."],
  ["RVPAPI", "Réduction de la vulnérabilité dans le cadre d'un PAPI : diagnostic puis travaux, inondation uniquement (fiche 8)."],
  ["Valeur vénale", "Prix auquel le bien se vendrait. Sert au plafond des travaux imposés (10 %) et au plafond d'aide."],
  ["Fiche", "Résumé d'une zone du règlement : chaque mesure, sa modalité (obligatoire, recommandée), sa cible et la phrase citée, avec la page."],
  ["Fiche validée", "Fiche relue par un instructeur, le PDF ouvert à la page citée. Seule une fiche validée permet une confiance élevée."],
  ["Zonage numérisé", "Carte de zonage disponible seulement en PDF, reproduite par vectorisation et calage ; l'erreur de calage est mesurée sur des points de contrôle."],
];

// ---------------------------------------------------------------- navigation
function vue() {
  const v = (location.hash || "#simulateur").slice(1);
  const ok = ["simulateur", "couverture", "methode"].includes(v) ? v : "simulateur";
  document.querySelectorAll(".vue").forEach(s => s.classList.toggle("on", s.id === "v-" + ok));
  document.querySelectorAll("nav a").forEach(a => a.dataset.vue === ok ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  if (ok === "couverture") couverture();
  if (ok === "methode") methode();
  if (ok === "simulateur" && carte) setTimeout(() => carte.invalidateSize(), 50);
}
addEventListener("hashchange", vue);

// ---------------------------------------------------------------- formulaire
const chaine = $("chaine");
chaine.innerHTML = ETAPES.map(([k, t]) => `<li id="e-${k}">${t}</li>`).join("");
function etape(k) {
  let avant = true;
  for (const [cle] of ETAPES) {
    const li = $("e-" + cle);
    li.className = cle === k ? "en_cours" : avant ? "fait" : "";
    if (cle === k) avant = false;
  }
}

$("usage").addEventListener("change", () => { $("bloc-sal").hidden = $("usage").value !== "professionnel"; });

let minuteur, choix = -1;
$("adresse").addEventListener("input", () => {
  clearTimeout(minuteur);
  minuteur = setTimeout(async () => {
    try {
      const l = await M.suggestions($("adresse").value);
      choix = -1;
      $("sugg").innerHTML = l.map((s, i) => `<li role="option" id="s${i}">${esc(s)}</li>`).join("");
      $("adresse").setAttribute("aria-expanded", l.length > 0);
    } catch { $("sugg").innerHTML = ""; }
  }, 220);
});
$("adresse").addEventListener("keydown", e => {
  const l = [...$("sugg").children];
  if (!l.length) return;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    choix = (choix + (e.key === "ArrowDown" ? 1 : -1) + l.length) % l.length;
    l.forEach((li, i) => li.setAttribute("aria-selected", i === choix));
  } else if (e.key === "Enter" && choix >= 0) { e.preventDefault(); prendre(l[choix].textContent); }
  else if (e.key === "Escape") $("sugg").innerHTML = "";
});
$("sugg").addEventListener("pointerdown", e => { if (e.target.tagName === "LI") { e.preventDefault(); prendre(e.target.textContent); } });
$("adresse").addEventListener("blur", () => setTimeout(() => { $("sugg").innerHTML = ""; }, 150));
function prendre(t) { $("adresse").value = t; $("sugg").innerHTML = ""; $("adresse").setAttribute("aria-expanded", "false"); }

$("f").addEventListener("submit", async e => {
  e.preventDefault();
  $("sugg").innerHTML = "";
  const num = id => $(id).value === "" ? null : Number($(id).value);
  const saisie = { usage: $("usage").value, salaries: $("usage").value === "professionnel" ? num("salaries") : null,
    date_construction: $("date_construction").value || null,
    assure_catnat: $("assure").value === "" ? null : $("assure").value === "1",
    valeur_venale: num("vv"), cout_travaux: num("cout") };
  $("go").disabled = true; $("go").textContent = "Analyse en cours…";
  $("resultat").innerHTML = "";
  const t0 = performance.now();
  try {
    const r = await M.eligibilite($("adresse").value, saisie, { etape });
    etape("fin");
    if (r.erreur) { $("resultat").innerHTML = `<div class="band"><div class="wrap"><p class="erreur">${esc(r.erreur)}</p></div></div>`; }
    else afficher(r, (performance.now() - t0) / 1000);
  } catch (err) {
    $("resultat").innerHTML = `<div class="band"><div class="wrap"><p class="erreur">Une source publique n'a pas répondu : ${esc(err.message)}. Réessayez dans un instant ; aucune réponse n'est donnée sans ses données.</p></div></div>`;
  } finally { $("go").disabled = false; $("go").textContent = "Analyser"; }
});

// ---------------------------------------------------------------- résultat
const LIB_V = { probable: "Éligible probable", a_verifier: "À vérifier", non_eligible: "Non éligible", orientation_papi: "Orientation RVPAPI" };
const LIB_C = { eleve: "Confiance élevée", moyen: "Confiance moyenne", a_verifier: "Confiance : à vérifier" };
const LIB_M = { ETPPRN: "ETPPRN : travaux imposés par le PPRN", RVPAPI: "RVPAPI : réduction de vulnérabilité dans un PAPI", aucune: "Aucune mesure du fonds Barnier identifiée" };
const NOM_COND = { plan: "Plan", zone: "Zone", mesure: "Mesure", bien: "Bien", assurance: "Assurance", papi: "PAPI" };
const ORIG = { officielle: "zonage officiel", numerisee: "zonage numérisé", perimetre: "périmètre seul (PM1)", commune: "aucune carte publiée" };
const COUL = { interdiction: "#d23a3a", interdiction_stricte: "#8e1b1b", prescription: "#3b78e0", prescription_hors_alea: "#e9b929", inconnu: "#8a8f99" };
const couleurZone = (type, code) => /jaune/i.test(code) ? "#e9b929" : /vert/i.test(code) ? "#3aa856" : /viol/i.test(code) ? "#7b4bb7" : COUL[type] || COUL.inconnu;

function afficher(r, duree) {
  const aide = r.aide_estimee, cout = r.saisie.cout_travaux;
  const zonesTab = r.zones.map(z => `<tr><td>${esc(z.plan)}<br><small>${esc(z.id_gaspar)}</small></td><td>${esc(z.zone)}</td><td>${esc(z.type)}</td>
    <td class="n">${Math.round(z.part_surface * 100)} %</td><td class="n">${z.distance_limite_m == null ? "—" : z.distance_limite_m.toLocaleString("fr-FR") + " m"}</td>
    <td>${esc(ORIG[z.origine] || z.origine)}${z.source ? `<br><small>${lien(z.source, "source")}</small>` : ""}</td>
    <td>${z.reglement ? (z.reglement_mort ? `lien publié par la DDT hors service<br><small>${esc(z.reglement)}</small>` : lien(z.reglement, "règlement")) : "—"}${z.fiche_statut ? `<br><small>fiche : ${esc(z.fiche_statut.replace("_", " "))}</small>` : ""}</td></tr>`).join("");
  const plansTab = r.plans_commune.map(p => `<tr><td>${esc(p.libelle)}<br><small>${esc(p.id_gaspar)}</small></td><td>${esc(p.type_plan)}</td><td>${esc(p.statut)}</td><td class="n">${dfr(p.date_approbation)}</td><td>${esc(p.aleas.join(", "))}</td></tr>`).join("");
  const extraits = r.extraits.length ? r.extraits.map(c => `<blockquote>${esc(c.phrase)}<cite>${c.url ? lien(c.url, c.fichier) : esc(c.fichier)}, page ${esc(c.page)}</cite></blockquote>`).join("")
    : `<p class="meta">Aucun extrait : ${r.zones.some(z => z.fiche_statut) ? "la zone n'impose pas de mesure à ce type de bien." : "le règlement de la zone n'a pas encore été lu. Les liens vers le règlement sont dans le tableau des zones."}</p>`;
  const pieces = r.servitudes.map(s => `<li>${esc(s.suptype.toUpperCase())} ${esc(s.nom || s.id_gaspar || "")} : ${s.fichier ? lien(`https://www.geoportail-urbanisme.gouv.fr/document/by-id/${s.gpu_doc_id}`, "pièces au Géoportail de l'urbanisme") : "sans pièce"}</li>`).join("");
  $("resultat").innerHTML = `
  <section class="band" style="padding-top:0"><div class="wrap grille">
    <div><div id="carte" role="img" aria-label="Carte du bâtiment et des zones réglementaires"></div><div class="legende" id="legende"></div></div>
    <div>
      <p class="adr">${esc(r.adresse.label)}</p>
      <p class="meta">INSEE ${esc(r.adresse.code_insee)} · bâtiment ${r.batiment.source === "bdtopo" ? `BD TOPO ${esc(r.batiment.cleabs)}${r.batiment.rnb ? ` · RNB ${esc(r.batiment.rnb)}` : ""}${r.batiment.usage_bdtopo ? ` · ${esc(r.batiment.usage_bdtopo)}` : ""}` : "non trouvé, point adresse"} · réponse en ${duree.toFixed(1).replace(".", ",")} s</p>
      <div><span class="verdict v-${esc(r.verdict)}">${esc(LIB_V[r.verdict] || r.verdict)}</span><span class="conf">${esc(LIB_C[r.confiance] || "")}</span></div>
      <p style="margin:10px 0 0;font-weight:600">${esc(LIB_M[r.mesure])}</p>
      ${r.mesure !== "aucune" ? `
        <div class="montant">${r.verdict === "probable" ? "" : "<small>jusqu'à </small>"}${aide != null ? eur(aide) : `${Math.round(r.taux * 100)} %<small> du coût</small>`}</div>
        <div class="meta">${aide != null ? `aide ${r.verdict === "probable" ? "estimée" : "possible si les conditions à confirmer le sont"} sur ${eur(cout)} de travaux${r.plafond_limitant ? `, limitée par le plafond de ${esc(r.plafond_limitant)}` : ""}` : "taux de l'aide ; indiquez le coût des travaux pour un montant"}</div>
        ${aide != null ? `<div class="barre" aria-hidden="true"><span style="width:${(aide / cout * 100).toFixed(1)}%;background:var(--ok)"></span></div>` : ""}
        <div class="chiffres"><div><b>${Math.round(r.taux * 100)} %</b><span>taux</span></div><div><b>${eur(r.plafond_eur)}</b><span>plafond applicable</span></div><div><b>${eur(r.reste_a_charge)}</b><span>reste à charge</span></div></div>` : ""}
      <div class="encart"><h3>Pourquoi ce niveau de confiance</h3>${r.raisons_confiance.length ? `<ul>${r.raisons_confiance.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : "<p>Zonage officiel et fiche validée.</p>"}</div>
      <div class="encart"><h3>Démarche</h3><p>La demande se dépose auprès de la ${esc(r.contact)} <b>avant</b> de commencer les travaux, avec les devis : des travaux engagés sans demande ne sont pas financés (réponse ministérielle, JO du 5 mai 2026). ${esc(r.rappel || "")}</p></div>
    </div>
  </div></section>
  <section class="band" style="padding-top:0"><div class="wrap">
    <h2>Les conditions</h2>
    <div class="etapes">${r.conditions.map(c => `<div class="etape s-${esc(c.statut)}"><h3>${esc(NOM_COND[c.nom] || c.nom)} · ${c.statut === "ok" ? "remplie" : c.statut === "ko" ? "non remplie" : "à confirmer"}</h3><p>${esc(c.detail)}</p><p class="src">${esc(c.source)}</p></div>`).join("")}</div>
  </div></section>
  <section class="band" style="padding-top:0"><div class="wrap deux">
    <div><h2>Ce que dit le règlement</h2>${extraits}${(r.reglement_plan || []).map(rp => `
      <h3 style="margin-top:14px">${esc(rp.plan)} : zone du bâtiment non publiée</h3>
      ${rp.extraits.length ? `<p class="meta">Le règlement impose, dans au moins une zone du plan, les mesures suivantes pour ce type de bien. Elles ne s'appliquent que si le bâtiment est dans la zone concernée : la DDT(M) le confirme.</p>
        ${rp.extraits.map(c => `<blockquote>${esc(c.phrase)}<cite>${rp.url ? lien(rp.url, rp.fichier || "règlement") : esc(rp.fichier || "")}, page ${esc(c.page)}</cite></blockquote>`).join("")}`
      : `<p class="meta">Aucune mesure obligatoire pour ce type de bien n'a été repérée par la lecture automatisée du ${rp.url ? lien(rp.url, "règlement") : "règlement"} ; à confirmer.</p>`}`).join("")}</div>
    <div><h2>Pièces et PAPI</h2>
      ${pieces ? `<ul>${pieces}</ul>` : `<p class="meta">Aucune servitude PM1/PM3 publiée au point.</p>`}
      ${r.papis.length ? `<ul>${r.papis.map(p => `<li>${esc(p.libelle)} (${esc(p.risques.join(", "))})</li>`).join("")}</ul>` : `<p class="meta">Aucun PAPI sur la commune.</p>`}
    </div>
  </div></section>
  <section class="band" style="padding-top:0"><div class="wrap">
    <h2>Zones sous le bâtiment</h2>
    ${r.zones.length ? `<div class="scroll"><table class="stack"><thead><tr><th>Plan</th><th>Zone</th><th>Type</th><th>Part de l'emprise</th><th>Distance à la limite</th><th>Géométrie</th><th>Règlement</th></tr></thead><tbody>${zonesTab}</tbody></table></div>` : `<p class="meta">Aucune zone réglementaire publiée sous le bâtiment.</p>`}
    <h2 style="margin-top:26px">Plans de la commune (GASPAR)</h2>
    ${r.plans_commune.length ? `<div class="scroll"><table class="stack"><thead><tr><th>Plan</th><th>Type</th><th>Statut</th><th>Approbation</th><th>Aléas</th></tr></thead><tbody>${plansTab}</tbody></table></div>` : `<p class="meta">Aucun PPRN recensé sur la commune.</p>`}
    <p class="note">Barème ${esc(r.bareme_version)}. Simulation indicative : seule la DDT(M) instruit la demande.</p>
  </div></section>`;
  dessinerCarte(r);
}

function lien(u, texte) {
  try { const x = new URL(u); return `<a href="${esc(x.href)}" rel="noopener" target="_blank">${esc(texte)}</a>`; } catch { return esc(texte); }
}

// ---------------------------------------------------------------- carte IGN
let carte = null;
const tuile = (couche, fmt) => `https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&LAYER=${couche}&STYLE=normal&TILEMATRIXSET=PM&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}&FORMAT=${fmt}`;
function dessinerCarte(r) {
  if (carte) { carte.remove(); carte = null; }
  carte = L.map("carte", { scrollWheelZoom: false, maxZoom: 20 });
  const plan = L.tileLayer(tuile("GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2", "image/png"), { maxZoom: 20, maxNativeZoom: 19, attribution: "© IGN" }).addTo(carte);
  const ortho = L.tileLayer(tuile("ORTHOIMAGERY.ORTHOPHOTOS", "image/jpeg"), { maxZoom: 20, maxNativeZoom: 19, attribution: "© IGN" });
  const types = new Map();
  const zones = L.geoJSON({ type: "FeatureCollection", features: r.carte.zones.map(z => ({ type: "Feature", geometry: z.geom, properties: z })) }, {
    style: f => { const c = couleurZone(f.properties.type, f.properties.code_zone); types.set(`${f.properties.code_zone}`, c);
      return { color: c, weight: 1.5, fillColor: c, fillOpacity: .32, dashArray: f.properties.origine === "numerisee" ? "4 3" : null }; },
    onEachFeature: (f, l) => l.bindTooltip(`${esc(f.properties.code_zone)} · ${esc(f.properties.plan)}`),
  }).addTo(carte);
  const bat = L.geoJSON(r.batiment.geom, { style: { color: "#111", weight: 2.5, fillColor: "#fff", fillOpacity: .6 } }).addTo(carte);
  L.control.layers({ "Plan IGN": plan, "Photographies aériennes": ortho }, { "Zonage réglementaire": zones }).addTo(carte);
  carte.fitBounds(bat.getBounds(), { maxZoom: 18, padding: [80, 80] });
  $("legende").innerHTML = [...types].map(([code, c]) => `<span><i style="background:${c}"></i>${esc(code)}</span>`).join("") +
    `<span><i style="background:#fff;border:2px solid #111"></i>bâtiment</span>` + (types.size ? "" : "<span>aucune zone publiée dans ce secteur</span>");
}

// ---------------------------------------------------------------- couverture nationale
let couvFait = false;
async function couverture() {
  if (couvFait) return;
  couvFait = true;
  const d = await (await fetch("donnees/couverture.json")).json();
  const s = d.synthese;
  const deps = d.departements.sort((a, b) => b.part - a.part || a.departement.localeCompare(b.departement));
  $("couv").innerHTML = `
    <h1>${Math.round(s.part_communes * 100)} % des communes à PPR approuvé ont un zonage officiel</h1>
    <p class="sous">Sur ${s.communes_avec_plan_approuve_hors_RGA.toLocaleString("fr-FR")} communes couvertes par un PPRN approuvé (hors argiles), ${s.dont_avec_zonage.toLocaleString("fr-FR")} disposent d'un zonage réglementaire publié en données ouvertes ou numérisé. Ailleurs, la réponse s'arrête au périmètre du plan et reste « à vérifier ». Mise à jour : ${esc(d.date)}.</p>
    <div class="chiffre-cle">
      <div><b>${s.plans_gaspar.toLocaleString("fr-FR")}</b><span>PPRN recensés dans GASPAR</span></div>
      <div><b>${s.zones.toLocaleString("fr-FR")}</b><span>zones réglementaires disponibles</span></div>
      <div><b>${s.departements_couverts_a_plus_de_80pc}</b><span>départements couverts à plus de 80 %</span></div>
      <div><b>${s.plans_avec_fiche}</b><span>plans dont le règlement est lu</span></div>
    </div>
    <h2>Part des communes à plan approuvé avec zonage, par département</h2>
    <div class="barres">${deps.map(x => `<div><b>${esc(x.departement)}</b><i style="width:${Math.max(x.part * 100, .5)}%;${x.part ? "" : "background:var(--rule)"}"></i><span>${Math.round(x.part * 100)} % · ${x.communes_zonage_disponible}/${x.communes_plan_approuve}</span></div>`).join("")}</div>`;
}

// ---------------------------------------------------------------- méthode
let methFait = false;
async function methode() {
  if (methFait) return;
  methFait = true;
  $("t-etapes").innerHTML = ETAPES.map(([, t, q, s]) => `<tr><td><b>${esc(t)}</b></td><td>${esc(q)}</td><td>${esc(s)}</td></tr>`).join("");
  $("glossaire").innerHTML = GLOSSAIRE.map(([t, d]) => `<dt>${esc(t)}</dt><dd>${esc(d)}</dd>`).join("");
  const b = await (await fetch("donnees/bareme.json")).json();
  const lignes = Object.entries(b.mesures).flatMap(([m, u]) => ["habitation", "mixte", "professionnel"].filter(k => u[k]).map(k =>
    `<tr><td>${esc(m)}</td><td>${esc(k)}</td><td class="n">${Math.round(u[k].taux * 100)} %</td><td class="n">${u[k].plafond_eur ? eur(u[k].plafond_eur) : "—"}</td><td class="n">${u[k].plafond_part_vv ? Math.round(u[k].plafond_part_vv * 100) + " % VV" : "—"}</td></tr>`));
  $("bareme").innerHTML = `<div class="scroll"><table class="stack"><thead><tr><th>Mesure</th><th>Usage</th><th>Taux</th><th>Plafond</th><th>Plafond (valeur vénale)</th></tr></thead><tbody>${lignes.join("")}</tbody></table></div>
    <p class="note">Version ${esc(b.version)} · ${(b.source || []).map(esc).join(" · ")}</p>`;
}

new MutationObserver(() => { for (const c of document.querySelectorAll(".stack td:not([data-l])")) { let i = 0, p = c; while ((p = p.previousElementSibling)) i += p.colSpan; c.dataset.l = c.closest("table").rows[0].cells[i]?.textContent || ""; } }).observe(document.body, { childList: true, subtree: true });

const q = new URLSearchParams(location.search).get("adresse");
if (q) { $("adresse").value = q; }
vue();
if (q) $("f").requestSubmit();
