# worker-wmedf 0.3.1

Décodeur des données Löwenstein prisma VENT WMEDF et exporteur des sessions Pomptrack.

## Contrat d'export 0.3.1

Le CLI et l'API utilisent le même moteur dans `wmedf.exporter`. À fichiers sources identiques, ils produisent le même contenu de session et le même `manifest.json`.

```text
header.json
summary.json
signals.csv                         # export historique, conservé
signals.parquet                     # export historique, conservé
native/
  signals_native_10hz.parquet       # une sortie par fréquence native présente
  signals_native_1hz.parquet
aligned/
  signals_aligned_10hz.parquet      # toutes les voies, Debug compris
statistic.json                      # si statistic.proto est fourni
events.json                         # si events.xml est fourni
events.csv                          # si events.xml est fourni
README.txt
manifest.json
```

Les chemins 10 Hz / 1 Hz ci-dessus correspondent aux fréquences présentes dans les sessions visées ; les noms sont calculés à partir des fréquences réellement détectées.

- Les exports `native/` contiennent les valeurs physiques calibrées, les échantillons numériques décodés, `__is_valid` par échantillon et `__has_valid_samples` par voie.
- `__is_valid` décrit la validité de l'échantillon courant après filtrage propre au signal. `__has_valid_samples` est un indicateur de session répété sur chaque ligne : il vaut `true` si au moins un échantillon physique valide existe pour cette voie dans la session. Il ne prouve pas une capacité matérielle.
- `summary.json` et `manifest.json` exposent pour chaque signal le statut `available` ou `no_valid_samples`, le nombre d'échantillons valides, le nombre total et le ratio.
- L'export `aligned/` conserve toutes les voies, y compris les cinq canaux Debug. Les voies de fréquence inférieure sont répétées pour l'alignement et portent `__is_carried_forward` et `__sample_age_ms`, ainsi que `__has_valid_samples`.
- Les sorties historiques CSV/Parquet conservent le comportement de `signals_to_frame` ; les voies Debug n'y sont pas ajoutées par défaut.
- Les horodatages restent naïfs, sans fuseau horaire inventé.
- Le `session_id` est le SHA-256 du WMEDF source. Les SHA-256 et tailles des sources et fichiers exportés sont inscrits dans le manifeste. Le manifeste ne contient pas son propre hash, pour éviter une référence circulaire.
- Les fichiers bruts ne sont jamais modifiés par le décodeur.

`statistic.py` préserve les champs protobuf inconnus et distingue les noms/champs confirmés par le descripteur des interprétations empiriques documentées dans les validateurs.

## Utilisation du CLI

Après installation du package :

```bash
wmedf-decode session.wmedf --out ./export
```

Avec les fichiers complémentaires :

```bash
wmedf-decode session.wmedf \
  --events events.xml \
  --therapy-log therapy.log \
  --statistic statistic.proto \
  --out ./export \
  --zip
```

`--zip` crée `./export.zip` à côté du répertoire d'export. `--zip-path /chemin/export.zip` permet de choisir explicitement le chemin de l'archive.

Pour lancer le module sans installer le script :

```bash
python -m wmedf.cli session.wmedf --out ./export
```

## API HTTP

- `GET /health`
- `GET /readyz`
- `POST /v1/decode` avec les champs multipart `wmedf` (obligatoire), `events`, `therapy_log` et `statistic_proto` (facultatifs).

L'API renvoie une archive ZIP contenant les mêmes fichiers que le CLI. Les limites de taille des fichiers et de concurrence sont configurables par les variables `WMEDF_MAX_REQUEST_BYTES`, `WMEDF_MAX_WMEDF_BYTES`, `WMEDF_MAX_XML_BYTES`, `WMEDF_MAX_LOG_BYTES`, `WMEDF_MAX_STATISTIC_BYTES` et `WMEDF_MAX_CONCURRENT_DECODES`.

## Construction Docker

Le `Dockerfile` construit les wheels depuis `pyproject.toml`. Il n'a pas besoin d'un `requirements.txt` séparé. L'image d'exécution installe les dépendances déclarées par le projet et lance Uvicorn en utilisateur non-root.

```bash
docker build -t worker-wmedf:0.3.1 .
```

## Tests

```bash
python -m pip install -e '.[test]'
python -m pytest -q
```

Les tests d'export ZIP réels nécessitent les dépendances du projet, notamment PyArrow.

## Données sensibles

Les en-têtes WMEDF peuvent conserver des champs patient/enregistrement. Les archives produites sont donc des données de santé sensibles et doivent être protégées comme les sources. Ce logiciel est un outil d'extraction et de validation de données, pas un dispositif médical ni un outil de diagnostic.
