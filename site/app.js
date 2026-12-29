import * as M from "./moteur.js";

const $ = id => document.getElementById(id);
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const nb = v => Number(v).toLocaleString("fr-FR");
const eur = v => v == null ? "—" : nb(Math.round(v)) + "\u00a0€";
const pc = v => Math.round(v * 100) + "\u00a0%";
const dfr = iso => iso ? iso.slice(0, 10).split("-").reverse().join("/") : "—";
const maj = t => t ? t[0].toUpperCase() + t.slice(1) : "";
const json = async u => { const r = await fetch(u); if (!r.ok) throw new Error(`${u} : HTTP ${r.status}`); return r.json(); };
const lien = (u, texte) => {
  try { const x = new URL(u); return /^https?:$/.test(x.protocol) ? `<a href="${esc(x.href)}" rel="noopener" target="_blank">${esc(texte)}</a>` : esc(texte); }
  catch { return esc(texte); }
};
const ICONES = {
  ok: '<path d="M5 12.5l4.5 4.5L19 7.5"/>', ko: '<path d="M7 7l10 10M17 7L7 17"/>',
  inconnu: '<path d="M8.5 9a3.5 3.5 0 1 1 5 3.2c-1 .5-1.5 1.1-1.5 2.3"/><path d="M12 18.5v.1"/>',
  fleche: '<path d="M4 12h15m-6-6l6 6-6 6"/>',
};
const icone = k => `<svg class="ic" viewBox="0 0 24 24" aria-hidden="true">${ICONES[k]}</svg>`;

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
  const v = location.hash.slice(1);
  const ok = ["simulateur", "couverture", "methode"].includes(v) ? v : "simulateur";
  document.querySelectorAll(".vue").forEach(s => s.classList.toggle("on", s.id === "v-" + ok));
  document.querySelectorAll(".tete nav a").forEach(a => a.dataset.vue === ok ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  document.title = { simulateur: "", couverture: "Couverture nationale, ", methode: "Méthode, " }[ok] + "Simulateur fonds Barnier";
  if (ok === "couverture") couverture();
  if (ok === "methode") methode();
  if (ok === "simulateur") setTimeout(() => { carte.invalidateSize(); if (!courant) cadrerFrance(); }, 30);
}
addEventListener("hashchange", () => { vue(); scrollTo(0, 0); });
$("accueil").addEventListener("click", () => { if (courant) retour(); });

function montrer(bloc) {
  for (const id of ["depart", "attente", "resultat"]) $(id).hidden = id !== bloc;
  $("v-simulateur").classList.toggle("resultat", bloc !== "depart");
  carte.invalidateSize();
}
function retour() {
  courant = null; jeton++;
  montrer("depart"); vueFrance(); scrollTo(0, 0);
}

// ---------------------------------------------------------------- recherche d'adresse
let minuteur, choix = -1, demande = 0;
function fermer() { $("sugg").innerHTML = ""; choix = -1; $("adresse").setAttribute("aria-expanded", "false"); $("adresse").removeAttribute("aria-activedescendant"); }
$("adresse").addEventListener("input", () => {
  clearTimeout(minuteur);
  const n = ++demande;
  minuteur = setTimeout(async () => {
    try {
      const l = await M.suggestions($("adresse").value);
      if (n !== demande || document.activeElement !== $("adresse")) return;
      choix = -1;
      $("sugg").innerHTML = l.map((s, i) => `<li role="option" id="s${i}">${esc(s)}</li>`).join("");
      $("adresse").setAttribute("aria-expanded", l.length > 0);
    } catch { fermer(); }
  }, 220);
});
$("adresse").addEventListener("keydown", e => {
  const l = [...$("sugg").children];
  if (!l.length) return;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    choix = choix < 0 && e.key === "ArrowUp" ? l.length - 1 : (choix + (e.key === "ArrowDown" ? 1 : -1) + l.length) % l.length;
    l.forEach((li, i) => li.setAttribute("aria-selected", i === choix));
    $("adresse").setAttribute("aria-activedescendant", l[choix].id);
  } else if (e.key === "Enter" && choix >= 0) { e.preventDefault(); lancer(l[choix].textContent); }
  else if (e.key === "Escape") fermer();
});
$("sugg").addEventListener("pointerdown", e => e.preventDefault());
$("sugg").addEventListener("click", e => { if (e.target.tagName === "LI") lancer(e.target.textContent); });
$("adresse").addEventListener("blur", () => setTimeout(fermer, 150));
$("f").addEventListener("submit", e => { e.preventDefault(); lancer($("adresse").value); });
$("exemple").addEventListener("click", () => lancer("89 rue du Bas des Bois 53000 Laval"));
$("position").addEventListener("click", () => {
  const b = $("position");
  if (!navigator.geolocation) return erreur("La localisation n'est pas disponible sur cet appareil. Saisissez l'adresse.");
  b.disabled = true;
  navigator.geolocation.getCurrentPosition(async p => {
    try {
      const d = await json(`https://data.geopf.fr/geocodage/reverse?lon=${p.coords.longitude}&lat=${p.coords.latitude}&index=address&limit=1`);
      const l = d.features?.[0]?.properties.label;
      if (!l) return erreur("Aucune adresse trouvée autour de votre position. Saisissez-la.");
      erreur(""); $("adresse").value = l; $("adresse").focus();
    } catch { erreur("La Base adresse nationale n'a pas répondu. Saisissez l'adresse."); } finally { b.disabled = false; }
  }, () => { b.disabled = false; erreur("La position n'a pas pu être lue. Autorisez la localisation ou saisissez l'adresse."); }, { enableHighAccuracy: true, timeout: 12000 });
});
function erreur(t) { $("erreur").innerHTML = t ? `<p class="avis ko">${esc(t)}</p>` : ""; }

