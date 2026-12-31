"""Vectorisation des planches calées publiées (lecture de la légende du PDF, hachures) (site/donnees/planches) : un GeoJSON par plan dans site/donnees/numerisees.

Chaque polygone porte sa famille de couleur, la zone du plan qui lui correspond d'après les noms déclarés dans GASPAR
(seulement si une seule zone porte cette couleur), la page et l'écart de calage. Ces zones sont « numérisées » :
elles aident à lire la planche, elles ne remplacent pas un zonage officiel.
"""
import json
import random
import re
import os
import time
import sys
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import requests

from pyproj import Transformer
from shapely.geometry import box

from barnier.sig import planches
from barnier.sig import legende
from barnier.sig.vectorisation import enveloppe_plan, modeles_de_zones, vectoriser_zones
from barnier.sources import api

PLANCHES = Path("site/donnees/planches")
SORTIE = Path("site/donnees/numerisees")
CACHE = Path.home() / "barnier_data/planches_img"
PDFS = Path.home() / "barnier_data/planches_pdf"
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


def pdf_de(url, uuid8):
    """PDF d'origine de la planche (pour lire sa légende), mis en cache ; None si Géorisques ne le sert pas."""
    f = PDFS / f"{uuid8}.pdf"
    if f.exists():
        return f.read_bytes()
    for essai in range(4):
        try:
            time.sleep(random.uniform(1, 3))
            r = SESSION.get(url, timeout=300)
            if r.ok and r.content.startswith(b"%PDF"):
                f.write_bytes(r.content)
                return r.content
        except requests.RequestException:
            pass
        time.sleep(10 * (essai + 1))
    return None


def propre(v):
    return v if isinstance(v, str) and v.strip() and v.strip() != "None" and "\ufffd" not in v else None


def traiter(gid):
    feuilles = json.load(open(PLANCHES / f"{gid}.json"))
    zg = zones_gaspar(gid)
    for z in zg:                                      # codes illisibles dans GASPAR : le nom de la zone les remplace
        z["codeZone"] = propre(z.get("codeZone")) or propre(z.get("nom"))
        z["nom"] = propre(z.get("nom"))
    zg = [z for z in zg if z.get("codeZone")]
    if not zg:
        return gid, 0, 0
    try:
        env = enveloppe_plan(gid, SESSION)
    except Exception:
        env = None
    if env is None:                                   # sans enveloppe publiée, impossible d'écarter les cartons : rien
        return gid, 0, 0
    feats = []
    for f in feuilles:
        img = image(f["image"])
        if img is None or img.ndim != 3 or img.shape[2] != 4:
            continue
        cases = []
        pdf = pdf_de(f["url"], f["image"].rsplit("/", 1)[1].rsplit("_", 1)[0]) if f.get("url") else None
        if pdf:
            try:
                cases = legende.rattacher(legende.lire(pdf, f["page"] - 1), zg)
            except Exception:
                cases = []
        modeles, autres = modeles_de_zones(zg, cases)
        if not modeles:
            continue
        (s, o), (n, e) = f["bornes"]
        x0, y0 = WGS_VERS_L93.transform(o, s)
        x1, y1 = WGS_VERS_L93.transform(e, n)
        try:
            cad = planches.cadastre(box(x0, y0, x1, y1), SESSION)
        except Exception:
            continue                                  # sans cadastre, pas de contrôle des aplats : planche laissée de côté
        g = vectoriser_zones(img, f["bornes"], modeles, autres, cadastre_l93=cad)
        if g.empty:
            continue
        g["geometry"] = g.geometry.intersection(env)
        g = g[~g.is_empty & (g.area >= 400)]
        if g.empty:
            continue
        g = g.to_crs(4326)
        for r in g.itertuples():
            feats.append({"type": "Feature", "geometry": json.loads(json.dumps(r.geometry.__geo_interface__, default=float)),
                          "properties": {"famille": r.famille, "hachuree": bool(r.hachuree), "code_zone": r.code_zone,
                                         "nom_zone": r.nom_zone, "reglementation": r.reglementation,
                                         "rattachement": "légende" if r.source == "légende" else "couleur",
                                         "page": f["page"], "image": f["image"], "erreur_m": f.get("erreur_m"),
                                         "origine": "numerisee"}})
    if not feats:
        return gid, 0, 0
    txt = json.dumps({"type": "FeatureCollection", "features": feats}, ensure_ascii=False, separators=(",", ":"))
    txt = re.sub(r"(\d+\.\d{6})\d+", r"\1", txt)       # coordonnées arrondies au 1e-6 degré (~0,1 m)
    (SORTIE / f"{gid}.json").write_text(txt)
    return gid, len(feats), sum(1 for x in feats if x["properties"]["rattachement"] == "légende")


if __name__ == "__main__":
    CACHE.mkdir(parents=True, exist_ok=True)
    PDFS.mkdir(parents=True, exist_ok=True)
    SORTIE.mkdir(parents=True, exist_ok=True)
    ids = json.load(open(PLANCHES / "index.json"))
    if "--tout" not in sys.argv:                      # par défaut, seulement les plans pas encore numérisés
        ids = [i for i in ids if not (SORTIE / f"{i}.json").exists()]
    part, parts = int(os.environ.get("PART", 0)), int(os.environ.get("PARTS", 1))
    ids = [i for i in ids if zlib.crc32(i.encode()) % parts == part]
    print(len(ids), "plans à numériser", flush=True)
    with ThreadPoolExecutor(4) as ex:
        for k, (gid, n, nz) in enumerate(ex.map(traiter, ids)):
            print(k + 1, gid, n, "zones,", nz, "lues par la légende", flush=True)
    faits = sorted(f.stem for f in SORTIE.glob("*.json") if f.stem != "index")
    (SORTIE / "index.json").write_text(json.dumps(faits, separators=(",", ":")))
