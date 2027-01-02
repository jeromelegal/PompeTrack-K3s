# worker-wmedf-fhir

Worker d'ingestion qui transforme les ZIP du bucket MinIO `raw-wmedf` en ressources FHIR R4. Il appelle le décodeur existant `worker-wmedf`, conserve le ZIP d'origine et l'export décodé (dont les fichiers Parquet) dans MinIO, puis déplace l'entrée traitée vers `processed-fhir`.

## Ressources FHIR créées

- `Device`: créé conditionnellement à partir de `device.xml` avec son numéro de série; un `MEDPLUM_DEVICE_ID_VNI` configuré est utilisé tel quel.
- `DocumentReference`: SHA-256 du ZIP source, titre, taille et URL stable vers le ZIP d'origine et l'export décodé conservés dans MinIO.
- `DeviceUseStatement`: identifiant égal au SHA-256 du WMEDF. `timingPeriod` reprend les bornes UTC de `therapy.log`; les bornes de couverture WMEDF restent dans des extensions `valueString` et la durée dans une extension numérique. `recordedOn` conserve l'heure de création de la déclaration.
- `Observation`: IAH et SEL calculés, compteurs de cycles seulement quand le décodeur valide leur association à la session, statistiques min/médiane/P95/max pour Airway Pressure, Patient Flow, Online Volume, Leakage Flow, Tidal Volume, Minute Volume et Frequency, puis une observation par événement XML.
- `CodeSystem`: vocabulaires locaux Pompetrack pour les indicateurs, événements et types de document WMEDF, créés conditionnellement par URL et version de mapping.
- `Provenance`: une ressource par session et version des composants, retrouvée par sa cible et ses extensions de version pour rester idempotente sans dépendre de `updateCreate`.

Les séries brutes, les voies Debug, SpO2 et Pulse Rate ne sont pas importées comme mesures. Un signal sans échantillon physique valide n'est pas publié. Les codes WMEDF inconnus restent des identifiants fabricant sans interprétation. Les statistiques protobuf historiques ne sont pas importées comme mesures quotidiennes dans cette première version.

## Idempotence et reprise

Les ressources portant un identifiant métier utilisent `If-None-Exist`. Les `CodeSystem` sont créés conditionnellement avec un identifiant qui comprend leur URL canonique et la version du mapping; les versions antérieures sont donc conservées. Les `Provenance` sont recherchées par cible et versions avant création. L'export décodé porte une clé dérivée des empreintes SHA-256 de la source et de l'export, ce qui évite les doublons lors d'une reprise. Les entrées ne sont déplacées vers `processed-fhir` qu'après la création/récupération des ressources et de la Provenance. Une relance reprend donc les entrées encore présentes dans `raw-wmedf` sans recréer les ressources déjà identifiées.

Avant la première écriture, le worker lit `/fhir/R4/metadata` et vérifie que l'instance Medplum annonce les ressources et interactions conditionnelles requises.

## Configuration

Variables principales :

- `MEDPLUM_PATIENT_ID` : patient existant requis.
- `MEDPLUM_DEVICE_ID_VNI` : facultatif; sans cette valeur, le worker crée/récupère le Device par le numéro de série de `device.xml`.
- `MEDPLUM_BASE_URL`, `MEDPLUM_TOKEN_ENDPOINT`, `MEDPLUM_SCOPE` : accès OAuth2/FHIR Medplum.
- fichiers secrets montés : `/var/run/secrets/MEDPLUM_CLIENT_ID` et `/var/run/secrets/MEDPLUM_CLIENT_SECRET`.
- `BASE_URL_MINIO_API` : défaut `http://ingestion`.
- `WMEDF_DECODER_URL` : défaut `http://worker-wmedf.pompetrack-core.svc.cluster.local:8000/v1/decode`.
- `WMEDF_BUCKET_RAW` / `WMEDF_BUCKET_PROCESSED` : défaut `raw-wmedf` / `processed-fhir`.
- `MINIO_OBJECT_URL_TEMPLATE` : URL stable incluse dans l'Attachment; valeurs disponibles `{bucket}`, `{object_name}` et `{object_id}`. Le défaut cible la route authentifiée `ingestion/download`; les consommateurs FHIR doivent donc disposer d'un proxy ou d'une autorisation de téléchargement adaptée, car leur jeton Medplum seul ne donne pas accès à MinIO.
- `TOKEN_AUDIENCE_AIRFLOW_FILE` : audience du JWT appelant `/run/wmedf`.

Le endpoint `GET /run/wmedf` exige le scope `airflow:wmedf`. `GET /healthz` et `/metrics` servent à l'exploitation. Le worker vérifie le CapabilityStatement avant toute écriture et s'arrête si l'instance n'annonce pas les créations conditionnelles et recherches nécessaires, ou les interactions de création requises.

Le worker utilise un ClientApplication distinct du décodeur WMEDF. Ses scopes FHIR ne couvrent que `Patient`, `Device`, `DocumentReference`, `DeviceUseStatement`, `Observation`, `CodeSystem`, `Provenance` et `CapabilityStatement`. Le scope MinIO `wmedf:fhir` est limité dans l'API ingestion à la lecture de `raw-wmedf`, au déplacement vers `processed-fhir` et aux exports `wmedf-decoded-*.zip`; les autres clients qui utilisent `object:list`, `download:object`, `object:move` ou `ingest:generic` gardent leur comportement existant.

## Tests unitaires

Depuis ce dossier, installe les dépendances de test puis lance `python -m pytest` :

```bash
python -m pip install -r requirements-test.txt
python -m pytest
```

Les tests couvrent le décodage des archives ZIP, le mapping FHIR, la reprise/idempotence, le client Medplum et l'upload MinIO simulé. Ils n'ont besoin ni d'un serveur Medplum ni d'un bucket MinIO.

## Données temporaires

Chaque ZIP est traité dans un répertoire temporaire isolé supprimé en fin de traitement. Les archives sont lues sans `extractall()`; les chemins traversants, liens symboliques, archives trop volumineuses et sessions contenant plusieurs WMEDF sont rejetés. Le `.dockerignore` exclut `zip/`, `temp/`, tous les WMEDF et tous les ZIP du contexte Docker.

## Limites du mapping

Les codes d'observation et d'événement sont des codes locaux Pompetrack, pas des codes LOINC. L'IAH/SEL est un calcul WMEDF indépendant du rapport du fabricant. L'agrégat Leakage Flow est conservé comme résumé de signal avec une note de validation, car son écart avec le rapport fabricant reste documenté. Les timestamps WMEDF naïfs ne reçoivent pas de fuseau inventé.
