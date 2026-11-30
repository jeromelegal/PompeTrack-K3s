# Validation sur les échantillons VENT40 fournis

Appareil déclaré dans `device.xml` : Löwenstein prisma VENT40, firmware 3.9.0017, DCM 6.3.0.

## Validation structurelle

Les deux fichiers WMEDF ont été lus intégralement :

| Échantillon | Enregistrements | Durée | Octets/enregistrement | Canaux | En-tête |
|---|---:|---:|---:|---:|---:|
| `0001.wmedf` | 17 835 | 4 h 57 min 15 s | 206 | 29 | 7 680 |
| `0001(1).wmedf` | 6 854 | 1 h 54 min 14 s | 206 | 29 | 7 680 |

La somme des tailles de canaux tient compte des marqueurs `#1` (8 bits) et `#2` (16 bits). Les fichiers sont exactement divisibles par la largeur calculée, sans octets résiduels.

## Comparaison avec le rapport prismaTS du 01/11/2026

Le rapport indique 1 h 54, EPAP 7 cmH2O, IPAP 17 cmH2O, fréquence 16 bpm, volume courant médian 350 ml, ventilation minute médiane 6 L/min, fuite médiane 25 L/min et fuite P95 35 L/min.

Sur le fichier correspondant à cette nuit (en-tête daté du 02/11/2026 à 00:18:10, car la session traverse minuit), le décodeur calcule :

| Signal | Décodeur | prismaTS | État |
|---|---:|---:|---|
| EPAPsoll médiane | 7 | 7 | concordant |
| IPAPsoll médiane | 17 | 17 | concordant |
| Frequency médiane | 16 | 16 | concordant |
| Tidal Volume médian | 352,65 ml | 350 ml | proche, arrondi / méthode à confirmer |
| Minute Volume médian | 5,6 L/min | 6 L/min | proche, arrondi / méthode à confirmer |
| Part Inspiration médiane | 32 % | Ti/T 31 % | proche, correspondance sémantique à confirmer |
| Leakage Flow médiane | 17,2 L/min | fuite non intentionnelle 25 L/min | **écart non résolu** |
| Leakage Flow P95 | 33,3 L/min | fuite non intentionnelle P95 35 L/min | proche, méthode à confirmer |

Les médianes calculées sont des statistiques descriptives simples sur les échantillons décodés. prismaTS peut appliquer des filtres, des fenêtres ou des règles internes différentes. Les valeurs proches ne constituent donc pas à elles seules une validation clinique.

## Événements

Le XML contient 7 paires `begin`/`end` dans l'échantillon court. Le décodeur les restitue avec leurs identifiants numériques, leur intensité et leur durée. Les identifiants ne sont pas encore associés à des catégories cliniques dans le code.

## Limites historiques de la version 0.1.0

- L'IAH n'est pas recalculé.
- La fuite non intentionnelle n'est pas encore rapprochée de façon fiable du rapport.
- Les canaux de diagnostic `Dbg` sont décodés mais exclus par défaut du CSV de sortie.
- La date/heure du fichier est conservée telle qu'inscrite dans l'en-tête. La date de nuit utilisée par prismaTS peut être la veille lorsque la session passe minuit.
- Ce logiciel est un outil d'extraction de données, pas un dispositif médical ni un outil de réglage de la VNI.


## Validation supplémentaire — nuit thérapeutique du 27/10/2026 (v0.1.3)

Archive `0368_2026-10-27.zip`, rapport prismaTS du 27/10/2026.

- Le WMEDF contient 18 293 enregistrements d'une seconde, 29 canaux et 206 octets par enregistrement.
- Début WMEDF : 28/10/2026 00:07:59 ; fin de couverture : 05:12:52.
- `therapy.log` indique un arrêt à 05:13:02, soit 10 secondes après la fin de couverture WMEDF.
- `event_0001.xml` contient 23 événements appariés : 9 ID 101, 6 ID 111, 1 ID 106, 4 ID 330 et 3 ID 6.
- AHI calculé : (9 + 6) / (18 293 / 3 600) = 2,95/h, soit 3/h après arrondi, conforme au rapport.
- SEL calculé : 4 / (18 293 / 3 600) = 0,79/h, soit 1/h après arrondi, conforme au rapport.

