"""Lecture par lots des règlements liés aux zonages moissonnés (lecture automatisée par règles ; fiches « à relire »).

Pour chaque plan : règlement(s) donnés par le champ urlfic des zones DDT. Quand une zone a son propre
fichier (Haute-Savoie : un règlement par zone), la fiche de cette zone vient de ce fichier seul.
Les documents scannés (sans texte) sont signalés et laissés de côté : ils demandent l'OCR.
"""
import hashlib, json, sys, traceback
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path

import pyogrio
import requests

from barnier import fiches as store
from barnier.lecture import fiches as lire_fiches
from barnier.tri import texte_par_page, trier

PIECES = Path.home() / "barnier_data" / "pieces"
PIECES.mkdir(parents=True, exist_ok=True)
S = requests.Session()
S.headers["User-Agent"] = "simulateur-fonds-barnier"


def telecharger(url):
    p = PIECES / (hashlib.sha1(url.encode()).hexdigest()[:16] + ".pdf")
    if p.exists() and p.stat().st_size > 0:
        return url, p, None
    try:
        r = S.get(url.replace("http://piece-jointe", "https://piece-jointe"), timeout=120)
        r.raise_for_status()
        if not r.content.startswith(b"%PDF"):
            return url, None, "pas un PDF"
        p.write_bytes(r.content)
        return url, p, None
    except Exception as e:
        return url, None, str(e)[:120]


def lire(tache):
    id_gaspar, zones, url, chemin = tache
    try:
        t = trier(str(chemin), chercher_tableaux=False)
        if t.nature == "scan":
            return {"id_gaspar": id_gaspar, "url": url, "etat": "scan"}
        pages = texte_par_page(str(chemin))
        nom = url.rsplit("/", 1)[-1]
        fs, rap = lire_fiches(id_gaspar, zones, pages, nom)
        rap["tri"] = {"nature": t.nature, "part_lisible": round(t.part_lisible, 3)}
        store.enregistrer(fs, rap, {"fichier": nom, "url": url, "lecture": "automatisée (règles et référentiel), à relire"})
        return {"id_gaspar": id_gaspar, "url": url, "etat": "ok", "zones": zones,
                "obligatoires": sorted({p.mesure for f in fs for p in f.obligatoires}),
                "sections": len(rap["sections_lues"]), "controles": len(rap["controles"])}
    except Exception as e:
        return {"id_gaspar": id_gaspar, "url": url, "etat": "erreur", "erreur": f"{type(e).__name__}: {e}"[:200]}


def main(gpkg, journal):
    d = pyogrio.read_dataframe(gpkg, columns=["id_gaspar", "codezone", "nom", "urlfic"], read_geometry=False)
    d = d[d.urlfic.notna() & d.id_gaspar.notna() & (d.id_gaspar != "")]
    d["zone"] = d.codezone.fillna(d.nom).fillna("zone sans code").astype(str).str.strip()
    # un fichier propre à une zone -> fiche de cette zone ; sinon fichier commun au plan
    taches = defaultdict(set)
    for (gid, url), g in d.groupby(["id_gaspar", "urlfic"]):
        taches[(gid, url)] |= set(g.zone)
    deja = set()
    if Path(journal).exists():
        deja = {(j["id_gaspar"], j["url"]) for j in map(json.loads, open(journal)) if j["etat"] in ("ok", "scan")}
    a_faire = [(k, sorted(v)) for k, v in taches.items() if k not in deja]
    print(len(taches), "couples plan/règlement,", len(a_faire), "à lire", flush=True)
    urls = sorted({u for (_, u), _ in a_faire})
    fichiers = {}
    with ThreadPoolExecutor(8) as ex:
        for i, (u, p, err) in enumerate(ex.map(telecharger, urls)):
            fichiers[u] = (p, err)
            if i % 200 == 0:
                print("téléchargés", i, flush=True)
    out = open(journal, "a")
    lisibles = []
    for (gid, u), zones in a_faire:
        p, err = fichiers[u]
        if p is None:
            out.write(json.dumps({"id_gaspar": gid, "url": u, "etat": "telechargement", "erreur": err}, ensure_ascii=False) + "\n")
        else:
            lisibles.append((gid, zones, u, p))
    with ProcessPoolExecutor(4) as ex:
        for i, r in enumerate(ex.map(lire, lisibles, chunksize=4)):
            out.write(json.dumps(r, ensure_ascii=False) + "\n"); out.flush()
            if i % 100 == 0:
                print("lus", i, "/", len(lisibles), flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
