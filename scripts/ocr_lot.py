"""OCR d'une part des règlements scannés listés dans ocr/taches.jsonl (une part par tâche du workflow ocr.yml)."""
import json, sys, tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import requests

from barnier import fiches as store
from barnier.lecture import fiches as lire_fiches
from barnier.tri import texte_par_page


def lire(t):
    try:
        r = requests.get(t["url"], timeout=300)
        r.raise_for_status()
        if not r.content.startswith(b"%PDF"):
            return {**t, "etat": "erreur", "erreur": "pas un PDF"}
        with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
            f.write(r.content); f.flush()
            pages = texte_par_page(f.name, ocr=True, dpi=200)
        nom = f"{t['libelle']} ({t.get('date') or 's.d.'})"
        fs, rap = lire_fiches(t["id_gaspar"], t["zones"], pages, nom)
        rap["tri"] = {"nature": "scan", "ocr": "Tesseract, 200 dpi"}
        store.enregistrer(fs, rap, {"fichier": nom, "url": t["url"], "origine": "Géorisques, fiche PPR",
                                    "lecture": "automatisée après OCR (règles et référentiel), à relire"}, ecraser=False)
        return {"id_gaspar": t["id_gaspar"], "uuid": t["uuid"], "etat": "ok",
                "obligatoires": sorted({p.mesure for x in fs for p in x.obligatoires})}
    except Exception as e:
        return {"id_gaspar": t["id_gaspar"], "uuid": t["uuid"], "etat": "erreur", "erreur": str(e)[:200]}


def main(taches, part, parts, journal):
    T = [json.loads(l) for k, l in enumerate(open(taches)) if k % parts == part]
    print(len(T), "règlements dans cette part", flush=True)
    with open(journal, "a") as out, ProcessPoolExecutor(4) as ex:
        for k, r in enumerate(ex.map(lire, T)):
            out.write(json.dumps(r, ensure_ascii=False) + "\n"); out.flush()
            print("ocr", k + 1, "/", len(T), r["etat"], flush=True)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4])
