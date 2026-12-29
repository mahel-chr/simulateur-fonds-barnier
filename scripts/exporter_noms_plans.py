"""Noms des plans (GASPAR) pour la page de relecture : livrables/couverture_nationale.csv -> site/donnees/noms_plans.json."""
import csv
import json
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]

fiches = json.loads((RACINE / "site/donnees/fiches/index.json").read_text(encoding="utf-8"))
with open(RACINE / "livrables/couverture_nationale.csv", encoding="utf-8-sig", newline="") as f:
    noms = {l["id_gaspar"]: l["libelle"].strip() for l in csv.DictReader(f, delimiter=";") if l["id_gaspar"] in fiches}
(RACINE / "site/donnees/noms_plans.json").write_text(json.dumps(noms, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")
print(f"{len(noms)} noms pour {len(fiches)} plans")
