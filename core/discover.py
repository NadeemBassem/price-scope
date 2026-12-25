# -*- coding: utf-8 -*-
"""URL discovery. Pluggable providers; free/no-key ones are the default."""
import json, os, re, time
from urllib.parse import quote_plus, unquote, urlsplit
import requests

SKIP_HOSTS = {
    "facebook.com", "instagram.com", "tiktok.com", "twitter.com", "x.com",
    "youtube.com", "google.com", "pinterest.com", "linkedin.com",
}

def _host(u):
    try:
        return urlsplit(u).netloc.lower().lstrip("www.")
    except Exception:
        return ""

def usable(url):
    h = _host(url)
    return bool(h) and not any(h == s or h.endswith("." + s) for s in SKIP_HOSTS) \
        and not any(h.endswith(s) for s in ("bing.com", "duckduckgo.com", "serper.dev"))

class Provider:
    name = "base"
    def search(self, query, count=10, country="eg"):
        raise NotImplementedError

class BraveProvider(Provider):
    name = "brave"
    def __init__(self, key):
        self.key = key
    def search(self, query, count=10, country="eg"):
        r = requests.get(
            "https://api.search.brave.com/res/v1/web/search",
            params={"q": query, "count": min(count, 20), "country": country.upper(),
                    "search_lang": "ar" if re.search(r"[\u0600-\u06FF]", query) else "en"},
            headers={"X-Subscription-Token": self.key, "Accept": "application/json"},
            timeout=25)
        r.raise_for_status()
        return [x["url"] for x in r.json().get("web", {}).get("results", [])]

class SerperProvider(Provider):
    name = "serper"
    def __init__(self, key):
        self.key = key
    def search(self, query, count=10, country="eg"):
        r = requests.post("https://google.serper.dev/search",
                          headers={"X-API-KEY": self.key, "Content-Type": "application/json"},
                          json={"q": query, "gl": country, "num": min(count, 20)}, timeout=25)
        r.raise_for_status()
        return [x["link"] for x in r.json().get("organic", [])]

class TavilyProvider(Provider):
    name = "tavily"
    def __init__(self, key):
        self.key = key
    def search(self, query, count=10, country="eg"):
        r = requests.post("https://api.tavily.com/search",
                          json={"api_key": self.key, "query": query,
                                "max_results": min(count, 20), "search_depth": "basic"},
                          timeout=30)
        r.raise_for_status()
        return [x["url"] for x in r.json().get("results", [])]

class BingHtmlProvider(Provider):
    """No API key. Parses bing.com/search. Fragile by nature; used as fallback."""
    name = "bing-html"
    UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    def search(self, query, count=10, country="eg"):
        from bs4 import BeautifulSoup
        r = requests.get("https://www.bing.com/search",
                         params={"q": query, "count": 20, "cc": country.upper()},
                         headers={"User-Agent": self.UA, "Accept-Language": "ar,en;q=0.8"},
                         timeout=25)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        out = []
        for li in soup.select("li.b_algo"):
            a = li.select_one("h2 a[href]")
            if a and a.get("href", "").startswith("http"):
                out.append(a["href"])
            if len(out) >= count:
                break
        return out

class DuckDuckGoHtmlProvider(Provider):
    name = "ddg-html"
    UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    def search(self, query, count=10, country="eg"):
        from bs4 import BeautifulSoup
        r = requests.post("https://html.duckduckgo.com/html/",
                          data={"q": query, "kl": "eg-ar"},
                          headers={"User-Agent": self.UA, "Accept-Language": "ar,en;q=0.8"},
                          timeout=25)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        out = []
        for a in soup.select("a.result__a[href]"):
            href = a["href"]
            m = re.search(r"uddg=([^&]+)", href)
            if m:
                href = unquote(m.group(1))
            if href.startswith("http"):
                out.append(href)
        return out[:count]

def build_providers():
    """Pick providers from env. Paid keys first, free fallbacks always on."""
    provs = []
    for env, cls in (("BRAVE_API_KEY", BraveProvider), ("SERPER_API_KEY", SerperProvider),
                     ("TAVILY_API_KEY", TavilyProvider)):
        k = os.environ.get(env)
        if k:
            provs.append(cls(k))
    provs.append(BingHtmlProvider())
    provs.append(DuckDuckGoHtmlProvider())
    return provs

def discover(queries, per_query=8, country="eg", providers=None, log=None):
    """Run every query on the first provider that answers, collect ranked URLs."""
    providers = providers or build_providers()
    scores, order, used = {}, [], {}
    for q in queries:
        got = []
        for p in providers:
            try:
                got = [u for u in p.search(q, per_query, country) if usable(u)]
            except Exception as e:
                if log: log(f"[discover] {p.name} failed on '{q}': {type(e).__name__}")
                got = []
            if got:
                used[p.name] = used.get(p.name, 0) + 1
                break
            time.sleep(1)
        for rank, u in enumerate(got):
            if u not in scores:
                order.append(u)
            scores[u] = scores.get(u, 0) + 1.0 / (rank + 3)
        if log: log(f"[discover] '{q}' -> {len(got)} urls via {providers[0].name if got else 'none'}")
    ranked = sorted(order, key=lambda u: -scores[u])
    return ranked, {"provider_hits": used, "urls_found": len(ranked)}
