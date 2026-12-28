# Simulateur d'éligibilité au fonds Barnier (ETPPRN)

Pour une adresse, l'outil retrouve le bâtiment, les plans de prévention des risques naturels
qui le couvrent, la zone réglementaire, ce que le règlement de cette zone impose sur l'existant,
puis applique les conditions de l'aide **ETPPRN** (sinon, orientation **RVPAPI**). Chaque réponse
porte un niveau de confiance et cite le règlement (fichier, page, phrase).

Le code suit la note « Simulateur fonds Barnier : approche technique » (déc. 2026).

## Installation

```bash
pip install -e .            # Python 3.11+
pytest -q                   # 26 tests, sans réseau
```

La lecture des règlements est automatisée (règles et référentiel) ; toute fiche part en relecture et n'est sûre qu'une fois validée par un instructeur.

## Utilisation

```bash
# 1. Collecte d'une pièce dans le registre (empreinte SHA-256, remplacement détecté)
barnier collecter 53DREAL20200001 --url "https://www.mayenne.gouv.fr/.../05_Règlement_IndC.pdf"
# 2. Lecture du règlement : une fiche par zone (zones lues dans la couche CNIG si publiée)
barnier lire 53DREAL20200001 05_Règlement_IndC.pdf
# 3. Validation humaine d'une fiche (PDF à la bonne page, fiche à côté, temps noté)
barnier valider 53DREAL20200001 bleue --par "Mahel" --duree 8
# 4. GeoPackage du plan (périmètre, zones, prescriptions, qualité ; Lambert-93)
barnier gpkg 53DREAL20200001 --insee 53130 --sortie livrables/53DREAL20200001.gpkg
# 5. Réponse pour une adresse
barnier eligibilite "89 rue du Bas des Bois, Laval" --catnat oui --vv 210000 --travaux 1800 --construit 1975-01-01
# Site de démonstration (API + page)
uvicorn barnier.web:app --port 8000
```

## Chaîne de traitement (étapes de la note)

| Étape | Module | Sources |
|---|---|---|
| 1 Recensement | `sources/api.py` (`plans_commune`, `plan_pour_commune`) | GASPAR, API Géorisques v1 |
| 2 Collecte | `registre.py` (SQLite, une ligne par fichier) ; `pieces_gpu` | GPU, Géorisques, préfectures |
| 3 Tri | `tri.py` (couche texte, pages image → OCR, tableaux) | PyMuPDF / Tesseract |
| 4 Lecture | `lecture.py` (découpage par titres, lecture automatisée, mots-clés, contrôles) | `data/referentiel.yaml` |
| 5 Géométrie | couche CNIG PPR (WFS Géoplateforme) sinon `sig/numerisation.py` + `sig/calage.py` | |
| 6 Jointure | code GASPAR + code de zone → `fiches/<id_gaspar>/<zone>.yaml` | |
| 7 Croisement | `croisement.py` : emprise BD TOPO (RNB), part de surface, distance aux limites | BD TOPO, BAN |
| 8 Règles | `regles.py` : 5 conditions ETPPRN, RVPAPI, montant, confiance | `data/bareme.yaml` (daté) |
| Contrôle | `evaluation.py` : réponses par adresse, obligations manquées / fausses, zonage vs officiel | |

