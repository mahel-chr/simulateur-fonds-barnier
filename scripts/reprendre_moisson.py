"""Reprend les couches de zonage dont la moisson a échoué (pages de 200 objets, GML mal encodé)."""
import json, sys
from pathlib import Path

import pyogrio

from barnier.moisson import _journal, lire_couche

sortie, journal = Path(sys.argv[1]), Path(sys.argv[2])
lignes = [json.loads(l) for l in open(journal)]
ok = {l["cle"] for l in lignes if l["etat"] == "ok"}
echecs = {l["cle"]: l for l in lignes if l["etat"] == "echec" and l["cle"] not in ok}
n = 0
for cle, l in echecs.items():
    try:
        g = lire_couche(l["url"], l["couche"], l["jeu"], pas=200)
        if len(g):
            pyogrio.write_dataframe(g, sortie, layer="zones", append=True, driver="GPKG")
        n += len(g)
        _journal(journal, {"cle": cle, "url": l["url"], "couche": l["couche"], "jeu": l["jeu"], "etat": "ok", "zones": len(g),
                           "id_gaspar": sorted({x for x in g["id_gaspar"].dropna().unique()})[:50] if len(g) else []})
        print("ok", l["couche"], len(g), flush=True)
    except Exception as e:
        print("échec", l["couche"], str(e)[:120], flush=True)
print(n, "zones ajoutées")
