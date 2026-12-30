// Moteur du simulateur fonds Barnier, exécuté dans le navigateur.
// Même chaîne que le paquet Python `barnier` (pipeline.py, croisement.py, regles.py) :
// adresse -> bâtiment -> plans -> zones -> fiches -> règles ETPPRN puis RVPAPI, avec niveau de confiance.
// Dépendances globales : turf (@turf/turf 7) et flatgeobuf (flatgeobuf-geojson 3).

export const SOURCES = {
  geocodage: "https://data.geopf.fr/geocodage/search",
  georisques: "https://georisques.gouv.fr/api/v1",
  apicarto: "https://apicarto.ign.fr/api/gpu",
  wfs: "https://data.geopf.fr/wfs/ows",
};

const ORDRE_CONFIANCE = ["a_verifier", "moyen", "eleve"];
const FICHES_SURES = ["validee", "concordante"];   // seules ces fiches peuvent conclure à l'absence d'obligation
export const CIBLES = {
  habitation: ["particuliers", "tous"],
  mixte: ["particuliers", "activites", "tous"],
  professionnel: ["activites", "tous"],
};
const FAMILLES = { "PPRN-I": "inond", "PPRN-L": "littoral", "PPRN-Mvt": "mvt", "PPRN-IF": "feu", "PPRN-Av": "avalanche",
  "PPRN-S": "seisme", "PPRN-RGA": "argile", "PPRN-Multi": "multi" };
const MOTS_FAMILLE = { inond: /ppri|inond|crue/, littoral: /pprl|littoral|submersion|marin/, mvt: /pprmt|mvt|mouvement|glissement|eboul/,
  feu: /pprif|incendie|feu|forest/, avalanche: /avalanche/, seisme: /seisme|sism/, argile: /argile|rga|retrait/ };

// ---------------------------------------------------------------- accès réseau
const cache = new Map();
async function getJSON(url, params = {}, essais = 3) {
  const u = new URL(url);
  for (const [k, v] of Object.entries(params)) u.searchParams.set(k, v);
  const cle = u.toString();
  if (cache.has(cle)) return cache.get(cle);
  let err;
  for (let i = 0; i < essais; i++) {
    try {
      const r = await fetch(cle);
      if (r.status === 404) { cache.set(cle, {}); return {}; }
      if (!r.ok) throw new Error(`${u.host} : HTTP ${r.status}`);
      const d = await r.json();
      cache.set(cle, d);
      return d;
    } catch (e) { err = e; await new Promise(res => setTimeout(res, 400 * (i + 1))); }
  }
  throw err;
}

// ---------------------------------------------------------------- étape 0 : adresse (BAN)
export async function geocoder(adresse) {
  const d = await getJSON(SOURCES.geocodage, { q: adresse, limit: 1 });
  const f = d.features?.[0];
  if (!f) return null;
  const p = f.properties, [lon, lat] = f.geometry.coordinates;
  return { label: p.label, score: p.score, lon, lat, code_insee: p.citycode, commune: p.city, type: p.type };
}

export async function suggestions(q) {
  if (q.trim().length < 4) return [];
  const d = await getJSON(SOURCES.geocodage, { q, limit: 6, autocomplete: 1 });
  return (d.features || []).map(f => f.properties.label);
}

// ---------------------------------------------------------------- étape 1 : recensement GASPAR
const dateFr = s => {
  if (!s) return null;
  let m = /^(\d{2})\/(\d{2})\/(\d{4})/.exec(s);
  if (m) return `${m[3]}-${m[2]}-${m[1]}`;
  m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s);
  return m ? m[0] : null;
};

export async function plansCommune(insee) {
  let out = [], page = 1;
  for (;;) {
    const d = await getJSON(`${SOURCES.georisques}/gaspar/pprn`, { codeInsee: insee, page, page_size: 50 });
    out = out.concat(d.content || []);
    if (page >= (d.totalPages || 1)) return out;
    page++;
  }
}

export async function planPourCommune(idGaspar, insee) {
  const d = await getJSON(`${SOURCES.georisques}/gaspar/pprn/${idGaspar}`);
  let statut = "inconnu", approb = null;
  const aleas = new Set();
  for (const c of d.communes || []) {
    if (c.codeInsee !== insee) continue;
    for (const a of c.aleas || []) {
      aleas.add(a.libelle || "");
      if (a.dateAbrog || a.dateAnnulation || a.dateDeprescription) { if (statut !== "approuve") statut = "abroge"; continue; }
      if (a.dateApprobation) { statut = "approuve"; approb = dateFr(a.dateApprobation) || approb; }
      else if (a.dateAppliAnt && statut !== "approuve") statut = "anticipe";
      else if (a.datePrescription && !["approuve", "anticipe"].includes(statut)) statut = "prescrit";
    }
  }
  return { id_gaspar: idGaspar, libelle: d.libPpr || idGaspar, type_plan: d.modeleProcedure || "",
    aleas: [...aleas].sort(), statut, date_approbation: approb };
}

