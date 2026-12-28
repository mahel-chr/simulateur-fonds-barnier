"""Test de robustesse national : une adresse réelle par plan échantillonné, un plan par département.

Usage : python scripts/test_national.py livrables/couverture_nationale.csv sortie.json [n_par_dep]
Mesure : exceptions, temps de réponse, répartition des verdicts et niveaux de confiance.
"""
import csv
import json
import random
import sys
import time
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from barnier.pipeline import eligibilite
from barnier.sources.api import detail_plan
from barnier.sources.http import get_json

random.seed(42)
lignes = list(csv.DictReader(open(sys.argv[1], encoding="utf-8"), delimiter=";"))
n = int(sys.argv[3]) if len(sys.argv) > 3 else 1
par_dep = {}
for l in lignes:
    if l["statut"] == "approuve":
        par_dep.setdefault(l["departement"], []).append(l)
echantillon = [p for dep in sorted(par_dep) for p in random.sample(par_dep[dep], min(n, len(par_dep[dep])))]


def adresse_pour(plan):
    d = detail_plan(plan["id_gaspar"])
    communes = [c for c in d.get("communes", []) if any(a.get("dateApprobation") for a in c.get("aleas", []))]
    if not communes:
        return None
    c = random.choice(communes)
    m = get_json("https://data.geopf.fr/geocodage/search", {"q": c["nom"], "type": "municipality",
                                                             "citycode": c["codeInsee"], "limit": 1})
    if not m.get("features"):
        m = get_json("https://data.geopf.fr/geocodage/search", {"q": c["nom"], "type": "municipality", "limit": 1})
    if not m.get("features"):
        return None
    lon, lat = m["features"][0]["geometry"]["coordinates"]
    r = get_json("https://data.geopf.fr/geocodage/reverse", {"lon": lon, "lat": lat, "index": "address", "limit": 1})
    return r["features"][0]["properties"]["label"] if r.get("features") else None


def un_cas(plan):
    t0 = time.time()
    res = {"id_gaspar": plan["id_gaspar"], "departement": plan["departement"], "type": plan["type"]}
    try:
        adr = adresse_pour(plan)
        res["adresse"] = adr
        if not adr:
            res["etat"] = "sans_adresse"
            return res
        r = eligibilite(adr, assure_catnat=True, valeur_venale=200000, cout_travaux=5000)
        res.update(etat="ok", mesure=r.get("mesure"), verdict=r.get("verdict"), confiance=r.get("confiance"),
                   zones=[z["zone"] for z in r.get("zones", [])], raisons=r.get("raisons_confiance"),
                   plan_teste_present=plan["id_gaspar"] in {p["id_gaspar"] for p in r.get("plans_commune", [])})
    except Exception as e:
        res.update(etat="exception", erreur=f"{type(e).__name__}: {e}", trace=traceback.format_exc()[-1500:])
    res["duree_s"] = round(time.time() - t0, 1)
    return res


with ThreadPoolExecutor(5) as ex:
    resultats = list(ex.map(un_cas, echantillon))
json.dump(resultats, open(sys.argv[2], "w"), ensure_ascii=False, indent=1)
ok = [r for r in resultats if r["etat"] == "ok"]
print(json.dumps({
    "cas": len(resultats), "etats": Counter(r["etat"] for r in resultats),
    "verdicts": Counter(f"{r['mesure']}/{r['verdict']}" for r in ok),
    "confiance": Counter(r["confiance"] for r in ok),
    "plan_absent_de_la_commune": sum(not r["plan_teste_present"] for r in ok),
    "duree_mediane_s": sorted(r["duree_s"] for r in resultats)[len(resultats) // 2] if resultats else None,
    "erreurs": Counter(r.get("erreur", "")[:90] for r in resultats if r["etat"] == "exception"),
}, ensure_ascii=False, indent=1, default=str))
