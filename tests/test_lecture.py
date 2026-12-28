from barnier import lecture
from barnier.modeles import Citation, Prescription

PAGES = [
    "SOMMAIRE\n1. MESURES SUR LES BIENS EXISTANTS ____________ 2\n" * 3,
    """TITRE II
1.   MESURES DE REDUCTION DE LA VULNERABILITE DES BIENS ET DES
     ACTIVITES EXISTANTS
1.1. MESURES OBLIGATOIRES
     La mise en œuvre de ces mesures doit intervenir dans un délai de 5 ans à compter de l'approbation.
     Les travaux ne peuvent porter que sur des aménagements dont le coût est inférieur à 10 % de la valeur vénale.
     Ces mesures s'appliquent dans toutes les zones, à l'exception de la zone B3.
1.1.1. POUR LES PARTICULIERS
     Il est imposé :
     ⚫ De créer une zone refuge au-dessus de la cote de référence.
     ⚫ D'installer des clapets anti-retour sur les réseaux d'eaux usées.
1.2. MESURES RECOMMANDEES
     Il est recommandé :
     ⚫ D'équiper les ouvrants de batardeaux.
     ⚫ De réaliser un diagnostic de vulnérabilité ; il doit être effectué par un organisme compétent.
""",
    """1.3. PRESCRIPTIONS APPLICABLES AUX PROJETS SUR LES BIENS EXISTANTS
     ⚫ Les extensions doivent être réalisées avec des batardeaux.
""",
]


def test_decoupage_et_selection():
    secs = lecture.sections_existant(lecture.decouper(PAGES))
    titres = [s.titre for s in secs]
    assert any("OBLIGATOIRES" in t for t in titres)
    assert not any("PROJETS" in t for t in titres)          # chapitres « projets » exclus
    assert all(s.page != 1 for s in secs)                    # sommaire ignoré


def test_fiches():
    fs, rap = lecture.fiches("TEST", ["B1", "B3"], PAGES, "reg.pdf")
    b1, b3 = fs
    obl = {(p.mesure, p.cible) for p in b1.obligatoires}
    assert obl == {("zone_refuge", "particuliers"), ("clapets_anti_retour", "particuliers")}
    rec = {p.mesure for p in b1.prescriptions if p.modalite == "recommande"}
    assert {"batardeaux", "diagnostic_vulnerabilite"} <= rec        # « doit être » ne rend pas obligatoire
    assert all(p.delai_ans == 5 and p.plafond_part_vv == 0.10 for p in b1.obligatoires)
    assert b3.aucune_obligation and b3.citation_aucune.page == 2
    assert rap["controles"] == [] and b1.statut == "a_relire"        # sans 2e lecture : relecture


def test_controles_rejettent():
    faux = [Prescription("zone_refuge", "obligatoire", "particuliers", 7, 0.2, Citation("reg.pdf", 2, "phrase inventée")),
            Prescription("piscine_chauffee", "obligatoire", "tous", None, None, None)]
    err = lecture.controler(faux, PAGES)
    assert any("introuvable" in e for e in err)
    assert any("5 ans" in e for e in err) and any("10 %" in e for e in err)
    assert any("hors référentiel" in e for e in err) and any("sans citation" in e for e in err)


def test_comparaison():
    a = [Prescription("zone_refuge", "obligatoire", "particuliers")]
    b = [Prescription("zone_refuge", "recommande", "particuliers")]
    assert len(lecture.comparer(a, b)) == 2
