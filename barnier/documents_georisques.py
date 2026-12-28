"""Documents des PPR publiés sur Géorisques (règlement, plan de zonage réglementaire, arrêtés…), par identifiant GASPAR.

La fiche PPR de Géorisques liste les pièces au format PDF avec leur type
(REGLEMENT_PPR, PLAN_ZONAGES_REGL, CARTE_ALEAS_REF, NOTE_PRESENTAT_PPR, ARRETE_APPROBATION…).
"""
from __future__ import annotations

import html
import re

import requests

FICHE = "https://www.georisques.gouv.fr/donnee-risques/PPR/Fiche-ppr/pprn/{id}"
DOC = "https://www.georisques.gouv.fr/donnee-risques/PPR/Fiche-ppr/pprn/{id}/document/{uuid}"
_S = requests.Session()
_S.headers["User-Agent"] = "simulateur-fonds-barnier"


_LIGNE = re.compile(r"<tr>(.*?)</tr>", re.S)
_CELLULE = re.compile(r"<td>(.*?)</td>", re.S)
_DOC = re.compile(r'href="[^"]*/document/([0-9a-f-]{36})"')
_NOM = re.compile(r"^(\S+)\s+-\s+([A-Z_0-9]+)\s+-\s+(.*)$")
_RX_ANCIEN = re.compile(r"(\d{2}/\d{2}/\d{4})\s+(.+?)\s+(\S+)\s+-\s+([A-Z_0-9]+)\s+-\s+(.*?)\s*$")


def _texte(x: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", x))).strip()


def documents(id_gaspar: str) -> list[dict]:
    """Pièces listées sur la fiche PPR : une ligne du tableau par pièce (date, type, nom, lien)."""
    r = _S.get(FICHE.format(id=id_gaspar), timeout=60)
    if r.status_code == 404:
        return []
    r.raise_for_status()
    out = []
    for ligne in _LIGNE.findall(r.text):
        m = _DOC.search(ligne)
        cel = [_texte(c) for c in _CELLULE.findall(ligne)]
        if not m or len(cel) < 3:
            continue
        n = _NOM.match(cel[2])
        out.append({"uuid": m.group(1), "date": cel[0] if re.match(r"\d{2}/\d{2}/\d{4}$", cel[0]) else None,
                    "libelle": cel[1], "type": n.group(2) if n else None, "nom": n.group(3) if n else cel[2],
                    "url": DOC.format(id=id_gaspar, uuid=m.group(1))})
    return out


def normaliser(d: dict) -> dict:
    """Relit une entrée produite par l'ancien découpage (libellé, type et date mêlés dans le texte)."""
    if d.get("type") and d.get("nom"):
        return d
    lib = (d.get("libelle") or "").split("Document not available")[-1].strip(" -")
    m = None
    for m in _RX_ANCIEN.finditer(lib):
        pass
    if m:
        return {**d, "date": m.group(1), "libelle": m.group(2).strip(), "type": m.group(4), "nom": m.group(5)}
    m = re.search(r"(?:(\d{2}/\d{2}/\d{4})\s+)?(.*?)\s*(\S+)\s+-\s+([A-Z][A-Z_0-9]{3,})\s+-\s+(.*?)\s*$", lib)
    if m:
        return {**d, "date": m.group(1) or d.get("date"), "libelle": m.group(2).strip(), "type": m.group(4), "nom": m.group(5)}
    m = re.search(r"(\d{2}/\d{2}/\d{4})\s+(.*)$", lib)
    texte = m.group(2) if m else lib
    t = None
    for motif, typ in ((r"r[eè]glement", "REGLEMENT_PPR"), (r"zonage|carte r[eè]glementaire", "PLAN_ZONAGES_REGL"),
                       (r"note de pr[eé]sentation", "NOTE_PRESENTAT_PPR"), (r"arr[eê]t[eé].*approbation|approuvant", "ARRETE_APPROBATION"),
                       (r"arr[eê]t[eé].*prescri", "ARRETE_PRESCRIPTION"), (r"al[eé]as?", "CARTE_ALEAS_REF")):
        if re.search(motif, texte, re.I):
            t = typ
            break
    return {**d, "date": m.group(1) if m else d.get("date"), "libelle": texte.replace("Date Type de document Nom du document", "").strip(),
            "type": t or "AUTRE", "nom": None}
