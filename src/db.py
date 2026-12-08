import os
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

from .offers import normalize_url

DB = os.getenv("DB_PATH", "data/jobs.db")
EXTRA = ("contract", "location", "summary", "reasons", "missing", "reject_reason",
         "offer_status", "validation_reason", "application_url")
EDITABLE = ("draft", "approved", "failed")
JOBS_SCHEMA = """CREATE TABLE IF NOT EXISTS jobs(
    id INTEGER PRIMARY KEY, email TEXT, company TEXT, title TEXT, url TEXT, score INT,
    subject TEXT, body TEXT, pdf TEXT, letter TEXT, offer TEXT, error TEXT,
    contract TEXT, location TEXT, summary TEXT, reasons TEXT, missing TEXT, reject_reason TEXT,
    status TEXT DEFAULT 'draft', updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    offer_status TEXT DEFAULT 'valid', validation_reason TEXT, application_url TEXT,
    offer_key TEXT)"""


@contextmanager
def _connection():
    os.makedirs(os.path.dirname(DB) or ".", exist_ok=True)
    with closing(sqlite3.connect(DB, timeout=30)) as connection:
        connection.row_factory = sqlite3.Row
        with connection:
            yield connection


def _migrate_recruiter_emails(connection):
    schema = connection.execute("SELECT sql FROM sqlite_master WHERE name='jobs'").fetchone()[0]
    without_email_unique = re.sub(r"\bemail\s+TEXT\s+UNIQUE\b", "email TEXT", schema, flags=re.IGNORECASE)
    if schema == without_email_unique:
        return
    columns = ", ".join(f'"{row[1]}"' for row in connection.execute("PRAGMA table_info(jobs)"))
    connection.execute("ALTER TABLE jobs RENAME TO jobs_legacy")
    connection.execute(without_email_unique)
    connection.execute(f"INSERT INTO jobs ({columns}) SELECT {columns} FROM jobs_legacy")
    connection.execute("DROP TABLE jobs_legacy")


def init():
    with _connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(JOBS_SCHEMA)
        _migrate_recruiter_emails(connection)
        columns = {row[1] for row in connection.execute("PRAGMA table_info(jobs)")}
        for column in ("letter", "offer", "error") + EXTRA + ("offer_key",):
            if column not in columns:
                connection.execute(f"ALTER TABLE jobs ADD COLUMN {column} TEXT")
        connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS jobs_offer_key ON jobs(offer_key)")
        if "offer_key" not in columns:
            for job in connection.execute("""SELECT id, url FROM jobs
                ORDER BY CASE status WHEN 'sent' THEN 0 WHEN 'approved' THEN 1 ELSE 2 END, id"""):
                key = normalize_url(job["url"])
                if key:
                    connection.execute("UPDATE OR IGNORE jobs SET offer_key=? WHERE id=?", (key, job["id"]))


def processed_urls():
    with _connection() as connection:
        return {
            row[0] for row in connection.execute("""SELECT offer_key FROM jobs
                WHERE offer_key IS NOT NULL AND (status != 'incomplete' OR COALESCE(pdf, '') != '')""")
        }


def add(email, company, title, url, score, subject, body, pdf, letter, status, offer="", **extra):
    columns = ["email", "company", "title", "url", "score", "subject", "body", "pdf", "letter", "status", "offer", "offer_key"]
    values = [email.lower() if email else None, company, title, url, score, subject, body, pdf, letter,
              status, offer, normalize_url(url) or None]
    for column in EXTRA:
        columns.append(column)
        values.append(extra.get(column))
    updates = ", ".join(f"{column}=excluded.{column}" for column in columns if column != "offer_key")
    with _connection() as connection:
        cursor = connection.execute(
            f"""INSERT INTO jobs ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})
            ON CONFLICT(offer_key) DO UPDATE SET {updates}, updated=CURRENT_TIMESTAMP
            WHERE jobs.status='incomplete' AND COALESCE(jobs.pdf, '')=''""", values
        )
        return cursor.rowcount == 1


def all_jobs():
    with _connection() as connection:
        return [dict(row) for row in connection.execute("SELECT * FROM jobs ORDER BY updated DESC, score DESC")]


def by_status(status):
    with _connection() as connection:
        return [dict(row) for row in connection.execute("SELECT * FROM jobs WHERE status=? ORDER BY score DESC", (status,))]


def get(job_id):
    with _connection() as connection:
        row = connection.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return dict(row) if row else None


def set_status(job_id, status, error=""):
    allowed = {
        "approved": EDITABLE,
        "rejected": EDITABLE,
        "draft": ("approved", "failed", "rejected"),
        "sent": ("sending",),
        "failed": ("sending",),
        "uncertain": ("sending",),
    }[status]
    eligible = " AND email IS NOT NULL AND pdf != '' AND letter != '' AND COALESCE(offer_status,'valid')='valid'" if status == "approved" else ""
    with _connection() as connection:
        cursor = connection.execute(
            f"""UPDATE jobs SET status=?, error=?, updated=CURRENT_TIMESTAMP
                WHERE id=? AND status IN ({','.join('?' for _ in allowed)}){eligible}""",
            (status, error, job_id, *allowed)
        )
        return cursor.rowcount == 1


def update_text(job_id, subject, body):
    with _connection() as connection:
        connection.execute("""UPDATE jobs SET subject=?, body=?
            WHERE id=? AND status IN ('draft','approved','failed')""", (subject, body, job_id))


def _today_start():
    now = datetime.now(ZoneInfo("Africa/Casablanca"))
    return datetime.combine(now.date(), time.min, tzinfo=now.tzinfo).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def sent_today():
    with _connection() as connection:
        return connection.execute(
            "SELECT COUNT(*) FROM jobs WHERE status='sent' AND updated>=?", (_today_start(),)
        ).fetchone()[0]


def claim_send(job_id, daily_limit, manual=False):
    with _connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        job = connection.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        allowed = EDITABLE if manual else ("approved",)
        if not job or job["status"] not in allowed:
            return None, "Cette candidature a déjà été traitée ou doit être approuvée."
        if job["offer_status"] not in (None, "valid") or not job["email"] or not job["pdf"] or not job["letter"]:
            return None, "L'offre, le contact ou les pièces jointes sont incomplets."
        used = connection.execute("""SELECT COUNT(*) FROM jobs WHERE
            status IN ('sending','sent','uncertain') AND updated>=?""", (_today_start(),)).fetchone()[0]
        if used >= daily_limit:
            return None, "Limite journalière atteinte (DAILY_LIMIT)."
        connection.execute("UPDATE jobs SET status='sending', error='', updated=CURRENT_TIMESTAMP WHERE id=?", (job_id,))
        return dict(job), ""
