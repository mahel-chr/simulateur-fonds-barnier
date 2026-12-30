"""Plans approuvés (hors RGA) dont au moins une commune n'a pas de zonage officiel publié : liste à demander aux DDT(M).

Usage : python scripts/liste_ddt.py sortie_dir
Écrit plans_a_demander.csv (un plan par ligne) et departements_a_demander.csv (synthèse par département).
"""
import collections, csv, json, sys
from pathlib import Path

from barnier.national import statut_commune
from barnier.sources.api import detail_plan

R = Path(__file__).resolve().parent.parent
D = R / "site/donnees"
sortie = Path(sys.argv[1])
NOMS = {  # départements
 "01":"Ain","02":"Aisne","03":"Allier","04":"Alpes-de-Haute-Provence","05":"Hautes-Alpes","06":"Alpes-Maritimes","07":"Ardèche","08":"Ardennes","09":"Ariège","10":"Aube","11":"Aude","12":"Aveyron","13":"Bouches-du-Rhône","14":"Calvados","15":"Cantal","16":"Charente","17":"Charente-Maritime","18":"Cher","19":"Corrèze","2A":"Corse-du-Sud","2B":"Haute-Corse","21":"Côte-d'Or","22":"Côtes-d'Armor","23":"Creuse","24":"Dordogne","25":"Doubs","26":"Drôme","27":"Eure","28":"Eure-et-Loir","29":"Finistère","30":"Gard","31":"Haute-Garonne","32":"Gers","33":"Gironde","34":"Hérault","35":"Ille-et-Vilaine","36":"Indre","37":"Indre-et-Loire","38":"Isère","39":"Jura","40":"Landes","41":"Loir-et-Cher","42":"Loire","43":"Haute-Loire","44":"Loire-Atlantique","45":"Loiret","46":"Lot","47":"Lot-et-Garonne","48":"Lozère","49":"Maine-et-Loire","50":"Manche","51":"Marne","52":"Haute-Marne","53":"Mayenne","54":"Meurthe-et-Moselle","55":"Meuse","56":"Morbihan","57":"Moselle","58":"Nièvre","59":"Nord","60":"Oise","61":"Orne","62":"Pas-de-Calais","63":"Puy-de-Dôme","64":"Pyrénées-Atlantiques","65":"Hautes-Pyrénées","66":"Pyrénées-Orientales","67":"Bas-Rhin","68":"Haut-Rhin","69":"Rhône","70":"Haute-Saône","71":"Saône-et-Loire","72":"Sarthe","73":"Savoie","74":"Haute-Savoie","75":"Paris","76":"Seine-Maritime","77":"Seine-et-Marne","78":"Yvelines","79":"Deux-Sèvres","80":"Somme","81":"Tarn","82":"Tarn-et-Garonne","83":"Var","84":"Vaucluse","85":"Vendée","86":"Vienne","87":"Haute-Vienne","88":"Vosges","89":"Yonne","90":"Territoire de Belfort","91":"Essonne","92":"Hauts-de-Seine","93":"Seine-Saint-Denis","94":"Val-de-Marne","95":"Val-d'Oise","971":"Guadeloupe","972":"Martinique","973":"Guyane","974":"La Réunion","976":"Mayotte"}
dep = lambda c: c[:3] if c.startswith("97") else c[:2]
couvertes = set(json.load(open(R / "livrables/couverture_zonages.json"))["communes_couvertes"])
numerisees = {p.stem for p in (D / "numerisees").glob("*.json") if p.stem != "index"}
planches = {p.stem for p in (D / "planches").glob("*.json") if p.stem != "index"}
plans = [p for p in csv.DictReader(open(R / "livrables/couverture_nationale.csv", encoding="utf-8"), delimiter=";") if p["type"] != "PPRN-RGA"]
lignes = []
for p in plans:
    det = detail_plan(p["id_gaspar"])
    com = [c for c in det.get("communes", []) if statut_commune(c)[0] == "approuve"]
    if not com:
        continue
    manque = [c for c in com if c["codeInsee"] not in couvertes]
    if not manque:
        continue
    f = D / "pieces" / f"{p['id_gaspar']}.json"
    pieces = json.loads(f.read_text()) if f.exists() else []
    types = {x.get("type") for x in pieces}
    if p["id_gaspar"] in numerisees:
        situation = "zones lues sur le plan PDF (à confirmer)"
    elif p["id_gaspar"] in planches:
        situation = "plan PDF calé, à lire soi-même"
    elif "PLAN_ZONAGES_REGL" in types:
        situation = "plan PDF en ligne, non calé"
    else:
        situation = "aucun plan de zonage en ligne"
    d = dep(manque[0]["codeInsee"])
    lignes.append({"departement": d, "nom_departement": NOMS.get(d, ""), "id_gaspar": p["id_gaspar"], "plan": p["libelle"], "type": p["type"],
                   "communes_sans_zonage": len(manque), "communes": ", ".join(sorted(c.get("libCommune") or c["codeInsee"] for c in manque))[:500],
                   "situation": situation, "reglement_en_ligne": "oui" if "REGLEMENT_PPR" in types else "non"})
lignes.sort(key=lambda x: (x["departement"], x["id_gaspar"]))
with open(sortie / "plans_a_demander.csv", "w", newline="", encoding="utf-8-sig") as fo:
    w = csv.DictWriter(fo, fieldnames=list(lignes[0]), delimiter=";")
    w.writeheader(); w.writerows(lignes)
par = collections.defaultdict(lambda: collections.Counter())
for x in lignes:
    c = par[x["departement"]]
    c["plans"] += 1; c["communes"] += x["communes_sans_zonage"]; c[x["situation"]] += 1
    c["sans_reglement"] += x["reglement_en_ligne"] == "non"
cols = ["plans", "communes", "zones lues sur le plan PDF (à confirmer)", "plan PDF calé, à lire soi-même", "plan PDF en ligne, non calé", "aucun plan de zonage en ligne", "sans_reglement"]
with open(sortie / "departements_a_demander.csv", "w", newline="", encoding="utf-8-sig") as fo:
    w = csv.writer(fo, delimiter=";")
    w.writerow(["departement", "nom", "service"] + cols)
    for d in sorted(par):
        w.writerow([d, NOMS.get(d, ""), "DEAL" if d.startswith("97") else "DDT(M)"] + [par[d][k] for k in cols])
tot = collections.Counter()
for c in par.values(): tot.update(c)
print(len(par), "départements", dict(tot))
