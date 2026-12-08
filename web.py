import os, threading, traceback
from collections import Counter
from dotenv import load_dotenv
load_dotenv()
from flask import Flask, Response, abort, redirect, render_template, request, send_file, url_for
from jinja2 import DictLoader
from src import cv, db, mailer

app = Flask(__name__)

STATUS_LABEL = {"draft": "À valider", "approved": "Approuvée", "sending": "Envoi…", "sent": "Envoyée",
                "failed": "Échec", "rejected": "Rejetée", "incomplete": "Via le lien / incomplète",
                "uncertain": "Envoi à vérifier"}
HUNT = {"running": False, "error": ""}
HUNT_LOCK = threading.Lock()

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
<form method="post" action="/run-hunt" style="margin:0"><button class="gold" {% if hunt.running %}disabled{% endif %}>{% if hunt.running %}Recherche en cours…{% else %}Rechercher et traiter la file{% endif %}</button></form></header>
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
<td>{{j.contract or ""}}<br><span class="mut">{{j.location or ""}}</span></td>
<td class="score {{'hi' if (j.score or 0)>=75 else 'mid' if (j.score or 0)>=60 else 'lo'}}">{{j.score}}</td>
<td>{{j.email}}</td><td><span class="badge s-{{j.status}}">{{labels[j.status]}}</span></td>
<td class="mut">{{j.updated[:16]}}</td></tr>
{% else %}<tr><td colspan="6" class="mut">Aucune offre ici pour l'instant.</td></tr>{% endfor %}</table>{% endblock %}"""

JOB = """{% extends 'base.html' %}{% block c %}
<p><a href="/">← Retour</a></p>
<h2 style="margin:0">{{j.company}} — {{j.title}}</h2>
<p><span class="badge s-{{j.status}}">{{labels[j.status]}}</span> &nbsp; Score <b class="score {{'hi' if (j.score or 0)>=75 else 'mid' if (j.score or 0)>=60 else 'lo'}}">{{j.score}}</b>
{% if j.status == "sent" %} &nbsp; <span class="mut">envoyée le {{j.updated}} UTC à {{j.email}}</span>{% endif %}</p>
{% if j.error %}<div class="msg">Erreur : {{j.error}}</div>{% endif %}
{% if j.reject_reason %}<div class="msg">Rejetée : {{j.reject_reason}}</div>{% endif %}
<div class="grid"><div>
<div class="box"><h3>L'offre</h3>
<p><b>{{j.contract or ""}}</b> · {{j.location or ""}}</p>
<p>{{j.summary or ""}}</p>
<p>Contact : <b>{{j.email}}</b><br>Source : <a href="{{j.url}}" target="_blank" rel="noopener">{{j.url}}</a>{% if j.application_url %}<br><a href="{{j.application_url}}">Lien de candidature</a>{% endif %}</p>
{% if j.validation_reason %}<p>{{j.validation_reason}}</p>{% endif %}
{% if reasons %}<p><b>Pourquoi ça correspond</b></p><ul>{% for r in reasons %}<li>{{r}}</li>{% endfor %}</ul>{% endif %}
{% if missing %}<p><b>Compétences manquantes</b><br>{% for s in missing %}<span class="chip bad">{{s}}</span>{% endfor %}</p>{% endif %}
<details><summary class="mut">Texte brut de l'annonce</summary><pre>{{j.offer}}</pre></details></div>
{% if j.subject %}<div class="box"><h3>Email envoyé / à envoyer</h3>
<form method="post" action="/job/{{j.id}}/save"><p class="mut">Objet</p><input type="text" name="subject" value="{{j.subject}}">
<p class="mut">Message (CV + lettre en pièces jointes)</p><textarea name="body">{{j.body}}</textarea>
{% if j.status in ['draft','approved','failed'] %}<button class="gray">Enregistrer les modifications</button>{% endif %}</form></div>
<div class="box"><h3>Lettre de motivation</h3>
<a href="/file/{{j.id}}/letter" target="_blank">Ouvrir le PDF de la lettre</a></div>{% endif %}
</div><div>
{% if j.pdf %}<div class="box"><h3>CV généré pour cette offre</h3>
<p><a href="/file/{{j.id}}/cv" target="_blank">Ouvrir le PDF du CV</a></p><iframe src="/file/{{j.id}}/cv"></iframe></div>{% endif %}
</div></div>
<div class="box"><h3>Actions</h3><form method="post" action="/job/{{j.id}}/act">
{% if j.status in ['draft','failed'] and j.email and j.pdf and j.letter %}<button class="ok" name="do" value="approve">Approuver</button>{% endif %}
{% if j.status in ['draft','approved','failed'] %}<button name="do" value="send" onclick="return confirm('Envoyer cette candidature maintenant ?')">Envoyer maintenant</button>{% endif %}
{% if j.status in ['approved','failed'] %}<button class="gray" name="do" value="draft">Remettre en brouillon</button>{% endif %}
{% if j.status in ['draft','approved','failed'] %}<button class="bad" name="do" value="reject">Rejeter</button>{% endif %}</form></div>
{% endblock %}"""

