# -*- coding: utf-8 -*-
"""Run one report inside GitHub Actions and write it into docs/ for Pages."""
import argparse, json, os, re, sys
from datetime import datetime, timezone

from core import engine, report

def slugify(s):
    """ASCII-only slug: Arabic titles would otherwise produce unsafe URLs."""
    s = re.sub(r"[^a-zA-Z0-9]+", "-", (s or "")).strip("-").lower()
    return s[:32] or "report"

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--domain", required=True)
    ap.add_argument("--keywords", default="")
    ap.add_argument("--scope", default="country")
    ap.add_argument("--country", default="eg")
    ap.add_argument("--sources", default="")
    ap.add_argument("--max-pages", type=int, default=22)
    ap.add_argument("--per-host", type=int, default=4)
    a = ap.parse_args()

    kws = [k.strip() for k in re.split(r"[,\u060C]", a.keywords) if k.strip()]
    seeds = [s.strip() for s in re.split(r"[,\n]", a.sources) if s.strip()]
    res = engine.run(a.domain, kws, scope=a.scope, country=a.country, seeds=seeds,
                     max_pages=a.max_pages, per_host=a.per_host, use_search=False,
                     delay=1.2, progress=lambda m, p=None: print(f"[{p or ''}] {m}", flush=True))

    rid = f"{slugify(a.domain)}-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M')}"
    html = report.render(res, brand={"brand_name": "PriceScope", "brand_color": "#0f766e"},
                         report_id=rid)
    os.makedirs("docs/reports", exist_ok=True)
    path = f"docs/reports/{rid}.html"
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)

    idx_path = "reports/index.json"
    idx = []
    if os.path.exists(idx_path):
        try:
            idx = json.load(open(idx_path, encoding="utf-8"))
        except Exception:
            idx = []
    idx.insert(0, {
        "id": rid, "domain": a.domain, "scope": a.scope, "country": a.country,
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "offers": res.get("offer_count", 0), "sources": len(res.get("sources", [])),
        "currency": res.get("currency_main"),
        "min": (res.get("overall", {}).get(res.get("currency_main") or "", {}) or {}).get("min"),
        "max": (res.get("overall", {}).get(res.get("currency_main") or "", {}) or {}).get("max"),
        "url": f"reports/{rid}.html",
    })
    json.dump(idx[:60], open(idx_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    with open("docs/reports/index.json", "w", encoding="utf-8") as f:
        json.dump(idx[:60], f, ensure_ascii=False, indent=1)
    print(f"REPORT {path} offers={res.get('offer_count')} sources={len(res.get('sources', []))}")

if __name__ == "__main__":
    main()