export async function papisCommune(insee) {
  const d = await getJSON(`${SOURCES.georisques}/gaspar/papi`, { code_insee: insee });
  return (d.data || []).map(p => ({ code: p.code_national_papi, libelle: p.libelle_papi,
    risques: (p.liste_libelle_risque || []).map(r => r.libelle_risque_long || ""),
    date_labellisation: p.date_labellisation, date_fin_realisation: p.date_fin_realisation }));
}

// ---------------------------------------------------------------- étape 2 : pièces (GPU, servitudes PM1/PM3)
export async function servitudesAuPoint(lon, lat) {
  const geom = JSON.stringify({ type: "Point", coordinates: [lon, lat] });
  const d = await getJSON(`${SOURCES.apicarto}/generateur-sup-s`, { geom });
  return (d.features || []).map(f => f.properties).filter(p => ["pm1", "pm3"].includes((p.suptype || "").toLowerCase()))
    .map(p => ({ suptype: p.suptype, gpu_doc_id: p.gpu_doc_id, fichier: p.fichier, id_gaspar: p.id_gaspar,
      nom: p.nomsuplitt, partition: p.partition }));
}

// ---------------------------------------------------------------- WFS Géoplateforme
async function wfs(typename, bbox = null, count = 5000) {
  const params = { SERVICE: "WFS", VERSION: "2.0.0", REQUEST: "GetFeature", TYPENAMES: typename,
    OUTPUTFORMAT: "application/json", SRSNAME: "EPSG:4326", COUNT: count };
  if (bbox) { const [x0, y0, x1, y1] = bbox; params.BBOX = `${y0},${x0},${y1},${x1},urn:ogc:def:crs:EPSG::4326`; }
  return (await getJSON(SOURCES.wfs, params)).features || [];
}

export async function batimentsAutour(lon, lat, r = 0.0004) {
  const fs = await wfs("BDTOPO_V3:batiment", [lon - r, lat - r, lon + r, lat + r], 200);
  return fs.filter(f => f.geometry).map(f => ({ geom: f.geometry, cleabs: f.properties.cleabs,
    rnb: f.properties.identifiants_rnb, usage: f.properties.usage_1, date_creation: f.properties.date_creation,
    hauteur: f.properties.hauteur, nb_logements: f.properties.nombre_de_logements }));
}

// Couches CNIG publiées sur la Géoplateforme (zonage officiel), interrogées en direct autour du bâtiment.
// La correspondance identifiant GASPAR -> couche est recalculée par scripts/exporter_donnees_site.py
// (le GetCapabilities complet de la Géoplateforme pèse plusieurs mégaoctets).
export async function zonageOfficiel(base, idGaspar, bbox) {
  const couches = await charger(base, "couches_cnig.json");
  const nom = couches?.[idGaspar];
  if (!nom) return [];
  return (await wfs(nom, bbox)).filter(f => f.geometry).map(f => ({
    code_zone: f.properties.codezone, typereg: f.properties.typereg, nom: f.properties.nom,
    geom: f.geometry, source: `Géoplateforme, couche ${nom}`, origine: "officielle" }));
}

// ---------------------------------------------------------------- zonages publiés par les DDT (moisson) et numérisés
export async function zonesMoissonnees(base, dep, bbox) {
  const fgb = globalThis.flatgeobuf;
  const out = [];
  const dispo = await charger(base, "zonages/index.json");
  if (!dispo?.includes(dep)) return out;
  const url = `${base}/zonages/${dep}.fgb`;
  // source et jeu de données dans une table à part (champ src) ; anciens fichiers : champs source et jeu sur chaque zone
  const sources = await charger(base, `zonages/${dep}.sources.json`) || [];
  try {
    const it = fgb.deserialize(url, { minX: bbox[0], minY: bbox[1], maxX: bbox[2], maxY: bbox[3] });
    for await (const f of it) {
      const p = f.properties;
      const t = v => (v === null || v === undefined || v === "" || v === "nan" || v === "None") ? null : String(v).trim() || null;
      out.push({ code_zone: t(p.codezone) || t(p.nom) || "zone sans code", typereg: t(p.typereg), nom: t(p.nom), id_gaspar: t(p.id_gaspar),
        urlfic: t(p.urlfic), jeu: t(p.jeu ?? sources[p.src]?.jeu), source: t(p.source ?? sources[p.src]?.source), origine: t(p.origine) || "officielle",
        erreur_m: Number(p.erreur_m) || 0, geom: f.geometry });
    }
  } catch (e) {
    throw new Error(`Lecture du zonage du département ${dep} impossible : ${e.message}`);
  }
  return out;
}

