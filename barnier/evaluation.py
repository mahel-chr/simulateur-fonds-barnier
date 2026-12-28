"""Protocole d'évaluation.

- Réponse par adresse : jeu d'adresses dont la réponse est établie à la main (CSV).
- Classement des mesures : obligations manquées et fausses obligations comptées séparément.
- Zonage numérisé : part des bâtiments rangés dans la bonne zone, face à la couche officielle.
- Calage : écart en mètres sur des points de contrôle indépendants (voir sig.calage).
Les seuils sont fixés avec le client avant les tests.
"""
from __future__ import annotations

import csv
from collections import Counter

from shapely.strtree import STRtree


def classement_mesures(attendu: set[tuple], obtenu: set[tuple]) -> dict:
    """Ensembles de (zone, mesure) obligatoires."""
    return {"obligations_manquees": sorted(attendu - obtenu), "fausses_obligations": sorted(obtenu - attendu),
            "rappel": len(attendu & obtenu) / len(attendu) if attendu else 1.0,
            "precision": len(attendu & obtenu) / len(obtenu) if obtenu else 1.0}


def zonage_vs_officiel(batiments: list, numerise: list[dict], officiel: list[dict]) -> dict:
    """Pour chaque emprise (Lambert-93), zone majoritaire selon chaque couche."""
    def zone_major(g, idx, zs):
        best, part = None, 0.0
        for i in idx.query(g):
            a = zs[i]["geom"].intersection(g).area
            if a > part:
                best, part = zs[i]["code_zone"], a
        return best
    i_n, i_o = STRtree([z["geom"] for z in numerise]), STRtree([z["geom"] for z in officiel])
    c = Counter()
    for g in batiments:
        o = zone_major(g, i_o, officiel)
        if o is None:
            continue
        c["total"] += 1
        c["bons" if zone_major(g, i_n, numerise) == o else "erreurs"] += 1
    return {**c, "taux": c["bons"] / c["total"] if c["total"] else None}


def evaluer_adresses(chemin_csv: str, fonction) -> dict:
    """CSV : adresse;verdict_attendu;mesure_attendue[;usage;catnat]. fonction(adresse, ...) -> réponse."""
    res = Counter()
    details = []
    with open(chemin_csv, encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter=";"):
            r = fonction(row["adresse"], row.get("usage") or "habitation",
                         assure_catnat=(row.get("catnat", "oui") == "oui"))
            ok = r.get("verdict") == row["verdict_attendu"] and r.get("mesure") == row["mesure_attendue"]
            res["ok" if ok else "ko"] += 1
            res[f"confiance_{r.get('confiance')}"] += 1
            details.append({**row, "obtenu": f"{r.get('mesure')}/{r.get('verdict')}/{r.get('confiance')}", "ok": ok})
    n = res["ok"] + res["ko"]
    return {"exactitude": res["ok"] / n if n else None, **res, "details": details}
