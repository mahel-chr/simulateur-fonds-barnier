"""Numérisation des zonages réglementaires.

Carte vectorielle : tracés et couleurs de remplissage extraits du PDF (PyMuPDF).
Carte scannée : séparation des couleurs de la légende dans l'espace Lab,
nettoyage morphologique, suppression des îlots, vectorisation (rasterio),
simplification sous l'erreur de calage, recalage sur le périmètre du plan.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from rasterio import features
from scipy import ndimage
from shapely.geometry import Polygon, shape
from shapely.ops import unary_union
from skimage.color import rgb2lab


@dataclass
class Legende:
    code_zone: str
    rgb: tuple[int, int, int]


# ---------- Carte scannée ----------
def separer_couleurs(img_rgb: np.ndarray, legende: list[Legende], seuil_delta_e: float = 18.0) -> np.ndarray:
    """Étiquette chaque pixel avec l'indice de la couleur de légende la plus proche (ΔE76),
    0 si aucune n'est assez proche (texte, fond de plan, hachures non résolues)."""
    lab = rgb2lab(img_rgb[..., :3].astype(float) / 255.0)
    ref = rgb2lab(np.array([[l.rgb for l in legende]], float) / 255.0)[0]
    d = np.linalg.norm(lab[..., None, :] - ref[None, None, :, :], axis=-1)
    idx = d.argmin(-1) + 1
    idx[d.min(-1) > seuil_delta_e] = 0
    return idx.astype(np.int32)


def nettoyer(etiquettes: np.ndarray, surface_min_px: int, rayon: int = 2) -> np.ndarray:
    """Ouverture puis fermeture par classe, suppression des îlots plus petits que la surface minimale."""
    out = np.zeros_like(etiquettes)
    st = ndimage.generate_binary_structure(2, 1)
    st = ndimage.iterate_structure(st, rayon)
    for k in np.unique(etiquettes):
        if k == 0:
            continue
        m = ndimage.binary_closing(ndimage.binary_opening(etiquettes == k, st), st)
        lab, n = ndimage.label(m)
        if n:
            tailles = ndimage.sum(m, lab, range(1, n + 1))
            garder = np.isin(lab, np.nonzero(tailles >= surface_min_px)[0] + 1)
            out[garder & (out == 0)] = k
    return out


def vectoriser(etiquettes: np.ndarray, legende: list[Legende], transform, tolerance_m: float,
               perimetre=None) -> list[dict]:
    """Polygones par zone, simplifiés (tolérance < erreur de calage) et découpés au périmètre du plan."""
    par_zone: dict[str, list] = {}
    for geom, val in features.shapes(etiquettes, mask=etiquettes > 0, transform=transform):
        par_zone.setdefault(legende[int(val) - 1].code_zone, []).append(shape(geom))
    out = []
    for code, geoms in par_zone.items():
        g = unary_union(geoms).simplify(tolerance_m, preserve_topology=True).buffer(0)
        if perimetre is not None:
            g = g.intersection(perimetre)
        if not g.is_empty:
            out.append({"code_zone": code, "geom": g})
    return corriger_topologie(out)


def corriger_topologie(zones: list[dict], ordre: list[str] | None = None) -> list[dict]:
    """Ni chevauchement : une zone prioritaire (ordre) retire sa surface aux suivantes."""
    ordre = ordre or [z["code_zone"] for z in zones]
    zones = sorted(zones, key=lambda z: ordre.index(z["code_zone"]) if z["code_zone"] in ordre else 99)
    deja = None
    for z in zones:
        g = z["geom"].buffer(0)
        if deja is not None:
            g = g.difference(deja)
        z["geom"] = g
        deja = g if deja is None else unary_union([deja, g])
    return [z for z in zones if not z["geom"].is_empty]


# ---------- Carte vectorielle (PDF) ----------
def remplissages_pdf(chemin_pdf: str, page: int = 0) -> list[dict]:
    """Extrait les tracés remplis d'une page PDF vectorielle : couleur et polygone en points PDF."""
    import pymupdf
    doc = pymupdf.open(chemin_pdf)
    out = []
    for d in doc[page].get_drawings():
        if not d.get("fill"):
            continue
        pts = []
        for it in d["items"]:
            if it[0] == "l":
                pts += [(it[1].x, it[1].y), (it[2].x, it[2].y)]
            elif it[0] == "re":
                r = it[1]
                pts += [(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)]
            elif it[0] == "c":
                pts += [(it[1].x, it[1].y), (it[4].x, it[4].y)]
        if len(pts) >= 3:
            rgb = tuple(int(round(c * 255)) for c in d["fill"])
            out.append({"rgb": rgb, "geom": Polygon(pts).buffer(0), "opacite": d.get("fill_opacity", 1)})
    return out


def classer_remplissages(remplissages: list[dict], legende: list[Legende], seuil_delta_e: float = 12.0) -> list[dict]:
    """Une couleur de remplissage = une zone de la légende."""
    if not remplissages:
        return []
    img = np.array([[r["rgb"] for r in remplissages]], dtype=np.uint8)
    idx = separer_couleurs(img, legende, seuil_delta_e)[0]
    par_zone: dict[str, list] = {}
    for r, k in zip(remplissages, idx):
        if k:
            par_zone.setdefault(legende[k - 1].code_zone, []).append(r["geom"])
    return [{"code_zone": c, "geom": unary_union(g)} for c, g in par_zone.items()]
