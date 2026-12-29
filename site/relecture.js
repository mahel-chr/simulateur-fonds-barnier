const $ = id => document.getElementById(id);
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const maj = t => t ? t[0].toUpperCase() + t.slice(1) : "";
const plat = t => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const nb = v => v.toLocaleString("fr-FR");
const LIB = { a_relire: "À relire", validee: "Validée", concordante: "Lue deux fois sans écart", rejetee: "Fausse", a_corriger: "À corriger" };
const CIBLE = { particuliers: "particuliers", activites: "activités", collectivites: "collectivités", tous: "tous les biens" };
const nomZone = z => z === "*" ? "Ensemble du plan" : z.replace(/\bhac\b/i, "hachurée");
const PILOTE = "53DREAL20200001", MAX_PLANS = 80;

// décisions gardées dans le navigateur
const CLE = "relecture-fiches-v1";
let decisions = {};
try { decisions = JSON.parse(localStorage.getItem(CLE) || "{}"); $("qui").value = localStorage.getItem(CLE + "-qui") || ""; } catch { decisions = {}; }
const ecrire = (k, v) => { try { localStorage.setItem(k, v); } catch { /* navigation privée */ } };
$("qui").addEventListener("input", () => { ecrire(CLE + "-qui", $("qui").value); $("qui").removeAttribute("aria-invalid"); });

let index = {}, noms = {}, items = [], avecObl = new Set(), courant = null, debut = 0;
const plans = {};
async function plan(gid) {
  if (!plans[gid]) { const r = await fetch(`donnees/fiches/${gid}.json`); if (!r.ok) throw new Error(`HTTP ${r.status}`); plans[gid] = await r.json(); }
  return plans[gid];
}
const statut = it => decisions[it.cle]?.decision || plans[it.gid]?.[it.zone]?.statut || (index[it.gid].statuts.length === 1 ? index[it.gid].statuts[0] : "a_relire");

function selection() {
  const f = document.querySelector("[name=filtre]:checked").value, q = plat($("cherche").value.trim());
  return items.filter(it => (!q || it.texte.includes(q) || (/^(\d{1,3}|2[ab])$/.test(q) && it.texte.startsWith(q)))
    && (f === "prio" ? avecObl.has(it.cle) && !decisions[it.cle] && statut(it) !== "validee"
      : f === "a_relire" ? statut(it) === "a_relire" : f === "faites" ? !!decisions[it.cle] : true));
}
function liste() {
  const l = selection(), par = new Map();
  for (const it of l) par.has(it.gid) ? par.get(it.gid).push(it) : par.set(it.gid, [it]);
  $("liste").innerHTML = [...par].slice(0, MAX_PLANS).map(([gid, zs]) => `<div class="plan"><b>${esc(noms[gid] || gid)}</b>${noms[gid] ? `<span class="petit">${esc(gid)}</span>` : ""}
    <div class="zones">${zs.map(it => `<button type="button" class="${esc(statut(it))}" data-cle="${esc(it.cle)}" aria-current="${it.cle === courant}" title="${esc(LIB[statut(it)] || statut(it))}">${esc(maj(nomZone(it.zone)))}</button>`).join("")}</div></div>`).join("")
    + (par.size > MAX_PLANS ? `<p class="petit" style="padding:14px 0">${nb(par.size - MAX_PLANS)} autres plans : précisez la recherche.</p>` : "")
    || `<p class="vide">Aucune fiche ne correspond.</p>`;
  const n = Object.keys(decisions).length;
  $("compte").textContent = `${nb(l.length)} fiche${l.length > 1 ? "s" : ""} affichée${l.length > 1 ? "s" : ""} sur ${nb(items.length)}. ${n ? `${n} décision${n > 1 ? "s" : ""} à exporter.` : "Aucune décision à exporter."}`;
  $("exporter").disabled = !n;
  $("exporter").textContent = n ? `Exporter (${n})` : "Exporter";
}
$("filtre").addEventListener("change", liste);
$("cherche").addEventListener("input", liste);
$("liste").addEventListener("click", e => { const b = e.target.closest("[data-cle]"); if (b) ouvrir(b.dataset.cle); });

