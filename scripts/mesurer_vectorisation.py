"""Précision de la vectorisation des planches calées, mesurée bâtiment par bâtiment contre le zonage officiel du même plan.

Entrée : liste JSON de planches {id_gaspar, image (chemin local), bornes}. Pour chaque bâtiment BD TOPO de la planche :
famille de couleur lue sur la planche (part de l'emprise élargie de 2 m d'au moins 30 %) contre famille de la zone
officielle (nom GASPAR de la zone, ou code). Sortie : tableau des résultats et synthèse.
"""
import json, sys
from collections import Counter

import cv2
import geopandas as gpd
import pandas as pd
import pyogrio
import requests
from shapely.geometry import box
from pyproj import Transformer

from barnier.sig import planches as pl
from barnier.sig.vectorisation import correspondance, enveloppe_plan, famille_de_zone, vectoriser_planche
from barnier.sources import api

WGS_VERS_L93 = Transformer.from_crs(4326, 2154, always_xy=True)


def famille_officielle(g: gpd.GeoDataFrame, zones_gaspar: list[dict]) -> gpd.GeoDataFrame:
    noms = {}
    for z in zones_gaspar:
        for k in (z.get("codeZone"), z.get("nom")):
            if k:
                noms[str(k).strip().lower()] = z.get("nom")
    def f(r):
        code = str(r.codezone or r.nom or "").strip()
        return famille_de_zone(noms.get(code.lower()), code) or famille_de_zone(r.nom, None)
    g = g.copy()
    g["famille"] = [f(r) for r in g.itertuples()]
    return g


def mesurer(planche, gpkg, session):
    gid = planche["id_gaspar"]
    rgba = cv2.imread(planche["image"], cv2.IMREAD_UNCHANGED)
    (s, o), (n, e) = planche["bornes"]
    x0, y0 = WGS_VERS_L93.transform(o, s); x1, y1 = WGS_VERS_L93.transform(e, n)
    cadre = box(x0, y0, x1, y1)
    zg = (api.detail_plan(gid).get("zonageReglementaire") or {}).get("listTypeReg", []) or []
    corr = correspondance(zg)
    if not corr:                                      # comme sur le site : sans couleur rattachable, pas de lecture
        return None
    num = vectoriser_planche(rgba, planche["bornes"], simplification_m=1.5, trou_min_m2=500, cadastre_l93=pl.cadastre(cadre, session))
    num = num[num.famille.isin(list(corr))]
    env = enveloppe_plan(gid, session)
    if env is None:
        return None
    num["geometry"] = num.geometry.intersection(env)
    num = num[~num.is_empty & (num.area >= 400)]
    if planche.get("officiel"):                       # zonage officiel fourni à part (couche CNIG de la Géoplateforme)
        off = gpd.read_file(planche["officiel"]).to_crs(2154)
        off = off[off.intersects(box(x0, y0, x1, y1))]
        if "nom" not in off:
            off["nom"] = None
    elif planche.get("fgb"):                          # couches départementales du site
        off = pd.concat([pyogrio.read_dataframe(f, bbox=(o, s, e, n), where=f"id_gaspar = '{gid}'") for f in planche["fgb"]])
        off = gpd.GeoDataFrame(off, geometry="geometry", crs=4326).to_crs(2154) if not off.empty else off
        if not off.empty and "origine" in off:
            off = off[off.origine.fillna("") != "numerisee"]
    else:
        off = pyogrio.read_dataframe(gpkg, layer="zones", bbox=(x0, y0, x1, y1), where=f"id_gaspar = '{gid}'")
    if off.empty:
        return None
    off = famille_officielle(off, zg)
    sans_couleur = off[off.famille.isna()]
    off = off[off.famille.notna()]
    bati = pl.batiments(cadre, session)
    bati = bati[bati.within(cadre)].reset_index(drop=True)
    if bati.empty:
        return None
    zone = bati.geometry.buffer(2)
    def lire(couche, col):
        if couche.empty:
            return [None] * len(bati)
        j = gpd.overlay(gpd.GeoDataFrame({"i": range(len(bati))}, geometry=zone, crs=2154), couche[[col, "geometry"]], how="intersection", keep_geom_type=True)
        j["part"] = j.area / zone.area.values[j.i]
        j = j[j.part >= 0.3].sort_values("part").groupby("i").last()
        return [j[col].get(i) for i in range(len(bati))]
    sc = lire(sans_couleur.assign(x=1), "x") if not sans_couleur.empty else [None] * len(bati)
    lu = lire(num, "famille")
    vrai = lire(off, "famille")
    # lecture « sûre », décidée sur la seule couche numérisée : emprise entièrement dans une famille à plus de
    # MARGE m de sa limite, ou à plus de MARGE m de toute zone colorée
    sur = {}
    for marge in (5, 10, 15):
        ok = tot = 0; hors_ok = hors_tot = 0
        dedans = {f: g.buffer(-marge) for f, g in zip(num.famille, num.geometry)} if not num.empty else {}
        tout = num.union_all().buffer(marge) if not num.empty else None
        for i, z in enumerate(zone):
            f = next((f for f, g in dedans.items() if not g.is_empty and g.contains(z)), None)
            if f:
                tot += 1; ok += vrai[i] == f
            elif tout is None or not tout.intersects(z):
                hors_tot += 1; hors_ok += vrai[i] is None
        sur[marge] = {"en_zone_lus": tot, "justes": ok, "hors_zone_lus": hors_tot, "hors_justes": hors_ok}
    confusion = Counter(f"{a}>{b}" for a, b in zip(lu, vrai) if (a or b) and a != b)
    return {"id_gaspar": gid, "image": planche["image"], "batiments": len(bati),
            "en_zone": sum(1 for b in vrai if b), "en_zone_bien_lus": sum(1 for a, b in zip(lu, vrai) if b and a == b),
            "lus": sum(1 for a in lu if a), "lus_justes": sum(1 for a, b in zip(lu, vrai) if a and a == b),
            "lus_hors_zone": sum(1 for a, b, z in zip(lu, vrai, sc) if a and not b and not z),
            "lus_zone_sans_couleur": sum(1 for a, b, z in zip(lu, vrai, sc) if a and not b and z), "familles_officielles": sorted(set(off.famille)), "confusions": dict(confusion.most_common(8)), "surs": sur}


