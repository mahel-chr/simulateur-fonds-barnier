"""Vectorisation des zones d'une planche calée (image Web Mercator transparente), par familles de couleur.

1. Les pixels colorés (saturation suffisante) sont rangés par famille de teinte : rouge, orange, jaune, vert,
   bleu, violet. Les traits noirs ou gris du fond (cadastre, écritures) ne comptent pas.
2. Chaque famille est nettoyée (fermeture morphologique pour combler hachures et écritures, ouverture pour
   retirer le bruit), puis vectorisée et passée en Lambert-93.
3. Le rattachement d'une famille à une zone du plan se fait par le nom des zones déclaré dans GASPAR
   (« zone rouge », « zone bleue »…). Il n'est fait que si une seule zone du plan porte cette couleur.

Les zones ainsi obtenues sont marquées « numérisées » ; leur précision est mesurée contre les zonages officiels
(scripts/mesurer_vectorisation.py) avant tout usage dans une réponse.
"""
from __future__ import annotations

import re

import cv2
import geopandas as gpd
import numpy as np
import rasterio.features as rf
from affine import Affine
from pyproj import Transformer
from shapely.geometry import shape

WGS_VERS_WM = Transformer.from_crs(4326, 3857, always_xy=True)

# teinte OpenCV (0-179) : bornes des familles
FAMILLES = {"rouge": [(0, 8), (165, 180)], "orange": [(8, 19)], "jaune": [(19, 35)], "vert": [(35, 85)],
            "bleu": [(85, 130)], "violet": [(130, 165)]}
MOTS = {"rouge": r"rouge|rose|grenat|bordeaux", "orange": r"orange", "jaune": r"jaune",
        "vert": r"vert", "bleu": r"bleu|cyan|turquoise|azur", "violet": r"violet|mauve|magenta|pourpre"}


def familles(rgba: np.ndarray, sat_min: int = 45, val_min: int = 90) -> np.ndarray:
    """Étiquette de famille par pixel (0 : aucune ; 1.. : ordre de FAMILLES)."""
    bgr = rgba[:, :, :3]
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    ok = (rgba[:, :, 3] > 0) & (s >= sat_min) & (v >= val_min)
    et = np.zeros(h.shape, np.uint8)
    for k, (nom, plages) in enumerate(FAMILLES.items(), start=1):
        m = np.zeros(h.shape, bool)
        for a, b in plages:
            m |= (h >= a) & (h < b)
        et[ok & m] = k
    return et


def nettoyer(masque: np.ndarray, px_m: float, fermeture_m: float = 6.0, ouverture_m: float = 5.0, surface_min_m2: float = 400):
    k1 = max(3, int(round(fermeture_m / px_m)) | 1)
    k2 = max(3, int(round(ouverture_m / px_m)) | 1)
    m = cv2.morphologyEx(masque.astype(np.uint8), cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k1, k1)))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k2, k2)))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m, 8)
    mini = surface_min_m2 / (px_m * px_m)
    garder = np.zeros(n, bool)
    garder[1:] = stats[1:, cv2.CC_STAT_AREA] >= mini
    # cases de légende et cartouches : composantes presque parfaitement rectangulaires et alignées sur l'image
    bw, bh = stats[1:, cv2.CC_STAT_WIDTH], stats[1:, cv2.CC_STAT_HEIGHT]
    garder[1:] &= stats[1:, cv2.CC_STAT_AREA] / np.maximum(1, bw * bh) < 0.9
    # traits (cours d'eau, limites) : composantes très allongées et minces
    garder[1:] &= stats[1:, cv2.CC_STAT_AREA] / np.maximum(1, np.maximum(bw, bh)) > 12 / px_m
    return garder[lab].astype(np.uint8)


def vectoriser_planche(rgba: np.ndarray, bornes) -> gpd.GeoDataFrame:
    """Polygones par famille de couleur, en Lambert-93."""
    (s, o), (n, e) = bornes
    x0, y0 = WGS_VERS_WM.transform(o, s)
    x1, y1 = WGS_VERS_WM.transform(e, n)
    h, w = rgba.shape[:2]
    rx, ry = (x1 - x0) / w, (y1 - y0) / h
    T = Affine(rx, 0, x0, 0, -ry, y1)
    lat = (s + n) / 2
    px_m = rx * np.cos(np.radians(lat))
    et = familles(rgba)
    lignes = []
    for k, nom in enumerate(FAMILLES, start=1):
        m = nettoyer(et == k, px_m)
        if not m.any():
            continue
        for g, v in rf.shapes(m, mask=m.astype(bool), transform=T):
            lignes.append({"famille": nom, "geometry": shape(g)})
    if not lignes:
        return gpd.GeoDataFrame(columns=["famille", "geometry"], geometry="geometry", crs=2154)
    g = gpd.GeoDataFrame(lignes, crs=3857).to_crs(2154)
    g["geometry"] = g.geometry.buffer(0).simplify(1.0)
    return g.dissolve("famille").reset_index()


def famille_de_zone(nom: str | None, code: str | None = None) -> str | None:
    t = f"{nom or ''} {code or ''}".lower()
    trouve = [f for f, rx in MOTS.items() if re.search(rf"\b(?:{rx})", t)]
    return trouve[0] if len(trouve) == 1 else None


def correspondance(zones_gaspar: list[dict]) -> dict[str, dict]:
    """Famille de couleur -> zone GASPAR, seulement si une seule zone du plan porte cette couleur."""
    par_famille = {}
    for z in zones_gaspar:
        f = famille_de_zone(z.get("nom"), z.get("codeZone"))
        if f:
            par_famille.setdefault(f, []).append(z)
    return {f: zs[0] for f, zs in par_famille.items() if len(zs) == 1}