// ---------------------------------------------------------------- analyse
let courant = null, jeton = 0;   // courant : { r, saisie, adresse }
function etape(k) {
  let avant = true;
  $("avance").innerHTML = ETAPES.map(([cle, t, , s]) => {
    const c = cle === k ? "en_cours" : avant ? "fait" : "";
    if (cle === k) avant = false;
    return `<li class="${c}"><span><b>${esc(t)}</b><span class="petit">${esc(s)}</span></span></li>`;
  }).join("");
}
async function lancer(adresse) {
  adresse = adresse.trim();
  if (!adresse) return;
  const n = ++jeton;
  clearTimeout(minuteur); demande++; fermer(); erreur(""); $("adresse").value = adresse; $("adresse").blur();
  $("attente-adresse").textContent = adresse;
  etape("adresse"); montrer("attente"); scrollTo(0, 0);
  try {
    const g = await M.geocoder(adresse);
    if (n !== jeton) return;
    if (g) { $("attente-adresse").textContent = g.label; approcher(g); }
    const saisie = { usage: "habitation" };
    const r = await M.eligibilite(adresse, saisie, { etape: k => { if (n === jeton) etape(k); } });
    if (n !== jeton) return;
    if (r.erreur) { retour(); return erreur(`${r.erreur}. Vérifiez l'orthographe ou choisissez une adresse proposée.`); }
    courant = { r, adresse, champs: { usage: "habitation", assure: "", annee: "", date: "", salaries: "", vv: "", cout: "" } };
    squelette(); remplir(); montrer("resultat"); dessiner(r); scrollTo(0, 0);
    $("res-adresse").focus({ preventScroll: true });
  } catch (err) {
    if (n !== jeton) return;
    console.error(err);
    retour(); erreur(`Une source publique n'a pas répondu (${err.message}). Réessayez dans un instant : aucune réponse n'est donnée sans ses données.`);
  }
}

// La réponse compare une date précise à la date d'approbation : l'année seule suffit, sauf l'année même d'un plan.
function anneeAmbigue(a) { return courant.r.plans_commune.some(p => p.date_approbation?.slice(0, 4) === a); }
function lireSaisie() {
  const c = courant.champs, num = v => v === "" || !Number.isFinite(Number(v)) || Number(v) < 0 ? null : Number(v);
  const annee = /^\d{4}$/.test(c.annee) ? c.annee : null;
  const date = !annee ? null : anneeAmbigue(annee) ? (c.date.slice(0, 4) === annee ? c.date : null) : `${annee}-01-01`;
  return { usage: c.usage, salaries: c.usage === "professionnel" ? num(c.salaries) : null, date_construction: date,
    assure_catnat: c.assure === "" ? null : c.assure === "1", valeur_venale: num(c.vv), cout_travaux: num(c.cout) };
}
let recalcul;
function majSaisie(e) {
  const n = e.target.name;
  if (!courant || !(n in courant.champs)) return;
  courant.champs[n] = e.target.value;
  if (n === "usage") $("bloc-sal").hidden = e.target.value !== "professionnel";
  if (n === "annee") $("bloc-date").hidden = !(/^\d{4}$/.test(e.target.value) && anneeAmbigue(e.target.value));
  clearTimeout(recalcul);
  recalcul = setTimeout(async () => {
    const j = jeton, c = courant;
    try {
      const r = await M.eligibilite(c.adresse, lireSaisie());
      if (j !== jeton || c !== courant || r.erreur) return;
      courant.r = r; remplir();
      $("annonce").textContent = `Réponse mise à jour : ${LIB_V[r.verdict]}`;
    } catch (err) { $("annonce").textContent = "La mise à jour a échoué : une source n'a pas répondu."; console.error(err); }
  }, 250);
}

// ---------------------------------------------------------------- résultat
const LIB_V = { probable: "Éligible probable", a_verifier: "À vérifier", non_eligible: "Non éligible", orientation_papi: "Orientation RVPAPI" };
const LIB_C = { eleve: ["Confiance élevée", 3], moyen: ["Confiance moyenne", 2], a_verifier: ["Confiance : à vérifier", 1] };
const LIB_M = { ETPPRN: "ETPPRN, travaux imposés par le PPRN", RVPAPI: "RVPAPI, réduction de la vulnérabilité dans un PAPI" };
const NOM_COND = { plan: "Plan", zone: "Zone", mesure: "Mesure", bien: "Bien", assurance: "Assurance", papi: "PAPI" };
const LIB_S = { ok: "remplie", ko: "non remplie", inconnu: "à confirmer" };
const LIB_FICHE = { a_relire: "fiche à relire, non validée", validee: "fiche validée", concordante: "fiche lue deux fois sans écart, non validée" };
const LIB_STATUT = { approuve: "approuvé", prescrit: "prescrit", anticipe: "appliqué par anticipation", abroge: "abrogé", inconnu: "statut inconnu" };
const LIB_TYPE = { interdiction: "interdiction", interdiction_stricte: "interdiction stricte", prescription: "prescription", prescription_hors_alea: "prescription hors aléa", inconnu: "type inconnu" };
const ORIG = { officielle: "zonage officiel", numerisee: "zonage numérisé", perimetre: "périmètre seul (PM1)", commune: "aucune carte publiée" };
const LIB_PIECE = { REGLEMENT_PPR: "Règlement", PLAN_ZONAGES_REGL: "Plan de zonage réglementaire", NOTE_PRESENTAT_PPR: "Note de présentation", ARRETE_APPROBATION: "Arrêté d'approbation" };
const nomZone = c => String(c).replace(/\bhac\b/i, "hachurée");
// Zone lue sur un plan PDF : couleur, puis code s'il apporte autre chose ; intitulé complet du plan à part.
const COULEUR_LUE = { bleu: "bleue", vert: "verte", violet: "violette" };
const propre = t => { t = String(t ?? "").trim(); return !t || t === "None" || t.includes("\ufffd") ? "" : t; };
const sansZone = t => t.replace(/^zone\s*:?\s*/i, "");
const codeLu = z => nomZone(sansZone(propre(z.code_zone)));
function couleurLue(z) {
  const f = propre(z.famille);
  return f ? (COULEUR_LUE[f] || f) + (z.hachuree ? " hachurée" : "") : "";
}
// Le code n'est affirmé que s'il vient de la légende du plan : une même couleur peut couvrir plusieurs zones.
function lectureLue(z) {
  const code = codeLu(z), couleur = couleurLue(z), legende = z.rattachement === "légende" && code;
  const nette = legende ? z.nette : z.nette_couleur ?? z.nette;
  const connu = !legende && nette && code && code.toLowerCase() !== couleur;
  return { titre: legende ? `zone ${code}, lue dans la légende` : couleur ? `zone de couleur ${couleur}` : "zone sans couleur reconnue",
    note: (connu ? `Le plan déclare « ${code} » pour cette couleur, il peut en compter d'autres. ` : "") + (nette ? "À confirmer sur la planche et dans le règlement." : "Limite de zone proche, lire la planche."),
    intitule: legende ? intituleLu(z) : "" };
}
function intituleLu(z) {
  const t = propre(z.nom_zone), mots = sansZone(t).toLowerCase(), f = propre(z.famille);
  return !t || t === z.code_zone || [f, COULEUR_LUE[f], codeLu(z).toLowerCase(), couleurLue(z)].includes(mots) ? "" : t;
}
const compte = (n, s, p = s + "s") => `${n} ${n > 1 ? p : s}`;

