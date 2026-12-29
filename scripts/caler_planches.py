"""Calage d'une part des plans de zonage PDF (planches/taches.jsonl) sur le cadastre, une part par tâche du workflow planches.yml.

Sortie : sortie/images/<id_gaspar>_<uuid8>_<page>.webp pour chaque page dont le calage passe le contrôle,
et sortie/journal.jsonl avec une ligne par page (contrôle, bornes, erreur).
"""
from collections import Counter
import json
import os, random, sys, time, zlib
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path

import requests
from shapely.geometry import box

from barnier.sig import planches

EMPRISE_MAX_M = 40_000
PAGES_MAX = 30
S = requests.Session()
S.headers["User-Agent"] = "simulateur-fonds-barnier"


@lru_cache(maxsize=4)
def cadastre(bbox):
    return planches.cadastre(box(*bbox), S)


def caler_document(t, sortie, fin):
    lignes_journal = []
    base = {"id_gaspar": t["id_gaspar"], "uuid": t["uuid"]}
    x0, y0, x1, y1 = t["emprise_l93"]
    if max(x1 - x0, y1 - y0) > EMPRISE_MAX_M:
        return [{**base, "etat": "emprise trop grande"}]
    try:
        for essai in range(6):                 # très sollicité, Géorisques répond parfois 404 ou par une page HTML
            time.sleep(random.uniform(2, 6))
            r = S.get(t["url"], timeout=300)
            if r.ok and r.content.startswith(b"%PDF"):
                break
            time.sleep(20 * (essai + 1))
        else:
            return [{**base, "etat": "lien mort" if r.status_code == 404 else "pas un PDF"}]
        lig = cadastre(tuple(t["emprise_l93"]))
        if len(lig) < 200:
            return [{**base, "etat": "cadastre absent"}]
    except Exception as e:
        return [{**base, "etat": "erreur", "erreur": str(e)[:200]}]
    for k, img, meta in planches.pages(r.content, PAGES_MAX):
        if time.time() > fin:
            lignes_journal.append({**base, "page": k, "etat": "non traité (temps)"})
            break
        t0 = time.time()
        if meta.get("texte", 0) > 2500 or planches.traits(img[::8, ::8]).mean() < 0.004:
            lignes_journal.append({**base, "page": k, "etat": "page sans carte"})
            continue
        try:
            c = planches.caler_traits(img, lig, planches.plages_m_par_pixel(meta))
        except Exception as e:
            lignes_journal.append({**base, "page": k, "etat": "erreur", "erreur": str(e)[:200]})
            continue
        ligne = {**base, "page": k, "etat": "refusé", "duree_s": round(time.time() - t0)}
        if c:
            ctl = {x: v for x, v in c["controle"].items() if x != "utile"}
            ligne.update({"m_par_pixel": round(c["m_par_pixel"], 4), **{x: float(v) if v is not None else None for x, v in ctl.items()}})
            if c["accepte"]:
                webp, bornes = planches.redresser(img, c["A"], c["controle"]["utile"])
                nom = f"{t['id_gaspar']}_{t['uuid'][:8]}_{k}.webp"
                (sortie / "images" / nom).write_bytes(webp)
                ligne.update({"etat": "calé", "image": nom, "bornes": bornes, "ko": len(webp) // 1024,
                              "A": [c["A"].a, c["A"].b, c["A"].c, c["A"].d, c["A"].e, c["A"].f]})
        lignes_journal.append(ligne)
    return lignes_journal


def main(taches, part, parts, sortie, duree_max_s=5.3 * 3600, processus=2):
    sortie = Path(sortie)
    (sortie / "images").mkdir(parents=True, exist_ok=True)
    fin = time.time() + duree_max_s
    T = [json.loads(l) for l in open(taches)]
    # reprise : documents déjà traités dans une passe précédente (journal du dépôt), sauf échecs de téléchargement
    faits = set()
    if Path("planches/journal.jsonl").exists():
        for l in open("planches/journal.jsonl"):
            x = json.loads(l)
            if x.get("etat") not in ("pas un PDF", "erreur", "non traité (temps)"):
                faits.add(x["uuid"])
    if os.environ.get("VALIDATION"):
        # échantillon de contrôle : plans dont le zonage officiel est publié, un document par plan, réparti par département
        par_plan = {}
        for t in T:
            if t["zonage_officiel"]:
                par_plan.setdefault(t["id_gaspar"], t)
        T = sorted(par_plan.values(), key=lambda t: zlib.crc32(t["uuid"].encode()))
        vus = Counter()
        T = [t for t in T if (vus.update([t["id_gaspar"][:2]]) or vus[t["id_gaspar"][:2]] <= 6)][:int(os.environ["VALIDATION"])]
        T = [t for t in T if zlib.crc32(t["id_gaspar"].encode()) % parts == part]
    else:
        T = [t for t in T if not t["zonage_officiel"] and t["uuid"] not in faits and zlib.crc32(t["id_gaspar"].encode()) % parts == part]
    print(len(T), "plans de zonage dans cette part", flush=True)
    with open(sortie / "journal.jsonl", "a") as out, ProcessPoolExecutor(processus) as ex:
        for k, lignes in enumerate(ex.map(caler_document, T, [sortie] * len(T), [fin] * len(T))):
            for l in lignes:
                out.write(json.dumps(l, ensure_ascii=False) + "\n")
            out.flush()
            print(k + 1, "/", len(T), [l["etat"] for l in lignes], flush=True)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4])
