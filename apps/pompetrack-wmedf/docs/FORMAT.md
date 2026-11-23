# Format WMEDF observé sur prisma VENT40

## En-tête

Le fichier fourni utilise une structure EDF à 29 signaux : en-tête fixe de 256 octets, puis 256 octets de métadonnées par signal, soit 7 680 octets.

## Particularité WMEDF

Le champ `reserved` de chaque signal contient `#1` ou `#2` :

- `#1` : échantillons 8 bits (1 octet par échantillon). Ils sont non signés si `digital_min >= 0`, et signés en complément à deux si `digital_min < 0` (règle du lecteur OSCAR).
- `#2` : échantillons 16 bits signés little-endian (2 octets par échantillon).

Le mélange des deux largeurs explique les 206 octets par enregistrement dans les fichiers d'exemple : la somme des nombres d'échantillons pondérés par leur largeur vaut 206, alors que le calcul naïf EDF tout-16-bits donnerait 238.

## Échantillons physiologiques invalides

Conformément au lecteur OSCAR, les valeurs hors plage des canaux `SpO2 Value` (1–100) et `Pulse Rate` (25–250) sont converties en lacunes (`NaN`), et non conservées comme mesures.

## Échelle physique

Pour chaque canal, le décodage applique la transformation linéaire EDF :

`phys = (digital - digital_min) * (physical_max - physical_min) / (digital_max - digital_min) + physical_min`

## Signaux

Le fichier observé comporte 29 canaux. Cinq canaux principaux sont à 10 Hz (Airway Pressure, Patient Flow, Online Volume, Breath Phase, Phase Trigger), ainsi que cinq canaux de diagnostic suffixés `Dbg`. Les autres canaux sont à 1 Hz.

## Événements

Le XML VENT reçu utilise des éléments `RespEvent` avec les attributs `time`, `id`, `event` (`begin`/`end`) et `Strength`. Le décodeur associe les paires début/fin et conserve les IDs sans leur attribuer une signification clinique non validée.

## Limites connues

