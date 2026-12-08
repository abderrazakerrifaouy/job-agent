import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pypdf import PdfReader

import job_agent
import storage
from app import create_app


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            "JOB_AGENT_DB": str(Path(self.temp) / "test.db"), "DAILY_LIMIT": "2",
            "AUTO_APPROVE_MIN_SCORE": "0", "SCHEDULE_ENABLED": "0",
            "USER_EMAIL": "sender@example.test", "USER_EMAIL_PASSWORD": "fixture-password",
        }))
        self.ai = self.enterContext(patch("job_agent.cv_ai.generate", side_effect=self.generated_content))
        self.application = create_app()
        self.application.testing = True
        self.client = self.application.test_client()

    @staticmethod
    def generated_content(profile, offer, skills):
        return dict(headline="Développeur IA Junior", summary="Je travaille sur des projets Python et vision par ordinateur.",
                    skills=skills[:4], projects=[], letter=["Je vous propose ma candidature.", "Je souhaite échanger sur vos projets."],
                    email="Je vous transmets ma candidature."), "gemini-test"

    def test_missing_ai_keeps_offer_then_generates_pdf_on_retry(self):
        token = self._csrf()
        self.ai.side_effect = job_agent.cv_ai.CVUnavailable("GEMINI_API_KEY absente")
        response = self.client.post("/applications/new", data={
            "csrf": token, "title": "Stage IA Junior", "description": "Un stage en développement Python au Maroc.",
        })
        job, = storage.applications()
        url = response.location
        self.assertEqual(job["status"], "documents_pending")
        self.assertIn(b"GEMINI_API_KEY absente", self.client.get(url).data)
        self.assertEqual(self.client.get(url + "/cv.pdf").status_code, 404)
        self.ai.side_effect = self.generated_content
        self.client.post(url + "/generate", data={"csrf": token})
        result = self.client.get(url + "/cv.pdf")
        text = " ".join(page.extract_text() for page in PdfReader(io.BytesIO(result.data)).pages)
        self.assertIn("vision par ordinateur", text)
        self.assertIn(b"gemini-test", self.client.get(url).data)

    def _csrf(self):
        self.client.get("/")
        with self.client.session_transaction() as session:
            return session["csrf"]

    def test_demo_produces_both_real_pdfs_without_search_or_credentials(self):
        with patch.dict(os.environ, {"USER_EMAIL_PASSWORD": ""}):
            response = self.client.post("/applications/new", data={"csrf": self._csrf(), "demo": "1"})
        self.assertEqual(response.status_code, 302)
        record, = storage.applications()
        job_id = record["id"]
        self.assertEqual(record["status"], "link")
        self.assertFalse(record["email"])
        self.assertIn(b"Ouvrir le CV PDF", self.client.get(response.location).data)
        for kind in ("cv", "letter"):
            pdf = self.client.get(f"/applications/{job_id}/{kind}.pdf")
            self.assertEqual(pdf.mimetype, "application/pdf")
            text = " ".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf.data)).pages)
            self.assertIn("Développeur IA Junior", text)

    def test_search_finds_supported_job_stores_docs_and_deduplicates(self):
        service = Mock()
        service.text.return_value = [{
            "href": "https://www.stagiaires.ma/stage-emploi-maroc/7126",
            "title": "Stage développeur IA | Stagiaires.ma",
            "body": "Une offre de stage en intelligence artificielle au Maroc, avec Python et Git.",
        }]
        contact = "Envoyez votre candidature à recrutement@atelier.test."
        with patch("job_agent.DDGS", return_value=service), \
             patch("job_agent._details", return_value={"description": contact}):
            status, detail = job_agent.search()
            again = job_agent.search()[1]
        self.assertEqual(status, "done")
        self.assertIn("1 dossier(s) créé(s)", detail)
        self.assertIn("0 dossier(s) créé(s)", again)
        job, = storage.applications()
        self.assertEqual(job["status"], "review")
        self.assertEqual(job["email"], "recrutement@atelier.test")

    def test_search_errors_are_visible(self):
        service = Mock()
        service.text.side_effect = job_agent.DDGSException("timeout")
        with patch("job_agent.DDGS", return_value=service):
            status, detail = job_agent.search()
        self.assertEqual(status, "error")
        self.assertIn("4 recherche(s) en erreur", detail)

    def test_manual_apply_uses_edited_message_and_prevents_duplicate_sends(self):
        token = self._csrf()
        form = {"csrf": token, "title": "Développeur junior", "description": "Une offre de développement Web utilisant Python et Git.",
                "company": "Atelier", "email": "jobs@atelier.test"}
        response = self.client.post("/applications/new", data=form)
        self.assertEqual(response.status_code, 302)
        smtp = Mock()
        request = {"csrf": token, "action": "send", "subject": "Objet validé", "message": "Bonjour, voici mon CV."}
        with patch("job_agent.smtplib.SMTP_SSL", return_value=smtp):
            self.assertEqual(self.client.post(response.location, data=request).status_code, 302)
            self.client.post(response.location, data=request)
        smtp.send_message.assert_called_once()
        message = smtp.send_message.call_args.args[0]
        self.assertEqual(message["To"], "jobs@atelier.test")
        self.assertEqual(message["Subject"], "Objet validé")
        self.assertEqual(len(list(message.iter_attachments())), 2)
        job, = storage.applications()
        self.assertEqual(job["status"], "sent")

    def test_manual_forms_require_a_csrf_token(self):
        response = self.client.post("/applications/new", data={"demo": "1"})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(storage.applications())

    def test_application_with_external_link_can_be_approved_after_adding_email(self):
        token = self._csrf()
        response = self.client.post("/applications/new", data={
            "csrf": token, "title": "Stage IA Junior", "description": "Un stage en développement Python au Maroc.",
            "url": "https://www.stagiaires.ma/stage-emploi-maroc/7126",
        })
        first, = storage.applications()
        self.assertEqual(first["status"], "link")
        self.client.post(response.location, data={"csrf": token, "action": "approve", "email": "jobs@atelier.test",
                                                  "subject": "Candidature", "message": "Bonjour, voici mon CV."})
        saved, = storage.applications()
        self.assertEqual((saved["status"], saved["email"]), ("approved", "jobs@atelier.test"))

    def test_jobs_page_reports_zero_results(self):
        with patch("job_agent.search", return_value=("done", "0 dossier(s) créé(s)")):
            from app import start_search
            start_search()
        self.assertIn(b"0 dossier(s)", self.client.get("/").data)


if __name__ == "__main__":
    unittest.main()
