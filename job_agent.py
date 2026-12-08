import hashlib
import io
import json
import logging
import os
import re
import smtplib
import ssl
from datetime import date
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from xml.sax.saxutils import escape

import requests
from bs4 import BeautifulSoup
from ddgs import DDGS
from ddgs.exceptions import DDGSException
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

import storage

log = logging.getLogger(__name__)
EMAIL = re.compile(r"[\w.%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", re.ASCII)
APPLICATION = re.compile(r"envoye[rz]|adresse[rz]|transmet(?:tre|tez)|send\b|apply\b|postuler\b", re.I)
EXPIRED = re.compile(r"offre (?:est )?(?:expirée|clôturée)|no longer accepting applications", re.I)
JOBCONTENT = re.compile(r"développeur|developer|stage|stagiaire|ingénieur|engineer|analyst|data scientist", re.I)
SOURCE_PATHS = {
    "emploi.ma": r"^/offre-emploi-maroc/[^/]+",
    "rekrute.com": r"^/(?:fr/|en/)?offre-emploi-[^/]+",
    "stagiaires.ma": r"^/stage-emploi-maroc/\d+",
    "linkedin.com": r"^/jobs/view/[^/]+",
}
TITLE_SUFFIXES = (" | LinkedIn", " | Emploi.ma", " - ReKrute", " | Stagiaires.ma", " - Stagiaires.ma")


def read_json(path):
    with Path(path).open(encoding="utf-8-sig") as file:
        return json.load(file)


def number(name, default, low, high):
    try:
        return min(max(int(os.getenv(name, str(default))), low), high)
    except ValueError:
        return default


def web_url(value):
    try:
        url = urlsplit(value.strip())
        if (url.scheme not in {"http", "https"} or not url.hostname or url.username is not None
                or url.port not in {None, 443, 80}):
            return ""
    except ValueError:
        return ""
    params = [(key, data) for key, data in parse_qsl(url.query, keep_blank_values=True)
              if not key.startswith("utm_") and key not in {"trk", "trackingId", "refId"}]
    return urlunsplit((url.scheme, url.netloc.lower(), url.path.rstrip("/"), urlencode(sorted(params)), ""))


def match_terms(text, terms):
    return [term for term in terms if re.search(r"(?<!\w)" + re.escape(term.casefold()) + r"(?!\w)", text.casefold())]


def profile_skills(profile):
    return list(dict.fromkeys(
        skill.strip() for skill in (
            [skill for skills in profile.get("skills_by_category", {}).values() for skill in skills]
            + profile.get("skills", [])
        ) if skill.strip()
    ))


def estimate(profile, title, description):
    skills = profile_skills(profile)
    desired = match_terms(f"{title}\n{description}", skills)
    junior = re.search(r"\b(junior|débutant|stage|stagiaire|internship|graduate)\b", f"{title} {description}", re.I)
    senior = re.search(r"\b(senior|lead|confirmé|manager)\b", title, re.I)
    score = max(0, min(100, 34 + len(desired) * 9 + (15 if junior else 0) - (35 if senior else 0)))
    ordered = desired + [name for name in skills if name not in desired]
    return score, desired, ordered


def _pdf(title, subtitle, sections):
    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=44, rightMargin=44, topMargin=42, bottomMargin=42,
                            title=title)
    base = getSampleStyleSheet()
    heading = ParagraphStyle("section", parent=base["Heading2"], textColor=colors.HexColor("#1c5146"),
                             spaceBefore=13, spaceAfter=5, keepWithNext=True)
    blocks = [Paragraph(escape(title), base["Title"]), Paragraph(escape(subtitle), base["BodyText"])]
    for label, paragraphs in sections:
        if not paragraphs:
            continue
        if label:
            blocks.append(Paragraph(escape(label), heading))
        for line in paragraphs:
            blocks.extend((Paragraph(escape(line).replace("\n", "<br/>"), base["BodyText"]), Spacer(1, 6)))
    doc.build(blocks)
    return out.getvalue()