// ---------------------------------------------------------------- étape 7 : croisement bâtiment / zones
export function choisirBatiment(lon, lat, bats, toleranceM = 15) {
  const T = globalThis.turf, p = T.point([lon, lat]);
  let best = null, dmin = toleranceM;
  for (const b of bats) {
    if (T.booleanPointInPolygon(p, b.geom)) {
      if (b.usage !== "Annexe") return { ...b, distance_m: 0 };
      best = { ...b, distance_m: 0 }; dmin = 0;
    }
    const d = distancePointPolygone(p, b.geom);
    if (d < dmin) { best = { ...b, distance_m: d }; dmin = d; }
  }
  return best;
}

function distancePointPolygone(p, geom) {
  const T = globalThis.turf;
  let d = Infinity;
  for (const l of T.flatten(T.polygonToLine(T.feature(geom))).features)
    d = Math.min(d, T.pointToLineDistance(p, l, { units: "meters" }));
  return d;
}

function polygones(geom) {
  if (!geom) return [];
  if (geom.type === "Polygon") return [geom.coordinates];
  if (geom.type === "MultiPolygon") return geom.coordinates;
  if (geom.type === "GeometryCollection") return geom.geometries.flatMap(polygones);
  return [];
}

// Marge à la limite d'un aplat numérisé au-delà de laquelle la lecture de la planche est dite nette.
export const MARGE_NUMERISEE_M = 10;

export function zonesDuBatiment(emprise, zones) {
  const T = globalThis.turf;
  const fe = T.feature(emprise), aire = T.area(fe), bb = T.bbox(fe);
  const out = [];
  for (const z of zones) {
    const zb = T.bbox(T.feature(z.geom));
    if (zb[0] > bb[2] || zb[2] < bb[0] || zb[1] > bb[3] || zb[3] < bb[1]) continue;
    let inter = null;
    try { inter = T.intersect(T.featureCollection([fe, T.feature(z.geom)])); } catch { inter = null; }
    if (!inter) continue;
    const part = aire > 0 ? T.area(inter) / aire : 1;
    if (part <= 0) continue;
    // distance de l'emprise à la limite de zone la plus proche (0 si le bâtiment est à cheval)
    let dist = Infinity;
    const anneaux = polygones(z.geom).flat();
    const sommets = polygones(emprise).flat().flat();
    for (const a of anneaux) {
      const l = T.lineString(a);
      if (part < 0.9999) { dist = 0; break; }
      for (const s of sommets) dist = Math.min(dist, T.pointToLineDistance(T.point(s), l, { units: "meters" }));
    }
    const { geom, ...reste } = z;
    out.push({ ...reste, part_surface: Math.round(Math.min(part, 1) * 1e4) / 1e4,
      distance_limite_m: Number.isFinite(dist) ? Math.round(dist * 100) / 100 : null });
  }
  return out.sort((a, b) => b.part_surface - a.part_surface);
}

// ---------------------------------------------------------------- jointure : zones moissonnées -> plans GASPAR
function familleZone(z) {
  const t = ["jeu", "nom_doc", "id_gaspar", "source"].map(k => z[k] || "").join(" ").toLowerCase()
    .normalize("NFD").replace(/[\u0300-\u036f]/g, "");
  for (const [fam, rx] of Object.entries(MOTS_FAMILLE)) if (rx.test(t)) return fam;
  return null;
}

export function rattacher(zs, plans, supAuPoint) {
  const parId = Object.fromEntries(plans.map(p => [p.id_gaspar, p]));
  const out = {};
  let ambigu = false;
  for (const z of zs) {
    if (z.id_gaspar && parId[z.id_gaspar]) { (out[z.id_gaspar] ||= []).push(z); continue; }
    const fam = familleZone(z);
    const compatibles = ps => ps.filter(p => fam === null || [fam, "multi"].includes(FAMILLES[p.type_plan]));
    let cand = compatibles([...supAuPoint].filter(i => parId[i]).map(i => parId[i]));
    if (!cand.length) cand = compatibles(plans.filter(p => p.statut === "approuve"));
    if (!cand.length) continue;
    if (cand.length > 1) {
      ambigu = true;
      cand.sort((a, b) => (b.date_approbation || "").localeCompare(a.date_approbation || ""));
    }
    (out[cand[0].id_gaspar] ||= []).push({ ...z, rattachement: "deduit" });
  }
  return { parPlan: out, ambigu };
}

