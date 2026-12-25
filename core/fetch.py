# -*- coding: utf-8 -*-
"""Polite fetcher: robots.txt, per-host rate limit, backoff, size caps."""
import time
import urllib.robotparser
from urllib.parse import urlsplit
import requests

BOT_UA = ("PriceScopeBot/0.1 (+crawler for a price-research tool; "
          "contact: nadeembasem2021@gmail.com)")
MAX_BYTES = 1_500_000
TIMEOUT = 20

class FetchResult:
    __slots__ = ("url", "status", "html", "reason", "bytes")
    def __init__(self, url, status, html="", reason="", size=0):
        self.url, self.status, self.html, self.reason, self.bytes = url, status, html, reason, size

class PoliteFetcher:
    def __init__(self, delay=2.0, timeout=TIMEOUT, max_pages_per_host=6,
                 respect_robots=True, session=None):
        self.delay = delay
        self.timeout = timeout
        self.max_pages_per_host = max_pages_per_host
        self.respect_robots = respect_robots
        self.s = session or requests.Session()
        self.s.headers.update({
            "User-Agent": BOT_UA,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "ar,en;q=0.8",
        })
        self._robots = {}
        self._last_hit = {}
        self._host_count = {}
        self.blocked = []          # (url, reason) for the report
        self.skipped_hosts = {}    # host -> reason

    # -- robots --------------------------------------------------------------
    def allowed(self, url):
        if not self.respect_robots:
            return True
        parts = urlsplit(url)
        host = parts.scheme + "://" + parts.netloc
        if host in self.skipped_hosts:
            return False
        if host not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = requests.get(host + "/robots.txt", timeout=self.timeout,
                                 headers={"User-Agent": BOT_UA}, allow_redirects=True)
                if r.status_code == 200 and "html" not in r.headers.get("Content-Type", ""):
                    rp.parse(r.text.splitlines())
                    rp.modified()
                elif r.status_code in (401, 403):
                    # the site blocks our bot outright
                    self._robots[host] = None
                    self.skipped_hosts[host] = f"robots.txt blocked us (HTTP {r.status_code})"
                    return False
                else:
                    # no robots.txt (404) or a non-text answer: nothing is disallowed
                    rp.parse(["User-agent: *", "Allow: /"])
                    rp.modified()
                self._robots[host] = rp
            except Exception as e:
                self._robots[host] = None
                self.skipped_hosts[host] = f"robots.txt unreadable ({type(e).__name__})"
                return False
        rp = self._robots[host]
        if rp is None:
            return False
        ok = rp.can_fetch(BOT_UA, url)
        if not ok:
            self.skipped_hosts.setdefault(host, "robots.txt disallows")
        return ok

    # -- rate limit ----------------------------------------------------------
    def _wait(self, url):
        host = urlsplit(url).netloc
        last = self._last_hit.get(host, 0)
        wait = self.delay - (time.time() - last)
        if wait > 0:
            time.sleep(wait)
        self._last_hit[host] = time.time()

    def get(self, url, kind="page"):
        """kind='meta' for robots.txt / sitemaps: not counted against the page budget."""
        host = urlsplit(url).netloc
        if kind == "page" and self._host_count.get(host, 0) >= self.max_pages_per_host:
            self.blocked.append((url, "host page budget reached"))
            return FetchResult(url, 0, reason="host budget reached")
        if not self.allowed(url):
            reason = self.skipped_hosts.get(urlsplit(url).scheme + "://" + host, "robots.txt disallows")
            self.blocked.append((url, reason))
            return FetchResult(url, 0, reason=reason)
        self._wait(url)
        if kind == "page":
            self._host_count[host] = self._host_count.get(host, 0) + 1
        for attempt in range(2):
            try:
                r = self.s.get(url, timeout=self.timeout, stream=True, allow_redirects=True)
                if r.status_code == 429:
                    ra = r.headers.get("Retry-After", "")
                    self.blocked.append((url, f"429 rate limited (Retry-After={ra})"))
                    return FetchResult(url, 429, reason="rate limited")
                if r.status_code >= 400:
                    self.blocked.append((url, f"HTTP {r.status_code}"))
                    return FetchResult(url, r.status_code, reason=f"HTTP {r.status_code}")
                ctype = r.headers.get("Content-Type", "")
                if kind == "page" and "html" not in ctype and "xml" not in ctype:
                    self.blocked.append((url, f"skipped content-type {ctype[:40]}"))
                    return FetchResult(url, r.status_code, reason="not html")
                raw = r.raw.read(MAX_BYTES, decode_content=True)
                enc = r.encoding or r.apparent_encoding or "utf-8"
                html = raw.decode(enc, "replace")
                return FetchResult(url, r.status_code, html, size=len(raw))
            except requests.exceptions.RequestException as e:
                if attempt == 1:
                    self.blocked.append((url, f"{type(e).__name__}"))
                    return FetchResult(url, 0, reason=type(e).__name__)
                time.sleep(3)
        return FetchResult(url, 0, reason="unknown")
