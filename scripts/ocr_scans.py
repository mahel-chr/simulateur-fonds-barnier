"""Seconde passe : règlements scannés (sans texte) lus par OCR, en priorité ceux des plans dont le zonage est connu."""
import json, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pyogrio

from barnier import fiches as store
from barnier.lecture import fiches as lire_fiches
from barnier.tri import texte_par_page

PIECES = Path.home() / "barnier_data" / "pieces_georisques"


def lire(t):
    gid, zones, d = t
    try:
        pages = texte_par_page(str(PIECES / f"{d['uuid']}.pdf"), ocr=True, dpi=200)
        nom = f"{d['libelle']} ({d.get('date') or 's.d.'})"
        fs, rap = lire_fiches(gid, zones, pages, nom)
        rap["tri"] = {"nature": "scan", "ocr": "Tesseract, 200 dpi"}
        store.enregistrer(fs, rap, {"fichier": nom, "url": d["url"], "origine": "Géorisques, fiche PPR",
                                    "lecture": "automatisée après OCR (règles et référentiel), à relire"}, ecraser=False)
        return {"id_gaspar": gid, "uuid": d["uuid"], "etat": "ok", "obligatoires": sorted({p.mesure for f in fs for p in f.obligatoires})}
    except Exception as e:
        return {"id_gaspar": gid, "uuid": d["uuid"], "etat": "erreur", "erreur": str(e)[:200]}


def main(documents, gpkg, journal_lecture, journal_ocr, seulement_zones=True, processus=2):
    z = pyogrio.read_dataframe(gpkg, columns=["id_gaspar", "codezone", "nom"], read_geometry=False)
    z["zone"] = z.codezone.fillna(z.nom).fillna("zone sans code").astype(str).str.strip()
    zones = z.groupby("id_gaspar").zone.apply(lambda s: sorted(set(s))).to_dict()
    docs = {d["uuid"]: (j["id_gaspar"], d) for j in map(json.loads, open(documents)) for d in j["documents"]}
    scans = [j["uuid"] for j in map(json.loads, open(journal_lecture)) if j["etat"] == "scan"]
    deja = {json.loads(l)["uuid"] for l in open(journal_ocr)} if Path(journal_ocr).exists() else set()
    taches = []
    for u in scans:
        gid, d = docs[u]
        if u in deja or (seulement_zones and gid not in zones):
            continue
        taches.append((gid, zones.get(gid, ["*"]), d))
    taches.sort(key=lambda t: t[1] == ["*"])
    print(len(taches), "scans à lire par OCR", flush=True)
    with open(journal_ocr, "a") as out, ProcessPoolExecutor(processus) as ex:
        for k, r in enumerate(ex.map(lire, taches)):
            out.write(json.dumps(r, ensure_ascii=False) + "\n"); out.flush()
            print("ocr", k + 1, "/", len(taches), flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], seulement_zones="--tous" not in sys.argv, processus=4)
