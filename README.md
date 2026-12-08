# Job Agent

Job Agent cherche des offres junior et des stages, évalue leur pertinence avec Gemini et prépare un CV, une lettre de motivation et un email pour chaque annonce retenue.

## Démarrage

1. Copie `.env.example` vers `.env` puis renseigne `GEMINI_API_KEY`, `USER_EMAIL` et `USER_EMAIL_PASSWORD` avec ton mot de passe d'application Gmail. Sous Linux, ajoute `AIRFLOW_UID` avec la valeur de `id -u`.
2. Relis `config/profile.json`, la source de ton CV. Les compétences du programme YouCode et du fichier ML sont fusionnées avec celles du profil.
3. Lance `docker compose up --build -d`. Le dashboard est disponible sur http://localhost:8501 et Airflow sur http://localhost:8080. Le DAG `job_hunter` tourne tous les jours à 09 h, heure de Casablanca.

## Préparer et envoyer des candidatures

| Commande | Effet |
| --- | --- |
| `docker compose exec -w /opt/airflow/app airflow python main.py hunt` | Recherche et prépare les candidatures. |
| `docker compose exec -w /opt/airflow/app airflow python main.py send` | Envoie la file approuvée, jusqu'à la limite journalière. |
| `docker compose exec -w /opt/airflow/app airflow python main.py run` | Lance la recherche puis traite la file approuvée, même si la recherche échoue. |

Avec `AUTO_APPROVE_MIN_SCORE=0`, approuve les brouillons dans le dashboard. Pour envoyer automatiquement les nouvelles candidatures dont le score atteint 85, mets `AUTO_APPROVE_MIN_SCORE=85` dans `.env` puis lance `docker compose up -d`. Le DAG suivant traite la file. La commande `run` la traite immédiatement.

Le dashboard propose aussi un envoi immédiat après confirmation. Les deux modes joignent le CV et la lettre PDF et partagent la même limite `DAILY_LIMIT`. Lorsqu'il y a un formulaire de candidature sans email confirmé, les PDF et le lien restent disponibles dans le dashboard. Si le statut est `uncertain` ou si `sending` persiste après un arrêt, vérifie la livraison dans le dossier Envoyés de Gmail.

## Limites et réglages

- `MAX_OFFERS` limite le nombre de dossiers générés. `MAX_ANALYSES` limite le nombre d'annonces analysées par exécution, y compris celles qui sont écartées.
- `GEMINI_MODEL` permet de sélectionner le modèle disponible sur ton projet. Les limites par minute déclenchent un nombre borné de tentatives avec `Retry-After` ou le délai fourni par Gemini. Un quota journalier atteint arrête la recherche. Le DAG peut retenter une fois après 10 minutes lors d'une panne temporaire.
- Après des erreurs serveur persistantes (`503`, `504` ou un autre `5xx`), le modèle `GEMINI_FALLBACK_MODEL` reprend la génération avec le même profil et le même schéma. Par défaut, il s'agit de `gemini-3.5-flash-lite`. Laisse cette variable vide pour désactiver le secours. `GEMINI_MAX_ATTEMPTS` s'applique à chaque modèle.
- `GEMINI_CACHE_TTL` et `GEMINI_CACHE_PATH` règlent le cache local des réponses validées. La création des requêtes de recherche fonctionne sans appel Gemini.
- `config/search.json` accepte `extra_queries`, `blocked_emails`, `blocked_domains` et `blocked_companies`. Le budget `max_requests` compte les appels du projet aux sources de recherche et les téléchargements d'annonces. `MAX_REQUESTS`, `REQUEST_DELAY` et `MAX_RETRIES` contrôlent les requêtes web.
- Les documents se trouvent dans `data/generated_cvs`. Le CV source reste dans `config/profile.json`. L'ancien fichier `data/jobs.db` est migré automatiquement et la déduplication utilise le lien de l'annonce.

Pour diagnostiquer Gemini, consulte le journal de la tâche `hunt` dans Airflow. Tu peux vérifier la présence de la variable dans le conteneur sans afficher sa valeur.

```sh
docker compose exec airflow python -c "import os; print('GEMINI_API_KEY définie:', bool(os.getenv('GEMINI_API_KEY')))"
docker compose exec airflow getent hosts generativelanguage.googleapis.com
```

## Tests

```sh
python -m unittest discover -s tests -v
```