| Indicateur | WMEDF / XML | prismaTS | Conclusion |
|---|---:|---:|---|
| Durée de couverture | 5:04:53 | Observance 5:05 | cohérent à l'arrondi |
| Fréquence respiratoire médiane | 16 bpm | 16 bpm | concordant |
| Volume courant médian | 396,1 ml | 400 ml | proche |
| Volume minute médian | 6,4 L/min | 6 L/min | proche |
| Fuite `Leakage Flow` médiane | 3,4 L/min | 5 L/min | proche, méthode à confirmer |
| Fuite `Leakage Flow` P95 | 18,2 L/min | 25 L/min | écart à investiguer |

Les indices AHI et SEL sont calculés sur la couverture WMEDF, non sur l'intervalle de journal de l'appareil. Les différences de fuite et les écarts de statistiques restent non résolus ; aucune correction de conversion n'a été introduite pour les faire artificiellement correspondre.

### État historique du Protobuf (version 0.1.3)

À la version 0.1.3, le schéma de `statistic.proto` n'était pas encore exploré et
les champs étaient conservés sans interprétation. Les validations empiriques
réalisées ensuite sont documentées dans la section v0.1.8 ci-dessous.

## statistic.proto validation (27–28 October 2026)

- Both exports identify Protobuf format version `1.0.12`.
- 27 October export: 171 daily records; latest record timestamp 2026-10-27 12:07:59 UTC.
- 28 October export: 172 daily records; latest record timestamp 2026-10-28 12:03:47 UTC.
- The configuration JSON payload is extracted and retained.
- Daily record fields and nested histogram fields are preserved with their original field numbers.
- See the v0.1.8 section below for empirical identification of cycle counters and candidate frequency/Ti histograms.

## Cross-validation des cycles respiratoires (2026-11-22)

Le canal WMEDF `Breath Phase` permet de compter les débuts de cycle par les
transitions montantes (0 -> 1). Sur les trois sessions examinées, ce nombre
correspond exactement au champ scalaire 7 du premier bloc statistique et à la
somme des histogrammes 1, 2, 3, 4, 5, 6, 9, 10, 17 et 27 :

| Date | Transitions montantes | Champ 7 | Sommes des histogrammes |
|---|---:|---:|---:|
| 2026-10-27 | 4 983 | 4 983 | 4 983 chacun, y compris le champ 27 |
| 2026-10-28 | 7 162 | 7 162 | 7 162 chacun, y compris le champ 27 |
| 2026-11-01 | 1 835 | 1 835 | 1 835 chacun, y compris le champ 27 |

Cette première validation a depuis été approfondie : voir la section v0.1.8
ci-dessous, qui établit le champ 8 comme compteur de cycles contrôlés et identifie
des correspondances candidates fortes pour les champs 2, 3 et 18. Les autres
histogrammes restent sans nom ni unité dans le code.


## Validation empirique Protobuf — état de la version 0.1.8

Les exports complets du 27/10, 28/10 et 01/11/2026 ont été décodés à nouveau
avec la version 0.1.8. La sélection du record journalier correspond au jour
thérapeutique midi-à-midi et à la durée du WMEDF arrondie à la minute.

### Compteurs de cycles et cycles contrôlés

| Nuit | Transitions montantes `Breath Phase` | Champ 7 | Cycles déclenchés patient | Cycles contrôlés WMEDF | Champ 8 | % contrôlés |
|---|---:|---:|---:|---:|---:|---:|
| 27/10/2026 | 4 983 | 4 983 | 366 | 4 617 | 4 617 | 92,66 % |
| 28/10/2026 | 7 162 | 7 162 | 672 | 6 490 | 6 490 | 90,62 % |
| 01/11/2026 | 1 835 | 1 835 | 50 | 1 785 | 1 785 | 97,28 % |

