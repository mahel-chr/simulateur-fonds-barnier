"""Zonages réglementaires publiés seulement en téléchargement (service Atom de Géo-IDE), sans WFS.

Usage : python scripts/moisson_atom.py jeux.json sortie.gpkg journal.jsonl dossier_zip
jeux.json : liste de {"jeu", "jeu_id", "url"} (lien GetResource de atom.geo-ide).
"""
import hashlib, io, json, sys, tempfile, time, zipfile
from pathlib import Path

import geopandas as gpd
import pyogrio
import requests

from barnier import moisson

S = requests.Session()
S.headers["User-Agent"] = "simulateur-fonds-barnier"


def couches_du_zip(contenu: bytes, dossier: Path):
    with zipfile.ZipFile(io.BytesIO(contenu)) as z:
        z.extractall(dossier)
    for p in sorted(list(dossier.rglob("*.shp")) + list(dossier.rglob("*.tab")) + list(dossier.rglob("*.TAB")) + list(dossier.rglob("*.gpkg"))):
        nom = p.stem
        if moisson.RX_ZONAGE.search(nom) or "zone" in nom.lower():
            if not moisson.RX_EXCLU.search(nom):
                yield p


def main(jeux, sortie, journal, dossier_zip):
    jeux = json.load(open(jeux))
    sortie, journal, dossier_zip = Path(sortie), Path(journal), Path(dossier_zip)
    faits = {json.loads(l)["cle"] for l in open(journal)} if journal.exists() else set()
    n = 0
    for j in jeux:
        cle = hashlib.sha1(j["url"].encode()).hexdigest()
        if cle in faits:
            continue
        ligne = {"cle": cle, "url": j["url"], "jeu": j["jeu"], "source_type": "atom"}
        try:
            zp = dossier_zip / f"{cle}.zip"
            if not zp.exists():
                for essai in range(3):
                    r = S.get(j["url"], timeout=300)
                    if r.ok and r.content[:2] == b"PK":
                        zp.write_bytes(r.content)
                        break
                    time.sleep(10 * (essai + 1))
                else:
                    raise ValueError(f"pas une archive ({r.status_code})")
            total = 0
            with tempfile.TemporaryDirectory() as d:
                for p in couches_du_zip(zp.read_bytes(), Path(d)):
                    g = gpd.read_file(p)
                    if g.crs is None:
                        g = g.set_crs(2154)
                    g = moisson.normaliser(g, j["url"], p.stem, j["jeu"])
                    if len(g):
                        pyogrio.write_dataframe(g, sortie, layer="zones", append=sortie.exists(), driver="GPKG")
                        total += len(g)
                        ligne.setdefault("id_gaspar", []).extend(sorted(set(g["id_gaspar"].dropna()))[:50])
            ligne.update({"etat": "ok", "zones": total})
            n += total
        except Exception as e:
            ligne.update({"etat": "echec", "erreur": str(e)[:200]})
        with open(journal, "a", encoding="utf-8") as f:
            f.write(json.dumps(ligne, ensure_ascii=False) + "\n")
        print(ligne["etat"], ligne.get("zones"), j["jeu"][:70], flush=True)
    print(n, "zones")


if __name__ == "__main__":
    main(*sys.argv[1:5])
