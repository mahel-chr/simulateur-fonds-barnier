"""Publie les planches calées : images dans des versions (releases) GitHub du dépôt, index par plan dans site/donnees/planches.

Entrées : planches/taches.jsonl et les journaux des tâches (parts/*/journal.jsonl), images dans parts/*/images/.
"""
import glob, json, os, subprocess, sys
from collections import defaultdict
from pathlib import Path

from barnier.sig.seuils_planches import CONTROLE, CONTROLE_ENVELOPPE

DEPOT = os.environ.get("GITHUB_REPOSITORY", "mahel-chr/simulateur-fonds-barnier")
PAR_VERSION = 900          # une version GitHub accepte 1 000 fichiers au plus


def images_publiees() -> tuple[dict, dict]:
    """Images déjà présentes dans les versions planches-NN : leur version, et le nombre d'images par version."""
    tag_de, rempli = {}, defaultdict(int)
    r = subprocess.run(["gh", "api", f"repos/{DEPOT}/releases?per_page=100", "--jq", ".[]|[.id,.tag_name]|@tsv"],
                       capture_output=True, text=True)
    for ligne in r.stdout.split("\n"):
        if not ligne.strip():
            continue
        rid, tag = ligne.split("\t")
        if not tag.startswith("planches-"):
            continue
        page = 1
        while True:
            a = subprocess.run(["gh", "api", f"repos/{DEPOT}/releases/{rid}/assets?per_page=100&page={page}", "--jq", ".[].name"],
                               capture_output=True, text=True).stdout.split()
            for nom in a:
                tag_de[nom] = tag
                rempli[tag] += 1
            if len(a) < 100:
                break
            page += 1
    return tag_de, dict(rempli)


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
    tag_de, rempli = images_publiees()
    for x in cales:                                  # images nouvelles : dans la première version qui a de la place
        if x["image"] in tag_de:
            continue
        k = 1
        while rempli.get(f"planches-{k:02d}", 0) >= PAR_VERSION:
            k += 1
        tag = f"planches-{k:02d}"
        tag_de[x["image"]] = tag
        rempli[tag] = rempli.get(tag, 0) + 1
    # seuils resserrés après contrôle visuel (voir CONTROLE) : appliqués aussi aux planches des passes précédentes
    def retenue(x):
        if x.get("methode") == "enveloppe":                  # calage sur l'enveloppe réglementaire (voir CONTROLE_ENVELOPPE)
            e = x.get("ecart_bord_m")
            return e is not None and e <= CONTROLE_ENVELOPPE["ecart_bord_max_m"]
        return ((x.get("ecart_median_m") or 99) <= CONTROLE["ecart_median_max_m"]
                and (x.get("m_par_pixel") or 0) >= CONTROLE["m_par_pixel_min"])
    retenues = [x for x in cales if retenue(x)]
    deja, _ = images_publiees()
    a_envoyer = defaultdict(list)
    for nom, chemin in images.items():
        if nom not in deja:
            a_envoyer[tag_de[nom]].append(str(chemin))
    for tag, fichiers in sorted(a_envoyer.items()):
        if subprocess.run(["gh", "release", "view", tag, "-R", DEPOT], capture_output=True).returncode:
            subprocess.run(["gh", "release", "create", tag, "-R", DEPOT, "--title", f"Planches de zonage calées ({tag})",
                            "--notes", "Images des plans de zonage PDF calées (cadastre ou enveloppe réglementaire), affichées par le simulateur."], check=True)
        for k in range(0, len(fichiers), 50):
            subprocess.run(["gh", "release", "upload", tag, "-R", DEPOT, "--clobber", *fichiers[k:k + 50]], check=True)
    par_plan = defaultdict(list)
    for x in retenues:
        t = taches.get(x["uuid"], {})
        par_plan[x["id_gaspar"]].append({
            "titre": f"{t.get('libelle') or 'Plan de zonage'}{' du ' + t['date'] if t.get('date') else ''}, page {x['page'] + 1}",
            "image": f"https://github.com/{DEPOT}/releases/download/{tag_de[x['image']]}/{x['image']}",
            "bornes": x["bornes"], "url": t.get("url"), "page": x["page"] + 1,
            **({"erreur_m": round(x["ecart_bord_m"] + CONTROLE_ENVELOPPE["majoration_m"], 1), "calage": "enveloppe",
                "controle": {k: x.get(k) for k in ("ecart_bord_m", "part_5m", "part_5m_hasard", "dans_enveloppe", "m_par_pixel")}}
               if x.get("methode") == "enveloppe" else
               {"erreur_m": x.get("ecart_median_m"), "calage": "cadastre",
                "controle": {k: x.get(k) for k in ("part_2m", "part_hasard", "rappel_cadastre", "rappel_hasard", "m_par_pixel")}})})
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
