"""Exporte barème, référentiel et fiches (YAML) en JSON pour le site statique."""
import json
from pathlib import Path

import yaml

R = Path(__file__).resolve().parent.parent
D = R / "site" / "donnees"
(D / "fiches").mkdir(parents=True, exist_ok=True)
for nom in ("bareme", "referentiel"):
    (D / f"{nom}.json").write_text(json.dumps(yaml.safe_load((R / "barnier" / "data" / f"{nom}.yaml").read_text()), ensure_ascii=False, default=str))
index = {}
for dossier in sorted((R / "fiches").iterdir()):
    if not dossier.is_dir():
        continue
    plan = {}
    for f in sorted(dossier.glob("*.yaml")):
        d = yaml.safe_load(f.read_text(encoding="utf-8"))
        plan[d["fiche"]["code_zone"]] = {**d["fiche"], "source": d.get("source"), "validation": d.get("validation"),
                                         "date_lecture": d.get("date_lecture"), "rapport_lecture": d.get("rapport_lecture")}
    (D / "fiches" / f"{dossier.name}.json").write_text(json.dumps(plan, ensure_ascii=False, default=str))
    index[dossier.name] = {"zones": sorted(plan), "statuts": sorted({z["statut"] for z in plan.values()}),
                           "avec_obligation": sorted(k for k, z in plan.items()
                                                     if any(p.get("modalite") == "obligatoire" for p in z.get("prescriptions") or []))}
(D / "fiches" / "index.json").write_text(json.dumps(index, ensure_ascii=False))
print(len(index), "plans avec fiches")

import sys
if "--sans-reseau" in sys.argv:
    sys.exit(0)

# Correspondance identifiant GASPAR -> couche CNIG de la Géoplateforme
from barnier.sources import api
cnig = {}
for nom in api.couches_cnig_ppr():
    fs = api._wfs(nom, count=1)
    if fs and fs[0]["properties"].get("id_gaspar"):
        cnig[fs[0]["properties"]["id_gaspar"]] = nom
(D / "couches_cnig.json").write_text(json.dumps(cnig, ensure_ascii=False))
print(len(cnig), "couches CNIG")

# Règlements dont le lien publié par la DDT ne répond plus (404 constaté à la lecture par lots)
journal = Path.home() / "barnier_data" / "lecture.jsonl"
if journal.exists():
    morts = sorted({j["url"] for j in map(json.loads, open(journal)) if j["etat"] == "telechargement" and "404" in (j.get("erreur") or "")})
    (D / "liens_morts.json").write_text(json.dumps(morts, ensure_ascii=False))
    print(len(morts), "liens morts")
