"""Vectorisation des planches calées publiées (site/donnees/planches) : un GeoJSON par plan dans site/donnees/numerisees.

Chaque polygone porte sa famille de couleur, la zone du plan qui lui correspond d'après les noms déclarés dans GASPAR
(seulement si une seule zone porte cette couleur), la page et l'écart de calage. Ces zones sont « numérisées » :
elles aident à lire la planche, elles ne remplacent pas un zonage officiel.
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import requests

from pyproj import Transformer
from shapely.geometry import box

from barnier.sig import planches
from barnier.sig.vectorisation import correspondance, enveloppe_plan, vectoriser_planche
from barnier.sources import api

PLANCHES = Path("site/donnees/planches")
SORTIE = Path("site/donnees/numerisees")
CACHE = Path.home() / "barnier_data/planches_img"
WGS_VERS_L93 = Transformer.from_crs(4326, 2154, always_xy=True)
SESSION = requests.Session()


def image(url):
    f = CACHE / url.rsplit("/", 1)[1]
    if not f.exists():
        for _ in range(3):
            r = requests.get(url, timeout=120)
            if r.ok:
                f.write_bytes(r.content)
                break
    return cv2.imread(str(f), cv2.IMREAD_UNCHANGED) if f.exists() else None


def zones_gaspar(gid):
    try:
        return (api.detail_plan(gid).get("zonageReglementaire") or {}).get("listTypeReg", []) or []
    except Exception:
        return []


def traiter(gid):
    feuilles = json.load(open(PLANCHES / f"{gid}.json"))
    corr = correspondance(zones_gaspar(gid))
    feats = []
    if not corr:                                      # aucune couleur rattachable à une zone : rien d'utile à publier
        return gid, 0, 0
    try:
        env = enveloppe_plan(gid, SESSION)
    except Exception:
        env = None
    if env is None:                                   # sans enveloppe publiée, impossible d'écarter les cartons : rien
        return gid, 0, 0
    for f in feuilles:
        img = image(f["image"])
        if img is None or img.ndim != 3 or img.shape[2] != 4:
            continue
        (s, o), (n, e) = f["bornes"]
        x0, y0 = WGS_VERS_L93.transform(o, s)
        x1, y1 = WGS_VERS_L93.transform(e, n)
        try:
            cad = planches.cadastre(box(x0, y0, x1, y1), SESSION)
        except Exception:
            continue                                  # sans cadastre, pas de contrôle des aplats : planche laissée de côté
        g = vectoriser_planche(img, f["bornes"], simplification_m=1.5, trou_min_m2=500, cadastre_l93=cad)
        g = g[g.famille.isin(list(corr))]
        g["geometry"] = g.geometry.intersection(env)
        g = g[~g.is_empty & (g.area >= 400)]
        if g.empty:
            continue
        g = g.to_crs(4326)
        for r in g.itertuples():
            z = {k: v for k, v in (corr.get(r.famille) or {}).items()
                 if isinstance(v, str) and v.strip() and v.strip() != "None" and "\ufffd" not in v}
            if not z.get("codeZone") and z.get("nom"):      # code illisible dans GASPAR : le nom de la zone le remplace
                z["codeZone"] = z["nom"]
            feats.append({"type": "Feature", "geometry": json.loads(json.dumps(r.geometry.__geo_interface__, default=float)),
                          "properties": {"famille": r.famille, "code_zone": z.get("codeZone"), "nom_zone": z.get("nom"),
                                         "reglementation": z.get("libelle"), "page": f["page"], "image": f["image"],
                                         "erreur_m": f.get("erreur_m"), "origine": "numerisee"}})
    if not feats:
        return gid, 0, 0
    txt = json.dumps({"type": "FeatureCollection", "features": feats}, ensure_ascii=False, separators=(",", ":"))
    # coordonnées arrondies au 1e-6 degré (~0,1 m)
    import re
    txt = re.sub(r"(\d+\.\d{6})\d+", r"\1", txt)
    (SORTIE / f"{gid}.json").write_text(txt)
    return gid, len(feats), sum(1 for x in feats if x["properties"]["code_zone"])


if __name__ == "__main__":
    CACHE.mkdir(parents=True, exist_ok=True)
    SORTIE.mkdir(parents=True, exist_ok=True)
    ids = json.load(open(PLANCHES / "index.json"))
    if len(sys.argv) > 1:
        ids = ids[: int(sys.argv[1])]
    faits = []
    with ThreadPoolExecutor(4) as ex:
        for k, (gid, n, nz) in enumerate(ex.map(traiter, ids)):
            if n:
                faits.append(gid)
            print(k + 1, gid, n, "polygones,", nz, "rattachés à une zone", flush=True)
    (SORTIE / "index.json").write_text(json.dumps(sorted(faits), separators=(",", ":")))
