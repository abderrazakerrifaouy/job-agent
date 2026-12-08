import re
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

VALID_STATUSES = {"valid", "incomplete", "invalid", "expired", "duplicate"}
APPLICATION_WORDS = re.compile(
    r"\b(postuler|candidature|apply|application|careers?|recrutement|recruitment|formulaire|"
    r"linkedin\.com/jobs|job application)\b",
    re.IGNORECASE,
)
EXPIRY_WORDS = re.compile(r"\b(expir(?:é|ée|e|ed)|closed|cl[ôo]tur(?:é|ée|e)|n'est plus disponible)\b", re.IGNORECASE)


def normalize_url(url):
    if not isinstance(url, str):
        return ""
    parsed = urlsplit(url.strip())
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return ""
    return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"), parsed.query, ""))


def validate_offer(offer, seen_urls=None, seen_emails=None):
    """Return a deterministic status and a human-readable reason."""
    url = normalize_url(offer.get("url", ""))
    text = " ".join(str(offer.get(k, "") or "") for k in ("title", "company", "snippet", "application_url"))
    email = str(offer.get("email", "") or "").strip().lower()
    seen_urls = {normalize_url(u) for u in (seen_urls or [])}
    seen_emails = {str(e).lower() for e in (seen_emails or []) if e}

    if not url:
        return {"status": "invalid", "reason": "Lien HTTP(S) absent ou invalide."}
    if url in seen_urls or (email and email in seen_emails):
        return {"status": "duplicate", "reason": "Offre déjà enregistrée (lien ou email identique)."}
    if EXPIRY_WORDS.search(text):
        return {"status": "expired", "reason": "L'annonce indique qu'elle est expirée ou fermée."}
    if len(str(offer.get("snippet", "") or "").strip()) < 40:
        return {"status": "incomplete", "reason": "Description de l'offre insuffisante pour l'analyser."}
    if not APPLICATION_WORDS.search(text):
        return {"status": "incomplete", "reason": "Modalité de candidature introuvable (email ou formulaire)."}
    if not (offer.get("email") or offer.get("application_url") or APPLICATION_WORDS.search(text)):
        return {"status": "incomplete", "reason": "Aucun moyen de candidature vérifiable."}
    return {"status": "valid", "reason": ""}


def is_expired(date_value):
    if not date_value:
        return False
    try:
        value = datetime.fromisoformat(str(date_value).replace("Z", "+00:00"))
        return value.astimezone(timezone.utc) < datetime.now(timezone.utc)
    except ValueError:
        return False
