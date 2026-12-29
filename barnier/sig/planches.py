"""Planches de zonage PDF calées sur la carte, pour lire soi-même la zone d'un bâtiment.

Pour chaque page d'un plan de zonage publié en PDF :
1. rendu de la page en image ; les traits noirs ou gris (fond cadastral) sont isolés des aplats de couleur ;
2. calage sur les limites des parcelles et des bâtiments du cadastre (PCI) des communes du plan :
   recherche de l'échelle et de la position par corrélation à plusieurs résolutions, puis affine par ECC ;
3. deux contrôles, dans les deux sens : part des traits de la carte qui retombent à moins de 2 m d'une limite
   du cadastre, et part des limites du cadastre retrouvées sur la carte, chacune comparée à la même mesure
   après un décalage volontaire de 150 m. Une planche n'est gardée que si les deux écarts sont nets ;
4. image redressée en Web Mercator (EPSG:3857), blanc rendu transparent, au format WebP.

La planche sert à l'affichage. Elle ne remplace pas un zonage officiel et ne fonde aucune réponse.
"""
from __future__ import annotations

import io
import math
import re

import cv2
import geopandas as gpd
import numpy as np
import pymupdf
import requests
from pyproj import Transformer
from shapely.geometry import box


WFS = "https://data.geopf.fr/wfs/ows"
L93_VERS_WM = Transformer.from_crs(2154, 3857, always_xy=True)
WM_VERS_L93 = Transformer.from_crs(3857, 2154, always_xy=True)
WM_VERS_WGS = Transformer.from_crs(3857, 4326, always_xy=True)
COTE_MAX_PAGE = 9000
COTE_MAX_IMAGE = 4096

# Contrôle du calage sur les traits du cadastre, mesuré sur des calages vrais (Laval, Viviez : rapport 1,6 à 2,6,
# gain 0,21 à 0,38) et faux (carte calée sur une autre commune : rapport 1,2, gain 0,07 à 0,08).
# Second contrôle, dans l'autre sens : part des limites du cadastre retrouvées sur la carte (vrais : gain 0,35 à 0,52 ;
# tableau calé par erreur sur un quartier dense : 0,05).
# Contrôle visuel de 24 planches tirées au hasard dans la première passe nationale : les calages faux avaient tous
# un écart médian d'au moins 2,1 m ou une échelle proche de la borne basse de la recherche (moins de 0,2 m par pixel).
CONTROLE = {"rapport_min": 1.45, "gain_min": 0.15, "ecart_median_max_m": 1.8, "gain_rappel_min": 0.2, "m_par_pixel_min": 0.2}


def controle_ok(c: dict) -> bool:
    return (c["rapport_hasard"] >= CONTROLE["rapport_min"] and c["part_2m"] - c["part_hasard"] >= CONTROLE["gain_min"]
            and c["ecart_median_m"] is not None and c["ecart_median_m"] <= CONTROLE["ecart_median_max_m"])


def batiments(emprise_l93, session: requests.Session | None = None, par_page: int = 5000, maxi: int = 400_000,
              couche: str = "BDTOPO_V3:batiment", champ: str = "geometrie", tri: str = "cleabs") -> gpd.GeoDataFrame:
    """Objets d'une couche WFS de la Géoplateforme dans l'emprise (Lambert-93), par pages successives."""
    s = session or requests.Session()
    x0, y0, x1, y1 = emprise_l93.bounds
    morceaux, debut = [], 0
    while debut < maxi:
        r = s.get(WFS, params={"SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetFeature",
                               "TYPENAMES": couche, "OUTPUTFORMAT": "application/json",
                               "SRSNAME": "EPSG:2154", "PROPERTYNAME": champ, "COUNT": par_page,
                               "STARTINDEX": debut, "SORTBY": tri,
                               "BBOX": f"{x0},{y0},{x1},{y1},urn:ogc:def:crs:EPSG::2154"}, timeout=300)
        r.raise_for_status()
        g = gpd.read_file(io.BytesIO(r.content))
        if len(g):
            morceaux.append(g[["geometry"]])
        if len(g) < par_page:
            break
        debut += par_page
    if not morceaux:
        return gpd.GeoDataFrame(geometry=[], crs=2154)
    b = gpd.GeoDataFrame(np.concatenate([m.geometry.values for m in morceaux]), columns=["geometry"], geometry="geometry")
    b = b.set_crs(2154, allow_override=True)
    b = b[b.intersects(emprise_l93)]
    return b.reset_index(drop=True)


