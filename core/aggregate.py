# -*- coding: utf-8 -*-
"""Turn extracted offers into the numbers and rankings the report shows.

Two views:
  concepts  - what the market talks about most (phrase -> offers, sources, price band)
  offers    - individual prices with their source link
"""
import re
from collections import Counter, defaultdict
from statistics import median, mean

AR_DIAC = re.compile(r"[\u064B-\u0652\u0670\u0640]")

def norm(s):
    s = (s or "").lower()
    s = AR_DIAC.sub("", s)
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").replace("ى", "ي")
    s = re.sub(r"[^\w\u0600-\u06FF ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()

STOP = {"في","من","على","الى","إلى","عن","مع","و","او","أو","the","a","of","for","and","to","in",
        "with","egp","جنيه","ريال","le","per","شخص","فرد","ليله","ليالي","يوم","ايام","نجوم"}

def toks(s):
    return {t for t in norm(s).split() if len(t) > 2 and t not in STOP}

def stats(prices):
    if not prices:
        return {}
    ps = sorted(prices)
    n = len(ps)
    def pct(p):
        return ps[max(0, min(n - 1, int(round(p * (n - 1)))))]
    return {"count": n, "min": ps[0], "max": ps[-1], "median": median(ps),
            "mean": round(mean(ps), 1), "p25": pct(0.25), "p75": pct(0.75)}

def _concepts(plan, offers):
    """Candidate concepts: client keywords, related terms, and repeated phrases."""
    base = list(dict.fromkeys(plan["core"] + plan["related"]))
    # attribute concepts that buyers actually filter on
    attr = Counter()
    for o in offers:
        if o.get("nights"):
            attr[f"{o['nights']} ليلة"] += 1
        if o.get("stars"):
            attr[f"{o['stars']} نجوم"] += 1
        if o.get("room"):
            attr[o["room"]] += 1
    base += [k for k, v in attr.most_common(8) if v >= 2]
    # frequent bigrams from offer labels
    grams = Counter()
    for o in offers:
        w = [t for t in norm(o.get("name") or "").split() if len(t) > 3 and t not in STOP]
        for i in range(len(w) - 1):
            grams[w[i] + " " + w[i + 1]] += 1
    base += [g for g, c in grams.most_common(20) if c >= 3]
    out, seen = [], set()
    for b in base:
        nb = norm(b)
        if re.search(r"\d", nb):          # numbers are prices/dates, not concepts
            continue
        if nb in ("السعر الاوسط", "المتوسط", "السعر"):
            continue
        if nb and nb not in seen and len(nb) > 2:
            seen.add(nb)
            out.append(b)
    return out

def build(pages, query_plan):
    offers = []
    for p in pages:
        offers.extend(p["offers"])
    for o in offers:
        o["_blob"] = norm((o.get("name") or "") + " " + (o.get("raw") or ""))

    # relevance: keep an offer if it shares a token with the client's words or the
    # page came from a topical source; never drop everything.
    core_t = set()
    for kw in query_plan["core"] + query_plan["related"]:
        core_t |= toks(kw)
    scored = []
    for o in offers:
        overlap = len(toks(o["_blob"]) & core_t)
        scored.append((overlap, o))
    if any(s for s, _ in scored):
        keep = [o for s, o in scored if s > 0]
        if len(keep) < 10:      # too aggressive -> keep the lot
            keep = [o for _, o in scored]
    else:
        keep = [o for _, o in scored]
    offers = keep

    # --- outlier screen: an offer far outside its currency's interquartile band is
    # usually a different product (a visa fee, a whole-apartment price, a typo).
    outliers = []
    by_cur_all = defaultdict(list)
    for o in offers:
        by_cur_all[o["currency"]].append(o["price"])
    keep_set = set()
    for cur, prices in by_cur_all.items():
        ps = sorted(prices)
        if len(ps) >= 8:
            q1 = ps[len(ps) // 4]
            q3 = ps[(3 * len(ps)) // 4]
            iqr = q3 - q1
            lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        else:
            lo, hi = min(ps), max(ps)
        for o in offers:
            if o["currency"] != cur:
                continue
            if lo <= o["price"] <= hi:
                keep_set.add(id(o))
            else:
                outliers.append(o)
    offers = [o for o in offers if id(o) in keep_set]

    by_cur = defaultdict(list)
    for o in offers:
        by_cur[o["currency"]].append(o["price"])
    main_cur = max(by_cur, key=lambda c: len(by_cur[c])) if by_cur else None

    concepts = []
    for c in _concepts(query_plan, offers):
        nc = norm(c)
        hits = [o for o in offers if nc and nc in o["_blob"]]
        if len(hits) < 2:
            continue
        doms = {o["domain"] for o in hits}
        prices = [o["price"] for o in hits if o["currency"] == main_cur] or [o["price"] for o in hits]
        concepts.append({
            "concept": c,
            "offers": len(hits),
            "domains": len(doms),
            "score": len(doms) * 3 + len(hits),
            "stats": stats(prices),
            "currency": main_cur,
            "example": sorted(hits, key=lambda o: o["price"])[0]["url"],
        })
    # drop concepts fully contained in a higher-ranked concept with the same hits
    concepts.sort(key=lambda x: (-x["score"], -x["offers"]))
    kept = []
    for c in concepts:
        if any(norm(c["concept"]) in norm(k["concept"]) and k["offers"] >= c["offers"] for k in kept[:6]):
            continue
        kept.append(c)
    concepts = kept[:14]

    sources = {}
    for p in pages:
        d = sources.setdefault(p["domain"], {"domain": p["domain"], "pages": 0, "offers": 0,
                                             "example_url": p["url"], "title": p["title"]})
        d["pages"] += 1
        d["offers"] += len(p["offers"])

    offers.sort(key=lambda o: (o["currency"] != main_cur, o["price"]))
    return {
        "query_plan": query_plan,
        "pages": [{"url": p["url"], "domain": p["domain"], "title": p["title"],
                   "offers": len(p["offers"])} for p in pages],
        "sources": sorted(sources.values(), key=lambda x: -x["offers"]),
        "overall": {c: stats(v) for c, v in by_cur.items()},
        "concepts": concepts,
        "offers": [{k: o[k] for k in ("name", "price", "currency", "url", "domain", "raw",
                                      "nights", "stars", "room") if k in o} for o in offers],
        "offer_count": len(offers),
        "outliers": [{"name": (o.get("name") or "")[:80], "price": o["price"],
                      "currency": o["currency"], "url": o["url"]} for o in outliers][:10],
        "outliers_removed": len(outliers),
        "currency_main": main_cur,
        "searches_used": len(query_plan["queries"]),
    }