def planches_de_sortie(sortie, taches):
    """Planches calées et retenues d'une sortie de caler_planches, avec les couches départementales à comparer."""
    import glob
    from barnier.sig.seuils_planches import CONTROLE
    communes = {json.loads(l)["uuid"]: json.loads(l).get("communes", []) for l in open(taches)}
    out = []
    for f in glob.glob(f"{sortie}/**/journal.jsonl", recursive=True):
        for l in open(f):
            x = json.loads(l)
            if x.get("etat") != "calé" or (x.get("ecart_median_m") or 99) > CONTROLE["ecart_median_max_m"] or (x.get("m_par_pixel") or 0) < CONTROLE["m_par_pixel_min"]:
                continue
            deps = sorted({c[:3] if c.startswith("97") else c[:2] for c in communes.get(x["uuid"], [])})
            fgb = [p for p in (f"site/donnees/zonages/{d}.fgb" for d in deps) if __import__("os").path.exists(p)]
            img = glob.glob(f"{sortie}/**/images/{x['image']}", recursive=True)
            if fgb and img:
                out.append({"id_gaspar": x["id_gaspar"], "image": img[0], "bornes": x["bornes"], "fgb": fgb})
    return out


if __name__ == "__main__":
    S = requests.Session()
    P = planches_de_sortie(sys.argv[1], sys.argv[3]) if len(sys.argv) > 3 else json.load(open(sys.argv[1]))
    res = []
    for p in P:
        try:
            r = mesurer(p, sys.argv[2], S)
        except Exception as e:                        # une planche illisible ne bloque pas la mesure
            print("ERREUR", p["image"], repr(e)[:200], flush=True)
            continue
        if r:
            res.append(r)
    for r in res:
        print(json.dumps(r, ensure_ascii=False), flush=True)
    t = Counter()
    for r in res:
        for k in ("batiments", "en_zone", "en_zone_bien_lus", "lus", "lus_justes", "lus_hors_zone", "lus_zone_sans_couleur"):
            t[k] += r[k]
    for m in ("5", "10"):
        a = sum(r["surs"][int(m)]["en_zone_lus"] if int(m) in r["surs"] else r["surs"][m]["en_zone_lus"] for r in res)
        b = sum(r["surs"][int(m)]["justes"] if int(m) in r["surs"] else r["surs"][m]["justes"] for r in res)
        print(f"LECTURES NETTES (marge {m} m) : {b} justes sur {a}", flush=True)
    print("SYNTHÈSE", dict(t), "rappel", round(t["en_zone_bien_lus"] / max(1, t["en_zone"]), 3),
          "précision", round(t["lus_justes"] / max(1, t["lus"]), 3))