def pages(pdf: bytes, maxi: int = 40):
    """Images RVB des pages du PDF (au plus ``maxi`` pages), avec leur facteur de rendu."""
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    for k, page in enumerate(doc):
        if k >= maxi:
            break
        w, h = page.rect.width, page.rect.height
        z = min(COTE_MAX_PAGE / max(w, h), 300 / 72)
        imgs = page.get_images()
        if imgs:                                       # scan : résolution de l'image d'origine, sans dépasser le plafond
            try:
                info = doc.extract_image(imgs[0][0])
                z = min(COTE_MAX_PAGE / max(w, h), max(z * 0.5, info["width"] / w))
            except Exception:
                pass
        pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False)
        img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3].copy()
        texte = page.get_text()
        yield k, img, {"zoom": z, "echelles": echelles_lues(texte), "texte": len(texte.strip())}


def echelles_lues(texte: str) -> list[int]:
    """Échelles écrites sur la page (« 1/5000 », « 1 : 10 000 », « échelle 1/2 500 »)."""
    out = []
    for m in re.finditer(r"\b1\s*[/:]\s*(\d{1,2}[\s.\u202f\u00a0]?\d{3})\b", texte):
        n = int(re.sub(r"\D", "", m.group(1)))
        if 500 <= n <= 50000 and n not in out:
            out.append(n)
    return out


def plages_m_par_pixel(meta: dict) -> list[tuple[float, float]]:
    """Plages d'échelle (m/pixel) à essayer : échelles lues sur la page, puis 1/1 000 à 1/25 000."""
    px = 0.0254 / (72 * meta["zoom"])                  # mètres-papier par pixel
    lues = [(e * px * 0.96, e * px * 1.04) for e in meta.get("echelles", [])]
    return lues + [(1000 * px, 25000 * px)]


def redresser(img: np.ndarray, A, utile: tuple[float, float, float, float] | None = None) -> tuple[bytes, list[list[float]]]:
    """Image WebP en Web Mercator (blanc transparent) et ses bornes [[sud, ouest], [nord, est]].

    ``utile`` : partie de la page à garder (col0, lig0, col1, lig1), la carte sans le cartouche ni la légende."""
    H, W = img.shape[:2]
    c0, l0, c1, l1 = utile or (0, 0, W, H)
    coins = [(c0, l0), (c1, l0), (c1, l1), (c0, l1)]
    xl = [A.a * c + A.b * l + A.c for c, l in coins]
    yl = [A.d * c + A.e * l + A.f for c, l in coins]
    xw, yw = L93_VERS_WM.transform(xl, yl)
    X0, X1, Y0, Y1 = min(xw), max(xw), min(yw), max(yw)
    # résolution : celle de la carte (corrigée de l'échelle Web Mercator), plafonnée en taille d'image
    lat = WM_VERS_WGS.transform((X0 + X1) / 2, (Y0 + Y1) / 2)[1]
    res = math.hypot(A.a, A.d) / math.cos(math.radians(lat))
    res = max(res, (X1 - X0) / COTE_MAX_IMAGE, (Y1 - Y0) / COTE_MAX_IMAGE)
    w, h = int((X1 - X0) / res) + 1, int((Y1 - Y0) / res) + 1
    gx, gy = np.meshgrid(X0 + (np.arange(w) + 0.5) * res, Y1 - (np.arange(h) + 0.5) * res)
    lx, ly = WM_VERS_L93.transform(gx.ravel(), gy.ravel())
    inv = ~A
    mc = (inv.a * lx + inv.b * ly + inv.c).reshape(h, w).astype(np.float32)
    ml = (inv.d * lx + inv.e * ly + inv.f).reshape(h, w).astype(np.float32)
    dedans = (mc >= c0) & (mc < c1) & (ml >= l0) & (ml < l1)
    sortie = cv2.remap(img, mc, ml, cv2.INTER_AREA if res > 1.5 * math.hypot(A.a, A.d) else cv2.INTER_LINEAR,
                       borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255))
    alpha = np.where(dedans & (sortie.min(2) < 235), 255, 0).astype(np.uint8)
    rgba = np.dstack([sortie[:, :, ::-1], alpha])
    ok, buf = cv2.imencode(".webp", rgba, [cv2.IMWRITE_WEBP_QUALITY, 70])
    lon0, lat0 = WM_VERS_WGS.transform(X0, Y1 - h * res)
    lon1, lat1 = WM_VERS_WGS.transform(X0 + w * res, Y1)
    return buf.tobytes(), [[round(lat0, 7), round(lon0, 7)], [round(lat1, 7), round(lon1, 7)]]


