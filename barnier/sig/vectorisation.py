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
from collections import Counter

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


# ------------------------------------------------------------------ lecture par zone (légende, hachures)
MOTS_HACHURE = re.compile(r"hachur|tram[ée]|ray[ée]|stri[ée]|quadrill", re.I)


def modeles_de_zones(zones_gaspar: list[dict], cases=()) -> tuple[list[dict], list[tuple]]:
    """Modèles de lecture, un par zone GASPAR lisible : couleur exacte de la case de légende quand le libellé de la
    case désigne la zone, sinon famille de couleur tirée du nom de la zone ; pleine ou hachurée. Une couleur partagée
    par deux zones de même aspect (plein ou hachuré) est ambiguë : aucune des deux n'est lue.
    Renvoie aussi les couleurs des cases de légende non rattachées, qui ne doivent être prises pour aucune zone."""
    modeles, pris = [], set()
    for c in cases:
        if c.code_zone and c.code_zone not in pris:
            z = next((z for z in zones_gaspar if (z.get("codeZone") or z.get("nom")) == c.code_zone), {})
            modeles.append({"code_zone": c.code_zone, "nom_zone": z.get("nom") or c.nom_zone, "reglementation": z.get("libelle"),
                            "rgb": tuple(c.rgb), "famille": None, "hachuree": bool(c.hachuree), "source": "légende"})
            pris.add(c.code_zone)
    autres = [tuple(c.rgb) for c in cases if not c.code_zone]
    restants = []
    for z in zones_gaspar:
        code = z.get("codeZone") or z.get("nom")
        if code in pris:
            continue
        f = famille_de_zone(z.get("nom"), z.get("codeZone"))
        if f:
            restants.append({"code_zone": code, "nom_zone": z.get("nom"), "reglementation": z.get("libelle"), "rgb": None,
                             "famille": f, "hachuree": bool(MOTS_HACHURE.search(f"{z.get('nom')} {z.get('codeZone')}")),
                             "source": "nom de la zone"})
    # une famille déjà fixée par la légende n'est pas relue par le nom ; une famille + aspect doit être unique
    fam_legende = {famille_rgb(m["rgb"]) for m in modeles}
    cles = {}
    for m in restants:
        if m["famille"] in fam_legende:
            continue
        cles.setdefault((m["famille"], m["hachuree"]), []).append(m)
    modeles += [ms[0] for ms in cles.values() if len(ms) == 1]
    return modeles, autres


def famille_rgb(rgb) -> str | None:
    hsv = cv2.cvtColor(np.uint8([[rgb[::-1]]]), cv2.COLOR_BGR2HSV)[0, 0]
    if hsv[1] < 45 or hsv[2] < 90:
        return None
    for nom, plages in FAMILLES.items():
        if any(a <= hsv[0] < b for a, b in plages):
            return nom
    return None


def _lab_bgr(bgr: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)