// ---------------------------------------------------------------- étape 8 : règles ETPPRN puis RVPAPI
function typeZone(ref, typereg, code) {
  code = String(code ?? "");
  if (typereg && ref.types_zone[typereg]) return ref.types_zone[typereg];
  for (const [couleur, t] of Object.entries(ref.couleurs_zone)) if (code.toLowerCase().includes(couleur)) return t;
  return "inconnu";
}

const fmtEur = v => Math.round(v).toLocaleString("fr-FR").replace(/\u202f|\u00a0/g, " ");
const pct = v => `${Math.round(v * 100)} %`;
const dateAff = iso => iso ? iso.split("-").reverse().join("/") : "date inconnue";

export function montant(bareme, mesure, bien) {
  const b = bareme.mesures[mesure][bien.usage];
  const out = { taux: b.taux, plafond_eur: null, aide_estimee: null, reste_a_charge: null, plafond_limitant: null };
  const plafonds = [];
  if (b.plafond_eur) plafonds.push([b.plafond_eur, `${fmtEur(b.plafond_eur)} € par bien`]);
  if (b.plafond_part_vv && bien.valeur_venale) plafonds.push([b.plafond_part_vv * bien.valeur_venale, `${pct(b.plafond_part_vv)} de la valeur vénale`]);
  if (plafonds.length) out.plafond_eur = Math.min(...plafonds.map(p => p[0]));
  if (bien.cout_travaux) {
    let aide = b.taux * bien.cout_travaux, limite = null;
    for (const [v, nom] of plafonds) if (v < aide) { aide = v; limite = nom; }
    Object.assign(out, { aide_estimee: Math.round(aide * 100) / 100, reste_a_charge: Math.round((bien.cout_travaux - aide) * 100) / 100, plafond_limitant: limite });
  }
  return out;
}

const C = (nom, statut, detail, source) => ({ nom, statut, detail, source });
const obligatoires = f => (f?.prescriptions || []).filter(p => p.modalite === "obligatoire");

