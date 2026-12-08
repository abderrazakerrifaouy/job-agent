import json
import os
import smtplib
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

from pypdf import PdfReader

import main
from src import brain, db, mailer, render
from web import app


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.enterContext(patch.object(db, "DB", str(self.directory / "jobs.db")))
        self.enterContext(patch.dict(os.environ, {
            "DAILY_LIMIT": "1", "MIN_SCORE": "60", "AUTO_APPROVE_MIN_SCORE": "85",
            "USER_EMAIL": "candidate@candidate.test", "USER_EMAIL_PASSWORD": "test-app-password",
            "WEB_PASSWORD": "", "MAX_OFFERS": "4", "MAX_ANALYSES": "8",
        }))
        self.profile = {
            "name": "Candidat Exemple", "title": "Développeur Web", "summary": "Profil original",
            "skills": ["Laravel", "Python", "PyTorch"],
            "skill_groups": {"Web": ["Laravel"], "IA": ["Python", "PyTorch"]},
            "projects": [
                {"name": "Appli IA", "description": "Prototype YOLO sur images.", "stack": ["Python"], "year": "2026"},
                {"name": "Appli Web", "description": "Application de suivi.", "stack": ["Laravel"], "year": "2025"},
            ],
        }
        self.package = dict(
            is_valid_job_offer=True, email_is_recruitment_contact=True, score=95, company_name="Example",
            job_title="AI Developer Junior", contract_type="CDI", offer_location="Casablanca",
            offer_summary="Développement IA.", match_reasons=["Python"], missing_skills=[],
            reject_reason="", language="fr", tailored_title="Développeur IA Junior",
            tailored_summary="Profil axé sur la vision par ordinateur.",
            skills_order=["Python", "PyTorch", "Technologie inventée", "Laravel", "Python"],
            project_highlights=[{"name": "Appli IA", "bullets": ["Donnée inventée"]}],
            letter_object="Candidature IA", letter_greeting="Bonjour,", letter_paragraphs=["Mon projet en vision."],
            letter_closing="Cordialement,", email_subject="Candidature IA", email_body="Bonjour, voici mon dossier.",
        )

    def test_hunt_generates_tailored_pdfs_and_run_sends_eligible_offer(self):
        results = [
            {"title": "AI Developer", "body": "Développeur IA junior avec Python. Envoyez votre CV à rh@company.test.",
             "href": "https://career.test/jobs/1?utm_campaign=jobs"},
            {"title": "AI Developer", "body": "Développeur IA junior. Postuler via le formulaire en ligne.",
             "href": "https://career.test/jobs/2"},
        ]
        ddgs = Mock()
        ddgs.text.return_value = results
        page = Mock(ok=True, status_code=200, headers={"content-type": "text/html"},
                    url="https://career.test/jobs/2",
                    text='<main><a href="/apply/2">Postuler</a></main><footer>footer@company.test</footer>')
        smtp = Mock()
        cv_file = render.make_cv
        letter_file = render.make_letter
        with patch("src.hunter.DDGS", return_value=ddgs), \
             patch("src.limits.RequestBudget.request", side_effect=[None, page]), \
             patch("src.limits.time.sleep"), \
             patch("src.cv.load_profile", return_value=self.profile), \
             patch("src.cv.sender_name", return_value=self.profile["name"]), \
             patch("src.brain.package", side_effect=lambda *_: dict(self.package)) as package, \
             patch("src.render.make_cv", side_effect=lambda p, pkg: cv_file(p, pkg, self.directory)), \
             patch("src.render.make_letter", side_effect=lambda p, pkg: letter_file(p, pkg, self.directory)), \
             patch("src.mailer.smtplib.SMTP_SSL", return_value=smtp):
            main.cmd_run()
            main.cmd_run()
        self.assertEqual(package.call_count, 2)
        sent, = db.by_status("sent")
        form, = db.by_status("incomplete")
        self.assertEqual(sent["email"], "rh@company.test")
        self.assertEqual(form["application_url"], "https://career.test/apply/2")
        self.assertIsNone(form["email"])
        self.assertNotEqual(sent["pdf"], form["pdf"])
        text = " ".join(page.extract_text() for page in PdfReader(sent["pdf"]).pages)
        self.assertIn("DÉVELOPPEUR IA JUNIOR", text)
        self.assertIn("vision par ordinateur", text)
        self.assertIn("Prototype YOLO", text)
        self.assertNotIn("Donnée inventée", text)
        self.assertNotIn("Technologie inventée", text)
        self.assertNotIn("Appli Web", text)
        smtp.send_message.assert_called_once()
        message = smtp.send_message.call_args.args[0]
        self.assertEqual(message["To"], "rh@company.test")
        self.assertEqual([part.get_content_type() for part in message.iter_attachments()],
                         ["application/pdf", "application/pdf"])

    def test_permanent_gemini_failure_still_dispatches_existing_approvals(self):
        db.init()
        self.add_job("https://career.test/existing")
        with patch("main.cmd_hunt", side_effect=brain.BrainPermanentError("quota")), \
             patch("src.mailer.send") as send:
            with self.assertRaises(brain.BrainPermanentError):
                main.cmd_run()
            send.assert_called_once()
        self.assertEqual(len(db.by_status("sent")), 1)

    def test_hunt_generates_cv_using_fallback_after_primary_503(self):
        offer = {"url": "https://career.test/fallback", "email": "rh@company.test", "application_url": "",
                 "snippet": "Développeur IA junior avec Python. Envoyez votre CV à rh@company.test."}
        sdk = Mock()
        server_error = brain.errors.ServerError(503, {"error": {"message": "Unavailable"}})
        sdk.models.generate_content.side_effect = [server_error] * 3 + [Mock(text=json.dumps(self.package))]
        env = {"GEMINI_FALLBACK_MODEL": brain.DEFAULT_FALLBACK_MODEL, "GEMINI_MAX_ATTEMPTS": "3",
               "GEMINI_CACHE_TTL": "3600", "GEMINI_CACHE_PATH": str(self.directory / "cache.json")}
        write_pdf = render._write_pdf
        with patch.dict(os.environ, env), patch.object(main.hunter, "hunt", return_value=(o for o in [offer])), \
             patch.object(brain, "_client", return_value=sdk), patch.object(brain.time, "sleep"), \
             patch.object(main.cv, "load_profile", return_value=self.profile), \
             patch.object(render, "_write_pdf",
                          side_effect=lambda html, pkg, _, prefix: write_pdf(html, pkg, self.directory, prefix)):
            main.cmd_hunt()
            self.assertEqual(brain.package(self.profile, offer["snippet"], offer["email"])["score"], 95)

        models = [call.kwargs["model"] for call in sdk.models.generate_content.call_args_list]
        self.assertEqual(models, [brain.MODEL] * 3 + [brain.DEFAULT_FALLBACK_MODEL])
        job, = db.by_status("approved")
        self.assertTrue(Path(job["letter"]).is_file())
        text = " ".join(page.extract_text() for page in PdfReader(job["pdf"]).pages)
        self.assertIn("DÉVELOPPEUR IA JUNIOR", text)

    def add_job(self, url, status="approved"):
        return db.add("rh@company.test", "Example", "Junior", url, 90, "Candidature", "Bonjour",
                      "cv.pdf", "letter.pdf", status, offer_status="valid")

    def test_legacy_database_migration_keeps_history_and_allows_shared_recruiter(self):
        schema = db.JOBS_SCHEMA.replace("email TEXT", "email TEXT UNIQUE").replace(",\n    offer_key TEXT", "")
        with sqlite3.connect(db.DB) as connection:
            connection.execute(schema)
            connection.execute("""INSERT INTO jobs(id, email, url, status)
                VALUES (3, 'rh@company.test', 'https://career.test/first?utm_source=old', 'sent')""")
        db.init()
        db.init()
        self.assertEqual(db.get(3)["status"], "sent")
        self.assertFalse(self.add_job("https://career.test/first?utm_source=new"))
        self.assertTrue(self.add_job("https://career.test/second"))
        self.assertEqual(len(db.all_jobs()), 2)

    def test_concurrent_manual_and_scheduled_sends_share_daily_limit(self):
        db.init()
        self.add_job("https://career.test/1")
        self.add_job("https://career.test/2")
        first, second = db.by_status("approved")
        with patch.object(mailer, "send") as send, ThreadPoolExecutor(max_workers=3) as executor:
            futures = [
                executor.submit(mailer.send_job, first, "Test"),
                executor.submit(mailer.send_job, first, "Test", manual=True),
                executor.submit(mailer.send_job, second, "Test", manual=True),
            ]
            self.assertEqual(sum(future.result()[0] for future in futures), 1)
            send.assert_called_once()
        self.assertEqual(len(db.by_status("approved")), 1)

    def test_uncertain_delivery_cannot_be_retried_automatically(self):
        db.init()
        self.add_job("https://career.test/1")
        job, = db.by_status("approved")
        with patch.object(mailer, "send", side_effect=mailer.DeliveryUncertain("Vérifie Gmail.")) as send:
            self.assertFalse(mailer.send_job(job, "Test")[0])
            self.assertFalse(mailer.send_job(job, "Test")[0])
            send.assert_called_once()
        self.assertEqual(db.get(job["id"])["status"], "uncertain")

    def test_smtp_rejection_is_a_known_failure(self):
        db.init()
        path = self.directory / "fixture.pdf"
        path.write_bytes(b"%PDF-1.7")
        db.add("rh@company.test", "Example", "Junior", "https://career.test/1", 90, "Candidature",
               "Bonjour", str(path), str(path), "approved", offer_status="valid")
        job, = db.by_status("approved")
        smtp = Mock()
        smtp.send_message.side_effect = smtplib.SMTPDataError(554, b"Rejected")
        with patch("src.mailer.smtplib.SMTP_SSL", return_value=smtp):
            self.assertFalse(mailer.send_job(job, "Test")[0])
        self.assertEqual(db.get(job["id"])["status"], "failed")

    def test_web_uses_saved_application_and_shared_send_path(self):
        db.init()
        self.add_job("https://career.test/1", "draft")
        job, = db.by_status("draft")
        client = app.test_client()
        url = f"/job/{job['id']}"
        self.assertEqual(client.get("/").status_code, 200)
        self.assertEqual(client.get(url).status_code, 200)
        self.assertEqual(client.post(f"{url}/save", data={"subject": "Édité", "body": "Message modifié"}).status_code, 302)
        with patch.object(mailer, "send") as send:
            self.assertEqual(client.post(f"{url}/act", data={"do": "send"}).status_code, 302)
            self.assertEqual(send.call_args.args[1:3], ("Édité", "Message modifié"))
        self.assertEqual(db.get(job["id"])["status"], "sent")
