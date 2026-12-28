"""Lecture automatisée des règlements publiés sur Géorisques (pièces REGLEMENT_PPR de chaque fiche PPR).

Zones connues (zonage DDT moissonné ou couche CNIG) : une fiche par zone.
Zones inconnues : une fiche « * » pour le plan entier, affichée à titre d'information
(mesures imposées dans au moins une zone du plan) sans jamais ouvrir la condition « zone ».
"""
import hashlib, json, re, sys
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import pyogrio
import requests

from barnier import fiches as store
from barnier.lecture import fiches as lire_fiches
from barnier.tri import texte_par_page, trier

PIECES = Path.home() / "barnier_data" / "pieces_georisques"
PIECES.mkdir(parents=True, exist_ok=True)
S = requests.Session()
S.headers["User-Agent"] = "simulateur-fonds-barnier"


def type_doc(d):
    if d.get("type"):
        return d["type"]
    l = d["libelle"].lower()
    if re.search(r"r[eè]glement", l):
        return "REGLEMENT_PPR"
    if re.search(r"zonage|carte r[eè]glementaire|plan de zon", l):
        return "PLAN_ZONAGES_REGL"
    return "AUTRE"


def telecharger(d):
    p = PIECES / (d["uuid"] + ".pdf")
    if p.exists() and p.stat().st_size:
        return d["uuid"], p, None
    try:
        r = S.get(d["url"], timeout=180)
        r.raise_for_status()
        if not r.content.startswith(b"%PDF"):
            return d["uuid"], None, "pas un PDF"
        p.write_bytes(r.content)
        return d["uuid"], p, None
    except Exception as e:
        return d["uuid"], None, str(e)[:120]


def lire(t):
    gid, zones, d, chemin = t
    try:
        tri = trier(str(chemin), chercher_tableaux=False)
        if tri.nature == "scan":
            return {"id_gaspar": gid, "uuid": d["uuid"], "etat": "scan"}
        pages = texte_par_page(str(chemin))
        nom = f"{d['libelle']} ({d.get('date') or 's.d.'})"
        fs, rap = lire_fiches(gid, zones, pages, nom)
        rap["tri"] = {"nature": tri.nature, "part_lisible": round(tri.part_lisible, 3)}
        store.enregistrer(fs, rap, {"fichier": nom, "url": d["url"], "origine": "Géorisques, fiche PPR",
                                    "lecture": "automatisée (règles et référentiel), à relire"}, ecraser=False)
        return {"id_gaspar": gid, "uuid": d["uuid"], "etat": "ok", "zones": len(zones),
                "obligatoires": sorted({p.mesure for f in fs for p in f.obligatoires})}
    except Exception as e:
        return {"id_gaspar": gid, "uuid": d["uuid"], "etat": "erreur", "erreur": f"{type(e).__name__}: {e}"[:200]}


def main(documents, gpkg, journal):
    z = pyogrio.read_dataframe(gpkg, columns=["id_gaspar", "codezone", "nom"], read_geometry=False)
    z["zone"] = z.codezone.fillna(z.nom).fillna("zone sans code").astype(str).str.strip()
    zones_par_plan = z.groupby("id_gaspar").zone.apply(lambda s: sorted(set(s))).to_dict()
    deja = {json.loads(l)["uuid"] for l in open(journal)} if Path(journal).exists() else set()
    taches = []
    for l in open(documents):
        j = json.loads(l)
        regs = [d for d in j["documents"] if type_doc(d) == "REGLEMENT_PPR"]
        # plusieurs règlements (un par commune) : on lit le plus récent pour le plan, puis les autres
        for d in regs:
            if d["uuid"] not in deja:
                taches.append((j["id_gaspar"], zones_par_plan.get(j["id_gaspar"], ["*"]), d))
    print(len(taches), "règlements à lire", flush=True)
    out = open(journal, "a")
    for k in range(0, len(taches), 200):
        lot = taches[k:k + 200]
        with ThreadPoolExecutor(8) as ex:
            fich = {u: (p, e) for u, p, e in ex.map(telecharger, [d for _, _, d in lot])}
        lisibles = []
        for gid, zs, d in lot:
            p, e = fich[d["uuid"]]
            if p is None:
                out.write(json.dumps({"id_gaspar": gid, "uuid": d["uuid"], "etat": "telechargement", "erreur": e}, ensure_ascii=False) + "\n")
            else:
                lisibles.append((gid, zs, d, p))
        with ProcessPoolExecutor(3) as ex:
            for r in ex.map(lire, lisibles, chunksize=2):
                out.write(json.dumps(r, ensure_ascii=False) + "\n")
        out.flush()
        print("lus", k + len(lot), "/", len(taches), flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:4])
