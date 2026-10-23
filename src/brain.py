import os
import json
import time
from pydantic import BaseModel
from google import genai
from google.genai import types, errors

# القائمة تحتوي على النموذج الأساسي ونماذج احتياطية في حال وجود ضغط (503)
MODELS = [
    os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
    "gemini-2.5-pro",
    "gemini-2.0-flash",
]

def _gen(prompt, schema, temp=0.2):
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    
    # تهيئة الإعدادات
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=schema,
        temperature=temp,
    )

    last_error = None
    # المحاولة حتى 5 مرات لتفادي أخطاء 503 (High Demand) و 429 (Rate Limit)
    for attempt in range(5):
        # اختيار النموذج الأساسي في أول محاولتين، ثم التبديل للاحتياطي إذا استمر الضغط
        model_name = MODELS[0] if attempt < 2 else MODELS[attempt % len(MODELS)]
        try:
            r = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=config,
            )
            # تهدئة بسيطة (ثانيتين) بعد كل طلب ناجح لتجنب حظر الكثافة
            time.sleep(2)
            return json.loads(r.text)
            
        except errors.APIError as e:
            last_error = e
            if e.code in (503, 429, 500):
                wait_time = (attempt + 1) * 10  # ينتظر 10 ثوانٍ، ثم 20، ثم 30...
                print(f"[Brain] السيرفر مشغول ({e.code}) على {model_name}. إعادة المحاولة بعد {wait_time} ثانية...")
                time.sleep(wait_time)
            else:
                raise e

    raise last_error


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
        0.0
    )


# ---------- requêtes de recherche ----------
class Queries(BaseModel):
    queries: list[str]

def queries(profile):
    light = {
        "title": profile.get("title"),
        "skills": profile.get("skills", [])[:70],
        "projects": [p["name"] for p in profile.get("projects", [])],
        "location": profile.get("location"),
    }
    p = f"""Génère 8 requêtes de recherche web courtes pour trouver des offres d'emploi/stage RÉCENTES
(Maroc, Casablanca en priorité, ou remote) qui mentionnent une adresse email de candidature.
Varie les angles: développeur Full Stack Laravel/Vue.js, développeur mobile Android/Kotlin/Flutter, et Data/ML/IA (stage ou junior).
Exemple: stage "Laravel" Casablanca candidature email "@"
Profil: {json.dumps(light, ensure_ascii=False)}"""
    return _gen(p, Queries, 0.5)["queries"]


# ---------- analyse d'une offre + génération de la candidature ----------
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