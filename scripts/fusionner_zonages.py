"""Fusionne la moisson nationale et les moissons complémentaires, sans doublon.

Usage : python scripts/fusionner_zonages.py sortie.gpkg base.gpkg complement1.gpkg [complement2.gpkg ...]
Les zones des moissons complémentaires ne sont gardées que si leur identifiant GASPAR existe
(livrables/couverture_nationale.csv) : une couche sans identifiant n'est pas rattachable sans risque.
Doublon : même plan, même code de zone, même surface (au m²) et même point intérieur (au mètre).
"""
import csv, sys
from pathlib import Path

import pandas as pd
import pyogrio

R = Path(__file__).resolve().parent.parent
plans = {p["id_gaspar"] for p in csv.DictReader(open(R / "livrables/couverture_nationale.csv", encoding="utf-8"), delimiter=";")}
sortie, base, *complements = map(Path, sys.argv[1:])
morceaux = [pyogrio.read_dataframe(base, layer="zones")]
for c in complements:
    g = pyogrio.read_dataframe(c, layer="zones")
    avant = len(g)
    g = g[g["id_gaspar"].isin(plans)]
    print(c.name, avant, "zones,", len(g), "rattachées à un plan GASPAR")
    morceaux.append(g)
z = pd.concat(morceaux, ignore_index=True)
z = z.set_geometry("geometry").to_crs(2154)
z = z[z.geometry.notna() & ~z.geometry.is_empty]
p = z.geometry.representative_point()
cle = (z["id_gaspar"].fillna("") + "|" + z["codezone"].fillna("") + "|" + z.geometry.area.round().astype("int64").astype(str)
       + "|" + p.x.round().astype("int64").astype(str) + "|" + p.y.round().astype("int64").astype(str))
avant = len(z)
z = z[~cle.duplicated()]
print(avant, "zones,", len(z), "après retrait des doublons,", z["id_gaspar"].nunique(), "plans")
if sortie.exists():
    sortie.unlink()
pyogrio.write_dataframe(z, sortie, layer="zones", driver="GPKG", promote_to_multi=True)
