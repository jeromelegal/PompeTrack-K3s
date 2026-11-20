# Repères — outils de santé mentale

Repères est une application web de réflexion et de dépistage, déployée dans le cluster PompeTrack K3s. Elle propose trois parcours accessibles depuis son menu : un carnet de besoins, le GAD-7 et le PHQ-9.

## Accès et déploiement

Dans le cluster, ouvrir <http://mental-health.lan> ou <http://192.168.2.88.nip.io>. L’accès passe par Traefik et le middleware LAN du namespace `pompetrack-core`.

L’image est construite depuis `apps/mental-health` et déployée par le chart `deploy/charts/pompetrack-core`. Après modification du code, reconstruire et publier `registry.phylcero.fr/garth/pompetrack/mental-health:latest`, puis appliquer la mise à jour du chart :

```bash
docker build -t registry.phylcero.fr/garth/pompetrack/mental-health:latest apps/mental-health
docker push registry.phylcero.fr/garth/pompetrack/mental-health:latest
./deploy/apply_pompetrack-core.sh
```

Le serveur HTTP écoute sur le port 8000. Dans le cluster, il envoie les demandes d’analyse à `agent-backend` et utilise un client Medplum ainsi que l’API d’ingestion pour les envois explicites.

## Parcours disponibles

### Carnet de besoins

Le carnet comprend dix questions de réflexion sur l’humeur, l’énergie, le repos, les relations, les pensées et les besoins du moment. Pour chaque question, on peut écrire une réponse, choisir plusieurs cartes parmi le catalogue, indiquer leur intensité (« Un peu », « Moyen », « Beaucoup ») et noter pourquoi elles font écho. Une synthèse permet de revoir les réponses, de les imprimer, de télécharger un JSON ou de démarrer un nouveau carnet.

L’analyse facultative de la synthèse envoie les réponses et les cartes sélectionnées au service `agent-backend`. Le texte généré s’affiche dans la page et n’est pas ajouté au carnet par l’interface.

### Questionnaires GAD-7 et PHQ-9

- **GAD-7** : 7 questions sur les symptômes d’anxiété au cours des deux dernières semaines, score indicatif sur 21.
- **PHQ-9** : 9 questions sur les symptômes dépressifs sur la même période, score indicatif sur 27. Une réponse positive à la question sur les pensées de mort ou d’automutilation affiche un message d’orientation vers les urgences et, en France, le 3114.

Les réponses sont conservées dans le stockage local du navigateur. Le score s’affiche après réponse à toutes les questions. Chaque résultat complet peut être téléchargé en JSON ou envoyé explicitement à l’ingestion pour son traitement dans Medplum.

Ces outils donnent des repères de dépistage ; ils ne posent pas de diagnostic et ne remplacent pas l’évaluation d’un·e professionnel·le de santé.

## Données et flux

Le carnet en cours et les réponses aux questionnaires sont enregistrés dans le `localStorage` du navigateur. « Effacer mes réponses » permet de supprimer les données du carnet dans ce navigateur. Les questionnaires et le carnet sont envoyés au serveur uniquement lors d’une action explicite d’envoi ; l’analyse du carnet est également déclenchée à la demande.

Flux d’envoi des questionnaires et du carnet :

```text
Navigateur
  -> mental-health (/api/upload-mental-health)
  -> ingestion du cluster
  -> MinIO, bucket raw-mental-health
  -> DAG Airflow mental_health_minio_watch_and_run
  -> worker-fhir
  -> ressources FHIR dans Medplum
```

Pour l’analyse du carnet, le serveur appelle `agent-backend` dans le namespace `llm-agent`. Les détails de l’inférence dépendent de la configuration de ce service.

Les données de santé sont sensibles. L’application n’ajoute pas de chiffrement au stockage local du navigateur ; utiliser un appareil et un profil auxquels seul l’utilisateur a accès. L’interface est servie en HTTP sur le réseau LAN et doit rester sur un réseau de confiance.

## Cartes et fichiers

- `app.js`, `index.html`, `styles.css` : interface et parcours.
- `data/cards.json` et `assets/cards/` : catalogue et vignettes des cartes.
- `cartes/` : cartes originales au format PDF.
- `server.py` et `libs/` : endpoints d’analyse et d’envoi à l’ingestion, clients Medplum/MinIO.
- `9_regles.pdf` : ressource complémentaire fournie avec l’application.