Niveaux de confiance : **élevé** (zonage officiel + fiche validée), **moyen** (zonage numérisé ou fiche
concordante non validée), **à vérifier** (périmètre seul, fiche absente ou en relecture, sources en désaccord,
bâtiment à cheval, ou point adresse faute d'emprise).

## Pilote : PPRI de Laval, Changé, L'Huisserie (53DREAL20200001, approuvé le 27/09/2023)

- Couche officielle CNIG publiée (7 zones : rouge, jaune, bleue, hachurées, Q100, Q1000).
- Règlement (57 pages, texte) lu : 19 sections retenues, 0 erreur de contrôle, 0 écart avec le contrôle par mots-clés.
- Obligations sur l'existant (délai 5 ans, 10 % de la valeur vénale), sauf en zone Q1000 (p. 37) :
  particuliers : balisage des piscines, produits polluants hors d'eau ; activités : mise hors circuit des réseaux,
  arrimage des cuves, objets flottants ; collectivités : clapets anti-retour.
- Les fiches sont **en attente de relecture** : à valider avec `barnier valider` pour passer en confiance élevée.
- Démonstration avec 5 adresses réelles : `web/demo.html` (résultats précalculés le 9 décembre 2026).

## Site public

https://mahel-chr.github.io/simulateur-fonds-barnier/ : le navigateur interroge en direct la BAN, la BD TOPO, GASPAR (Géorisques), le Géoportail de l'urbanisme et les couches CNIG de la Géoplateforme. Les zonages des DDT sont servis en FlatGeobuf par département (`site/donnees/zonages`), lus par emprise. Le moteur `site/moteur.js` donne les mêmes réponses que le paquet Python (`node tests/js/regles.test.mjs` après `python tests/js/scenarios.py`).

- Relecture des fiches : `site/relecture.html`. Le fichier exporté se dépose dans `validations/` ; la publication applique les décisions puis republie le site.
- Une fiche issue de la lecture automatisée qui ne trouve aucune obligation donne « à vérifier », jamais « non éligible ».

## Numérisation des plans raster (pilote)

`barnier/sig/auto.py`, `scripts/numeriser_pilote.py`. Plan de zonage PDF du PPRI de Laval (4 planches) :
- calage automatique sur les bâtiments BD TOPO : 0,845 m/pixel, erreur 1,2 m mesurée sur 2 576 bâtiments de contrôle ;
- lecture des couleurs : zone rouge recouvrée à 75 % (IoU), jaune 62 %, bleue 43 % ; 46 % des bâtiments en zone officielle sont classés dans la bonne zone. Seconde méthode (`zone_par_batiment`, couleur dominante dans un anneau autour de chaque bâtiment BD TOPO) : la bonne couleur de zone pour 68 % des bâtiments en zone officielle, la bonne zone exacte pour 60 %, précision de 72 % quand une zone est lue, 15 faux positifs sur 27 000 bâtiments hors zone.
Insuffisant pour répondre : les zonages numérisés ne sont pas utilisés par le site. Pour les plans sans zonage publié, la voie fiable reste la demande des données vectorielles à la DDT (géostandard CNIG).

## Échelle nationale (28 décembre 2026)

- `barnier.national` : recensement GASPAR complet, soit 6 594 PPRN, dont 5 750 approuvés et 798 prescrits (`livrables/couverture_nationale.csv`).
- `barnier.moisson` : moisson des zonages réglementaires publiés par les DDT (data.gouv.fr → Géo-IDE, open-datara), avec les champs CNIG et COVADIS normalisés. Au total : 300 couches, 178 220 zones, dans un GeoPackage national indexé (`~/barnier_data/zonages_france.gpkg`, à reconstruire avec `scripts/moisson.py`). 17 couches sont refusées par leur serveur.
- Couverture (`scripts/couverture_zonages.py`) : sur 11 905 communes ayant un plan approuvé (hors RGA), 2 625 disposent d'un zonage officiel, soit 22 %. Les départements à plus de 80 % sont au nombre de 19, et 58 n'ont aucun zonage publié (`livrables/couverture_par_departement.csv`).
- Test sur une adresse réelle par département (102 cas) : aucune exception, temps médian de 1,3 s. Aucune réponse n'est donnée « sûre » : tant qu'aucune fiche n'est validée, le niveau reste « moyen » ou « à vérifier ».
- Sans zonage publié, la réponse indique le plan concerné (périmètre PM1 du GPU) et passe en « à vérifier ». Le zonage s'obtient alors par numérisation (`sig/`) ou en le demandant à la DDT.
- Les identifiants GASPAR des couches ne concordent pas toujours. Le rattachement se fait par identifiant, puis par servitude PM1 au point et famille de risque. S'il reste ambigu, la réponse est marquée « sources en désaccord ».

## Lecture des règlements

- Pièces : `scripts/recenser_documents.py` relève, pour chacun des 6 594 plans, les pièces publiées sur sa fiche Géorisques. 4 469 plans ont un règlement en ligne, 4 058 un plan de zonage, 589 aucune pièce.
- Lecture automatisée (`barnier/lecture.py`, règles uniquement) : 856 règlements publiés par les DDT et 2 785 règlements Géorisques lus, et 2 325 règlements scannés passés en OCR (`scripts/ocr_scans.py`, puis `scripts/ocr_lot.py` lancé en 20 parts par le workflow `ocr.yml`), soit 4 472 plans avec fiches. 100 scans n'ont pas pu être téléchargés (87 liens morts sur Géorisques).
- Toutes ces fiches sont « à relire ». Tant qu'une fiche n'est pas validée par une personne (`site/relecture.html`), elle ne permet ni de conclure « éligible probable » ni « non éligible » : la réponse reste « à vérifier », avec l'extrait cité et le lien vers la page du règlement.

## Accès réseau requis

`data.geopf.fr`, `georisques.gouv.fr`, `apicarto.ign.fr`, `www.geoportail-urbanisme.gouv.fr`,
`rnb-api.beta.gouv.fr`, `www.data.gouv.fr`, `ogc.geo-ide.developpement-durable.gouv.fr`, `datacarto.open-datara.fr`, sites des préfectures. Le géocodage passe par la Géoplateforme (`data.geopf.fr/geocodage`).
L'API Géorisques v2 exige une inscription gratuite (clé) ; la v1, utilisée ici, n'en demande pas.

## Limites connues

- Un bâtiment couvert par plusieurs zones de même conclusion mais sans zone unique couvrant 100 % de l'emprise est classé « à vérifier » (approximation volontairement prudente).
- La date de construction n'est pas dans la BD TOPO : elle est déclarative.
- Numérisation des cartes scannées et calage : modules et tests prêts, à éprouver sur un plan sans couche officielle pendant le pilote.
- Barème : guide FPRNM 2025 ; à mettre à jour dans `data/bareme.yaml` si un guide 2026 paraît.

L'attribution de l'aide relève des services de l'État (DDT/DDTM). Résultat indicatif.
