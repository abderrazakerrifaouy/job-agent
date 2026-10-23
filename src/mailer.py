import os, smtplib
from email.message import EmailMessage

def send(to, subject, body, attachments, name):
    me = os.environ["USER_EMAIL"]
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = subject, f"{name} <{me}>", to
    m.set_content(body)
    for path, filename in attachments:
        with open(path, "rb") as f:
            m.add_attachment(f.read(), maintype="application", subtype="pdf", filename=filename)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as s:
        s.login(me, os.environ["USER_EMAIL_PASSWORD"])
        s.send_message(m)

def send_job(j, name):
    """Envoie une candidature (CV + lettre) et met à jour son statut. Retourne (ok, erreur)."""
    from . import db
    db.set_status(j["id"], "sending")  # évite les doublons si crash
    tag = name.replace(" ", "_")
    try:
        send(j["email"], j["subject"], j["body"],
             [(j["pdf"], f"CV_{tag}.pdf"), (j["letter"], f"Lettre_Motivation_{tag}.pdf")], name)
        db.set_status(j["id"], "sent")
        return True, ""
    except Exception as e:
        db.set_status(j["id"], "failed", str(e))
        return False, str(e)