def emprise_communes(communes: gpd.GeoDataFrame, codes: list[str], marge_m: float = 500):
    c = communes[communes.code_insee.isin(codes)]
    if c.empty:
        return None
    return c.geometry.union_all().buffer(marge_m)


def cadre(A, W, H):
    xs = [A.a * c + A.b * l + A.c for c, l in ((0, 0), (W, 0), (W, H), (0, H))]
    ys = [A.d * c + A.e * l + A.f for c, l in ((0, 0), (W, 0), (W, H), (0, H))]
    return box(min(xs), min(ys), max(xs), max(ys))


# --- Calage sur les traits du cadastre (parcelles et bâtiments dessinés en contour ou hachurés) ---

def cadastre(emprise_l93, session: requests.Session | None = None) -> gpd.GeoSeries:
    """Contours des parcelles et des bâtiments du cadastre (PCI) dans l'emprise, en lignes."""
    p = batiments(emprise_l93, session, couche="CADASTRALPARCELS.PARCELLAIRE_EXPRESS:parcelle", champ="geom", tri="gid")
    b = batiments(emprise_l93, session, couche="CADASTRALPARCELS.PARCELLAIRE_EXPRESS:batiment", champ="geom", tri="gid")
    return gpd.GeoSeries(list(p.geometry.boundary) + list(b.geometry.boundary), crs=2154)


def traits(img: np.ndarray) -> np.ndarray:
    """Traits noirs ou gris de la carte (fond cadastral, écritures), sans les aplats et contours de couleur."""
    g = img.astype(np.int16)
    return ((g.min(2) < 170) & (g.max(2) - g.min(2) < 60)).astype(np.uint8)


def _raster_lignes(lignes, x0, y1, w, h, r):
    import rasterio.features as rf
    from affine import Affine
    t = Affine(r, 0, x0, 0, -r, y1)
    return rf.rasterize(((g, 1) for g in lignes if not g.is_empty), out_shape=(h, w), transform=t, dtype="uint8", all_touched=True)


def _gabarit(M, s, R, flou):
    H, W = M.shape
    tw, th = int(W * s / R), int(H * s / R)
    return cv2.GaussianBlur(cv2.resize(M, (tw, th), interpolation=cv2.INTER_AREA), (0, 0), flou)


def _correler(ref, tm):
    ref = ref + np.random.default_rng(0).uniform(0, 1e-3, ref.shape).astype(np.float32)   # évite les fenêtres sans variance
    return cv2.matchTemplate(ref, tm, cv2.TM_CCOEFF_NORMED)


