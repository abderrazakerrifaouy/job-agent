import os, threading, traceback
from dotenv import load_dotenv
load_dotenv()
from flask import Flask, Response, abort, redirect, render_template, request, send_file
from jinja2 import DictLoader
from src import db

app = Flask(__name__)

STATUS_LABEL = {"draft": "À valider", "approved": "Approuvée", "sending": "Envoi…", "sent": "Envoyée",
                "failed": "Échec", "rejected": "Rejetée"}
HUNT = {"running": False, "error": ""}

BASE = """<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Job Agent</title><style>
:root{--navy:#1b2a3e;--gold:#c49a4b;--bg:#f5f3ee;--card:#fff;--tx:#222;--mut:#6b7280;--ok:#16a34a;--warn:#d97706;--bad:#dc2626}
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--tx)}
header{background:var(--navy);color:#fff;padding:14px 24px;border-bottom:4px solid var(--gold);display:flex;justify-content:space-between;align-items:center}
header a{color:#fff;text-decoration:none;font-weight:700;font-size:18px}main{max-width:1200px;margin:0 auto;padding:20px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:12px;margin-bottom:18px}
.stat{background:var(--card);border-radius:10px;padding:14px;border-left:4px solid var(--gold)}.stat b{font-size:26px;display:block}.stat span{color:var(--mut);font-size:13px}
.tabs{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:14px}.tabs a{padding:7px 14px;border-radius:20px;background:#e8e4da;color:var(--tx);text-decoration:none;font-size:14px}.tabs a.on{background:var(--navy);color:#fff}
table{width:100%;border-collapse:collapse;background:var(--card);border-radius:10px;overflow:hidden}th,td{padding:10px 12px;text-align:left;border-bottom:1px solid #eee;font-size:14px;vertical-align:top}
th{background:#faf8f3;color:var(--mut);font-weight:600}tr:hover td{background:#fcfbf8}a{color:var(--navy)}
.badge{display:inline-block;padding:2px 10px;border-radius:12px;font-size:12px;font-weight:600;color:#fff}
.s-draft{background:var(--warn)}.s-approved{background:#2563eb}.s-sending{background:#7c3aed}.s-sent{background:var(--ok)}.s-failed{background:var(--bad)}.s-rejected{background:#9ca3af}
.score{font-weight:700}.hi{color:var(--ok)}.mid{color:var(--warn)}.lo{color:var(--bad)}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px}@media(max-width:900px){.grid{grid-template-columns:1fr}}
.box{background:var(--card);border-radius:10px;padding:16px;margin-bottom:16px}.box h3{margin:0 0 10px;color:var(--navy);border-left:4px solid var(--gold);padding-left:8px}
.chip{display:inline-block;background:#f1ece0;border-radius:12px;padding:2px 10px;margin:2px;font-size:13px}.chip.bad{background:#fde8e8}
input[type=text],textarea{width:100%;padding:8px;border:1px solid #d6d3cb;border-radius:6px;font:inherit}textarea{min-height:170px}
button{border:0;border-radius:6px;padding:8px 14px;font-weight:600;cursor:pointer;color:#fff;background:var(--navy);margin:2px 4px 2px 0}
button.ok{background:var(--ok)}button.bad{background:var(--bad)}button.gold{background:var(--gold)}button.gray{background:#6b7280}
.msg{background:#fff7e0;border:1px solid var(--gold);padding:10px 14px;border-radius:8px;margin-bottom:14px}
iframe{width:100%;height:760px;border:1px solid #ddd;border-radius:6px}pre{white-space:pre-wrap;font-family:inherit;margin:0}
.mut{color:var(--mut);font-size:13px}p.para{margin:0 0 10px;line-height:1.5}
</style></head><body><header><a href="/">🎯 Job Agent</a>
<form method="post" action="/run-hunt" style="margin:0"><button class="gold" {% if hunt.running %}disabled{% endif %}>{% if hunt.running %}Recherche en cours…{% else %}Lancer la recherche{% endif %}</button></form></header>
<main>{% if request.args.get('msg') %}<div class="msg">{{request.args.get('msg')}}</div>{% endif %}
{% if hunt.error %}<div class="msg">Dernière erreur de recherche : {{hunt.error}}</div>{% endif %}
{% block c %}{% endblock %}</main></body></html>"""

