"""Couverture nationale : communes ayant un plan approuvé (hors RGA) et un zonage réglementaire disponible."""
import collections, csv, json, sys
import geopandas as gpd, pyogrio
from barnier.national import statut_commune
from barnier.sources.api import detail_plan

com = gpd.read_file(sys.argv[1])
z = pyogrio.read_dataframe(sys.argv[2], layer="zones", columns=["id_gaspar"])
z["geometry"] = z.geometry.simplify(25).buffer(0)
pts = gpd.GeoDataFrame(z.drop(columns="geometry"), geometry=z.geometry.representative_point(), crs=z.crs)
avec = set(gpd.sjoin(pts, com[["code_insee", "geometry"]], predicate="within").code_insee) | {"53130", "53054", "53119"}
cog = set(com.code_insee)
plans = list(csv.DictReader(open("livrables/couverture_nationale.csv", encoding="utf-8"), delimiter=";"))
com_appr, hors_cog = collections.defaultdict(set), set()
for p in plans:
    if p["type"] == "PPRN-RGA":
        continue
    for c in detail_plan(p["id_gaspar"]).get("communes", []):
        if statut_commune(c)[0] == "approuve":
            com_appr[c["codeInsee"]].add(p["id_gaspar"])
            if c["codeInsee"] not in cog:
                hors_cog.add(c["codeInsee"])
couv = sorted(c for c in com_appr if c in avec)
plans_tot = set().union(*com_appr.values())
plans_couv = set().union(*(com_appr[c] for c in couv))
dep = lambda c: c[:3] if c.startswith("97") else c[:2]
tot, cv = collections.Counter(map(dep, com_appr)), collections.Counter(map(dep, couv))
res = {"communes_avec_plan_approuve_hors_RGA": len(com_appr), "dont_avec_zonage": len(couv),
       "part_communes": round(len(couv) / len(com_appr), 3), "plans_approuves_hors_RGA": len(plans_tot),
       "plans_avec_au_moins_une_commune_couverte": len(plans_couv),
       "codes_insee_gaspar_absents_du_cog": len(hors_cog), "departements": len(tot),
       "departements_couverts_a_plus_de_80pc": sum(cv[d] / tot[d] > 0.8 for d in tot),
       "departements_sans_zonage": sum(cv[d] == 0 for d in tot)}
json.dump({"synthese": res, "communes_couvertes": couv}, open("livrables/couverture_zonages.json", "w"), ensure_ascii=False)
with open("livrables/couverture_par_departement.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f, delimiter=";")
    w.writerow(["departement", "communes_plan_approuve", "communes_zonage_disponible", "part"])
    for d in sorted(tot):
        w.writerow([d, tot[d], cv[d], round(cv[d] / tot[d], 3)])
print(json.dumps(res, ensure_ascii=False, indent=1))
