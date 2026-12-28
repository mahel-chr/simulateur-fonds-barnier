"""Clients des sources publiques.

- Géocodage BAN via la Géoplateforme (data.geopf.fr/geocodage)
- GASPAR via l'API Géorisques v1 (sans clé) : PPRN, PAPI
- Géoportail de l'urbanisme : API Carto GPU (servitudes PM1/PM3) et pièces des documents
- WFS Géoplateforme : bâtiments BD TOPO (avec identifiant RNB) et couches CNIG PPR publiées
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from functools import lru_cache
from typing import Optional

from shapely.geometry import mapping, shape

from ..modeles import Plan
from .http import get, get_json

GEOCODE = "https://data.geopf.fr/geocodage/search"
GEORISQUES = "https://georisques.gouv.fr/api/v1"
APICARTO = "https://apicarto.ign.fr/api/gpu"
GPU = "https://www.geoportail-urbanisme.gouv.fr/api"
WFS = "https://data.geopf.fr/wfs/ows"


# ---------- Adresse ----------
def geocoder(adresse: str) -> Optional[dict]:
    d = get_json(GEOCODE, {"q": adresse, "limit": 1})
    if not d.get("features"):
        return None
    f = d["features"][0]
    p = f["properties"]
    lon, lat = f["geometry"]["coordinates"]
    return {"label": p["label"], "score": p.get("score"), "lon": lon, "lat": lat,
            "code_insee": p.get("citycode"), "commune": p.get("city"), "type": p.get("type")}


# ---------- GASPAR ----------
def _date(s: Optional[str]) -> Optional[date]:
    if not s:
        return None
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            pass
    return None


def plans_commune(code_insee: str) -> list[dict]:
    """Liste brute des PPRN de la commune (GASPAR)."""
    out, page = [], 1
    while True:
        d = get_json(f"{GEORISQUES}/gaspar/pprn", {"codeInsee": code_insee, "page": page, "page_size": 50})
        out += d.get("content", [])
        if page >= d.get("totalPages", 1):
            return out
        page += 1


@lru_cache(maxsize=512)
def detail_plan(id_gaspar: str) -> dict:
    return get_json(f"{GEORISQUES}/gaspar/pprn/{id_gaspar}")


def plan_pour_commune(id_gaspar: str, code_insee: str) -> Plan:
    """Statut et dates du plan pour une commune donnée (un plan peut couvrir plusieurs communes)."""
    d = detail_plan(id_gaspar)
    statut, approb, aleas = "inconnu", None, []
    for c in d.get("communes", []):
        if c.get("codeInsee") != code_insee:
            continue
        for a in c.get("aleas", []):
            aleas.append(a.get("libelle", ""))
            if a.get("dateAbrog") or a.get("dateAnnulation") or a.get("dateDeprescription"):
                statut = statut if statut == "approuve" else "abroge"
                continue
            if a.get("dateApprobation"):
                statut, approb = "approuve", _date(a["dateApprobation"]) or approb
            elif a.get("dateAppliAnt") and statut != "approuve":
                statut = "anticipe"
            elif a.get("datePrescription") and statut not in ("approuve", "anticipe"):
                statut = "prescrit"
    return Plan(id_gaspar=id_gaspar, libelle=d.get("libPpr", id_gaspar), type_plan=d.get("modeleProcedure", ""),
                aleas=sorted(set(aleas)), statut=statut, date_approbation=approb)


def papis_commune(code_insee: str) -> list[dict]:
    d = get_json(f"{GEORISQUES}/gaspar/papi", {"code_insee": code_insee})
    out = []
    for p in d.get("data", []):
        out.append({"code": p.get("code_national_papi"), "libelle": p.get("libelle_papi"),
                    "risques": [r.get("libelle_risque_long", "") for r in p.get("liste_libelle_risque", [])],
                    "date_labellisation": p.get("date_labellisation"),
                    "date_fin_realisation": p.get("date_fin_realisation")})
    return out


# ---------- Géoportail de l'urbanisme ----------
def servitudes_au_point(lon: float, lat: float) -> list[dict]:
    """Générateurs de SUP PM1 / PM3 au point : rattache le plan à sa pièce GPU."""
    geom = json.dumps({"type": "Point", "coordinates": [lon, lat]})
    out = []
    for f in get_json(f"{APICARTO}/generateur-sup-s", {"geom": geom}).get("features", []):
        p = f["properties"]
        if p.get("suptype", "").lower() in ("pm1", "pm3"):
            out.append({"suptype": p["suptype"], "gpu_doc_id": p["gpu_doc_id"], "fichier": p.get("fichier"),
                        "id_gaspar": p.get("id_gaspar"), "nom": p.get("nomsuplitt"),
                        "partition": p.get("partition")})
    return out


def pieces_gpu(gpu_doc_id: str) -> list[dict]:
    det = get_json(f"{GPU}/document/{gpu_doc_id}/details")
    part = det["name"]
    return [{"nom": f, "url": f"https://data.geopf.fr/annexes/gpu/documents/{part}/{gpu_doc_id}/{f}",
             "statut": det.get("legalStatus"), "en_vigueur": det.get("effectiveStatus")}
            for f in det.get("files", [])]


# ---------- WFS Géoplateforme ----------
def _wfs(typename: str, bbox: tuple[float, float, float, float] | None = None, count: int = 5000) -> list[dict]:
    params = {"SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetFeature", "TYPENAMES": typename,
              "OUTPUTFORMAT": "application/json", "SRSNAME": "EPSG:4326", "COUNT": count}
    if bbox:
        lon0, lat0, lon1, lat1 = bbox
        params["BBOX"] = f"{lat0},{lon0},{lat1},{lon1},urn:ogc:def:crs:EPSG::4326"
    return get_json(WFS, params).get("features", [])


def batiments_autour(lon: float, lat: float, r_deg: float = 0.0004) -> list[dict]:
    fs = _wfs("BDTOPO_V3:batiment", (lon - r_deg, lat - r_deg, lon + r_deg, lat + r_deg), 200)
    return [{"geom": shape(f["geometry"]), "cleabs": f["properties"]["cleabs"],
             "rnb": f["properties"].get("identifiants_rnb"), "usage": f["properties"].get("usage_1"),
             "date_creation": f["properties"].get("date_creation"),
             "precision_m": f["properties"].get("precision_planimetrique")}
            for f in fs if f.get("geometry")]


@lru_cache
def couches_cnig_ppr() -> list[str]:
    """Couches de zonage réglementaire PPR (géostandard CNIG) publiées sur la Géoplateforme."""
    r = get(WFS, {"SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetCapabilities"})
    noms = re.findall(r"<Name>([^<]+)</Name>", r.text)
    return sorted({n for n in noms if re.search(r"zone_reg_ppr", n, re.I)})


def zonage_officiel(id_gaspar: str) -> list[dict]:
    """Zones réglementaires officielles d'un plan, si une couche CNIG est publiée."""
    for nom in couches_cnig_ppr():
        fs = _wfs(nom, count=1)
        if fs and fs[0]["properties"].get("id_gaspar") == id_gaspar:
            return [{"code_zone": f["properties"].get("codezone"), "typereg": f["properties"].get("typereg"),
                     "nom": f["properties"].get("nom"), "geom": shape(f["geometry"]),
                     "precision": f["properties"].get("precision"), "source": nom}
                    for f in _wfs(nom) if f.get("geometry")]
    return []


def geojson(geom) -> dict:
    return mapping(geom)
