"""Lecture de la légende d'un plan de zonage PDF : case de couleur (pleine ou hachurée) → libellé → zone GASPAR.

Les lignes de texte viennent du PDF lui-même quand il est vectoriel, sinon de l'OCR (Tesseract, français). Pour chaque
ligne, la case de légende est cherchée juste à sa gauche : couleur médiane des pixels colorés, et part colorée de la case
(une case hachurée n'est colorée qu'en partie, par traits réguliers). Le libellé est ensuite rapproché des zones déclarées
dans GASPAR (code ou nom) ; un rapprochement n'est retenu que s'il désigne une seule zone.
"""
from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher

import cv2
import numpy as np
import pymupdf

os.environ.setdefault("OMP_THREAD_LIMIT", "1")       # Tesseract multi-fil : très lent en conteneur
DPI = 150
COTE_MAX = 9000
MOTS_HACHURE = re.compile(r"hachur|tram[ée]|ray[ée]|stri[ée]|quadrill", re.I)


@dataclass
class Case:
    libelle: str
    rgb: tuple
    part_coloree: float
    hachuree: bool
    source: str
    code_zone: str | None = None
    nom_zone: str | None = None
    reglementation: str | None = None


def _sans_accents(t: str) -> str:
    t = unicodedata.normalize("NFD", t or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def rendre(page: pymupdf.Page, dpi: int = DPI) -> tuple[np.ndarray, float]:
    z = min(dpi / 72, (COTE_MAX * dpi / DPI) / max(page.rect.width, page.rect.height))
    pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3].copy(), z


def lignes_vectorielles(page: pymupdf.Page, z: float) -> list[tuple[str, tuple]]:
    out = []
    for b in page.get_text("dict").get("blocks", []):
        for l in b.get("lines", []):
            t = " ".join(s["text"] for s in l.get("spans", [])).strip()
            if len(re.sub(r"[^A-Za-zÀ-ÿ0-9]", "", t)) >= 1:
                x0, y0, x1, y1 = l["bbox"]
                out.append((t, (x0 * z, y0 * z, x1 * z, y1 * z)))
    return out


def lignes_ocr(img: np.ndarray) -> list[tuple[str, tuple]]:
    import pytesseract
    from collections import defaultdict
    d = pytesseract.image_to_data(img, lang="fra", output_type=pytesseract.Output.DICT, config="--psm 11")
    par = defaultdict(list)
    for i, w in enumerate(d["text"]):
        if w.strip() and float(d["conf"][i]) > 30:
            par[(d["block_num"][i], d["par_num"][i], d["line_num"][i])].append(i)
    out = []
    for ix in par.values():
        t = " ".join(d["text"][i] for i in ix)
        x0 = min(d["left"][i] for i in ix); y0 = min(d["top"][i] for i in ix)
        x1 = max(d["left"][i] + d["width"][i] for i in ix); y1 = max(d["top"][i] + d["height"][i] for i in ix)
        out.append((t, (x0, y0, x1, y1)))
    return out


