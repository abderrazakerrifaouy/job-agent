import re
from bs4 import BeautifulSoup
from ddgs import DDGS
from .limits import RequestBudget

EMAIL = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)*\.[a-zA-Z]{2,}")
BAD = ("noreply", "no-reply", "donotreply", "example.", "sentry", "wixpress", "w3.org", "@2x")
EXT = (".png", ".jpg", ".jpeg", ".svg", ".js", ".css", ".webp", ".gif")

def hunt(queries, cfg=None, budget=None):
    cfg = cfg or {}
    b_emails = {e.lower() for e in cfg.get('blocked_emails', [])}
    b_domains = {d.lower() for d in cfg.get('blocked_domains', [])}
    found = {}
    budget = budget or RequestBudget(maximum=int(cfg.get("max_requests", 40)),
                                     delay=float(cfg.get("request_delay", 2)))
    max_results = int(cfg.get("max_results_per_query", 10))
    with DDGS() as d:
        for q in queries:
            if not budget.consume("search"):
                break
            print("[HUNT]", q)
            try:
                results = d.text(q, timelimit="m", max_results=max_results)
            except Exception as e:
                print("  search error:", e); continue
            for r in results:
                url = r.get("href", "")
                text = f"{r.get('title','')}\n{r.get('body','')}"
                h = budget.request("GET", url, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
                if h is not None:
                    if h.ok and "text/html" in h.headers.get("content-type", ""):
                        text += "\n" + BeautifulSoup(h.text, "html.parser").get_text(" ", strip=True)[:5000]
                if not budget.remaining:
                    break
                emails = set()
                for m in set(EMAIL.findall(text)):
                    m = m.lower().strip(".")
                    if any(b in m for b in BAD) or m.endswith(EXT) or m in b_emails or m.split('@')[-1] in b_domains:
                        continue
                    emails.add(m)
                key = url.lower().rstrip("/") or text[:100]
                found.setdefault(key, {"email": next(iter(emails), ""), "url": url,
                                       "application_url": url, "snippet": text[:4000]})
            if not budget.remaining:
                break
    print(f"[Limits] effectuées={budget.used} restantes={budget.remaining} échouées={budget.failed}")
    return list(found.values())
