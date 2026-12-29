"""Mesure zone par zone de la lecture des planches (légende, hachures) contre les zonages officiels.

Pour chaque planche de contrôle : lecture de la légende dans le PDF d'origine, modèles de zones, vectorisation, puis,
bâtiment par bâtiment (BD TOPO, emprise élargie de 2 m, part ≥ 30 %), comparaison du code de zone lu avec la zone
officielle rattachée à la même zone GASPAR. La lecture par familles de couleur seule (méthode précédente) est mesurée
sur les mêmes bâtiments.

Usage : python scripts/mesurer_zones.py <sortie de caler_planches> <dossier des PDF> planches/taches.jsonl
"""
import glob
import json
import os
import sys
from collections import Counter

import cv2
import geopandas as gpd
import pandas as pd
import pyogrio
import requests
from pyproj import Transformer
from shapely.geometry import box

from barnier.sig import legende as LG
from barnier.sig import planches as pl
from barnier.sig.seuils_planches import CONTROLE
from barnier.sig.vectorisation import famille_de_zone, correspondance, enveloppe_plan, modeles_de_zones, vectoriser_planche, vectoriser_zones
from barnier.sources import api

WGS_VERS_L93 = Transformer.from_crs(4326, 2154, always_xy=True)
MARGES = (5, 10)


def code_officiel(r, zg):
    """Zone GASPAR correspondant à une zone du zonage officiel (code identique, sinon libellé)."""
    cz = LG._sans_accents(str(r.codezone or ""))
    for z in zg:
        if cz and cz in (LG._sans_accents(z.get("codeZone") or ""), LG._sans_accents(z.get("nom") or "")):
            return z.get("codeZone") or z.get("nom")
    sc = sorted(((LG._score(f"{r.codezone or ''} {r.nom or ''}", z), k) for k, z in enumerate(zg)), reverse=True)
    if sc and sc[0][0] >= 2 and (len(sc) == 1 or sc[1][0] < sc[0][0]):
        z = zg[sc[0][1]]
        return z.get("codeZone") or z.get("nom")
    return None


def lire_batiments(bati, couche, col):
    zone = bati.geometry.buffer(2)
    if couche.empty:
        return [None] * len(bati)
    j = gpd.overlay(gpd.GeoDataFrame({"i": range(len(bati))}, geometry=zone, crs=2154), couche[[col, "geometry"]],
                    how="intersection", keep_geom_type=True)
    j["part"] = j.area / zone.area.values[j.i]
    j = j[j.part >= 0.3].sort_values("part").groupby("i").last()
    return [j[col].get(i) for i in range(len(bati))]


def nettes(bati, couche, col, vrai):
    out = {}
    zone = bati.geometry.buffer(2)
    for marge in MARGES:
        ok = tot = 0
        dedans = [(c, g.buffer(-marge)) for c, g in zip(couche[col], couche.geometry)] if not couche.empty else []
        for i, z in enumerate(zone):
            c = next((c for c, g in dedans if not g.is_empty and g.contains(z)), None)
            if c is not None:
                tot += 1; ok += vrai[i] == c
        out[marge] = [ok, tot]
    return out


