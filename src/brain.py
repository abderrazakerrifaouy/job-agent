import hashlib
import json
import logging
import os
import random
import time
from email.utils import parsedate_to_datetime

import httpx
from pydantic import BaseModel
from google import genai
from google.genai import types, errors

log = logging.getLogger(__name__)
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")


class BrainError(RuntimeError):
    """Base error raised after Gemini could not complete a request."""


class BrainPermanentError(BrainError):
    """An error that should not be retried by Airflow or this process."""


class BrainTransientError(BrainError):
    """A network or temporary service error that may be retried later."""


def _int_env(name, default, minimum=0):
    try:
        return max(int(os.getenv(name, str(default))), minimum)
    except ValueError:
        return default


def _cache_path():
    return os.getenv("GEMINI_CACHE_PATH", "data/gemini_cache.json")


def _cache_key(prompt, schema, temp):
    value = json.dumps(
        {"model": MODEL, "prompt": prompt, "schema": schema.__name__, "temperature": temp},
        ensure_ascii=False, sort_keys=True,
    )
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _cached(key):
    ttl = _int_env("GEMINI_CACHE_TTL", 3600)
    if ttl == 0:
        return None
    try:
        with open(_cache_path(), encoding="utf-8") as stream:
            entry = json.load(stream).get(key)
        if entry and time.time() - entry["created"] <= ttl:
            log.info("[Brain] Réponse en cache utilisée (clé %s)", key[:10])
            return entry["value"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return None


def _store_cache(key, value):
    path = _cache_path()
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        try:
            with open(path, encoding="utf-8") as stream:
                cache = json.load(stream)
        except (OSError, ValueError):
            cache = {}
        cache[key] = {"created": time.time(), "value": value}
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(cache, stream, ensure_ascii=False)
    except OSError as exc:
        log.warning("[Brain] Cache non enregistré: %s", exc)


def _retry_after(exc):
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", {}) or {}
    value = headers.get("Retry-After") or headers.get("retry-after")
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        try:
            return max(0.0, parsedate_to_datetime(value).timestamp() - time.time())
        except (TypeError, ValueError, OverflowError):
            return None


def _api_code(exc):
    try:
        return int(getattr(exc, "code", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _message(exc):
    return str(getattr(exc, "message", "") or exc).lower()


def _is_exhausted_quota(exc):
    message = _message(exc)
    return any(token in message for token in (
        "quota", "resource exhausted", "billing", "daily limit", "per day",
    ))


def _client():
    timeout = _int_env("GEMINI_TIMEOUT_MS", 60000, minimum=1000)
    # The SDK retry layer is disabled so this module owns the request budget.
    retry_options = types.HttpRetryOptions(attempts=1)
    http_options = types.HttpOptions(timeout=timeout, retry_options=retry_options)
    return genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options=http_options)


def _gen(prompt, schema, temp=0.2):
    """Generate one JSON response with bounded, observable retries."""
    key = _cache_key(prompt, schema, temp)
    cached = _cached(key)
    if cached is not None:
        return cached

    client = _client()
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=schema,
        temperature=temp,
    )
    attempts = _int_env("GEMINI_MAX_ATTEMPTS", 3, minimum=1)
    base_delay = max(float(os.getenv("GEMINI_BACKOFF_SECONDS", "5")), 0.0)
    max_delay = max(float(os.getenv("GEMINI_MAX_BACKOFF_SECONDS", "60")), base_delay)
    last_error = None

    for attempt in range(1, attempts + 1):
        try:
            response = client.models.generate_content(
                model=MODEL, contents=prompt, config=config,
            )
            value = json.loads(response.text)
            _store_cache(key, value)
            log.info("[Brain] Gemini OK (tentative %s/%s)", attempt, attempts)
            return value
        except errors.APIError as exc:
            last_error = exc
            code = _api_code(exc)
            if code == 429 and _is_exhausted_quota(exc):
                raise BrainPermanentError(
                    "Quota Gemini épuisé; aucun retry local ne sera effectué."
                ) from exc
            retryable = code == 429 or code >= 500
            kind = "rate-limit" if code == 429 else "serveur"
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout, httpx.TimeoutException) as exc:
            last_error = exc
            retryable = True
            kind = "réseau/DNS"
        except OSError as exc:
            last_error = exc
            retryable = True
            kind = "réseau/DNS"
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise BrainPermanentError("Réponse Gemini invalide ou incompatible avec le schéma.") from exc

        if not retryable:
            raise BrainPermanentError(f"Erreur Gemini non récupérable (HTTP {code}).") from last_error
        if attempt >= attempts:
            break
        retry_after = _retry_after(last_error)
        delay = retry_after if retry_after is not None else min(max_delay, base_delay * (2 ** (attempt - 1)))
        delay = min(max_delay, delay + random.uniform(0, max(0.1, delay * 0.25)))
        log.warning(
            "[Brain] %s (tentative %s/%s); prochain essai dans %.1fs",
            kind, attempt, attempts, delay,
        )
        time.sleep(delay)

    raise BrainTransientError(
        f"Gemini indisponible après {attempts} tentative(s): {last_error}"
    ) from last_error


class SkillGroup(BaseModel):
    category: str
    items: list[str]

class Item(BaseModel):
    title: str
    period: str
    org: str
    bullets: list[str]