def candidats(M: np.ndarray, lignes: gpd.GeoSeries, echelles, pas: int = 70, garder: int = 6) -> list[tuple]:
    """Recherche grossière : pour chaque échelle (m/pixel), meilleure position ; résolution adaptée à l'échelle."""
    H, W = M.shape
    x0, y0, x1, y1 = lignes.total_bounds
    refs = {}
    out = []
    for s in np.exp(np.linspace(np.log(echelles[0]), np.log(echelles[1]), pas)):
        R = min((4.0, 8.0, 16.0, 32.0), key=lambda r: abs(math.log(W * s / r / 300)))
        if R not in refs:
            w, h = int((x1 - x0) / R) + 1, int((y1 - y0) / R) + 1
            refs[R] = cv2.GaussianBlur(_raster_lignes(lignes, x0, y1, w, h, R).astype(np.float32), (0, 0), 1.5)
        ref = refs[R]
        tm = _gabarit(M, s, R, 1.5)
        if tm.shape[1] >= ref.shape[1] or tm.shape[0] >= ref.shape[0] or min(tm.shape) < 30:
            continue
        _, mx, _, loc = cv2.minMaxLoc(_correler(ref, tm))
        out.append((mx, s, x0 + loc[0] * R, y1 - loc[1] * R))
    out.sort(reverse=True)
    choisis = []
    for c in out:                                   # candidats distincts (position ou échelle différente)
        if all(abs(math.log(c[1] / d[1])) > 0.05 or math.hypot(c[2] - d[2], c[3] - d[3]) > 300 for d in choisis):
            choisis.append(c)
        if len(choisis) >= garder:
            break
    return choisis


def affiner(M: np.ndarray, lignes: gpd.GeoSeries, cand) -> dict | None:
    """Affinage d'un candidat : corrélation à résolution fine autour de la position, puis affine par ECC."""
    from affine import Affine
    H, W = M.shape
    _, s, gx, gy = cand
    R2 = max(1.5, W * s / 1500)
    marge = max(300, 0.15 * W * s)
    ex0, ey1 = gx - marge, gy + marge
    w, h = int((W * s * 1.08 + 2 * marge) / R2), int((H * s * 1.08 + 2 * marge) / R2)
    sub = lignes.cx[ex0:ex0 + w * R2, ey1 - h * R2:ey1]
    if len(sub) == 0:
        return None
    ref2 = cv2.GaussianBlur(_raster_lignes(sub, ex0, ey1, w, h, R2).astype(np.float32), (0, 0), 1.2)
    best = None
    for ss in s * np.exp(np.linspace(-0.08, 0.08, 25)):
        tm = _gabarit(M, ss, R2, 1.2)
        if tm.shape[1] >= w or tm.shape[0] >= h:
            continue
        _, mx, _, loc = cv2.minMaxLoc(_correler(ref2, tm))
        if best is None or mx > best[0]:
            best = (mx, ss, loc)
    if best is None:
        return None
    score, ss, l2 = best
    A = Affine(ss, 0, ex0 + l2[0] * R2, 0, -ss, ey1 - l2[1] * R2)     # page (col, lig) -> Lambert-93
    R3 = max(1.5, ss)
    cx0, cy0, cx1, cy1 = cadre(A, W, H).bounds
    if (cx1 - cx0) * (cy1 - cy0) / R3 ** 2 > 36e6:
        R3 = math.sqrt((cx1 - cx0) * (cy1 - cy0) / 36e6)
    gw, gh = int((cx1 - cx0) / R3), int((cy1 - cy0) / R3)
    G = Affine(R3, 0, cx0, 0, -R3, cy1)                                    # grille -> Lambert-93
    ref3 = cv2.GaussianBlur(_raster_lignes(lignes.cx[cx0:cx1, cy0:cy1], cx0, cy1, gw, gh, R3).astype(np.float32), (0, 0), 2)
    P = ~A * G                                                             # grille -> page
    pm = np.float32([[P.a, P.b, P.c], [P.d, P.e, P.f]])
    flou_page = (R3 / ss) / 2
    Mf = cv2.GaussianBlur(M, (0, 0), flou_page) if flou_page > 0.7 else M
    proj = cv2.GaussianBlur(cv2.warpAffine(Mf, pm, (gw, gh), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP), (0, 0), 2)
    try:
        _, warp = cv2.findTransformECC(ref3, proj, np.eye(2, 3, dtype=np.float32), cv2.MOTION_AFFINE,
                                       (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-6), None, 5)
        Wm = Affine(*map(float, warp[0]), *map(float, warp[1]))           # grille(cadastre) -> grille(page projetée)
        A2 = G * ~Wm * ~G * A
        if abs(math.log(math.hypot(A2.a, A2.d) / ss)) < 0.1:              # l'ECC ne doit pas changer l'échelle
            A = A2
    except cv2.error:
        pass
    return {"A": A, "m_par_pixel": float(math.hypot(A.a, A.d)), "score": float(score)}