async function ouvrir(cle, message = "") {
  courant = cle; debut = Date.now();
  const it = items.find(i => i.cle === cle), { gid, zone } = it;
  document.body.classList.add("fiche-ouverte");
  let f;
  try { f = (await plan(gid))[zone]; if (!f) throw new Error("zone absente"); }
  catch { if (courant === cle) $("fiche").innerHTML = `<button type="button" class="texte" id="revenir">Retour à la liste</button><p class="avis ko">La fiche n'a pas pu être chargée. Réessayez.</p>`; return; }
  if (courant !== cle) return;
  const url = /^https?:\/\//.test(f.source?.url || "") ? f.source.url : null, d = decisions[cle];
  const page = p => url ? `<a href="${esc(url)}#page=${esc(p)}" target="_blank" rel="noopener">Ouvrir le PDF à la page ${esc(p)}</a>` : `<p class="petit">Page ${esc(p)} de ${esc(f.source?.fichier || "")}</p>`;
  const alertes = [...(f.rapport_lecture?.ecarts || []), ...(f.rapport_lecture?.controles || [])];
  $("fiche").innerHTML = `
    <button type="button" class="texte" id="revenir">Retour à la liste</button>
    <div class="fiche-tete"><h2 tabindex="-1" id="fiche-titre" style="outline:0">${zone === "*" ? "Ensemble du plan" : `Zone ${esc(nomZone(zone))}`}</h2><span class="statut ${esc(statut(it))}">${esc(LIB[statut(it)] || statut(it))}</span>
      <p>${esc(noms[gid] || gid)}</p><p class="petit" style="overflow-wrap:anywhere">${esc(gid)} · ${url ? `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(f.source.fichier || "règlement complet")}</a>` : esc(f.source?.fichier || "")}${f.source?.lecture ? ` · ${esc(f.source.lecture)}` : ""}</p></div>
    ${f.aucune_obligation ? `<div class="mesure"><h3>Aucune mesure obligatoire trouvée sur l'existant</h3>${f.citation_aucune ? `<blockquote>${esc(f.citation_aucune.phrase)}</blockquote>${page(f.citation_aucune.page)}` : `<p class="petit">Vérifiez le chapitre sur les biens existants.</p>`}</div>` : ""}
    ${(f.prescriptions || []).map(p => `<div class="mesure"><h3>${esc(maj(p.mesure.replaceAll("_", " ")))}</h3><p class="petit">${[maj(p.modalite), CIBLE[p.cible] || p.cible, p.delai_ans && `délai ${p.delai_ans} ans`, p.plafond_part_vv && `plafond ${Math.round(p.plafond_part_vv * 100)} % de la valeur vénale`].filter(Boolean).map(esc).join(" · ")}</p>
      ${p.citation ? `<blockquote>${esc(p.citation.phrase)}</blockquote>${page(p.citation.page)}` : ""}</div>`).join("")}
    ${alertes.length ? `<div class="avis"><b>Signalé par les contrôles</b><br>${alertes.map(esc).join("<br>")}</div>` : ""}
    <div style="margin-top:20px"><label for="commentaire">Correction ou remarque</label><textarea id="commentaire" rows="3" placeholder="ex. le délai est de 2 ans ; mesure recommandée, pas obligatoire">${esc(d?.commentaire || "")}</textarea></div>
    <div class="decision"><p class="petit" id="message" role="status">${esc(message || (d ? `Décision « ${(LIB[d.decision] || d.decision).toLowerCase()} » de ${d.par}, le ${new Date(d.date).toLocaleDateString("fr-FR")}.` : ""))}</p>
      <div class="rang"><button type="button" data-d="validee">Valider la fiche</button><button type="button" class="second" data-d="a_corriger">À corriger</button><button type="button" class="second" data-d="rejetee">Fiche fausse</button>${d ? `<button type="button" class="texte" data-d="">Annuler ma décision</button>` : ""}</div></div>`;
  liste();
  scrollTo(0, matchMedia("(min-width:960px)").matches ? Math.min(scrollY, $("fiche").offsetTop - 80) : 0);
  $("fiche-titre").focus({ preventScroll: true });
}
$("fiche").addEventListener("click", e => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.id === "revenir") { document.body.classList.remove("fiche-ouverte"); courant = null; liste(); }
  else if ("d" in b.dataset) decider(courant, b.dataset.d);
});

function decider(cle, decision) {
  if (!decision) { delete decisions[cle]; ecrire(CLE, JSON.stringify(decisions)); return ouvrir(cle, "Décision annulée."); }
  const par = $("qui").value.trim(), commentaire = $("commentaire").value.trim();
  if (!par) {
    document.body.classList.remove("fiche-ouverte");
    $("qui").setAttribute("aria-invalid", "true"); $("qui").focus();
    $("compte").textContent = "Indiquez votre nom pour enregistrer une décision, puis rouvrez la fiche.";
    return;
  }
  if (decision === "a_corriger" && !commentaire) { $("commentaire").focus(); $("message").textContent = "Précisez la correction à faire."; return; }
  // la fiche suivante est cherchée avant l'enregistrement, tant que la fiche courante est dans la liste
  const l = selection(), i = l.findIndex(it => it.cle === cle), suite = l.slice(i + 1).find(it => !decisions[it.cle]);
  decisions[cle] = { decision, par, date: new Date().toISOString(), duree_min: Math.round((Date.now() - debut) / 6000) / 10, commentaire };
  ecrire(CLE, JSON.stringify(decisions));
  const [gid, ...z] = cle.split("/");
  const fait = `Zone ${nomZone(z.join("/"))} (${noms[gid] || gid}) : décision « ${LIB[decision].toLowerCase()} » enregistrée.`;
  ouvrir(suite ? suite.cle : cle, suite ? `${fait} Fiche suivante.` : fait);
}

$("exporter").addEventListener("click", () => {
  const lignes = Object.entries(decisions).map(([cle, d]) => { const [gid, ...z] = cle.split("/"); return { id_gaspar: gid, code_zone: z.join("/"), ...d }; });
  if (!lignes.length) return;
  const a = document.createElement("a"), j = new Date(), pad = n => String(n).padStart(2, "0");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(lignes, null, 1)], { type: "application/json" }));
  a.download = `validations-${j.getFullYear()}-${pad(j.getMonth() + 1)}-${pad(j.getDate())}.json`;
  document.body.append(a); a.click(); a.remove();
});

try {
  const lire = u => fetch(u).then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); });
  [index, noms] = await Promise.all([lire("donnees/fiches/index.json"), lire("donnees/noms_plans.json").catch(() => ({}))]);
  items = Object.keys(index).sort((a, b) => (b === PILOTE) - (a === PILOTE) || a.localeCompare(b))
    .flatMap(gid => index[gid].zones.map(zone => ({ gid, zone, cle: `${gid}/${zone}`, texte: plat(`${gid} ${noms[gid] || ""} ${zone}`) })));
  avecObl = new Set(Object.entries(index).flatMap(([gid, v]) => (v.avec_obligation || []).map(z => `${gid}/${z}`)));
  liste();
} catch { $("liste").innerHTML = `<p class="avis ko">Les fiches n'ont pas pu être chargées. Rechargez la page.</p>`; }
