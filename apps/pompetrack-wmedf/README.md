# Pomptrack WMEDF decoder

Microservice Python/API pour décoder les exports WMEDF du Löwenstein prisma
VENT40. Le package lit les signaux mixtes 8/16 bits, les événements XML et
l'export Protobuf `statistic.proto`. La version 0.2.1 expose une API stateless
qui renvoie une archive ZIP en réponse HTTP, prête à être stockée par le service
d'ingestion Pomptrack.

La structure Protobuf de `statistic.proto` a été reconstruite à partir du
descripteur intégré dans la DLL constructeur fournie pour prismaTS DCM 6.3.0.
Voir [FORMAT.md](docs/FORMAT.md), [PROTOBUF_SCHEMA.md](docs/PROTOBUF_SCHEMA.md),
[HISTOGRAM_INVESTIGATION.md](docs/HISTOGRAM_INVESTIGATION.md) et
[VALIDATION.md](VALIDATION.md).

## Installation Python

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e .
```

## CLI

```bash
wmedf-decode /path/to/0001.wmedf \
  --events /path/to/event_0001.xml \
  --therapy-log /path/to/therapy.log \
  --statistic /path/to/statistic.proto \
  --out ./output
```

Le CLI produit `header.json`, `summary.json`, `signals.csv`, `signals.parquet`
(si PyArrow est installé), `events.json` et `events.csv` (si le XML est fourni),
et `statistic.json` (si le Protobuf est fourni).

## API HTTP — version 0.2.1

`POST /v1/decode` accepte un multipart/form-data :

| Champ | Obligatoire | Extension | Taille maximale par défaut |
|---|---:|---|---:|
| `wmedf` | Oui | `.wmedf` | 256 MiB |
| `events` | Non | `.xml` | 16 MiB |
| `therapy_log` | Non | `.log` | 16 MiB |
| `statistic_proto` | Non | `.proto` | 64 MiB |

La limite totale de la requête est de 384 MiB. Ces limites sont configurables
par les variables `WMEDF_MAX_REQUEST_BYTES`, `WMEDF_MAX_WMEDF_BYTES`,
`WMEDF_MAX_XML_BYTES`, `WMEDF_MAX_LOG_BYTES` et
`WMEDF_MAX_STATISTIC_BYTES`. `WMEDF_MAX_CONCURRENT_DECODES` limite le nombre
de décodages simultanés (1 par défaut).

Exemple :

```bash
curl --fail-with-body -X POST \
  http://pomptrack-wmedf.pompetrack-core.svc.cluster.local:8000/v1/decode \
  -F 'wmedf=@./0001.wmedf' \
  -F 'events=@./event_0001.xml' \
  -F 'therapy_log=@./therapy.log' \
  -F 'statistic_proto=@./statistic.proto' \
  -o decoded-session.zip
```

La réponse est `application/zip`, avec `Cache-Control: no-store` et un nom
générique (`pomptrack-wmedf-decoded.zip`). L'archive contient :

- `header.json` : en-tête WMEDF et définition des canaux ;
- `summary.json` : synthèse et résultats de validation ;
- `signals.csv` et `signals.parquet` (si PyArrow est chargé) : signaux décodés ;
- `events.json` et `events.csv` si le XML est fourni ;
- `statistic.json` si `statistic.proto` est fourni ;
- `manifest.json` et `README.txt` : inventaire et description des fichiers.

Attention : `header.json` conserve les champs patient/enregistrement présents
dans l’en-tête WMEDF. L’archive doit être traitée comme une donnée de santé
sensible.

Le traitement est stateless : les fichiers reçus et les exports sont traités
dans un répertoire temporaire propre à la requête. Celui-ci est supprimé après
l'envoi de l'archive. Aucun volume `/output` n'est nécessaire et le service ne
communique pas directement avec MinIO : le service d'ingestion reçoit le ZIP
et décide de son stockage.

Les routes `/health` et `/readyz` fournissent les contrôles de santé. La
documentation OpenAPI interactive est désactivée dans l'image de production.

## Image et déploiement K3s

L'image est construite à partir du `Dockerfile` (sans Docker Compose) :

```bash
docker build -t <REGISTRY_GITLAB>/pompetrack-wmedf:0.2.1 .
docker push <REGISTRY_GITLAB>/pompetrack-wmedf:0.2.1
```

Remplacer ensuite l'image dans
`deploy/kubernetes/base/deployment.yaml`, puis déployer dans le namespace
existant `pompetrack-core` :

```bash
kubectl apply -k deploy/kubernetes/base
kubectl rollout status deployment/pomptrack-wmedf -n pompetrack-core
kubectl get pods,svc,networkpolicy,authorizationpolicy -n pompetrack-core
```

Le Service est `ClusterIP` uniquement. Les manifests appliquent un compte de
service sans token, un conteneur non-root, un système de fichiers racine en
lecture seule, les capacités Linux supprimées, `seccomp RuntimeDefault`, des
limites CPU/mémoire/stockage éphémère, une `NetworkPolicy` et une règle Istio
`AuthorizationPolicy`. Le Pod demande l'injection du sidecar Istio.

**À vérifier avant le premier `kubectl apply` :** le manifeste NetworkPolicy
n'autorise actuellement que les Pods du namespace `pompetrack-core`. C'est le
profil de départ prévu pour les composants Pomptrack co-localisés. Pour le
moindre privilège, ajoute ensuite un `podSelector` correspondant aux labels
réels du Deployment d'ingestion. Si le service appelant réside dans un autre
namespace, adapte conjointement la NetworkPolicy et l'AuthorizationPolicy.
Le namespace doit déjà avoir la politique mTLS STRICT de ton mesh Istio.

Le détail des manifests et des commandes est dans
[docs/KUBERNETES_DEPLOYMENT.md](docs/KUBERNETES_DEPLOYMENT.md).

## Tests

```bash
pip install -r requirements-dev.txt
PYTHONPATH=src pytest -q
```

Les tests de l'API utilisent FastAPI TestClient. Les tests de référence peuvent
utiliser le corpus complet en définissant `WMEDF_REFERENCE_ROOT` vers un dossier
contenant `27/`, `28/` et `01/` avec `0001.wmedf`, `event_0001.xml` et
`statistic.proto` dans chaque sous-dossier.

## Portée et limites

- Les noms, numéros, types Protobuf et cardinalités sont récupérés du
  `FileDescriptorProto` intégré dans la DLL constructeur. Le schéma reconstruit
  est inclus dans `schemas/statistic.proto`.
- Les compteurs de cycles et quatre compteurs d'événements ont été recoupés avec
  WMEDF/XML sur trois nuits. Les associations des sous-champs `EventStatistics`
  aux IDs XML restent empiriques.
- Le descripteur Protobuf ne fournit pas les bornes des histogrammes, les unités
  ou toutes les règles d'agrégation. Certaines correspondances sont donc
  explicitement marquées empiriques ou non résolues.
- Le décodeur extrait et valide des données ; il ne produit aucun diagnostic et
  ne recommande aucun réglage de ventilation. Ce logiciel n'est pas un
  dispositif médical.