class Exp(BaseModel):
    role: str
    company: str
    period: str
    details: str

class Proj(BaseModel):
    name: str
    year: str
    stack: list[str]
    description: str

class Lang(BaseModel):
    name: str
    level: str

class Profile(BaseModel):
    name: str
    title: str
    email: str
    phone: str
    location: str
    linkedin: str
    github: str
    summary: str
    skill_groups_cv: list[SkillGroup]
    experiences: list[Exp]
    projects: list[Proj]
    education: list[Item]
    certifications: list[Item]
    languages: list[Lang]
    soft_skills: list[str]
    hobbies: list[str]

def extract_profile(cv_text):
    return _gen(
        "Extrais fidèlement le profil de ce CV. N'invente RIEN, ne reformule pas les faits.\n\n" + cv_text,
        Profile,
        0.0,
    )


class Queries(BaseModel):
    queries: list[str]

def queries(profile):
    light = {
        "title": profile.get("title"),
        "skills": profile.get("skills", [])[:70],
        "projects": [p["name"] for p in profile.get("projects", [])],
        "location": profile.get("location"),
    }
    p = f"""Génère 4 requêtes de recherche web courtes pour trouver des offres d'emploi/stage RÉCENTES
(Maroc, Casablanca en priorité, ou remote) qui mentionnent une adresse email de candidature.
Varie les angles: développeur Full Stack Laravel/Vue.js, développeur mobile Android/Kotlin/Flutter, et Data/ML/IA (stage ou junior).
Exemple: stage "Laravel" Casablanca candidature email "@"
Profil: {json.dumps(light, ensure_ascii=False)}"""
    return _gen(p, Queries, 0.5)["queries"]


class Highlight(BaseModel):
    name: str
    bullets: list[str]

class Pkg(BaseModel):
    is_valid_job_offer: bool
    email_is_recruitment_contact: bool
    score: int
    reject_reason: str
    company_name: str
    job_title: str
    contract_type: str
    offer_location: str
    offer_summary: str
    match_reasons: list[str]
    missing_skills: list[str]
    language: str
    tailored_title: str
    tailored_summary: str
    skills_order: list[str]
    project_highlights: list[Highlight]
    letter_object: str
    letter_greeting: str
    letter_paragraphs: list[str]
    letter_closing: str
    email_subject: str
    email_body: str

def package(profile, snippet, email):
    p = f"""Tu es un expert en recrutement IT. Un candidat veut postuler à une annonce trouvée sur le web (email détecté: {email}).

ANALYSE DE L'OFFRE:
- is_valid_job_offer: vraie offre IT/dev/data/IA (emploi ou stage) pertinente pour le profil.
- email_is_recruitment_contact: cet email est bien un contact de recrutement pour cette offre (pas une personne privée, pas support/newsletter).
- score 0-100: adéquation profil/offre. reject_reason: raison courte si pas valide, sinon "".
- contract_type: Stage / CDI / CDD / Freelance / Alternance / Inconnu. offer_location: ville/pays/remote ou "Inconnu".
- offer_summary: 2-3 phrases (missions, profil recherché, technologies) tirées UNIQUEMENT de l'annonce.
- match_reasons: 2-4 points précis où le profil correspond. missing_skills: compétences demandées que le profil n'a pas (liste honnête, éventuellement vide).
- language: "fr" ou "en" (langue de l'annonce).

Le profil contient aussi training_programme (formation suivie) et skill_groups: tu peux t'y référer pour la lettre, sans inventer de projets.

RÈGLE ABSOLUE: n'invente RIEN. Compétences, projets, diplômes, expériences, chiffres: uniquement ce qui est dans le profil. Pour l'entreprise, n'utilise que ce qui est dans l'annonce.
Le candidat a un niveau de français et d'anglais A2: rédige dans un style clair et simple, phrases courtes, sans tournures sophistiquées.

CV ADAPTÉ:
- tailored_title: intitulé ciblant le poste. tailored_summary: 3-4 phrases percutantes.
- skills_order: 15 à 25 compétences, UNIQUEMENT parmi profile.skills (noms EXACTS), les plus pertinentes pour l'annonce d'abord (privilégie web/mobile ou ML/data selon l'annonce).
- project_highlights: 3 à 4 projets (noms EXACTS du profil), 2 bullets chacun, formulés comme réalisations (verbe d'action + stack + résultat), fondés uniquement sur la description/stack du projet. Choisis les projets les plus proches de l'annonce.

LETTRE DE MOTIVATION (250-330 mots, ton professionnel et sincère, zéro phrase creuse/générique):
1. Accroche liée à l'annonce: poste visé, ce qui correspond au profil.
2. Parcours et formation pertinents pour le poste.
3. Deux projets concrets: stack, ce qui a été réalisé, lien avec les besoins de l'annonce.
4. Motivation, valeur apportée, disponibilité, demande d'entretien.
letter_object: objet. letter_greeting: formule d'appel. letter_paragraphs: 4 paragraphes. letter_closing: formule de politesse.

EMAIL: email_subject clair (poste + nom). email_body court (60-90 mots) qui présente la candidature et mentionne CV + lettre en pièces jointes; signé avec nom et téléphone. Sans placeholder.

PROFIL: {json.dumps(profile, ensure_ascii=False)}

ANNONCE: {snippet}"""
    return _gen(p, Pkg, 0.3)