app.jinja_loader = DictLoader({"base.html": BASE, "index.html": INDEX, "job.html": JOB})

@app.before_request
def _auth():
    db.init()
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
    cur = request.args.get("s", "all")
    all_jobs = db.all_jobs()
    jobs = [j for j in all_jobs if j["status"] != "rejected"] if cur == "all" else db.by_status(cur)
    tabs = [("all", "Toutes"), ("draft", "À valider"), ("approved", "Approuvées"), ("sent", "Envoyées"),
            ("failed", "Échecs"), ("rejected", "Rejetées")]
    stats = Counter(j["status"] for j in all_jobs)
    stats["sent_today"] = db.sent_today()
    return render_template("index.html", jobs=jobs, st=stats, tabs=tabs, cur=cur,
                           limit=os.getenv("DAILY_LIMIT", "10"))

@app.route("/job/<int:jid>")
def job(jid):
    j = db.get(jid) or abort(404)
    return render_template("job.html", j=j, reasons=(j["reasons"] or "").splitlines(),
                           missing=(j["missing"] or "").split(", ") if j["missing"] else [])

@app.route("/job/<int:jid>/save", methods=["POST"])
def save(jid):
    j = db.get(jid) or abort(404)
    if j["status"] in ("draft", "approved", "failed"):
        db.update_text(jid, request.form["subject"], request.form["body"])
    return redirect(url_for("job", jid=jid, msg="Modifications enregistrées"))

@app.route("/job/<int:jid>/act", methods=["POST"])
def act(jid):
    j = db.get(jid) or abort(404)
    do = request.form.get("do")
    if do == "send":
        ok, error = mailer.send_job(j, cv.sender_name(), manual=True)
        message = "Envoyée" if ok else error
    else:
        transitions = {"approve": "approved", "reject": "rejected", "draft": "draft"}
        if do not in transitions:
            abort(400)
        message = "Statut mis à jour." if db.set_status(jid, transitions[do]) else "Action indisponible."
    return redirect(url_for("job", jid=jid, msg=message))


@app.route("/file/<int:jid>/<kind>")
def file(jid, kind):
    j = db.get(jid) or abort(404)
    path = j.get({"cv": "pdf", "letter": "letter"}.get(kind, ""), "")
    root = os.path.realpath("data/generated_cvs")
    if not path or os.path.commonpath([root, os.path.realpath(path)]) != root or not os.path.exists(path):
        abort(404)
    return send_file(os.path.realpath(path), mimetype="application/pdf")

def _hunt_bg():
    try:
        import main as agent
        agent.cmd_run()
    except Exception as e:
        traceback.print_exc(); HUNT["error"] = str(e)[:300]
    finally:
        with HUNT_LOCK:
            HUNT["running"] = False

@app.route("/run-hunt", methods=["POST"])
def run_hunt():
    with HUNT_LOCK:
        if not HUNT["running"]:
            HUNT.update(running=True, error="")
            threading.Thread(target=_hunt_bg, daemon=True).start()
    return redirect("/?msg=Recherche lancée en arrière-plan (actualise la page dans quelques minutes).")

if __name__ == "__main__":
    db.init()
    app.run(host=os.getenv("WEB_HOST", "127.0.0.1"), port=int(os.getenv("WEB_PORT", "5000")))