export function conditionsEtpprn(bareme, z, bien) {
  const p = z.plan, cs = [];
  let exclus = p.aleas.filter(a => /argile|retrait|tassement/i.test(a));
  if (p.type_plan === "PPRN-RGA") exclus = p.aleas.length ? p.aleas : ["retrait-gonflement des argiles"];
  if (p.statut === "inconnu") cs.push(C("plan", "inconnu", `${p.libelle} : statut introuvable pour cette commune (commune fusionnée ?)`, "GASPAR"));
  else if (p.statut !== "approuve") cs.push(C("plan", "ko", `${p.libelle} : statut « ${p.statut} », un plan approuvé est requis`, "GASPAR"));
  else if (exclus.length && exclus.length >= p.aleas.length) cs.push(C("plan", "ko", "Le retrait-gonflement des argiles n'ouvre pas l'ETPPRN", "GASPAR"));
  else cs.push(C("plan", "ok", `${p.libelle}, approuvé le ${dateAff(p.date_approbation)}`, "GASPAR"));

  const f = z.fiche;
  if (!f) cs.push(C("zone", "inconnu", `Zone ${z.code_zone} : règlement pas encore lu`, "zonage"));
  else if (((f.zones_exclues || []).includes(z.code_zone) || f.aucune_obligation) && !FICHES_SURES.includes(f.statut))
    cs.push(C("zone", "inconnu", `Zone ${z.code_zone} : aucune mesure obligatoire repérée par la lecture automatique, à confirmer`, "zonage, fiche"));
  else if ((f.zones_exclues || []).includes(z.code_zone) || f.aucune_obligation) cs.push(C("zone", "ko", `Zone ${z.code_zone} : aucune mesure imposée sur l'existant`, "zonage, fiche"));
  else if (!FICHES_SURES.includes(f.statut)) cs.push(C("zone", "inconnu", `Zone ${z.code_zone} (${z.type_zone}) : la lecture automatisée du règlement repère des mesures imposées sur l'existant, à confirmer`, "zonage, fiche"));
  else cs.push(C("zone", "ok", `Zone ${z.code_zone} (${z.type_zone}) : le règlement impose des mesures sur l'existant`, "zonage, fiche"));

  if (!f) cs.push(C("mesure", "inconnu", "Fiche absente", "fiche"));
  else {
    const cibles = CIBLES[bien.usage];
    const obl = obligatoires(f).filter(m => cibles.includes(m.cible));
    const tropLong = obl.filter(m => m.delai_ans && m.delai_ans > bareme.delai_max_ans);
    if (!obl.length && !FICHES_SURES.includes(f.statut)) cs.push(C("mesure", "inconnu", "Aucune mesure obligatoire repérée pour ce type de bien par la lecture automatique, à confirmer", "fiche"));
    else if (!obl.length) cs.push(C("mesure", "ko", "Aucune mesure obligatoire pour ce type de bien (les mesures recommandées n'ouvrent pas l'ETPPRN)", "fiche"));
    else if (tropLong.length) cs.push(C("mesure", "inconnu", "Délai supérieur à 5 ans : fiche à relire", "fiche"));
    else {
      const noms = [...new Set(obl.map(m => m.mesure.replaceAll("_", " ")))].sort().join(", ");
      const delais = obl.map(m => m.delai_ans).filter(Boolean);
      const delai = delais.length ? Math.min(...delais) : null;
      const txt = `Obligatoire : ${noms}` + (delai ? ` ; délai ${delai} ans` : "");
      if (FICHES_SURES.includes(f.statut)) cs.push(C("mesure", "ok", txt, "fiche"));
      else cs.push(C("mesure", "inconnu", txt + " (lecture automatisée, à confirmer)", "fiche"));
    }
  }

  if (bien.usage === "professionnel" && bien.salaries == null) cs.push(C("bien", "inconnu", "Nombre de salariés à préciser (moins de 20 requis)", "déclaratif"));
  else if (bien.usage === "professionnel" && bien.salaries >= bareme.seuil_salaries) cs.push(C("bien", "ko", `${bien.salaries} salariés : 20 ou plus, non éligible`, "déclaratif"));
  else if (bien.date_construction && p.date_approbation && bien.date_construction >= p.date_approbation) cs.push(C("bien", "ko", "Construit après l'approbation du plan", "BD TOPO, déclaratif"));
  else if (!bien.date_construction || !p.date_approbation) cs.push(C("bien", "inconnu", `Usage ${bien.usage} ; antériorité au plan à confirmer`, "BD TOPO, déclaratif"));
  else cs.push(C("bien", "ok", `Usage ${bien.usage}, existant à l'approbation`, "BD TOPO, déclaratif"));

  if (bien.assure_catnat == null) cs.push(C("assurance", "inconnu", "Contrat incluant la garantie catastrophes naturelles à confirmer", "déclaratif"));
  else if (bien.assure_catnat) cs.push(C("assurance", "ok", "Contrat avec garantie CatNat", "déclaratif"));
  else cs.push(C("assurance", "ko", "Sans garantie CatNat, pas d'aide", "déclaratif"));
  return cs;
}

export function confiance(z, bien, desaccord, limiteCritique = false) {
  const raisons = [];
  if (z.origine_geometrie === "perimetre") raisons.push("seul le périmètre du plan est connu, pas la zone");
  if (z.origine_geometrie === "commune") raisons.push("plan approuvé sur la commune sans carte publiée : couverture du bâtiment inconnue");
  if (!z.fiche) raisons.push("règlement de la zone pas encore lu");
  if (desaccord) raisons.push("les sources publiques ne concordent pas");
  if (z.rattachement === "deduit") raisons.push("zonage publié sous un autre identifiant GASPAR (plan peut-être révisé depuis) : rattaché par la servitude et le type de risque");
  let niveau;
  if (raisons.length) niveau = "a_verifier";
  else if (z.origine_geometrie === "officielle" && z.fiche.statut === "validee") niveau = "eleve";
  else if (["validee", "concordante"].includes(z.fiche.statut)) {
    niveau = "moyen";
    raisons.push(z.origine_geometrie === "numerisee" ? "zonage numérisé" : "fiche lue deux fois sans écart, pas encore validée");
  } else { niveau = "a_verifier"; raisons.push("fiche du règlement en attente de relecture"); }
  if (limiteCritique) { niveau = "a_verifier"; raisons.push("bâtiment à cheval : une partie seulement est dans une zone soumise à obligations"); }
  if (bien.source_emprise === "ban_point") {
    niveau = ORDRE_CONFIANCE[Math.max(0, ORDRE_CONFIANCE.indexOf(niveau) - 1)];
    raisons.push("emprise du bâtiment inconnue : point adresse");
  }
  return [niveau, raisons];
}

