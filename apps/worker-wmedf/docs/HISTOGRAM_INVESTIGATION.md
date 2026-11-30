# Investigation Protobuf et histogrammes — prisma VENT40

## Conclusion

La version 0.2.0 décode `statistic.proto` à partir d'un schéma constructeur
récupéré dans `MCC.P32StatisticReader.dll` (jeu de DLL prismaTS/DCM 6.3.0
fourni). Les noms, numéros, types et cardinalités de l'enveloppe, des
statistiques par programme et du sous-message d'événements sont confirmés par
le `FileDescriptorProto` embarqué. Le schéma texte reconstruit est livré dans
[`schemas/statistic.proto`](../schemas/statistic.proto).

Ce progrès ne résout pas automatiquement les axes des histogrammes : le
`FileDescriptorProto` ne contient ni bornes de classes, ni unités, ni formule
d'agrégation. Les effectifs restent entièrement conservés. Les interprétations
complémentaires ci-dessous sont indiquées comme empiriques lorsqu'elles ne
sont pas contenues dans le descripteur.

## Provenance du schéma

- Binaire : `MCC.P32StatisticReader.dll`.
- SHA-256 : `317c344532af27d36982f76d341afcfba562b83aba38474cd19c428c021c74d1`.
- Descripteur : `FileDescriptorProto` nommé `statistic.proto`, package
  `statisticFileFormat`.
- La déclaration `syntax` était absente du descripteur ; en Protobuf, l'absence
  de cette déclaration correspond à la syntaxe proto2. Le schéma reconstruit
  utilise donc les labels `required`, `optional` et `repeated` du descripteur.

Les noms exacts sont préservés, y compris `apneaObtructive` et
`exspirationTime`, avec leur orthographe fournie par le composant constructeur.
Voir [PROTOBUF_SCHEMA.md](PROTOBUF_SCHEMA.md) pour l'inventaire intégral.

## Corpus utilisé

Trois exports réels du prisma VENT40 (FW 3.9.0017, `statistic.proto` v1.0.12)
ont été comparés aux signaux WMEDF et à `event_0001.xml` :

| Nuit thérapeutique | Durée arrondie observée | Cycles | Cycles contrôlés | Contrôlés |
|---|---:|---:|---:|---:|
| 27/10/2026 | 305 min | 4 983 | 4 617 | 92,66 % |
| 28/10/2026 | 437 min | 7 162 | 6 490 | 90,62 % |
| 01/11/2026 | 114 min | 1 835 | 1 785 | 97,28 % |

Le champ `StatisticsPerProgram.totalBreathCount` (7) égale le nombre de
fronts montants de `Breath Phase`. Le champ `mandatoryBreathCount` (8) égale
le nombre de cycles classés contrôlés depuis `Phase Trigger` au cycle courant.
Ces relations sont observées sur les trois nuits, mais la méthode de
classification par échantillon précédent reste une validation expérimentale
du comportement de ces exports.

La population de l'histogramme `mandatoryBreathingFrequency` (18) égale le
compteur de cycles contrôlés (8). Les histogrammes 1, 2, 3, 4, 5, 6, 9, 10,
17 et 27 ont chacun une somme égale au nombre de cycles (7). Les champs 11 et
13 sont bien nommés `spO2` et `heartRate` dans le schéma ; leurs tableaux sont
nuls sur les trois nuits et ne valident donc pas leur axe.

## Inventaire des histogrammes

| Champ | Nom constructeur | Cases observées | Populations observées | Ce qui est établi au-delà du nom |
|---:|---|---:|---|---|
| 1 | `minuteVolume` | 37 | Tous cycles | Axe et unité inconnus |
| 2 | `breathingFrequency` | 61 | Tous cycles | Fréquence/minute, reconstruction empirique TVD 0,08–0,22 % |
| 3 | `inspirationTime` | 38 | Tous cycles | Ti en secondes, reconstruction empirique TVD 0,44–0,64 % |
| 4 | `leakage` | 20 | Tous cycles | Type de fuite, unité et axe non déterminés |
| 5 | `epap` | 51 | Tous cycles | Ancrage observé : 7 hPa en case 14 ; axe complet inconnu |
| 6 | `ipap` | 93 | Tous cycles | Ancrage observé : 17 hPa en case 26 ; axe complet inconnu |
| 9 | `tidalVolume` | 31 | Tous cycles | Candidat de pas 50 mL ; reconstruction imparfaite |
| 10 | `inspirationTimeRelative` | 23 | Tous cycles | Axe et unité inconnus |
| 11 | `spO2` | 42 | Tableau nul sur les trois nuits | Nom confirmé, axe non testé |
| 13 | `heartRate` | 26 | Tableau nul sur les trois nuits | Nom confirmé, axe non testé |
| 17 | `exspirationTime` | 39 | Tous cycles | Axe et unité inconnus ; l'hypothèse Ti/T est retirée |
| 18 | `mandatoryBreathingFrequency` | 61 | Cycles contrôlés | Fréquence des cycles contrôlés, reconstruction empirique TVD 0,17–0,57 % |
| 27 | `rsbi` | 16 | Tous cycles | Axe et unité inconnus |

