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


def documents(id_gaspar: str) -> list[dict]:
    r = _S.get(FICHE.format(id=id_gaspar), timeout=60)
    if r.status_code == 404:
        return []
    r.raise_for_status()
    t = r.text
    out = []
    for m in re.finditer(r'href="[^"]*/document/([0-9a-f-]{36})"', t):
        debut = t.rfind("<a", 0, m.start())
        seg = re.sub(r"<[^>]+>", " ", t[max(0, debut - 700):debut])
        seg = re.sub(r"\s+", " ", html.unescape(seg)).replace("Téléchargement", "\n").split("\n")[-1].strip()
        mm = re.search(r"(\d{2}/\d{2}/\d{4})\s+(.+?)\s+(\S+)\s+-\s+([A-Z_0-9]+)\s*$", seg)
        out.append({"uuid": m.group(1), "date": mm.group(1) if mm else None, "libelle": mm.group(2) if mm else seg[-120:],
                    "type": mm.group(4) if mm else None, "url": DOC.format(id=id_gaspar, uuid=m.group(1))})
    return out
