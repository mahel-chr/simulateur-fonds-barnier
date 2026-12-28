"""Calage des cartes scannées.

Points de calage (6 à 10, toponymes et carrefours appariés à la BD TOPO / BAN),
transformation affine, ou polynomiale d'ordre 2 si la carte est déformée,
erreur mesurée en mètres sur des points de contrôle non utilisés pour le calage.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class Point:
    col: float      # pixel
    lig: float
    x: float        # Lambert-93 (m)
    y: float
    nom: str = ""


def _termes(c: np.ndarray, l: np.ndarray, ordre: int) -> np.ndarray:
    if ordre == 1:
        return np.column_stack([np.ones_like(c), c, l])
    return np.column_stack([np.ones_like(c), c, l, c * c, c * l, l * l])


@dataclass
class Transformation:
    ordre: int
    cx: np.ndarray
    cy: np.ndarray
    rmse_calage_m: float
    rmse_controle_m: float | None
    residus: list[tuple[str, float]]

    def appliquer(self, col, lig):
        col, lig = np.asarray(col, float), np.asarray(lig, float)
        A = _termes(col.ravel(), lig.ravel(), self.ordre)
        return (A @ self.cx).reshape(col.shape), (A @ self.cy).reshape(col.shape)

    def affine_rasterio(self):
        """Transformation affine au format rasterio (ordre 1 uniquement)."""
        from affine import Affine
        if self.ordre != 1:
            raise ValueError("transformation non affine : rééchantillonner d'abord")
        a0, a1, a2 = self.cx
        b0, b1, b2 = self.cy
        return Affine(a1, a2, a0, b1, b2, b0)


def ajuster(points: list[Point], controles: list[Point] | None = None, ordre: int | None = None) -> Transformation:
    """Ajuste par moindres carrés ; choisit l'ordre 2 seulement s'il réduit nettement l'erreur de contrôle."""
    if ordre is None:
        t1 = ajuster(points, controles, 1)
        if len(points) >= 8 and controles:
            t2 = ajuster(points, controles, 2)
            if t2.rmse_controle_m is not None and t2.rmse_controle_m < 0.7 * t1.rmse_controle_m:
                return t2
        return t1
    mini = 3 if ordre == 1 else 6
    if len(points) < mini:
        raise ValueError(f"{mini} points de calage au moins pour l'ordre {ordre}")
    c = np.array([p.col for p in points]); l = np.array([p.lig for p in points])
    X = np.array([p.x for p in points]); Y = np.array([p.y for p in points])
    A = _termes(c, l, ordre)
    cx, *_ = np.linalg.lstsq(A, X, rcond=None)
    cy, *_ = np.linalg.lstsq(A, Y, rcond=None)
    res = np.hypot(A @ cx - X, A @ cy - Y)
    t = Transformation(ordre, cx, cy, float(np.sqrt(np.mean(res ** 2))), None,
                       [(p.nom, float(r)) for p, r in zip(points, res)])
    if controles:
        px, py = t.appliquer([p.col for p in controles], [p.lig for p in controles])
        e = np.hypot(px - np.array([p.x for p in controles]), py - np.array([p.y for p in controles]))
        t.rmse_controle_m = float(np.sqrt(np.mean(e ** 2)))
    return t


def repartition_ok(points: list[Point], largeur: int, hauteur: int) -> bool:
    """Points répartis sur toute la carte : au moins un par quart."""
    quarts = {(p.col > largeur / 2, p.lig > hauteur / 2) for p in points}
    return len(quarts) == 4
