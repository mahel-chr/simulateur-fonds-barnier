"""Chaîne complète pour une adresse : adresse -> bâtiment -> plans -> zones -> fiches -> règles."""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path
from typing import Optional

import geopandas as gpd
from shapely.geometry import Point, box

from . import croisement, fiches, moisson
from .config import referentiel
from .modeles import Bien, ZoneDuBatiment
from .regles import evaluer
from .sources import api

ZONAGES_FRANCE = Path(os.environ.get("BARNIER_ZONAGES_FRANCE", Path.home() / "barnier_data" / "zonages_france.gpkg"))
FAMILLES = {"PPRN-I": "inond", "PPRN-L": "littoral", "PPRN-Mvt": "mvt", "PPRN-IF": "feu", "PPRN-Av": "avalanche",
            "PPRN-S": "seisme", "PPRN-RGA": "argile", "PPRN-Multi": "multi"}
MOTS_FAMILLE = {"inond": r"ppri|inond|crue", "littoral": r"pprl|littoral|submersion|marin", "mvt": r"pprmt|mvt|mouvement|glissement|eboul",
                "feu": r"pprif|incendie|feu|forest", "avalanche": r"avalanche", "seisme": r"seisme|sism",
                "argile": r"argile|rga|retrait"}
ZONAGES_NUMERISES = Path(os.environ.get("BARNIER_ZONAGES", Path(__file__).resolve().parent.parent / "zonages"))


def _type_zone(typereg: Optional[str], code) -> str:
    ref = referentiel()
    code = str(code or "")
    if typereg and typereg in ref["types_zone"]:
        return ref["types_zone"][typereg]
    for couleur, t in ref["couleurs_zone"].items():
        if couleur in code.lower():
            return t
    return "inconnu"


def _zonage_numerise(id_gaspar: str) -> tuple[list[dict], float]:
    p = ZONAGES_NUMERISES / f"{id_gaspar}.gpkg"
    if not p.exists():
        return [], 0.0
    z = gpd.read_file(p, layer="zones_reglementaires").to_crs("EPSG:4326")
    q = gpd.read_file(p, layer="qualite")
    err = float(q["erreur_calage_m"].iloc[0]) if "erreur_calage_m" in q else 0.0
    return [{"code_zone": r.codezone, "typereg": r.typereg, "geom": r.geometry} for r in z.itertuples()], err


def eligibilite(adresse: str, usage: str = "habitation", salaries: Optional[int] = None,
                date_construction: Optional[date] = None, assure_catnat: Optional[bool] = None,
                valeur_venale: Optional[float] = None, cout_travaux: Optional[float] = None) -> dict:
    geo = api.geocoder(adresse)
    if not geo:
        return {"erreur": "Adresse introuvable"}
    lon, lat, insee = geo["lon"], geo["lat"], geo["code_insee"]

    # Bâtiment : emprise BD TOPO, sinon point adresse
    bat = croisement.choisir_batiment(lon, lat, api.batiments_autour(lon, lat))
    if bat:
        emprise, source_emprise = bat["geom_l93"], "bdtopo"
    else:
        emprise, source_emprise = croisement.en_l93(Point(lon, lat)).buffer(3), "ban_point"

    bien = Bien(usage=usage, salaries=salaries, date_construction=date_construction, assure_catnat=assure_catnat,
                valeur_venale=valeur_venale, cout_travaux=cout_travaux,
                id_rnb=bat.get("rnb") if bat else None, source_emprise=source_emprise)

    # Plans de la commune (GASPAR) et servitudes au point (GPU)
    bruts = api.plans_commune(insee)
    plans = [api.plan_pour_commune(p["idGaspar"], insee) for p in bruts]
    sup_publiee = {p["idGaspar"]: bool(p.get("supExists")) for p in bruts}
    sup = {s["id_gaspar"]: s for s in api.servitudes_au_point(lon, lat) if s.get("id_gaspar")}
    desaccord = bool(set(sup) - {p.id_gaspar for p in plans})

    moissonnees, ambigu = _rattacher(moisson.zones_autour(ZONAGES_FRANCE, emprise), plans, set(sup))
    desaccord = desaccord or ambigu

    zones: list[ZoneDuBatiment] = []
    for plan in plans:
        brut, origine, err = api.zonage_officiel(plan.id_gaspar), "officielle", 0.0
        if not brut and moissonnees.get(plan.id_gaspar):
            brut = moissonnees[plan.id_gaspar]          # zonage publié par la DDT (open data)
        if not brut:
            brut, err = _zonage_numerise(plan.id_gaspar)
            origine = "numerisee"
        if brut:
            for z in croisement.zones_du_batiment(emprise, brut):
                code = z["code_zone"]
                zones.append(ZoneDuBatiment(plan=plan, code_zone=code, type_zone=_type_zone(z.get("typereg"), code),
                                            part_surface=z["part_surface"], distance_limite_m=z["distance_limite_m"],
                                            origine_geometrie=origine, erreur_calage_m=err,
                                            fiche=fiches.charger(plan.id_gaspar, code),
                                            rattachement=z.get("rattachement", "identifiant")))
        elif plan.id_gaspar in sup:
            # Le bâtiment est dans le périmètre du plan, mais la zone n'est pas encore connue
            zones.append(ZoneDuBatiment(plan=plan, code_zone="(zone inconnue)", type_zone="inconnu", part_surface=1.0,
                                        distance_limite_m=None, origine_geometrie="perimetre"))
        elif plan.statut == "approuve" and not sup_publiee.get(plan.id_gaspar):
            # Plan approuvé sans aucune géométrie publiée : impossible de dire si le bâtiment est couvert
            zones.append(ZoneDuBatiment(plan=plan, code_zone="(périmètre non publié)", type_zone="inconnu",
                                        part_surface=1.0, distance_limite_m=None, origine_geometrie="commune"))

    carte = _carte(emprise, plans, [z for zs in moissonnees.values() for z in zs])
    rep = evaluer(bien, zones, api.papis_commune(insee), desaccord_sources=desaccord,
                  contact_ddt=f"DDT(M) du département {insee[:2]}")
    out = rep.to_dict()
    out["adresse"] = geo
    out["batiment"] = {"source": source_emprise, "rnb": bien.id_rnb, "cleabs": bat.get("cleabs") if bat else None,
                       "usage_bdtopo": bat.get("usage") if bat else None}
    out["plans_commune"] = [{"id_gaspar": p.id_gaspar, "libelle": p.libelle, "statut": p.statut,
                             "date_approbation": p.date_approbation.isoformat() if p.date_approbation else None}
                            for p in plans]
    out["pieces"] = {gid: s["fichier"] for gid, s in sup.items()}
    out["carte"] = carte
    return out


