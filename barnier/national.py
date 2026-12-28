"""Recensement national et tableau de couverture.

Liste de tous les PPRN de GASPAR, détail de chaque plan (communes, statut, dates),
présence d'une couche de zonage CNIG publiée et état des fiches lues.
Classement par nombre de communes couvertes (le nombre de bâtiments s'ajoute par
un comptage BD TOPO par commune, plus long : `--batiments`).
"""
from __future__ import annotations

import csv
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .sources.api import GEORISQUES, WFS, couches_cnig_ppr, detail_plan
from .sources.http import get_json

ETATS = ("approuve", "anticipe", "prescrit", "abroge", "inconnu")


def liste_pprn() -> list[dict]:
    out, page = [], 1
    while True:
        d = get_json(f"{GEORISQUES}/gaspar/pprn", {"page": page, "page_size": 100})
        out += d.get("content", [])
        if page >= d.get("totalPages", 1):
            return out
        page += 1


def statut_commune(c: dict) -> tuple[str, str | None]:
    st, date = "inconnu", None
    for a in c.get("aleas", []):
        if a.get("dateAbrog") or a.get("dateAnnulation") or a.get("dateDeprescription"):
            st = st if st == "approuve" else "abroge"
        elif a.get("dateApprobation"):
            st, date = "approuve", a["dateApprobation"]
        elif a.get("dateAppliAnt") and st != "approuve":
            st = "anticipe"
        elif a.get("datePrescription") and st not in ("approuve", "anticipe"):
            st = "prescrit"
    return st, date


def id_gaspar_des_couches() -> dict[str, str]:
    """Couche CNIG -> id_gaspar (un objet lu par couche)."""
    out = {}
    for nom in couches_cnig_ppr():
        d = get_json(WFS, {"SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetFeature", "TYPENAMES": nom,
                           "OUTPUTFORMAT": "application/json", "COUNT": 1, "PROPERTYNAME": "id_gaspar"})
        for f in d.get("features", []):
            if f["properties"].get("id_gaspar"):
                out[f["properties"]["id_gaspar"]] = nom
    return out


def recenser(sortie: Path, dossier_fiches: Path, travailleurs: int = 8) -> dict:
    plans = liste_pprn()
    with ThreadPoolExecutor(travailleurs) as ex:
        details = list(ex.map(lambda p: _detail_sur(p["idGaspar"]), plans))
    cnig = id_gaspar_des_couches()
    lignes = []
    for p, d in zip(plans, details):
        communes = d.get("communes", []) if d else []
        sts = [statut_commune(c) for c in communes]
        approuvees = [c["codeInsee"] for c, (s, _) in zip(communes, sts) if s == "approuve"]
        statut = next((s for s in ETATS if any(x == s for x, _ in sts)), "inconnu")
        rgt = p.get("zonageReglementaire") or {}
        fiches = dossier_fiches / p["idGaspar"]
        lignes.append({
            "id_gaspar": p["idGaspar"], "libelle": p.get("libPpr"), "type": p.get("modeleProcedure"),
            "departement": (p.get("departementPilote") or {}).get("codeDepartementPilote"),
            "statut": statut, "en_revision": p.get("etatRevision"),
            "nb_communes": len(communes), "nb_communes_approuve": len(approuvees),
            "zonage_decrit_gaspar": bool(rgt.get("zoneRegExists")),
            "codes_zone": ";".join(z.get("codeZone") or "" for z in rgt.get("listTypeReg") or []),
            "couche_cnig": cnig.get(p["idGaspar"], ""),
            "servitude_pm1": bool(p.get("supExists")),
            "fiches": len(list(fiches.glob("*.yaml"))) if fiches.exists() else 0,
            "detail_ok": d is not None,
        })
    lignes.sort(key=lambda l: -l["nb_communes_approuve"])
    sortie.parent.mkdir(parents=True, exist_ok=True)
    with open(sortie, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(lignes[0]), delimiter=";")
        w.writeheader()
        w.writerows(lignes)
    return synthese(lignes)


def _detail_sur(id_gaspar: str):
    try:
        return detail_plan(id_gaspar)
    except Exception:
        return None


def synthese(lignes: list[dict]) -> dict:
    appr = [l for l in lignes if l["statut"] == "approuve"]
    return {
        "plans": len(lignes),
        "par_statut": {s: sum(l["statut"] == s for l in lignes) for s in ETATS},
        "approuves": len(appr),
        "communes_couvertes_par_un_plan_approuve": None,
        "approuves_avec_couche_cnig": sum(bool(l["couche_cnig"]) for l in appr),
        "approuves_avec_servitude_pm1": sum(l["servitude_pm1"] for l in appr),
        "approuves_avec_fiches": sum(l["fiches"] > 0 for l in appr),
        "details_en_echec": sum(not l["detail_ok"] for l in lignes),
        "par_type": _compte(l["type"] for l in appr),
    }


def _compte(it):
    out = {}
    for x in it:
        out[x] = out.get(x, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))
