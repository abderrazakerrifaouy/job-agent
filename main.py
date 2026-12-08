import argparse, json, os, random, time
from dotenv import load_dotenv
load_dotenv()
from src import db, cv, hunter, brain, render, mailer
from src.offers import validate_offer

def _search_cfg():
    try:
        return json.load(open("config/search.json", encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}

def _extras(pkg):
    return dict(contract=pkg.get("contract_type", ""), location=pkg.get("offer_location", ""),
                summary=pkg.get("offer_summary", ""), reasons="\n".join(pkg.get("match_reasons", [])),
                missing=", ".join(pkg.get("missing_skills", [])), reject_reason=pkg.get("reject_reason", ""))

def cmd_hunt():
    db.init()
    max_offers = int(os.getenv("MAX_OFFERS", "4"))
    valid_offers = 0
    cfg = _search_cfg()
    profile = cv.load_profile()
    qs = brain.queries(profile) + cfg.get("extra_queries", [])
    min_score = int(os.getenv("MIN_SCORE", "60"))
    auto = int(os.getenv("AUTO_APPROVE_MIN_SCORE", "0"))
    blocked = {c.lower() for c in cfg.get("blocked_companies", [])}
    for o in hunter.hunt(qs, cfg):
        if valid_offers >= max_offers:
            break
        existing = db.all_jobs()
        validation = validate_offer(
            o,
            seen_urls=[j.get("url", "") for j in existing],
            seen_emails=[j.get("email", "") for j in existing],
        )
        if validation["status"] != "valid":
            db.add(o.get("email", ""), "", "", o.get("url", ""), 0, "", "", "", "",
                   "rejected" if validation["status"] != "incomplete" else "incomplete",
                   o.get("snippet", ""), offer_status=validation["status"],
                   validation_reason=validation["reason"], application_url=o.get("application_url", ""))
            continue
        try:
            pkg = brain.package(profile, o["snippet"], o["email"])
        except brain.BrainError as e:
            print(f"[Brain] Offre ignorée après échec du packaging ({type(e).__name__}): {e}")
            continue
        pkg["offer_url"] = o.get("url", "")
        extras = _extras(pkg)
        extras["offer_status"] = "valid"
        extras["application_url"] = o.get("application_url", "")
        if (pkg["company_name"] or "").lower() in blocked:
            extras["reject_reason"] = "Entreprise bloquée dans config/search.json"
            ok = False
        else:
            ok = pkg["is_valid_job_offer"] and pkg["score"] >= min_score
            if o.get("email") and not pkg["email_is_recruitment_contact"]:
                ok = False
        if not ok:
            extras["offer_status"] = "invalid"
            extras["validation_reason"] = extras["reject_reason"] or pkg.get(
                "reject_reason", "L'offre ne respecte pas les critères de validité."
            )
            db.add(o["email"], pkg["company_name"], pkg["job_title"], o["url"], pkg["score"],
                   "", "", "", "", "rejected", o["snippet"], **extras)
            continue
        pdf = render.make_cv(profile, pkg)
        letter = render.make_letter(profile, pkg)
        status = "approved" if o.get("email") and auto and pkg["score"] >= auto else "draft"
        if not o.get("email"):
            status = "incomplete"
            extras["validation_reason"] = "Lien de candidature conservé; aucun email inventé."
        db.add(o["email"], pkg["company_name"], pkg["job_title"], o["url"], pkg["score"],
               pkg["email_subject"], pkg["email_body"], pdf, letter, status, o["snippet"], **extras)
        valid_offers += 1
        print(f"[{status}] {pkg['company_name']} | {pkg['job_title']} | {pkg['score']}")
        if valid_offers >= max_offers:
            break

def cmd_review():  # version terminal; le dashboard web fait la même chose
    db.init()
    for j in db.by_status("draft"):
        print("\n" + "=" * 70)
        print(f"{j['company']} — {j['title']} | score {j['score']}\nTo: {j['email']}\nURL: {j['url']}\nCV: {j['pdf']}\nLettre: {j['letter']}")
        print(f"\nSujet: {j['subject']}\n\n{j['body']}")
        a = input("\n[a]pprouver / [r]ejeter / [Entrée] plus tard : ").strip().lower()
        if a == "a": db.set_status(j["id"], "approved")
        elif a == "r": db.set_status(j["id"], "rejected")

def cmd_send():
    db.init()
    name = cv.load_profile()["name"]
    left = int(os.getenv("DAILY_LIMIT", "10")) - db.sent_today()
    for j in db.by_status("approved")[:max(left, 0)]:
        ok, err = mailer.send_job(j, name)
        print("✅ envoyé à" if ok else f"❌ échec ({err}) pour", j["email"])
        time.sleep(random.randint(30, 90))

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["hunt", "review", "send"])
    {"hunt": cmd_hunt, "review": cmd_review, "send": cmd_send}[ap.parse_args().cmd]()
