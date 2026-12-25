# -*- coding: utf-8 -*-
"""PriceScope - web scraping / price research tool (v1).

Run:  python3 app.py [port]
Env:  ADMIN_TOKEN (optional), DB_PATH (optional), PORT (optional)
"""
import json, os, secrets, sys, threading, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse, quote

from core import engine, report, store

BASE = os.path.dirname(os.path.abspath(__file__))
RUNS = os.path.join(BASE, "runs")
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN") or ""

# ---------- helpers ---------------------------------------------------------
def page(title, body, user=None, brand_color="#0f766e"):
    nav = ""
    if user:
        nav = (f"<nav><a href='/app'>التقارير</a>"
               f"<span class='who'>{user['client_name']} · {user['email']}</span>"
               f"<a href='/logout'>خروج</a></nav>")
    return f"""<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>
<style>
:root{{--brand:{brand_color};--ink:#0f172a;--muted:#64748b;--line:#e2e8f0}}
*{{box-sizing:border-box}}body{{margin:0;font-family:"Segoe UI",Tahoma,Arial,sans-serif;background:#f8fafc;color:var(--ink)}}
nav{{background:var(--brand);color:#fff;padding:12px 22px;display:flex;gap:18px;align-items:center}}
nav a{{color:#fff;text-decoration:none;font-size:14px;opacity:.95}}nav .who{{margin-inline-start:auto;font-size:13px;opacity:.9}}
.wrap{{max-width:900px;margin:24px auto;padding:0 18px}}
.card{{background:#fff;border:1px solid var(--line);border-radius:14px;padding:20px 22px;margin-bottom:18px}}
h1{{font-size:21px;margin:0 0 4px}}h2{{font-size:16px;margin:0 0 14px}}
label{{display:block;font-size:13px;color:var(--muted);margin:12px 0 5px}}
input,select,textarea{{width:100%;padding:10px 12px;border:1px solid var(--line);border-radius:9px;font:inherit;background:#fff}}
input[type=checkbox]{{width:auto}}
button{{background:var(--brand);color:#fff;border:0;border-radius:9px;padding:11px 20px;font:inherit;font-weight:600;cursor:pointer;margin-top:16px}}
button.ghost{{background:#fff;color:var(--brand);border:1px solid var(--brand)}}
.row{{display:grid;grid-template-columns:1fr 1fr;gap:14px}}
table{{width:100%;border-collapse:collapse;font-size:14px}}
th{{text-align:right;font-size:12px;color:var(--muted);padding:8px 6px;border-bottom:1px solid var(--line)}}
td{{padding:9px 6px;border-bottom:1px solid #f1f5f9}}
.meter{{height:9px;background:#eef2f7;border-radius:99px;overflow:hidden;margin-top:6px}}
.meter i{{display:block;height:100%;background:var(--brand)}}
.muted{{color:var(--muted);font-size:13px}}
.pill{{display:inline-block;padding:2px 9px;border-radius:99px;font-size:12px;background:#eef2f7}}
.pill.ok{{background:#dcfce7;color:#166534}}.pill.run{{background:#dbeafe;color:#1e40af}}
.pill.err{{background:#fee2e2;color:#991b1b}}
</style></head><body>{nav}<div class="wrap">{body}</div></body></html>"""

PRICING_HTML = """
<div class="card">
  <h2>الباقات</h2>
  <table>
    <tr><th></th><th>الأساسي (تلقائي)</th><th>الموسّع (يدوي)</th></tr>
    <tr><td>الوقت</td><td>تقرير في دقيقة</td><td>لحد ٢٤ ساعة</td></tr>
    <tr><td>التغطية</td><td>تلقائي في دقيقة من المواقع اللي بتسمح</td>
        <td>بيتجهّز يدويًا ومصادره أوسع</td></tr>
    <tr><td>السعر</td><td>ضمن الاشتراك الشهري</td><td>منفصل عن الاشتراك</td></tr>
  </table>
</div>"""

def scope_label(scope, country):
    return {"global": "عام (كل الدول)", "country": f"دولة: {country.upper()}",
            "region": "منطقة محددة"}.get(scope, scope)

