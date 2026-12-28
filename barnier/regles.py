"""Étape 8 : règles d'éligibilité ETPPRN puis RVPAPI, avec niveau de confiance.

Les cinq conditions de la note technique :
  1 Plan (PPRN approuvé, tout risque sauf RGA)        source GASPAR
  2 Zone (le règlement de la zone impose sur l'existant) source zonage + fiche
  3 Mesure (obligatoire, délai de 5 ans au plus)       source fiche
  4 Bien (habitation, mixte ou < 20 salariés ; existant à l'approbation) BD TOPO / déclaratif
  5 Assurance (garantie CatNat)                        déclaratif
"""
from __future__ import annotations

from typing import Optional

from .config import bareme
from .modeles import Bien, Condition, Reponse, ZoneDuBatiment

ORDRE_CONFIANCE = ["a_verifier", "moyen", "eleve"]
FICHES_SURES = ("validee", "concordante")   # seules ces fiches peuvent conclure à l'absence d'obligation
CIBLES = {"habitation": {"particuliers", "tous"},
          "mixte": {"particuliers", "activites", "tous"},
          "professionnel": {"activites", "tous"}}


def _abaisser(niveau: str) -> str:
    i = ORDRE_CONFIANCE.index(niveau)
    return ORDRE_CONFIANCE[max(0, i - 1)]


def montant(mesure: str, bien: Bien) -> dict:
    """Aide = min(taux x coût, plafond en euros, part de la valeur vénale)."""
    b = bareme()["mesures"][mesure][bien.usage]
    out = {"taux": b["taux"], "plafond_eur": None, "aide_estimee": None,
           "reste_a_charge": None, "plafond_limitant": None}
    plafonds = []
    if b.get("plafond_eur"):
        plafonds.append((b["plafond_eur"], f"{b['plafond_eur']:,.0f} € par bien".replace(",", " ")))
    if b.get("plafond_part_vv") and bien.valeur_venale:
        v = b["plafond_part_vv"] * bien.valeur_venale
        plafonds.append((v, f"{b['plafond_part_vv']:.0%} de la valeur vénale"))
    if plafonds:
        out["plafond_eur"] = min(p[0] for p in plafonds)
    if bien.cout_travaux:
        brut = b["taux"] * bien.cout_travaux
        aide, limite = brut, None
        for v, nom in plafonds:
            if v < aide:
                aide, limite = v, nom
        out.update(aide_estimee=round(aide, 2), reste_a_charge=round(bien.cout_travaux - aide, 2),
                   plafond_limitant=limite)
    return out


