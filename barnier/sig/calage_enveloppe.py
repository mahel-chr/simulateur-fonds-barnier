"""Calage d'une planche PDF sur l'enveloppe réglementaire du plan (assiette de la servitude PM1/PM3 publiée au
Géoportail de l'urbanisme), pour les cartes où le cadastre se lit mal (scans au 1/10 000 et plus, fonds IGN).

L'enveloppe est l'union des zones réglementaires : sur la carte, c'est la tache colorée. On cherche l'échelle et la
position qui superposent la tache à l'enveloppe, puis on affine par une transformation affine (ECC). Contrôle : la
distance médiane des bords de la tache au bord de l'enveloppe, et la même mesure après un décalage de 150 m.
Sur 40 planches de plans dont le zonage officiel est publié, cette distance suit l'écart réel aux limites officielles
(écart réel = distance + 0,1 à 1,3 m quand la distance est inférieure à 4 m) ; voir CONTROLE_ENVELOPPE."""
from __future__ import annotations

import math

import cv2
import numpy as np
import rasterio.features as rf
from affine import Affine

from .seuils_planches import CONTROLE_ENVELOPPE


def masque_couleur(img: np.ndarray) -> np.ndarray:
    """Tache des aplats et hachures de couleur, sans les cases de légende ni les petits éléments."""
    hsv = cv2.cvtColor(img, cv2.COLOR_RGB2HSV)
    m = ((hsv[..., 1] > 60) & (hsv[..., 2] > 80)).astype(np.uint8)
    k = max(3, int(min(img.shape[:2]) / 300) | 1)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k * 3, k * 3)))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    aire_page = img.shape[0] * img.shape[1]
    garde = np.zeros(n, bool)
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if a >= aire_page * 0.002 and not (a / (w * h) > 0.9 and w * h < aire_page * 0.02):
            garde[i] = True
    return garde[lab].astype(np.uint8)


def _raster(env, G, gw, gh):
    return rf.rasterize([(env, 1)], out_shape=(gh, gw), transform=G, dtype="uint8")


def _grille(A, W, H, R, plafond=40e6):
    xs = [A.a * c + A.b * l + A.c for c, l in ((0, 0), (W, 0), (W, H), (0, H))]
    ys = [A.d * c + A.e * l + A.f for c, l in ((0, 0), (W, 0), (W, H), (0, H))]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    if (x1 - x0) * (y1 - y0) / R ** 2 > plafond:
        R = math.sqrt((x1 - x0) * (y1 - y0) / plafond)
    return Affine(R, 0, x0, 0, -R, y1), int((x1 - x0) / R) + 1, int((y1 - y0) / R) + 1


def _projeter(M, A, G, gw, gh):
    P = ~A * G
    return cv2.warpAffine(M.astype(np.float32), np.float32([[P.a, P.b, P.c], [P.d, P.e, P.f]]), (gw, gh),
                          flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)


def chercher(M: np.ndarray, env, plages) -> tuple | None:
    """Recherche grossière (échelle, position) de la tache dans l'enveloppe ; renvoie (score, m/pixel, x0, y1)."""
    H, W = M.shape
    ex = env.bounds
    taille = max(ex[2] - ex[0], ex[3] - ex[1])
    best = None
    for a, b in plages:
        for s in np.exp(np.linspace(math.log(a), math.log(b), 60 if b / a > 2 else 9)):
            larg = W * s
            R = max(2.0, max(larg, taille) / 400)
            x0, y1 = ex[0] - larg, ex[3] + larg
            w, h = int((ex[2] + larg - x0) / R) + 1, int((y1 - ex[1] + larg) / R) + 1
            ref = _raster(env, Affine(R, 0, x0, 0, -R, y1), w, h).astype(np.float32)
            tw, th = int(W * s / R), int(H * s / R)
            if tw < 20 or th < 20 or tw >= w or th >= h:
                continue
            tm = cv2.resize(M.astype(np.float32), (tw, th), interpolation=cv2.INTER_AREA)
            if tm.std() < 1e-3:
                continue
            _, mx, _, loc = cv2.minMaxLoc(cv2.matchTemplate(ref, tm, cv2.TM_CCOEFF_NORMED))
            if best is None or mx > best[0]:
                best = (float(mx), float(s), x0 + loc[0] * R, y1 - loc[1] * R)
    return best


def affiner(M: np.ndarray, env, A):
    """Affine par ECC (tache projetée contre enveloppe), à deux résolutions ; l'échelle ne peut varier que de 12 %."""
    H, W = M.shape
    s = math.hypot(A.a, A.d)
    for R in (max(4 * s, 1.0), max(s, 1.0)):
        G, gw, gh = _grille(A, W, H, R)
        ref = cv2.GaussianBlur(_raster(env, G, gw, gh).astype(np.float32), (0, 0), 3)
        proj = cv2.GaussianBlur(_projeter(M, A, G, gw, gh), (0, 0), 3)
        try:
            _, w = cv2.findTransformECC(ref, proj, np.eye(2, 3, dtype=np.float32), cv2.MOTION_AFFINE,
                                        (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 300, 1e-7), None, 5)
        except cv2.error:
            break
        A2 = G * ~Affine(*map(float, w[0]), *map(float, w[1])) * ~G * A
        s2, s3 = math.hypot(A2.a, A2.d), math.hypot(A2.b, A2.e)
        if abs(math.log(s2 / s)) < 0.12 and abs(math.log(s3 / s)) < 0.12 and abs(A2.b * A2.a + A2.d * A2.e) / s2 / s3 < 0.03:
            A = A2
    return A