def mesurer(p, S):
    gid = p["id_gaspar"]
    rgba = cv2.imread(p["image"], cv2.IMREAD_UNCHANGED)
    (s, o), (n, e) = p["bornes"]
    x0, y0 = WGS_VERS_L93.transform(o, s); x1, y1 = WGS_VERS_L93.transform(e, n)
    cadre = box(x0, y0, x1, y1)
    zg = (api.detail_plan(gid).get("zonageReglementaire") or {}).get("listTypeReg", []) or []
    env = enveloppe_plan(gid, S)
    off = pd.concat([pyogrio.read_dataframe(f, bbox=(o, s, e, n), where=f"id_gaspar = '{gid}'") for f in p["fgb"]])
    if off.empty or env is None or not zg:
        return None
    off = gpd.GeoDataFrame(off, geometry="geometry", crs=4326).to_crs(2154)
    off = off[off.origine.fillna("") != "numerisee"] if "origine" in off else off
    off["code"] = [code_officiel(r, zg) for r in off.itertuples()]
    off["fam"] = [famille_de_zone(r.nom, r.codezone) for r in off.itertuples()]
    off_ok = off[off.code.notna()]
    cad = pl.cadastre(cadre, S)
    # méthode précédente : familles de couleur
    corr = correspondance(zg)
    v1 = vectoriser_planche(rgba, p["bornes"], 1.5, 500, cadastre_l93=cad)
    v1 = v1[v1.famille.isin(list(corr))].copy()
    v1["code"] = [corr[f].get("codeZone") or corr[f].get("nom") for f in v1.famille]
    # nouvelle méthode : légende + hachures
    cases = []
    if p.get("pdf") and os.path.exists(p["pdf"]):
        cases = LG.rattacher(LG.lire(open(p["pdf"], "rb").read(), p["page"]), zg)
    modeles, autres = modeles_de_zones(zg, cases)
    v2 = vectoriser_zones(rgba, p["bornes"], modeles, autres, cadastre_l93=cad).rename(columns={"code_zone": "code"})
    for v in (v1, v2):
        if not v.empty:
            v["geometry"] = v.geometry.intersection(env)
    v1 = v1[~v1.is_empty & (v1.area >= 400)] if not v1.empty else v1
    v2 = v2[~v2.is_empty & (v2.area >= 400)] if not v2.empty else v2
    bati = pl.batiments(cadre, S)
    bati = bati[bati.within(cadre)].reset_index(drop=True)
    if bati.empty:
        return None
    vrai = lire_batiments(bati, off_ok, "code")
    vrai_fam = lire_batiments(bati, off[off.fam.notna()], "fam")
    res = {"id_gaspar": gid, "image": os.path.basename(p["image"]), "batiments": len(bati),
           "en_zone": sum(1 for v in vrai if v), "zones_gaspar": [z.get("codeZone") for z in zg],
           "legende": [(c.libelle[:40], c.code_zone, c.hachuree) for c in cases],
           "modeles": [(m["code_zone"], m["source"], m["hachuree"]) for m in modeles]}
    for nom, v in (("v1", v1), ("v2", v2)):
        lu = lire_batiments(bati, v, "code") if not v.empty else [None] * len(bati)
        res[nom] = {"lus": sum(1 for a in lu if a), "justes": sum(1 for a, b in zip(lu, vrai) if a and a == b),
                    "en_zone_lus": sum(1 for a, b in zip(lu, vrai) if a and b),
                    "confusions": dict(Counter(f"{a}>{b}" for a, b in zip(lu, vrai) if a and a != b).most_common(5)),
                    "nettes": nettes(bati, v, "code", vrai) if not v.empty else {m: [0, 0] for m in MARGES}}
        if nom == "v2" and not v.empty:
            for src in ("légende", "nom de la zone"):
                vs = v[v.source == src]
                res[nom][f"nettes_{src}"] = nettes(bati, vs, "code", vrai) if not vs.empty else {m: [0, 0] for m in MARGES}
            res[nom]["nettes_couleur"] = nettes(bati, v, "famille", vrai_fam)
    return res


def planches_controle(sortie, pdfs, taches):
    T = {json.loads(l)["uuid"]: json.loads(l) for l in open(taches)}
    out = []
    for f in glob.glob(f"{sortie}/**/journal.jsonl", recursive=True):
        for l in open(f):
            x = json.loads(l)
            if x.get("etat") != "calé" or (x.get("ecart_median_m") or 99) > CONTROLE["ecart_median_max_m"] \
                    or (x.get("m_par_pixel") or 0) < CONTROLE["m_par_pixel_min"]:
                continue
            com = T.get(x["uuid"], {}).get("communes", [])
            deps = sorted({c[:3] if c.startswith("97") else c[:2] for c in com})
            fgb = [q for q in (f"site/donnees/zonages/{d}.fgb" for d in deps) if os.path.exists(q)]
            img = glob.glob(f"{sortie}/**/images/{x['image']}", recursive=True)
            if fgb and img:
                out.append({"id_gaspar": x["id_gaspar"], "image": img[0], "bornes": x["bornes"], "fgb": fgb,
                            "page": x["page"], "pdf": os.path.join(pdfs, f"{x['uuid']}.pdf")})
    return out


if __name__ == "__main__":
    S = requests.Session()
    tot = {k: Counter() for k in ("v1", "v2")}
    for p in planches_controle(*sys.argv[1:4]):
        try:
            r = mesurer(p, S)
        except Exception as e:
            print("ERREUR", p["image"], repr(e)[:300], flush=True)
            continue
        if not r:
            continue
        print(json.dumps(r, ensure_ascii=False), flush=True)
        for k in ("v1", "v2"):
            tot[k]["en_zone"] += r["en_zone"]
            for c in ("lus", "justes", "en_zone_lus"):
                tot[k][c] += r[k][c]
            for m in MARGES:
                tot[k][f"nettes{m}_justes"] += r[k]["nettes"][m][0]
                tot[k][f"nettes{m}"] += r[k]["nettes"][m][1]
                for x in ("légende", "nom de la zone", "couleur"):
                    q = r[k].get(f"nettes_{x}")
                    if q:
                        tot[k][f"{x}{m}_justes"] += q[m][0]; tot[k][f"{x}{m}"] += q[m][1]
    for k, t in tot.items():
        print("SYNTHÈSE", k, dict(t), "précision", round(t["justes"] / max(1, t["lus"]), 3),
              "rappel", round(t["justes"] / max(1, t["en_zone"]), 3), flush=True)