INDEX = """{% extends 'base.html' %}{% block c %}
<div class="cards">
<div class="stat"><b>{{st.get('sent_today',0)}}/{{limit}}</b><span>envoyées aujourd'hui</span></div>
<div class="stat"><b>{{st.get('draft',0)}}</b><span>à valider</span></div>
<div class="stat"><b>{{st.get('approved',0)}}</b><span>approuvées</span></div>
<div class="stat"><b>{{st.get('sent',0)}}</b><span>envoyées (total)</span></div>
<div class="stat"><b>{{st.get('failed',0)}}</b><span>échecs</span></div>
<div class="stat"><b>{{st.get('rejected',0)}}</b><span>rejetées</span></div></div>
<div class="tabs">{% for key,label in tabs %}<a class="{{'on' if key==cur else ''}}" href="/?s={{key}}">{{label}}</a>{% endfor %}</div>
<table><tr><th>Entreprise / Poste</th><th>Contrat · Lieu</th><th>Score</th><th>Contact</th><th>Statut</th><th>Date</th></tr>
{% for j in jobs %}<tr onclick="location='/job/{{j.id}}'" style="cursor:pointer">
<td><a href="/job/{{j.id}}"><b>{{j.company or '—'}}</b></a><br><span class="mut">{{j.title}}</span></td>
<td>{{j.a.get('contract_type','')}}<br><span class="mut">{{j.a.get('offer_location','')}}</span></td>
<td class="score {{'hi' if (j.score or 0)>=75 else 'mid' if (j.score or 0)>=60 else 'lo'}}">{{j.score}}</td>
<td>{{j.email}}</td><td><span class="badge s-{{j.status}}">{{labels[j.status]}}</span></td>
<td class="mut">{{(j.sent_at or j.created or '')[:16]}}</td></tr>
{% else %}<tr><td colspan="6" class="mut">Aucune offre ici pour l'instant.</td></tr>{% endfor %}</table>{% endblock %}"""

JOB = """{% extends 'base.html' %}{% block c %}
<p><a href="/">← Retour</a></p>
<h2 style="margin:0">{{j.company}} — {{j.title}}</h2>
<p><span class="badge s-{{j.status}}">{{labels[j.status]}}</span> &nbsp; Score <b class="score {{'hi' if (j.score or 0)>=75 else 'mid' if (j.score or 0)>=60 else 'lo'}}">{{j.score}}</b>
{% if j.sent_at %} &nbsp; <span class="mut">envoyée le {{j.sent_at}} UTC à {{j.email}}</span>{% endif %}</p>
{% if j.error %}<div class="msg">Erreur : {{j.error}}</div>{% endif %}
{% if a.reject_reason %}<div class="msg">Rejetée : {{a.reject_reason}}</div>{% endif %}
<div class="grid"><div>
<div class="box"><h3>L'offre</h3>
<p><b>{{a.get('contract_type','')}}</b> · {{a.get('offer_location','')}}</p>
<p>{{a.get('offer_summary','')}}</p>
<p>Contact : <b>{{j.email}}</b><br>Source : <a href="{{j.url}}" target="_blank" rel="noopener">{{j.url}}</a></p>
{% if a.match_reasons %}<p><b>Pourquoi ça correspond</b></p><ul>{% for r in a.match_reasons %}<li>{{r}}</li>{% endfor %}</ul>{% endif %}
{% if a.missing_skills %}<p><b>Compétences manquantes</b><br>{% for s in a.missing_skills %}<span class="chip bad">{{s}}</span>{% endfor %}</p>{% endif %}
<details><summary class="mut">Texte brut de l'annonce</summary><pre>{{j.snippet}}</pre></details></div>
{% if j.subject %}<div class="box"><h3>Email envoyé / à envoyer</h3>
<form method="post" action="/job/{{j.id}}/save"><p class="mut">Objet</p><input type="text" name="subject" value="{{j.subject}}">
<p class="mut">Message (CV + lettre en pièces jointes)</p><textarea name="body">{{j.body}}</textarea>
{% if j.status in ['draft','approved','failed'] %}<button class="gray">Enregistrer les modifications</button>{% endif %}</form></div>
<div class="box"><h3>Lettre de motivation</h3><p><b>{{a.get('letter_object','')}}</b></p><p class="para">{{a.get('letter_greeting','')}}</p>
{% for p in a.get('letter_paragraphs',[]) %}<p class="para">{{p}}</p>{% endfor %}<p class="para">{{a.get('letter_closing','')}}</p>
<a href="/file/{{j.id}}/letter" target="_blank">Ouvrir le PDF de la lettre</a></div>{% endif %}
</div><div>
{% if j.pdf %}<div class="box"><h3>CV généré pour cette offre</h3>
<p class="mut">Titre ciblé : <b>{{a.get('tailored_title','')}}</b></p>
{% if a.skills_order %}<p>{% for s in a.skills_order[:25] %}<span class="chip">{{s}}</span>{% endfor %}</p>{% endif %}
<p><a href="/file/{{j.id}}/cv" target="_blank">Ouvrir le PDF du CV</a></p><iframe src="/file/{{j.id}}/cv"></iframe></div>{% endif %}
</div></div>
<div class="box"><h3>Actions</h3><form method="post" action="/job/{{j.id}}/act">
{% if j.status in ['draft','failed','rejected'] %}<button class="ok" name="do" value="approve">Approuver</button>{% endif %}
{% if j.status in ['draft','approved','failed'] %}<button name="do" value="send" onclick="return confirm('Envoyer maintenant à {{j.email}} ?')">Envoyer maintenant</button>{% endif %}
{% if j.status in ['approved','failed'] %}<button class="gray" name="do" value="draft">Remettre en brouillon</button>{% endif %}
{% if j.status in ['draft','approved','failed'] %}<button class="bad" name="do" value="reject">Rejeter</button>{% endif %}</form></div>
{% endblock %}"""

