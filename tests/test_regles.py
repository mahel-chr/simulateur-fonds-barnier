from datetime import date

from barnier.modeles import Bien, Citation, Fiche, Plan, Prescription, ZoneDuBatiment
from barnier.regles import evaluer, montant

PLAN = Plan("53DREAL20200001", "PPRI test", "PPRN-I", ["Inondation"], "approuve", date(2023, 9, 27))


def fiche(statut="validee", cible="particuliers", modalite="obligatoire", aucune=False):
    c = Citation("reglement.pdf", 38, "De placer les produits polluants au-dessus de la cote de référence.")
    ps = [] if aucune else [Prescription("produits_polluants", modalite, cible, 5, 0.1, c)]
    return Fiche(PLAN.id_gaspar, "bleue", ps, aucune_obligation=aucune, statut=statut)


def zone(f=None, origine="officielle", dist=20.0, plan=PLAN, code="bleue"):
    return ZoneDuBatiment(plan, code, "prescription", 1.0, dist, origine, 0.0, f)


def bien(**k):
    base = dict(usage="habitation", date_construction=date(1980, 1, 1), assure_catnat=True,
                valeur_venale=200000, cout_travaux=5000)
    return Bien(**{**base, **k})


def test_exemple_ministere_particulier():
    # ecologie.gouv.fr : maison 200 000 €, travaux 5 000 € -> aide 4 000 €
    assert montant("ETPPRN", bien())["aide_estimee"] == 4000


def test_exemple_ministere_entreprise():
    # local 75 000 €, travaux 3 000 € à 40 % -> 1 200 €, plafond 7 500 €
    m = montant("ETPPRN", bien(usage="professionnel", salaries=5, valeur_venale=75000, cout_travaux=3000))
    assert m["aide_estimee"] == 1200 and m["plafond_eur"] == 7500


def test_plafonds():
    m = montant("ETPPRN", bien(valeur_venale=500000, cout_travaux=60000))
    assert m["aide_estimee"] == 36000 and "36" in m["plafond_limitant"]
    m = montant("ETPPRN", bien(valeur_venale=40000, cout_travaux=40000))
    assert m["aide_estimee"] == 20000 and "50%" in m["plafond_limitant"]


def test_probable_eleve():
    r = evaluer(bien(), [zone(fiche())])
    assert (r.mesure, r.verdict, r.confiance) == ("ETPPRN", "probable", "eleve")
    assert r.extraits and r.bareme_version


def test_confiance_moyenne_si_numerise_et_abaissee_si_point_ban():
    assert evaluer(bien(), [zone(fiche(), origine="numerisee")]).confiance == "moyen"
    assert evaluer(bien(source_emprise="ban_point"), [zone(fiche())]).confiance == "moyen"


def test_a_verifier_si_perimetre_ou_fiche_absente():
    r = evaluer(bien(), [zone(None, origine="perimetre", dist=None)])
    assert r.verdict == "a_verifier" and r.confiance == "a_verifier"


def test_mesure_recommandee_n_ouvre_pas():
    r = evaluer(bien(), [zone(fiche(modalite="recommande"))])
    assert r.verdict == "non_eligible"


def test_mesure_pour_autre_cible():
    r = evaluer(bien(), [zone(fiche(cible="activites"))])
    assert r.verdict == "non_eligible"
    assert evaluer(bien(usage="mixte"), [zone(fiche(cible="activites"))]).verdict == "probable"


def test_exclusions():
    assert evaluer(bien(assure_catnat=False), [zone(fiche())]).verdict == "non_eligible"
    assert evaluer(bien(usage="professionnel", salaries=25), [zone(fiche(cible="tous"))]).verdict == "non_eligible"
    assert evaluer(bien(date_construction=date(2024, 1, 1)), [zone(fiche())]).verdict == "non_eligible"
    rga = Plan("X", "PPR argiles", "PPRN-Mvt", ["Retrait-gonflement des argiles"], "approuve", date(2010, 1, 1))
    assert evaluer(bien(), [zone(fiche(), plan=rga)]).verdict == "non_eligible"
    prescrit = Plan("Y", "PPR prescrit", "PPRN-I", ["Inondation"], "prescrit", None)
    assert evaluer(bien(), [zone(fiche(), plan=prescrit)]).verdict == "non_eligible"


def test_inconnu_declaratif():
    r = evaluer(bien(assure_catnat=None), [zone(fiche())])
    assert r.verdict == "a_verifier"


def test_orientation_papi():
    papis = [{"code": "P1", "libelle": "PAPI test", "risques": ["Inondation"]}]
    r = evaluer(bien(), [zone(fiche(aucune=True))], papis)
    assert (r.mesure, r.verdict) == ("RVPAPI", "orientation_papi")
    assert evaluer(bien(), [], papis).mesure == "RVPAPI"
    assert evaluer(bien(), []).mesure == "aucune"


def test_batiment_a_cheval_sur_zones_aux_verdicts_differents():
    z1 = zone(fiche(), dist=0.0)
    z1.part_surface = 0.3
    z2 = zone(fiche(aucune=True), dist=0.0, code="Q1000")
    r = evaluer(bien(), [z1, z2])
    assert r.verdict == "probable" and r.confiance == "a_verifier"


def test_a_cheval_mais_entierement_couvert():
    z1, z2 = zone(fiche(), dist=0.0), zone(fiche(), dist=0.0, code="rouge")
    z1.part_surface, z2.part_surface = 0.5, 0.5
    env = zone(fiche(), code="Q100")
    assert evaluer(bien(), [z1, z2, env]).confiance == "eleve"


def test_plan_rga_par_type():
    rga = Plan("Z", "PPRN-RGA - CONDOM", "PPRN-RGA", ["Mouvement de terrain - Tassements différentiels"], "approuve", date(2010, 1, 1))
    assert evaluer(bien(), [zone(fiche(), plan=rga)]).verdict == "non_eligible"


def test_statut_inconnu_ne_conclut_pas():
    p = Plan("W", "PPRI commune fusionnée", "PPRN-I", ["Inondation"], "inconnu", None)
    assert evaluer(bien(), [zone(fiche(), plan=p)]).verdict == "a_verifier"


def test_lecture_automatique_sans_obligation_ne_conclut_pas():
    # Une fiche « à relire » qui ne trouve aucune obligation ne permet pas de dire « non éligible »
    r = evaluer(bien(), [zone(fiche(statut="a_relire", aucune=True))])
    assert r.verdict == "a_verifier" and r.confiance == "a_verifier"
    r = evaluer(bien(), [zone(fiche(statut="a_relire", cible="activites"))])
    assert r.verdict == "a_verifier"
    # validée, la même fiche conclut
    assert evaluer(bien(), [zone(fiche(statut="validee", aucune=True))]).verdict == "non_eligible"


def test_lecture_automatique_avec_obligation_reste_a_verifier():
    # une obligation repérée par la lecture automatisée ne suffit pas pour « éligible probable »
    r = evaluer(bien(), [zone(fiche(statut="a_relire"))])
    assert r.verdict == "a_verifier" and r.extraits
    assert evaluer(bien(), [zone(fiche(statut="validee"))]).verdict == "probable"
