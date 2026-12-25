# -*- coding: utf-8 -*-
"""Job engine: plan -> discover -> fetch -> extract -> aggregate."""
import json, os, re, time
from datetime import datetime, timezone
from urllib.parse import urlsplit

from . import keywords as kwmod
from . import discover as dmod
from .fetch import PoliteFetcher
from . import extract as extmod
from . import aggregate as aggmod

CONFIG_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "config", "sources.json")

def load_sources():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def _sitemap_urls(fetcher, domain, tokens, limit=25):
    root = domain.rstrip("/")
    cands, queue, seen = [], [], set()
    r = fetcher.get(root + "/robots.txt", kind="meta")
    if r.html:
        for line in r.html.splitlines():
            if line.lower().startswith("sitemap:"):
                queue.append(line.split(":", 1)[1].strip())
    for p in ("/sitemap.xml", "/sitemap_index.xml"):
        if root + p not in queue:
            queue.append(root + p)

    def fetch_locs(u, depth=0):
        if u in seen or depth > 2 or len(seen) > 12:
            return []
        seen.add(u)
        r = fetcher.get(u, kind="meta")
        if not r.html:
            return []
        locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", r.html)
        out = []
        for loc in locs:
            if loc.endswith(".xml") or loc.endswith(".xml.gz"):
                out.extend(fetch_locs(loc, depth + 1))
            else:
                out.append(loc)
        return out

    for sm in queue[:3]:
        cands.extend(fetch_locs(sm))
    if tokens:
        nt = kwmod.url_tokens(tokens)
        scored = []
        for u in cands:
            low = u.lower()
            hits = sum(1 for t in nt if t and t in low)
            if hits:
                scored.append((hits, u))
        scored.sort(key=lambda x: (-x[0], len(x[1])))
        cands = [u for _, u in scored]
    else:
        cands = [u for u in cands if not re.search(r"\.(jpg|png|pdf|zip)$", u, re.I)]
    out = []
    for u in cands:
        if u not in out:
            out.append(u)
    return out[:limit]

def pick_sources(domain, keywords, vertical=None):
    cfg = load_sources()
    blob = (domain + " " + " ".join(keywords)).lower()
    for key, v in cfg.items():
        if key == "generic":
            continue
        if vertical and key == vertical:
            return list(v.get("seeds", []))
        if any(t.lower() in blob for t in v.get("tokens", [])):
            return list(v.get("seeds", []))
    return []

def run(domain, keywords, scope="global", country="eg", seeds=None, max_pages=25,
        per_host=5, per_query=8, use_search=True, progress=None, respect_robots=True,
        vertical=None, delay=1.5):
    def note(msg, pct=None):
        if progress:
            progress(msg, pct)

    t0 = time.time()
    plan = kwmod.build_query_plan(domain, keywords, scope=scope, country=country)
    note("توسيع الكلمات المفتاحية", 5)

    seeds = [s for s in (seeds or []) if s and s.strip()]
    if not seeds:
        seeds = pick_sources(domain, keywords, vertical)
    seeds = [s if s.startswith("http") else "https://" + s for s in seeds]
    seed_domains = []
    for s in seeds:
        h = urlsplit(s).netloc
        if h and h not in seed_domains:
            seed_domains.append(h)

    fetcher = PoliteFetcher(delay=delay, max_pages_per_host=per_host,
                            respect_robots=respect_robots)
    candidates = []
    log = {"seeds": seeds, "search_provider": None, "sitemap_pages": 0}

    if use_search:
        note("البحث عن مصادر (مزوّد البحث)", 12)
        try:
            providers = dmod.build_providers()
            urls, meta = dmod.discover(plan["queries"], per_query=per_query,
                                       country=country, providers=providers)
            log["search_provider"] = meta.get("provider_hits", {})
            candidates.extend(urls)
        except Exception as e:
            log["search_error"] = f"{type(e).__name__}: {e}"

    note("قراءة خرائط المواقع (sitemaps)", 22)
    tokens = list(dict.fromkeys(plan["core"] + plan["related"]))
    for d in seed_domains:
        found = _sitemap_urls(fetcher, "https://" + d, tokens, limit=max(6, per_host * 3))
        log["sitemap_pages"] += len(found)
        candidates.extend(found)
        note(f"خرائط {d}: {len(found)} صفحة مرشّحة")

    candidates.extend(seeds)

    seen, urls, host_used = set(), [], {}
    for u in candidates:
        u = u.split("#")[0]
        if u in seen or not u.startswith("http"):
            continue
        if any(s in urlsplit(u).netloc for s in ("facebook.com", "instagram.com", "youtube.com", "tiktok.com")):
            continue
        h = urlsplit(u).netloc
        if host_used.get(h, 0) >= per_host + 1:
            continue
        host_used[h] = host_used.get(h, 0) + 1
        seen.add(u)
        urls.append(u)
    urls = urls[:max_pages]

    note(f"جمع المحتوى من {len(urls)} صفحة", 30)
    pages, errors = [], []
    for i, u in enumerate(urls):
        res = fetcher.get(u)
        if res.html:
            try:
                ex = extmod.extract(res.html, u, urlsplit(u).netloc)
                (pages if ex["offers"] else errors).append(
                    ex if ex["offers"] else (u, "no price found"))
            except Exception as e:
                errors.append((u, f"extract error {type(e).__name__}"))
        else:
            errors.append((u, res.reason or "fetch failed"))
        note(f"({i+1}/{len(urls)}) {urlsplit(u).netloc}", 30 + int(60 * (i + 1) / max(1, len(urls))))

    note("تجميع الأرقام وبناء التقرير", 95)
    result = aggmod.build(pages, plan)
    result["meta"] = {
        "domain": domain, "keywords": keywords, "scope": scope, "country": country,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "elapsed_s": round(time.time() - t0, 1),
        "pages_requested": len(urls), "pages_with_prices": len(pages),
        "blocked": fetcher.blocked[:60], "skipped_hosts": fetcher.skipped_hosts,
        "errors": errors[:60], "log": log, "respect_robots": respect_robots,
    }
    return result

def save(result, out_dir="runs"):
    os.makedirs(out_dir, exist_ok=True)
    jid = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = os.path.join(out_dir, f"result-{jid}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    return path
