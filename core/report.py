# -*- coding: utf-8 -*-
"""HTML report: Arabic RTL, brandable, self-contained (no external assets)."""
import html
from datetime import datetime

def esc(s):
    return html.escape(str(s if s is not None else ""))

def money(v, cur):
    if v is None:
        return "—"
    try:
        return f"{v:,.0f} {cur or ''}".strip()
    except Exception:
        return f"{v} {cur or ''}"

def _histogram(prices):
    if not prices:
        return ""
    lo, hi = min(prices), max(prices)
    if hi <= lo:
        hi = lo + 1
    buckets = 8
    step = (hi - lo) / buckets
    counts = [0] * buckets
    for p in prices:
        counts[min(buckets - 1, int((p - lo) / step))] += 1
    mx = max(counts) or 1
    W, H, pad = 640, 150, 28
    bw = (W - pad * 2) / buckets
    bars = []
    for i, c in enumerate(counts):
        h = (H - 46) * c / mx
        x = pad + i * bw + 4
        y = H - 30 - h
        bars.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw-8:.1f}" height="{h:.1f}" rx="3" fill="var(--brand)"/>')
        if c:
            bars.append(f'<text x="{x + (bw-8)/2:.1f}" y="{y-5:.1f}" text-anchor="middle" font-size="10" fill="#666">{c}</text>')
        bars.append(f'<text x="{x + (bw-8)/2:.1f}" y="{H-12}" text-anchor="middle" font-size="10" fill="#888">{lo + i*step:,.0f}</text>')
    return f'<svg viewBox="0 0 {W} {H}" width="100%" height="{H}" role="img" aria-label="توزيع الأسعار">{"".join(bars)}</svg>'