def _conditions_etpprn(z: ZoneDuBatiment, bien: Bien) -> list[Condition]:
    bm = bareme()
    p = z.plan
    cs: list[Condition] = []

    # 1. Plan
    exclus = [a for a in p.aleas if any(m in a.lower() for m in ("argile", "retrait", "tassement"))]
    if p.type_plan == "PPRN-RGA":
        exclus = list(p.aleas) or ["retrait-gonflement des argiles"]
    if p.statut == "inconnu":
        cs.append(Condition("plan", "inconnu", f"{p.libelle} : statut introuvable pour cette commune (commune fusionnée ?)", "GASPAR"))
    elif p.statut != "approuve":
        cs.append(Condition("plan", "ko", f"{p.libelle} : statut « {p.statut} », un plan approuvé est requis", "GASPAR"))
    elif exclus and len(exclus) >= len(p.aleas):
        cs.append(Condition("plan", "ko", "Le retrait-gonflement des argiles n'ouvre pas l'ETPPRN", "GASPAR"))
    else:
        d = p.date_approbation.strftime("%d/%m/%Y") if p.date_approbation else "date inconnue"
        cs.append(Condition("plan", "ok", f"{p.libelle}, approuvé le {d}", "GASPAR"))

    # 2. Zone
    f = z.fiche
    if f is None:
        cs.append(Condition("zone", "inconnu", f"Zone {z.code_zone} : règlement pas encore lu", "zonage"))
    elif (z.code_zone in f.zones_exclues or f.aucune_obligation) and f.statut not in FICHES_SURES:
        # Une lecture automatique qui ne trouve rien ne prouve pas l'absence d'obligation
        cs.append(Condition("zone", "inconnu", f"Zone {z.code_zone} : aucune mesure obligatoire repérée par la lecture automatique, à confirmer", "zonage, fiche"))
    elif z.code_zone in f.zones_exclues or f.aucune_obligation:
        cs.append(Condition("zone", "ko", f"Zone {z.code_zone} : aucune mesure imposée sur l'existant", "zonage, fiche"))
    elif f.statut not in FICHES_SURES:
        cs.append(Condition("zone", "inconnu", f"Zone {z.code_zone} ({z.type_zone}) : la lecture automatisée du règlement repère des mesures imposées sur l'existant, à confirmer", "zonage, fiche"))
    else:
        cs.append(Condition("zone", "ok", f"Zone {z.code_zone} ({z.type_zone}) : le règlement impose des mesures sur l'existant", "zonage, fiche"))

    # 3. Mesure obligatoire, applicable à ce bien, délai <= 5 ans
    if f is None:
        cs.append(Condition("mesure", "inconnu", "Fiche absente", "fiche"))
    else:
        cibles = CIBLES[bien.usage]
        obl = [m for m in f.obligatoires if m.cible in cibles]
        trop_long = [m for m in obl if m.delai_ans and m.delai_ans > bm["delai_max_ans"]]
        if not obl and f.statut not in FICHES_SURES:
            cs.append(Condition("mesure", "inconnu", "Aucune mesure obligatoire repérée pour ce type de bien par la lecture automatique, à confirmer", "fiche"))
        elif not obl:
            cs.append(Condition("mesure", "ko", "Aucune mesure obligatoire pour ce type de bien (les mesures recommandées n'ouvrent pas l'ETPPRN)", "fiche"))
        elif trop_long:
            cs.append(Condition("mesure", "inconnu", "Délai supérieur à 5 ans : fiche à relire", "fiche"))
        else:
            noms = ", ".join(sorted({m.mesure.replace("_", " ") for m in obl}))
            delai = min((m.delai_ans for m in obl if m.delai_ans), default=None)
            txt = f"Obligatoire : {noms}" + (f" ; délai {delai:g} ans" if delai else "")
            if f.statut in FICHES_SURES:
                cs.append(Condition("mesure", "ok", txt, "fiche"))
            else:
                cs.append(Condition("mesure", "inconnu", txt + " (lecture automatisée, à confirmer)", "fiche"))

    # 4. Bien
    if bien.usage == "professionnel" and bien.salaries is None:
        cs.append(Condition("bien", "inconnu", "Nombre de salariés à préciser (moins de 20 requis)", "déclaratif"))
    elif bien.usage == "professionnel" and bien.salaries >= bm["seuil_salaries"]:
        cs.append(Condition("bien", "ko", f"{bien.salaries} salariés : 20 ou plus, non éligible", "déclaratif"))
    elif bien.date_construction and p.date_approbation and bien.date_construction >= p.date_approbation:
        cs.append(Condition("bien", "ko", "Construit après l'approbation du plan", "BD TOPO, déclaratif"))
    elif bien.date_construction is None or p.date_approbation is None:
        cs.append(Condition("bien", "inconnu", f"Usage {bien.usage} ; antériorité au plan à confirmer", "BD TOPO, déclaratif"))
    else:
        cs.append(Condition("bien", "ok", f"Usage {bien.usage}, existant à l'approbation", "BD TOPO, déclaratif"))

    # 5. Assurance
    if bien.assure_catnat is None:
        cs.append(Condition("assurance", "inconnu", "Contrat incluant la garantie catastrophes naturelles à confirmer", "déclaratif"))
    elif bien.assure_catnat:
        cs.append(Condition("assurance", "ok", "Contrat avec garantie CatNat", "déclaratif"))
    else:
        cs.append(Condition("assurance", "ko", "Sans garantie CatNat, pas d'aide", "déclaratif"))
    return cs


def _confiance(z: ZoneDuBatiment, bien: Bien, desaccord: bool, limite_critique: bool = False) -> tuple[str, list[str]]:
    raisons = []
    if z.origine_geometrie == "perimetre":
        raisons.append("seul le périmètre du plan est connu, pas la zone")
    if z.origine_geometrie == "commune":
        raisons.append("plan approuvé sur la commune sans carte publiée : couverture du bâtiment inconnue")
    if z.fiche is None:
        raisons.append("règlement de la zone pas encore lu")
    if desaccord:
        raisons.append("les sources publiques ne concordent pas")
    if z.rattachement == "deduit":
        raisons.append("zonage publié sous un autre identifiant GASPAR (plan peut-être révisé depuis) : rattaché par la servitude et le type de risque")
    if raisons:
        niveau = "a_verifier"
    elif z.origine_geometrie == "officielle" and z.fiche.statut == "validee":
        niveau = "eleve"
    elif z.fiche.statut in ("validee", "concordante"):
        niveau = "moyen"
        raisons.append("zonage numérisé" if z.origine_geometrie == "numerisee" else "fiche lue deux fois sans écart, pas encore validée")
    else:
        niveau = "a_verifier"
        raisons.append("fiche du règlement en attente de relecture")
    if limite_critique:
        niveau = "a_verifier"
        raisons.append("bâtiment à cheval : une partie seulement est dans une zone soumise à obligations")
    if bien.source_emprise == "ban_point":
        niveau = _abaisser(niveau)
        raisons.append("emprise du bâtiment inconnue : point adresse")
    return niveau, raisons


