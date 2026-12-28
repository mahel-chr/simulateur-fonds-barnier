"""Étape 3 : tri des pièces. Couche texte, pages image (OCR), tableaux."""
from __future__ import annotations

from dataclasses import dataclass, field

import pymupdf

SEUIL_CARACTERES = 200   # en dessous, une page est considérée sans couche texte


@dataclass
class Tri:
    pages: int
    pages_texte: int
    pages_image: list[int] = field(default_factory=list)
    pages_tableau: list[int] = field(default_factory=list)
    nature: str = "texte"            # texte | scan | mixte | vide

    @property
    def part_lisible(self) -> float:
        return self.pages_texte / self.pages if self.pages else 0.0


def trier(chemin: str, chercher_tableaux: bool = True) -> Tri:
    doc = pymupdf.open(chemin)
    t = Tri(pages=doc.page_count, pages_texte=0)
    for i, page in enumerate(doc, start=1):
        txt = page.get_text("text")
        if len(txt.strip()) >= SEUIL_CARACTERES:
            t.pages_texte += 1
        elif page.get_images():
            t.pages_image.append(i)
        if chercher_tableaux and len(txt) > 0:
            try:
                if page.find_tables().tables:
                    t.pages_tableau.append(i)
            except Exception:
                pass
    if t.pages == 0:
        t.nature = "vide"
    elif t.part_lisible >= 0.9:
        t.nature = "texte"
    elif t.part_lisible <= 0.1:
        t.nature = "scan"
    else:
        t.nature = "mixte"
    return t


def texte_par_page(chemin: str, ocr: bool = False, langue: str = "fra", dpi: int = 300) -> list[str]:
    """Texte de chaque page ; OCR (Tesseract via PyMuPDF) pour les pages image si demandé."""
    doc = pymupdf.open(chemin)
    out = []
    for page in doc:
        txt = page.get_text("text", sort=True)
        if ocr and len(txt.strip()) < SEUIL_CARACTERES and page.get_images():
            try:
                tp = page.get_textpage_ocr(language=langue, dpi=dpi, full=True)
                txt = page.get_text("text", textpage=tp, sort=True)
            except Exception as e:  # Tesseract absent : la page reste à traiter
                txt = f"[OCR indisponible : {e}]"
        out.append(txt)
    return out
