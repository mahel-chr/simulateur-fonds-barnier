import numpy as np
from affine import Affine
from shapely.geometry import box

from barnier.croisement import zones_du_batiment
from barnier.evaluation import classement_mesures, zonage_vs_officiel
from barnier.sig import calage, numerisation as nm


def test_calage_affine_et_controle():
    vrai = lambda c, l: (400000 + 2.0 * c + 0.1 * l, 6700000 - 0.05 * c - 2.0 * l)
    rng = np.random.default_rng(0)
    pts = [calage.Point(c, l, *vrai(c, l), f"p{i}") for i, (c, l) in enumerate(rng.uniform(0, 4000, (8, 2)))]
    ctl = [calage.Point(c, l, *vrai(c, l)) for c, l in rng.uniform(0, 4000, (3, 2))]
    t = calage.ajuster(pts, ctl)
    assert t.ordre == 1 and t.rmse_controle_m < 1e-6
    x, y = t.appliquer(1000, 2000)
    assert abs(x - vrai(1000, 2000)[0]) < 1e-6


def test_calage_polynomial_si_carte_deformee():
    vrai = lambda c, l: (400000 + 2 * c + 1e-4 * c * c, 6700000 - 2 * l + 1e-4 * l * l)
    rng = np.random.default_rng(1)
    pts = [calage.Point(c, l, *vrai(c, l)) for c, l in rng.uniform(0, 4000, (10, 2))]
    ctl = [calage.Point(c, l, *vrai(c, l)) for c, l in rng.uniform(0, 4000, (4, 2))]
    assert calage.ajuster(pts, ctl).ordre == 2


def test_numerisation_scan_synthetique():
    img = np.full((200, 200, 3), 255, np.uint8)
    img[:, :100] = (230, 40, 40)        # zone rouge
    img[:, 100:] = (60, 110, 230)       # zone bleue
    img[90:110, 40:160] = (0, 0, 0)     # texte noir à écarter
    img[5, 5] = (60, 110, 230)          # pixel isolé à supprimer
    leg = [nm.Legende("R", (220, 30, 30)), nm.Legende("B", (50, 100, 220))]
    et = nm.nettoyer(nm.separer_couleurs(img, leg), surface_min_px=50)
    zones = nm.vectoriser(et, leg, Affine(1, 0, 0, 0, -1, 200), tolerance_m=0.5, perimetre=box(0, 0, 200, 200))
    d = {z["code_zone"]: z["geom"] for z in zones}
    assert set(d) == {"R", "B"}
    assert abs(d["R"].area - 100 * 200) / (100 * 200) < 0.15
    assert d["R"].intersection(d["B"]).area < 1e-6           # pas de chevauchement


def test_croisement_a_cheval():
    zones = [{"code_zone": "R", "geom_l93": box(0, 0, 10, 10), "geom": None},
             {"code_zone": "B", "geom_l93": box(10, 0, 20, 10), "geom": None}]
    out = zones_du_batiment(box(8, 2, 12, 4), zones)
    assert {z["code_zone"] for z in out} == {"R", "B"}
    assert all(abs(z["part_surface"] - 0.5) < 1e-9 and z["distance_limite_m"] == 0 for z in out)
    out = zones_du_batiment(box(2, 2, 4, 4), zones)
    assert out[0]["code_zone"] == "R" and out[0]["distance_limite_m"] == 2


def test_evaluation():
    m = classement_mesures({("B1", "zone_refuge"), ("B1", "clapets")}, {("B1", "zone_refuge"), ("B1", "batardeaux")})
    assert m["obligations_manquees"] == [("B1", "clapets")] and m["fausses_obligations"] == [("B1", "batardeaux")]
    off = [{"code_zone": "R", "geom": box(0, 0, 10, 10)}, {"code_zone": "B", "geom": box(10, 0, 20, 10)}]
    num = [{"code_zone": "R", "geom": box(0, 0, 12, 10)}, {"code_zone": "B", "geom": box(12, 0, 20, 10)}]
    r = zonage_vs_officiel([box(1, 1, 2, 2), box(10.5, 1, 11.5, 2), box(15, 1, 16, 2)], num, off)
    assert r["total"] == 3 and r["bons"] == 2
