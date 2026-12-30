"""Exporte les zonages moissonnés (et numérisés) pour le site statique : un FlatGeobuf indexé par département."""
import json, sys
from pathlib import Path

import geopandas as gpd
import pandas as pd

src = Path(sys.argv[1]); communes = Path(sys.argv[2]); sortie = Path(sys.argv[3])
sortie.mkdir(parents=True, exist_ok=True)
z = gpd.read_file(src)
z["geometry"] = z.geometry.simplify(0.5, preserve_topology=True)
z = z[~z.geometry.is_empty & z.geometry.notna()].copy()
c = gpd.read_file(communes)[["code_insee" if "code_insee" in gpd.read_file(communes, rows=1).columns else "insee_com", "geometry"]]
c.columns = ["insee", "geometry"]
c = c.to_crs(2154)
c["dep"] = c["insee"].str[:3].where(c["insee"].str.startswith("97"), c["insee"].str[:2])
deps = c.dissolve("dep").reset_index()[["dep", "geometry"]]
j = gpd.sjoin(z, deps, predicate="intersects", how="inner").drop(columns="index_right")
garder = ["id_gaspar", "codezone", "typereg", "nom", "urlfic", "jeu", "source", "origine", "erreur_m", "dep", "geometry"]
for k in ("origine", "erreur_m"):
    if k not in j:
        j[k] = "officielle" if k == "origine" else 0.0
for k in garder[:-1]:
    if k not in ("erreur_m",):
        j[k] = j[k].fillna("").astype(str)
j = j[garder].to_crs(4326)
tot = 0
# la source et le jeu de données, longs et répétés sur chaque zone, vont dans une table par département ({dep}.sources.json)
for vieux in sortie.glob("*.fgb"):
    vieux.unlink()
for vieux in sortie.glob("*.sources.json"):
    vieux.unlink()
for dep, g in j.groupby("dep"):
    paires = g[["source", "jeu"]].drop_duplicates().reset_index(drop=True)
    num = {(s, x): k for k, (s, x) in enumerate(zip(paires.source, paires.jeu))}
    g = g.assign(src=[num[(s, x)] for s, x in zip(g.source, g.jeu)]).drop(columns=["dep", "source", "jeu"])
    p = sortie / f"{dep}.fgb"
    g.to_file(p, driver="FlatGeobuf", SPATIAL_INDEX="YES")
    (sortie / f"{dep}.sources.json").write_text(json.dumps(paires.to_dict("records"), ensure_ascii=False))
    tot += p.stat().st_size
(sortie / "index.json").write_text(json.dumps(sorted(j.dep.unique())))
print(len(j), "zones,", j.dep.nunique(), "départements,", round(tot / 1e6), "Mo")
