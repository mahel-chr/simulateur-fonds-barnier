"""Pilote de numérisation automatique : plan de zonage PDF raster -> zones Lambert-93, écart mesuré
avec la couche officielle CNIG du même plan (53DREAL20200001, PPRI Laval - Changé - L'Huisserie)."""
import json, sys, time
from pathlib import Path
import cv2, geopandas as gpd, numpy as np, pandas as pd
from barnier.sig import auto
from barnier.sources import api

P = Path("/root/barnier_data/numerisation/pilote")
gid = "53DREAL20200001"
bati = gpd.read_file(P / f"bati_{gid}.gpkg")
zones, rapport = [], []
for page in range(4):
    t0 = time.time()
    img = cv2.imread(str(P / f"p{page}.png"))[:, :, ::-1].copy()
    pas = auto.lire_legende(img)
    xc = int(0.175 * img.shape[1])
    bat = auto.masque_batiments(img)[:, xc:]
    cal = auto.caler_sur_batiments(bat, bati)
    t = cal["transformation"]
    # la transformation est exprimée dans le repère de la carte rognée : on la ramène à la page
    from affine import Affine
    A = t.affine_rasterio() * Affine.translation(-xc, 0)
    et = auto.classer(img, pas, xc)
    g = auto.vectoriser(et, pas, A)
    g["page"] = page
    zones.append(g)
    rapport.append({"page": page, "legende": [p.libelle for p in pas], "m_par_pixel": round(cal["m_par_pixel"], 4),
                    "correlation": round(cal["score_correlation"], 3), "points_calage": cal["points_calage"],
                    "points_controle": cal["points_controle"], "rmse_calage_m": round(t.rmse_calage_m, 2),
                    "rmse_controle_m": round(t.rmse_controle_m, 2), "duree_s": round(time.time() - t0)})
    print(rapport[-1], flush=True)
num = pd.concat(zones)
num = num.dissolve("codezone").reset_index()[["codezone", "geometry"]]
num.to_file(P / f"{gid}_numerise.gpkg", layer="zones_reglementaires")
off = gpd.GeoDataFrame([{"codezone": z["code_zone"], "geometry": z["geom"]} for z in api.zonage_officiel(gid)], crs=4326).to_crs(2154)
off = off.dissolve("codezone").reset_index()
# Q100 et Q1000 sont des enveloppes superposées aux zones de couleur (contour pointillé sur la carte, sans aplat)
off = off[~off.codezone.isin(["Q100", "Q1000"])]
emprise = num.union_all().convex_hull
offc = off.clip(emprise)
# 1) surfaces
res = {"pages": rapport, "zones": []}
for code in sorted(set(num.codezone) | set(offc.codezone)):
    a = num[num.codezone == code].union_all() if code in set(num.codezone) else None
    b = offc[offc.codezone == code].union_all() if code in set(offc.codezone) else None
    if a is None or b is None:
        res["zones"].append({"zone": code, "numerisee_ha": round(a.area / 1e4, 1) if a else 0, "officielle_ha": round(b.area / 1e4, 1) if b else 0, "iou": None})
        continue
    res["zones"].append({"zone": code, "numerisee_ha": round(a.area / 1e4, 1), "officielle_ha": round(b.area / 1e4, 1),
                         "iou": round(a.intersection(b).area / a.union(b).area, 3)})
# 2) bâtiments : même zone d'un côté et de l'autre ?
b = bati[bati.intersects(emprise)].copy()
b["id"] = range(len(b))
def zone_max(z):
    j = gpd.overlay(b[["id", "geometry"]], z[["codezone", "geometry"]], how="intersection", keep_geom_type=True)
    j["a"] = j.area
    return j.sort_values("a").groupby("id").last()["codezone"]
zn, zo = zone_max(num), zone_max(offc)
tous = pd.DataFrame({"num": zn, "off": zo}).fillna("hors zone")
pertinents = tous[(tous.num != "hors zone") | (tous.off != "hors zone")]
famille = lambda c: c.replace("_hac", "")
o = pertinents[pertinents.off != "hors zone"]
res["batiments_en_zone_officielle"] = {"nombre": int(len(o)), "meme_zone": round(float((o.num == o.off).mean()), 3),
    "autre_zone": int(((o.num != o.off) & (o.num != "hors zone")).sum()), "non_vus": int((o.num == "hors zone").sum()),
    "precision_quand_une_zone_est_lue": round(float((o.num == o.off).sum() / max(1, (o.num != "hors zone").sum())), 3)}
res["batiments"] = {"en_zone_selon_l_un_ou_l_autre": int(len(pertinents)),
                    "meme_zone": round(float((pertinents.num == pertinents.off).mean()), 3),
                    "meme_couleur": round(float((pertinents.num.map(famille) == pertinents.off.map(famille)).mean()), 3),
                    "en_zone_officielle_mais_hors_zone_numerisee": int(((pertinents.num == "hors zone") & (pertinents.off != "hors zone")).sum()),
                    "matrice": pd.crosstab(pertinents.off, pertinents.num).to_dict()}
json.dump(res, open(P / "evaluation.json", "w"), ensure_ascii=False, indent=1, default=str)
print(json.dumps({k: v for k, v in res.items() if k != "pages"}, ensure_ascii=False, indent=1, default=str))
