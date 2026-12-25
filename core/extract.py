# -*- coding: utf-8 -*-
"""Pull offers and prices out of an HTML page.

Order of trust: JSON-LD (schema.org Offer/Product) > leaf text rows > raw lines.
Every price keeps the row it came from, so the report can show it verbatim.
"""
import json, re
from bs4 import BeautifulSoup

AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

CUR_MAP = {
    "جنيه": "EGP", "جنيها": "EGP", "ج.م": "EGP", "ج م": "EGP", "egp": "EGP",
    "ريال": "SAR", "ر.س": "SAR", "sar": "SAR", "درهم": "AED", "aed": "AED",
    "دولار": "USD", "usd": "USD", "$": "USD", "يورو": "EUR", "eur": "EUR", "€": "EUR",
    "دينار": "KWD", "kwd": "KWD", "ر.ع": "OMR", "omr": "OMR",
}
CUR_RE = "|".join(sorted([re.escape(k) for k in CUR_MAP], key=len, reverse=True))
NUM = r"([0-9][0-9.,\u066B\u066C\u00A0 ]{0,14}[0-9]|[0-9])"
RE_NUM_CUR = re.compile(rf"(?<![0-9]){NUM}\s*(?:ريال|جنيه|جنيها|ج\.م|درهم|دولار|يورو|دينار)?\s*({CUR_RE})(?![a-zA-Z])", re.I)
RE_CUR_NUM = re.compile(rf"({CUR_RE})\s*{NUM}", re.I)
RE_ATTR_NIGHTS = re.compile(r"(\d{1,2})\s*(?:ليلة|ليالى|ليالي|ليال|nights?)", re.I)
RE_ATTR_DAYS = re.compile(r"(\d{1,2})\s*(?:يوم|أيام|ايام|days?)", re.I)
RE_STARS = re.compile(r"(\d)\s*(?:نجوم|نجمة|stars?)", re.I)
RE_ROOM = re.compile(r"(رباعي|ثلاثي|ثنائي|فردي|quad|triple|double|single)", re.I)
RE_QUESTION = re.compile(r"(^\s*هل\b)|(؟\s*$)|(\?\s*$)")
# rows that describe a cost component, not a sellable offer
RE_COMPONENT = re.compile(r"(رسوم|تأشيرة|فيزا|ميزانية|مصاريف|يومي|يوميا|تكلفة الجيب|الفرق يصل|"
                          r"تذكرة طيران|سعر تذكرة|أسعارنا محسوبة|شامل الطيران فقط)", re.I)
RE_OFFER_WORD = re.compile(r"(باقة|باقات|برنامج|برامج|عمرة|عمره|رحلة|رحلة|package|program|offer)", re.I)
RE_CHILD = re.compile(r"(طفل|أطفال|رضيع|child|infant)", re.I)
RE_PER_PERSON = re.compile(r"(شخص|فرد|معتمر|راكب|per person|/ ?person)", re.I)

def to_num(s):
    s = s.translate(AR_DIGITS)
    s = s.replace("\u066C", "").replace("\u066B", ".").replace("\u00A0", "").replace(" ", "")
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None

def _attr(text):
    out = {}
    m = RE_ATTR_NIGHTS.search(text)
    if m:
        out["nights"] = int(m.group(1))
    m = RE_ATTR_DAYS.search(text)
    if m:
        out["days"] = int(m.group(1))
    m = RE_STARS.search(text)
    if m:
        out["stars"] = int(m.group(1))
    m = RE_ROOM.search(text)
    if m:
        out["room"] = m.group(1)
    return out

def _prices_in(text):
    """Return [(value, currency, matched_text)] for a chunk of text."""
    found = []
    for m in RE_NUM_CUR.finditer(text):
        v = to_num(m.group(1))
        if v is not None:
            found.append((v, CUR_MAP.get(m.group(2).lower(), "UNKNOWN"), m.group(0).strip()))
    for m in RE_CUR_NUM.finditer(text):
        v = to_num(m.group(2))
        if v is not None:
            found.append((v, CUR_MAP.get(m.group(1).lower(), "UNKNOWN"), m.group(0).strip()))
    return found