def render(result, brand=None, report_id=None):
    brand = brand or {}
    name = brand.get("brand_name") or brand.get("name") or "تقرير الأسعار"
    color = brand.get("brand_color") or "#0f766e"
    meta = result.get("meta", {})
    plan = result.get("query_plan", {})
    overall = result.get("overall", {})
    main_cur = result.get("currency_main")
    o = overall.get(main_cur, {}) if main_cur else {}
    concepts = [c for c in result.get("concepts", [])
                if not __import__("re").search(r"\d", c["concept"])
                and c["concept"].strip() not in ("السعر الأوسط", "المتوسط")]
    offers = result.get("offers", [])
    sources = result.get("sources", [])
    scope_ar = {"global": "عام (كل الدول)", "country": f"دولة: {meta.get('country','').upper()}",
                "region": "منطقة محددة"}.get(meta.get("scope", "global"), meta.get("scope", ""))
    gen = meta.get("generated_at", "")
    try:
        gen = datetime.fromisoformat(gen.replace("Z", "+00:00")).strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        pass
    prices = [x["price"] for x in offers if x.get("currency") == main_cur] or [x["price"] for x in offers]

    rows_concepts = "".join(
        f"<tr><td class='c'>{esc(c['concept'])}</td><td class='n'>{c['offers']}</td>"
        f"<td class='n'>{c['domains']}</td>"
        f"<td class='n'>{money(c['stats'].get('min'), c['currency'])} – {money(c['stats'].get('max'), c['currency'])}</td>"
        f"<td class='n'>{money(c['stats'].get('median'), c['currency'])}</td>"
        f"<td class='n'><a href='{esc(c['example'])}' target='_blank' rel='noopener'>مصدر</a></td></tr>"
        for c in concepts)
    rows_offers = "".join(
        f"<tr><td class='n'>{money(x['price'], x['currency'])}</td>"
        f"<td>{esc((x.get('name') or '')[:120])}</td>"
        f"<td><a href='{esc(x['url'])}' target='_blank' rel='noopener'>{esc(x['domain'])}</a></td></tr>"
        for x in offers[:40])
    rows_sources = "".join(
        f"<tr><td><a href='{esc(s['example_url'])}' target='_blank' rel='noopener'>{esc(s['domain'])}</a></td>"
        f"<td class='n'>{s['pages']}</td><td class='n'>{s['offers']}</td>"
        f"<td>{esc((s.get('title') or '')[:80])}</td></tr>"
        for s in sources)
    blocked = meta.get("blocked", [])
    skipped = meta.get("skipped_hosts", {})
    blocked_rows = "".join(f"<li><span dir='ltr'>{esc(u[:110])}</span> — {esc(r)}</li>" for u, r in blocked[:12])
    skipped_rows = "".join(f"<li><span dir='ltr'>{esc(h)}</span> — {esc(r)}</li>" for h, r in list(skipped.items())[:12])
    queries = "".join(f"<span class='chip'>{esc(q)}</span>" for q in plan.get("queries", []))
    related = "".join(f"<span class='chip alt'>{esc(q)}</span>" for q in plan.get("related", [])[:14])

    return f"""<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(name)} — {esc(meta.get('domain',''))}</title>
<style>
:root{{--brand:{color};--ink:#111827;--muted:#6b7280;--line:#e5e7eb;--bg:#f8fafc}}
*{{box-sizing:border-box}}
body{{margin:0;font-family:"Segoe UI",Tahoma,"Noto Naskh Arabic",Arial,sans-serif;background:var(--bg);color:var(--ink);line-height:1.65}}
.wrap{{max-width:1040px;margin:0 auto;padding:0 18px 60px}}
header{{background:var(--brand);color:#fff;padding:26px 0 22px;margin-bottom:22px}}
header .wrap{{padding-bottom:0}}
header h1{{margin:0 0 6px;font-size:24px;font-weight:700}}
header .sub{{opacity:.9;font-size:14px}}
.brand{{font-size:13px;letter-spacing:.3px;opacity:.9;margin-bottom:10px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:18px 0 26px}}
.card{{background:#fff;border:1px solid var(--line);border-radius:12px;padding:14px 16px}}
.card .k{{font-size:12px;color:var(--muted)}}
.card .v{{font-size:20px;font-weight:700;margin-top:4px}}
section{{background:#fff;border:1px solid var(--line);border-radius:14px;padding:18px 20px;margin-bottom:18px}}
h2{{font-size:17px;margin:0 0 12px;padding-bottom:8px;border-bottom:1px solid var(--line)}}
table{{width:100%;border-collapse:collapse;font-size:14px}}
th{{text-align:right;font-size:12px;color:var(--muted);font-weight:600;padding:8px 6px;border-bottom:1px solid var(--line)}}
td{{padding:9px 6px;border-bottom:1px solid #f1f5f9;vertical-align:top}}
td.n{{white-space:nowrap;font-variant-numeric:tabular-nums}}
tr:last-child td{{border-bottom:none}}
a{{color:var(--brand);text-decoration:none}}
a:hover{{text-decoration:underline}}
.chip{{display:inline-block;background:#f1f5f9;border:1px solid var(--line);border-radius:999px;padding:3px 10px;margin:3px;font-size:12px}}
.chip.alt{{background:#fff;border-style:dashed}}
.scope{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;font-size:14px}}
.scope div b{{color:var(--muted);font-weight:600;font-size:12px;display:block}}
.note{{font-size:13px;color:var(--muted)}}
ul.lim{{margin:6px 0 0;padding-inline-start:18px;font-size:13px;color:#374151}}
footer{{text-align:center;font-size:12px;color:var(--muted);margin-top:26px}}
@media print{{body{{background:#fff}}section{{break-inside:avoid}}}}
</style></head><body>
<header><div class="wrap">
  <div class="brand">{esc(name)}</div>
  <h1>تقرير الطلب والأسعار: {esc(meta.get('domain',''))}</h1>
  <div class="sub">{esc(scope_ar)} · {esc(gen)} · {result.get('offer_count',0)} سعر من {len(sources)} موقع</div>
</div></header>
<div class="wrap">
<section>
  <h2>النطاق</h2>
  <div class="scope">
    <div><b>المجال / المنتج</b>{esc(meta.get('domain',''))}</div>
    <div><b>المنطقة</b>{esc(scope_ar)}</div>
    <div><b>الكلمات المفتاحية</b>{esc("، ".join(meta.get('keywords',[])))}</div>
    <div><b>تاريخ التشغيل</b>{esc(gen)}</div>
  </div>
</section>
<div class="cards">
  <div class="card"><div class="k">أقل سعر</div><div class="v">{money(o.get('min'), main_cur)}</div></div>
  <div class="card"><div class="k">الوسيط</div><div class="v">{money(o.get('median'), main_cur)}</div></div>
  <div class="card"><div class="k">المتوسط</div><div class="v">{money(o.get('mean'), main_cur)}</div></div>
  <div class="card"><div class="k">أعلى سعر</div><div class="v">{money(o.get('max'), main_cur)}</div></div>
  <div class="card"><div class="k">عدد الأسعار المرصودة</div><div class="v">{result.get('offer_count',0)}</div></div>
  <div class="card"><div class="k">عدد المواقع</div><div class="v">{len(sources)}</div></div>
</div>
<section>
  <h2>أكتر الحاجات المطلوبة</h2>
  <p class="note">الترتيب حسب انتشار الحاجة بين المواقع وعدد العروض المرصودة لها، مش أرقام مبيعات.</p>
  <table><thead><tr><th>الحاجة</th><th>عروض</th><th>مواقع</th><th>نطاق السعر</th><th>الوسيط</th><th>مصدر</th></tr></thead>
  <tbody>{rows_concepts or '<tr><td colspan="6" class="note">مفيش بيانات كفاية.</td></tr>'}</tbody></table>
</section>
<section>
  <h2>توزيع الأسعار</h2>
  {_histogram(prices) if prices else '<p class="note">مفيش أسعار كفاية لرسم التوزيع.</p>'}
</section>
<section>
  <h2>الكلمات اللي اشتغلنا عليها</h2>
  <div>{queries}</div>
  <p class="note" style="margin-top:10px">كلمات مرتبطة اتوسّعنا بيها:</p>
  <div>{related}</div>
</section>
<section>
  <h2>أمثلة بأسعارها ومصادرها</h2>
  <table><thead><tr><th>السعر</th><th>العرض كما هو منشور</th><th>المصدر</th></tr></thead>
  <tbody>{rows_offers or '<tr><td colspan="3" class="note">مفيش عروض.</td></tr>'}</tbody></table>
</section>
<section>
  <h2>المصادر</h2>
  <table><thead><tr><th>الموقع</th><th>صفحات</th><th>أسعار</th><th>العنوان</th></tr></thead>
  <tbody>{rows_sources or '<tr><td colspan="4" class="note">—</td></tr>'}</tbody></table>
</section>
<section>
  <h2>الحدود والملاحظات</h2>
  <ul class="lim">
    <li>الأسعار دي أسعار منشورة على المواقع وقت التشغيل ({esc(gen)})، ومش عروض حية مضمونة.</li>
    <li>عدد الصفحات اللي اتقرأت: {meta.get('pages_requested',0)} · صفحات فيها أسعار: {meta.get('pages_with_prices',0)}.</li>
    <li>مزوّد البحث المستخدم: {esc(meta.get('log',{}).get('search_provider') or 'سكرابينج مباشر للمصادر (بدون مزوّد مدفوع)')}.</li>
    <li>عمليات البحث المستهلكة في التقرير ده: {result.get('searches_used',0)}.</li>
    <li>أسعار مستبعدة كشواذ (برّه نطاق الوسيط): {result.get('outliers_removed',0)}.</li>
    <li>مواقع اتحترم رفضها (robots.txt) أو مش متاحة:
      <ul>{skipped_rows or '<li>—</li>'}</ul></li>
    <li>روابط فشلت أو من غير سعر: <ul>{blocked_rows or '<li>—</li>'}</ul></li>
  </ul>
</section>
<footer>تم إنشاء التقرير آليًا · {esc(name)} · {esc(report_id or '')}</footer>
</div></body></html>"""