def _verdict(cs: list[Condition]) -> str:
    st = [c.statut for c in cs]
    if "ko" in st:
        return "non_eligible"
    if "inconnu" in st:
        return "a_verifier"
    return "probable"


def evaluer(bien: Bien, zones: list[ZoneDuBatiment], papis: Optional[list[dict]] = None,
            desaccord_sources: bool = False, contact_ddt: Optional[str] = None) -> Reponse:
    bm = bareme()
    papis = papis or []
    if bien.usage not in CIBLES:
        raise ValueError(f"usage inconnu : {bien.usage}")

    candidats = []
    for z in zones:
        cs = _conditions_etpprn(z, bien)
        candidats.append((z, cs, _verdict(cs)))
    rang = {"probable": 0, "a_verifier": 1, "non_eligible": 2}
    candidats.sort(key=lambda t: (rang[t[2]], -t[0].part_surface))

    zones_out = [{"id_gaspar": z.plan.id_gaspar, "plan": z.plan.libelle, "zone": z.code_zone,
                  "type": z.type_zone, "part_surface": round(z.part_surface, 3),
                  "distance_limite_m": z.distance_limite_m, "origine": z.origine_geometrie}
                 for z in zones]
    commun = dict(bareme_version=bm["version"], rappel=bm["rappel"], zones=zones_out, contact=contact_ddt)

    if candidats and candidats[0][2] != "non_eligible":
        z, cs, verdict = candidats[0]
        # Bâtiment à cheval : une partie de l'emprise est hors des zones qui donnent ce verdict
        couverture = max(zz.part_surface for zz, _, v in candidats if v == verdict)
        limite_critique = couverture < 0.999
        memes = sorted({zz.code_zone for zz, _, v in candidats if v == verdict})
        if len(memes) > 1:
            cs = [Condition(c.nom, c.statut, f"Zones {', '.join(memes)} : le règlement impose des mesures sur l'existant", c.source)
                  if c.nom == "zone" and c.statut == "ok" else c for c in cs]
        cibles = CIBLES[bien.usage]
        extraits = [p.citation for p in (z.fiche.obligatoires if z.fiche else []) if p.citation and p.cible in cibles]
        if z.fiche and z.fiche.citation_aucune:
            extraits.append(z.fiche.citation_aucune)
        niveau, raisons = _confiance(z, bien, desaccord_sources, limite_critique)
        r = Reponse("ETPPRN", verdict, niveau, cs, raisons_confiance=raisons, extraits=extraits, **commun)
        if verdict == "a_verifier":
            r.confiance = "a_verifier" if z.fiche is None else r.confiance
        for k, v in montant("ETPPRN", bien).items():
            setattr(r, k, v)
        return r

    # Pas d'ETPPRN : orientation RVPAPI si un PAPI inondation couvre la commune
    cs = candidats[0][1] if candidats else [Condition("plan", "ko", "Aucun PPRN ne couvre le bâtiment", "GASPAR, zonage")]
    papi_inond = [p for p in papis if "inondation" in " ".join(p.get("risques", [])).lower()]
    if papi_inond:
        p = papi_inond[0]
        cs = cs + [Condition("papi", "ok", f"{p['libelle']} : diagnostic de vulnérabilité auprès du porteur du PAPI, travaux issus du diagnostic (inondation uniquement)", "GASPAR")]
        niveau, raisons = _confiance(candidats[0][0], bien, desaccord_sources) if candidats else ("moyen", [])
        r = Reponse("RVPAPI", "orientation_papi", niveau, cs, raisons_confiance=raisons, **commun)
        for k, v in montant("RVPAPI", bien).items():
            setattr(r, k, v)
        return r
    if candidats:
        niveau, raisons = _confiance(candidats[0][0], bien, desaccord_sources)
    else:
        niveau, raisons = "moyen", ["bâtiment hors des zones et périmètres publiés des plans de la commune"]
    return Reponse("aucune", "non_eligible", niveau, cs, raisons_confiance=raisons, **commun)
