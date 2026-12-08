import base64, hashlib, os, re, tempfile
from datetime import date
from pathlib import Path
from jinja2 import Template
from weasyprint import HTML

NAVY, GOLD = "#1b2a3e", "#c49a4b"
LEVEL_PCT = {"natif": 100, "c2": 95, "c1": 90, "b2": 70, "b1": 55, "a2": 30, "a1": 15}

CV = Template("""<html><head><meta charset="utf-8"><style>
@page{size:A4;margin:12mm 0}
@page:first{margin:0 0 12mm 0}
body{font-family:'Lato','Helvetica Neue',Helvetica,Arial,sans-serif;font-size:9.3pt;color:#222;margin:0;line-height:1.3}
.hdr{background:{{navy}};color:#fff;padding:8mm 14mm 6mm 14mm;border-bottom:3mm solid {{gold}}}
.hdr table{border-collapse:collapse}.hdr td{vertical-align:middle}
.ph img{width:26mm;height:26mm;border-radius:50%;border:1mm solid {{gold}};margin-right:7mm}
h1{margin:0;font-size:22pt}.role{color:#e0b867;font-weight:bold;font-size:12pt;text-transform:uppercase;margin:1mm 0 2mm}
.ct{color:#e0b867;font-size:8.3pt}
.summary{margin:3mm 14mm 0;color:#333}
.cols{border-collapse:collapse;width:100%;margin-top:4mm}
.left{width:32%;vertical-align:top;padding:0 5mm 0 14mm}.right{vertical-align:top;padding:0 14mm 0 3mm}
h2{font-size:10.5pt;color:{{navy}};text-transform:uppercase;border-left:2mm solid {{gold}};border-bottom:.3mm solid {{gold}};padding:0 0 1mm 2mm;margin:4mm 0 2mm}
h2 small{font-weight:normal;text-transform:none;font-size:8.5pt}
.cat{color:{{gold}};font-weight:bold;margin-top:1.5mm}.names{font-size:8.3pt;color:#333}
.yr{float:right;color:#555}.org{color:{{gold}};font-style:italic}
.it{margin-bottom:3mm;page-break-inside:avoid}.it b.t{color:{{navy}}}
.pn{color:{{gold}};font-weight:bold;font-size:10pt}.stk{color:{{gold}};font-size:8.5pt;margin-bottom:.8mm}
ul{margin:.8mm 0 0 4mm;padding:0}li{margin-bottom:.6mm}
.lang{margin-bottom:2mm}.lb{background:#efebe0;height:1.6mm}.lb div{background:{{gold}};height:1.6mm}
.lv{float:right;color:#666;font-size:8pt}.soft li{list-style:none;margin-left:-4mm}
</style></head><body>
<div class="hdr"><table><tr>
{% if photo %}<td class="ph"><img src="{{photo}}"></td>{% endif %}
<td><h1>{{p.name}}</h1><div class="role">{{title}}</div>
<div class="ct">{{p.phone}} | {{email}}{% if p.linkedin %} | {{p.linkedin}}{% endif %}{% if p.github %} | {{p.github}}{% endif %}</div></td>
</tr></table></div>
{% if summary %}<div class="summary">{{summary}}</div>{% endif %}
<table class="cols"><tr>
<td class="left">
{% if p.certifications %}<h2>Certifications</h2>{% for c in p.certifications %}<div class="it"><span class="yr">{{c.period}}</span><b class="t">{{c.title}}</b><br><span class="org">{{c.org}}</span>
<ul>{% for b in c.bullets %}<li>{{b}}</li>{% endfor %}</ul></div>{% endfor %}{% endif %}
{% if langs %}<h2>Langues</h2>{% for l in langs %}<div class="lang"><b>{{l.name}}</b><span class="lv">{{l.level}}</span><div class="lb"><div style="width:{{l.pct}}%"></div></div></div>{% endfor %}{% endif %}
{% if p.soft_skills %}<h2>Soft skills</h2><ul class="soft">{% for s in p.soft_skills %}<li>{{s}}</li>{% endfor %}</ul>{% endif %}
{% if p.hobbies %}<h2>Loisirs</h2><div class="names">{{p.hobbies|join(', ')}}</div>{% endif %}
</td>
<td class="right">
<h2 style="margin-top:0">Compétences techniques</h2>
{% for cat, names in skills.items() %}<div class="cat">{{cat}}</div><div class="names">{{names|join(', ')}}</div>{% endfor %}
{% if p.education %}<h2>Formation</h2>{% for e in p.education %}<div class="it"><span class="yr">{{e.period}}</span><b class="t">{{e.title}}</b><br><span class="org">{{e.org}}</span>
<ul>{% for b in e.bullets %}<li>{{b}}</li>{% endfor %}</ul></div>{% endfor %}{% endif %}
{% if p.experiences %}<h2>Expériences</h2>{% for e in p.experiences %}<div class="it"><span class="yr">{{e.period}}</span><b class="t">{{e.role}}</b> — {{e.company}}<br>{{e.details}}</div>{% endfor %}{% endif %}
<h2>Projets {% if p.projects_note %}<small>({{p.projects_note}})</small>{% endif %}</h2>
{% for j in projects %}<div class="it"><span class="yr">{{j.year}}</span><div class="pn">{{j.name}}</div><div class="stk">{{j.stack|join(' • ')}}</div>
<ul>{% for b in j.bullets %}<li>{{b}}</li>{% endfor %}</ul></div>{% endfor %}
</td></tr></table></body></html>""", autoescape=True)