# ---------- job runner ------------------------------------------------------
def run_job(rid):
    r = store.get_report(rid)
    try:
        store.update_report(rid, status="running", stage="بدء التشغيل", pct=2)
        def progress(msg, pct=None):
            kw = {"stage": msg}
            if pct is not None:
                kw["pct"] = pct
            store.update_report(rid, **kw)
        result = engine.run(
            r["domain"], json.loads(r["keywords"] or "[]"),
            scope=r["scope"], country=r["country"] or "eg",
            max_pages=int(os.environ.get("MAX_PAGES", 18)), per_host=4,
            use_search=os.environ.get("USE_SEARCH", "0") == "1", delay=0.8, progress=progress)
        html = report.render(result, brand={"brand_name": r["brand_name"] or r["client_name"] or "",
                                           "brand_color": r["brand_color"] or "#0f766e"}, report_id=rid)
        path = os.path.join(RUNS, f"{rid}.html")
        os.makedirs(RUNS, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
        store.update_report(rid, status="done", stage="تم", pct=100,
                            searches=result.get("searches_used", 0),
                            pages=result["meta"]["pages_requested"],
                            offers=result["offer_count"],
                            result_json=json.dumps(result, ensure_ascii=False),
                            html_path=path)
        store.log_usage(r["client_id"], rid, "searches", result.get("searches_used", 0))
        store.log_usage(r["client_id"], rid, "pages", result["meta"]["pages_requested"])
    except Exception as e:
        store.update_report(rid, status="error", stage=f"خطأ: {e}",
                            error=traceback.format_exc()[-2000:])

# ---------- HTTP ------------------------------------------------------------
class H(BaseHTTPRequestHandler):
    server_version = "PriceScope/0.1"

    def _send(self, code, body, ctype="text/html; charset=utf-8", headers=None):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, loc, cookie=None):
        self.send_response(303)
        self.send_header("Location", loc)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()

    def _user(self):
        cookie = self.headers.get("Cookie", "")
        tok = None
        for part in cookie.split(";"):
            if part.strip().startswith("sid="):
                tok = part.strip()[4:]
        return store.session_user(tok) if tok else None

    def do_GET(self):
        u = urlparse(self.path)
        p, q = u.path, parse_qs(u.query)
        try:
            if p == "/":
                return self._redirect("/app" if self._user() else "/login")
            if p == "/login":
                return self._send(200, page("تسجيل الدخول", """
<div class="card" style="max-width:420px;margin:60px auto">
<h1>تسجيل الدخول</h1><p class="muted">أداة تحليل الطلب والأسعار</p>
<form method="post" action="/login">
<label>الإيميل</label><input name="email" type="email" required>
<label>كلمة السر</label><input name="password" type="password" required>
<button>دخول</button></form></div>"""))
            if p == "/logout":
                return self._redirect("/login", "sid=; Path=/; Max-Age=0")
            if p == "/app":
                return self.dashboard(q)
            if p.startswith("/r/"):
                return self.report_view(p.split("/")[2], p.endswith("/report"))
            if p.startswith("/api/r/"):
                r = store.get_report(p.split("/")[3])
                if not r:
                    return self._send(404, "{}", "application/json")
                return self._send(200, json.dumps({"status": r["status"], "stage": r["stage"],
                                                   "pct": r["pct"], "offers": r["offers"]},
                                                  ensure_ascii=False), "application/json")
            if p.startswith("/ext/") and p.endswith("/file"):
                return self.ext_file(p.split("/")[2])
            if p == "/admin":
                return self.admin(q)
            return self._send(404, page("مش موجود", "<div class='card'>الصفحة مش موجودة</div>"))
        except Exception as e:
            traceback.print_exc()
            return self._send(500, page("خطأ", f"<div class='card'>{e}</div>"))

    def do_POST(self):
        u = urlparse(self.path)
        if u.path == "/admin/ext/upload" and "multipart/form-data" in self.headers.get("Content-Type", ""):
            try:
                return self.admin_ext_upload()
            except Exception as e:
                traceback.print_exc()
                return self._send(500, str(e))
        n = int(self.headers.get("Content-Length") or 0)
        form = parse_qs(self.rfile.read(n).decode("utf-8"))
        f = {k: v[0] for k, v in form.items()}
        if u.path == "/login":
            tok = store.login(f.get("email", ""), f.get("password", ""))
            if not tok:
                return self._send(401, page("فشل الدخول", "<div class='card'>الإيميل أو كلمة السر غلط. <a href='/login'>حاول تاني</a></div>"))
            return self._redirect("/app", f"sid={tok}; Path=/; HttpOnly; SameSite=Lax; Max-Age=604800")
        user = self._user()
        if not user:
            return self._redirect("/login")
        if u.path == "/run":
            used = store.reports_this_month(user["client_id"])
            if used >= user["report_quota"]:
                return self._send(403, page("الحد خلص", f"<div class='card'>وصلت لحد {user['report_quota']} تقارير الشهر ده.</div>", user))
            kws = [k.strip() for k in (f.get("keywords") or "").replace("،", ",").split(",") if k.strip()]
            rid = store.create_report(user["client_id"], user["id"], f.get("domain", "").strip(),
                                      kws, f.get("scope", "country"), f.get("country", "eg"))
            threading.Thread(target=run_job, args=(rid,), daemon=True).start()
            return self._redirect(f"/r/{rid}")
        if u.path == "/ext/request":
            kws = [k.strip() for k in (f.get("keywords") or "").replace("،", ",").split(",") if k.strip()]
            rid = store.create_ext_request(user["client_id"], user["id"], f.get("domain", "").strip(),
                                           kws, f.get("scope", "country"), f.get("country", "eg"),
                                           f.get("note", ""))
            store.log_usage(user["client_id"], f"ext:{rid}", "ext_request", 1)
            return self._redirect("/app?ext=1")
        if u.path == "/admin/ext/upload":
            tok = f.get("token", "")
            if not ADMIN_TOKEN or tok != ADMIN_TOKEN:
                return self._send(403, "forbidden")
            return self.admin_ext_upload()
        if u.path == "/admin/ext/update":
            tok = f.get("token", "")
            if not ADMIN_TOKEN or tok != ADMIN_TOKEN:
                return self._send(403, "forbidden")
            rid = int(f.get("id", "0") or 0)
            kw = {}
            if f.get("status"):
                kw["status"] = f["status"]
            if "price_note" in f:
                kw["price_note"] = f["price_note"]
            store.update_ext_request(rid, **kw)
            return self._redirect(f"/admin?token={quote(tok)}")
        if u.path == "/admin/client":
            tok = f.get("token", "")
            if not ADMIN_TOKEN or tok != ADMIN_TOKEN:
                return self._send(403, "forbidden")
            store.create_client(f.get("name", ""), f.get("brand", "") or f.get("name", ""),
                                f.get("color", "#0f766e"), f.get("plan", "small"),
                                int(f.get("quota", 5) or 5), f.get("email", ""), f.get("password", ""))
            return self._redirect(f"/admin?token={quote(tok)}")
        return self._send(404, "not found")

    # --- views -------------------------------------------------------------
    def dashboard(self, q=None):
        q = q or {}
        user = self._user()
        if not user:
            return self._redirect("/login")
        used = store.reports_this_month(user["client_id"])
        searches = store.searches_this_month(user["client_id"])
        quota = user["report_quota"]
        pct = min(100, int(100 * used / max(1, quota)))
        ext_confirm = ""
        if user and q.get("ext"):
            ext_confirm = ("<div class='card' style='border-color:#0f766e'>"
                           "<b>تم تسجيل طلبك.</b> التقرير الموسّع بيتجهّز يدويًا بواسطة فريقنا، "
                           "وبيغطي مواقع ومصادر أكتر، وبياخد لحد ٢٤ ساعة.</div>")
        ext_rows = ""
        ext_list = store.list_ext_requests(user["client_id"])
        if ext_list:
            STATUS = {"requested": "مطلوب", "working": "شغال", "ready": "جاهز"}
            PILL = {"requested": "", "working": "run", "ready": "ok"}
            parts = []
            for e in ext_list:
                link = ""
                if e["status"] == "ready":
                    link = "<a href='/ext/%d/file'>تحميل التقرير</a>" % e["id"]
                parts.append(
                    "<tr><td>%s</td><td><span class='pill %s'>%s</span></td><td class='muted'>%s</td><td>%s</td></tr>"
                    % (e["domain"], PILL.get(e["status"], ""), STATUS.get(e["status"], e["status"]),
                       e["created_at"], link))
            ext_rows = ("<table><thead><tr><th>المجال</th><th>الحالة</th><th>اتطلب</th><th></th></tr></thead><tbody>"
                        + "".join(parts) + "</tbody></table>")
        rows = "".join(
            f"<tr><td>{r['domain']}</td><td>{scope_label(r['scope'], r['country'])}</td>"
            f"<td><span class='pill {'ok' if r['status']=='done' else ('err' if r['status']=='error' else 'run')}'>{r['status']}</span></td>"
            f"<td>{r['offers']}</td><td>{r['searches']}</td><td>{r['created_at']}</td>"
            f"<td><a href='/r/{r['id']}'>فتح</a></td></tr>"
            for r in store.list_reports(user["client_id"]))
        body = f"""
<div class="card">
  <h1>تقرير جديد</h1>
  <p class="muted">التقرير = سؤال واحد عن نطاق واحد: مجال/منتج + منطقة.</p>
  <form method="post" action="/run">
    <label>المجال / المنتج</label>
    <input name="domain" placeholder="مثال: باقات العمرة" required>
    <label>كلمات مفتاحية (اختياري، مفصولة بفاصلة)</label>
    <input name="keywords" placeholder="عمرة, سياحة">
    <div class="row">
      <div><label>النطاق الجغرافي</label>
        <select name="scope"><option value="country">دولة</option><option value="global">عام (كل الدول)</option></select></div>
      <div><label>الدولة</label>
        <select name="country"><option value="eg">مصر</option><option value="sa">السعودية</option>
        <option value="ae">الإمارات</option><option value="kw">الكويت</option><option value="qa">قطر</option></select></div>
    </div>
    <button>شغّل التقرير</button>
  </form>
</div>
<div class="card">
  <h2>استخدامك الشهر ده</h2>
  <p class="muted">{used} من {quota} تقارير · {searches} عملية بحث</p>
  <div class="meter"><i style="width:{pct}%"></i></div>
</div>
{PRICING_HTML}
{ext_confirm}
<div class="card">
  <h2>اطلب تقرير موسّع</h2>
  <p class="muted">التقرير الموسّع بيغطي مواقع ومصادر أكتر. بيتجهّز يدويًا بواسطة فريقنا ومش بيتولد من الأداة، وبياخد لحد ٢٤ ساعة. سعره منفصل عن الاشتراك.</p>
  <form method="post" action="/ext/request">
    <label>المجال / المنتج</label><input name="domain" required>
    <div class="row"><div><label>كلمات مفتاحية</label><input name="keywords"></div>
      <div><label>ملاحظات (اختياري)</label><input name="note"></div></div>
    <div class="row"><div><label>النطاق</label>
      <select name="scope"><option value="country">دولة</option><option value="global">عام</option></select></div>
      <div><label>الدولة</label><select name="country"><option value="eg">مصر</option><option value="sa">السعودية</option><option value="ae">الإمارات</option></select></div></div>
    <button>اطلب تقرير موسّع</button>
  </form>
  {ext_rows}
</div>
<div class="card">
  <h2>تقاريرك</h2>
  <table><thead><tr><th>المجال</th><th>النطاق</th><th>الحالة</th><th>أسعار</th><th>بحوث</th><th>التاريخ</th><th></th></tr></thead>
  <tbody>{rows or '<tr><td colspan="7" class="muted">مفيش تقارير لسه.</td></tr>'}</tbody></table>
</div>"""
        return self._send(200, page("التقارير", body, user, user["brand_color"] or "#0f766e"))

    def report_view(self, rid, raw):
        user = self._user()
        if not user:
            return self._redirect("/login")
        r = store.get_report(rid)
        if not r or r["client_id"] != user["client_id"]:
            return self._send(404, page("مش موجود", "<div class='card'>التقرير مش موجود.</div>", user))
        if raw and r["status"] == "done" and r["html_path"] and os.path.exists(r["html_path"]):
            with open(r["html_path"], encoding="utf-8") as f:
                return self._send(200, f.read())
        body = f"""
<div class="card">
  <h1>{r['domain']}</h1>
  <p class="muted">النطاق: {scope_label(r['scope'], r['country'])} · الحالة: {r['status']} · {r['stage'] or ''}</p>
  <div class="meter"><i style="width:{r['pct'] or 0}%"></i></div>
  <p class="muted" id="st">{r['pct'] or 0}%</p>
  {'<p><a href="/r/' + rid + '/report">افتح التقرير</a></p>' if r['status']=='done' else ''}
  {f"<pre class='muted'>{r['error']}</pre>" if r['status']=='error' else ''}
</div>
<script>
async function tick(){{
  const j = await (await fetch('/api/r/{rid}')).json();
  document.querySelector('.meter i').style.width = (j.pct||0)+'%';
  document.getElementById('st').textContent = (j.stage||'') + ' — ' + (j.pct||0) + '%';
  if(j.status==='done'){{ location.href='/r/{rid}/report'; }}
  else setTimeout(tick, 2500);
}}
setTimeout(tick, 1500);
</script>"""
        return self._send(200, page("تقرير", body, user, user["brand_color"] or "#0f766e"))

    def admin(self, q):
        tok = (q.get("token") or [""])[0]
        if not ADMIN_TOKEN or tok != ADMIN_TOKEN:
            return self._send(403, page("ممنوع", "<div class='card'>محتاج توكن الأدمن.</div>"))
        rows = "".join(
            f"<tr><td>{c['id']}</td><td>{c['name']}</td><td>{c['email'] or '-'}</td><td>{c['plan']}</td>"
            f"<td>{c['reports_month']}/{c['report_quota']}</td><td>{c['searches_month']}</td>"
            f"<td>{c['reports_total']}</td><td>{'نشط' if c['active'] else 'موقوف'}</td></tr>"
            for c in store.client_summary())
        ext = store.list_ext_requests()
        badge = f"({store.ext_new_count()} جديد)" if store.ext_new_count() else ""
        ext_rows = "".join(
            f"<tr><td>{e['id']}</td><td>{e['client_name'] or '-'}</td><td>{e['domain']}<br><span class='muted'>{e['keywords']}</span></td>"
            f"<td><form method='post' action='/admin/ext/update' style='display:flex;gap:6px;align-items:center'>"
            f"<input type='hidden' name='token' value='{tok}'><input type='hidden' name='id' value='{e['id']}'>"
            f"<select name='status'><option value='requested'{' selected' if e['status']=='requested' else ''}>مطلوب</option>"
            f"<option value='working'{' selected' if e['status']=='working' else ''}>شغال</option>"
            f"<option value='ready'{' selected' if e['status']=='ready' else ''}>جاهز</option></select>"
            f"<input name='price_note' value='{e['price_note'] or ''}' placeholder='السعر' style='width:90px'>"
            f"<button style='margin:0;padding:6px 10px'>حفظ</button></form></td>"
            f"<td><form method='post' action='/admin/ext/upload' enctype='multipart/form-data'>"
            f"<input type='hidden' name='token' value='{tok}'><input type='hidden' name='id' value='{e['id']}'>"
            f"<input type='file' name='file'><button style='margin:0;padding:6px 10px'>رفع</button></form>"
            f"{('<div class=muted>' + (e['file_name'] or '') + '</div>') if e['file_name'] else ''}</td></tr>"
            for e in ext) or "<tr><td colspan='6' class='muted'>مفيش طلبات.</td></tr>"
        body = f"""
<div class="card"><h1>إدارة العملاء</h1>
<table><thead><tr><th>#</th><th>العميل</th><th>الإيميل</th><th>الباقة</th><th>تقارير/الحد</th><th>بحوث الشهر</th><th>إجمالي التقارير</th><th>الحالة</th></tr></thead>
<tbody>{rows or '<tr><td colspan="8" class="muted">مفيش عملاء.</td></tr>'}</tbody></table></div>
<div class="card"><h2>طلبات التقارير الموسّعة {badge}</h2>
<table><thead><tr><th>#</th><th>العميل</th><th>المجال</th><th>الحالة</th><th>السعر (حقل حر)</th><th>الملف</th></tr></thead>
<tbody>{ext_rows}</tbody></table></div>
<div class="card"><h2>عميل جديد</h2>
<form method="post" action="/admin/client">
<input type="hidden" name="token" value="{tok}">
<div class="row"><div><label>اسم العميل</label><input name="name" required></div>
<div><label>الاسم على التقرير (البراند)</label><input name="brand"></div></div>
<div class="row"><div><label>الإيميل</label><input name="email" type="email" required></div>
<div><label>كلمة السر</label><input name="password" required></div></div>
<div class="row"><div><label>الباقة</label><select name="plan"><option value="small">صغيرة (5)</option><option value="large">كبيرة (20)</option></select></div>
<div><label>حد التقارير شهريًا</label><input name="quota" type="number" value="5"></div></div>
<button>إضافة</button></form></div>"""
        return self._send(200, page("إدارة العملاء", body))

    def ext_file(self, rid):
        user = self._user()
        if not user:
            return self._redirect("/login")
        e = store.get_ext_request(int(rid or 0))
        if not e or e["client_id"] != user["client_id"] or e["status"] != "ready" or not e["file_path"]:
            return self._send(404, page("مش موجود", "<div class='card'>الملف مش جاهز.</div>", user))
        try:
            data = open(e["file_path"], "rb").read()
        except OSError:
            return self._send(404, "missing")
        ctype = "application/pdf" if e["file_name"].lower().endswith(".pdf") else "text/html; charset=utf-8"
        return self._send(200, data, ctype, {"Content-Disposition": f'inline; filename="{e["file_name"]}"'})

    def admin_ext_upload(self):
        import cgi
        ctype = self.headers.get("Content-Type", "")
        fs = cgi.FieldStorage(fp=self.rfile, headers=self.headers, environ={"REQUEST_METHOD": "POST",
                                                                           "CONTENT_TYPE": ctype})
        tok = fs.getvalue("token")
        if not ADMIN_TOKEN or tok != ADMIN_TOKEN:
            return self._send(403, "forbidden")
        rid = int(fs.getvalue("id") or 0)
        item = fs["file"] if "file" in fs else None
        if item is None or not getattr(item, "filename", ""):
            return self._redirect(f"/admin?token={quote(tok)}")
        os.makedirs(os.path.join(RUNS, "ext"), exist_ok=True)
        name = os.path.basename(item.filename)
        path = os.path.join(RUNS, "ext", f"{rid}-{name}")
        with open(path, "wb") as fh:
            fh.write(item.file.read())
        store.update_ext_request(rid, status="ready", file_name=name, file_path=path)
        return self._redirect(f"/admin?token={quote(tok)}")

    def log_message(self, *a):
        pass

def bootstrap():
    if not ADMIN_TOKEN:
        path = os.path.join(BASE, "data", "admin_token.txt")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path):
            tok = open(path).read().strip()
        else:
            tok = secrets.token_urlsafe(18)
            open(path, "w").write(tok)
        globals()["ADMIN_TOKEN"] = tok
    if not store.client_summary():
        store.create_client("عميل تجريبي", "نسخة تجريبية", "#0f766e", "small", 5,
                            "demo@example.com", "demo1234")
        print("[bootstrap] demo client: demo@example.com / demo1234")

if __name__ == "__main__":
    bootstrap()
    port = int(sys.argv[1] if len(sys.argv) > 1 else os.environ.get("PORT", 8000))
    print(f"PriceScope running on http://127.0.0.1:{port}  (admin: /admin?token={ADMIN_TOKEN})")
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