function squelette() {
  const { r } = courant, g = r.adresse, b = r.batiment;
  const precis = g.type === "housenumber" && g.score >= .6;
  $("resultat").innerHTML = `
    <div class="res-tete"><h1 id="res-adresse" tabindex="-1" style="outline:0">${esc(g.label)}</h1><button type="button" class="second" id="autre">Changer</button></div>
    ${precis ? "" : `<p class="avis"><b>Adresse approximative.</b> ${g.type === "housenumber" ? "Vérifiez que l'adresse trouvée est la bonne." : "Le numéro n'a pas été trouvé : la réponse porte sur un point de la rue ou de la commune, pas sur votre bâtiment."}</p>`}
    <div id="x-verdict"></div>
    <div id="x-numerisees"></div>
    <section class="bloc montant" id="bloc-montant"><h2>Aide possible</h2><div id="x-montant"></div>
      <div class="saisies"><div class="unite"><label for="cout">Coût des travaux</label><input id="cout" name="cout" type="number" min="0" step="any" inputmode="decimal" placeholder="selon devis"></div>
      <div class="unite"><label for="vv">Valeur vénale du bien</label><input id="vv" name="vv" type="number" min="0" step="any" inputmode="decimal" placeholder="prix estimé"></div></div>
      <div id="x-detail"></div></section>
    <section class="bloc"><h2>Les conditions</h2><ol class="conditions" id="x-conditions"></ol></section>
    <section class="bloc" id="x-reglement"></section>
    <section class="bloc demarche"><h2>Démarche</h2>
      <p>Déposez la demande auprès de la ${esc(r.contact)}, avec les devis, <b>avant de commencer les travaux</b>. Des travaux engagés sans demande ne sont pas financés (réponse ministérielle, JO du 5 mai 2026).</p>
      ${r.rappel ? `<p class="petit">${esc(r.rappel)}</p>` : ""}</section>
    <div class="plis" id="x-plis"></div>
    <div class="actions"><button type="button" class="second" id="copier">Copier le lien</button><button type="button" class="second" id="imprimer">Imprimer</button></div>
    <p class="petit" style="margin-top:16px;overflow-wrap:anywhere">INSEE ${esc(g.code_insee)} · ${b.source === "bdtopo" ? `BD TOPO ${esc(b.cleabs)}${b.rnb ? ` · RNB ${esc(b.rnb)}` : ""}${b.usage_bdtopo ? ` · ${esc(b.usage_bdtopo)}` : ""}` : "bâtiment non trouvé, point adresse"} · barème ${esc(r.bareme_version)}</p>
    <p class="petit" id="annonce" role="status"></p>`;
  // les lignes de conditions sont créées une fois : les champs gardent leur saisie et le curseur pendant les recalculs
  $("x-conditions").innerHTML = ["plan", "zone", "mesure", "bien", "assurance", "papi"].map(k => `<li id="c-${k}"><span class="puce"></span><div><h3>${NOM_COND[k]}<span></span></h3><p></p><p class="petit"></p>${SAISIES[k] || ""}</div></li>`).join("");
  $("autre").addEventListener("click", () => { retour(); $("adresse").select(); });
  $("imprimer").addEventListener("click", () => print());
  $("copier").addEventListener("click", async () => {
    const u = `${location.origin}${location.pathname}?adresse=${encodeURIComponent(g.label)}`;
    try { await navigator.clipboard.writeText(u); $("copier").textContent = "Lien copié"; } catch { prompt("Lien vers cette adresse", u); }
    setTimeout(() => { if ($("copier")) $("copier").textContent = "Copier le lien"; }, 2500);
  });
}
$("resultat").addEventListener("input", majSaisie);

const radio = (nom, v, t, coche) => `<label><input type="radio" name="${nom}" value="${v}"${coche ? " checked" : ""}>${t}</label>`;
const SAISIES = {
  bien: `<div class="saisies"><div class="tout" role="radiogroup" aria-label="Usage du bien"><span class="etiquette">Usage du bien</span><div class="choix">${radio("usage", "habitation", "Habitation", true)}${radio("usage", "mixte", "Mixte")}${radio("usage", "professionnel", "Professionnel")}</div></div>
    <div><label for="annee">Année de construction</label><input id="annee" name="annee" inputmode="numeric" maxlength="4" pattern="\\d{4}" placeholder="ex. 1975"></div>
    <div id="bloc-sal" hidden><label for="salaries">Nombre de salariés</label><input id="salaries" name="salaries" type="number" min="0" step="1" inputmode="numeric"></div>
    <div class="tout" id="bloc-date" hidden><label for="date">Date exacte : un plan a été approuvé cette année-là</label><input id="date" name="date" type="date"></div></div>`,
  assurance: `<div class="saisies"><div class="tout" role="radiogroup" aria-label="Garantie CatNat"><span class="etiquette">Votre contrat comprend-il la garantie CatNat ?</span><div class="choix">${radio("assure", "1", "Oui")}${radio("assure", "0", "Non")}${radio("assure", "", "Je ne sais pas", true)}</div></div></div>`,
};

function phraseVerdict(r) {
  const n = r.conditions.filter(c => c.statut === "inconnu").length, ko = r.conditions.find(c => c.statut === "ko");
  if (r.verdict === "probable") return "Les cinq conditions sont réunies d'après les données disponibles et vos réponses.";
  if (r.verdict === "a_verifier") return `${n} condition${n > 1 ? "s" : ""} sur ${r.conditions.length} ${n > 1 ? "restent" : "reste"} à confirmer.`;
  if (r.verdict === "orientation_papi") return "L'ETPPRN ne s'applique pas. Un PAPI couvre la commune : un diagnostic peut ouvrir droit au RVPAPI.";
  return ko ? `${ko.detail}.` : "Aucune mesure du fonds Barnier identifiée.";
}

