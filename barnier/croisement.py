"""Étape 7 : du bâtiment à ses zones réglementaires.

Emprise BD TOPO (identifiant RNB) ; à défaut, point adresse BAN avec une confiance abaissée.
Chaque plan de la commune est testé. Part de l'emprise dans chaque zone et distance à la limite
la plus proche ; une limite plus proche que l'erreur de calage fait passer la réponse en « à vérifier ».
"""
from __future__ import annotations

from typing import Optional

from pyproj import Transformer
from shapely.geometry import Point
from shapely.ops import transform

_L93 = Transformer.from_crs("EPSG:4326", "EPSG:2154", always_xy=True).transform


def en_l93(g):
    return transform(_L93, g)


def choisir_batiment(lon: float, lat: float, batiments: list[dict], tolerance_m: float = 15.0) -> Optional[dict]:
    """Le bâtiment qui contient le point adresse, sinon le plus proche à moins de tolerance_m."""
    p = en_l93(Point(lon, lat))
    best, dmin = None, tolerance_m
    for b in batiments:
        g = en_l93(b["geom"])
        if g.contains(p):
            if b.get("usage") != "Annexe":
                return {**b, "geom_l93": g, "distance_m": 0.0}
            best, dmin = {**b, "geom_l93": g, "distance_m": 0.0}, 0.0
        d = g.distance(p)
        if d < dmin:
            best, dmin = {**b, "geom_l93": g, "distance_m": d}, d
    return best


def zones_du_batiment(emprise_l93, zones: list[dict]) -> list[dict]:
    """zones : [{code_zone, geom (WGS84), ...}] -> parts de surface et distances aux limites."""
    out = []
    aire = emprise_l93.area
    for z in zones:
        g = z.get("geom_l93")
        if g is None:
            g = en_l93(z["geom"])
        z["geom_l93"] = g
        if not g.intersects(emprise_l93):
            continue
        inter = g.intersection(emprise_l93)
        part = inter.area / aire if aire > 0 else (1.0 if g.contains(emprise_l93) else 0.0)
        if part <= 0:
            continue
        dist = emprise_l93.distance(g.boundary)        # 0 si le bâtiment est à cheval sur la limite
        out.append({**{k: v for k, v in z.items() if k not in ("geom", "geom_l93")},
                    "part_surface": round(part, 4), "distance_limite_m": round(float(dist), 2)})
    return sorted(out, key=lambda d: -d["part_surface"])
