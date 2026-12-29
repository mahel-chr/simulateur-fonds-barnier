"""Moisson nationale des zonages réglementaires PPR publiés par les DDT.

Sources : couches CNIG de la Géoplateforme, et services WFS listés sur data.gouv.fr
(Géo-IDE pour la plupart des DDT, open-datara en Auvergne-Rhône-Alpes).
Chaque couche est lue entière, ses champs normalisés au géostandard CNIG PPR
(id_gaspar, codezone, typereg, nom, nomfic, urlfic), puis écrite dans un
GeoPackage national indexé (Lambert-93) avec la source et la date de moisson.

Les identifiants GASPAR des couches ne sont pas toujours ceux de GASPAR
(ex. « PPRN-I_2023_0069 ») : le rattachement au plan se fait alors à la requête,
par la servitude PM1 du GPU au point (voir `pipeline`).
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import geopandas as gpd
import pandas as pd
import pyogrio

from .sources.http import get

RX_ZONAGE = re.compile(r"zone?_?reg|zonage|zon_reg|reglementaire|r[eé]glementaire|n_zonage|pprn?_?z", re.I)
RX_EXCLU = re.compile(r"al[eé]a|alea|enjeu|perim|p[eé]rim[eè]tre|isocote|cote|ouvrage|repere|hauteur|vitesse|pprt|techno", re.I)
CHAMPS = {  # géostandard CNIG PPR, puis anciennes versions (COVADIS) et variantes rencontrées
    "id_gaspar": ["id_gaspar", "idgaspar", "code_gaspar", "codeproced", "gaspar"],
    "codezone": ["codezone", "code_zone", "codezonere", "codzone", "cod_zone", "zone", "zonage", "libzone", "libsemio", "code"],
    "typereg": ["typereg", "type_reg", "typereglem", "typ_reg"],
    "nom": ["nom", "libellezon", "libelle", "lib_zone", "nom_zone", "obszon", "designation"],
    "nomfic": ["nomfic"], "urlfic": ["urlfic", "site_web"],
    "nom_doc": ["nom_doc", "nomdoc", "nom_ppr", "libppr", "nom_plan"]}


def services_data_gouv(requetes=("zonage reglementaire PPR", "zone_reg_pprn", "PPRN zonage", "PPRI zonage reglementaire",
                                  "plan de prevention des risques zonage", "PPR zonage réglementaire")) -> list[dict]:
    vus, out = set(), []
    for q in requetes:
        for page in range(1, 10):
            try:
                r = get("https://www.data.gouv.fr/api/1/datasets/", {"q": q, "page_size": 100, "page": page})
                d = r.json()
            except Exception:
                break
            if not d.get("data"):
                break
            for ds in d["data"]:
                for res in ds.get("resources", []):
                    if (res.get("format") or "").lower() != "wfs":
                        continue
                    base = _base_wfs(res["url"])
                    if base and base not in vus:
                        vus.add(base)
                        out.append({"url": base, "jeu": ds["title"], "organisation": (ds.get("organization") or {}).get("name"),
                                    "jeu_id": ds["id"]})
    return out


def _base_wfs(url: str) -> str | None:
    u = urlparse(url)
    if "rie.gouv.fr" in u.netloc:                    # réseau interministériel : inaccessible d'internet
        return None
    q = {k: v for k, v in parse_qs(u.query).items() if k.lower() not in ("service", "request", "version", "typename", "typenames")}
    return urlunparse(u._replace(query=urlencode(q, doseq=True)))


def _avec(base: str, **p) -> str:
    sep = "&" if "?" in base else "?"
    return base + sep + urlencode(p)


def couches(base: str) -> list[str]:
    r = get(_avec(base, SERVICE="WFS", REQUEST="GetCapabilities", VERSION="2.0.0"), timeout=90)
    noms = re.findall(r"<(?:wfs:)?FeatureType>.*?<(?:wfs:)?Name>([^<]+)</(?:wfs:)?Name>.*?(?:<(?:wfs:)?Title>([^<]*)</)?", r.text, re.S)
    return [n for n, t in noms if RX_ZONAGE.search(n + " " + (t or "")) and not RX_EXCLU.search(n)]


def normaliser(g: gpd.GeoDataFrame, source: str, couche: str, jeu: str) -> gpd.GeoDataFrame:
    cols = {c.lower(): c for c in g.columns}
    out = {}
    for cible, candidats in CHAMPS.items():
        serie = pd.Series([pd.NA] * len(g), dtype="string", index=g.index)
        for x in candidats:                    # premier champ renseigné, ligne par ligne
            if x in cols:
                v = g[cols[x]].astype("string").str.strip()
                v = v.mask(v.isin(["", "None", "nan", "NaN", "?"]))
                serie = serie.fillna(v)
        out[cible] = serie
    df = gpd.GeoDataFrame(out, geometry=g.geometry.values, crs=g.crs)
    df["typereg"] = df["typereg"].str.zfill(2)
    df["source"] = source
    df["couche"] = couche
    df["jeu"] = jeu
    df["date_moisson"] = datetime.now(timezone.utc).date().isoformat()
    df = df[df.geometry.notna() & ~df.geometry.is_empty]
    df = df[df.geom_type.isin(["Polygon", "MultiPolygon"])]
    return df.to_crs("EPSG:2154")


def _page_wfs(url: str, essais: int = 3) -> gpd.GeoDataFrame:
    """Une page WFS ; réessaie, et relit en Latin-1 un GML déclaré UTF-8 qui ne l'est pas."""
    erreur = None
    for _ in range(essais):
        try:
            r = get(url, cache=False, timeout=300)
            if not r.content.strip():
                raise ValueError("réponse vide")
            try:
                return gpd.read_file(io.BytesIO(r.content))
            except Exception:
                return gpd.read_file(io.BytesIO(r.content.decode("latin-1").encode("utf-8")))
        except Exception as e:
            erreur = e
    raise erreur