def case_a_gauche(img: np.ndarray, bbox) -> tuple | None:
    """Couleur et part colorée de la case de légende à gauche d'une ligne de texte.

    La case doit être isolée : un petit rectangle coloré qui ne touche ni le haut, ni le bas, ni la gauche de la fenêtre
    de recherche. Une étiquette écrite dans une zone de la carte (couleur tout autour) n'est donc pas prise pour une case."""
    x0, y0, x1, y1 = bbox
    h = max(4.0, y1 - y0)
    H, W = img.shape[:2]
    ya, yb = int(max(0, y0 - 1.0 * h)), int(min(H, y1 + 1.0 * h))
    xa, xb = int(max(0, x0 - 6.5 * h)), int(x0 - 0.1 * h)
    if xb - xa < 0.6 * h or yb - ya < h:
        return None
    bord_gauche = xa > 0
    zone = img[ya:yb, xa:xb].astype(np.int16)
    colore = ((zone.max(2) - zone.min(2) >= 40) & (zone.max(2) >= 90)).astype(np.uint8)
    k = max(3, int(0.25 * h) | 1)
    joint = cv2.morphologyEx(colore, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(joint, 8)
    best = None
    for i in range(1, n):
        x, y, w, hh, a = st[i]
        if a < 0.3 * h * h:
            continue
        if (bord_gauche and x <= 1) or y <= 1 or y + hh >= joint.shape[0] - 1:   # touche le bord : aplat de carte
            continue
        if not (0.3 * h <= hh <= 2.6 * h and 0.6 * h <= w <= 6.0 * h):
            continue
        if x + w < joint.shape[1] - 2.0 * h:                         # trop loin du texte
            continue
        if best is None or x + w > best[0] + best[2]:
            best = (x, y, w, hh)
    if best is None:
        return None
    x, y, w, hh = best
    m = colore[y:y + hh, x:x + w].astype(bool)
    px = zone[y:y + hh, x:x + w][m]
    if len(px) < 12:
        return None
    rgb = tuple(int(v) for v in np.median(px, 0))
    return rgb, float(m.mean())


def cases_candidates(img: np.ndarray) -> list[tuple]:
    """Petits rectangles colorés isolés (cases de légende), pleins ou hachurés : (x, y, w, h, part colorée, rgb)."""
    g = img.astype(np.int16)
    colore = ((g.max(2) - g.min(2) >= 40) & (g.max(2) >= 90)).astype(np.uint8)
    H, W = colore.shape
    out, vus = [], []
    for k in (5, 13):                                  # 13 : cases hachurées à traits espacés
        joint = cv2.morphologyEx(colore, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
        n, lab, st, _ = cv2.connectedComponentsWithStats(joint, 8)
        out += _cases(img, colore, st, n, W, H, vus)
    return out


def _cases(img, colore, st, n, W, H, vus):
    out = []
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if not (8 <= h <= 120 and 10 <= w <= 300 and 0.7 <= w / h <= 5.5):
            continue
        if a / (w * h) < 0.8:                          # la case refermée doit remplir son rectangle
            continue
        m = 3
        xa, ya, xb, yb = max(0, x - m * 3), max(0, y - m * 3), min(W, x + w + m * 3), min(H, y + h + m * 3)
        anneau = colore[ya:yb, xa:xb].sum() - colore[y:y + h, x:x + w].sum()
        if anneau > 0.05 * w * h:                      # couleur autour : morceau de carte, pas une case
            continue
        mc = colore[y:y + h, x:x + w].astype(bool)
        px = img[y:y + h, x:x + w][mc]
        if len(px) < 30:
            continue
        if any(abs(x - a) < 6 and abs(y - b) < 6 for a, b in vus):
            continue
        vus.append((x, y))
        out.append((int(x), int(y), int(w), int(h), float(mc.mean()), tuple(int(v) for v in np.median(px, 0))))
    return out


def texte_vectoriel(page: pymupdf.Page, z: float, case) -> str:
    x, y, w, h = case[:4]
    r = pymupdf.Rect((x + w + 1) / z, (y - 0.4 * h) / z, (x + w + 28 * h) / z, (y + 1.4 * h) / z) & page.rect
    if r.is_empty:
        return ""
    mots = [m for m in page.get_text("words", clip=r) if m[1] < (y + h) / z and m[3] > y / z]
    mots.sort(key=lambda m: m[0])
    return " ".join(m[4] for m in mots).strip()


def texte_ocr(grand: np.ndarray, f: float, case) -> str:
    """OCR de la bande à droite de la case, dans le rendu haute résolution (facteur f par rapport au rendu courant)."""
    import pytesseract
    x, y, w, h = case[:4]
    ya, yb = int((y - 0.15 * h) * f), int((y + 1.15 * h) * f)
    xa, xb = int((x + w + 1) * f), int((x + w + 28 * h) * f)
    im = grand[max(0, ya):yb, max(0, xa):xb]
    if im.shape[0] < 10 or im.shape[1] < 10:
        return ""
    # le libellé : de la première encre à droite de la case jusqu'au premier grand blanc (autre colonne de légende)
    encre = (im.min(2) < 140).mean(0) > 0.01
    cols = np.where(encre)[0]
    if not len(cols):
        return ""
    trou = int(2.0 * h * f)
    fin = cols[0]
    for c in cols:
        if c - fin > trou:
            break
        fin = c
    im = np.ascontiguousarray(im[:, max(0, cols[0] - 10):fin + 10])
    if im.shape[1] < 10:
        return ""
    try:
        t = pytesseract.image_to_string(im, lang="fra", config="--psm 6", timeout=20)
    except Exception:
        return ""
    t = next((l for l in t.splitlines() if l.strip()), "")
    return re.sub(r"\s+", " ", t).strip(" |-—_:.")


def lire(pdf: bytes, k: int) -> list[Case]:
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    page = doc[k]
    img, z = rendre(page)
    vect = len(page.get_text("words")) >= 5
    cand = cases_candidates(img)[:40]
    grand, f = None, 1.0
    if cand and not vect:
        grand, zg = rendre(page, 300)
        f = zg / z
    if vect:
        textes = [texte_vectoriel(page, z, c) for c in cand]
    else:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(4) as ex:
            textes = list(ex.map(lambda c: texte_ocr(grand, f, c), cand))
    cases = []
    for c, t in zip(cand, textes):
        if len(re.sub(r"[^A-Za-zÀ-ÿ0-9]", "", t)) < 1:
            continue
        part = c[4]
        hach = part < 0.6 or bool(MOTS_HACHURE.search(t))
        cases.append(Case(t[:120], c[5], round(part, 2), hach, "texte du PDF" if vect else "OCR"))
    return cases


def _score(lib: str, z: dict) -> float:
    L = _sans_accents(lib)
    toks = set(L.split())
    code = _sans_accents(z.get("codeZone") or "")
    nom = _sans_accents(z.get("nom") or "")
    s = 0.0
    if code and (code in toks or (len(code) >= 4 and code in L)):
        s = max(s, 2.0 if len(code) <= 3 else 2.5)
    if nom and len(nom) >= 4:
        if nom == L or (nom in L and len(nom) >= 6):
            s = max(s, 3.0)
        else:
            s = max(s, 2.0 * SequenceMatcher(None, nom, L).ratio() if SequenceMatcher(None, nom, L).ratio() >= 0.8 else 0)
    return s


def rattacher(cases: list[Case], zones_gaspar: list[dict]) -> list[Case]:
    """Chaque case reçoit la zone GASPAR dont le code ou le nom correspond, si une seule zone a le meilleur score.
    Les variantes hachurées ne prennent une zone que si son nom dit hachuré, ou si le plan n'a pas de zone pleine de
    même libellé."""
    out = []
    for c in cases:
        sc = sorted(((_score(c.libelle, z), i) for i, z in enumerate(zones_gaspar)), reverse=True)
        if not sc or sc[0][0] <= 0 or (len(sc) > 1 and sc[1][0] == sc[0][0]):
            continue
        z = zones_gaspar[sc[0][1]]
        out.append(Case(**{**asdict(c), "code_zone": z.get("codeZone") or z.get("nom"), "nom_zone": z.get("nom"),
                           "reglementation": z.get("libelle")}))
    # une même zone lue sur deux cases de couleurs différentes : on garde la case dont le libellé colle le mieux
    par_zone = {}
    for c in out:
        par_zone.setdefault(c.code_zone, []).append(c)
    final = []
    for zs in par_zone.values():
        if len(zs) == 1:
            final.append(zs[0])
        else:
            couleurs = {c.rgb for c in zs}
            final.extend(zs if len(couleurs) == 1 else [max(zs, key=lambda c: _score(c.libelle, {"nom": c.nom_zone}))])
    return final
