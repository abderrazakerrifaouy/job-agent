# Job Agent v2

Une interface locale pour chercher des offres junior au Maroc, générer un CV et une lettre PDF pour chaque annonce, puis envoyer une candidature par email. Le score et le contenu des documents sont construits à partir de l’annonce et du profil validé. Le logiciel fonctionne sans compte Gemini.

## Démarrage sur Windows

Depuis le dossier de ce projet avec Docker Desktop ouvert :

```powershell
docker compose up --build -d
```

Ouvre [Job Agent](http://localhost:8502) et clique sur **Tester avec l’offre de démo**. Tu peux ouvrir les deux PDF dès le premier lancement. La démo n’a aucune adresse de recrutement. Pour chercher de vraies offres, clique sur **Rechercher des offres**. Le bilan indique combien d’annonces ont été examinées et combien de dossiers ont été créés. Tu peux aussi coller une annonce via **Ajouter une offre**.

La V2 utilise le port 8502 par défaut. Si ce port est occupé, règle `APP_PORT` dans `.env` puis relance Compose. Avec Windows et Python, tu peux aussi utiliser `python -m pip install -r requirements.txt` puis `python app.py`.

## Profil et recherche

- `config/profile.json` est la source utilisée pour le CV. Vérifie les coordonnées, compétences, expériences et projets.
- `config/search.json` contient les requêtes. La recherche prend en charge les pages d’annonces ReKrute, Emploi.ma, Stagiaires.ma et LinkedIn. Un résultat indexé suffisamment détaillé peut rester utile quand la page est protégée. Les recherches infructueuses sont signalées dans le tableau de bord.
- Le texte de l’offre sert à sélectionner et ordonner les compétences et les projets existants. Le score local privilégie les correspondances et les intitulés junior.
- Le fichier `data/job_agent_v2.sqlite` contient les nouveaux dossiers et leurs PDF. L’ancienne base `data/jobs.db` reste disponible avec la version précédente. Les anciens dossiers ne sont pas importés par défaut.

## Envoi Gmail

Si tu as déjà un fichier `.env`, conserve-le et vérifie les paramètres d’envoi. Sinon, copie `.env.example` vers `.env`. Renseigne `USER_EMAIL` et `USER_EMAIL_PASSWORD` avec un mot de passe d’application Gmail, puis applique la configuration avec `docker compose up -d`.

- **Envoyer maintenant** envoie l’email que tu vois à l’écran avec les deux PDF. **Approuver** ajoute la candidature à la file planifiée.
- Les offres sans email gardent leur lien de candidature et leurs documents. Les adresses annoncées doivent être liées à l’instruction de candidature pour être retenues automatiquement.
- Le service recherche les offres et traite les candidatures approuvées chaque jour à **09:00 heure du Maroc**. Le service doit rester en marche. Modifie `SEARCH_HOUR` ou règle `SCHEDULE_ENABLED=0` pour lancer tes recherches à la demande.
- `AUTO_APPROVE_MIN_SCORE=0` laisse les nouvelles candidatures à vérifier. Une valeur comme `85` active l’approbation automatique pour les résultats dont le score atteint le seuil et dont l’email et les compétences correspondantes ont été trouvés. `DAILY_LIMIT` s’applique aux envois manuels et planifiés.

En cas d’erreur de démarrage, consulte `docker compose logs --tail=80 agent`.

## Tests

```powershell
python -m pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
```