def caler_traits(img: np.ndarray, lignes: gpd.GeoSeries, plages) -> dict | None:
    """Calage de la page sur le cadastre ; chaque candidat est affiné puis contrôlé, le meilleur contrôle l'emporte."""
    M = traits(img).astype(np.float32)
    meilleur = None
    for pl in plages:
        for c in candidats(M, lignes, pl, pas=48 if pl[1] / pl[0] > 2 else 7, garder=5):
            r = affiner(M, lignes, c)
            if r is None:
                continue
            r["controle"] = controler_traits(img, r["A"], lignes)
            r["accepte"] = controle_ok(r["controle"]) and r["m_par_pixel"] >= CONTROLE["m_par_pixel_min"]
            if r["accepte"]:
                r["controle"].update(rappel_cadastre(img, r["A"], lignes, r["controle"]["utile"]))
                r["accepte"] = r["controle"]["rappel_cadastre"] - r["controle"]["rappel_hasard"] >= CONTROLE["gain_rappel_min"]
            cle = (r["accepte"], r["controle"]["part_2m"] - r["controle"]["part_hasard"])
            if meilleur is None or cle > meilleur[0]:
                meilleur = (cle, r)
            if r["accepte"]:
                return r
    return meilleur[1] if meilleur else None


def controler_traits(img: np.ndarray, A, lignes: gpd.GeoSeries, n: int = 30000) -> dict:
    """Distance des traits de la carte aux traits du cadastre après calage, et la même après un décalage de 150 m."""
    ys, xs = np.nonzero(traits(img))
    if len(xs) < 1000:
        return {"part_2m": 0.0, "part_hasard": 0.0, "rapport_hasard": 0.0, "ecart_median_m": None}
    k = np.random.default_rng(0).choice(len(xs), min(n, len(xs)), replace=False)
    X = A.a * xs[k] + A.b * ys[k] + A.c
    Y = A.d * xs[k] + A.e * ys[k] + A.f
    R = 0.75
    x0, y0, x1, y1 = X.min() - 200, Y.min() - 200, X.max() + 200, Y.max() + 200
    w, h = int((x1 - x0) / R) + 1, int((y1 - y0) / R) + 1
    if w * h > 2.5e8:
        R = math.sqrt((x1 - x0) * (y1 - y0) / 2.5e8); w, h = int((x1 - x0) / R) + 1, int((y1 - y0) / R) + 1
    ras = _raster_lignes(lignes.cx[x0:x1, y0:y1], x0, y1, w, h, R)
    dist = cv2.distanceTransform((1 - ras).astype(np.uint8), cv2.DIST_L2, 5) * R

    def d(dx, dy):
        c = np.clip(((X + dx - x0) / R).astype(int), 0, w - 1); l = np.clip(((y1 - Y - dy) / R).astype(int), 0, h - 1)
        return dist[l, c]
    d0 = d(0, 0)
    ok = d0 <= 2
    if ok.sum() > 100:                                  # partie de la page où les traits retombent sur le cadastre
        xc, yc = xs[k][ok], ys[k][ok]
        c0, c1 = np.percentile(xc, [0.5, 99.5]); l0, l1 = np.percentile(yc, [0.5, 99.5])
        mc, ml = 0.08 * (c1 - c0), 0.08 * (l1 - l0)
        H, W = img.shape[:2]
        utile = (float(max(0, c0 - mc)), float(max(0, l0 - ml)), float(min(W, c1 + mc)), float(min(H, l1 + ml)))
    else:
        utile = None
    hasard = np.mean([(d(*o) <= 2).mean() for o in ((150, 0), (0, 150), (-150, 0), (0, -150))])
    p = float((d0 <= 2).mean())
    return {"part_2m": round(p, 3), "part_hasard": round(float(hasard), 3), "rapport_hasard": round(p / max(hasard, 1e-3), 2),
            "ecart_median_m": round(float(np.median(d0[d0 <= 10])) if (d0 <= 10).any() else 99.0, 2), "utile": utile}


