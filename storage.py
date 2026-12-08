import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, time, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

LOCAL = ZoneInfo("Africa/Casablanca")
LIST_COLUMNS = "id, title, company, url, email, score, status, detail, origin, created"


@contextmanager
def connection():
    path = Path(os.getenv("JOB_AGENT_DB", "data/job_agent_v2.sqlite"))
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=15)) as db:
        db.row_factory = sqlite3.Row
        with db:
            yield db


def init():
    with connection() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS applications (
            id INTEGER PRIMARY KEY, identity TEXT UNIQUE NOT NULL,
            title TEXT NOT NULL, company TEXT NOT NULL, url TEXT NOT NULL,
            email TEXT NOT NULL, score INTEGER NOT NULL, status TEXT NOT NULL,
            detail TEXT NOT NULL DEFAULT '', origin TEXT NOT NULL, description TEXT NOT NULL,
            subject TEXT NOT NULL, message TEXT NOT NULL, cv BLOB NOT NULL, letter BLOB NOT NULL,
            created TEXT DEFAULT CURRENT_TIMESTAMP, updated TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS search_runs (
            id INTEGER PRIMARY KEY, started TEXT DEFAULT CURRENT_TIMESTAMP, finished TEXT,
            status TEXT NOT NULL DEFAULT 'running', detail TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS scheduled_days (day TEXT PRIMARY KEY);
        """)


def applications():
    with connection() as db:
        return db.execute(f"SELECT {LIST_COLUMNS} FROM applications ORDER BY id DESC").fetchall()


def application(job_id, *, attachments=False):
    fields = "*" if attachments else f"{LIST_COLUMNS}, description, subject, message"
    with connection() as db:
        return db.execute(f"SELECT {fields} FROM applications WHERE id=?", (job_id,)).fetchone()


def save(app):
    with connection() as db:
        row = db.execute("""
            INSERT INTO applications
            (identity, title, company, url, email, score, status, detail, origin, description, subject, message, cv, letter)
            VALUES (:identity, :title, :company, :url, :email, :score, :status, :detail, :origin, :description, :subject, :message, :cv, :letter)
            ON CONFLICT(identity) DO NOTHING RETURNING id
        """, app).fetchone()
        if row:
            return row["id"], True
        found = db.execute("SELECT id FROM applications WHERE identity=?", (app["identity"],)).fetchone()
        return found["id"], False


def has_documents(job_id):
    with connection() as db:
        row = db.execute("SELECT length(cv) FROM applications WHERE id=?", (job_id,)).fetchone()
        return bool(row and row[0])


def update_documents(job_id, documents, *, approve=False):
    with connection() as db:
        return db.execute("""UPDATE applications SET cv=:cv, letter=:letter, subject=:subject, message=:message,
            detail=:detail, status=CASE WHEN email='' THEN 'link' WHEN :approve AND origin='search' THEN 'approved' ELSE 'review' END,
            updated=CURRENT_TIMESTAMP
            WHERE id=:job_id AND origin!='demo' AND status IN ('documents_pending','link','review','approved','failed')
        """, dict(documents, job_id=job_id, approve=approve)).rowcount == 1


def document_error(job_id, detail):
    with connection() as db:
        db.execute("""UPDATE applications SET detail=? WHERE id=? AND status='documents_pending'""", (detail, job_id))


def pending():
    with connection() as db:
        return [row["id"] for row in db.execute("SELECT id FROM applications WHERE status='approved' ORDER BY score DESC, id")]


def edit(job_id, email, subject, message, approve=False):
    with connection() as db:
        return db.execute("""UPDATE applications
            SET email=?, subject=?, message=?, status=CASE
                WHEN ?='' THEN 'link'
                WHEN ? THEN 'approved'
                WHEN email!=? OR status='link' THEN 'review'
                ELSE status END,
                detail='', updated=CURRENT_TIMESTAMP
            WHERE id=? AND origin!='demo' AND status IN ('link','review','approved','failed')
        """, (email, subject, message, email, approve, email, job_id)).rowcount == 1


def claim(job_id, limit):
    now = datetime.now(LOCAL)
    midnight = datetime.combine(now.date(), time.min, LOCAL).astimezone(timezone.utc)
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        sent = db.execute("""SELECT COUNT(*) FROM applications
            WHERE status IN ('sending','sent','uncertain') AND updated>=?
        """, (midnight.strftime("%Y-%m-%d %H:%M:%S"),)).fetchone()[0]
        if sent >= limit:
            return None, "La limite quotidienne d’envoi est atteinte."
        row = db.execute("""UPDATE applications SET status='sending', updated=CURRENT_TIMESTAMP
            WHERE id=? AND status='approved' AND email!='' AND length(cv)>0 AND length(letter)>0 RETURNING *
        """, (job_id,)).fetchone()
        return row, "" if row else "La candidature doit être approuvée et avoir une adresse email."


def finish_delivery(job_id, status, detail=""):
    with connection() as db:
        db.execute("""UPDATE applications SET status=?, detail=?, updated=CURRENT_TIMESTAMP
            WHERE id=? AND status='sending'""", (status, detail, job_id))


def start_search():
    with connection() as db:
        return db.execute("INSERT INTO search_runs DEFAULT VALUES").lastrowid


def finish_search(run_id, status, detail):
    with connection() as db:
        db.execute("UPDATE search_runs SET status=?, detail=?, finished=CURRENT_TIMESTAMP WHERE id=?",
                   (status, detail, run_id))


def latest_search():
    with connection() as db:
        return db.execute("SELECT * FROM search_runs ORDER BY id DESC LIMIT 1").fetchone()


def recover_interrupted_search():
    with connection() as db:
        db.execute("""UPDATE search_runs SET status='error', detail='Recherche interrompue par un redémarrage.',
            finished=CURRENT_TIMESTAMP WHERE status='running'""")


def claim_day(day):
    with connection() as db:
        return db.execute("INSERT OR IGNORE INTO scheduled_days VALUES (?)", (day,)).rowcount == 1
