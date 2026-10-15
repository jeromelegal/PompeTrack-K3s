# Repères — carnet de besoins

Petite application web locale pour explorer des questions autour de la dépression, choisir des cartes de besoins, indiquer leur intensité et noter pourquoi elles font écho.

## Lancer l’application

Ollama doit être lancé sur cette machine et le modèle `medgemma1.5:4b` doit y être disponible. Depuis ce dossier, lancer le serveur local de l’application :

```sh
python3 server.py
```

Puis ouvrir <http://192.168.2.189:8000> sur cet ordinateur ou depuis un appareil connecté au même réseau local. Le serveur écoute sur l’adresse réseau `192.168.2.189` et transmet les demandes d’analyse à Ollama sur `127.0.0.1:11434` ; il n’utilise aucun service distant.

Le serveur reste actif dans ce terminal : garde-le ouvert pendant l’utilisation et arrête-le avec `Ctrl+C`. Une seule instance peut utiliser le port 8000. Si tu vois « Le port 8000 est déjà utilisé » ou `OSError: [Errno 98] Address already in use`, Repères est peut-être déjà lancé : ouvre <http://192.168.2.189:8000> sans relancer la commande. Sinon, arrête le serveur qui occupe le port avec `Ctrl+C` dans son terminal, puis relance `python3 server.py`. L’ancienne commande `python3 -m http.server 8000` ne prend pas en charge l’analyse et doit aussi être arrêtée avant le lancement de Repères.

L’accès réseau utilise HTTP sans chiffrement ni mot de passe. Les appareils pouvant joindre `192.168.2.189:8000` peuvent ouvrir le carnet ; utilise cette adresse uniquement sur un réseau de confiance. Si l’adresse IP de l’ordinateur change, mets à jour `LAN_HOST` dans `server.py` et l’adresse indiquée ici.

## Utilisation

- Parcourir les huit questions ou passer directement à l’une d’elles.
- Écrire une réponse facultative et associer plusieurs cartes à chaque question.
- Pour chaque carte, choisir « Un peu », « Moyen » ou « Beaucoup », puis décrire son choix.
- Consulter la synthèse, l’imprimer ou télécharger une copie JSON.

Les réponses sont enregistrées automatiquement dans le stockage local du navigateur. Pour demander une analyse, ouvrir la synthèse et choisir « Lancer l’analyse ». Les réponses et cartes sélectionnées sont transmises au service `agent-backend` du cluster, qui les envoie au modèle Ollama local ; le texte généré n’est conservé que dans la page ouverte et n’est pas enregistré dans le carnet. Les données du carnet ne sont pas chiffrées : utiliser un profil d’ordinateur personnel et télécharger une copie si nécessaire. « Effacer mes réponses » supprime le carnet enregistré par l’application dans ce navigateur.

## Cartes et données

Les cartes originales sont dans `cartes/`. Le catalogue et les vignettes de galerie sont dans `data/cards.json` et `assets/cards/`. Les vignettes ont été générées localement depuis les 59 cartes individuelles du dossier.

Les réponses restent sur l’appareil client, sauf lors de l’analyse explicitement lancée : elles sont alors envoyées à l’ordinateur qui héberge l’application, puis à Ollama local sur le port 11434. Elles ne sont pas envoyées à un service distant par l’application.

## Cadre d’utilisation

Le carnet sert à soutenir une réflexion personnelle. Ses questions ne posent pas de diagnostic et l’outil ne remplace pas un accompagnement professionnel.
