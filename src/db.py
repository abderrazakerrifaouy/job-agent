import os, sqlite3

DB = os.getenv("DB_PATH", "data/jobs.db")
EXTRA = ("contract", "location", "summary", "reasons", "missing", "reject_reason",
         "offer_status", "validation_reason", "application_url")

def _c():
    os.makedirs(os.path.dirname(DB) or ".", exist_ok=True)
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    return c

def init():
    with _c() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS jobs(
            id INTEGER PRIMARY KEY, email TEXT UNIQUE, company TEXT, title TEXT, url TEXT, score INT,
            subject TEXT, body TEXT, pdf TEXT, letter TEXT, offer TEXT, error TEXT,
            contract TEXT, location TEXT, summary TEXT, reasons TEXT, missing TEXT, reject_reason TEXT,
            status TEXT DEFAULT 'draft', updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            offer_status TEXT DEFAULT 'valid', validation_reason TEXT, application_url TEXT)""")
        cols = {r[1] for r in c.execute("PRAGMA table_info(jobs)")}
        for col in ("letter", "offer", "error") + EXTRA:
            if col not in cols:
                c.execute(f"ALTER TABLE jobs ADD COLUMN {col} TEXT")

def seen(email):
    with _c() as c:
        return c.execute("SELECT 1 FROM jobs WHERE email=?", (email.lower(),)).fetchone() is not None

def seen_offer(url="", email=""):
    with _c() as c:
        if email and c.execute("SELECT 1 FROM jobs WHERE lower(email)=?", (email.lower(),)).fetchone():
            return True
        return bool(url and c.execute("SELECT 1 FROM jobs WHERE url=?", (url,)).fetchone())

def add(email, company, title, url, score, subject, body, pdf, letter, status, offer="", **extra):
    cols = ["email", "company", "title", "url", "score", "subject", "body", "pdf", "letter", "offer", "status"]
    vals = [email.lower() if email else None, company, title, url, score, subject, body, pdf, letter, offer, status]
    for k, v in extra.items():
        if k in EXTRA:
            cols.append(k)
            vals.append(v)
    with _c() as c:
        c.execute(f"INSERT OR IGNORE INTO jobs({','.join(cols)}) VALUES({','.join('?' * len(cols))})", vals)

def all_jobs():
    with _c() as c:
        return [dict(r) for r in c.execute("SELECT * FROM jobs ORDER BY updated DESC, score DESC")]

def by_status(status):
    with _c() as c:
        return [dict(r) for r in c.execute("SELECT * FROM jobs WHERE status=? ORDER BY score DESC", (status,))]

def get(job_id):
    with _c() as c:
        r = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return dict(r) if r else None

def set_status(job_id, status, error=""):
    with _c() as c:
        c.execute("UPDATE jobs SET status=?, error=?, updated=CURRENT_TIMESTAMP WHERE id=?", (status, error, job_id))

def update_text(job_id, subject, body):
    with _c() as c:
        c.execute("UPDATE jobs SET subject=?, body=? WHERE id=?", (subject, body, job_id))

def sent_today():
    with _c() as c:
        return c.execute("SELECT COUNT(*) FROM jobs WHERE status='sent' AND date(updated)=date('now')").fetchone()[0]