- Les statistiques propriétaires prismaTS peuvent utiliser des fenêtres, filtres ou méthodes de calcul différents des percentiles simples du signal.
- La fuite médiane extraite du canal `Leakage Flow` (17,2 L/min dans l'échantillon analysé) ne correspond pas à la valeur de 25 L/min du rapport. Ce point reste à investiguer ; aucun indicateur de fuite n'est déclaré validé.
- L'IAH et le SEL sont maintenant calculés à partir des événements XML appariés, avec la durée de couverture WMEDF comme dénominateur. Ces taux sont des estimations indépendantes ; prismaTS peut utiliser une durée ou des règles de calcul différentes.
- Les dates de nuit clinique peuvent différer de la date civile de début du fichier lorsqu'une session commence après minuit. Le timestamp exact du fichier est conservé.

## Session boundaries and event pairing (v0.1.2)

The WMEDF sample coverage is authoritative for waveform timestamps:
`recorded_start_datetime`, `recorded_end_datetime`, and
`recorded_duration_seconds` are derived from the EDF header and record count.
The decoder does not extend or trim waveform arrays to match device logs.

When the respiratory event XML is supplied, its `<start time="..."/>` offset
is also exposed as `event_xml_start_datetime`. This is an independent wall-clock
anchor for respiratory event timestamps.

When the device `logs/therapy.log` is supplied, the decoder looks for the
`Starting storing EDF in file: .../<filename>` entry matching the WMEDF basename
and the following `Stop storing of EDF signals` entry. It reports the device
start/end and duration plus differences from WMEDF coverage. These are
cross-checks only; no synthetic samples are generated. CLI option:
`--therapy-log path/to/logs/therapy.log`. The API accepts an optional
`therapy_log` upload alongside `wmedf` and `events`.

Respiratory event begin/end records are paired FIFO by event ID, matching
OSCAR's behavior. Strength is retained from the begin record; it is not used
as part of the pairing key.


## Event-derived indices (v0.1.3)

The decoder exposes `summary.event_summary` when an event XML is supplied.
It counts paired events only and reports the denominator explicitly as
`recorded_wmedf_coverage`. AHI includes event IDs 101, 102, 103, 105, 111,
and 112, following the OSCAR prisma VENT event mapping. Movement event 106
is excluded. SEL uses event ID 330 and is reported separately. The raw event
list and per-ID counts remain available for audit.

These values are not substituted for the manufacturer's prismaTS statistics.
They are independently calculated from the exported event XML and WMEDF
recording duration.

## prisma `statistic.proto` — schéma extrait du binaire constructeur

L'analyse de `MCC.P32StatisticReader.dll`, fourni avec les bibliothèques
prismaTS/DCM 6.3.0, a permis d'extraire le `FileDescriptorProto` incorporé
pour `statistic.proto`. Les noms, numéros, types et cardinalités ci-dessous
sont donc issus du descripteur compilé du logiciel constructeur, et non
inférés à partir des distributions de données. Le fichier `.proto` reconstruit
est livré dans [`schemas/statistic.proto`](../schemas/statistic.proto) et la
provenance est détaillée dans [PROTOBUF_SCHEMA.md](PROTOBUF_SCHEMA.md).

### Enveloppe

| Message | Champ | Nom constructeur | Type / cardinalité |
|---|---:|---|---|
| `StatisticFile` | 1 | `version` | string requis |
| `StatisticFile` | 2 | `statisticExchange` | `StatisticExchange` répété |
| `StatisticFile` | 3 | `statisticInfobox` | `StatisticInfobox` optionnel |
| `StatisticFile` | 4 | `blowerUsingTime` | uint32 optionnel |
| `StatisticFile` | 5 | `deviceUsingTime` | uint32 optionnel |
| `StatisticExchange` | 1 | `startDateTime` | uint32 requis |
| `StatisticExchange` | 2 | `therapyCommonDuration` | uint32 requis |
| `StatisticExchange` | 3 | `therapyWithHumidifierDuration` | uint32 requis |
| `StatisticExchange` | 4–7 | durées par programme/mode | uint32 répétés |
| `StatisticExchange` | 8 | `programStatistics` | `StatisticsPerProgram` répété |

`StatisticInfobox` contient trois chaînes requises : `Parameter`, `DeviceType`
et `Version`. Dans les trois exports testés, `Parameter` contient lui-même
un document JSON de configuration ; le décodeur conserve cette chaîne et
expose aussi son interprétation sous `configuration_json` lorsqu'elle est
valide.

### Champs de `StatisticsPerProgram`

| Champ | Nom constructeur | Type / cardinalité | Analyse complémentaire |
|---:|---|---|---|
| 1 | `minuteVolume` | uint32 répété | Axe/unité inconnus |
| 2 | `breathingFrequency` | uint32 répété | Fréquence respiratoire ; axe empirique fortement recoupé |
| 3 | `inspirationTime` | uint32 répété | Temps inspiratoire ; axe empirique fortement recoupé |
| 4 | `leakage` | uint32 répété | Sous-type, unité et axe non établis |
| 5 | `epap` | uint32 répété | Ancrage observé : 7 hPa en case 14 |
| 6 | `ipap` | uint32 répété | Ancrage observé : 17 hPa en case 26 |
| 7 | `totalBreathCount` | uint32 optionnel | Compteur total de cycles recoupé avec `Breath Phase` |
| 8 | `mandatoryBreathCount` | uint32 optionnel | Compteur de cycles contrôlés recoupé avec WMEDF |
| 9 | `tidalVolume` | uint32 répété | Candidat volume courant, axe 50 mL hypothétique |
| 10 | `inspirationTimeRelative` | uint32 répété | Axe/unité non établis |
| 11 | `spO2` | uint32 répété | Tableau nul sur les trois nuits de référence |
| 12 | `durationLeakageHigh` | uint32 optionnel | Nom constructeur confirmé ; unité/règle non établies |
| 13 | `heartRate` | uint32 répété | Tableau nul sur les trois nuits de référence |
| 14 | `durationSoftStart` | uint32 optionnel | Nom constructeur confirmé ; unité/règle non établies |
| 15 | `durationSoftStop` | uint32 optionnel | Nom constructeur confirmé ; unité/règle non établies |
| 16 | `airTrapBreathCount` | uint32 optionnel | Nom constructeur confirmé |
| 17 | `exspirationTime` | uint32 répété | Orthographe du descripteur conservée ; axe non établi |
| 18 | `mandatoryBreathingFrequency` | uint32 répété | Population des cycles contrôlés confirmée ; axe empirique |
| 19 | `eventStatistics` | `EventStatistics` optionnel | Sous-compteurs décrits ci-dessous |
| 20 | `tiMinInspirationCount` | uint32 optionnel | Nom constructeur confirmé |
| 21 | `tiMaxInspirationCount` | uint32 optionnel | Nom constructeur confirmé |
| 22 | `timedExspirationCount` | uint32 optionnel | Nom constructeur confirmé |
| 23 | `spontanExspirationCount` | uint32 optionnel | Nom constructeur confirmé |
| 24 | `ineffectiveEffortCount` | uint32 optionnel | Nom constructeur confirmé |
| 25 | `shortTriggerDelayCount` | uint32 optionnel | Nom constructeur confirmé |
| 26 | `durationArtefact` | uint32 optionnel | Nom constructeur confirmé |
| 27 | `rsbi` | uint32 répété | Axe/unité non établis |
| 28 | `durationMaskOff` | uint32 optionnel | Nom constructeur confirmé |

Les 13 champs répétés de `uint32` observés comme histogrammes sont les champs
1, 2, 3, 4, 5, 6, 9, 10, 11, 13, 17, 18 et 27. Le décodeur applique la
cardinalité du schéma plutôt qu'une heuristique sur la longueur : un tableau
répété d'une seule valeur reste donc traité comme un histogramme.

### Sous-message `EventStatistics`

| Champ | Nom constructeur | Type / cardinalité | Association XML |
|---:|---|---|---|
| 1 | `apneaObtructive` | uint32 optionnel | ID 101, association empirique recoupée |
| 2 | `apneaUnclassifiedLeak` | uint32 optionnel | Non associée |
| 3 | `apneaUnclassifiedPressure` | uint32 optionnel | Non associée |
| 4 | `hypopneaObstructive` | uint32 optionnel | ID 111, association empirique recoupée |
| 5 | `hypopneaCentral` | uint32 optionnel | ID 112, association empirique recoupée |
| 6 | `hypopneaUnclassifiedLeak` | uint32 optionnel | Non associée |
| 7 | `earlyCyclings` | uint32 optionnel | Non associée |
| 8 | `leakageEnd` | uint32 optionnel | ID 330, association empirique recoupée |

Le nom et le numéro des sous-champs sont constructeur-confirmés. En revanche,
les associations aux `RespEvent` XML 101, 111, 112 et 330 ont été validées par
comparaison sur trois sessions : l'espace de noms des IDs XML ne figure pas
dans le descripteur Protobuf.

### Coordonnées des histogrammes : limite distincte du schéma

Le descripteur récupéré ne contient ni bornes, ni centres de classes, ni unités
physiques, ni formule d'agrégation. Le nom `leakage`, par exemple, ne permet
pas à lui seul de conclure qu'il s'agit de fuite non intentionnelle. De même,
les axes de fréquence et de temps inspiratoire décrits comme empiriques dans
le catalogue restent des hypothèses très fortement recoupées, pas une
spécification de bornes constructeur. L'ancien candidat Ti/T associé au
champ 17 est retiré : le champ 17 est explicitement nommé `exspirationTime`.

Les validations des trois nuits (27/10, 28/10 et 01/11/2026), ainsi que les
écarts de reconstruction, sont décrits dans
[HISTOGRAM_INVESTIGATION.md](HISTOGRAM_INVESTIGATION.md) et
[VALIDATION.md](../VALIDATION.md). Le code conserve les effectifs bruts et
n'expose les coordonnées que lorsqu'une hypothèse a été clairement qualifiée.
