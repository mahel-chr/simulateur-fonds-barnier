"""Publie les planches calées : images dans des versions (releases) GitHub du dépôt, index par plan dans site/donnees/planches.

Entrées : planches/taches.jsonl et les journaux des tâches (parts/*/journal.jsonl), images dans parts/*/images/.
"""
import glob, json, os, subprocess, sys
from collections import defaultdict
from pathlib import Path

from barnier.sig.seuils_planches import CONTROLE

DEPOT = os.environ.get("GITHUB_REPOSITORY", "mahel-chr/simulateur-fonds-barnier")
PAR_VERSION = 900          # une version GitHub accepte 1 000 fichiers au plus


def main(dossier_parts, sortie_site="site/donnees/planches", journal_depot="planches/journal.jsonl"):
    taches = {json.loads(l)["uuid"]: json.loads(l) for l in open("planches/taches.jsonl")}
    lignes, images = [], {}
    for j in glob.glob(f"{dossier_parts}/*/journal.jsonl"):
        for l in open(j):
            x = json.loads(l)
            lignes.append(x)
            if x.get("etat") == "calé":
                images[x["image"]] = Path(j).parent / "images" / x["image"]
    # journal complet conservé dans le dépôt (sans la matrice de calage, recalculable)
    with open(journal_depot, "a") as out:
        for x in lignes:
            out.write(json.dumps({k: v for k, v in x.items() if k != "A"}, ensure_ascii=False) + "\n")
    tous = [json.loads(l) for l in open(journal_depot)]
    cales = sorted({x["image"]: x for x in tous if x.get("etat") == "calé"}.values(), key=lambda x: x["image"])
    tag_de = {x["image"]: f"planches-{k // PAR_VERSION + 1:02d}" for k, x in enumerate(cales)}
    # seuils resserrés après contrôle visuel (voir CONTROLE) : appliqués aussi aux planches des passes précédentes
    retenues = [x for x in cales if (x.get("ecart_median_m") or 99) <= CONTROLE["ecart_median_max_m"]
                and (x.get("m_par_pixel") or 0) >= CONTROLE["m_par_pixel_min"]]
    a_envoyer = defaultdict(list)
    for nom, chemin in images.items():
        a_envoyer[tag_de[nom]].append(str(chemin))
    for tag, fichiers in sorted(a_envoyer.items()):
        if subprocess.run(["gh", "release", "view", tag, "-R", DEPOT], capture_output=True).returncode:
            subprocess.run(["gh", "release", "create", tag, "-R", DEPOT, "--title", f"Planches de zonage calées ({tag})",
                            "--notes", "Images des plans de zonage PDF calées sur le cadastre, affichées par le simulateur."], check=True)
        for k in range(0, len(fichiers), 50):
            subprocess.run(["gh", "release", "upload", tag, "-R", DEPOT, "--clobber", *fichiers[k:k + 50]], check=True)
    par_plan = defaultdict(list)
    for x in retenues:
        t = taches.get(x["uuid"], {})
        par_plan[x["id_gaspar"]].append({
            "titre": f"{t.get('libelle') or 'Plan de zonage'}{' du ' + t['date'] if t.get('date') else ''}, page {x['page'] + 1}",
            "image": f"https://github.com/{DEPOT}/releases/download/{tag_de[x['image']]}/{x['image']}",
            "bornes": x["bornes"], "erreur_m": x.get("ecart_median_m"), "url": t.get("url"), "page": x["page"] + 1,
            "controle": {k: x.get(k) for k in ("part_2m", "part_hasard", "rappel_cadastre", "rappel_hasard", "m_par_pixel")}})
    d = Path(sortie_site)
    d.mkdir(parents=True, exist_ok=True)
    for f in d.glob("*.json"):                       # plans dont aucune planche n'est plus retenue
        if f.stem != "index" and f.stem not in par_plan:
            f.unlink()
    for g, v in par_plan.items():
        (d / f"{g}.json").write_text(json.dumps(v, ensure_ascii=False, separators=(",", ":")))
    (d / "index.json").write_text(json.dumps(sorted(par_plan), separators=(",", ":")))
    etats = defaultdict(int)
    for x in tous:
        etats[x.get("etat")] += 1
    print(len(retenues), "planches retenues sur", len(cales), "calées, pour", len(par_plan), "plans ;", dict(etats))


if __name__ == "__main__":
    main(*sys.argv[1:])
