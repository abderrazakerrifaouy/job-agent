import logging
import os
import time
from email.utils import parsedate_to_datetime

import requests

log = logging.getLogger(__name__)


class RequestBudget:
    """Shared request budget for search and offer-page requests."""

    def __init__(self, maximum=None, delay=None, retries=None, session=None):
        self.maximum = maximum if maximum is not None else int(os.getenv("MAX_REQUESTS", "40"))
        self.delay = delay if delay is not None else float(os.getenv("REQUEST_DELAY", "2"))
        self.retries = retries if retries is not None else int(os.getenv("MAX_RETRIES", "3"))
        self.session = session or requests.Session()
        self.used = 0
        self.failed = 0
        self._last_request = 0.0

    @property
    def remaining(self):
        return max(self.maximum - self.used, 0)

    def consume(self, label):
        if self.used >= self.maximum:
            log.warning("[Limits] Budget atteint (%s/%s), arrêt de %s", self.used, self.maximum, label)
            return False
        wait = self.delay - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self.used += 1
        self._last_request = time.monotonic()
        return True

    def request(self, method, url, **kwargs):
        for attempt in range(self.retries + 1):
            if not self.consume(f"{method} {url}"):
                return None
            try:
                response = self.session.request(method, url, **kwargs)
            except requests.RequestException as exc:
                self.failed += 1
                if attempt >= self.retries:
                    log.warning("[Limits] Requête échouée après retries: %s", exc)
                    return None
                time.sleep(2 ** attempt)
                continue
            if response.status_code != 429 and response.status_code < 500:
                if response.status_code >= 400:
                    self.failed += 1
                return response
            self.failed += 1
            if attempt >= self.retries:
                return response
            retry_after = response.headers.get("Retry-After")
            try:
                wait = float(retry_after)
            except (TypeError, ValueError):
                try:
                    wait = max(0, (parsedate_to_datetime(retry_after).timestamp() - time.time()))
                except (TypeError, ValueError, OverflowError):
                    wait = 2 ** attempt
            time.sleep(min(max(wait, 0), 300))
        return None

