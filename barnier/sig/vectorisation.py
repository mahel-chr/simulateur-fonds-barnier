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
FAMILLES = {"rouge": [(0, 8), (165, 180)], "orange": [(8, 19)], "jaune": [(19, 35)], "vert": [(35, 82)],
            "cyan": [(82, 97)], "bleu": [(97, 130)], "violet": [(130, 165)]}
MOTS = {"rouge": r"rouge|rose|grenat|bordeaux", "orange": r"orange", "jaune": r"jaune",
        "vert": r"vert", "cyan": r"cyan|turquoise", "bleu": r"bleu|azur", "violet": r"violet|mauve|magenta|pourpre"}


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


def cadres(rgba: np.ndarray) -> np.ndarray:
    """Masque des encadrés (cartouche, légende, carte de situation) : quadrilatères tracés en noir, nettement plus
    petits que la planche. Les couleurs qu'ils contiennent ne sont pas des zones."""
    hsv = cv2.cvtColor(rgba[:, :, :3], cv2.COLOR_BGR2HSV)
    noir = ((rgba[:, :, 3] > 0) & (hsv[:, :, 2] < 90) & (hsv[:, :, 1] < 80)).astype(np.uint8) * 255
    noir = cv2.dilate(noir, np.ones((3, 3), np.uint8))
    h, w = noir.shape
    masque = np.zeros((h, w), np.uint8)
    cs, _ = cv2.findContours(noir, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    for c in cs:
        a = cv2.contourArea(c)
        if not (0.002 * h * w < a < 0.3 * h * w):
            continue
        q = cv2.approxPolyDP(c, 0.02 * cv2.arcLength(c, True), True)
        (_, _), (rw, rh), _ = cv2.minAreaRect(c)
        if len(q) == 4 and cv2.isContourConvex(q) and a / max(1, rw * rh) > 0.95:
            cv2.fillPoly(masque, [q], 1)
    return masque.astype(bool)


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


def vectoriser_planche(rgba: np.ndarray, bornes, simplification_m: float = 1.0, trou_min_m2: float = 0,
                       cadastre_l93=None, accord_min: float = 0.3) -> gpd.GeoDataFrame:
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
    et[cadres(rgba)] = 0
    accord = None
    if cadastre_l93 is not None and len(cadastre_l93):
        # traits du cadastre PCI projetés sur la planche, et traits de la carte à moins de 2 pixels
        from barnier.sig.planches import _raster_lignes
        pci = _raster_lignes(gpd.GeoSeries(cadastre_l93, crs=2154).to_crs(3857), x0, y1, w, h, rx).astype(bool)
        # traits fins plus sombres que leur voisinage, y compris dessinés sur un aplat de couleur (chapeau noir)
        gris = cv2.cvtColor(rgba[:, :, :3], cv2.COLOR_BGR2GRAY)
        gris[rgba[:, :, 3] == 0] = 255
        fins = cv2.morphologyEx(gris, cv2.MORPH_BLACKHAT, np.ones((7, 7), np.uint8)) > 35
        carte = cv2.dilate(fins.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
        accord = (pci, carte)
    lignes = []
    for k, nom in enumerate(FAMILLES, start=1):
        m = nettoyer(et == k, px_m)
        if accord is not None and m.any():
            m = _sur_le_cadastre(m, *accord)
        if not m.any():
            continue
        for g, v in rf.shapes(m, mask=m.astype(bool), transform=T):
            lignes.append({"famille": nom, "geometry": shape(g)})
    if not lignes:
        return gpd.GeoDataFrame(columns=["famille", "geometry"], geometry="geometry", crs=2154)
    g = gpd.GeoDataFrame(lignes, crs=3857).to_crs(2154)
    g["geometry"] = g.geometry.buffer(0)
    g = g.dissolve("famille").reset_index()
    g["geometry"] = [_sans_trous(x, trou_min_m2).simplify(simplification_m) for x in g.geometry]
    return g


def _sans_trous(geom, mini):
    from shapely.geometry import MultiPolygon, Polygon
    polys = getattr(geom, "geoms", [geom])
    out = [Polygon(p.exterior, [i for i in p.interiors if Polygon(i).area >= mini]) for p in polys if p.geom_type == "Polygon"]
    return MultiPolygon(out) if len(out) > 1 else (out[0] if out else geom)


def _sur_le_cadastre(m, pci, carte, accord_min=0.3, pixels_min=200):
    """Garde les aplats sous lesquels la carte montre le cadastre réel : dans une carte de situation, une légende ou
    un cartouche posés sur la planche, les traits de la carte ne coïncident pas avec les parcelles du PCI."""
    n, lab = cv2.connectedComponents(m, connectivity=8)
    tot = np.bincount(lab[pci], minlength=n)
    ok = np.bincount(lab[pci & carte], minlength=n)
    # sans parcelles sous l'aplat (mer, marge, encadré hors cadastre), rien ne permet de le vérifier : écarté
    garder = (tot >= pixels_min) & (ok >= accord_min * np.maximum(tot, 1))
    garder[0] = False
    return garder[lab].astype(np.uint8)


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


def enveloppe_plan(id_gaspar: str, session=None, marge_m: float = 15):
    """Enveloppe des zonages réglementaires du plan (assiette de la servitude PM1/PM3, Géoportail de l'urbanisme),
    à défaut son périmètre réglementé (générateur). Une zone lue hors de cette enveloppe (carton de détail, carte de
    situation) n'est pas une zone du plan. None si la servitude n'est pas publiée."""
    import requests
    from shapely.ops import unary_union
    s = session or requests.Session()
    url = "https://data.geopf.fr/wfs/ows"
    base = {"SERVICE": "WFS", "REQUEST": "GetFeature", "VERSION": "2.0.0", "OUTPUTFORMAT": "application/json", "SRSNAME": "EPSG:2154"}
    gen = s.get(url, params={**base, "TYPENAMES": "wfs_sup:generateur_sup_s", "CQL_FILTER": f"id_gaspar='{id_gaspar}'"}, timeout=120).json()
    feats = gen.get("features", [])
    if not feats:
        return None
    idgens = sorted({f["properties"]["idgen"] for f in feats if f["properties"].get("idgen")})
    ass = []
    if idgens:
        filtre = " or ".join(f"idgen='{i}'" for i in idgens)
        ass = s.get(url, params={**base, "TYPENAMES": "wfs_sup:assiette_sup_s", "CQL_FILTER": filtre}, timeout=120).json().get("features", [])
    geoms = [shape(f["geometry"]) for f in (ass or feats) if f.get("geometry")]
    return unary_union(geoms).buffer(marge_m) if geoms else None