def prepare(offer, profile, origin):
    title = " ".join(offer["title"].split())[:180]
    company = " ".join(offer.get("company", "").split())[:140]
    description = offer["description"].strip()[:14000]
    url = web_url(offer.get("url", ""))
    email = offer.get("email", "").strip().lower()
    if len(title) < 4 or len(description) < 40:
        raise ValueError("Ajoute un intitulé et au moins 40 caractères de description.")
    if offer.get("url") and not url:
        raise ValueError("Saisis une URL http ou https valide.")
    if email and not EMAIL.fullmatch(email):
        raise ValueError("L’adresse de recrutement est invalide.")
    if EXPIRED.search(description):
        raise ValueError("L’annonce indique que le recrutement est fermé.")

    score, matched, ordered = estimate(profile, title, description)
    name = profile["name"]
    contact = " · ".join(profile.get(field, "") for field in ("email", "phone", "location") if profile.get(field))
    projects = sorted(profile.get("projects", []), key=lambda p: -len(match_terms(
        f"{p['name']} {' '.join(p.get('stack', []))} {p.get('description', '')}", matched)))[:4]
    strengths = ", ".join(matched[:5])
    summary = f"Candidature au poste de {title}."
    if strengths:
        summary += f" Compétences du profil en lien avec l’offre : {strengths}."
    base_summary = profile.get("summary", "").strip()
    experience = [f"{item['role']} — {item['company']} ({item['period']}). {item['details']}"
                  for item in profile.get("experiences", [])]
    education = [f"{item['title']} — {item['org']} ({item['period']})"
                 for item in profile.get("education", [])]
    certificates = [f"{item['title']} — {item['org']} ({item['period']})"
                    for item in profile.get("certifications", [])]
    cv = _pdf(name, contact, [
        ("Profil", [summary] + ([base_summary] if base_summary else [])),
        ("Compétences", [", ".join(ordered[:22])] if ordered else []),
        ("Projets", [f"{p['name']} ({p['year']}) — {', '.join(p['stack'])}. {p['description']}" for p in projects]),
        ("Expérience", experience), ("Formation", education), ("Certifications", certificates),
        ("Langues", [f"{lang['name']} · {lang['level']}" for lang in profile.get("languages", [])]),
    ])
    subject = f"Candidature — {title} — {name}"
    intro = f"Je vous adresse ma candidature au poste de {title}" + (f" chez {company}." if company else ".")
    letter_lines = ["Bonjour,", intro]
    if strengths:
        letter_lines.append(f"Mon profil s’appuie notamment sur les compétences suivantes : {strengths}.")
    if projects:
        p = projects[0]
        letter_lines.append(f"Un exemple de mon travail est le projet {p['name']}. {p['description']}")
    letter_lines.extend(["Je serais disponible pour échanger avec vous sur le poste et mon parcours.",
                         f"Cordialement,\n{name}"])
    letter = _pdf("Lettre de motivation", contact, [(subject, letter_lines)])
    message = f"Bonjour,\n\n{intro}\nVous trouverez mon CV et ma lettre de motivation en pièces jointes.\n\nCordialement,\n{name}"
    key = _listing_key(url) if url else f"{title.casefold()}|{company.casefold()}|{description}"
    identity = hashlib.sha256(key.encode()).hexdigest()
    auto = number("AUTO_APPROVE_MIN_SCORE", 0, 0, 100)
    status = "link" if not email else "review"
    if origin == "search" and email and auto and score >= auto and matched:
        status = "approved"
    return dict(identity=identity, title=title, company=company, url=url, email=email, score=score, status=status,
                origin=origin, description=description, subject=subject, message=message, cv=cv, letter=letter)


