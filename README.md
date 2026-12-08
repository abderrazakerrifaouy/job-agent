# job-agent v4 : agent autonome + dashboard

## Démarrage
1. cp .env.example .env et remplis-le (Linux: echo "AIRFLOW_UID=$(id -u)" >> .env)
2. config/profile.json est déjà rempli depuis ton CV : relis-le et corrige-le (source de vérité de l'agent)
3. docker compose up --build -d
   - Dashboard : http://localhost:8501  (CV et lettre générés, email envoyé, approuver / rejeter / envoyer)
   - Airflow   : http://localhost:8080  (DAG job_hunter chaque jour à 09:00 ; mot de passe: docker compose logs airflow | grep -i password)
4. Premier test sans attendre 09:00 : docker compose exec -w /opt/airflow/app airflow python main.py hunt

## Modes
- Défaut (AUTO_APPROVE_MIN_SCORE=0) : le DAG prépare les brouillons, tu approuves dans le dashboard, le DAG envoie les approuvés.
- Auto : AUTO_APPROVE_MIN_SCORE=85 dans .env puis docker compose up -d.

## Config
config/profile.json, config/competences.json, config/ml_skills.json (éditables aussi dans l'onglet Configuration du dashboard).
Si tu as une ancienne data/jobs.db, elle est migrée automatiquement. Ne commit jamais .env.

- config/search.json : extra_queries, blocked_emails / blocked_domains / blocked_companies (l'agent les ignore).
- Limites de recherche : `max_requests`, `max_results_per_query` et `request_delay` dans `config/search.json`.
  Les variables `MAX_REQUESTS`, `REQUEST_DELAY` et `MAX_RETRIES` peuvent les remplacer. Chaque recherche
  et chaque téléchargement de page est compté; les réponses 429/5xx utilisent `Retry-After` ou un backoff.
- config/photo.jpg : photo utilisée dans le CV généré.

## Diagnostic Gemini et Airflow

`src/brain.py` désactive les retries internes du SDK Gemini (`HttpRetryOptions(attempts=1)`)
et contrôle lui-même au maximum `GEMINI_MAX_ATTEMPTS` appels par génération. Les réponses 429
respectent `Retry-After` si présent; un quota épuisé est considéré comme permanent. Les erreurs
5xx et DNS/réseau utilisent un backoff exponentiel borné avec jitter. Les réponses réussies sont
mises en cache localement pendant `GEMINI_CACHE_TTL` secondes dans `GEMINI_CACHE_PATH`.

Le DAG conserve un seul retry Airflow différé de 10 minutes pour les erreurs transitoires. Les
erreurs permanentes (quota, authentification ou réponse incompatible) échouent immédiatement sans
relancer la tâche. Les requêtes Gemini d'une même exécution sont : une génération pour `queries`,
puis au plus une génération `package` par offre validée; une génération identique peut être servie
par le cache.

Commandes de diagnostic Docker (sans afficher la clé API) :

```powershell
docker compose exec airflow getent hosts generativelanguage.googleapis.com
docker compose exec airflow python -c "import socket; print(socket.gethostbyname('generativelanguage.googleapis.com'))"
docker compose exec airflow curl -sS -o /dev/null -w '%{http_code}\n' --connect-timeout 10 https://generativelanguage.googleapis.com
docker compose logs --tail=200 airflow
docker compose exec airflow env | Select-String 'GEMINI|HTTP_PROXY|HTTPS_PROXY|NO_PROXY'
```

Le dernier contrôle n'affiche pas la valeur de `GEMINI_API_KEY`; vérifier uniquement que la variable
est définie. Si la résolution DNS échoue dans le conteneur mais fonctionne sur l'hôte, inspecter
`docker network inspect job-agent_default` et les DNS du moteur Docker avant d'ajouter un DNS
explicite dans Compose.

## Validation et CV personnalisés

Chaque résultat est validé avant analyse : URL HTTP(S), contenu exploitable, modalité de candidature,
expiration et doublons. Le statut de l'offre est enregistré comme `valid`, `incomplete`, `invalid`,
`expired` ou `duplicate`, avec sa raison dans `validation_reason`. Une offre sans email mais avec un
formulaire officiel reste conservée avec un CV personnalisé; aucun email n'est inventé et elle n'est
pas envoyée par le module SMTP.

Le CV original (`config/profile.json` ou le PDF source) n'est jamais modifié. Chaque CV généré reçoit
un suffixe unique lié à l'offre, contient un titre, un résumé et un ordre de compétences adaptés, et
ne peut utiliser que les faits du profil.

## Tests

Depuis la racine du projet :

```text
python -m unittest discover -s tests -v
```
