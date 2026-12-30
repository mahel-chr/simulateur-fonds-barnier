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

- Présentation : `site/style.css` (partagé par les deux pages), police Archivo servie par le site, contours des départements simplifiés depuis ADMIN EXPRESS (`site/lib/departements.json`). `scripts/exporter_noms_plans.py` met à jour les noms de plans affichés à la relecture.
- Relecture des fiches : `site/relecture.html`. Le fichier exporté se dépose dans `validations/` ; la publication applique les décisions puis republie le site.
- Une fiche issue de la lecture automatisée qui ne trouve aucune obligation donne « à vérifier », jamais « non éligible ».

## Numérisation des plans raster (pilote)

`barnier/sig/auto.py`, `scripts/numeriser_pilote.py`. Plan de zonage PDF du PPRI de Laval (4 planches) :
- calage automatique sur les bâtiments BD TOPO : 0,845 m/pixel, erreur 1,2 m mesurée sur 2 576 bâtiments de contrôle ;
- lecture des couleurs : zone rouge recouvrée à 75 % (IoU), jaune 62 %, bleue 43 % ; 46 % des bâtiments en zone officielle sont classés dans la bonne zone. Seconde méthode (`zone_par_batiment`, couleur dominante dans un anneau autour de chaque bâtiment BD TOPO) : la bonne couleur de zone pour 68 % des bâtiments en zone officielle, la bonne zone exacte pour 60 %, précision de 72 % quand une zone est lue, 15 faux positifs sur 27 000 bâtiments hors zone.
Insuffisant pour répondre : la lecture automatique des zones n'est pas utilisée par le site. Pour les plans sans zonage publié, la voie fiable reste la demande des données vectorielles à la DDT (géostandard CNIG).

## Plans de zonage PDF calés sur la carte

`barnier/sig/planches.py`, `scripts/caler_planches.py`, workflow `planches.yml` (20 parts sur GitHub Actions). Pour les plans sans zonage officiel publié, chaque page du plan de zonage PDF est calée sur les limites des parcelles et des bâtiments du cadastre (PCI) des communes du plan, puis redressée en Web Mercator. Le site l'affiche sous le bâtiment, avec un réglage de transparence, pour que l'utilisateur lise la zone lui-même. La planche ne change jamais la réponse.