const verdictDe = cs => cs.some(c => c.statut === "ko") ? "non_eligible" : cs.some(c => c.statut === "inconnu") ? "a_verifier" : "probable";

export function evaluer(bareme, bien, zones, papis = [], desaccord = false, contact = null) {
  if (!CIBLES[bien.usage]) throw new Error(`usage inconnu : ${bien.usage}`);
  const rang = { probable: 0, a_verifier: 1, non_eligible: 2 };
  const cand = zones.map(z => { const cs = conditionsEtpprn(bareme, z, bien); return { z, cs, v: verdictDe(cs) }; })
    .sort((a, b) => rang[a.v] - rang[b.v] || b.z.part_surface - a.z.part_surface);
  const zonesOut = zones.map(z => ({ id_gaspar: z.plan.id_gaspar, plan: z.plan.libelle, zone: z.code_zone, type: z.type_zone,
    part_surface: Math.round(z.part_surface * 1000) / 1000, distance_limite_m: z.distance_limite_m, origine: z.origine_geometrie,
    source: z.source || null, reglement: z.urlfic || null, fiche_statut: z.fiche?.statut || null }));
  const commun = { bareme_version: bareme.version, rappel: bareme.rappel, zones: zonesOut, contact };

  if (cand.length && cand[0].v !== "non_eligible") {
    let { z, cs, v } = cand[0];
    const couverture = Math.max(...cand.filter(c => c.v === v).map(c => c.z.part_surface));
    const memes = [...new Set(cand.filter(c => c.v === v).map(c => c.z.code_zone))].sort();
    if (memes.length > 1) cs = cs.map(c => c.nom === "zone" && c.statut === "ok" ? { ...c, detail: `Zones ${memes.join(", ")} : le règlement impose des mesures sur l'existant` } : c);
    const cibles = CIBLES[bien.usage];
    const extraits = obligatoires(z.fiche).filter(p => p.citation && cibles.includes(p.cible)).map(p => p.citation);
    if (z.fiche?.citation_aucune) extraits.push(z.fiche.citation_aucune);
    let [niveau, raisons] = confiance(z, bien, desaccord, couverture < 0.999);
    if (v === "a_verifier" && !z.fiche) niveau = "a_verifier";
    return { mesure: "ETPPRN", verdict: v, confiance: niveau, conditions: cs, raisons_confiance: raisons, extraits, ...commun, ...montant(bareme, "ETPPRN", bien) };
  }

  let cs = cand.length ? cand[0].cs : [C("plan", "ko", "Aucun PPRN ne couvre le bâtiment", "GASPAR, zonage")];
  const papiInond = papis.filter(p => p.risques.join(" ").toLowerCase().includes("inondation"));
  if (papiInond.length) {
    const p = papiInond[0];
    cs = cs.concat([C("papi", "ok", `${p.libelle} : diagnostic de vulnérabilité auprès du porteur du PAPI, travaux issus du diagnostic (inondation uniquement)`, "GASPAR")]);
    const [niveau, raisons] = cand.length ? confiance(cand[0].z, bien, desaccord) : ["moyen", []];
    return { mesure: "RVPAPI", verdict: "orientation_papi", confiance: niveau, conditions: cs, raisons_confiance: raisons, extraits: [], ...commun, ...montant(bareme, "RVPAPI", bien) };
  }
  const [niveau, raisons] = cand.length ? confiance(cand[0].z, bien, desaccord) : ["moyen", ["bâtiment hors des zones et périmètres publiés des plans de la commune"]];
  return { mesure: "aucune", verdict: "non_eligible", confiance: niveau, conditions: cs, raisons_confiance: raisons, extraits: [], ...commun,
    taux: null, plafond_eur: null, aide_estimee: null, reste_a_charge: null, plafond_limitant: null };
}

// ---------------------------------------------------------------- chaîne complète
const donnees = {};
async function charger(base, nom) {
  if (!(nom in donnees)) {
    const r = await fetch(`${base}/${nom}`);
    donnees[nom] = r.ok ? await r.json() : null;
  }
  return donnees[nom];
}

// fiches écartées à la relecture : la zone redevient « règlement à relire »
const ficheUtilisable = f => f && !["rejetee", "a_corriger"].includes(f.statut) ? f : null;

export function departement(insee) {
  return insee.startsWith("97") ? insee.slice(0, 3) : insee.slice(0, 2);
}