def lire_couche(base: str, couche: str, jeu: str, pas: int = 5000) -> gpd.GeoDataFrame:
    morceaux, debut = [], 0
    while True:
        url = _avec(base, SERVICE="WFS", VERSION="2.0.0", REQUEST="GetFeature", TYPENAMES=couche,
                    SRSNAME="EPSG:4326", COUNT=pas, STARTINDEX=debut)
        g = _page_wfs(url) if pas <= 1000 else gpd.read_file(url)
        if g.empty:
            break
        morceaux.append(g)
        if len(g) < pas:
            break
        debut += pas
    if not morceaux:
        return gpd.GeoDataFrame()
    g = pd.concat(morceaux, ignore_index=True)
    g = gpd.GeoDataFrame(g, geometry="geometry", crs=morceaux[0].crs or "EPSG:4326")
    return normaliser(g, base, couche, jeu)


def moissonner(sortie: Path, journal: Path, services: list[dict], travailleurs: int = 6, pas: int = 5000) -> dict:
    """Écrit toutes les zones dans `sortie` (couche `zones`) et le journal des services (JSON lignes)."""
    faits = set()
    if journal.exists():
        faits = {d["cle"] for d in map(json.loads, filter(str.strip, journal.read_text().splitlines())) if d["etat"] == "ok"}
    taches = []
    for s in services:
        try:
            for c in couches(s["url"]):
                cle = hashlib.sha1((s["url"] + c).encode()).hexdigest()
                if cle not in faits:
                    taches.append((s, c, cle))
        except Exception as e:
            _journal(journal, {"cle": hashlib.sha1(s["url"].encode()).hexdigest(), "url": s["url"], "etat": "capabilities_echec", "erreur": str(e)[:200]})
    stats = {"couches": len(taches), "ok": 0, "echecs": 0, "zones": 0}
    with ThreadPoolExecutor(travailleurs) as ex:
        futs = {ex.submit(lire_couche, s["url"], c, s["jeu"], pas): (s, c, cle) for s, c, cle in taches}
        for f in as_completed(futs):
            s, c, cle = futs[f]
            try:
                g = f.result()
                if len(g):
                    pyogrio.write_dataframe(g, sortie, layer="zones", append=sortie.exists(), driver="GPKG")
                stats["ok"] += 1
                stats["zones"] += len(g)
                _journal(journal, {"cle": cle, "url": s["url"], "couche": c, "jeu": s["jeu"], "etat": "ok", "zones": len(g),
                                   "id_gaspar": sorted({x for x in g["id_gaspar"].dropna().unique()})[:50] if len(g) else []})
            except Exception as e:
                stats["echecs"] += 1
                _journal(journal, {"cle": cle, "url": s["url"], "couche": c, "jeu": s["jeu"], "etat": "echec", "erreur": str(e)[:200]})
    return stats


def _journal(p: Path, d: dict):
    d["date"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(d, ensure_ascii=False) + "\n")


def zones_autour(chemin: Path, emprise_l93, marge_m: float = 5.0) -> list[dict]:
    """Zones moissonnées qui touchent l'emprise (lecture par boîte, index R-Tree du GeoPackage)."""
    if not chemin.exists():
        return []
    x0, y0, x1, y1 = emprise_l93.buffer(marge_m).bounds
    g = pyogrio.read_dataframe(chemin, layer="zones", bbox=(x0, y0, x1, y1))
    def texte(v):
        return None if v is None or (isinstance(v, float) and v != v) else str(v).strip() or None
    return [{"code_zone": texte(r.codezone) or texte(r.nom) or "zone sans code", "typereg": texte(r.typereg), "nom": texte(r.nom), "id_gaspar": texte(r.id_gaspar),
             "nom_doc": texte(r.nom_doc), "urlfic": texte(r.urlfic), "source": r.source, "jeu": r.jeu, "geom_l93": r.geometry}
            for r in g.itertuples()]
