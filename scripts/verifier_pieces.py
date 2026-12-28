"""Vérifie que chaque pièce Géorisques utile répond (requête HEAD) et exporte la liste des pièces par plan pour le site."""
import json, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from barnier.documents_georisques import normaliser

TYPES = ("REGLEMENT_PPR", "PLAN_ZONAGES_REGL", "NOTE_PRESENTAT_PPR", "ARRETE_APPROBATION", "ARRETE_APPROBA_MODIF",
         "CARTE_ALEAS_REF", "CARTE_ENJEUX", "PPRI_SAVE_APP_REGLEMENT")
S = requests.Session()
S.headers["User-Agent"] = "simulateur-fonds-barnier"


def etat(url):
    for _ in range(3):
        try:
            r = S.head(url, timeout=60, allow_redirects=True)
            if r.status_code == 200:
                return "pdf" in (r.headers.get("Content-Disposition", "") + r.headers.get("Content-Type", "")).lower()
            if r.status_code == 404:
                return False
        except requests.RequestException:
            pass
    return None


def main(documents, journal, sortie):
    deja = {}
    if Path(journal).exists():
        for l in open(journal):
            j = json.loads(l)
            deja[j["url"]] = j["ok"]
    plans = {}
    for l in open(documents):
        j = json.loads(l)
        plans[j["id_gaspar"]] = [d for d in map(normaliser, j.get("documents", [])) if d["type"] in TYPES]
    a_voir = [d["url"] for ds in plans.values() for d in ds if d["url"] not in deja]
    print(len(a_voir), "pièces à vérifier", flush=True)
    with open(journal, "a") as out, ThreadPoolExecutor(12) as ex:
        for k, (u, ok) in enumerate(zip(a_voir, ex.map(etat, a_voir))):
            deja[u] = ok
            out.write(json.dumps({"url": u, "ok": ok}) + "\n")
            if k % 1000 == 0:
                print(k, flush=True)
    res = {}
    for gid, ds in plans.items():
        ok = [{"type": d["type"], "libelle": d["libelle"], "date": d["date"], "url": d["url"]} for d in ds if deja.get(d["url"])]
        if ok:
            res[gid] = ok
    d = Path(sortie)                                     # site/donnees/pieces : un fichier par plan et un index
    d.mkdir(parents=True, exist_ok=True)
    for gid, v in res.items():
        (d / f"{gid}.json").write_text(json.dumps(v, ensure_ascii=False, separators=(",", ":")))
    (d / "index.json").write_text(json.dumps(sorted(res), separators=(",", ":")))
    n = sum(1 for v in deja.values() if v is False)
    print(len(res), "plans avec pièces vérifiées ;", n, "pièces sans réponse", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:4])
