"""Stockage des fiches par plan et par zone (YAML relisible), et validation humaine."""
from __future__ import annotations

import os
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import yaml

from .modeles import Citation, Fiche, Prescription

ECARTEES = ("rejetee", "a_corriger")   # fiches écartées à la relecture : la zone redevient « règlement à relire »
RACINE = Path(os.environ.get("BARNIER_FICHES", Path(__file__).resolve().parent.parent / "fiches"))


def _nom(code_zone: str) -> str:
    if code_zone == "*":            # fiche du plan entier (zones inconnues)
        return "_plan.yaml"
    return code_zone.replace(" ", "_").replace("/", "-") + ".yaml"


def enregistrer(fiches: list[Fiche], rapport: dict, source: dict, ecraser: bool = True) -> Path:
    """ecraser=False : une fiche déjà présente (autre règlement du même plan, relecture faite) est conservée."""
    d = RACINE / fiches[0].id_gaspar
    d.mkdir(parents=True, exist_ok=True)
    for f in fiches:
        if not ecraser and (d / _nom(f.code_zone)).exists():
            continue
        contenu = {"fiche": asdict(f), "source": source, "rapport_lecture": rapport,
                   "validation": None, "date_lecture": _now()}
        (d / _nom(f.code_zone)).write_text(yaml.safe_dump(contenu, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return d


def _depuis_dict(d: dict) -> Fiche:
    ps = [Prescription(**{**p, "citation": Citation(**p["citation"]) if p.get("citation") else None})
          for p in d.get("prescriptions", [])]
    ca = Citation(**d["citation_aucune"]) if d.get("citation_aucune") else None
    return Fiche(id_gaspar=d["id_gaspar"], code_zone=d["code_zone"], prescriptions=ps,
                 aucune_obligation=d.get("aucune_obligation", False), citation_aucune=ca,
                 statut=d.get("statut", "brouillon"), zones_exclues=d.get("zones_exclues", []))


def charger(id_gaspar: str, code_zone: str) -> Fiche | None:
    p = RACINE / id_gaspar / _nom(code_zone)
    if not p.exists():
        return None
    f = _depuis_dict(yaml.safe_load(p.read_text(encoding="utf-8"))["fiche"])
    return None if f.statut in ECARTEES else f


def valider(id_gaspar: str, code_zone: str, validateur: str, duree_min: float | None = None,
            corrections: str = "") -> None:
    """Validation : PDF ouvert à la bonne page, fiche à côté, temps noté."""
    p = RACINE / id_gaspar / _nom(code_zone)
    d = yaml.safe_load(p.read_text(encoding="utf-8"))
    d["fiche"]["statut"] = "validee"
    d["validation"] = {"par": validateur, "date": _now(), "duree_min": duree_min, "corrections": corrections}
    p.write_text(yaml.safe_dump(d, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