def _walk_jsonld(obj, found):
    if isinstance(obj, list):
        for x in obj:
            _walk_jsonld(x, found)
        return
    if not isinstance(obj, dict):
        return
    name = obj.get("name") if isinstance(obj.get("name"), str) else None
    offers = obj.get("offers")
    if offers:
        for o in (offers if isinstance(offers, list) else [offers]):
            if not isinstance(o, dict):
                continue
            cur = (o.get("priceCurrency") or "").upper() or None
            for key in ("price", "lowPrice", "highPrice"):
                p = o.get(key)
                if p is None:
                    continue
                val = to_num(str(p))
                if val:
                    found.append({"name": name or "", "price": val, "currency": cur or "UNKNOWN",
                                  "source": "json-ld", "raw": f"{key}={p} {cur or ''}".strip()})
    for v in obj.values():
        if isinstance(v, (dict, list)):
            _walk_jsonld(v, found)

def extract(html, url, domain):
    html = html.translate(AR_DIGITS)
    soup = BeautifulSoup(html, "html.parser")
    for s in soup(["script", "style", "noscript", "svg"]):
        if s.name == "script" and "ld+json" in (s.get("type") or ""):
            continue
        s.decompose()

    title = None
    if soup.title and soup.title.string:
        title = soup.title.string.strip()
    h1 = soup.find("h1")
    if h1:
        title = h1.get_text(" ", strip=True) or title

    offers = []

    # --- JSON-LD -----------------------------------------------------------
    for tag in soup.find_all("script", attrs={"type": re.compile("ld\\+json", re.I)}):
        try:
            data = json.loads(tag.string or "{}")
        except Exception:
            continue
        _walk_jsonld(data, offers)
    for o in offers:
        if o["currency"] == "UNKNOWN":
            o["currency"] = "EGP" if "جنيه" in html else "UNKNOWN"

    # --- leaf rows (table rows, list items, cards, paragraphs) --------------
    row_cands = []
    for el in soup.find_all(["li", "tr", "p", "div", "article", "section", "h2", "h3", "h4", "dd", "span", "td"]):
        t = el.get_text(" ", strip=True)
        t = re.sub(r"\s+", " ", t)
        if not (8 <= len(t) <= 320):
            continue
        if not re.search(CUR_RE, t, re.I):
            continue
        row_cands.append((el, t))
    ids = {id(el) for el, _ in row_cands}
    leaf_rows = []
    for el, t in row_cands:
        if any(id(d) in ids for d in el.find_all(True)):
            continue
        # lift the label to the closest ancestor that still reads like one card
        label = t
        node = el
        for _ in range(4):
            node = node.parent
            if node is None or getattr(node, "name", None) in (None, "[document]", "body", "html"):
                break
            at = re.sub(r"\s+", " ", node.get_text(" ", strip=True))
            if len(at) > len(label) and len(at) <= 300:
                label = at
            else:
                break
        leaf_rows.append((t, label))

    seen_txt = set()
    for t, label in leaf_rows:
        if t in seen_txt:
            continue
        seen_txt.add(t)
        pr = _prices_in(t)
        if not pr:
            continue
        question = bool(RE_QUESTION.search(t))
        per_person = bool(RE_PER_PERSON.search(t))
        hard_component = bool(re.search(r"(رسوم|تأشيرة|فيزا|مصاريف|ميزانية|الفرق يصل|يوميا|يومي)", t))
        component = hard_component or (bool(RE_COMPONENT.search(t)) and not per_person)
        child = bool(RE_CHILD.search(t))
        for v, cur, raw in pr:
            offers.append({"name": label[:200], "price": v, "currency": cur, "source": "row",
                           "raw": t[:220], "question": question,
                           "component": component, "child": child, "per_person": per_person})

    # --- fallback: whole-page lines ----------------------------------------
    if len(offers) < 3:
        lines = [l.strip() for l in soup.get_text("\n").split("\n") if l.strip()]
        head = ""
        for line in lines:
            if len(line) < 90 and not re.search(r"\d", line):
                head = line
            pr = _prices_in(line)
            for v, cur, raw in pr:
                offers.append({"name": (head + " — " + line)[:160], "price": v, "currency": cur,
                               "source": "line", "raw": line[:220],
                               "question": bool(RE_QUESTION.search(line))})

    # --- sanity filter -----------------------------------------------------
    clean, seen = [], set()
    for o in offers:
        if o.get("component") or o.get("child"):
            continue
        p = o["price"]
        if not (50 <= p <= 5_000_000):
            continue
        if 1900 <= p <= 2100 and o["source"] == "line":
            continue
        key = (round(p, 2), "UNK" if o["currency"] == "UNKNOWN" else o["currency"],
               (o["name"] or "")[:50])
        if key in seen:
            continue
        seen.add(key)
        o.update(_attr((o["name"] or "") + " " + o["raw"]))
        o["url"] = url
        o["domain"] = domain
        clean.append(o)

    return {"url": url, "domain": domain, "title": title, "offers": clean,
            "text_len": len(html)}
