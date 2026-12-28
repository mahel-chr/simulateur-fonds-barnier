"""Étape 4 : lecture des règlements, zone par zone.

- Découpage par titres ; seuls les chapitres sur l'existant sont lus.
- Lecture automatisée : règles et référentiel (déterministe, sans service externe).
- Contrôle par mots-clés.
- Contrôles : citation mot pour mot à la page, valeurs du référentiel, délai <= 5 ans, plafond <= 10 %.
- Une fiche issue de la lecture automatisée part toujours en relecture ; seule la validation
  par un instructeur, le PDF ouvert à la page citée, la rend sûre.
Une valeur sans citation est rejetée.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

from .config import bareme, referentiel
from .modeles import Citation, Fiche, Prescription

PUCES = r"[⚫•▪◦●■□\-–]"
NOMBRES = {"un": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "dix": 10}


# ---------- Normalisation ----------
def norm(s: str) -> str:
    s = s.replace("’", "'").replace("‘", "'").replace("œ", "oe").replace(" ", " ")
    s = re.sub(r"(?<=\w)-\s+", "", s)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).strip().lower()


def contient(texte_norm: str, termes: list[str]) -> bool:
    return any(norm(t) in texte_norm for t in termes)


# ---------- Découpage ----------
@dataclass
class Section:
    numero: str
    titre: str
    niveau: int
    lignes: list[tuple[int, str]] = field(default_factory=list)   # (page, texte)
    parents: list[str] = field(default_factory=list)

    @property
    def chemin(self) -> str:
        return " > ".join(self.parents + [self.titre])

    @property
    def page(self) -> int:
        return self.lignes[0][0] if self.lignes else 0


RX_ANNEXE = re.compile(r"^\s*(LEXIQUE|GLOSSAIRE|ANNEXES?|DEFINITIONS|DÉFINITIONS)\b(.*)$")
RX_TITRE = re.compile(r"^\s*((?:\d+\.)+\d*|\d+(?:-[\dA-Z]+)*-|[IVX]+\.?|ARTICLE\s+\d+|TITRE\s+[IVX\d]+|CHAPITRE\s+[IVX\d]+)\s*[.:\-–)]?\s+(.{3,})$")
# titres en casse mixte : « Article 1.4.2 - Mesures incombant aux particuliers… », « Titre III : Mesures sur l'existant »
RX_TITRE_MIXTE = re.compile(r"^\s*((?:Article|ARTICLE|Titre|TITRE|Chapitre|CHAPITRE)\s+[\dIVX]+(?:[.\-]\d+)*)\s*[.:\-–]*\s*(.{3,110})$")


def _est_titre(ligne: str) -> Optional[tuple[str, str]]:
    a = RX_ANNEXE.match(ligne)
    if a and len(ligne.strip()) < 60:
        return "ANNEXE", ligne.strip()
    mm = RX_TITRE_MIXTE.match(ligne)
    if mm and not mm.group(2).rstrip().endswith((",", ";")):
        titre = mm.group(2).strip()
        if not re.search(r"_{4,}|\.{5,}\s*\d+\s*$", titre):
            return mm.group(1).strip(" ."), re.sub(r"\s+", " ", titre)
    m = RX_TITRE.match(ligne)
    if not m:
        return None
    titre = m.group(2).strip()
    if re.search(r"_{4,}|\.{5,}\s*\d+\s*$", titre):      # ligne de sommaire
        return None
    lettres = [c for c in titre if c.isalpha()]
    if len(lettres) < 3:
        return None
    if sum(c.isupper() for c in lettres) / len(lettres) < 0.8:
        # titre numéroté en casse mixte : seulement s'il annonce des mesures sur l'existant
        if len(titre) > 100 or titre.rstrip().endswith((",", ";")) or \
                not re.search(r"(?i)existant|obligat|imposée?s? |mesures? (de|sur|appl|obl|impos)", titre):
            return None
    return m.group(1).strip(" ."), re.sub(r"\s+", " ", titre)


def _entetes(pages: list[str]) -> set[str]:
    """Lignes répétées sur plus d'un tiers des pages : en-têtes et pieds de page."""
    c = Counter()
    for p in pages:
        c.update({re.sub(r"\d+\s*$", "", l.strip()) for l in p.splitlines() if l.strip()})
    seuil = max(3, len(pages) // 3)
    return {l for l, n in c.items() if n >= seuil}


def decouper(pages: list[str]) -> list[Section]:
    rep = _entetes(pages)
    sections: list[Section] = [Section("0", "PRÉAMBULE", 0)]
    pile: list[Section] = []
    attente_suite = False
    for num_page, texte in enumerate(pages, start=1):
        if len(re.findall(r"(_{4,}|\.{5,})\s*\d+\s*$", texte, re.M)) >= 5:
            continue                                   # page de sommaire
        for brute in texte.splitlines():
            l = brute.rstrip()
            if not l.strip() or re.sub(r"\d+\s*$", "", l.strip()) in rep:
                continue
            t = _est_titre(l)
            if t:
                num, titre = t
                niveau = 0 if num == "ANNEXE" else (num.count(".") + 1 if num[0].isdigit() else 1)
                while pile and pile[-1].niveau >= niveau:
                    pile.pop()
                s = Section(num, titre, niveau, parents=[p.titre for p in pile])
                sections.append(s)
                pile.append(s)
                attente_suite = True
                continue
            s = sections[-1]
            brut = l.strip()
            lettres = [c for c in brut if c.isalpha()]
            if attente_suite and lettres and all(c.isupper() for c in lettres) and len(brut) < 90:
                s.titre = f"{s.titre} {re.sub(r'\s+', ' ', brut)}"
                continue
            attente_suite = False
            s.lignes.append((num_page, brut))
    return sections


def sections_existant(sections: list[Section]) -> list[Section]:
    ref = referentiel()
    out = []
    for s in sections:
        chemin = norm(s.chemin)
        if contient(chemin, ref["chapitres_lus"]) and not contient(norm(s.titre), ref["titres_exclus"]) \
                and not contient(chemin, ref["titres_exclus"]):
            out.append(s)
    return out


# ---------- Lecture automatisée : règles ----------
def _items(s: Section) -> list[tuple[int, str]]:
    """Regroupe les lignes en paragraphes et en puces."""
    items, cur, page = [], [], None
    for p, l in s.lignes:
        debut_puce = re.match(rf"^{PUCES}\s+", l)
        if debut_puce or (cur and cur[-1].endswith((".", ":", ";")) and l[:1].isupper()):
            if cur:
                items.append((page, " ".join(cur)))
            cur, page = [re.sub(rf"^{PUCES}\s+", "", l)], p
        else:
            if not cur:
                page = p
            cur.append(l)
    if cur:
        items.append((page, " ".join(cur)))
    return items


def _modalite_explicite(t: str, faible: bool = False) -> Optional[str]:
    ref = referentiel()["modalites"]
    for mod in ("interdit", "recommande", "obligatoire"):
        if contient(t, ref[mod]):
            return mod
    if faible and contient(t, ref["obligatoire_faible"]):
        return "obligatoire"
    return None


def _cible(chemin_norm: str) -> str:
    for cible, termes in referentiel()["cibles"].items():
        if contient(chemin_norm, termes):
            return cible
    return "tous"


def _delai(t: str) -> Optional[float]:
    m = re.search(r"delai (?:maximal )?de (\d+|un|deux|trois|quatre|cinq|six|dix) ans", t)
    if not m:
        return None
    v = m.group(1)
    return float(NOMBRES.get(v, v))


def _mesures(t: str) -> list[str]:
    return [k for k, termes in referentiel()["mesures"].items() if contient(t, termes)]


def _phrase_citee(texte: str, limite: int = 420) -> str:
    texte = re.sub(r"\s+", " ", texte).strip()
    if len(texte) <= limite:
        return texte
    coupe = texte[:limite]
    return coupe[: coupe.rfind(" ")]


def lire_regles(sections: list[Section], fichier: str) -> dict:
    """Retourne {prescriptions, exclusions:[(phrase, page)], plafond_part_vv, delai_ans}."""
    prescriptions: list[Prescription] = []
    exclusions: list[tuple[str, int]] = []
    delai_global, plafond = None, None
    for s in sections:
        chemin = norm(s.chemin)
        mod_titre = _modalite_explicite(chemin)
        cible = _cible(chemin)
        mod_courante = mod_titre
        for page, it in _items(s):
            n = norm(it)
            d = _delai(n)
            if d and ("obligatoire" in chemin or "mesures" in n or "mise en oeuvre" in n):
                delai_global = d
            if re.search(r"10 ?%", n) and "valeur venale" in n:
                plafond = 0.10
            if "exception" in n:
                exclusions.append((_phrase_citee(it), page))
            mod = _modalite_explicite(n, faible=mod_titre is None)
            if mod and n.rstrip().endswith(":"):
                mod_courante = mod           # « Il est imposé, par ordre de priorité : »
                continue
            mod = mod or mod_courante
            if not mod:
                continue
            for m in _mesures(n):
                prescriptions.append(Prescription(mesure=m, modalite=mod, cible=cible,
                                                  citation=Citation(fichier, page, _phrase_citee(it))))
    for p in prescriptions:
        if p.modalite == "obligatoire":
            p.delai_ans = delai_global
            p.plafond_part_vv = plafond
    return {"prescriptions": _dedoublonner(prescriptions), "exclusions": exclusions,
            "delai_ans": delai_global, "plafond_part_vv": plafond}


def _dedoublonner(ps: list[Prescription]) -> list[Prescription]:
    vus, out = set(), []
    for p in ps:
        k = (p.mesure, p.modalite, p.cible)
        if k not in vus:
            vus.add(k)
            out.append(p)
    return out


# ---------- Contrôles ----------
def controler(prescriptions: list[Prescription], pages: list[str]) -> list[str]:
    ref, bm = referentiel(), bareme()
    pages_n = [norm(p) for p in pages]
    erreurs = []
    for p in prescriptions:
        tag = f"{p.mesure}/{p.modalite}"
        if p.mesure not in ref["mesures"]:
            erreurs.append(f"{tag} : mesure hors référentiel")
        if p.modalite not in ("obligatoire", "recommande", "interdit"):
            erreurs.append(f"{tag} : modalité hors référentiel")
        if p.citation is None:
            erreurs.append(f"{tag} : valeur sans citation, rejetée")
        elif not (1 <= p.citation.page <= len(pages)) or norm(p.citation.phrase) not in pages_n[p.citation.page - 1]:
            erreurs.append(f"{tag} : citation introuvable mot pour mot à la page {p.citation.page}")
        if p.delai_ans and p.delai_ans > bm["delai_max_ans"]:
            erreurs.append(f"{tag} : délai {p.delai_ans} ans > 5 ans (L.562-1 III)")
        if p.plafond_part_vv and p.plafond_part_vv > bm["travaux_imposes_max_part_vv"]:
            erreurs.append(f"{tag} : plafond > 10 % de la valeur vénale (R.562-5)")
    return erreurs


def controle_mots_cles(sections: list[Section]) -> set[str]:
    """Mesures dont un terme apparaît dans un passage à modalité obligatoire."""
    ref = referentiel()
    trouve = set()
    for s in sections:
        bloc = norm(s.chemin + " " + " ".join(l for _, l in s.lignes))
        if contient(bloc, ref["modalites"]["obligatoire"]) and not contient(norm(s.titre), ref["modalites"]["recommande"]):
            trouve |= set(_mesures(bloc))
    return trouve


def comparer(a: list[Prescription], b: list[Prescription]) -> list[str]:
    ka = {(p.mesure, p.modalite, p.cible) for p in a}
    kb = {(p.mesure, p.modalite, p.cible) for p in b}
    return [f"première lecture seule : {k}" for k in sorted(ka - kb)] + [f"seconde lecture seule : {k}" for k in sorted(kb - ka)]


# ---------- Fiches par zone ----------
def fiches(id_gaspar: str, zones: list[str], pages: list[str], fichier: str) -> tuple[list[Fiche], dict]:
    secs = sections_existant(decouper(pages))
    a = lire_regles(secs, fichier)
    exclues_a = sorted({z for z in zones for phrase, _ in a["exclusions"]
                        if re.search(rf"(?<![\w]){re.escape(norm(z))}(?![\w])", norm(phrase))})
    rapport = {"sections_lues": [f"{s.numero} {s.titre} (p. {s.page})" for s in secs],
               "controles": controler(a["prescriptions"], pages), "ecarts": []}
    obl_a = {p.mesure for p in a["prescriptions"] if p.modalite == "obligatoire"}
    mc = controle_mots_cles(secs)
    if mc - obl_a:
        rapport["ecarts"].append(f"mots-clés d'obligation non retenus par la lecture : {sorted(mc - obl_a)}")
    statut = "a_relire"
    cit_excl = None
    if a["exclusions"]:
        ph, pg = a["exclusions"][0]
        cit_excl = Citation(fichier, pg, ph)
    out = []
    for z in zones:
        if z in exclues_a:
            out.append(Fiche(id_gaspar, z, aucune_obligation=True, citation_aucune=cit_excl,
                             statut=statut, zones_exclues=exclues_a))
        else:
            aucune = not any(p.modalite == "obligatoire" for p in a["prescriptions"])
            out.append(Fiche(id_gaspar, z, prescriptions=list(a["prescriptions"]), aucune_obligation=aucune,
                             statut=statut, zones_exclues=exclues_a))
    return out, rapport
