"""Structures de données partagées par toute la chaîne."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import date
from typing import Optional


@dataclass
class Citation:
    fichier: str
    page: int
    phrase: str


@dataclass
class Prescription:
    mesure: str                     # clé du référentiel (zone_refuge, batardeaux…)
    modalite: str                   # obligatoire | recommande | interdit
    cible: str = "tous"             # particuliers | activites | collectivites | tous
    delai_ans: Optional[float] = None
    plafond_part_vv: Optional[float] = None
    citation: Optional[Citation] = None


@dataclass
class Fiche:
    """Une fiche par zone : ce que le règlement impose sur l'existant."""
    id_gaspar: str
    code_zone: str
    prescriptions: list[Prescription] = field(default_factory=list)
    aucune_obligation: bool = False
    citation_aucune: Optional[Citation] = None
    statut: str = "brouillon"       # brouillon | a_relire | validee
    zones_exclues: list[str] = field(default_factory=list)

    @property
    def obligatoires(self) -> list[Prescription]:
        return [p for p in self.prescriptions if p.modalite == "obligatoire"]


@dataclass
class Plan:
    id_gaspar: str
    libelle: str
    type_plan: str                  # PPRN-I, PPRN-Mvt, PPRN-Multi…
    aleas: list[str] = field(default_factory=list)
    statut: str = "inconnu"         # approuve | prescrit | anticipe | revision | abroge
    date_approbation: Optional[date] = None
    revise_par: Optional[str] = None


@dataclass
class ZoneDuBatiment:
    plan: Plan
    code_zone: str
    type_zone: str                  # prescription | interdiction | …
    part_surface: float             # part de l'emprise dans la zone, 0..1
    distance_limite_m: Optional[float]
    origine_geometrie: str          # officielle | numerisee | perimetre
    erreur_calage_m: float = 0.0
    fiche: Optional[Fiche] = None
    rattachement: str = "identifiant"   # identifiant | deduit (zone publiée sous un autre identifiant GASPAR)


@dataclass
class Bien:
    usage: str = "habitation"       # habitation | mixte | professionnel
    salaries: Optional[int] = None
    date_construction: Optional[date] = None
    assure_catnat: Optional[bool] = None
    valeur_venale: Optional[float] = None
    cout_travaux: Optional[float] = None
    id_rnb: Optional[str] = None
    source_emprise: str = "bdtopo"  # bdtopo | ban_point


@dataclass
class Condition:
    nom: str
    statut: str                     # ok | ko | inconnu
    detail: str
    source: str


@dataclass
class Reponse:
    mesure: str                     # ETPPRN | RVPAPI | aucune
    verdict: str                    # probable | non_eligible | a_verifier | orientation_papi
    confiance: str                  # eleve | moyen | a_verifier
    conditions: list[Condition]
    raisons_confiance: list[str] = field(default_factory=list)
    taux: Optional[float] = None
    plafond_eur: Optional[float] = None
    aide_estimee: Optional[float] = None
    reste_a_charge: Optional[float] = None
    plafond_limitant: Optional[str] = None
    extraits: list[Citation] = field(default_factory=list)
    zones: list[dict] = field(default_factory=list)
    contact: Optional[str] = None
    bareme_version: str = ""
    rappel: str = ""

    def to_dict(self) -> dict:
        return asdict(self)
