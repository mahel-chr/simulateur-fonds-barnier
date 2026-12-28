"""Génère des scénarios de règles et les réponses Python attendues ; tests/js/regles.test.mjs vérifie que le moteur du site répond pareil."""
import itertools, json
from dataclasses import asdict
from datetime import date
from pathlib import Path
from barnier.modeles import Bien, Citation, Fiche, Plan, Prescription, ZoneDuBatiment
from barnier.regles import evaluer

plans = [Plan("P1", "PPRI", "PPRN-I", ["Inondation"], "approuve", date(2015, 3, 1)),
         Plan("P2", "PPR argiles", "PPRN-RGA", [], "approuve", date(2010, 1, 1)),
         Plan("P3", "PPR prescrit", "PPRN-I", ["Inondation"], "prescrit", None),
         Plan("P4", "PPR inconnu", "PPRN-Mvt", ["Mouvement de terrain"], "inconnu", None)]
c = Citation("r.pdf", 3, "phrase")
def fiche(statut, cible, modalite, aucune, delai=5):
    ps = [] if aucune else [Prescription("batardeaux", modalite, cible, delai, 0.1, c)]
    return Fiche("P1", "B", ps, aucune_obligation=aucune, statut=statut)
fiches = [None] + [fiche(*a) for a in itertools.product(["validee", "concordante", "a_relire"], ["particuliers", "activites", "tous"], ["obligatoire", "recommande"], [False, True])] + [fiche("validee", "tous", "obligatoire", False, 8)]
out = []
for rat, plan, f, orig, part, usage, sal, dc, cat, src in itertools.product(["identifiant", "deduit"], plans, fiches, ["officielle", "numerisee", "perimetre", "commune"], [1.0, 0.5],
        ["habitation", "professionnel"], [None, 5, 30], [None, date(1990, 1, 1), date(2020, 1, 1)], [None, True, False], ["bdtopo", "ban_point"]):
    if usage == "habitation" and sal is not None:
        continue
    b = Bien(usage=usage, salaries=sal, date_construction=dc, assure_catnat=cat, valeur_venale=150000, cout_travaux=8000, source_emprise=src)
    z = ZoneDuBatiment(plan, "B", "prescription", part, 3.0, orig, 0.0, f, rat)
    papis = [{"libelle": "PAPI X", "risques": ["Inondation"]}] if part == 0.5 else []
    r = evaluer(b, [z], papis)
    j = lambda o: json.loads(json.dumps(asdict(o) if o is not None else None, default=str))
    out.append({"bien": j(b), "zone": {**j(z), "plan": j(plan), "fiche": j(f)}, "papis": papis,
                "attendu": {k: getattr(r, k) for k in ("mesure", "verdict", "confiance", "aide_estimee")} | {"raisons": r.raisons_confiance}})
Path(__file__).with_name("scenarios.json").write_text(json.dumps(out, ensure_ascii=False))
print(len(out), "scénarios")
