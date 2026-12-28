"""Étapes 1-2 : recensement et collecte. Un registre central, une ligne par fichier.

Chaque fichier : source, date, type de pièce, code GASPAR, empreinte SHA-256.
Un fichier dont l'empreinte change est repéré à la mise à jour suivante.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .sources.http import get

SCHEMA = """
CREATE TABLE IF NOT EXISTS pieces (
  id INTEGER PRIMARY KEY,
  id_gaspar TEXT, source TEXT, url TEXT, fichier TEXT, type_piece TEXT,
  sha256 TEXT, taille INTEGER, date_collecte TEXT, en_vigueur INTEGER DEFAULT 1,
  remplace_par INTEGER
);
CREATE INDEX IF NOT EXISTS ix_pieces_url ON pieces(url);
CREATE TABLE IF NOT EXISTS plans (
  id_gaspar TEXT PRIMARY KEY, libelle TEXT, type_plan TEXT, statut TEXT,
  date_approbation TEXT, communes TEXT, nb_batiments INTEGER, date_maj TEXT
);
"""

TYPES = [("zonage", r"zonage|carte|_zon|plan_de_zonage"), ("reglement", r"r[eè]glement(?!aire)|_reg[_.]"),
         ("note", r"note|rapport|presentation"), ("arrete", r"arr[eê]t[eé]|_act\b|_act\."),
         ("alea", r"al[eé]a"), ("enjeux", r"enjeu")]


def type_piece(nom: str) -> str:
    n = nom.lower()
    for t, rx in TYPES:
        if re.search(rx, n):
            return t
    return "autre"


class Registre:
    def __init__(self, chemin: str | Path, dossier: str | Path):
        self.db = sqlite3.connect(str(chemin))
        self.db.executescript(SCHEMA)
        self.dossier = Path(dossier)
        self.dossier.mkdir(parents=True, exist_ok=True)

    def ajouter_plan(self, plan, communes: list[str]):
        self.db.execute("INSERT OR REPLACE INTO plans VALUES (?,?,?,?,?,?,COALESCE((SELECT nb_batiments FROM plans WHERE id_gaspar=?),NULL),?)",
                        (plan.id_gaspar, plan.libelle, plan.type_plan, plan.statut,
                         plan.date_approbation.isoformat() if plan.date_approbation else None,
                         ",".join(communes), plan.id_gaspar, _now()))
        self.db.commit()

    def collecter(self, id_gaspar: str, url: str, source: str, nom: str | None = None) -> dict:
        """Télécharge, calcule l'empreinte, repère un fichier remplacé."""
        r = get(url, timeout=180)
        r.raise_for_status()
        contenu = r.content
        sha = hashlib.sha256(contenu).hexdigest()
        nom = nom or url.rsplit("/", 1)[-1]
        chemin = self.dossier / id_gaspar / f"{sha[:12]}_{nom}"
        chemin.parent.mkdir(parents=True, exist_ok=True)
        if not chemin.exists():
            chemin.write_bytes(contenu)
        prec = self.db.execute("SELECT id, sha256 FROM pieces WHERE url=? AND en_vigueur=1", (url,)).fetchone()
        if prec and prec[1] == sha:
            return {"id": prec[0], "chemin": str(chemin), "etat": "inchange", "sha256": sha}
        cur = self.db.execute(
            "INSERT INTO pieces (id_gaspar, source, url, fichier, type_piece, sha256, taille, date_collecte) VALUES (?,?,?,?,?,?,?,?)",
            (id_gaspar, source, url, str(chemin), type_piece(nom), sha, len(contenu), _now()))
        etat = "nouveau"
        if prec:
            self.db.execute("UPDATE pieces SET en_vigueur=0, remplace_par=? WHERE id=?", (cur.lastrowid, prec[0]))
            etat = "remplace"
        self.db.commit()
        return {"id": cur.lastrowid, "chemin": str(chemin), "etat": etat, "sha256": sha}

    def pieces(self, id_gaspar: str) -> list[dict]:
        cols = ["id", "id_gaspar", "source", "url", "fichier", "type_piece", "sha256", "taille", "date_collecte"]
        rows = self.db.execute(f"SELECT {','.join(cols)} FROM pieces WHERE id_gaspar=? AND en_vigueur=1", (id_gaspar,))
        return [dict(zip(cols, r)) for r in rows]

    def couverture(self) -> list[dict]:
        """Tableau de couverture : un plan sans règlement ou sans zonage est incomplet."""
        out = []
        for gid, lib, statut, nb in self.db.execute("SELECT id_gaspar, libelle, statut, nb_batiments FROM plans"):
            types = {r[0] for r in self.db.execute("SELECT type_piece FROM pieces WHERE id_gaspar=? AND en_vigueur=1", (gid,))}
            manque = [t for t in ("reglement", "zonage") if t not in types]
            out.append({"id_gaspar": gid, "libelle": lib, "statut": statut, "nb_batiments": nb,
                        "pieces": sorted(types), "complet": not manque, "manque": manque})
        return sorted(out, key=lambda d: -(d["nb_batiments"] or 0))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