- Contrôles : part des traits de la carte qui retombent à moins de 2 m d'une limite du cadastre, part des limites du cadastre retrouvées sur la carte, chacune comparée à la même mesure après un décalage volontaire de 150 m. Seuils resserrés après contrôle visuel de 24 planches tirées au hasard : écart médian des traits au plus 1,8 m, échelle d'au moins 0,2 m par pixel.
- Résultat : 977 pages retenues pour 529 plans, sur 1 547 calées (trois passes). Contrôle visuel de 8 planches de la seconde passe, tirées au hasard : toutes bien calées. 96 documents restent impossibles à télécharger (liens morts ou refus de Géorisques).
- Seconde méthode, pour les plans dont le PDF est en ligne mais que le cadastre ne permet pas de caler (scans au 1/10 000 et plus, fonds IGN) : calage sur l'enveloppe réglementaire du plan, publiée au Géoportail de l'urbanisme (`barnier/sig/calage_enveloppe.py`). La tache colorée de la carte est superposée à l'enveloppe (recherche d'échelle et de position, puis transformation affine), et contrôlée par la distance de ses bords au bord de l'enveloppe, comparée à la même mesure après un décalage de 150 m. Sur 40 planches de plans dont le zonage officiel est publié, les 8 planches acceptées sont à 1,4 à 4,3 m des limites officielles, et aucune planche fausse n'est acceptée. L'erreur affichée est l'écart mesuré majoré de 1,5 m. Workflow `planches-enveloppe.yml`, déclenché par `planches/enveloppe_plans.txt` ; publication comme les autres planches.
- Images : versions (releases) `planches-NN` du dépôt ; index par plan dans `site/donnees/planches`. Journal page par page : `planches/journal.jsonl`.
- Limites : les cartes dessinées sur un fond topographique (SCAN 25) ou sans fond cadastral ne se calent pas. Un essai sur les routes, bâtiments et cours d'eau de la BD TOPO n'a pas donné de calage fiable (traits retrouvés à 2 m : 9 %, autant qu'au hasard) ; les plans couvrant plus de 40 km ne sont pas traités.

## Zones numérisées depuis les planches

`barnier/sig/legende.py`, `barnier/sig/vectorisation.py`, `scripts/vectoriser_planches.py` ; mesure : `scripts/mesurer_zones.py` (zone par zone) et `scripts/mesurer_vectorisation.py` (par couleur).

- Légende : dans le PDF d'origine de chaque planche, les petites cases colorées isolées (pleines ou hachurées) sont repérées, et le libellé à leur droite est lu dans le texte du PDF ou, pour un scan, par OCR (Tesseract, français, 300 dpi). Un libellé est rattaché à une zone déclarée dans GASPAR par son code ou son nom, seulement s'il n'en désigne qu'une. Les cases non rattachées restent des couleurs concurrentes : un pixel plus proche d'elles n'est attribué à aucune zone.
- Couleurs : une zone lue dans la légende prend la couleur exacte de sa case (écart CIELAB ≤ 16). Sans légende, la zone est lue par la famille de couleur de son nom (« zone rouge »…), à condition qu'aucune autre zone de même aspect ne porte cette couleur.
- Hachures : une zone dite hachurée (nom ou case de légende) n'est lue que sur les surfaces hachurées, reconnues par leur densité (couleur sur au moins 12 % d'une fenêtre d'environ 12 m, sans être un aplat, loin de tout aplat). Quand une même couleur porte une zone pleine et une zone hachurée, la densité les sépare.
- Contrôles inchangés : cases de légende et traits retirés, cadastre PCI visible sous l'aplat (30 % des limites retrouvées), coupe à l'enveloppe PM1 du plan.
- Mesure zone par zone (29 planches de contrôle, 9 006 bâtiments en zone officielle) : 4 739 bâtiments lus dans la bonne zone contre 1 806 avec la lecture par couleur seule (rappel 52,6 % contre 20,1 %, précision 78 % contre 59 %). Bâtiment entièrement dans une zone lue dans la légende et à plus de 10 m de sa limite : code de zone juste dans 2 128 cas sur 2 151 (98,9 %). Par la couleur seule : 535 sur 803 (67 %), car GASPAR ne déclare souvent qu'une partie des zones d'une même couleur (par exemple B3 seulement, pour un plan qui compte B1 à B4). La couleur, elle, reste juste dans la quasi-totalité des cas. Détail : `vectorisation/mesures_zones.jsonl`.
- Laval (zones bleues hachurées) : les 83 bâtiments que l'ancienne lecture classait à tort en « bleue hachurée » ne le sont plus.
- Usage : le moteur renvoie ces lectures dans `carte.zones_numerisees`, avec `rattachement` (« légende » ou « couleur »), `nette_couleur` (emprise entière dans l'aplat, à plus de 10 m de sa limite) et `nette` (même condition, et code lu dans la légende). Elles ne changent jamais la réponse.

## Échelle nationale (28 décembre 2026)

- `barnier.national` : recensement GASPAR complet, soit 6 594 PPRN, dont 5 750 approuvés et 798 prescrits (`livrables/couverture_nationale.csv`).
- `barnier.moisson` : moisson des zonages réglementaires publiés par les DDT (data.gouv.fr → Géo-IDE, open-datara), avec les champs CNIG et COVADIS normalisés. Au total : 309 couches, 211 528 zones, dans un GeoPackage national indexé (`~/barnier_data/zonages_france.gpkg`, à reconstruire avec `scripts/moisson.py`). Les couches en échec ont été reprises par pages de 200 objets (`scripts/reprendre_moisson.py`) : 9 récupérées, 8 renvoient toujours des réponses vides. Le 30 décembre, une recherche élargie sur data.gouv.fr (12 requêtes, 6 239 jeux, 1 833 jeux de zonage réglementaire) a trouvé 1 268 services WFS de DDT et 107 jeux publiés seulement en téléchargement sur Géo-IDE (`scripts/moisson_atom.py`), absents de la première moisson. Seules les zones portant un identifiant GASPAR connu sont gardées ; la fusion (`scripts/fusionner_zonages.py`) retire les doublons. Total : 456 936 zones pour 2 768 plans. Sur le site, la source et le jeu de chaque zone sont dans une table par département (`zonages/<dep>.sources.json`).
- Couverture (`scripts/couverture_zonages.py`) : sur 11 905 communes ayant un plan approuvé (hors RGA), 48,8 % disposent d'un zonage officiel (5 811, contre 2 893 avant la recherche élargie). Les départements à plus de 80 % sont au nombre de 35, et 22 n'ont aucun zonage publié (`livrables/couverture_par_departement.csv`).
- Test sur une adresse réelle par département (102 cas) : aucune exception, temps médian de 1,3 s. Aucune réponse n'est donnée « sûre » : tant qu'aucune fiche n'est validée, le niveau reste « moyen » ou « à vérifier ».
- Sans zonage publié, la réponse indique le plan concerné (périmètre PM1 du GPU) et passe en « à vérifier ». Le zonage s'obtient alors par numérisation (`sig/`) ou en le demandant à la DDT.
- Les identifiants GASPAR des couches ne concordent pas toujours. Le rattachement se fait par identifiant, puis par servitude PM1 au point et famille de risque. S'il reste ambigu, la réponse est marquée « sources en désaccord ».

## Lecture des règlements

- Pièces : `scripts/verifier_pieces.py` vérifie chaque lien (24 949 répondent, 270 non) et publie les pièces de chaque plan dans `site/donnees/pieces` ; le site affiche la copie Géorisques quand le lien de règlement publié par la DDT est mort. `scripts/recenser_documents.py` relève, pour chacun des 6 594 plans, les pièces publiées sur sa fiche Géorisques. 4 469 plans ont un règlement en ligne, 4 058 un plan de zonage, 589 aucune pièce. `scripts/pieces_gpu.py` complète 416 des plans sans pièce sur Géorisques par l'acte de leur servitude PM1 ou PM3 publié au Géoportail de l'urbanisme (lien vérifié). Les 626 règlements en ligne qui n'avaient pas encore de fiche ont été lus (`ocr.yml`) : 5 006 plans ont désormais une fiche, toutes à relire.
- Lecture automatisée (`barnier/lecture.py`, règles uniquement) : 856 règlements publiés par les DDT et 2 785 règlements Géorisques lus, et 2 325 règlements scannés passés en OCR (`scripts/ocr_scans.py`, puis `scripts/ocr_lot.py` lancé en 20 parts par le workflow `ocr.yml`), soit 4 472 plans avec fiches, puis 5 006 après la lecture des 626 règlements restants (29 décembre). 100 scans n'ont pas pu être téléchargés (87 liens morts sur Géorisques).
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