app.jinja_loader = DictLoader({"base.html": BASE, "index.html": INDEX, "job.html": JOB})

@app.before_request
def _auth():
    pw = os.getenv("WEB_PASSWORD")
    if pw:
        a = request.authorization
        if not a or a.password != pw:
            return Response("Authentification requise", 401, {"WWW-Authenticate": 'Basic realm="Job Agent"'})

@app.context_processor
def _ctx():
    return {"hunt": HUNT, "labels": STATUS_LABEL}

@app.route("/")
def index():
    db.init()
    cur = request.args.get("s", "all")
    jobs = db.list_jobs(exclude=["rejected"]) if cur == "all" else db.list_jobs(status=cur)
    tabs = [("all", "Toutes"), ("draft", "À valider"), ("approved", "Approuvées"), ("sent", "Envoyées"),
            ("failed", "Échecs"), ("rejected", "Rejetées")]
    return render_template("index.html", jobs=jobs, st=db.stats(), tabs=tabs, cur=cur,
                           limit=os.getenv("DAILY_LIMIT", "10"))

@app.route("/job/<int:jid>")
def job(jid):
    j = db.get(jid) or abort(404)
    return render_template("job.html", j=j, a=j["a"])

@app.route("/job/<int:jid>/save", methods=["POST"])
def save(jid):
    j = db.get(jid) or abort(404)
    if j["status"] in ("draft", "approved", "failed"):
        db.update(jid, subject=request.form["subject"], body=request.form["body"])
    return redirect(f"/job/{jid}?msg=Modifications enregistrées")

@app.route("/job/<int:jid>/act", methods=["POST"])
def act(jid):
    j = db.get(jid) or abort(404)
    do = request.form.get("do")
    if do == "approve":
        db.set_status(jid, "approved"); msg = "Approuvée : elle partira au prochain envoi automatique."
    elif do == "reject":
        db.set_status(jid, "rejected"); msg = "Rejetée."
    elif do == "draft":
        db.set_status(jid, "draft"); msg = "Remise en brouillon."
    elif do == "send":
        if db.sent_today() >= int(os.getenv("DAILY_LIMIT", "10")):
            msg = "Limite journalière atteinte (DAILY_LIMIT)."
        else:
            import main as agent
            ok, err = agent.send_job(j)
            msg = "Envoyée ✅" if ok else f"Échec : {err}"
    else:
        abort(400)
    return redirect(f"/job/{jid}?msg={msg}")

@app.route("/file/<int:jid>/<kind>")
def file(jid, kind):
    j = db.get(jid) or abort(404)
    path = j.get({"cv": "pdf", "letter": "letter"}.get(kind, ""), "")
    root = os.path.abspath("data/generated_cvs")
    if not path or os.path.commonpath([root, os.path.abspath(path)]) != root or not os.path.exists(path):
        abort(404)
    return send_file(os.path.abspath(path), mimetype="application/pdf")

def _hunt_bg():
    HUNT.update(running=True, error="")
    try:
        import main as agent
        agent.cmd_hunt()
    except Exception as e:
        traceback.print_exc(); HUNT["error"] = str(e)[:300]
    finally:
        HUNT["running"] = False

@app.route("/run-hunt", methods=["POST"])
def run_hunt():
    if not HUNT["running"]:
        threading.Thread(target=_hunt_bg, daemon=True).start()
    return redirect("/?msg=Recherche lancée en arrière-plan (actualise la page dans quelques minutes).")

if __name__ == "__main__":
    db.init()
    app.run(host=os.getenv("WEB_HOST", "127.0.0.1"), port=int(os.getenv("WEB_PORT", "5000")))
