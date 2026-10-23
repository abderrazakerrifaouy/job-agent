import re, time, requests
from bs4 import BeautifulSoup
from ddgs import DDGS

EMAIL = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*\.[a-zA-Z]{2,}")
BAD = ("noreply", "no-reply", "donotreply", "example.", "sentry", "wixpress", "w3.org", "@2x")
EXT = (".png", ".jpg", ".jpeg", ".svg", ".js", ".css", ".webp", ".gif")

def hunt(queries, cfg=None):
    cfg = cfg or {}
    b_emails = {e.lower() for e in cfg.get('blocked_emails', [])}
    b_domains = {d.lower() for d in cfg.get('blocked_domains', [])}
    found = {}
    with DDGS() as d:
        for q in queries:
            print("[HUNT]", q)
            try:
                results = d.text(q, timelimit="m", max_results=10)
            except Exception as e:
                print("  search error:", e); continue
            for r in results:
                url = r.get("href", "")
                text = f"{r.get('title','')}\n{r.get('body','')}"
                try:
                    h = requests.get(url, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
                    if h.ok and "text/html" in h.headers.get("content-type", ""):
                        text += "\n" + BeautifulSoup(h.text, "html.parser").get_text(" ", strip=True)[:5000]
                except requests.RequestException:
                    pass
                for m in set(EMAIL.findall(text)):
                    m = m.lower().strip(".")
                    if any(b in m for b in BAD) or m.endswith(EXT) or m in b_emails or m.split('@')[-1] in b_domains:
                        continue
                    found.setdefault(m, {"email": m, "url": url, "snippet": text[:4000]})
            time.sleep(2)
    return list(found.values())
