import json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import streamlit as st
from dotenv import load_dotenv
load_dotenv()
from src import db, mailer

st.set_page_config(page_title="Job Agent", page_icon="📬", layout="wide")

pw = os.getenv("DASHBOARD_PASSWORD")
if pw and not st.session_state.get("auth"):
    entered = st.text_input("Mot de passe", type="password")
    if entered:
        if entered == pw:
            st.session_state.auth = True
            st.rerun()
        st.error("Mot de passe incorrect")
    st.stop()

db.init()
ICON = {"draft": "📝", "incomplete": "🟡", "approved": "✅", "sending": "⏳", "uncertain": "⚠️", "sent": "📤", "failed": "⚠️", "rejected": "🚫"}

def profile_name():
    try:
        return json.load(open("config/profile.json", encoding="utf-8"))["name"]
    except Exception:
        return os.getenv("USER_EMAIL", "")

def show_pdf(path, key):
    if not path or not os.path.exists(path):
        st.info("Fichier introuvable.")
        return
    data = open(path, "rb").read()
    st.download_button("⬇️ Télécharger", data, file_name=os.path.basename(path), mime="application/pdf", key=key)
    try:
        import fitz
        for page in fitz.open(stream=data, filetype="pdf"):
            st.image(page.get_pixmap(dpi=110).tobytes("png"), width="stretch")
    except Exception as e:
        st.warning(f"Aperçu indisponible : {e}")

if "flash" in st.session_state:
    kind, msg = st.session_state.pop("flash")
    getattr(st, kind)(msg)

st.title("📬 Job Agent")
tab_jobs, tab_cfg = st.tabs(["Candidatures", "Configuration"])

with tab_jobs:
    jobs = db.all_jobs()
    cols = st.columns(len(ICON) + 1)
    for col, (s, icon) in zip(cols, ICON.items()):
        col.metric(f"{icon} {s}", sum(1 for j in jobs if j["status"] == s))
    cols[-1].metric("Envoyés aujourd'hui", db.sent_today())

    flt = st.multiselect("Statuts affichés", list(ICON), default=["draft", "incomplete", "approved", "sent", "failed", "sending", "uncertain"])
    shown = [j for j in jobs if j["status"] in flt]
    if not shown:
        st.info("Aucune candidature pour ce filtre. Lance le DAG `job_hunter` (ou `python main.py hunt`).")
    else:
        st.dataframe(
            [{"id": j["id"], "statut": f"{ICON.get(j['status'], '')} {j['status']}", "entreprise": j["company"],
              "poste": j["title"], "score": j["score"], "email": j["email"] or "—",
              "validation": j.get("offer_status") or "—", "date (UTC)": j["updated"]} for j in shown],
            width="stretch", hide_index=True)
        labels = {j["id"]: f"#{j['id']} · {j['company']} · {j['title']} · score {j['score']} · {j['status']}" for j in shown}
        jid = st.selectbox("Candidature", list(labels), format_func=labels.get)
        j = db.get(jid)

        left, right = st.columns(2)
        with left:
            st.subheader(f"{j['company']} — {j['title']}")
            st.caption(f"Score {j['score']} · {ICON.get(j['status'], '')} {j['status']} · {j['email'] or 'candidature via lien'} · {j['updated']} UTC")
            if j["url"]:
                st.markdown(f"[Voir l'annonce]({j['url']})")
            if j.get("application_url") and j["application_url"] != j["url"]:
                st.markdown(f"[Lien de candidature]({j['application_url']})")
            if j["error"]:
                st.error(j["error"])
            with st.expander("Analyse de l'offre", expanded=True):
                st.write(f"**Contrat :** {j.get('contract') or '—'} · **Lieu :** {j.get('location') or '—'}")
                if j.get("summary"):
                    st.write(j["summary"])
                if j.get("reasons"):
                    st.markdown("**Pourquoi ça colle :**\n" + "\n".join(f"- {r}" for r in j["reasons"].split("\n") if r))
                if j.get("missing"):
                    st.markdown(f"**Compétences demandées que tu n'as pas :** {j['missing']}")
                if j.get("reject_reason"):
                    st.warning(f"Rejet : {j['reject_reason']}")
                if j.get("validation_reason"):
                    st.info(f"Validation : {j['offer_status']} — {j['validation_reason']}")
            editable = j["status"] in ("draft", "approved", "failed")
            subject = st.text_input("Objet de l'email", j["subject"] or "", disabled=not editable, key=f"s{jid}")
            body = st.text_area("Corps de l'email", j["body"] or "", height=280, disabled=not editable, key=f"b{jid}")
            if j["status"] == "sent":
                st.success(f"Envoyé à {j['email']} le {j['updated']} UTC, avec CV et lettre de motivation en pièces jointes.")
            if editable:
                c1, c2, c3 = st.columns(3)
                if c1.button("💾 Sauver", key=f"save{jid}"):
                    db.update_text(jid, subject, body)
                    st.session_state.flash = ("success", "Texte sauvegardé.")
                    st.rerun()
                if c2.button("✅ Approuver", key=f"ok{jid}"):
                    db.update_text(jid, subject, body)
                    if db.set_status(jid, "approved"):
                        st.session_state.flash = ("success", "Approuvée : elle partira au prochain envoi.")
                    else:
                        st.session_state.flash = ("error", "Cette candidature ne peut pas être approuvée.")
                    st.rerun()
                if c3.button("🚫 Rejeter", key=f"ko{jid}"):
                    db.set_status(jid, "rejected")
                    st.rerun()
                confirm = st.checkbox("Je confirme l'envoi immédiat", key=f"cf{jid}")
                if st.button("📤 Envoyer maintenant", disabled=not confirm, key=f"now{jid}"):
                    db.update_text(jid, subject, body)
                    ok, err = mailer.send_job(j, profile_name(), manual=True)
                    st.session_state.flash = ("success", "Envoyée !") if ok else ("error", f"Échec : {err}")
                    st.rerun()
            elif j["status"] == "rejected" and j["pdf"]:
                if st.button("↩️ Remettre en brouillon", key=f"back{jid}"):
                    db.set_status(jid, "draft")
                    st.rerun()
        with right:
            t1, t2, t3 = st.tabs(["CV généré", "Lettre de motivation", "Annonce détectée"])
            with t1:
                show_pdf(j["pdf"], f"dlcv{jid}")
            with t2:
                show_pdf(j["letter"], f"dll{jid}")
            with t3:
                st.text(j["offer"] or "—")

with tab_cfg:
    files = {"Profil (issu du CV)": "config/profile.json", "Programme de formation": "config/competences.json",
             "Compétences ML": "config/ml_skills.json"}
    name = st.selectbox("Fichier", list(files))
    path = files[name]
    txt = open(path, encoding="utf-8").read() if os.path.exists(path) else "{}"
    new = st.text_area("JSON", txt, height=500, key=f"cfg_{name}")
    if st.button("💾 Enregistrer", key="cfgsave"):
        try:
            json.loads(new)
            open(path, "w", encoding="utf-8").write(new)
            st.success("Enregistré : pris en compte au prochain run.")
        except json.JSONDecodeError as e:
            st.error(f"JSON invalide : {e}")