function remplir() {
  const { r } = courant;
  const [lc, nc] = LIB_C[r.confiance] || ["Confiance inconnue", 0];
  const ic = { probable: "ok", non_eligible: "ko", orientation_papi: "fleche" }[r.verdict] || "inconnu";
  $("x-verdict").innerHTML = `<div class="verdict ${esc(r.verdict)}"><h2>${icone(ic)}${esc(LIB_V[r.verdict] || r.verdict)}</h2><p>${esc(phraseVerdict(r))}</p>
    <div class="jauge"><span aria-hidden="true">${[1, 2, 3].map(i => `<i class="${i <= nc ? "on" : ""}"></i>`).join("")}</span><b>${esc(lc)}</b>${r.raisons_confiance.length ? `<ul>${r.raisons_confiance.map(x => `<li>${esc(maj(x))}</li>`).join("")}</ul>` : ""}</div></div>`;

  // zones lues par couleur sur les planches PDF : information seule, jamais dans le verdict
  const lues = new Map();
  // un zonage officiel du même plan, rattaché sans doute, prévaut : la lecture du PDF n'est alors pas montrée
  const deduit = r.raisons_confiance.some(x => x.startsWith("zonage publié sous un autre identifiant"));
  const officiels = new Set(deduit ? [] : r.zones.filter(z => z.origine === "officielle").map(z => z.id_gaspar));
  for (const z of r.carte.zones_numerisees || []) {
    if (officiels.has(z.id_gaspar)) continue;
    const k = `${z.id_gaspar}/${lectureLue(z).titre}`, v = lues.get(k);
    if (!v || (z.part_surface || 0) > (v.part_surface || 0)) lues.set(k, z);
  }
  $("x-numerisees").innerHTML = lues.size ? `<div class="lecture-pdf">${[...lues.values()].map(z => ({ z, l: lectureLue(z) })).map(({ z, l }) => `<div><h3>Lecture du plan PDF : ${esc(l.titre)}</h3>
    <p class="petit">${esc(l.note)}${l.intitule ? ` Légende du plan : « ${esc(l.intitule)} ».` : ""} ${esc(z.plan)}${z.page ? `, page ${esc(z.page)}` : ""}${z.erreur_m != null ? `, calée à ${nb(Math.round(z.erreur_m * 10) / 10)} m près` : ""}.</p></div>`).join("")}
    ${r.carte.plans_pdf?.length ? `<button type="button" class="texte" id="voir-planche">Voir la planche sur la carte</button>` : ""}</div>` : "";
  $("voir-planche")?.addEventListener("click", () => { afficherPdf(true); $("cadre-carte").scrollIntoView({ block: "nearest" }); });

  $("bloc-montant").hidden = r.mesure === "aucune";
  if (r.mesure !== "aucune") {
    const aide = r.aide_estimee, cout = r.saisie.cout_travaux, sur = r.verdict === "probable";
    $("x-montant").innerHTML = `<p class="petit" style="margin-bottom:8px">${esc(LIB_M[r.mesure] || r.mesure)}</p>
      <p class="somme">${sur ? "" : "<small>jusqu'à </small>"}${aide != null ? `<span class="insecable">${eur(aide)}</span>` : `<span class="insecable">${pc(r.taux)}</span> <small>du coût</small>`}</p>
      ${aide != null && cout ? `<div class="partage" aria-hidden="true"><i style="width:${(aide / cout * 100).toFixed(1)}%"></i><i style="flex:1"></i></div>` : ""}
      <p class="petit">${aide != null ? `${sur ? "Aide estimée" : "Si les conditions à confirmer le sont"}, pour ${eur(cout)} de travaux.` : "Indiquez le coût des travaux pour obtenir un montant."}</p>`;
    $("x-detail").innerHTML = `<dl class="lignes"><div><dt>Taux</dt><dd>${pc(r.taux)}</dd></div>
      <div><dt>Plafond${r.plafond_limitant ? " atteint" : ""}</dt><dd>${r.plafond_limitant ? `${esc(r.plafond_limitant)}` : r.plafond_eur != null ? eur(r.plafond_eur) : "selon la valeur vénale"}</dd></div>
      ${aide != null ? `<div><dt>Reste à charge</dt><dd>${eur(r.reste_a_charge)}</dd></div>` : ""}</dl>`;
  }

  for (const k of Object.keys(NOM_COND)) {
    const li = $("c-" + k), c = r.conditions.find(x => x.nom === k);
    li.hidden = !c;
    if (!c) continue;
    li.className = c.statut;
    li.querySelector(".puce").innerHTML = icone(c.statut);
    li.querySelector("h3 span").textContent = LIB_S[c.statut];
    const [detail, source] = li.querySelectorAll("p");
    detail.textContent = c.detail; source.textContent = `Source : ${c.source}`;
  }

  const extrait = (c, url) => `<div class="extrait">${c.mesure ? `<h3>${esc(maj(c.mesure.replaceAll("_", " ")))}</h3>` : ""}<blockquote>${esc(c.phrase)}</blockquote><cite>${url ? lien(`${url}#page=${c.page}`, c.fichier || "règlement") : esc(c.fichier)}, page ${esc(c.page)}</cite></div>`;
  $("x-reglement").innerHTML = `<h2>Ce que dit le règlement</h2>
    ${r.extraits.length ? r.extraits.map(c => extrait(c, c.url)).join("")
    : r.reglement_plan?.length ? "" : `<p class="petit">${r.zones.some(z => z.fiche_statut) ? "Aucun extrait : aucune mesure obligatoire repérée pour ce type de bien." : r.zones.length ? "Le règlement de la zone n'a pas encore été lu." : "Aucune zone réglementaire sous le bâtiment, donc aucun règlement à citer."}</p>`}
    ${(r.reglement_plan || []).map(p => `<h3 style="margin-top:18px">${esc(p.plan)} : zone du bâtiment non publiée</h3>
      ${p.extraits.length ? `<p class="petit" style="margin-bottom:14px">Le règlement impose ces mesures dans au moins une zone du plan. Elles ne s'appliquent que si le bâtiment est dans la zone concernée : la DDT(M) le confirme.</p>${p.extraits.map(c => extrait(c, p.url)).join("")}`
      : `<p class="petit">Aucune mesure obligatoire pour ce type de bien n'a été repérée par la lecture automatisée du ${p.url ? lien(p.url, "règlement") : "règlement"} ; à confirmer.</p>`}`).join("")}`;

  const zones = r.zones.map(z => `<div class="item"><h3>${esc(maj(nomZone(z.zone)))}${z.type !== "inconnu" ? `, ${esc(LIB_TYPE[z.type] || z.type)}` : ""}</h3>
    <p>${esc(z.plan)} (${esc(z.id_gaspar)})</p>
    ${["perimetre", "commune"].includes(z.origine) ? "" : `<p>${pc(z.part_surface)} de l'emprise${z.distance_limite_m ? `, à ${nb(Math.round(z.distance_limite_m))} m de la limite` : z.distance_limite_m === 0 ? ", à cheval sur la limite" : ""}</p>`}
    <p>${esc(maj(ORIG[z.origine] || z.origine))}${/^https?:/.test(z.source || "") ? `, ${lien(z.source, "source")}` : z.source ? `, <span title="${esc(z.source)}">${esc(z.source.replace(/, couche .*/, ""))}</span>` : ""}</p>
    <p>${[z.reglement_copie ? lien(z.reglement_copie, "règlement (Géorisques)") : z.reglement ? (z.reglement_mort ? "règlement : lien de la DDT hors service" : lien(z.reglement, "règlement")) : "", z.fiche_statut ? esc(LIB_FICHE[z.fiche_statut] || z.fiche_statut.replaceAll("_", " ")) : "règlement pas encore lu"].filter(Boolean).join(" · ")}</p></div>`).join("");
  const plans = r.plans_commune.map(p => `<div class="item"><h3>${esc(p.libelle)}</h3><p>${esc(maj(LIB_STATUT[p.statut] || p.statut))}${p.date_approbation ? ` le ${dfr(p.date_approbation)}` : ""}${p.aleas.length ? ` · ${esc(p.aleas.join(", "))}` : ""}</p><p>${esc(p.type_plan)} · ${esc(p.id_gaspar)}</p>${p.pieces?.length ? `<ul class="pieces">${p.pieces.map(d => `<li>${lien(d.url, (d.libelle || "").replace(/^[\d\/\s]+/, "") || LIB_PIECE[d.type] || "Pièce du plan")}</li>`).join("")}</ul>` : ""}</div>`).join("");
  const pieces = r.servitudes.map(s => `<div class="item"><h3>Servitude ${esc(s.suptype.toUpperCase())}</h3><p>${esc(s.nom || s.id_gaspar || "")}</p><p>${s.fichier ? lien(`https://www.geoportail-urbanisme.gouv.fr/document/by-id/${encodeURIComponent(s.gpu_doc_id)}`, "Pièces au Géoportail de l'urbanisme") : "Sans pièce publiée"}</p></div>`).join("");
  const papis = r.papis.map(p => `<div class="item"><h3>${esc(p.libelle)}</h3><p>${esc(p.risques.join(", "))}</p></div>`).join("");
  const pli = (k, t, n, c, vide) => `<details data-k="${k}"${ouverts.has(k) ? " open" : ""}><summary>${t}<span>${n}</span></summary><div style="padding-bottom:14px">${c || `<p class="petit">${vide}</p>`}</div></details>`;
  const ouverts = new Set([...$("x-plis").querySelectorAll("details[open]")].map(d => d.dataset.k));
  $("x-plis").innerHTML = pli("zones", "Zones sous le bâtiment", r.zones.length, zones, "Aucune zone réglementaire publiée sous le bâtiment.")
    + pli("plans", "Plans de la commune (GASPAR)", r.plans_commune.length, plans, "Aucun PPRN recensé sur la commune.")
    + pli("pieces", "Servitudes PM1 et PM3", r.servitudes.length, pieces, "Aucune servitude PM1 ou PM3 publiée au point.")
    + pli("papi", "PAPI", r.papis.length, papis, "Aucun PAPI sur la commune.");
}

// ---------------------------------------------------------------- carte
const tactile = matchMedia("(pointer: coarse)").matches;
const tuile = (couche, fmt) => `https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&LAYER=${couche}&STYLE=normal&TILEMATRIXSET=PM&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}&FORMAT=${fmt}`;
// Au doigt, un glissement fait défiler la page ; deux doigts déplacent la carte. « Agrandir » rend le glissement à un doigt.
const carte = L.map("carte", { scrollWheelZoom: false, dragging: !tactile, maxZoom: 20, minZoom: 3, zoomSnap: .25, zoomControl: !tactile });
carte.attributionControl.setPrefix(false);
const fonds = {
  plan: L.tileLayer(tuile("GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2", "image/png"), { maxZoom: 20, maxNativeZoom: 19, attribution: "© IGN" }),
  photo: L.tileLayer(tuile("ORTHOIMAGERY.ORTHOPHOTOS", "image/jpeg"), { maxZoom: 20, maxNativeZoom: 19, attribution: "© IGN" }),
};
const METROPOLE = [[41.3, -5.2], [51.1, 9.6]];
const cadrerFrance = () => carte.fitBounds(METROPOLE, { paddingTopLeft: [14, 14], paddingBottomRight: [14, 150], animate: false });
cadrerFrance();
let couche = L.layerGroup().addTo(carte), deps = null;

const classe = p => p <= 0 ? 0 : p < .25 ? 1 : p < .5 ? 2 : p < .8 ? 3 : 4;
const LEG_COUV = `<div class="degrade" aria-hidden="true">${[0, 1, 2, 3, 4].map(i => `<i class="k${i}"></i>`).join("")}</div><div class="bornes"><span>0 %</span><span>jusqu'à 100 %</span></div>`;
let couvData = null;
const lireCouverture = () => couvData ||= Promise.all([json("donnees/couverture.json"), json("lib/departements.json")]).then(([c, g]) => {
  const par = new Map(c.departements.map(d => [d.departement, d]));
  const noms = new Map(g.features.map(f => [f.properties.c, f.properties.n]));
  noms.set("978", "Saint-Martin");
  return { c, g, par, noms };
});

function vueFrance() {
  couche.clearLayers();
  Object.values(fonds).forEach(f => f.remove());
  $("outils").hidden = true; $("plan-pdf").hidden = true; $("cadre-carte").classList.remove("avec-pdf"); plein(false);
  $("legende-titre").textContent = "Zonage réglementaire disponible";
  $("legende-corps").innerHTML = LEG_COUV + `<p class="petit" style="margin-top:6px">Part des communes à plan approuvé, par département. Outre-mer : voir <a href="#couverture">Couverture</a>.</p>`;
  cadrerFrance();
  lireCouverture().then(({ g, par }) => {
    if (courant || !$("attente").hidden) return;
    deps ||= L.geoJSON(g, {
      style: f => ({ className: "c" + classe(par.get(f.properties.c)?.part || 0), color: "var(--papier)", weight: 1, fillOpacity: 1 }),
      onEachFeature: (f, l) => {
        const d = par.get(f.properties.c);
        l.bindTooltip(`<b>${esc(f.properties.n)}</b><br>${d ? `${nb(d.communes_zonage_disponible)} commune${d.communes_zonage_disponible > 1 ? "s" : ""} sur ${nb(d.communes_plan_approuve)}` : "aucun plan approuvé"}`, { sticky: true });
        l.on("click", () => carte.fitBounds(l.getBounds(), { maxZoom: 8 }));
      },
    });
    couche.addLayer(deps);
  }).catch(console.error);
}
function fond(k) {
  for (const [n, f] of Object.entries(fonds)) n === k ? f.addTo(carte) : f.remove();
  $("fond-plan").setAttribute("aria-pressed", k === "plan"); $("fond-photo").setAttribute("aria-pressed", k === "photo");
}
$("fond-plan").addEventListener("click", () => fond("plan"));
$("fond-photo").addEventListener("click", () => fond("photo"));
function plein(oui) {
  document.documentElement.classList.toggle("plein", oui);
  $("agrandir").setAttribute("aria-pressed", oui); $("agrandir").textContent = oui ? "Réduire" : "Agrandir";
  if (tactile) carte.dragging[oui ? "enable" : "disable"]();
  carte.scrollWheelZoom[oui ? "enable" : "disable"]();
  carte.invalidateSize();
}
$("agrandir").addEventListener("click", () => plein(!document.documentElement.classList.contains("plein")));
addEventListener("keydown", e => { if (e.key === "Escape" && document.documentElement.classList.contains("plein")) plein(false); });

function approcher(g) {
  couche.clearLayers(); fond("plan"); $("outils").hidden = true; $("plan-pdf").hidden = true; $("cadre-carte").classList.remove("avec-pdf");
  $("legende-titre").textContent = "Légende";
  $("legende-corps").innerHTML = `<p class="petit">Zones en cours de lecture.</p>`;
  L.circleMarker([g.lat, g.lon], { radius: 8, color: "#12201c", weight: 3, fillColor: "#fff", fillOpacity: 1 }).addTo(couche);
  carte.setView([g.lat, g.lon], 16, { animate: false });
}

// Couleurs de zone : celle du nom (rouge, bleue…) sinon celle du type. Deux zones de même couleur reçoivent deux nuances.
const NUANCES = {
  rouge: ["#cf3732", "#8f1d1f", "#e8776d"], bleu: ["#3575d8", "#173f8f", "#7fb0f2"], jaune: ["#e3b11c", "#a97b00", "#f2d36b"],
  orange: ["#e07a1f", "#a84f06", "#f3ab6b"], vert: ["#2f9a4d", "#17602b", "#86c996"], violet: ["#7a4bb5", "#4b2680", "#b194dc"], gris: ["#7d8682", "#535c58", "#a9b1ad"],
};
const TEINTE_TYPE = { interdiction: "rouge", interdiction_stricte: "rouge", prescription: "bleu", prescription_hors_alea: "jaune" };
function teinte(code, type) {
  const c = String(code).toLowerCase();
  for (const [t, rx] of [["rouge", /rouge/], ["bleu", /bleu/], ["jaune", /jaune/], ["orange", /orange/], ["vert", /vert/], ["violet", /viol/]]) if (rx.test(c)) return t;
  return TEINTE_TYPE[type] || "gris";
}
function styles(zones) {
  const vus = {}, out = new Map();
  for (const z of zones) {
    const code = String(z.code_zone);
    if (out.has(code)) continue;
    const crue = /^q\s?\d+/i.test(code), hach = /\bhac|hachur/i.test(code), t = teinte(code, z.type);
    if (crue) { const n = vus.crue = (vus.crue ?? -1) + 1; out.set(code, { couleur: NUANCES[t][n % 2 ? 0 : 1], crue: true, tirets: n % 2 ? "1 6" : "9 5" }); continue; }
    if (hach) { out.set(code, { couleur: NUANCES[t][0], hach: true, motif: `h-${t}` }); continue; }
    const i = vus[t] = (vus[t] ?? -1) + 1;
    out.set(code, { couleur: NUANCES[t][i % 3], tirets: i >= 3 ? "6 3" : null });
  }
  return out;
}
const motif = (id, c) => `<pattern id="${id}" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="8" height="8" fill="${c}" opacity=".18"/><rect width="3" height="8" fill="${c}"/></pattern>`;
const vignette = (s, id) => `<svg viewBox="0 0 22 16" aria-hidden="true">${s.hach ? `<defs>${motif("l" + id, s.couleur)}</defs>` : ""}<rect x="1" y="1" width="20" height="14" rx="2" fill="${s.hach ? `url(#l${id})` : s.couleur}" fill-opacity="${s.crue ? .06 : s.hach ? .8 : .4}" stroke="${s.couleur}" stroke-width="2" ${s.tirets ? `stroke-dasharray="${s.crue ? (s.tirets === "1 6" ? "1 3.5" : "5 3") : s.tirets}"` : ""}/></svg>`;

const opaciteZone = s => s.crue ? .05 : s.hach ? .7 : .36;
function dessiner(r) {
  couche.clearLayers();
  $("outils").hidden = false; fond("plan");
  const aire = z => { try { return turf.area(turf.feature(z.geom)); } catch { return 0; } };
  const zones = r.carte.zones.map(z => ({ ...z, aire: aire(z) })).sort((a, b) => b.aire - a.aire);
  const st = styles(zones);
  const gz = L.geoJSON({ type: "FeatureCollection", features: zones.map(({ geom, ...p }) => ({ type: "Feature", geometry: geom, properties: p })) }, {
    style: f => { const s = st.get(String(f.properties.code_zone));
      return { color: s.couleur, weight: s.crue ? 2.5 : 1.5, dashArray: s.tirets, fillColor: s.hach ? `url(#${s.motif})` : s.couleur, fillOpacity: opaciteZone(s) }; },
    onEachFeature: (f, l) => l.bindTooltip(`<b>${esc(maj(nomZone(f.properties.code_zone)))}</b><br>${esc(f.properties.plan)}`, { sticky: true }),
  }).addTo(couche);
  const svg = document.querySelector("#carte .leaflet-overlay-pane svg");
  const hach = [...st.values()].filter(s => s.hach);
  if (svg && hach.length) {
    svg.querySelector("defs")?.remove();
    const d = document.createElementNS("http://www.w3.org/2000/svg", "defs");
    d.innerHTML = [...new Map(hach.map(s => [s.motif, s])).values()].map(s => motif(s.motif, s.couleur)).join("");
    svg.prepend(d);
  }
  const bat = L.geoJSON(r.batiment.geom, { style: { color: "#0c1513", weight: 3, fillColor: "#fff", fillOpacity: .75 } }).bindTooltip("Le bâtiment").addTo(couche);
  carte.fitBounds(bat.getBounds(), { maxZoom: 18, padding: [70, 70], animate: false });

  // planches PDF calées, quand le moteur en fournit : { titre, image, bornes, erreur_m, url, page }
  const planches = (r.carte.plans_pdf || []).filter(p => p.image && p.bornes);
  const calques = planches.map(p => L.imageOverlay(p.image, p.bornes, { opacity: .8, className: "planche", alt: p.titre || "Plan PDF" }));

  // La légende suit l'ordre des zones sous le bâtiment, puis les zones voisines.
  const part = new Map();
  for (const z of r.zones) if (z.type !== undefined) part.set(z.zone, Math.max(part.get(z.zone) || 0, z.part_surface));
  const codes = [...st.keys()].sort((a, b) => (part.get(b) || 0) - (part.get(a) || 0) || a.localeCompare(b, "fr", { numeric: true }));
  $("legende-titre").textContent = codes.length ? "Zones réglementaires" : "Légende";
  $("legende-corps").innerHTML = `<ul>${codes.map((c, i) => `<li class="${part.has(c) ? "" : "hors"}">${vignette(st.get(c), i)}<span>${esc(maj(nomZone(c)))}</span><small>${part.has(c) ? `${pc(part.get(c))} du bâti` : "à côté"}</small></li>`).join("")}
    <li><svg viewBox="0 0 22 16" aria-hidden="true"><rect x="2" y="2" width="18" height="12" fill="#fff" stroke="#0c1513" stroke-width="3"/></svg><span>Bâtiment</span><small></small></li></ul>
    ${codes.length ? "" : `<p class="petit" style="margin-top:8px">Aucune zone publiée dans ce secteur.</p>`}
    ${tactile ? `<p class="petit" style="margin-top:8px">Deux doigts pour déplacer la carte.</p>` : ""}`;
  $("legende").open = innerWidth >= 700;

  // Le PDF d'origine se lit seul : les zones vectorielles ne gardent que leur contour quand il est affiché.
  const titre = p => {
    const t = (p.titre || "").replace(/,? page \d+$/, "").replace(/ du \d{2}\/\d{2}\/\d{4}$/, "").replace(/^Plan de zonages réglementaires (?=\S)/, "") || "Plan de zonage réglementaire";
    return p.page ? `${t}, page ${p.page}` : t;
  };
  $("plan-pdf").innerHTML = planches.length ? `<label for="opacite">Opacité du plan PDF</label><input type="range" id="opacite" min="10" max="100" value="80">
    <details${innerWidth >= 700 ? " open" : ""}><summary>Source et précision</summary>${planches.map(p => `<p class="petit">${p.url ? lien(p.page ? `${p.url}#page=${p.page}` : p.url, titre(p)) : esc(titre(p))}${p.erreur_m != null ? `, calé à ${nb(Math.round(p.erreur_m * 10) / 10)} m près` : ""}</p>`).join("")}
    <p class="petit">Pour lire la zone soi-même : ce plan ne change pas la réponse.</p></details>` : "";
  $("fond-pdf").hidden = !planches.length;
  afficherPdf = oui => {
    for (const c of calques) { if (oui) { c.setOpacity($("opacite").value / 100); c.addTo(couche); } else couche.removeLayer(c); }
    gz.setStyle(f => ({ fillOpacity: oui ? 0 : opaciteZone(st.get(String(f.properties.code_zone))) }));
    $("fond-pdf").setAttribute("aria-pressed", oui); $("plan-pdf").hidden = !oui;
    $("cadre-carte").classList.toggle("avec-pdf", oui);
  };
  afficherPdf(false);
  if (planches.length) $("opacite").addEventListener("input", e => calques.forEach(c => c.setOpacity(e.target.value / 100)));
}
let afficherPdf = () => {};
$("fond-pdf").addEventListener("click", () => afficherPdf($("fond-pdf").getAttribute("aria-pressed") !== "true"));

// ---------------------------------------------------------------- couverture nationale
let couvFait = false;
async function couverture() {
  if (couvFait) return;
  couvFait = true;
  let d;
  try { d = await lireCouverture(); } catch (e) { couvFait = false; couvData = null; $("couv").innerHTML = `<h1>Couverture nationale</h1><p class="avis ko">Les données de couverture n'ont pas pu être chargées. Rechargez la page.</p>`; return; }
  const { c, g, par, noms } = d, s = c.synthese;
  const nom = k => noms.get(k) || k;
  // métropole en projection locale, outre-mer en encarts à échelle propre
  const L0 = 46.5 * Math.PI / 180, W = 620, k = W / ((9.7 + 5.3) * Math.cos(L0));
  const metro = ([x, y]) => [(x + 5.3) * Math.cos(L0) * k, (51.2 - y) * k];
  const H = (51.2 - 41.3) * k;
  const chemin = (geom, pr) => (geom.type === "Polygon" ? [geom.coordinates] : geom.coordinates).flat().map(a => "M" + a.map(p => pr(p).map(v => v.toFixed(1)).join(" ")).join("L") + "Z").join("");
  const trace = (f, pr) => { const x = par.get(f.properties.c); return `<path tabindex="-1" data-d="${esc(f.properties.c)}" class="c${classe(x?.part || 0)}" d="${chemin(f.geometry, pr)}"><title>${esc(f.properties.n)}</title></path>`; };
  const drom = g.features.filter(f => f.properties.c.length === 3).sort((a, b) => a.properties.c.localeCompare(b.properties.c));
  const larg = W / Math.max(drom.length, 1);
  const encarts = drom.map((f, i) => {
    const b = turf.bbox(f), cs = Math.cos((b[1] + b[3]) / 2 * Math.PI / 180), e = Math.min((larg - 24) / ((b[2] - b[0]) * cs), 84 / (b[3] - b[1]));
    const dx = i * larg + (larg - (b[2] - b[0]) * cs * e) / 2, dy = H + 20 + (84 - (b[3] - b[1]) * e) / 2;
    return trace(f, ([x, y]) => [dx + (x - b[0]) * cs * e, dy + (b[3] - y) * e]) + `<text x="${i * larg + larg / 2}" y="${H + 126}" text-anchor="middle">${esc(nom(f.properties.c))}</text>`;
  }).join("");
  $("couv").innerHTML = `
    <h1>${pc(s.part_communes)} des communes à plan approuvé ont un zonage exploitable</h1>
    <p class="chapo">${nb(s.communes_avec_plan_approuve_hors_RGA)} communes sont couvertes par un PPRN approuvé (hors argiles) ; ${nb(s.dont_avec_zonage)} disposent d'un zonage réglementaire publié en données ouvertes ou numérisé. Ailleurs, la réponse s'arrête au périmètre du plan et reste « à vérifier ».</p>
    <div class="cles">
      <div><b>${nb(s.plans_gaspar)}</b><span>PPRN recensés dans GASPAR</span></div>
      <div><b>${nb(s.plans_avec_fiche)}</b><span>plans dont le règlement est lu</span></div>
      <div><b>${nb(s.zones)}</b><span>zones réglementaires disponibles</span></div>
      <div><b>${nb(s.departements_couverts_a_plus_de_80pc)}</b><span>départements couverts à plus de 80 %</span></div>
    </div>
    <section><h2>Zonage disponible par département</h2><div class="france">
      <figure><svg viewBox="0 0 ${W} ${Math.round(H + 134)}" role="img" aria-label="Carte de France : part des communes à plan approuvé avec un zonage, par département. Les valeurs sont dans le tableau.">${g.features.filter(f => f.properties.c.length === 2).map(f => trace(f, metro)).join("")}${encarts}</svg>
        <div style="max-width:320px;margin-top:14px"><div class="degrade" aria-hidden="true">${[0, 1, 2, 3, 4].map(i => `<i class="k${i}"></i>`).join("")}</div><div class="bornes" style="display:grid;grid-template-columns:repeat(5,1fr)"><span>0 %</span><span>&lt; 25</span><span>25–49</span><span>50–79</span><span>80 et +</span></div></div></figure>
      <div><div class="dep-vu" id="dep-vu" aria-live="polite"><b>Choisissez un département</b><span class="petit">sur la carte ou dans le tableau</span></div>
        <label for="dep-q">Chercher un département</label><input id="dep-q" type="search" placeholder="Nom ou numéro">
        <div class="table" tabindex="0" aria-label="Tableau des départements"><table><thead><tr><th>Département</th><th class="n">Communes</th><th class="n">Part</th></tr></thead><tbody id="dep-l"></tbody></table></div></div>
    </div><p class="petit" style="margin-top:14px">Communes avec zonage sur communes à plan approuvé, hors argiles. Mise à jour : ${esc(c.date)}.</p></section>`;
  const plat = t => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  const liste = () => {
    const q = plat($("dep-q").value.trim());
    const l = [...c.departements].filter(x => !q || plat(nom(x.departement)).includes(q) || x.departement.toLowerCase().startsWith(q)).sort((a, b) => b.part - a.part || a.departement.localeCompare(b.departement));
    $("dep-l").innerHTML = l.map(x => `<tr data-d="${esc(x.departement)}" style="cursor:pointer"><td>${esc(x.departement)} ${esc(nom(x.departement))}</td><td class="n">${nb(x.communes_zonage_disponible)} / ${nb(x.communes_plan_approuve)}</td><td class="n">${pc(x.part)}</td></tr>`).join("") || `<tr><td colspan="3">Aucun département à ce nom.</td></tr>`;
    if (l.length === 1) voir(l[0].departement);
  };
  const voir = code => {
    const x = par.get(code);
    $("dep-vu").innerHTML = `<b>${esc(nom(code))} (${esc(code)})</b>${x ? `${pc(x.part)} : ${nb(x.communes_zonage_disponible)} commune${x.communes_zonage_disponible > 1 ? "s" : ""} sur ${nb(x.communes_plan_approuve)}` : "Aucun plan approuvé recensé"}`;
    $("couv").querySelectorAll("path.vu").forEach(p => p.classList.remove("vu"));
    const p = $("couv").querySelector(`path[data-d="${CSS.escape(code)}"]`);
    if (p) { p.classList.add("vu"); p.parentNode.insertBefore(p, p.parentNode.querySelector("text")); }
  };
  for (const ev of ["click", "pointerover"]) $("couv").addEventListener(ev, e => {
    const p = e.target.closest(ev === "click" ? "[data-d]" : "path[data-d]");
    if (p && !p.classList.contains("vu")) voir(p.dataset.d);
  });
  $("dep-q").addEventListener("input", liste);
  liste();
}

// ---------------------------------------------------------------- méthode et barème
$("etapes").innerHTML = ETAPES.map(([, t, q, s]) => `<li><div><h3>${esc(t)}</h3><p>${esc(q)}</p><p class="petit">${esc(s)}</p></div></li>`).join("");
$("glossaire").innerHTML = GLOSSAIRE.map(([t, d]) => `<dt>${esc(t)}</dt><dd>${esc(d)}</dd>`).join("");
const bareme = json("donnees/bareme.json");
bareme.then(b => {
  const e = b.mesures.ETPPRN;
  $("bareme-court").innerHTML = `<div><b>${pc(e.habitation.taux)}</b>du coût pour une habitation, ${eur(e.habitation.plafond_eur)} au plus</div><div><b>${pc(e.professionnel.taux)}</b>pour une activité de moins de ${b.seuil_salaries} salariés</div>`;
}).catch(console.error);
let methFait = false;
async function methode() {
  if (methFait) return;
  methFait = true;
  const b = await bareme;
  const lignes = Object.entries(b.mesures).flatMap(([m, u]) => ["habitation", "mixte", "professionnel"].filter(k => u[k]).map(k =>
    `<tr><td>${esc(m)}, ${esc(k)}</td><td class="n">${pc(u[k].taux)}</td><td class="n">${[u[k].plafond_eur && eur(u[k].plafond_eur), u[k].plafond_part_vv && pc(u[k].plafond_part_vv) + " VV"].filter(Boolean).join("<br>") || "—"}</td></tr>`));
  $("bareme").innerHTML = `<div class="table" style="max-height:none;max-width:720px"><table><thead><tr><th>Aide et usage</th><th class="n">Taux</th><th class="n">Plafonds</th></tr></thead><tbody>${lignes.join("")}</tbody></table></div>
    <p class="petit" style="margin-top:10px;overflow-wrap:anywhere">VV : valeur vénale. Le plafond le plus bas s'applique. Version du ${dfr(b.version)} · ${(b.source || []).map(x => /^https?:/.test(x) ? lien(x, "ministère de la Transition écologique") : esc(x)).join(" · ")}</p>`;
}

vueFrance();
vue();
const q = new URLSearchParams(location.search).get("adresse");
if (q) lancer(q);
