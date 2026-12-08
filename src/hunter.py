import re
from collections import deque
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from ddgs import DDGS

from .limits import RequestBudget
from .offers import EMAIL, normalize_url

BAD = ("noreply", "no-reply", "donotreply", "example.", "sentry", "wixpress", "w3.org")
EXT = (".png", ".jpg", ".jpeg", ".svg", ".js", ".css", ".webp", ".gif")
SUBMISSION = re.compile(
    r"\b(postule[rz]|candidature[s]?|recrutement|recruitment|apply|applications?|résumé|"
    r"send\s+your\s+cv|envoye[rz]\s+(?:votre\s+)?cv|transmettez\s+votre\s+cv)\b",
    re.IGNORECASE,
)
APPLY_LINK = re.compile(r"\b(postuler|apply|déposer (?:sa|votre) candidature)\b", re.IGNORECASE)
APPLY_ON_PAGE = re.compile(r"\b(formulaire|application form|apply online|postuler en ligne)\b", re.IGNORECASE)


def _contact(text, blocked_emails, blocked_domains):
    candidates = set()
    for match in EMAIL.finditer(text):
        email = match[0].lower()
        if (email in blocked_emails or email.rsplit("@", 1)[-1] in blocked_domains
                or any(part in email for part in BAD) or email.endswith(EXT)):
            continue
        line_start = text.rfind("\n", 0, match.start()) + 1
        previous_start = text.rfind("\n", 0, max(0, line_start - 1)) + 1
        if line_start > previous_start and match.start() - previous_start <= 110:
            line_start = previous_start
        line_end = text.find("\n", match.end())
        if line_end == -1:
            line_end = len(text)
        context = text[max(line_start, match.start() - 110):min(line_end, match.end() + 70)]
        if SUBMISSION.search(context):
            candidates.add(email)
    return next(iter(candidates)) if len(candidates) == 1 else ""


def _page_offer(url, result, budget, blocked_emails, blocked_domains):
    title = result.get("title") or ""
    excerpt = result.get("body") or ""
    text = f"{title}\n{excerpt}"
    application_url = url if APPLY_ON_PAGE.search(excerpt) else ""
    response = budget.request("GET", url, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
    if response is not None:
        if response.status_code in (404, 410):
            return None
        if response.ok and "text/html" in response.headers.get("content-type", "").lower():
            page = BeautifulSoup(response.text, "html.parser")
            for element in page.select("script, style, header, footer, nav"):
                element.decompose()
            content = page.find("main") or page.find("article") or page
            for link in content.find_all("a", href=True):
                if APPLY_LINK.search(link.get_text(" ", strip=True)):
                    application_url = normalize_url(urljoin(response.url or url, link["href"]))
                    if application_url:
                        break
            if not application_url and (
                any(APPLY_LINK.fullmatch(button.get_text(" ", strip=True)) for button in content.find_all("button"))
                or APPLY_ON_PAGE.search(content.get_text(" ", strip=True))
            ):
                application_url = url
            blocks = content.find_all(["p", "li", "h1", "h2", "h3", "a"], limit=150)
            description = "\n".join(block.get_text(" ", strip=True) for block in blocks)
            text += "\n" + (description or content.get_text(" ", strip=True))[:9000]
    email = _contact(text[:9000], blocked_emails, blocked_domains)
    snippet = text[:6000]
    if email and email not in snippet.lower():
        snippet += "\n" + next(line for line in text.splitlines() if email in line.lower())[:1000]
    return {"email": email, "url": url, "title": title, "application_url": application_url, "snippet": snippet}


def hunt(queries, cfg=None, budget=None, *, seen_urls=()):
    cfg = cfg or {}
    blocked_emails = {email.lower() for email in cfg.get("blocked_emails", [])}
    blocked_domains = {domain.lower() for domain in cfg.get("blocked_domains", [])}
    visited = set(seen_urls)
    budget = budget or RequestBudget(maximum=cfg.get("max_requests"), delay=cfg.get("request_delay"))
    max_results = int(cfg.get("max_results_per_query", 10))
    client = DDGS(timeout=8)
    pending = deque()
    try:
        for query in dict.fromkeys(queries):
            if not budget.consume("search"):
                break
            print("[HUNT]", query)
            try:
                results = client.text(query, timelimit="m", max_results=max_results)
            except Exception as exc:
                print("  search error:", exc)
                continue
            pending.append(iter(results))

        while pending and budget.remaining:
            results = pending.popleft()
            result = next(results, None)
            if result is None:
                continue
            pending.append(results)
            url = normalize_url(result.get("href"))
            if not url or url in visited:
                continue
            visited.add(url)
            offer = _page_offer(url, result, budget, blocked_emails, blocked_domains)
            if offer:
                yield offer
    finally:
        print(f"[Limits] effectuées={budget.used} restantes={budget.remaining} échouées={budget.failed}")