def rappel_cadastre(img: np.ndarray, A, lignes: gpd.GeoSeries, utile=None, R: float = 1.0) -> dict:
    """Part des traits du cadastre (dans la partie utile de la carte) retrouvés sur la carte à moins de 2 m.

    Une carte dessinée sur le cadastre en reproduit la plupart des limites ; un tableau ou une légende
    calés par erreur sur un quartier dense n'en reproduisent presque aucune."""
    from affine import Affine
    H, W = img.shape[:2]
    c0, l0, c1, l1 = utile or (0, 0, W, H)
    xs = [A.a * c + A.b * l + A.c for c, l in ((c0, l0), (c1, l0), (c1, l1), (c0, l1))]
    ys = [A.d * c + A.e * l + A.f for c, l in ((c0, l0), (c1, l0), (c1, l1), (c0, l1))]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    if (x1 - x0) * (y1 - y0) / R ** 2 > 30e6:
        R = math.sqrt((x1 - x0) * (y1 - y0) / 30e6)
    gw, gh = int((x1 - x0) / R) + 1, int((y1 - y0) / R) + 1
    G = Affine(R, 0, x0, 0, -R, y1)
    P = ~A * G
    pm = np.float32([[P.a, P.b, P.c], [P.d, P.e, P.f]])
    T = traits(img)
    s = math.hypot(A.a, A.d)
    if R / s > 1.5:                                     # la page est plus fine que la grille : on épaissit avant de réduire
        k = int(R / s) | 1
        T = cv2.dilate(T, np.ones((k, k), np.uint8))
    carte = cv2.warpAffine(T, pm, (gw, gh), flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP)
    # pixels hors de la partie utile : ni carte ni cadastre
    cc, ll = np.meshgrid(np.arange(gw), np.arange(gh))
    pc = P.a * cc + P.b * ll + P.c; pl = P.d * cc + P.e * ll + P.f
    dedans = (pc >= c0) & (pc < c1) & (pl >= l0) & (pl < l1)
    dist = cv2.distanceTransform((1 - carte).astype(np.uint8), cv2.DIST_L2, 5) * R
    cad = _raster_lignes(lignes.cx[x0 - 200:x1 + 200, y0 - 200:y1 + 200], x0, y1, gw, gh, R).astype(bool)

    def rappel(dx, dy):
        c = np.roll(np.roll(cad, int(dy / R), 0), int(dx / R), 1) & dedans
        return float((dist[c] <= 2).mean()) if c.sum() > 500 else 0.0
    r0 = rappel(0, 0)
    rh = float(np.mean([rappel(*o) for o in ((150, 0), (0, 150), (-150, 0), (0, -150))]))
    return {"rappel_cadastre": round(r0, 3), "rappel_hasard": round(rh, 3)}
