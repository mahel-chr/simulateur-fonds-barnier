"""Applique les décisions de relecture (validations/*.json) aux fiches YAML.

validee   : la fiche devient sûre (confiance élevée possible avec un zonage officiel)
a_corriger: la fiche est écartée jusqu'à correction ; la remarque est conservée
rejetee   : la fiche est écartée ; la réponse redevient « règlement à relire »
"""
import json
from pathlib import Path

import yaml

from barnier import fiches as store

R = Path(__file__).resolve().parent.parent
journal = R / "validations" / "appliquees.txt"
faits = set(journal.read_text().split()) if journal.exists() else set()
n = 0
for f in sorted((R / "validations").glob("validations-*.json")):
    if f.name in faits:
        continue
    for d in json.loads(f.read_text(encoding="utf-8")):
        p = store.RACINE / d["id_gaspar"] / store._nom(d["code_zone"])
        if not p.exists():
            print("fiche absente :", d["id_gaspar"], d["code_zone"])
            continue
        if d["decision"] == "validee":
            store.valider(d["id_gaspar"], d["code_zone"], d.get("par", ""), d.get("duree_min"), d.get("commentaire", ""))
        else:
            y = yaml.safe_load(p.read_text(encoding="utf-8"))
            y["fiche"]["statut"] = d["decision"]
            y["validation"] = {"par": d.get("par"), "date": d.get("date"), "decision": d["decision"], "corrections": d.get("commentaire", "")}
            p.write_text(yaml.safe_dump(y, allow_unicode=True, sort_keys=False), encoding="utf-8")
        n += 1
    faits.add(f.name)
journal.write_text("\n".join(sorted(faits)) + "\n")
print(n, "décisions appliquées")