def _is_job_url(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    return any((host == domain or host.endswith("." + domain)) and re.match(path, parsed.path) for domain, path in SOURCE_PATHS.items())



def _listing_key(url):
    parsed = urlsplit(url)
    if _is_job_url(url):
        if parsed.hostname.endswith("stagiaires.ma"):
            match = re.match(r"^/stage-emploi-maroc/(\d+)", parsed.path)
            return f"stagiaires.ma/{match[1]}"
        opportunity = re.search(r"-(\d+)(?:\.html)?$", parsed.path)
        for domain in ("rekrute.com", "linkedin.com"):
            if opportunity and parsed.hostname.endswith(domain):
                return f"{domain}/{opportunity[1]}"
    return url

def _details(url):
    try:
        with requests.get(url, timeout=(4, 6), allow_redirects=False, stream=True) as response:
            if response.status_code in (404, 410):
                return {"expired": True}
            if not response.ok or response.is_redirect or "text/html" not in response.headers.get("Content-Type", ""):
                return {}
            payload = bytearray()
            for chunk in response.iter_content(16384):
                payload.extend(chunk)
                if len(payload) >= 750_000:
                    break
    except requests.RequestException:
        return {}
    soup = BeautifulSoup(bytes(payload), "html.parser")
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            value = json.loads(script.get_text())
        except ValueError:
            continue
        items = value if isinstance(value, list) else value.get("@graph", [value]) if isinstance(value, dict) else []
        for item in items:
            if not isinstance(item, dict):
                continue
            kind = item.get("@type")
            kinds = kind if isinstance(kind, list) else [kind]
            if "JobPosting" not in kinds:
                continue
            until = str(item.get("validThrough") or "")
            try:
                if until and date.fromisoformat(until[:10]) < date.today():
                    return {"expired": True}
            except ValueError:
                pass
            org = item.get("hiringOrganization") or {}
            return dict(title=item.get("title") or "", company=org.get("name", "") if isinstance(org, dict) else "",
                        description=BeautifulSoup(str(item.get("description") or ""), "html.parser").get_text("\n", strip=True)[:12000])
    for tag in soup.select("script,style,header,footer,nav"):
        tag.decompose()
    content = soup.find("article") or soup.find("main")
    return {"description": content.get_text("\n", strip=True)[:9000]} if content else {}


def _recruiter_email(text, cfg):
    found = set()
    blocked = {email.lower() for email in cfg.get("blocked_emails", [])}
    domains = {domain.lower() for domain in cfg.get("blocked_domains", [])}
    for match in EMAIL.finditer(text):
        address = match[0].lower()
        context = text[max(0, match.start() - 100):match.end() + 30]
        if (APPLICATION.search(context) and address not in blocked and address.split("@")[-1] not in domains
                and not address.startswith(("noreply", "no-reply", "support", "privacy"))):
            found.add(address)
    return next(iter(found)) if len(found) == 1 else ""


def search():
    cfg = read_json("config/search.json")
    profile = read_json("config/profile.json")
    client = DDGS(timeout=8)
    visited = set()
    scanned = created = duplicates = 0
    failures = 0
    counts = []
    for query in cfg["queries"][:6]:
        try:
            results = client.text(query, max_results=8, backend="brave,startpage,mojeek,yahoo")
        except DDGSException as exc:
            if str(exc) != "No results found.":
                failures += 1
                log.warning("Recherche indisponible (%s) : %s", query, type(exc).__name__)
                continue
            results = []
        kept = 0
        for result in results:
            url = web_url(result.get("href") or "")
            if not url or not _is_job_url(url):
                continue
            key = _listing_key(url)
            if key in visited:
                continue
            visited.add(key)
            title = result.get("title") or ""
            if not JOBCONTENT.search(title):
                continue
            details = _details(url)
            if details.get("expired"):
                continue
            description = "\n".join(part for part in (result.get("body"), details.get("description")) if part)
            if len(description.strip()) < 40:
                continue
            company = details.get("company") or ""
            if company and company.casefold() in {name.casefold() for name in cfg.get("blocked_companies", [])}:
                continue
            while title.endswith(TITLE_SUFFIXES):
                title = title.rsplit(" ", 2)[0]
            email = _recruiter_email(description, cfg)
            scanned += 1
            try:
                app = prepare(dict(title=details.get("title") or title, company=company,
                                   url=url, email=email, description=description), profile, "search")
            except ValueError:
                continue
            _, new = storage.save(app)
            kept += new
            created += new
            duplicates += not new
            if created >= 10:
                break
        counts.append(f"{len(results)} résultats, {kept} nouveau(x)")
        if created >= 10:
            break
    detail = (f"{created} dossier(s) créé(s) · {duplicates} déjà enregistré(s) · {scanned} annonce(s) examinée(s) · "
              f"{failures} recherche(s) en erreur.")
    if counts:
        detail += " Par requête : " + " / ".join(counts) + "."
    if not created:
        detail += " Le formulaire Ajouter une offre permet de préparer un dossier à partir d’une annonce copiée."
    return ("error" if failures and not counts else "done"), detail


def send_job(job_id):
    sender = os.getenv("USER_EMAIL", "").strip()
    password = os.getenv("USER_EMAIL_PASSWORD", "").replace(" ", "")
    if not EMAIL.fullmatch(sender) or not password:
        return False, "Renseigne USER_EMAIL et le mot de passe d’application Gmail dans .env."
    job, note = storage.claim(job_id, number("DAILY_LIMIT", 5, 0, 100))
    if not job:
        return False, note
    status, note = "failed", "Échec SMTP."
    server = None
    try:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = sender, job["email"], job["subject"]
        msg.set_content(job["message"])
        msg.add_attachment(job["cv"], maintype="application", subtype="pdf", filename="CV.pdf")
        msg.add_attachment(job["letter"], maintype="application", subtype="pdf", filename="Lettre_motivation.pdf")
        server = smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=25, context=ssl.create_default_context())
        server.login(sender, password)
        try:
            server.send_message(msg)
        except smtplib.SMTPServerDisconnected:
            status, note = "uncertain", "Vérifie le dossier Envoyés avant de refaire un envoi."
        except smtplib.SMTPException:
            raise
        except OSError:
            status, note = "uncertain", "Vérifie le dossier Envoyés avant de refaire un envoi."
        else:
            status, note = "sent", "Candidature envoyée."
    except smtplib.SMTPAuthenticationError:
        note = "Gmail a refusé le mot de passe d’application."
    except (smtplib.SMTPException, OSError, ValueError) as exc:
        note = f"Envoi refusé ou indisponible ({type(exc).__name__})."
    finally:
        if server is not None:
            try:
                server.close()
            except OSError:
                pass
        storage.finish_delivery(job_id, status, note)
    return status == "sent", note
