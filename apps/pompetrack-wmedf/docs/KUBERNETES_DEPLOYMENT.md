# Déploiement Kubernetes / K3s

## Hypothèses de déploiement

- Le namespace `pompetrack-core` existe déjà.
- Le namespace est déjà intégré à Istio et soumis à mTLS STRICT.
- Le cluster utilise Calico pour appliquer les `NetworkPolicy`.
- Le service d'ingestion qui appelle le décodeur est dans le même namespace.
- L'image est publiée dans le registre GitLab utilisé par le cluster.

Ces manifests ne créent ni namespace, ni Secret de registre, ni règle d'ingress
externe. L'API n'a pas besoin de volume persistant, de PVC, ni de credentials
MinIO : elle renvoie l'archive à l'appelant. Le ZIP contient les champs
patient/enregistrement présents dans le WMEDF ; il doit donc être traité comme
une donnée de santé sensible pendant son transport et son stockage dans MinIO.

## 1. Construire et publier l'image

Depuis la racine du projet :

```bash
docker build -t <REGISTRY_GITLAB>/pompetrack-wmedf:0.2.1 .
docker push <REGISTRY_GITLAB>/pompetrack-wmedf:0.2.1
```

Dans `deploy/kubernetes/base/deployment.yaml`, remplacer l'image d'exemple
`registry.example.com/pompetrack/pomptrack-wmedf:0.2.1` par le chemin réel du
registre GitLab. Si le cluster requiert un `imagePullSecret`, le créer dans
`pompetrack-core` et référencer son nom dans `spec.template.spec.imagePullSecrets`.
Ne jamais placer de mot de passe de registre dans le dépôt.

## 2. Vérifier puis appliquer les manifests

```bash
kubectl kustomize deploy/kubernetes/base
kubectl apply -k deploy/kubernetes/base
kubectl rollout status deployment/pomptrack-wmedf -n pompetrack-core
kubectl get deployment,pods,svc -n pompetrack-core -l app.kubernetes.io/name=pomptrack-wmedf
kubectl get networkpolicy,authorizationpolicy -n pompetrack-core
```

Le déploiement crée :

- `Deployment/pomptrack-wmedf`, une réplique ;
- `Service/pomptrack-wmedf`, de type `ClusterIP`, port TCP 8000 ;
- `ServiceAccount/pomptrack-wmedf`, sans montage automatique de token ;
- une `NetworkPolicy` ;
- une `AuthorizationPolicy` Istio.

Le pod demande explicitement un sidecar Istio. Son conteneur applicatif tourne
sous UID/GID 10001, en non-root, avec `allowPrivilegeEscalation: false`, toutes
les capabilities supprimées, `seccomp RuntimeDefault` et `readOnlyRootFilesystem`.
Seul `/tmp` est inscriptible, via un `emptyDir` limité à 1 GiB. Les répertoires
temporaires de requête sont supprimés après construction et émission du ZIP.

## 3. Règles réseau et identité du service appelant

La NetworkPolicy fournie accepte actuellement le trafic HTTP depuis le namespace
`pompetrack-core` seulement. Pour la resserrer, ajoute au même élément `from`
un `podSelector.matchLabels` qui correspond exactement aux labels réels du Pod
d'API d'ingestion, par exemple (à adapter, ne pas copier sans vérifier les
labels du Deployment) :

```yaml
from:
  - namespaceSelector:
      matchLabels:
        kubernetes.io/metadata.name: pompetrack-core
    podSelector:
      matchLabels:
        app.kubernetes.io/name: <LABEL_REEL_DU_SERVICE_INGESTION>
```

La règle Istio autorise actuellement les appels du namespace `pompetrack-core`
aux méthodes `POST /v1/decode` et `GET /health`, `GET /readyz`. Après vérification
du ServiceAccount réellement utilisé par le Deployment d'ingestion, il est
possible de réduire davantage `source.namespaces` à `source.principals`, avec
son identité SPIFFE exacte :

```text
cluster.local/ns/pompetrack-core/sa/<SERVICE_ACCOUNT_REEL>
```

Ne pas deviner le label du Pod ou le ServiceAccount : les relever dans le cluster
avec `kubectl get pod -n pompetrack-core --show-labels` et
`kubectl get deployment -n pompetrack-core -o yaml`.

L'egress de la NetworkPolicy n'autorise que DNS (UDP/TCP 53 vers `kube-system`)
et le canal xDS Istio (TCP 15012 vers `istio-system`). Le décodeur n'a aucun
besoin d'accès sortant à MinIO, PostgreSQL, Redis ou à Internet.

## 4. Appel depuis un autre Pod Pomptrack

URL interne :

```text
http://pomptrack-wmedf.pompetrack-core.svc.cluster.local:8000/v1/decode
```

Exemple multipart (les noms de fichiers sont à adapter au mécanisme d'ingestion) :

```bash
curl --fail-with-body -X POST \
  http://pomptrack-wmedf.pompetrack-core.svc.cluster.local:8000/v1/decode \
  -F 'wmedf=@/data/0001.wmedf' \
  -F 'events=@/data/event_0001.xml' \
  -F 'therapy_log=@/data/therapy.log' \
  -F 'statistic_proto=@/data/statistic.proto' \
  -o /tmp/decoded-session.zip
```

Le statut HTTP 200 renvoie `application/zip` ; le fichier est à déposer dans le
bucket MinIO voulu par le service appelant. Aucun résultat ne reste dans le
système de fichiers du décodeur après la réponse.

## 5. Contrôle opérationnel

```bash
kubectl get pods -n pompetrack-core -l app.kubernetes.io/name=pomptrack-wmedf
kubectl logs -n pompetrack-core deployment/pomptrack-wmedf -c decoder
kubectl describe networkpolicy pomptrack-wmedf -n pompetrack-core
kubectl describe authorizationpolicy pomptrack-wmedf -n pompetrack-core
```

Les endpoints `/health` et `/readyz` sont contrôlés par des probes `exec` depuis
le conteneur, ce qui évite de devoir ouvrir le port de santé aux sondes venant
du réseau du nœud.

## 6. Limites et dimensionnement

Les valeurs par défaut sont : 256 MiB pour le WMEDF, 16 MiB pour le XML, 16 MiB
pour le log, 64 MiB pour le Protobuf, 384 MiB pour la requête entière et un
seul décodage simultané. Les ressources demandées sont 250m CPU / 512 MiB RAM,
avec des limites à 2 CPU / 2 GiB. Le volume temporaire est limité à 1 GiB.

Ces valeurs couvrent les exports de référence fournis et restent configurables.
Surveille l'utilisation mémoire et le stockage éphémère lors des premiers exports
réels ; augmente-les si les séances complètes ou les volumes de signaux évoluent.