def vectoriser_zones(rgba: np.ndarray, bornes, modeles: list[dict], autres=(), simplification_m: float = 1.5,
                     trou_min_m2: float = 500, cadastre_l93=None, ecart_max: float = 16.0) -> gpd.GeoDataFrame:
    """Polygones par zone du plan (Lambert-93) à partir des modèles de lecture.

    Couleur : écart CIELAB à la case de légende (au plus ``ecart_max``, et plus proche que toute autre case), ou
    famille de teinte. Aspect : densité locale de la couleur. Un aplat est couvert à plus de 70 % sur ~2,5 m ; une
    zone hachurée est couverte à 12 % ou plus sur ~12 m sans être un aplat. Quand une même couleur porte une zone
    pleine et une zone hachurée, la densité les sépare ; sinon la zone prend les deux aspects."""
    (s, o), (n, e) = bornes
    x0, y0 = WGS_VERS_WM.transform(o, s)
    x1, y1 = WGS_VERS_WM.transform(e, n)
    h, w = rgba.shape[:2]
    rx, ry = (x1 - x0) / w, (y1 - y0) / h
    T = Affine(rx, 0, x0, 0, -ry, y1)
    px_m = rx * np.cos(np.radians((s + n) / 2))
    vis = (rgba[:, :, 3] > 0) & ~cadres(rgba)
    hsv = cv2.cvtColor(rgba[:, :, :3], cv2.COLOR_BGR2HSV)
    colore = vis & (hsv[:, :, 1] >= 40) & (hsv[:, :, 2] >= 90)
    lab = _lab_bgr(rgba[:, :, :3])
    # couleurs de légende : modèles puis cases non rattachées (concurrentes)
    refs = [m["rgb"] for m in modeles if m["rgb"]] + list(autres)
    proche = None
    if refs:
        d = np.stack([np.linalg.norm(lab - _lab_bgr(np.uint8([[r[::-1]]]))[0, 0], axis=2) for r in refs])
        proche = np.where(d.min(0) <= ecart_max, d.argmin(0), -1)
    fam = familles(rgba)
    fam_modeles = Counter(m["famille"] or famille_rgb(m["rgb"]) for m in modeles)
    fam_autres = {famille_rgb(r) for r in autres}
    masques = []
    k_ref = 0
    for m in modeles:
        if m["rgb"]:
            mm = colore & (proche == k_ref)
            f = famille_rgb(m["rgb"])
            if f and fam_modeles[f] == 1 and f not in fam_autres:
                # teinte propre à cette zone sur la planche : les variations d'impression restent dans la zone
                mm |= colore & (fam == list(FAMILLES).index(f) + 1) & ((proche < 0) | (proche == k_ref))
            k_ref += 1
        else:
            mm = colore & (fam == list(FAMILLES).index(m["famille"]) + 1)
            if proche is not None and not m["hachuree"]:
                mm &= proche < 0                       # une couleur de légende n'est pas relue par famille
            # (une zone hachurée garde ces pixels : la densité la sépare de l'aplat de même couleur)
        masques.append(mm.astype(np.float32))
    k_fin = max(3, int(round(2.5 / px_m)) | 1)
    k_large = max(5, int(round(12 / px_m)) | 1)
    plein, hach = [], []
    for mm in masques:
        fin = cv2.blur(mm, (k_fin, k_fin))
        large = cv2.blur(mm, (k_large, k_large))
        p = cv2.morphologyEx((fin > 0.7).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((k_fin * 2 + 1,) * 2, np.uint8))
        hh = cv2.morphologyEx(((large >= 0.12) & (p == 0)).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((k_large,) * 2, np.uint8))
        plein.append(p.astype(bool)); hach.append(hh.astype(bool) & (p == 0))
    # une hachure se lit loin de tout aplat : la densité d'un aplat voisin déborde sinon de quelques mètres
    tout_plein = np.any(plein, 0).astype(np.float32) if plein else np.zeros((h, w), np.float32)
    loin = cv2.blur(tout_plein, (k_large, k_large)) < 0.02
    hach = [x & loin for x in hach]
    accord = None
    if cadastre_l93 is not None and len(cadastre_l93):
        from barnier.sig.planches import _raster_lignes
        pci = _raster_lignes(gpd.GeoSeries(cadastre_l93, crs=2154).to_crs(3857), x0, y1, w, h, rx).astype(bool)
        gris = cv2.cvtColor(rgba[:, :, :3], cv2.COLOR_BGR2GRAY)
        gris[rgba[:, :, 3] == 0] = 255
        fins = cv2.morphologyEx(gris, cv2.MORPH_BLACKHAT, np.ones((7, 7), np.uint8)) > 35
        accord = (pci, cv2.dilate(fins.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool))
    # groupes de même couleur : un modèle plein et un modèle hachuré se partagent les aspects
    def meme_couleur(a, b):
        if a["rgb"] and b["rgb"]:
            return np.linalg.norm(_lab_bgr(np.uint8([[a["rgb"][::-1]]]))[0, 0] - _lab_bgr(np.uint8([[b["rgb"][::-1]]]))[0, 0]) < 20
        return (a["famille"] or famille_rgb(a["rgb"])) == (b["famille"] or famille_rgb(b["rgb"]))
    lignes = []
    for i, m in enumerate(modeles):
        soeurs = [j for j, b in enumerate(modeles) if j != i and meme_couleur(m, b) and b["hachuree"] != m["hachuree"]]
        if soeurs:
            zone = hach[i] | np.any([hach[j] for j in soeurs], 0) if m["hachuree"] else plein[i] | np.any([plein[j] for j in soeurs], 0)
            zone = zone & ~(np.any([plein[j] for j in soeurs], 0) if m["hachuree"] else False)
        elif m["hachuree"]:
            zone = hach[i]                             # zone dite hachurée : seules les surfaces hachurées
        else:
            zone = masques[i] > 0                      # pas de variante de même couleur : lecture par aplat refermé
        zone = nettoyer(zone, px_m)
        if accord is not None and zone.any():
            zone = _sur_le_cadastre(zone, *accord)
        if not zone.any():
            continue
        for g, v in rf.shapes(zone, mask=zone.astype(bool), transform=T):
            lignes.append({"i": i, "geometry": shape(g)})
    cols = ["code_zone", "nom_zone", "reglementation", "famille", "hachuree", "source", "geometry"]
    if not lignes:
        return gpd.GeoDataFrame(columns=cols, geometry="geometry", crs=2154)
    g = gpd.GeoDataFrame(lignes, crs=3857).to_crs(2154)
    g["geometry"] = g.geometry.buffer(0)
    g = g.dissolve("i").reset_index()
    g["geometry"] = [_sans_trous(x, trou_min_m2).simplify(simplification_m) for x in g.geometry]
    for c in cols[:-1]:
        g[c] = [modeles[i].get(c) if c != "famille" else (modeles[i]["famille"] or famille_rgb(modeles[i]["rgb"])) for i in g.i]
    return g[cols]
