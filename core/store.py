# -*- coding: utf-8 -*-
"""SQLite store: clients (tenants), users, reports, usage counters."""
import hashlib, json, os, secrets, sqlite3, time
from datetime import datetime, timezone

DB = os.environ.get("DB_PATH", os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "app.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS clients(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL, brand_name TEXT, brand_color TEXT DEFAULT '#0f766e',
  plan TEXT DEFAULT 'small', report_quota INTEGER DEFAULT 5, active INTEGER DEFAULT 1,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT, client_id INTEGER NOT NULL,
  email TEXT UNIQUE NOT NULL, pw_hash TEXT NOT NULL, role TEXT DEFAULT 'client',
  created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS sessions(
  token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS reports(
  id TEXT PRIMARY KEY, client_id INTEGER, user_id INTEGER,
  domain TEXT, keywords TEXT, scope TEXT, country TEXT,
  status TEXT DEFAULT 'queued', stage TEXT, pct INTEGER DEFAULT 0, error TEXT,
  searches INTEGER DEFAULT 0, pages INTEGER DEFAULT 0, offers INTEGER DEFAULT 0,
  result_json TEXT, html_path TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP, finished_at TEXT);
CREATE TABLE IF NOT EXISTS usage_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, client_id INTEGER, report_id TEXT,
  kind TEXT, qty INTEGER, ts TEXT DEFAULT CURRENT_TIMESTAMP);
"""

def conn():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    return c

def hash_pw(pw, salt=None):
    salt = salt or secrets.token_hex(8)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120_000).hex()
    return f"{salt}${h}"

def check_pw(pw, stored):
    try:
        salt, _ = stored.split("$", 1)
    except ValueError:
        return False
    return secrets.compare_digest(hash_pw(pw, salt), stored)

def create_client(name, brand_name, brand_color, plan, quota, email, password):
    with conn() as c:
        cur = c.execute("INSERT INTO clients(name,brand_name,brand_color,plan,report_quota) VALUES(?,?,?,?,?)",
                        (name, brand_name, brand_color, plan, quota))
        cid = cur.lastrowid
        c.execute("INSERT INTO users(client_id,email,pw_hash,role) VALUES(?,?,?,?)",
                  (cid, email.lower(), hash_pw(password), "client"))
        return cid

def get_user(email):
    with conn() as c:
        return c.execute("SELECT u.*, c.name AS client_name, c.brand_name, c.brand_color, c.report_quota, c.plan, c.active "
                         "FROM users u JOIN clients c ON c.id=u.client_id WHERE u.email=?", (email.lower(),)).fetchone()

def login(email, password):
    u = get_user(email)
    if not u or not u["active"] or not check_pw(password, u["pw_hash"]):
        return None
    tok = secrets.token_urlsafe(32)
    with conn() as c:
        c.execute("INSERT INTO sessions(token,user_id) VALUES(?,?)", (tok, u["id"]))
    return tok

def session_user(token):
    if not token:
        return None
    with conn() as c:
        return c.execute("SELECT u.*, cl.name AS client_name, cl.brand_name, cl.brand_color, cl.report_quota, cl.plan, cl.active "
                         "FROM sessions s JOIN users u ON u.id=s.user_id JOIN clients cl ON cl.id=u.client_id "
                         "WHERE s.token=?", (token,)).fetchone()

def month_start():
    now = datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).strftime("%Y-%m-%d %H:%M:%S")

def reports_this_month(client_id):
    with conn() as c:
        return c.execute("SELECT COUNT(*) FROM reports WHERE client_id=? AND created_at>=?",
                         (client_id, month_start())).fetchone()[0]

def searches_this_month(client_id):
    with conn() as c:
        return c.execute("SELECT COALESCE(SUM(qty),0) FROM usage_log WHERE client_id=? AND ts>=?",
                         (client_id, month_start())).fetchone()[0]

def create_report(client_id, user_id, domain, keywords, scope, country):
    rid = "r_" + secrets.token_hex(6)
    with conn() as c:
        c.execute("INSERT INTO reports(id,client_id,user_id,domain,keywords,scope,country) VALUES(?,?,?,?,?,?,?)",
                  (rid, client_id, user_id, domain, json.dumps(keywords, ensure_ascii=False), scope, country))
    return rid

def update_report(rid, **kw):
    if not kw:
        return
    sets = ", ".join(f"{k}=?" for k in kw)
    with conn() as c:
        c.execute(f"UPDATE reports SET {sets} WHERE id=?", list(kw.values()) + [rid])

def get_report(rid):
    with conn() as c:
        return c.execute("SELECT r.*, cl.name AS client_name, cl.brand_name, cl.brand_color "
                         "FROM reports r LEFT JOIN clients cl ON cl.id=r.client_id WHERE r.id=?",
                         (rid,)).fetchone()

def list_reports(client_id, limit=50):
    with conn() as c:
        return c.execute("SELECT * FROM reports WHERE client_id=? ORDER BY created_at DESC LIMIT ?",
                         (client_id, limit)).fetchall()

def log_usage(client_id, report_id, kind, qty):
    with conn() as c:
        c.execute("INSERT INTO usage_log(client_id,report_id,kind,qty) VALUES(?,?,?,?)",
                  (client_id, report_id, kind, qty))

def client_summary():
    with conn() as c:
        return c.execute("""
          SELECT cl.id, cl.name, cl.brand_name, cl.plan, cl.report_quota, cl.active, u.email,
                 (SELECT COUNT(*) FROM reports r WHERE r.client_id=cl.id AND r.created_at>=?) AS reports_month,
                 (SELECT COALESCE(SUM(qty),0) FROM usage_log g WHERE g.client_id=cl.id AND g.ts>=?) AS searches_month,
                 (SELECT COUNT(*) FROM reports r2 WHERE r2.client_id=cl.id) AS reports_total
          FROM clients cl LEFT JOIN users u ON u.client_id=cl.id AND u.role='client'
          ORDER BY cl.id""", (month_start(), month_start())).fetchall()

def all_reports(limit=100):
    with conn() as c:
        return c.execute("SELECT r.*, cl.name AS client_name FROM reports r LEFT JOIN clients cl ON cl.id=r.client_id "
                         "ORDER BY r.created_at DESC LIMIT ?", (limit,)).fetchall()

# ---------- extended (manual) reports ---------------------------------------
# The extended report is prepared by hand by the team and uploaded here; the
# tool itself never generates it. This table only tracks the request and file.
EXT_SCHEMA = """
CREATE TABLE IF NOT EXISTS extended_requests(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  client_id INTEGER NOT NULL, user_id INTEGER,
  domain TEXT, keywords TEXT, scope TEXT, country TEXT, note TEXT,
  status TEXT DEFAULT 'requested',   -- requested | working | ready
  price_note TEXT, file_name TEXT, file_path TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP);
"""

def _ext_init(c):
    c.executescript(EXT_SCHEMA)

def create_ext_request(client_id, user_id, domain, keywords, scope, country, note, price_note=""):
    with conn() as c:
        _ext_init(c)
        cur = c.execute("INSERT INTO extended_requests(client_id,user_id,domain,keywords,scope,country,note,price_note) "
                        "VALUES(?,?,?,?,?,?,?,?)",
                        (client_id, user_id, domain, json.dumps(keywords, ensure_ascii=False),
                         scope, country, note, price_note))
        return cur.lastrowid

def list_ext_requests(client_id=None, limit=100):
    with conn() as c:
        _ext_init(c)
        if client_id:
            return c.execute("SELECT * FROM extended_requests WHERE client_id=? ORDER BY id DESC LIMIT ?",
                             (client_id, limit)).fetchall()
        return c.execute("SELECT e.*, cl.name AS client_name FROM extended_requests e "
                         "LEFT JOIN clients cl ON cl.id=e.client_id ORDER BY e.id DESC LIMIT ?",
                         (limit,)).fetchall()

def get_ext_request(rid):
    with conn() as c:
        _ext_init(c)
        return c.execute("SELECT e.*, cl.name AS client_name FROM extended_requests e "
                         "LEFT JOIN clients cl ON cl.id=e.client_id WHERE e.id=?", (rid,)).fetchone()

def update_ext_request(rid, **kw):
    if not kw:
        return
    kw["updated_at"] = "CURRENT_TIMESTAMP"
    sets = ", ".join(f"{k}={v}" if k == "updated_at" else f"{k}=?" for k, v in kw.items())
    vals = [v for k, v in kw.items() if k != "updated_at"]
    with conn() as c:
        _ext_init(c)
        c.execute(f"UPDATE extended_requests SET {sets} WHERE id=?", vals + [rid])

def ext_new_count():
    with conn() as c:
        _ext_init(c)
        return c.execute("SELECT COUNT(*) FROM extended_requests WHERE status='requested'").fetchone()[0]
