"""Seuils de contrôle des planches calées (sans dépendance lourde, lus aussi par la publication)."""

# Contrôle du calage sur les traits du cadastre, mesuré sur des calages vrais (Laval, Viviez : rapport 1,6 à 2,6,
# gain 0,21 à 0,38) et faux (carte calée sur une autre commune : rapport 1,2, gain 0,07 à 0,08).
# Second contrôle, dans l'autre sens : part des limites du cadastre retrouvées sur la carte (vrais : gain 0,35 à 0,52 ;
# tableau calé par erreur sur un quartier dense : 0,05).
# Contrôle visuel de 24 planches tirées au hasard dans la première passe nationale : les calages faux avaient tous
# un écart médian d'au moins 2,1 m ou une échelle proche de la borne basse de la recherche (moins de 0,2 m par pixel).
CONTROLE = {"rapport_min": 1.45, "gain_min": 0.15, "ecart_median_max_m": 1.8, "gain_rappel_min": 0.2, "m_par_pixel_min": 0.2}

# Calage sur l'enveloppe réglementaire (barnier/sig/calage_enveloppe.py). Mesuré le 30 déc. 2026 sur 40 planches de
# plans dont le zonage officiel est publié : quand l'écart médian des bords de la tache à l'enveloppe est d'au plus 4 m,
# avec au moins la moitié des bords à moins de 5 m (au plus 20 % après un décalage de 150 m), l'écart réel aux limites
# officielles est de 1,4 à 4,3 m (7 planches, dont 5 que le calage cadastral refusait). Au-delà, l'écart réel dépasse
# 6 m. L'erreur annoncée est l'écart mesuré majoré de 1,5 m.
CONTROLE_ENVELOPPE = {"ecart_bord_max_m": 4.0, "part_5m_min": 0.5, "part_5m_hasard_max": 0.2, "majoration_m": 1.5}
