"""Liste des plans de zonage PDF à caler (planches/taches.jsonl) : pièces Géorisques vérifiées, emprise des communes du plan."""
import csv, json, sys
from concurrent.futures import ThreadPoolExecutor

import geopandas as gpd
import pyogrio

from barnier.sources import api

pieces = {g: json.load(open(f"site/donnees/pieces/{g}.json")) for g in json.load(open("site/donnees/pieces/index.json"))}
plans = {r["id_gaspar"]: r for r in csv.DictReader(open("livrables/couverture_nationale.csv", encoding="utf-8"), delimiter=";")}
avec_zonage = set(pyogrio.read_dataframe(sys.argv[1], columns=["id_gaspar"], read_geometry=False).id_gaspar)
communes = gpd.read_file(sys.argv[2])[["code_insee", "geometry"]].set_index("code_insee")

a_faire = [g for g, ps in pieces.items() if g in plans and "RGA" not in plans[g]["type"] and plans[g]["statut"] != "abroge"
           and any(p["type"] == "PLAN_ZONAGES_REGL" for p in ps)]


def emprise(g):
    try:
        codes = [c["codeInsee"] for c in api.detail_plan(g).get("communes", [])]
    except Exception:
        return g, None, []
    c = communes.loc[communes.index.intersection(codes)]
    if c.empty:
        return g, None, codes
    x0, y0, x1, y1 = c.total_bounds
    return g, [round(x0 - 500), round(y0 - 500), round(x1 + 500), round(y1 + 500)], codes


n = 0
with open("planches/taches.jsonl", "w") as out, ThreadPoolExecutor(8) as ex:
    for g, bbox, codes in ex.map(emprise, a_faire):
        if not bbox:
            continue
        for p in pieces[g]:
            if p["type"] == "PLAN_ZONAGES_REGL":
                out.write(json.dumps({"id_gaspar": g, "zonage_officiel": g in avec_zonage, "emprise_l93": bbox,
                                      "communes": codes, "uuid": p["url"].rsplit("/", 1)[-1], "url": p["url"],
                                      "libelle": p["libelle"], "date": p["date"]}, ensure_ascii=False) + "\n")
                n += 1
print(n, "plans de zonage à caler pour", len(a_faire), "plans")
