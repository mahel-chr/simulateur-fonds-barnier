"""Calage d'une part des plans de zonage PDF (planches/taches.jsonl) sur le cadastre, une part par tâche du workflow planches.yml.

Sortie : sortie/images/<id_gaspar>_<uuid8>_<page>.webp pour chaque page dont le calage passe le contrôle,
et sortie/journal.jsonl avec une ligne par page (contrôle, bornes, erreur).

Avec METHODE=enveloppe : seconde méthode, pour les plans de planches/enveloppe_plans.txt (PDF en ligne mais non calés
sur le cadastre) ; chaque page refusée (ou jamais traitée) est calée sur l'enveloppe réglementaire du plan
(barnier/sig/calage_enveloppe.py).
"""
from collections import Counter
import json
import os, random, resource, sys, time, zlib
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path

import requests
from shapely.geometry import box

from barnier.sig import planches, calage_enveloppe
from barnier.sig.vectorisation import enveloppe_plan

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


@lru_cache(maxsize=8)
def enveloppe(id_gaspar):
    for essai in range(4):
        try:
            return enveloppe_plan(id_gaspar, S, marge_m=0)
        except Exception:
            time.sleep(15 * (essai + 1))
    return None


def caler_document_enveloppe(t, sortie, fin):
    base = {"id_gaspar": t["id_gaspar"], "uuid": t["uuid"], "methode": "enveloppe"}
    env = enveloppe(t["id_gaspar"])
    if env is None or env.is_empty:
        return [{**base, "etat": "sans enveloppe"}]
    try:
        for essai in range(6):
            time.sleep(random.uniform(2, 6))
            r = S.get(t["url"], timeout=300)
            if r.ok and r.content.startswith(b"%PDF"):
                break
            time.sleep(20 * (essai + 1))
        else:
            return [{**base, "etat": "lien mort" if r.status_code == 404 else "pas un PDF"}]
    except Exception as e:
        return [{**base, "etat": "erreur", "erreur": str(e)[:200]}]
    lignes_journal, voulues = [], set(t.get("pages") or [])
    for k, img, meta in planches.pages(r.content, PAGES_MAX):
        if voulues and k not in voulues:
            continue
        if time.time() > fin:
            lignes_journal.append({**base, "page": k, "etat": "non traité (temps)"})
            break
        if meta.get("texte", 0) > 2500:
            continue
        t0 = time.time()
        try:
            c = calage_enveloppe.caler(img, meta, env, planches.plages_m_par_pixel)
        except Exception as e:
            lignes_journal.append({**base, "page": k, "etat": "erreur", "erreur": str(e)[:200]})
            continue
        if c is None:
            lignes_journal.append({**base, "page": k, "etat": "page sans carte"})
            continue
        ligne = {**base, "page": k, "etat": "refusé", "duree_s": round(time.time() - t0), **c["controle"]}
        if c["accepte"]:
            webp, bornes = planches.redresser(img, c["A"], c["utile"])
            nom = f"{t['id_gaspar']}_{t['uuid'][:8]}_{k}_e.webp"
            (sortie / "images" / nom).write_bytes(webp)
            ligne.update({"etat": "calé", "image": nom, "bornes": bornes, "ko": len(webp) // 1024,
                          "A": [c["A"].a, c["A"].b, c["A"].c, c["A"].d, c["A"].e, c["A"].f]})
        lignes_journal.append(ligne)
    return lignes_journal


def taches_enveloppe(T):
    """Documents des plans visés ; pour chaque document, les pages refusées par le calage cadastral (toutes si aucune)."""
    plans = set(Path("planches/enveloppe_plans.txt").read_text().split())
    refusees, traites = {}, set()
    for l in open("planches/journal.jsonl"):
        x = json.loads(l)
        if x.get("methode") == "enveloppe":
            traites.add(x["uuid"])
        elif x.get("etat") == "refusé":
            refusees.setdefault(x["uuid"], set()).add(x["page"])
    out = []
    for t in T:
        if t["id_gaspar"] in plans and t["uuid"] not in traites:
            out.append({**t, "pages": sorted(refusees.get(t["uuid"], ()))})
    return out


def caler_document_enveloppe_sur(t, sortie, fin):
    """Une erreur de rendu (mémoire de MuPDF, objet non sérialisable) reste dans le journal du document."""
    try:
        return caler_document_enveloppe(t, sortie, fin)
    except BaseException as e:
        return [{"id_gaspar": t["id_gaspar"], "uuid": t["uuid"], "methode": "enveloppe", "etat": "erreur",
                 "erreur": f"{type(e).__name__}: {e}"[:200]}]


def limiter_memoire():
    """Plafond de mémoire par processus (5 Go) : une page trop lourde lève MemoryError, journalisée, au lieu de faire
    tomber la machine entière (et de perdre le journal de toute la part)."""
    resource.setrlimit(resource.RLIMIT_AS, (5 * 1024 ** 3, 5 * 1024 ** 3))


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
    travail = caler_document
    if os.environ.get("METHODE") == "enveloppe":
        T = [t for t in taches_enveloppe(T) if zlib.crc32(t["id_gaspar"].encode()) % parts == part]
        travail = caler_document_enveloppe_sur
    elif os.environ.get("VALIDATION"):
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
    with open(sortie / "journal.jsonl", "a") as out, ProcessPoolExecutor(processus, initializer=limiter_memoire if os.environ.get("METHODE") == "enveloppe" else None) as ex:
        for k, lignes in enumerate(ex.map(travail, T, [sortie] * len(T), [fin] * len(T))):
            for l in lignes:
                out.write(json.dumps(l, ensure_ascii=False) + "\n")
            out.flush()
            print(k + 1, "/", len(T), [l["etat"] for l in lignes], flush=True)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4])
