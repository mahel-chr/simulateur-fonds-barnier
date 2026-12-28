"""Numérisation automatique d'un plan de zonage réglementaire publié en PDF raster.

1. Légende : lecture OCR des libellés « Zone … » et échantillonnage de la pastille à gauche
   (couleur médiane, part colorée : pastille pleine ou hachurée).
2. Calage : les bâtiments du cadastre dessinés sur la carte (aplats gris foncé) sont appariés
   aux bâtiments de la BD TOPO. Recherche de l'échelle et de la position par corrélation,
   puis transformation affine par moindres carrés sur des centaines de bâtiments appariés.
   L'erreur est mesurée sur des bâtiments de contrôle non utilisés pour le calage.
3. Classement des pixels : distance de couleur à chaque pastille ; zones hachurées reconnues
   à la densité locale des hachures ; bâtiments et écritures dessinés par-dessus repris
   par la zone qui les entoure.
4. Vectorisation, nettoyage, Lambert-93.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

import cv2
import geopandas as gpd
import numpy as np
import rasterio.features as rf
from affine import Affine
from scipy.spatial import cKDTree
from shapely.geometry import shape
from shapely.ops import unary_union

from .calage import Point, ajuster


@dataclass
class Pastille:
    libelle: str
    code_zone: str
    rgb: tuple[int, int, int]
    hachuree: bool


def code_depuis_libelle(lib: str) -> str:
    t = lib.lower().replace("zone", "").strip(" :.-")
    t = re.sub(r"\s+", " ", t)
    t = t.replace("hachurée", "hachuree").replace("hachuré", "hachuree")
    return t.replace("hachuree", "hac").strip() or lib


def lire_legende(img: np.ndarray, echelle_ocr: float = 0.5) -> list[Pastille]:
    import pytesseract
    sm = cv2.resize(img[:, :, ::-1], None, fx=echelle_ocr, fy=echelle_ocr, interpolation=cv2.INTER_AREA)
    d = pytesseract.image_to_data(sm, lang="fra", output_type=pytesseract.Output.DICT, config="--psm 11")
    lignes = defaultdict(list)
    for i, w in enumerate(d["text"]):
        if w.strip():
            lignes[(d["block_num"][i], d["par_num"][i], d["line_num"][i])].append(i)
    out = []
    for ix in lignes.values():
        for j, i in enumerate(ix):
            if not re.fullmatch(r"(?i)zone", d["text"][i].strip(" |[]")):
                continue
            reste = ix[j:]
            lib = " ".join(d["text"][q] for q in reste)
            x = d["left"][i] / echelle_ocr
            y = min(d["top"][q] for q in reste) / echelle_ocr
            h = max(d["height"][q] for q in reste) / echelle_ocr
            bande = img[int(y - 0.2 * h):int(y + 1.2 * h), max(0, int(x - 4 * h)):int(x - 0.3 * h)].reshape(-1, 3).astype(int)
            col = bande[bande.min(1) < 235]
            if len(col) < 20:
                break
            rgb = tuple(int(v) for v in np.median(col, 0))
            sat = max(rgb) - min(rgb)
            if sat < 40:          # pastille noire ou grise : contour, pas un aplat de zone
                break
            out.append(Pastille(lib, code_depuis_libelle(lib), rgb, len(col) / len(bande) < 0.6))
            break
    return out


def zone_carte(img: np.ndarray, pastilles_x: float | None) -> int:
    """Colonne à partir de laquelle commence la carte (le cartouche et la légende sont à gauche)."""
    if pastilles_x is None:
        return 0
    return int(min(img.shape[1] * 0.35, pastilles_x * 1.0 + img.shape[1] * 0.12))


def masque_batiments(img: np.ndarray) -> np.ndarray:
    g = img.astype(np.int16)
    m = ((g.mean(2) < 110) & (g.max(2) - g.min(2) < 40)).astype(np.uint8)
    return cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))


def _raster(geoms, x0, y1, w, h, r):
    t = Affine(r, 0, x0, 0, -r, y1)
    return rf.rasterize(((g, 1) for g in geoms), out_shape=(h, w), transform=t, dtype="uint8").astype(np.float32)


def caler_sur_batiments(bat: np.ndarray, bati: gpd.GeoDataFrame, echelles=(0.25, 4.0)) -> dict:
    """Échelle (m/pixel) et position de la carte par corrélation avec les bâtiments BD TOPO, puis affine."""
    H, W = bat.shape
    x0, y0, x1, y1 = bati.total_bounds
    R = 8.0
    ref = cv2.GaussianBlur(_raster(bati.geometry, x0, y1, int((x1 - x0) / R) + 1, int((y1 - y0) / R) + 1, R), (0, 0), 1)
    best = None
    for s in np.exp(np.linspace(np.log(echelles[0]), np.log(echelles[1]), 80)):
        tw, th = int(W * s / R), int(H * s / R)
        if tw >= ref.shape[1] or th >= ref.shape[0] or tw < 40:
            continue
        tm = cv2.GaussianBlur(cv2.resize(bat.astype(np.float32), (tw, th), interpolation=cv2.INTER_AREA), (0, 0), 1)
        _, mx, _, loc = cv2.minMaxLoc(cv2.matchTemplate(ref, tm, cv2.TM_CCORR_NORMED))
        if best is None or mx > best[0]:
            best = (mx, s, loc)
    _, s, loc = best
    R2, marge = 2.0, 300
    ex0, ey1 = x0 + loc[0] * R - marge, y1 - loc[1] * R + marge
    w, h = int((W * s + 2 * marge) / R2), int((H * s + 2 * marge) / R2)
    sub = bati.cx[ex0:ex0 + w * R2, ey1 - h * R2:ey1]
    ref2 = cv2.GaussianBlur(_raster(sub.geometry, ex0, ey1, w, h, R2), (0, 0), 1)
    b2 = None
    for ss in s * np.exp(np.linspace(-0.06, 0.06, 25)):
        tw, th = int(W * ss / R2), int(H * ss / R2)
        if tw >= w or th >= h:
            continue
        tm = cv2.GaussianBlur(cv2.resize(bat.astype(np.float32), (tw, th), interpolation=cv2.INTER_AREA), (0, 0), 1)
        _, m2, _, l2 = cv2.minMaxLoc(cv2.matchTemplate(ref2, tm, cv2.TM_CCORR_NORMED))
        if b2 is None or m2 > b2[0]:
            b2 = (m2, ss, l2)
    score, ss, l2 = b2
    ox, oy = ex0 + l2[0] * R2, ey1 - l2[1] * R2

    # Affinage : centroïdes des bâtiments de la carte appariés aux centroïdes BD TOPO
    n, lab, stats, cent = cv2.connectedComponentsWithStats(bat, 8)
    keep = [i for i in range(1, n) if 40 <= stats[i, cv2.CC_STAT_AREA] <= 6000]
    pc = cent[keep]
    gx, gy = ox + pc[:, 0] * ss, oy - pc[:, 1] * ss
    bc = np.column_stack([sub.geometry.centroid.x, sub.geometry.centroid.y])
    arbre = cKDTree(bc)
    pts = []
    for tol in (6.0, 3.0):
        d, j = arbre.query(np.column_stack([gx, gy]), distance_upper_bound=tol)
        ok = np.isfinite(d)
        pts = [Point(float(c), float(l), float(bc[k, 0]), float(bc[k, 1])) for (c, l), k in zip(pc[ok], j[ok])]
        if len(pts) >= 30:
            t = ajuster(pts, ordre=1)
            gx, gy = t.appliquer(pc[:, 0], pc[:, 1])
    rng = np.random.default_rng(0)
    idx = rng.permutation(len(pts))
    nc = max(10, len(pts) // 5)
    controles, calage = [pts[i] for i in idx[:nc]], [pts[i] for i in idx[nc:]]
    t = ajuster(calage, controles, ordre=1)
    return {"transformation": t, "score_correlation": float(score), "m_par_pixel": float(ss),
            "points_calage": len(calage), "points_controle": len(controles)}


def _lab(rgb):
    return cv2.cvtColor(np.uint8([[rgb]]), cv2.COLOR_RGB2LAB)[0, 0].astype(np.float32)


def classer(img: np.ndarray, pastilles: list[Pastille], x_carte: int, seuil_de: float = 20.0,
            fenetre_px: int = 25, reprise_px: int = 21) -> np.ndarray:
    """Étiquettes 1..n (ordre des pastilles), 0 hors zone."""
    lab = cv2.cvtColor(img, cv2.COLOR_RGB2LAB).astype(np.float32)
    H, W = img.shape[:2]
    de = np.stack([np.linalg.norm(lab - _lab(p.rgb), axis=2) for p in pastilles])
    proche = de.argmin(0)
    couvert = de.min(0) < seuil_de
    # familles de teinte : une pastille pleine et sa variante hachurée
    fam = {}
    for i, p in enumerate(pastilles):
        fam.setdefault(p.code_zone.replace("_hac", ""), []).append(i)
    et = np.zeros((H, W), np.uint8)
    for membres in fam.values():
        m = (np.isin(proche, membres) & couvert).astype(np.float32)
        fin = cv2.blur(m, (7, 7))
        large = cv2.blur(m, (41, 41))
        pleine = [i for i in membres if not pastilles[i].hachuree]
        hach = [i for i in membres if pastilles[i].hachuree]
        # aplat : couleur continue à petite échelle ; on referme sur les traits et écritures superposés
        graine_p = (fin > 0.8).astype(np.uint8)
        zone_p = cv2.morphologyEx(graine_p, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
        loin_p = cv2.blur(zone_p.astype(np.float32), (61, 61)) < 0.02
        if pleine:
            et[(zone_p > 0) & (et == 0)] = pleine[0] + 1
        if hach:
            # hachures : traits fins (peu de couleur à petite échelle) mais densité régulière à grande échelle
            graine_h = (m > 0) & (fin < 0.65) & (large > 0.12) & (large < 0.6) & loin_p
            zone_h = cv2.morphologyEx(graine_h.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((fenetre_px, fenetre_px), np.uint8))
            et[(zone_h > 0) & (et == 0)] = hach[0] + 1
    et[:, :x_carte] = 0
    # bâtiments, traits et écritures dessinés sur les zones : repris par la zone voisine
    blanc = img.min(2) > 235
    trou = (et == 0) & ~blanc
    for _ in range(reprise_px // 3):
        dil = cv2.dilate(et, np.ones((3, 3), np.uint8))
        et = np.where(trou & (et == 0), dil, et)
        trou = trou & (et == 0)
    # îlots trop petits (< 400 px, soit ~300 m² au 1:5 000)
    out = np.zeros_like(et)
    for v in np.unique(et)[1:]:
        n, lab_, st, _ = cv2.connectedComponentsWithStats((et == v).astype(np.uint8), 8)
        garde = np.isin(lab_, [i for i in range(1, n) if st[i, cv2.CC_STAT_AREA] >= 400])
        out[garde] = v
    return out


def vectoriser(et: np.ndarray, pastilles: list[Pastille], transform: Affine, tolerance_m: float = 1.0) -> gpd.GeoDataFrame:
    par = defaultdict(list)
    for geom, v in rf.shapes(et, mask=et > 0, transform=transform):
        par[int(v)].append(shape(geom))
    lignes = []
    for v, gs in par.items():
        g = unary_union(gs).buffer(0).simplify(tolerance_m, preserve_topology=True)
        p = pastilles[v - 1]
        lignes.append({"codezone": p.code_zone, "libelle": p.libelle, "geometry": g})
    return gpd.GeoDataFrame(lignes, geometry="geometry", crs=2154)


def zone_par_batiment(img: np.ndarray, pastilles: list[Pastille], A: Affine, batiments: gpd.GeoDataFrame,
                      anneau_m=(1.5, 7.0), seuil_de: float = 20.0) -> list[dict]:
    """Zone de chaque bâtiment lue directement sur la carte : couleur dominante dans un anneau autour de
    l'emprise (le bâtiment lui-même est dessiné en gris par-dessus la zone). Pleine si l'anneau est
    majoritairement coloré, hachurée si la couleur est présente mais clairsemée."""
    from shapely.affinity import affine_transform
    inv = ~A
    H, W = img.shape[:2]
    lab = None
    refs = np.stack([_lab(p.rgb) for p in pastilles])
    fam = [p.code_zone.replace(" hac", "") for p in pastilles]
    out = []
    for idx, g in zip(batiments.index, batiments.geometry):
        anneau = g.buffer(anneau_m[1]).difference(g.buffer(anneau_m[0]))
        ap = affine_transform(anneau, [inv.a, inv.b, inv.d, inv.e, inv.xoff, inv.yoff])
        c0, l0, c1, l1 = [int(v) for v in ap.bounds]
        if c0 < 0 or l0 < 0 or c1 >= W or l1 >= H:
            continue
        m = rf.rasterize([(affine_transform(ap, [1, 0, 0, 1, -c0, -l0]), 1)], out_shape=(l1 - l0 + 1, c1 - c0 + 1), dtype="uint8").astype(bool)
        px = img[l0:l1 + 1, c0:c1 + 1][m]
        if len(px) < 20:
            continue
        g16 = px.astype(np.int16)
        clair = ~((g16.mean(1) < 110) & (g16.max(1) - g16.min(1) < 40))      # hors bâtiments et traits noirs
        px = px[clair]
        if len(px) < 20:
            continue
        lp = cv2.cvtColor(px.reshape(-1, 1, 3), cv2.COLOR_RGB2LAB).reshape(-1, 3).astype(np.float32)
        de = np.linalg.norm(lp[:, None, :] - refs[None], axis=2)
        k = de.argmin(1)
        ok = de.min(1) < seuil_de
        if ok.mean() < 0.12:
            out.append({"index": idx, "zone": None, "part_coloree": float(ok.mean())})
            continue
        familles = np.array(fam)[k[ok]]
        vals, n = np.unique(familles, return_counts=True)
        f = vals[n.argmax()]
        part = float((familles == f).sum() / len(px))
        membres = [i for i, p in enumerate(pastilles) if fam[i] == f]
        pleine = [i for i in membres if not pastilles[i].hachuree]
        hach = [i for i in membres if pastilles[i].hachuree]
        if part >= 0.15 and pleine:
            z = pastilles[pleine[0]].code_zone
        elif hach:
            z = pastilles[hach[0]].code_zone
        else:
            z = pastilles[membres[0]].code_zone
        out.append({"index": idx, "zone": z, "part_coloree": part})
    return out
