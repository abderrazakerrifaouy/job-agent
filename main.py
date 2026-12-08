import argparse
import json
import logging
import os
import random
import time

from dotenv import load_dotenv

load_dotenv()

from src import brain, cv, db, hunter, mailer, render
from src.offers import validate_offer

log = logging.getLogger(__name__)


def _search_cfg():
    try:
        with open("config/search.json", encoding="utf-8") as stream:
            return json.load(stream)
    except FileNotFoundError:
        return {}


def _extras(pkg):
    return dict(contract=pkg["contract_type"], location=pkg["offer_location"],
                summary=pkg["offer_summary"], reasons="\n".join(pkg["match_reasons"]),
                missing=", ".join(pkg["missing_skills"]), reject_reason=pkg["reject_reason"])


def cmd_hunt():
    db.init()
    max_offers = int(os.getenv("MAX_OFFERS", "4"))
    max_analyses = int(os.getenv("MAX_ANALYSES", "8"))
    if max_offers <= 0 or max_analyses <= 0:
        return
    cfg = _search_cfg()
    profile = cv.load_profile()
    queries = brain.queries(profile) + cfg.get("extra_queries", [])
    min_score = int(os.getenv("MIN_SCORE", "60"))
    auto = int(os.getenv("AUTO_APPROVE_MIN_SCORE", "0"))
    blocked = {company.strip().casefold() for company in cfg.get("blocked_companies", [])}
    known = db.processed_urls()
    prepared = analyses = 0
    offers = hunter.hunt(queries, cfg, seen_urls=known)
    try:
        for offer in offers:
            validation = validate_offer(offer)
            if validation["status"] == "valid":
                analyses += 1
            if _prepare_offer(offer, validation, profile, blocked, min_score, auto):
                prepared += 1
            if prepared >= max_offers or analyses >= max_analyses:
                break
    finally:
        offers.close()
        print(f"[HUNT] {prepared} candidature(s) préparée(s), {analyses} offre(s) analysée(s).")


def _prepare_offer(offer, validation, profile, blocked, min_score, auto):
    url, snippet = offer["url"], offer["snippet"]
    email = offer["email"]
    application_url = offer["application_url"]
    if validation["status"] != "valid":
        if validation["status"] != "invalid":
            db.add(email, "", offer.get("title", ""), url, 0, "", "", "", "",
                   "incomplete" if validation["status"] == "incomplete" else "rejected",
                   snippet, offer_status=validation["status"], validation_reason=validation["reason"],
                   application_url=application_url)
        return False

    try:
        pkg = brain.package(profile, snippet, email)
    except brain.BrainResponseError as exc:
        log.warning("[Brain] %s : %s", url, exc)
        return False
    pkg["offer_url"] = url
    extras = _extras(pkg)
    extras.update(offer_status="valid", application_url=application_url)
    company, title, score = pkg["company_name"], pkg["job_title"], pkg["score"]
    if email and not pkg["email_is_recruitment_contact"]:
        email = ""
    reason = ""
    if company.strip().casefold() in blocked:
        reason = "Entreprise bloquée dans config/search.json"
    elif not pkg["is_valid_job_offer"] or not company.strip() or not title.strip():
        reason = pkg["reject_reason"] or "L'annonce ne décrit pas une offre exploitable."
    elif score < min_score:
        reason = f"Score {score} inférieur au seuil MIN_SCORE={min_score}."
    elif not (email or application_url):
        extras.update(offer_status="incomplete", validation_reason="Contact de recrutement non confirmé.")
        db.add("", company, title, url, score, "", "", "", "", "incomplete", snippet, **extras)
        return False
    if reason:
        extras.update(offer_status="invalid", validation_reason=reason)
        db.add(email, company, title, url, score, "", "", "", "", "rejected", snippet, **extras)
        return False

    subject = " ".join(pkg["email_subject"].split())
    body = pkg["email_body"].strip()
    if not subject or not body or not any(p.strip() for p in pkg["letter_paragraphs"]):
        log.warning("[Brain] Email ou lettre vide pour %s", url)
        return False
    try:
        pdf = render.make_cv(profile, pkg)
        letter = render.make_letter(profile, pkg)
    except (OSError, ValueError):
        log.exception("[PDF] Impossible de préparer les pièces jointes pour %s", url)
        return False
    if email:
        status = "approved" if auto > 0 and score >= auto else "draft"
    else:
        status = "incomplete"
        extras["validation_reason"] = "Lien de candidature disponible. Aucun contact email confirmé."
    saved = db.add(email, company, title, url, score, subject, body, pdf, letter, status, snippet, **extras)
    if saved:
        print(f"[{status}] {company} | {title} | {score}")
    return saved


def cmd_review():
    db.init()
    for job in db.by_status("draft"):
        print("\n" + "=" * 70)
        print(f"{job['company']} — {job['title']} | score {job['score']}\nTo: {job['email']}\nURL: {job['url']}\nCV: {job['pdf']}\nLettre: {job['letter']}")
        print(f"\nSujet: {job['subject']}\n\n{job['body']}")
        choice = input("\n[a]pprouver / [r]ejeter / [Entrée] plus tard : ").strip().lower()
        if choice == "a":
            db.set_status(job["id"], "approved")
        elif choice == "r":
            db.set_status(job["id"], "rejected")


def cmd_send():
    db.init()
    left = int(os.getenv("DAILY_LIMIT", "10")) - db.sent_today()
    jobs = db.by_status("approved")[:max(left, 0)]
    if not jobs:
        return
    name = cv.sender_name()
    for index, job in enumerate(jobs):
        ok, error = mailer.send_job(job, name)
        print("✅ envoyé à" if ok else f"❌ échec ({error}) pour", job["email"])
        if ok and index + 1 < len(jobs):
            time.sleep(random.randint(30, 90))


def cmd_run():
    try:
        cmd_hunt()
    finally:
        cmd_send()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser()
    commands = {"hunt": cmd_hunt, "review": cmd_review, "send": cmd_send, "run": cmd_run}
    parser.add_argument("cmd", choices=commands)
    commands[parser.parse_args().cmd]()
