# Schéma Protobuf du prisma VENT — provenance et correspondances

## Source du descripteur

Le schéma a été extrait du `FileDescriptorProto` embarqué dans le fichier
`MCC.P32StatisticReader.dll` fourni dans l'archive d'analyse prismaTS/DCM 6.3.0.
Le nom de fichier du descripteur est `statistic.proto` et son package est
`statisticFileFormat`.

SHA-256 du binaire analysé :

```text
317c344532af27d36982f76d341afcfba562b83aba38474cd19c428c021c74d1
```

La déclaration `syntax` est absente du descripteur ; le format Protobuf
retient alors proto2 par défaut. Les labels requis, optionnels et répétés
sont ceux lus dans le descripteur. Le fichier texte livré dans
[`../schemas/statistic.proto`](../schemas/statistic.proto) est une
reconstruction lisible de ces définitions ; ce n'est pas un fichier `.proto`
source retrouvé tel quel dans l'installation du fabricant.

## Structure des messages

### `StatisticFile`

| Champ | Nom | Type | Cardinalité |
|---:|---|---|---|
| 1 | `version` | string | required |
| 2 | `statisticExchange` | StatisticExchange | repeated |
| 3 | `statisticInfobox` | StatisticInfobox | optional |
| 4 | `blowerUsingTime` | uint32 | optional |
| 5 | `deviceUsingTime` | uint32 | optional |

### `StatisticInfobox`

| Champ | Nom | Type | Cardinalité |
|---:|---|---|---|
| 1 | `Parameter` | string | required |
| 2 | `DeviceType` | string | required |
| 3 | `Version` | string | required |

Dans les exports examinés, `Parameter` est une chaîne qui contient un objet
JSON de configuration. Cette propriété du contenu observé est distincte du
type Protobuf `string` défini dans le descripteur.

### `StatisticExchange`

| Champ | Nom | Type | Cardinalité |
|---:|---|---|---|
| 1 | `startDateTime` | uint32 | required |
| 2 | `therapyCommonDuration` | uint32 | required |
| 3 | `therapyWithHumidifierDuration` | uint32 | required |
| 4 | `therapyDurationInProgram` | uint32 | repeated |
| 5 | `therapyDurationInMode` | uint32 | repeated |
| 6 | `therapyDurationWithHumidifierInProgram` | uint32 | repeated |
| 7 | `therapyDurationWithHumidifierInMode` | uint32 | repeated |
| 8 | `programStatistics` | StatisticsPerProgram | repeated |

### `StatisticsPerProgram`

| Champ | Nom | Type | Cardinalité |
|---:|---|---|---|
| 1 | `minuteVolume` | uint32 | repeated |
| 2 | `breathingFrequency` | uint32 | repeated |
| 3 | `inspirationTime` | uint32 | repeated |
| 4 | `leakage` | uint32 | repeated |
| 5 | `epap` | uint32 | repeated |
| 6 | `ipap` | uint32 | repeated |
| 7 | `totalBreathCount` | uint32 | optional |
| 8 | `mandatoryBreathCount` | uint32 | optional |
| 9 | `tidalVolume` | uint32 | repeated |
| 10 | `inspirationTimeRelative` | uint32 | repeated |
| 11 | `spO2` | uint32 | repeated |
| 12 | `durationLeakageHigh` | uint32 | optional |
| 13 | `heartRate` | uint32 | repeated |
| 14 | `durationSoftStart` | uint32 | optional |
| 15 | `durationSoftStop` | uint32 | optional |
| 16 | `airTrapBreathCount` | uint32 | optional |
| 17 | `exspirationTime` | uint32 | repeated |
| 18 | `mandatoryBreathingFrequency` | uint32 | repeated |
| 19 | `eventStatistics` | EventStatistics | optional |
| 20 | `tiMinInspirationCount` | uint32 | optional |
| 21 | `tiMaxInspirationCount` | uint32 | optional |
| 22 | `timedExspirationCount` | uint32 | optional |
| 23 | `spontanExspirationCount` | uint32 | optional |
| 24 | `ineffectiveEffortCount` | uint32 | optional |
| 25 | `shortTriggerDelayCount` | uint32 | optional |
| 26 | `durationArtefact` | uint32 | optional |
| 27 | `rsbi` | uint32 | repeated |
| 28 | `durationMaskOff` | uint32 | optional |

### `EventStatistics`

| Champ | Nom | Type | Cardinalité |
|---:|---|---|---|
| 1 | `apneaObtructive` | uint32 | optional |
| 2 | `apneaUnclassifiedLeak` | uint32 | optional |
| 3 | `apneaUnclassifiedPressure` | uint32 | optional |
| 4 | `hypopneaObstructive` | uint32 | optional |
| 5 | `hypopneaCentral` | uint32 | optional |
| 6 | `hypopneaUnclassifiedLeak` | uint32 | optional |
| 7 | `earlyCyclings` | uint32 | optional |
| 8 | `leakageEnd` | uint32 | optional |

## Ce que le descripteur ne décrit pas

Il fixe les noms, numéros, types et cardinalités. Il ne fixe pas :

- la signification des unités ou échelles des compteurs/durées ;
- les limites et centres de classes des histogrammes ;
- les traitements d'échantillons, règles d'arrondi ou fenêtres d'agrégation ;
- le dictionnaire des IDs d'événements du fichier XML.

Les correspondances du sous-message `EventStatistics` aux événements XML
101, 111, 112 et 330 sont testées sur trois séances, mais restent des
associations empiriques. Les axes des champs d'histogramme 2, 3 et 18 ont
aussi une forte validation empirique ; elles ne sont pas encodées dans le
schéma Protobuf.