def _famille_zone(z: dict) -> str | None:
    import re
    texte = " ".join(str(z.get(k) or "") for k in ("jeu", "nom_doc", "id_gaspar", "source")).lower()
    for fam, rx in MOTS_FAMILLE.items():
        if re.search(rx, texte):
            return fam
    return None


def _rattacher(zs: list[dict], plans, sup_au_point: set[str]) -> tuple[dict[str, list[dict]], bool]:
    """Rattache chaque zone moissonnée à un plan GASPAR de la commune.

    1. identifiant GASPAR de la couche, s'il existe dans GASPAR ;
    2. sinon plan dont la servitude PM1 couvre le point, de la même famille de risque ;
    3. sinon plan de la commune de la même famille. Plusieurs candidats : rattachement marqué ambigu.
    """
    par_id = {p.id_gaspar: p for p in plans}
    out: dict[str, list[dict]] = {}
    ambigu = False
    for z in zs:
        if z.get("id_gaspar") in par_id:
            out.setdefault(z["id_gaspar"], []).append(z)
            continue
        fam = _famille_zone(z)
        def compatibles(ps):
            return [p for p in ps if fam is None or FAMILLES.get(p.type_plan) in (fam, "multi")]
        cand = compatibles([par_id[i] for i in sup_au_point if i in par_id]) or \
            compatibles([p for p in plans if p.statut == "approuve"])
        if not cand:
            continue
        if len(cand) > 1:
            ambigu = True
            cand.sort(key=lambda p: p.date_approbation or date.min, reverse=True)   # le plus récent d'abord
        out.setdefault(cand[0].id_gaspar, []).append({**z, "rattachement": "deduit"})
    return out, ambigu


def _carte(emprise, plans, moissonnees=(), rayon_m: float = 110.0) -> dict:
    """Extrait cartographique autour du bâtiment, en mètres relatifs (pour l'affichage)."""
    c = emprise.centroid
    cadre = box(c.x - rayon_m, c.y - rayon_m, c.x + rayon_m, c.y + rayon_m)

    def rel(g):
        return [[[round(x - c.x + rayon_m, 1), round(rayon_m - (y - c.y), 1)] for x, y, *_ in poly.exterior.coords]
                for poly in getattr(g, "geoms", [g]) if poly.geom_type == "Polygon" and not poly.is_empty]

    zs = []
    sources = [z for plan in plans for z in api.zonage_officiel(plan.id_gaspar)] + list(moissonnees)
    for z in sources:
        if True:
            g = (z["geom_l93"] if z.get("geom_l93") is not None else croisement.en_l93(z["geom"])).intersection(cadre)
            if not g.is_empty:
                zs.append({"code_zone": z["code_zone"], "type": _type_zone(z.get("typereg"), z["code_zone"]),
                           "anneaux": rel(g.simplify(0.5))})
    return {"taille_m": 2 * rayon_m, "batiment": rel(emprise), "zones": zs}