def controler(M: np.ndarray, env, A, decal: float = 150.0) -> dict:
    H, W = M.shape
    s = math.hypot(A.a, A.d)
    G, gw, gh = _grille(A, W, H, max(s, 1.0))
    R = G.a
    proj = (_projeter(M, A, G, gw, gh) > 0.5).astype(np.uint8)
    bords = cv2.morphologyEx(proj, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) > 0

    def mesure(dx, dy):
        e = _raster(env, Affine(R, 0, G.c - dx, 0, -R, G.f - dy), gw, gh)
        hors = (cv2.morphologyEx(e, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) == 0).astype(np.uint8)
        d = (cv2.distanceTransform(hors, cv2.DIST_L2, 3) * R)[bords]
        if not len(d):
            return 1e9, 0.0, 0.0
        return float(np.median(d)), float(np.mean(d < 5)), float((proj & e).sum() / max(proj.sum(), 1))

    m0 = mesure(0, 0)
    h = max(mesure(dx, dy)[1] for dx, dy in ((decal, 0), (-decal, 0), (0, decal), (0, -decal)))
    return {"ecart_bord_m": round(m0[0], 2), "part_5m": round(m0[1], 3), "part_5m_hasard": round(h, 3),
            "dans_enveloppe": round(m0[2], 3), "m_par_pixel": round(s, 3)}


def accepte(c: dict) -> bool:
    k = CONTROLE_ENVELOPPE
    return (c["ecart_bord_m"] <= k["ecart_bord_max_m"] and c["part_5m"] >= k["part_5m_min"]
            and c["part_5m_hasard"] <= k["part_5m_hasard_max"])


def partie_utile(M: np.ndarray, env, A, marge_m: float = 300) -> tuple[int, int, int, int]:
    """Cadre (col0, lig0, col1, lig1) de la tache située dans l'enveloppe élargie : écarte cartouche, légende, cartons."""
    H, W = M.shape
    G, gw, gh = _grille(A, W, H, max(math.hypot(A.a, A.d), 1.0) * 2)
    e = _raster(env.buffer(marge_m), G, gw, gh)
    ys, xs = np.nonzero(M)
    if not len(xs):
        return 0, 0, W, H
    k = np.random.default_rng(0).choice(len(xs), min(200000, len(xs)), replace=False)
    xs, ys = xs[k], ys[k]
    X, Y = A.a * xs + A.b * ys + A.c, A.d * xs + A.e * ys + A.f
    inv = ~G
    c = np.clip((inv.a * X + inv.b * Y + inv.c).astype(int), 0, gw - 1)
    l = np.clip((inv.d * X + inv.e * Y + inv.f).astype(int), 0, gh - 1)
    dedans = e[l, c] > 0
    if dedans.sum() < 100:
        return 0, 0, W, H
    xs, ys = xs[dedans], ys[dedans]
    px = 0.05 * (xs.max() - xs.min()) + marge_m / math.hypot(A.a, A.d)
    py = 0.05 * (ys.max() - ys.min()) + marge_m / math.hypot(A.a, A.d)
    return (max(0, int(xs.min() - px)), max(0, int(ys.min() - py)), min(W, int(xs.max() + px)), min(H, int(ys.max() + py)))


def caler(img: np.ndarray, meta: dict, env, plages_fn) -> dict | None:
    """Calage complet d'une page (image pleine résolution) ; A va des pixels de ``img`` au Lambert-93."""
    sc = 1500 / max(img.shape[:2])
    petit = cv2.resize(img, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA)
    M = masque_couleur(petit)
    if M.mean() < 0.005:
        return None
    b = chercher(M, env, plages_fn(dict(meta, zoom=meta["zoom"] * sc)))
    if not b:
        return None
    sc2 = min(1.0, 4000 / max(img.shape[:2]))
    moyen = cv2.resize(img, None, fx=sc2, fy=sc2, interpolation=cv2.INTER_AREA) if sc2 < 1 else img
    M2 = masque_couleur(moyen)
    A = affiner(M2, env, Affine(b[1] * sc / sc2, 0, b[2], 0, -b[1] * sc / sc2, b[3]))
    c = controler(M2, env, A)
    c["score_recherche"] = round(b[0], 3)
    u = partie_utile(M2, env, A)
    return {"A": A * Affine.scale(sc2), "controle": c, "accepte": accepte(c),
            "utile": tuple(int(v / sc2) for v in u), "m_par_pixel": math.hypot(A.a, A.d) * sc2}
