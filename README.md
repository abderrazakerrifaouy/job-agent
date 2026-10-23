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
- config/photo.jpg : photo utilisée dans le CV généré.