Le classement utilise `Phase Trigger` à l'échantillon qui précède le début de
cycle `Breath Phase`. Les pourcentages arrondis sont respectivement 93 %, 91 %
et 97 %, identiques au rapport prismaTS. Les champs 7 et 8 sont ainsi recoupés
par deux canaux WMEDF indépendants et par les rapports constructeur.

### Histogrammes de population

Les champs 1, 2, 3, 4, 5, 6, 9, 10, 17 et 27 totalisent exactement le nombre de
cycles (champ 7) pour les trois nuits. Le champ 18 totalise exactement le
nombre de cycles contrôlés (champ 8) et compte 61 classes, comme le champ 2.

### Correspondance candidate du champ 2 — fréquence respiratoire

La médiane de classe du champ 2 est l'index 16 sur les trois nuits. La médiane
du canal WMEDF `Frequency` et celle du rapport prismaTS sont toutes deux
16/min. En reconstruisant une observation de fréquence par cycle avec un
alignement de signal empirique constant, la distance de variation totale entre
le tableau reconstruit et le Protobuf est de 0,08 %, 0,17 % et 0,22 %.

Le champ 18 suit la même forme sur les seuls cycles contrôlés. Sa reconstruction
conditionnée sur ces cycles présente une distance de variation totale de
0,45 %, 0,57 % et 0,17 %. Ces très faibles écarts rendent l'association à la
fréquence respiratoire très probable. Le firmware ne documentant ni l'origine
des classes ni l'alignement temporel, les correspondances restent marquées
comme empiriques dans la sortie.

### Correspondance candidate du champ 3 — temps inspiratoire

Le canal `Breath Phase` permet de mesurer l'intervalle entre le front descendant
(début de la phase inspiratoire) précédent et le front montant (fin de la phase
inspiratoire) de chaque cycle. La médiane calculée est 1,2 s sur les trois
sessions, conforme à la médiane Ti de 1,2 s indiquée dans les rapports prismaTS.

L'hypothèse de classes de 0,1 s avec `index = round(Ti × 10) − 3` reconstruit le
champ 3 avec une distance de variation totale de 0,64 %, 0,53 % et 0,44 %.
La médiane de l'histogramme sous cette hypothèse vaut 1,2 s dans les trois
sessions. Cette identification est très fortement étayée, mais la convention
exacte des bornes n'est pas publiée par le constructeur.

### Validation des compteurs d'événements imbriqués (champ 19)

Quand le XML d'événements est fourni, quatre compteurs imbriqués du Protobuf
peuvent également être comparés aux événements appariés :

| Nuit | Sous-champ 19.1 / XML 101 | 19.4 / XML 111 | 19.5 / XML 112 | 19.8 / XML 330 |
|---|---:|---:|---:|---:|
| 27/10/2026 | 9 = 9 | 6 = 6 | 0 = 0 | 4 = 4 |
| 28/10/2026 | 50 = 50 | 26 = 26 | 5 = 5 | 15 = 15 |
| 01/11/2026 | 0 = 0 | 1 = 1 | 1 = 1 | 3 = 3 |

Les comparaisons sont exactes sur les trois nuits. Le décodeur les expose sous
`summary.protobuf_event_validation` en comptant uniquement les événements XML
appariés. Les autres sous-champs imbriqués ne sont pas interprétés.

### Schéma Protobuf récupéré dans le binaire constructeur — version 0.2.0

Exécution de validation de cette release : `18 passed` avec les trois archives de référence montées ; le smoke test CLI et le POST multipart API ont également retourné un statut HTTP 200 / `validated`.

