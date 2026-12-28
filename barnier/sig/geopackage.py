"""Livrable SIG : un GeoPackage par plan, Lambert-93 en métropole.

Couches : perimetre, zones_reglementaires (géostandard CNIG PPR),
prescriptions (une ligne par mesure), qualite (une ligne par plan).
"""
from __future__ import annotations

from datetime import date

import geopandas as gpd
import pandas as pd

from ..modeles import Fiche, Plan

CRS_METROPOLE = "EPSG:2154"
CRS_OUTREMER = {"971": "EPSG:5490", "972": "EPSG:5490", "973": "EPSG:2972", "974": "EPSG:2975", "976": "EPSG:4471"}


def crs_pour(dep: str) -> str:
    return CRS_OUTREMER.get(dep, CRS_METROPOLE)


def ecrire(chemin: str, plan: Plan, perimetre, zones: list[dict], fiches: list[Fiche], qualite: dict,
           crs_source: str = "EPSG:4326", dep: str = "") -> str:
    crs = crs_pour(dep)
    gpd.GeoDataFrame([{
        "id_gaspar": plan.id_gaspar, "typeppr": plan.type_plan, "nom": plan.libelle,
        "datappro": plan.date_approbation.isoformat() if plan.date_approbation else None,
    }], geometry=[perimetre], crs=crs_source).to_crs(crs).to_file(chemin, layer="perimetre", driver="GPKG")

    gpd.GeoDataFrame([{
        "id_gaspar": plan.id_gaspar, "codezone": z["code_zone"], "typereg": z.get("typereg"),
        "nom": z.get("nom"), "origine_geom": z.get("origine", "officielle"), "source": z.get("source"),
    } for z in zones], geometry=[z["geom"] for z in zones], crs=crs_source).to_crs(crs) \
        .to_file(chemin, layer="zones_reglementaires", driver="GPKG")

    lignes = []
    for f in fiches:
        if f.aucune_obligation:
            lignes.append({"id_gaspar": f.id_gaspar, "codezone": f.code_zone, "mesure": "aucune_obligation",
                           "modalite": None, "cible": None, "delai_ans": None,
                           "page": f.citation_aucune.page if f.citation_aucune else None,
                           "citation": f.citation_aucune.phrase if f.citation_aucune else None, "statut": f.statut})
        for p in f.prescriptions:
            lignes.append({"id_gaspar": f.id_gaspar, "codezone": f.code_zone, "mesure": p.mesure,
                           "modalite": p.modalite, "cible": p.cible, "delai_ans": p.delai_ans,
                           "page": p.citation.page if p.citation else None,
                           "citation": p.citation.phrase if p.citation else None, "statut": f.statut})
    gpd.GeoDataFrame(pd.DataFrame(lignes), geometry=gpd.GeoSeries([None] * len(lignes)), crs=crs) \
        .to_file(chemin, layer="prescriptions", driver="GPKG")

    q = {"id_gaspar": plan.id_gaspar, "date": date.today().isoformat(), **qualite}
    gpd.GeoDataFrame([q], geometry=[None], crs=crs).to_file(chemin, layer="qualite", driver="GPKG")
    return chemin
