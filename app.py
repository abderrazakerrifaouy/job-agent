import argparse
import hmac
import io
import logging
import os
import secrets
import threading
import time
from datetime import datetime

from dotenv import load_dotenv
from flask import Flask, abort, flash, redirect, render_template, request, send_file, session, url_for

import job_agent
import storage
from cv_ai import CVUnavailable

load_dotenv()
log = logging.getLogger(__name__)
search_lock = threading.Lock()
labels = {
    "link": "Via le site", "review": "À vérifier", "approved": "Approuvée", "sending": "Envoi en cours",
    "sent": "Envoyée", "failed": "Échec d’envoi", "uncertain": "Envoi à vérifier",
    "documents_pending": "CV IA à générer",
}
demo_offer = {
    "title": "Développeur IA Junior — Aperçu du CV", "company": "Atelier Démo",
    "description": ("Exemple fictif de stage en développement IA. Le poste demande Python, Git, Docker et "
                    "la réalisation d’un prototype de détection d’objets sur des images."),
}


def run_search(run_id):
    try:
        status, detail = job_agent.search()
        storage.finish_search(run_id, status, detail)
    except Exception:
        log.exception("La recherche a échoué.")
        storage.finish_search(run_id, "error", "La recherche a échoué. Consulte les logs du service agent.")
    finally:
        search_lock.release()


def start_search(background=False):
    if not search_lock.acquire(blocking=False):
        return False
    try:
        run_id = storage.start_search()
        if background:
            threading.Thread(target=run_search, args=(run_id,), daemon=True).start()
            return True
    except Exception:
        search_lock.release()
        raise
    run_search(run_id)
    return True


def schedule():
    while True:
        try:
            now = datetime.now(storage.LOCAL)
            hour = job_agent.number("SEARCH_HOUR", 9, 0, 23)
            if now.hour >= hour and not search_lock.locked() and storage.claim_day(now.date().isoformat()):
                start_search()
                for job_id in storage.pending():
                    job_agent.send_job(job_id)
        except Exception:
            log.exception("Exécution planifiée interrompue.")
        time.sleep(30)


def create_app():
    storage.init()
    app = Flask(__name__)
    app.config.update(SECRET_KEY=secrets.token_hex(32), MAX_CONTENT_LENGTH=128_000, SESSION_COOKIE_SAMESITE="Strict")

    @app.context_processor
    def view_data():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        return dict(labels=labels, csrf=session["csrf"])

    @app.before_request
    def check_form():
        if request.method == "POST":
            token = session.get("csrf", "")
            if not token or not hmac.compare_digest(token.encode(), request.form.get("csrf", "").encode()):
                abort(400, "Formulaire expiré. Recharge cette page avant de réessayer.")

    def find(job_id):
        record = storage.application(job_id)
        if record is None:
            abort(404)
        return record

    @app.get("/")
    def index():
        return render_template("index.html", records=storage.applications(), latest=storage.latest_search(),
                               schedule=os.getenv("SCHEDULE_ENABLED", "1") == "1",
                               hour=job_agent.number("SEARCH_HOUR", 9, 0, 23))

    @app.post("/search")
    def search():
        if start_search(background=True):
            flash("Recherche lancée. Les résultats et le bilan apparaîtront ici.", "success")
        else:
            flash("Une recherche est déjà en cours.", "info")
        return redirect(url_for("index"))

    @app.route("/applications/new", methods=["GET", "POST"])
    def new_job():
        if request.method == "POST":
            demo = request.form.get("demo") == "1"
            info = demo_offer if demo else {key: request.form.get(key, "") for key in
                                             ("title", "company", "description", "email", "url")}
            try:
                profile = job_agent.read_json("config/profile.json")
                job = job_agent.prepare(info, profile, "demo" if demo else "manual")
                job_id, created = storage.save(job)
            except ValueError as exc:
                flash(str(exc), "error")
            except (OSError, KeyError):
                flash("Vérifie config/profile.json avant de générer le CV.", "error")
            else:
                if not created:
                    flash("Cette offre existe déjà.", "info")
                elif demo:
                    flash("CV et lettre disponibles.", "success")
                else:
                    try:
                        documents = job_agent.generate_documents(profile, job)
                    except CVUnavailable as exc:
                        storage.document_error(job_id, str(exc))
                    else:
                        storage.update_documents(job_id, documents)
                        flash("CV et lettre IA générés.", "success")
                return redirect(url_for("details", job_id=job_id))
        return render_template("new.html", form=request.form)

    @app.get("/applications/<int:job_id>")
    def details(job_id):
        return render_template("details.html", job=find(job_id))

    @app.post("/applications/<int:job_id>/generate")
    def generate(job_id):
        job = find(job_id)
        if job["origin"] == "demo" or job["status"] in {"sending", "sent", "uncertain"}:
            abort(400, "La génération n’est pas disponible pour ce dossier.")
        try:
            documents = job_agent.generate_documents(job_agent.read_json("config/profile.json"), dict(job))
        except (CVUnavailable, OSError, ValueError, KeyError) as exc:
            flash(str(exc) if isinstance(exc, CVUnavailable) else "Vérifie config/profile.json.", "error")
        else:
            if storage.update_documents(job_id, documents):
                flash("CV et lettre IA générés. Tu peux les examiner avant un envoi.", "success")
            else:
                flash("Le statut du dossier a changé pendant la génération.", "info")
        return redirect(url_for("details", job_id=job_id))

    @app.post("/applications/<int:job_id>")
    def edit(job_id):
        job = find(job_id)
        action = request.form.get("action")
        email = request.form.get("email", job["email"]).strip().lower()
        subject = " ".join(request.form.get("subject", "").split())[:240]
        message = request.form.get("message", "").strip()[:10000]
        if action not in {"save", "approve", "send"} or not subject or not message:
            flash("Saisis un objet et un message pour cette candidature.", "error")
        elif (email and not job_agent.EMAIL.fullmatch(email)) or (not email and action != "save"):
            flash("Renseigne une adresse de recrutement valide avant l’envoi ou l’approbation.", "error")
        elif not storage.edit(job_id, email, subject, message, approve=action in {"approve", "send"}):
            flash("L’état ou l’adresse de cette candidature ne permet pas cette action.", "error")
        elif action == "send":
            ok, message = job_agent.send_job(job_id)
            flash(message, "success" if ok else "error")
        else:
            flash("Candidature approuvée." if action == "approve" else "Brouillon enregistré.", "success")
        return redirect(url_for("details", job_id=job_id))

    @app.get("/applications/<int:job_id>/<kind>.pdf")
    def document(job_id, kind):
        if kind not in {"cv", "letter"}:
            abort(404)
        record = storage.application(job_id, attachments=True)
        if not record or not record[kind]:
            abort(404)
        filename = "CV.pdf" if kind == "cv" else "Lettre_motivation.pdf"
        return send_file(io.BytesIO(record[kind]), mimetype="application/pdf", download_name=filename)

    return app


if __name__ == "__main__":
    from waitress import serve

    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    options = parser.parse_args()
    application = create_app()
    storage.recover_interrupted_search()
    if os.getenv("SCHEDULE_ENABLED", "1") == "1":
        threading.Thread(target=schedule, daemon=True).start()
    serve(application, host=options.host, port=job_agent.number("APP_PORT", 8502, 1, 65535))