LETTER = Template("""<html><head><meta charset="utf-8"><style>
@page{size:A4;margin:20mm 22mm}
body{font-family:'Lato','Helvetica Neue',Helvetica,Arial,sans-serif;font-size:10.8pt;color:#222;line-height:1.5}
.me{border-left:1.5mm solid {{gold}};padding-left:4mm;margin-bottom:8mm}.me b{font-size:14pt;color:{{navy}}}
.small{color:#555;font-size:9.5pt}p{text-align:justify;margin:0 0 9px}.right{text-align:right}.obj{margin:14px 0 12px;color:{{navy}}}
</style></head><body>
<div class="me"><b>{{p.name}}</b><br><span class="small">{{title}}<br>{{email}} · {{p.phone}}<br>{{p.location}}</span></div>
<p class="right">{{p.location}}, {{today}}</p>
<p><b>{{to}}</b><br>{{company}}</p>
<p class="obj"><b>{{obj}}</b></p>
<p>{{greeting}}</p>
{% for para in paragraphs %}<p>{{para}}</p>{% endfor %}
<p>{{closing}}</p><p style="margin-top:18px"><b>{{p.name}}</b></p></body></html>""", autoescape=True)

def _name(company):
    return re.sub(r"\W+", "", company or "") or "Company"

def _photo(path="config/photo.jpg"):
    if os.path.exists(path):
        return "data:image/jpeg;base64," + base64.b64encode(Path(path).read_bytes()).decode()
    return ""

def _email(profile):
    return profile.get("email") or os.environ.get("USER_EMAIL", "")

def _write_pdf(html, pkg, out_dir, prefix):
    os.makedirs(out_dir, exist_ok=True)
    identity = f"{pkg.get('offer_url', '')}\n{html}"
    suffix = hashlib.sha256(identity.encode()).hexdigest()[:16]
    path = os.path.join(out_dir, f"{prefix}_{_name(pkg['company_name'])[:80]}_{suffix}.pdf")
    document = HTML(string=html).write_pdf()
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=out_dir, delete=False) as stream:
            temp_path = stream.name
            stream.write(document)
        os.replace(temp_path, path)
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)
    return path


def make_cv(profile, pkg, out_dir="data/generated_cvs"):
    base_skills = profile.get("skills", [])
    allowed = {skill.casefold(): skill for skill in base_skills}
    cat_of = {name: category for category, names in profile.get("skill_groups", {}).items() for name in names}
    ordered = [allowed[skill.casefold()] for skill in pkg["skills_order"] if skill.casefold() in allowed]
    chosen = list(dict.fromkeys(ordered))[:25] or base_skills[:20]
    skills = {}
    for skill in chosen:
        category = cat_of.get(skill, "Autres")
        skills.setdefault(category, []).append(skill)

    by_name = {project["name"].casefold(): project for project in profile.get("projects", [])}
    names = [highlight["name"].casefold() for highlight in pkg["project_highlights"]]
    selected = [by_name[name] for name in dict.fromkeys(names) if name in by_name][:4]
    if not selected:
        selected = list(by_name.values())[:3]
    projects = [{
        "name": project["name"], "year": project.get("year", ""), "stack": project.get("stack", []),
        "bullets": project.get("bullets") or [project.get("description", "")],
    } for project in selected]
    langs = [{"name": lang["name"], "level": lang["level"],
              "pct": LEVEL_PCT.get(lang["level"].lower().strip(), 50)} for lang in profile.get("languages", [])]
    html = CV.render(navy=NAVY, gold=GOLD, p=profile,
                     title=pkg["tailored_title"].strip() or profile.get("title", ""),
                     summary=pkg["tailored_summary"].strip() or profile.get("summary", ""),
                     skills=skills, projects=projects, langs=langs, photo=_photo(), email=_email(profile))
    return _write_pdf(html, pkg, out_dir, "CV")


def make_letter(profile, pkg, out_dir="data/generated_cvs"):
    fr = pkg.get("language", "fr") == "fr"
    html = LETTER.render(navy=NAVY, gold=GOLD, p=profile, title=pkg["tailored_title"], email=_email(profile),
                         today=date.today().strftime("%d/%m/%Y"),
                         to="À l'attention du Service Recrutement" if fr else "To the Hiring Team",
                         company=pkg["company_name"], obj=pkg["letter_object"], greeting=pkg["letter_greeting"],
                         paragraphs=pkg["letter_paragraphs"], closing=pkg["letter_closing"])
    return _write_pdf(html, pkg, out_dir, "Lettre")