L'analyse de `MCC.P32StatisticReader.dll` fourni pour prismaTS/DCM 6.3.0 a
permis d'extraire le `FileDescriptorProto` embarqué pour `statistic.proto`.
Les champs ne sont donc plus anonymes : noms, numéros, types Protobuf et
cardinalités sont définis dans `schemas/statistic.proto` et décrits dans
`docs/PROTOBUF_SCHEMA.md`. SHA-256 du binaire analysé :
`317c344532af27d36982f76d341afcfba562b83aba38474cd19c428c021c74d1`.

Cette découverte change notamment l'interprétation du champ 17 : il est
nommé `exspirationTime` dans le descripteur. L'ancienne hypothèse Ti/T est
retirée. Les champs 1, 4, 10, 11, 13 et 27 possèdent eux aussi désormais des
noms constructeur (`minuteVolume`, `leakage`, `inspirationTimeRelative`,
`spO2`, `heartRate`, `rsbi`), mais leurs axes et unités ne sont pas tous
établis.

Le schéma ne décrit pas les bornes d'histogrammes. Les correspondances de
fréquence (2), temps inspiratoire (3), fréquence des cycles contrôlés (18),
les ancrages EPAP/IPAP (5/6) et le candidat volume courant (9) restent
empiriques et sont explicitement qualifiés dans la sortie. Le nom `leakage`
ne suffit notamment pas à conclure à une fuite non intentionnelle.

Les trois références fournissent les contrôles suivants :

| Nuit | Cycles champ 7 / WMEDF | Contrôlés champ 8 / WMEDF | EventStatistics vs XML |
|---|---:|---:|---|
| 27/10/2026 | 4 983 / 4 983 | 4 617 / 4 617 | 4 compteurs sur 4 égaux |
| 28/10/2026 | 7 162 / 7 162 | 6 490 / 6 490 | 4 compteurs sur 4 égaux |
| 01/11/2026 | 1 835 / 1 835 | 1 785 / 1 785 | 4 compteurs sur 4 égaux |

Voir [docs/HISTOGRAM_INVESTIGATION.md](docs/HISTOGRAM_INVESTIGATION.md) pour
les détails des reconstructions empiriques et les limites restantes.


## Validation API stateless et déploiement K3s — version 0.2.1

- Tests automatisés : 25 tests réussis.
- POST multipart `POST /v1/decode` exécuté avec les quatre fichiers
  `0001.wmedf`, `event_0001.xml`, `logs/therapy.log` et `statistic.proto`
  pour les trois archives de référence. Les trois réponses ont été HTTP 200
  avec un ZIP valide.
- Les archives contiennent `header.json`, `signals.csv`, `statistic.json`,
  `events.json`, `events.csv`, `summary.json`, `manifest.json` et `README.txt`.
- Les métadonnées `therapy.log` sont retrouvées avec le nom original
  `0001.wmedf`. Les écarts de fin WMEDF/journal retrouvés sont 10 s, 14 s
  et 3 s respectivement pour les trois corpus.
- Les répertoires temporaires sont supprimés après l'envoi de la réponse ; le
  test vérifie qu'aucun répertoire d'export persistant n'est créé.
- Les limites de taille par fichier et de taille totale de requête ont des tests.
- Les manifests Kubernetes sont syntaxiquement parsables en YAML. Ils ciblent
  le namespace existant `pompetrack-core`, un Service ClusterIP, un Pod non-root,
  un root filesystem en lecture seule, un compte de service sans token, une
  NetworkPolicy et une AuthorizationPolicy Istio.

Limites de la vérification locale : PyArrow n'est pas installé dans l'environnement
de test et l'accès au dépôt de paquets n'était pas disponible. Le test local n'a
donc pas généré `signals.parquet`. Le `Dockerfile` installe explicitement
`pyarrow>=14` via `requirements.txt`, mais l'image n'a pas été construite ici :
aucun moteur Docker/Podman ni `kubectl`/`kustomize` n'était disponible dans cet
environnement. Le déploiement réel et la règle réseau doivent être validés dans
le cluster ; en particulier, resserrer le sélecteur de la NetworkPolicy sur les
labels réels du Pod d'ingestion.