Les deux autres blocs de `programStatistics` ont été conservés ; ils ne
contiennent pas d'observations non nulles dans ces trois exports.

## Contrôles empiriques des axes

### Champ 2 — `breathingFrequency`

La classe médiane est l'index 16 sur les trois nuits. Une reconstruction
par cycle depuis WMEDF `Frequency`, après l'alignement temporel empirique
retenu dans le décodeur, produit les distances de variation totale suivantes :

| Nuit | TVD |
|---|---:|
| 27/10 | 0,08 % |
| 28/10 | 0,17 % |
| 01/11 | 0,22 % |

C'est une correspondance forte ; la convention exacte des bornes et
l'alignement ne sont pas documentés par le descripteur.

### Champ 3 — `inspirationTime`

Une mesure de Ti reconstruite depuis les transitions de `Breath Phase` donne
une médiane de 1,2 s sur les trois nuits. L'hypothèse d'indexation
`index = round(Ti_seconds * 10) - 3` donne une TVD de 0,64 %, 0,53 % et
0,44 %. L'axe de 0,1 s démarrant à 0,3 s est une hypothèse empiriquement
étayée, pas une borne constructeur confirmée.

### Champ 18 — `mandatoryBreathingFrequency`

Sa somme est égale au champ 8 et sa longueur égale celle du champ 2.
La reconstruction depuis `Frequency` restreint aux cycles contrôlés donne
une TVD de 0,45 %, 0,57 % et 0,17 %. L'association à la fréquence des cycles
contrôlés est fortement étayée ; l'axe exact reste empirique.

### Champs 5 et 6 — `epap` et `ipap`

Sur les trois nuits, les observations sont exclusivement dans la case 14 pour
`epap` et la case 26 pour `ipap`. Les canaux WMEDF `EPAPsoll` et `IPAPsoll`
valent respectivement 7 et 17 hPa ; les deux ancrages se reconstruisent avec
une TVD de 0 %. Cela valide ces points observés, pas l'axe complet des 51 et
93 cases puisque les réglages ne varient pas dans le corpus.

### Champ 9 — `tidalVolume`

L'hypothèse d'un pas de 50 mL donne des médianes de classe de 400, 250 et
350 mL, cohérentes avec les médianes de rapport prismaTS des trois nuits.
La reconstruction depuis WMEDF `Tidal Volume` échantillonné au début de chaque
cycle donne cependant des TVD de 3,03 %, 4,05 % et 10,41 %. Le champ reste un
candidat de confiance moyenne ; les bornes exactes ne sont pas établies.

## Compteurs imbriqués `EventStatistics`

Le sous-message `EventStatistics` a 8 champs dont les noms et numéros sont
constructeur-confirmés. Quatre correspondances avec les IDs `RespEvent` XML
ont été recoupées exactement sur les trois nuits :

| Champ Protobuf | Nom constructeur | ID XML | Nature de la correspondance |
|---:|---|---:|---|
| 1 | `apneaObtructive` | 101 | Empirique, trois nuits |
| 4 | `hypopneaObstructive` | 111 | Empirique, trois nuits |
| 5 | `hypopneaCentral` | 112 | Empirique, trois nuits |
| 8 | `leakageEnd` | 330 | Empirique, trois nuits |

Les autres compteurs sont préservés sans association XML. Le schéma Protobuf
ne définit pas la signification des IDs de `RespEvent`.

## Limites restantes

Le schéma constructeur résout les noms des champs, pas leurs détails
statistiques. Il reste à établir avec des données ou artefacts supplémentaires :

- les bornes, unités et centres de classes pour les 13 histogrammes ;
- les règles exactes de calcul et d'échantillonnage des histogrammes ;
- l'association physique détaillée de `leakage` à un type de fuite ;
- les axes des champs `minuteVolume`, `inspirationTimeRelative`,
  `exspirationTime`, `spO2`, `heartRate` et `rsbi` ;
- les unités des durées et compteurs scalaires autres que celles validées
  empiriquement.

Le code ne transforme pas ces champs en mesures physiques sans preuve.
Tous les champs inconnus et les effectifs bruts restent disponibles dans
`statistic.json`.

## Reproductibilité

- Version du décodeur : 0.2.0.
- Tests automatisés : 18 réussis dans cet environnement, avec les trois archives de référence montées. Les tests de corpus sont ignorés automatiquement si ces archives ne sont pas disponibles.
- Corpus : 27/10/2026, 28/10/2026 et 01/11/2026.
- Inventaire histogrammes : `breath_cycle_validation.histogram_analysis`.
- Schéma extrait : `schemas/statistic.proto`.
