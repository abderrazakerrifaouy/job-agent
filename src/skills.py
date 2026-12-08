import json
from pathlib import Path

def _load(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None

def merge(profile, comp_path="config/competences.json", ml_path="config/ml_skills.json"):
    """Fusionne: compétences du CV (par catégorie) + programme de formation + ML. Dédupliqué."""
    groups, seen = {}, set()
    def add(cat, name):
        if name.lower() not in seen:
            seen.add(name.lower())
            groups.setdefault(cat, []).append(name)
    for cat, names in profile.get("skills_by_category", {}).items():
        for n in names:
            add(cat, n)
    for cat, names in profile.get("skill_groups", {}).items():
        for n in names:
            add(cat, n)
    comp = _load(comp_path)
    training = []
    if comp:
        for ph in comp["phases"]:
            training.append({"phase": ph["titre"], "periode": ph["periode"]})
            for c in ph["competences"]:
                add(c["categorie"], c["nom"])
    for cat, names in (_load(ml_path) or {}).items():
        for n in names:
            add(cat, n)
    for s in profile.get("skills", []):
        add("Autres", s)
    out = dict(profile)
    out["skill_groups"] = groups
    out["skills"] = [n for g in groups.values() for n in g]
    out["training_programme"] = ({"intitule": comp["programme"], "annee": comp["annee"], "phases": training} if comp else None)
    return out
