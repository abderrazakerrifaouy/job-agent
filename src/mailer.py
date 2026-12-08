import os
import smtplib
import ssl
from email.message import EmailMessage

from . import db
from .offers import EMAIL


class DeliveryUncertain(RuntimeError):
    """The connection was interrupted while SMTP could have accepted the message."""


def _credentials():
    email = os.getenv("USER_EMAIL", "").strip()
    password = os.getenv("USER_EMAIL_PASSWORD", "").replace(" ", "")
    if not EMAIL.fullmatch(email) or email == "you@gmail.com" or not password or password == "xxxxxxxxxxxxxxxx":
        raise ValueError("Configure USER_EMAIL et le mot de passe d'application Gmail dans .env.")
    return email, password


def send(to, subject, body, attachments, name):
    me, password = _credentials()
    if not EMAIL.fullmatch(to) or not subject.strip() or not body.strip():
        raise ValueError("Adresse de destination, objet ou message invalide.")
    message = EmailMessage()
    message["Subject"], message["From"], message["To"] = subject, f"{name} <{me}>", to
    message.set_content(body)
    for path, filename in attachments:
        with open(path, "rb") as attachment:
            data = attachment.read()
        if not data.startswith(b"%PDF-"):
            raise ValueError(f"Pièce jointe PDF invalide : {filename}")
        message.add_attachment(data, maintype="application", subtype="pdf", filename=filename)

    server = smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30, context=ssl.create_default_context())
    try:
        server.login(me, password)
        try:
            server.send_message(message)
        except OSError as exc:
            if isinstance(exc, smtplib.SMTPException) and not isinstance(exc, smtplib.SMTPServerDisconnected):
                raise
            raise DeliveryUncertain("Connexion interrompue. Vérifie le dossier Envoyés de Gmail.") from exc
    finally:
        try:
            server.close()
        except OSError:
            # Closing the connection does not affect the result of SMTP DATA.
            pass


def send_job(job, name, *, manual=False):
    """Claim one application and send its saved email with both PDFs."""
    job_id = job["id"]
    job, error = db.claim_send(job_id, int(os.getenv("DAILY_LIMIT", "10")), manual=manual)
    if not job:
        return False, error
    tag = name.replace(" ", "_")
    try:
        send(job["email"], job["subject"] or "", job["body"] or "",
             [(job["pdf"], f"CV_{tag}.pdf"), (job["letter"], f"Lettre_Motivation_{tag}.pdf")], name)
    except DeliveryUncertain as exc:
        db.set_status(job_id, "uncertain", str(exc))
        return False, str(exc)
    except smtplib.SMTPAuthenticationError:
        error = "Gmail a refusé la connexion. Vérifie USER_EMAIL et son mot de passe d'application."
    except (smtplib.SMTPException, OSError, ValueError) as exc:
        error = str(exc)
    else:
        db.set_status(job_id, "sent")
        return True, ""
    db.set_status(job_id, "failed", error)
    return False, error
