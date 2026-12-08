import re
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

VALID_STATUSES = {"valid", "incomplete", "invalid", "expired", "duplicate"}
EMAIL = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*\.[a-zA-Z]{2,}")
EXPIRY_WORDS = re.compile(r"\b(expir(?:é|ée|e|ed)|closed|cl[ôo]tur(?:é|ée|e)|n'est plus disponible)\b", re.IGNORECASE)


def normalize_url(url):
    if not isinstance(url, str):
        return ""
    try:
        parsed = urlsplit(url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None:
            return ""
        parsed.port  # Reject malformed ports.
    except ValueError:
        return ""
    query = urlencode([
        (key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in {"fbclid", "gclid", "trk"}
    ])
    return urlunsplit((parsed.scheme, parsed.netloc.lower(), parsed.path.rstrip("/"), query, ""))


def validate_offer(offer, seen_urls=None):
    """Return a deterministic status and a human-readable reason."""
    url = normalize_url(offer.get("url", ""))
    text = str(offer.get("snippet") or "")
    email = str(offer.get("email", "") or "").strip().lower()
    seen_urls = {normalize_url(u) for u in (seen_urls or [])}

    if not url:
        return {"status": "invalid", "reason": "Lien HTTP(S) absent ou invalide."}
    if url in seen_urls:
        return {"status": "duplicate", "reason": "Offre déjà enregistrée (lien identique)."}
    if EXPIRY_WORDS.search(text):
        return {"status": "expired", "reason": "L'annonce indique qu'elle est expirée ou fermée."}
    if len(str(offer.get("snippet", "") or "").strip()) < 40:
        return {"status": "incomplete", "reason": "Description de l'offre insuffisante pour l'analyser."}
    if not (EMAIL.fullmatch(email) or normalize_url(offer.get("application_url"))):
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
