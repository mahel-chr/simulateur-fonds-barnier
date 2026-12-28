"""Ligne de commande.

  barnier eligibilite "12 rue du Val de Mayenne Laval" --catnat oui --vv 220000 --travaux 3000
  barnier collecter 53DREAL20200001 --url <règlement.pdf>
  barnier lire 53DREAL20200001 <règlement.pdf>
  barnier valider 53DREAL20200001 bleue --par "Mahel" --duree 12
  barnier gpkg 53DREAL20200001 --insee 53130 --sortie laval.gpkg
  barnier couverture
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from shapely.ops import unary_union

from . import fiches as store
from .lecture import fiches as lire_fiches
from .registre import Registre
from .tri import texte_par_page, trier

ETAT = Path.home() / ".local" / "share" / "barnier"


def _oui_non(v):
    return None if v is None else v.lower() in ("oui", "o", "yes", "1", "true")


def main(argv=None):
    ap = argparse.ArgumentParser("barnier")
    sp = ap.add_subparsers(dest="cmd", required=True)

    e = sp.add_parser("eligibilite")
    e.add_argument("adresse")
    e.add_argument("--usage", default="habitation", choices=["habitation", "mixte", "professionnel"])
    e.add_argument("--salaries", type=int)
    e.add_argument("--construit")
    e.add_argument("--catnat")
    e.add_argument("--vv", type=float)
    e.add_argument("--travaux", type=float)

    c = sp.add_parser("collecter")
    c.add_argument("id_gaspar")
    c.add_argument("--url", required=True)
    c.add_argument("--source", default="prefecture")

    l = sp.add_parser("lire")
    l.add_argument("id_gaspar")
    l.add_argument("pdf")
    l.add_argument("--zones", help="codes de zone séparés par des virgules (défaut : couche CNIG)")
    l.add_argument("--ocr", action="store_true")

    v = sp.add_parser("valider")
    v.add_argument("id_gaspar")
    v.add_argument("zone")
    v.add_argument("--par", required=True)
    v.add_argument("--duree", type=float)
    v.add_argument("--corrections", default="")

    g = sp.add_parser("gpkg")
    g.add_argument("id_gaspar")
    g.add_argument("--insee", required=True)
    g.add_argument("--sortie", required=True)

    sp.add_parser("couverture")
    a = ap.parse_args(argv)
    ETAT.mkdir(parents=True, exist_ok=True)
    reg = Registre(ETAT / "registre.sqlite", ETAT / "pieces")

    if a.cmd == "eligibilite":
        from .pipeline import eligibilite
        r = eligibilite(a.adresse, a.usage, a.salaries, date.fromisoformat(a.construit) if a.construit else None,
                        _oui_non(a.catnat), a.vv, a.travaux)
        print(json.dumps(r, ensure_ascii=False, indent=2, default=str))

    elif a.cmd == "collecter":
        print(json.dumps(reg.collecter(a.id_gaspar, a.url, a.source), ensure_ascii=False, indent=2))

    elif a.cmd == "lire":
        from .sources import api
        zones = a.zones.split(",") if a.zones else [z["code_zone"] for z in api.zonage_officiel(a.id_gaspar)]
        t = trier(a.pdf)
        pages = texte_par_page(a.pdf, ocr=a.ocr or t.nature != "texte")
        fs, rap = lire_fiches(a.id_gaspar, zones, pages, Path(a.pdf).name)
        rap["tri"] = {"nature": t.nature, "part_lisible": round(t.part_lisible, 3), "pages_image": t.pages_image}
        d = store.enregistrer(fs, rap, {"fichier": Path(a.pdf).name})
        print(json.dumps({"dossier": str(d), "zones": zones, **rap}, ensure_ascii=False, indent=2))

    elif a.cmd == "valider":
        store.valider(a.id_gaspar, a.zone, a.par, a.duree, a.corrections)
        print(f"Fiche {a.id_gaspar} / {a.zone} validée")

    elif a.cmd == "gpkg":
        from .sig.geopackage import ecrire
        from .sources import api
        plan = api.plan_pour_commune(a.id_gaspar, a.insee)
        zones = api.zonage_officiel(a.id_gaspar)
        fs = [f for f in (store.charger(a.id_gaspar, z["code_zone"]) for z in zones) if f]
        perim = unary_union([z["geom"] for z in zones]).buffer(0)
        q = {"methode": "couche officielle CNIG" if zones else "numérisation", "erreur_calage_m": 0.0,
             "statut_validation": "validee" if fs and all(f.statut == "validee" for f in fs) else "a_relire"}
        print(ecrire(a.sortie, plan, perim, [{**z, "origine": "officielle"} for z in zones], fs, q, dep=a.insee[:2]))

    elif a.cmd == "couverture":
        print(json.dumps(reg.couverture(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
