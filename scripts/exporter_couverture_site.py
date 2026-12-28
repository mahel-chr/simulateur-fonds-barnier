"""Couverture nationale pour la page « Couverture » du site."""
import csv, json, datetime
from pathlib import Path
import pyogrio
R = Path(__file__).resolve().parent.parent
s = json.loads((R / "livrables/couverture_zonages.json").read_text())["synthese"]
deps = [{"departement": r["departement"], "communes_plan_approuve": int(r["communes_plan_approuve"]),
         "communes_zonage_disponible": int(r["communes_zonage_disponible"]), "part": float(r["part"])}
        for r in csv.DictReader(open(R / "livrables/couverture_par_departement.csv"), delimiter=";")]
s["plans_gaspar"] = sum(1 for _ in open(R / "livrables/couverture_nationale.csv")) - 1
s["zones"] = sum(pyogrio.read_info(p)["features"] for p in (R / "site/donnees/zonages").glob("*.fgb"))
s["plans_avec_fiche"] = len(json.loads((R / "site/donnees/fiches/index.json").read_text()))
(R / "site/donnees/couverture.json").write_text(json.dumps({"date": datetime.date.today().strftime("%d/%m/%Y"), "synthese": s, "departements": deps}, ensure_ascii=False))
print(s)
