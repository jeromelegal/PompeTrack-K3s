# Changements — worker-wmedf 0.3.0

## Corrections et améliorations

- Unification des exports CLI et API dans `wmedf.exporter` : mêmes fichiers, noms, contenus, métadonnées et manifeste.
- Ajout au CLI des exports Parquet natifs par fréquence, de l'export aligné, du manifeste SHA-256, du résumé et des exports événements/statistiques optionnels.
- Conservation du format historique `pomptrack-wmedf-session-export` dans le manifeste pour limiter les ruptures avec les consommateurs existants.
- Conservation des fichiers `signals.csv` et `signals.parquet` avec la logique historique. Les voies Debug restent disponibles dans `native/` et `aligned/`.
- Validation renforcée du header : nombre de voies, longueur du header, labels vides/dupliqués, plages physiques/numériques, largeur des échantillons, nombre d'échantillons par record, durée, nombre de records et taille du fichier.
- Validation des clés et longueurs de tableaux avant construction des Parquet.
- Passage de `sample_index_in_record` en int32 pour éviter le débordement int16 sur les records longs.
- Construction des DataFrames en une seule passe pour limiter la fragmentation et la consommation mémoire.
- Libération explicite des DataFrames exportés quand ils ne sont plus nécessaires.
- Vérification des horodatages d'événements et rejet des valeurs manquantes/non finies.
- Limitation des varints protobuf à 64 bits.
- Manifeste enrichi avec les noms originaux des fichiers sources, les tailles, les checksums, les colonnes exportées et les informations de calibration.
- CSV d'événements avec colonnes stables, même lorsqu'aucun événement n'est présent.
- Dockerfile autonome basé sur `pyproject.toml`, sans dépendance implicite à un `requirements.txt`.
- Tests unitaires, tests du contrat CLI/API et test de l'endpoint HTTP.

## Compatibilité

- La version de package et de service reste `0.3.0`.
- `signals_to_frame` conserve son comportement historique ; les exports CSV/Parquet hérités continuent de l'utiliser.
- Le CLI ne propose plus `--include-debug`, car cette option rendait son export historique différent de celui de l'API. Les voies Debug sont incluses dans les exports natifs et alignés.
- L'API continue de répondre par une archive ZIP. Le CLI écrit le même arbre de fichiers dans `--out` et peut également produire un ZIP avec `--zip` ou `--zip-path`.
