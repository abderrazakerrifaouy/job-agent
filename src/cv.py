import json, os
from pypdf import PdfReader
from . import brain, skills

PROFILE = "config/profile.json"

def load_profile(pdf="data/my_cv.pdf"):
    if os.path.exists(PROFILE):
        return skills.merge(json.load(open(PROFILE, encoding="utf-8")))
    text = "\n".join(p.extract_text() or "" for p in PdfReader(pdf).pages)
    prof = brain.extract_profile(text)
    prof["skills_by_category"] = {g["category"]: g["items"] for g in prof.pop("skill_groups_cv", [])}
    prof["skills"] = []
    os.makedirs("config", exist_ok=True)
    json.dump(prof, open(PROFILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"-> {PROFILE} créé: vérifie-le (c'est ta source de vérité).")
    return skills.merge(prof)
