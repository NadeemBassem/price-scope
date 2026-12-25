# -*- coding: utf-8 -*-
"""Keyword expansion: turns a domain + keywords into a query plan.

Rule-based on purpose: deterministic, free, no LLM key required, and every
expanded query can be shown to the client before it runs.
"""
import re

AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

# --- intent modifiers -------------------------------------------------------
AR_BUY = ["أسعار", "سعر", "باقات", "عروض", "تكلفة", "أفضل", "مقارنة", "حجز", "برامج"]
AR_INFO = ["شركات", "دليل", "تجارب", "تقييمات"]
EN_BUY = ["price", "prices", "packages", "offers", "cost", "compare", "best", "booking"]
EN_INFO = ["companies", "guide", "reviews"]

# --- domain lexicon (extendable) -------------------------------------------
# Each entry: trigger token -> related phrases that a buyer would actually type.
LEXICON = {
    "عمرة": ["باقات عمرة", "برامج عمرة", "عمرة من مصر", "أسعار العمرة", "عمرة اقتصادية",
             "عمرة خمس نجوم", "عمرة رجب", "عمرة رمضان", "فنادق مكة", "تأشيرة عمرة"],
    "حج": ["باقات حج", "برامج حج", "أسعار الحج", "حج سياحي", "حج أفراد"],
    "سياحة": ["رحلات سياحية", "عروض سياحية", "باقات سياحية", "شركات سياحة", "رحلات داخلية"],
    "umrah": ["umrah packages", "umrah prices", "umrah from egypt", "cheap umrah package",
              "umrah visa", "makkah hotels"],
    "travel": ["travel packages", "travel agency", "holiday packages", "tour operator"],
    "أثاث": ["غرف نوم", "انتريهات", "مطابخ", "أسعار الأثاث", "معارض أثاث"],
    "عقارات": ["شقق للبيع", "أسعار الشقق", "إيجار شقق", "مطورين عقاريين"],
    "ملابس": ["ملابس رجالية", "ملابس نسائية", "أسعار الملابس", "متاجر ملابس"],
    "موبايل": ["أسعار الموبايلات", "هواتف جديدة", "مقارنة موبايلات"],
    "laptop": ["laptops price", "gaming laptop", "ultrabook price"],
}

REGION_AR = {"eg": "مصر", "sa": "السعودية", "ae": "الإمارات", "kw": "الكويت", "qa": "قطر"}
REGION_EN = {"eg": "egypt", "sa": "saudi arabia", "ae": "uae", "kw": "kuwait", "qa": "qatar"}

CITY_AR = {
    "eg": ["القاهرة", "الإسكندرية", "المنصورة", "الجيزة"],
    "sa": ["الرياض", "جدة", "مكة", "المدينة"],
    "ae": ["دبي", "أبوظبي", "الشارقة"],
}


def _clean(t: str) -> str:
    t = (t or "").translate(AR_DIGITS)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def related_terms(domain: str, keywords, lang_hint="ar"):
    """Concepts the client may not have typed but buyers do. Shown in the UI."""
    out = []
    blob = _clean(domain + " " + " ".join(keywords)).lower()
    for trigger, terms in LEXICON.items():
        if trigger in blob:
            out.extend(terms)
    return list(dict.fromkeys(out))


def build_query_plan(domain, keywords, scope="global", country="eg", max_queries=12):
    """Return {'queries':[...], 'related':[...], 'core':[...]} ready to run."""
    domain = _clean(domain)
    keywords = [_clean(k) for k in keywords if _clean(k)]
    core = list(dict.fromkeys(keywords + ([domain] if domain else [])))
    related = related_terms(domain, keywords)

    qs = []

    def add(q):
        q = re.sub(r"\s+", " ", q).strip()
        if q and q.lower() not in {x.lower() for x in qs}:
            qs.append(q)

    # 1. direct commercial queries around the client's own words
    for kw in core[:3]:
        for mod in AR_BUY[:5]:
            add(f"{mod} {kw}")
    # 2. related concepts with a buy modifier
    for term in related[:6]:
        add(f"أسعار {term}" if " " in term else f"أسعار {term}")
    # 3. region-scoped queries
    if scope != "global":
        reg_ar = REGION_AR.get(country, "")
        reg_en = REGION_EN.get(country, "")
        for kw in core[:2]:
            if reg_ar:
                add(f"{kw} في {reg_ar}")
            for city in CITY_AR.get(country, [])[:2]:
                add(f"{kw} {city}")
        for kw in core[:2]:
            if reg_en:
                add(f"{kw} prices {reg_en}")
    # 4. English equivalents for cross-source coverage
    for term in [t for t in related if re.match(r"[a-z]", t)][:3]:
        add(term)
    for kw in core[:1]:
        if re.search(r"[\u0600-\u06FF]", kw):
            pass
        else:
            for mod in EN_BUY[:3]:
                add(f"{kw} {mod}")

    return {"queries": qs[:max_queries], "related": related, "core": core}


LATIN_HINTS = {
    "عمرة": ["umrah", "omra", "umra"], "حج": ["hajj", "haj"],
    "باقة": ["package", "packages", "program"], "باقات": ["package", "packages"],
    "برنامج": ["program", "programs"], "سعر": ["price", "prices", "cost"],
    "أسعار": ["price", "prices"], "عروض": ["offer", "offers", "deal"],
    "فنادق": ["hotel", "hotels"], "مكة": ["makkah", "mecca"],
    "المدينة": ["madinah", "medina"], "سياحة": ["tour", "travel", "tourism"],
    "رحلات": ["trip", "trips", "tour"],
}

def url_tokens(terms):
    """Tokens used to score URL slugs: latin slugs are what sites actually use."""
    out = set()
    for t in terms:
        t = _clean(t).lower()
        if not t:
            continue
        if re.search(r"[a-z]", t):
            for w in re.findall(r"[a-z0-9]{3,}", t):
                out.add(w)
            continue
        for w in re.findall(r"[\w\u0600-\u06FF]{3,}", t):
            out.add(w)
        for ar, latin in LATIN_HINTS.items():
            if ar in t:
                out.update(latin)
    out.update({"package", "packages", "price", "prices", "offer", "offers", "program"})
    return sorted(out)
