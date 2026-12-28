from datetime import date

from barnier import registre as R
from barnier.modeles import Plan


class Rep:
    def __init__(self, c):
        self.content = c

    def raise_for_status(self):
        pass


def test_registre_detecte_remplacement(tmp_path, monkeypatch):
    contenus = iter([b"v1", b"v1", b"v2"])
    monkeypatch.setattr(R, "get", lambda url, timeout=0: Rep(next(contenus)))
    reg = R.Registre(tmp_path / "r.sqlite", tmp_path / "pieces")
    reg.ajouter_plan(Plan("P1", "PPRI", "PPRN-I", [], "approuve", date(2020, 1, 1)), ["53130"])
    u = "https://exemple.fr/PPRI_reglement.pdf"
    assert reg.collecter("P1", u, "prefecture")["etat"] == "nouveau"
    assert reg.collecter("P1", u, "prefecture")["etat"] == "inchange"
    assert reg.collecter("P1", u, "prefecture")["etat"] == "remplace"
    assert len(reg.pieces("P1")) == 1
    cov = reg.couverture()[0]
    assert cov["manque"] == ["zonage"] and not cov["complet"]


def test_type_piece():
    assert R.type_piece("05_Règlement_IndC.pdf") == "reglement"
    assert R.type_piece("Atlas_zonage_r%C3%A8glementaire_A0.pdf") == "zonage"
    assert R.type_piece("carte_laval_1.pdf") == "zonage"
    assert R.type_piece("PM1_PPRI_arrete_20230927_act.pdf") == "arrete"
