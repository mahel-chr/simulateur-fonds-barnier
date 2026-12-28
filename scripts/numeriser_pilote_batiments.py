"""Pilote, seconde méthode : zone lue bâtiment par bâtiment sur la carte calée, comparée au zonage officiel."""
import json, time
from pathlib import Path
import cv2, geopandas as gpd, pandas as pd
from affine import Affine
from barnier.sig import auto

P = Path("/root/barnier_data/numerisation/pilote")
gid = "53DREAL20200001"
bati = gpd.read_file(P / f"bati_{gid}.gpkg")
off = gpd.read_file(P / "officiel.gpkg")
off = off[~off.codezone.isin(["Q100", "Q1000"])]
lignes, rapport = [], []
for page in range(4):
    t0 = time.time()
    img = cv2.imread(str(P / f"p{page}.png"))[:, :, ::-1].copy()
    pas = auto.lire_legende(img)
    xc = int(0.175 * img.shape[1])
    cal = auto.caler_sur_batiments(auto.masque_batiments(img)[:, xc:], bati)
    A = cal["transformation"].affine_rasterio() * Affine.translation(-xc, 0)
    H, W = img.shape[:2]
    from shapely.geometry import box
    cadre = box(*(A * (xc, H)), *(A * (W, 0)))
    b = bati[bati.within(cadre)]
    for r in auto.zone_par_batiment(img, pas, A, b):
        lignes.append({**r, "page": page})
    rapport.append({"page": page, "batiments": len(b), "rmse_controle_m": round(cal["transformation"].rmse_controle_m, 2), "s": round(time.time() - t0)})
    print(rapport[-1], flush=True)
z = pd.DataFrame(lignes).drop_duplicates("index").set_index("index")
b = bati.loc[z.index].copy(); b["num"] = z.zone.fillna("hors zone"); b["part"] = z.part_coloree
b["id"] = b.index
j = gpd.overlay(b[["id", "geometry"]], off[["codezone", "geometry"]], how="intersection", keep_geom_type=True)
j["a"] = j.area
b["off"] = j.sort_values("a").groupby("id").last()["codezone"].reindex(b.index).fillna("hors zone")
o = b[b.off != "hors zone"]; n = b[b.num != "hors zone"]
res = {"pages": rapport,
       "batiments_en_zone_officielle": int(len(o)), "meme_zone": round(float((o.num == o.off).mean()), 3),
       "non_vus": int((o.num == "hors zone").sum()), "autre_zone": int(((o.num != o.off) & (o.num != "hors zone")).sum()),
       "batiments_lus_en_zone": int(len(n)), "precision": round(float((n.num == n.off).mean()), 3),
       "faux_positifs_hors_zone_officielle": int((n.off == "hors zone").sum()),
       "matrice": pd.crosstab(b.off, b.num).to_dict()}
json.dump(res, open(P / "evaluation_batiments.json", "w"), ensure_ascii=False, indent=1)
b[["num", "off", "part", "geometry"]].to_file(P / "batiments_classes.gpkg")
print(json.dumps({k: v for k, v in res.items() if k != "pages"}, ensure_ascii=False, indent=1))
