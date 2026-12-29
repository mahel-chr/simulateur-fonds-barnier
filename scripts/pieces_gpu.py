"""Pièces du Géoportail de l'urbanisme (servitude PM1 / PM3) pour les plans sans pièce sur Géorisques.

Le générateur de la servitude (couche wfs_sup:generateur_sup_s de la Géoplateforme) porte l'identifiant GASPAR du plan et
le nom de l'acte publié ; le lien est vérifié avant d'être ajouté à site/donnees/pieces/<id>.json.
"""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

WFS = "https://data.geopf.fr/wfs/ows"
GPU = "https://www.geoportail-urbanisme.gouv.fr/api/document"
DOSSIER = Path("site/donnees/pieces")


def generateurs(sans_piece):
    out, debut = {}, 0
    while True:
        r = requests.get(WFS, params={"SERVICE": "WFS", "REQUEST": "GetFeature", "VERSION": "2.0.0", "TYPENAMES": "wfs_sup:generateur_sup_s",
                                      "COUNT": 5000, "STARTINDEX": debut, "OUTPUTFORMAT": "application/json", "SORTBY": "gid",
                                      "CQL_FILTER": "suptype in ('pm1','pm3')",
                                      "PROPERTYNAME": "gid,gpu_doc_id,suptype,id_gaspar,fichier,nomsuplitt"}, timeout=180).json()
        for f in r["features"]:
            p = f["properties"]
            g = (p.get("id_gaspar") or "").strip()
            if g in sans_piece and p.get("fichier"):
                out.setdefault(g, {})[(p["gpu_doc_id"], p["fichier"])] = p
        if len(r["features"]) < 5000:
            return out
        debut += 5000


def verifier(cle):
    doc, fichier = cle
    url = f"{GPU}/{doc}/files/{fichier}"
    for _ in range(3):
        try:
            r = requests.head(url, timeout=60, allow_redirects=True)
            if r.status_code == 200:
                return cle, url, int(r.headers.get("content-length") or 0)
        except requests.RequestException:
            pass
    return cle, None, 0


if __name__ == "__main__":
    tous = {json.loads(l)["id_gaspar"] for l in open(Path.home() / "barnier_data/documents_georisques.jsonl")}
    index = set(json.load(open(DOSSIER / "index.json")))
    gen = generateurs(tous - index)
    cles = sorted({c for v in gen.values() for c in v})
    with ThreadPoolExecutor(4) as ex:
        ok = {c: (u, n) for c, u, n in ex.map(verifier, cles) if u}
    ajoutes = 0
    for g, actes in sorted(gen.items()):
        pieces = [{"type": "ACTE_SUP_GPU", "libelle": f"Acte de la servitude {p['suptype'].upper()} (Géoportail de l'urbanisme) : {c[1]}",
                   "date": None, "url": ok[c][0], "ko": ok[c][1] // 1024, "source": "Géoportail de l'urbanisme"}
                  for c, p in sorted(actes.items()) if c in ok]
        if pieces:
            (DOSSIER / f"{g}.json").write_text(json.dumps(pieces, ensure_ascii=False, separators=(",", ":")))
            index.add(g); ajoutes += 1
    (DOSSIER / "index.json").write_text(json.dumps(sorted(index), separators=(",", ":")))
    print(len(gen), "plans avec un générateur PM1/PM3,", len(cles), "actes,", len(ok), "liens valides,", ajoutes, "plans complétés")