export async function eligibilite(adresse, saisie = {}, { base = "donnees", etape = () => {} } = {}) {
  const T = globalThis.turf;
  const [bareme, ref, indexFiches] = await Promise.all([charger(base, "bareme.json"), charger(base, "referentiel.json"), charger(base, "fiches/index.json")]);
  etape("adresse");
  const geo = await geocoder(adresse);
  if (!geo) return { erreur: "Adresse introuvable dans la Base adresse nationale" };
  const { lon, lat, code_insee: insee } = geo;

  etape("batiment");
  const bat = choisirBatiment(lon, lat, await batimentsAutour(lon, lat));
  const emprise = bat ? bat.geom : T.circle([lon, lat], 3, { units: "meters", steps: 16 }).geometry;
  const bien = { usage: saisie.usage || "habitation", salaries: saisie.salaries ?? null, date_construction: saisie.date_construction || null,
    assure_catnat: saisie.assure_catnat ?? null, valeur_venale: saisie.valeur_venale || null, cout_travaux: saisie.cout_travaux || null,
    id_rnb: bat?.rnb || null, source_emprise: bat ? "bdtopo" : "ban_point" };

  etape("plans");
  const [bruts, supListe, papis] = await Promise.all([plansCommune(insee), servitudesAuPoint(lon, lat), papisCommune(insee)]);
  const plans = await Promise.all(bruts.map(p => planPourCommune(p.idGaspar, insee)));
  const supPubliee = Object.fromEntries(bruts.map(p => [p.idGaspar, !!p.supExists]));
  const sup = Object.fromEntries(supListe.filter(s => s.id_gaspar).map(s => [s.id_gaspar, s]));
  let desaccord = Object.keys(sup).some(i => !plans.find(p => p.id_gaspar === i));

  etape("zones");
  const bb = T.bbox(T.buffer(T.feature(emprise), 5, { units: "meters" }));
  const cadre = T.bbox(T.buffer(T.point([lon, lat]), 120, { units: "meters" }));
  const moiss = await zonesMoissonnees(base, departement(insee), cadre);
  const proches = moiss.filter(z => { const b = T.bbox(T.feature(z.geom)); return !(b[0] > bb[2] || b[2] < bb[0] || b[1] > bb[3] || b[3] < bb[1]); });
  const { parPlan, ambigu } = rattacher(proches, plans, new Set(Object.keys(sup)));
  desaccord = desaccord || ambigu;

  const zones = [], carte = [];
  const fichesPlan = {};
  for (const plan of plans) {
    let brut = await zonageOfficiel(base, plan.id_gaspar, cadre);
    if (!brut.length && parPlan[plan.id_gaspar]) brut = parPlan[plan.id_gaspar];
    if (brut.length) {
      if (indexFiches?.[plan.id_gaspar] && !fichesPlan[plan.id_gaspar]) {
        const fp = await charger(base, `fiches/${plan.id_gaspar}.json`);
        for (const f of Object.values(fp || {})) {
          const url = f.source?.url || null;
          for (const c of [...(f.prescriptions || []).map(p => p.citation), f.citation_aucune]) if (c && url) c.url = url;
        }
        fichesPlan[plan.id_gaspar] = fp;
      }
      for (const z of zonesDuBatiment(emprise, brut)) {
        const code = String(z.code_zone);
        zones.push({ plan, code_zone: code, type_zone: typeZone(ref, z.typereg, code), part_surface: z.part_surface,
          distance_limite_m: z.distance_limite_m, origine_geometrie: z.origine === "numerisee" ? "numerisee" : "officielle",
          erreur_calage_m: z.erreur_m || 0, source: z.source, urlfic: z.urlfic, rattachement: z.rattachement || "identifiant", fiche: ficheUtilisable(fichesPlan[plan.id_gaspar]?.[code]) });
      }
      carte.push(...brut.filter(z => z.origine !== "officielle" || true).map(z => ({ geom: z.geom, code_zone: z.code_zone,
        type: typeZone(ref, z.typereg, z.code_zone), plan: plan.libelle, origine: z.origine })));
    } else if (sup[plan.id_gaspar]) {
      zones.push({ plan, code_zone: "(zone inconnue)", type_zone: "inconnu", part_surface: 1, distance_limite_m: null, origine_geometrie: "perimetre" });
    } else if (plan.statut === "approuve" && !supPubliee[plan.id_gaspar]) {
      zones.push({ plan, code_zone: "(périmètre non publié)", type_zone: "inconnu", part_surface: 1, distance_limite_m: null, origine_geometrie: "commune" });
    }
  }
  // zones moissonnées proches non rattachées à un plan de la commune : affichées, pas utilisées
  etape("regles");
  const rep = evaluer(bareme, bien, zones, papis, desaccord, `DDT(M) du département ${departement(insee)}`);
  // Zone du bâtiment inconnue : ce que le règlement du plan impose dans au moins une de ses zones (information seule)
  const reglementPlan = [];
  for (const z of zones.filter(z => ["perimetre", "commune"].includes(z.origine_geometrie))) {
    if (!indexFiches?.[z.plan.id_gaspar]?.zones?.includes("*")) continue;
    const fp = await charger(base, `fiches/${z.plan.id_gaspar}.json`);
    const f = ficheUtilisable(fp?.["*"]);
    if (!f) continue;
    const cibles = CIBLES[bien.usage];
    reglementPlan.push({ plan: z.plan.libelle, id_gaspar: z.plan.id_gaspar, url: f.source?.url || null, fichier: f.source?.fichier || null,
      statut: f.statut, extraits: obligatoires(f).filter(p => p.citation && cibles.includes(p.cible)).map(p => ({ ...p.citation, mesure: p.mesure })) });
  }
  rep.reglement_plan = reglementPlan;
  const morts = new Set((await charger(base, "liens_morts.json")) || []);
  // Pièces Géorisques vérifiées de chaque plan ; copie du règlement quand le lien publié par la DDT ne répond plus
  const [indexPieces, indexPlanches] = await Promise.all([charger(base, "pieces/index.json"), charger(base, "planches/index.json")]);
  for (const plan of plans) {
    plan.pieces = indexPieces?.includes(plan.id_gaspar) ? (await charger(base, `pieces/${plan.id_gaspar}.json`)) || [] : [];
  }
  for (const z of rep.zones) {
    z.reglement_mort = !!(z.reglement && morts.has(z.reglement));
    const copie = (plans.find(p => p.id_gaspar === z.id_gaspar)?.pieces || []).find(p => p.type === "REGLEMENT_PPR");
    if (copie && (z.reglement_mort || !z.reglement)) z.reglement_copie = copie.url;
  }
  // Planches du plan de zonage PDF calées sur le cadastre, qui couvrent le bâtiment : lecture de la zone par l'utilisateur
  const plansPdf = [];
  for (const plan of plans) {
    if (!indexPlanches?.includes(plan.id_gaspar)) continue;
    for (const pl of (await charger(base, `planches/${plan.id_gaspar}.json`)) || []) {
      const [[s, o], [n, e]] = pl.bornes;
      if (lat >= s && lat <= n && lon >= o && lon <= e) plansPdf.push({ ...pl, plan: plan.libelle, id_gaspar: plan.id_gaspar });
    }
  }
  // Zones numérisées depuis ces planches (aplats de couleur rattachés aux zones déclarées dans GASPAR). Lecture d'aide
  // seulement : elle ne change jamais la réponse. Elle n'est dite « nette » que si l'emprise est entièrement dans
  // l'aplat et à plus de MARGE_NUMERISEE_M de sa limite (seuil fixé par la mesure contre les zonages officiels).
  const lectures = [];
  const indexNum = plansPdf.length ? await charger(base, "numerisees/index.json") : null;
  for (const id of new Set(plansPdf.map(p => p.id_gaspar))) {
    if (!indexNum?.includes(id)) continue;
    const fc = await charger(base, `numerisees/${id}.json`);
    const images = new Set(plansPdf.filter(p => p.id_gaspar === id).map(p => p.image));
    const zs = (fc?.features || []).filter(f => images.has(f.properties.image)).map(f => ({ ...f.properties, geom: f.geometry }));
    for (const z of zonesDuBatiment(emprise, zs)) {
      // loin de toute limite : couleur sûre ; code de zone sûr seulement s'il est lu dans la légende du plan
      // (par la seule couleur, GASPAR ne déclare souvent qu'une partie des zones de même couleur)
      const loin = z.part_surface >= 0.9999 && (z.distance_limite_m ?? 0) >= MARGE_NUMERISEE_M;
      lectures.push({ ...z, plan: plans.find(p => p.id_gaspar === id)?.libelle, id_gaspar: id,
        nette_couleur: loin, nette: loin && z.rattachement === "légende" });
    }
  }
  return { ...rep, adresse: geo, saisie,
    batiment: { source: bien.source_emprise, rnb: bien.id_rnb, cleabs: bat?.cleabs || null, usage_bdtopo: bat?.usage || null,
      date_creation: bat?.date_creation || null, geom: emprise },
    plans_commune: plans, servitudes: supListe, papis,
    carte: { centre: [lon, lat], zones: carte, plans_pdf: plansPdf, zones_numerisees: lectures } };
}
