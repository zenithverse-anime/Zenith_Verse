import os, re, json, sqlite3, secrets, time, hmac, hashlib, base64, io, random, gzip, smtplib, threading
from email.message import EmailMessage
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from urllib.parse import urlparse, urlencode

import requests
from flask import Flask, request, redirect, url_for, session, flash, render_template_string, abort, jsonify, g, Response
from markupsafe import Markup, escape
from werkzeug.security import generate_password_hash, check_password_hash

def hash_pw(pw):
    """scrypt with the 16384 cost (the recommended minimum): about half the work of the library default, so sign-up and login feel instant.
    Older hashes keep working because every hash stores its own settings."""
    return generate_password_hash(pw, method="scrypt:16384:8:1")
from werkzeug.utils import secure_filename

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "zenith_verse.db"
UPLOAD_DIR = ROOT / "static" / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
def _load_secret_key():
    """SECRET_KEY env var if set; otherwise a random key generated once and kept in instance/secret_key."""
    env = os.environ.get("SECRET_KEY")
    if env:
        return env
    f = ROOT / "instance" / "secret_key"
    f.parent.mkdir(exist_ok=True)
    if not f.exists():
        f.write_text(secrets.token_hex(32))
        try:
            os.chmod(f, 0o600)
        except OSError:
            pass
    return f.read_text().strip()

app.secret_key = _load_secret_key()
PRODUCTION = os.environ.get("PRODUCTION") == "1"
app.config["SESSION_COOKIE_SECURE"] = PRODUCTION
app.config["MAX_CONTENT_LENGTH"] = 3 * 1024 * 1024
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = timedelta(days=7)
SITE_TZ = timezone(timedelta(hours=float(os.environ.get("SITE_TZ_HOURS", "5.5"))))   # day boundaries for stats and the daily quote (default India)
app.config["UPLOAD_FOLDER"] = str(UPLOAD_DIR)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

ANILIST_URL = "https://graphql.anilist.co"
ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
USERNAME_RE = re.compile(r"[A-Za-z0-9_.-]{3,30}")

# Community watch links are only accepted (and shown) for licensed services. Add more domains here if needed.
LICENSED_HOSTS = {
    "crunchyroll.com", "netflix.com", "primevideo.com", "amazon.com", "amazon.in", "hotstar.com", "jiohotstar.com",
    "disneyplus.com", "sonyliv.com", "hidive.com", "hulu.com", "tubi.tv", "max.com", "viki.com", "zee5.com",
    "bilibili.tv", "tv.apple.com", "youtube.com", "youtu.be",
}

def is_licensed_url(url):
    p = urlparse(url or "")
    host = (p.hostname or "").lower()
    return p.scheme == "https" and any(host == d or host.endswith("." + d) for d in LICENSED_HOSTS)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 username TEXT UNIQUE NOT NULL,
 email TEXT UNIQUE NOT NULL,
 password_hash TEXT NOT NULL,
 is_verified INTEGER NOT NULL DEFAULT 0,
 bio TEXT DEFAULT '',
 avatar TEXT DEFAULT '',
 created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS reviews (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 user_id INTEGER NOT NULL,
 anime_id INTEGER NOT NULL,
 anime_title TEXT NOT NULL,
 rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 10),
 body TEXT NOT NULL,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(user_id) REFERENCES users(id),
 UNIQUE(user_id, anime_id)
);
CREATE TABLE IF NOT EXISTS comments (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 user_id INTEGER NOT NULL,
 anime_id INTEGER NOT NULL,
 body TEXT NOT NULL,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(user_id) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS watchlist (
 user_id INTEGER NOT NULL,
 anime_id INTEGER NOT NULL,
 anime_title TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'Plan to Watch',
 added_at TEXT DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(user_id, anime_id),
 FOREIGN KEY(user_id) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS watch_links (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 anime_id INTEGER NOT NULL,
 provider TEXT NOT NULL,
 url TEXT NOT NULL,
 language TEXT NOT NULL DEFAULT 'original',
 submitted_by INTEGER NOT NULL,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(submitted_by) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS captchas (
 token TEXT PRIMARY KEY,
 sig TEXT NOT NULL,
 expires REAL NOT NULL,
 used INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS auth_attempts (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 kind TEXT NOT NULL,
 key TEXT NOT NULL,
 created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attempts ON auth_attempts(kind, key, created);
CREATE TABLE IF NOT EXISTS feedback (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 kind TEXT NOT NULL,
 message TEXT NOT NULL,
 contact TEXT,
 username TEXT,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS news (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 title TEXT NOT NULL,
 body TEXT NOT NULL,
 link TEXT,
 image TEXT,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS security_log (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT DEFAULT CURRENT_TIMESTAMP, event TEXT NOT NULL, actor TEXT NOT NULL DEFAULT '', ip TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS site_settings (k TEXT PRIMARY KEY, v TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS featured (
 anime_id INTEGER PRIMARY KEY, title TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
 position INTEGER NOT NULL DEFAULT 0, published INTEGER NOT NULL DEFAULT 1, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS hidden_anime (anime_id INTEGER PRIMARY KEY, title TEXT NOT NULL DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS visits (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 day TEXT NOT NULL,
 ts REAL NOT NULL,
 path TEXT NOT NULL,
 title TEXT,
 vid TEXT NOT NULL,
 ref TEXT,
 device TEXT
);
CREATE INDEX IF NOT EXISTS idx_visits_day ON visits(day);
CREATE INDEX IF NOT EXISTS idx_visits_ts ON visits(ts);
CREATE INDEX IF NOT EXISTS idx_reviews_anime ON reviews(anime_id);
CREATE INDEX IF NOT EXISTS idx_comments_anime ON comments(anime_id);
CREATE INDEX IF NOT EXISTS idx_links_anime ON watch_links(anime_id);
CREATE INDEX IF NOT EXISTS idx_watchlist_user ON watchlist(user_id);
"""

class Conn:
    """sqlite3 connection that is ALWAYS closed after use, retries when the file is briefly busy, and rolls back on errors."""
    def __init__(self, raw):
        self._c = raw
    def execute(self, sql, params=()):
        for attempt in range(4):
            try:
                return self._c.execute(sql, params)
            except sqlite3.OperationalError as e:
                msg = str(e).lower()
                if attempt < 3 and ("locked" in msg or "busy" in msg or "disk i/o" in msg):
                    time.sleep(0.2 * (attempt + 1)); continue
                raise
    def executescript(self, script):
        return self._c.executescript(script)
    def __enter__(self):
        return self
    def __exit__(self, et, ev, tb):
        try:
            if et is None:
                self._c.commit()
            else:
                self._c.rollback()
        finally:
            self._c.close()
        return False

_journal_ok = False

def _fix_journal(raw):
    """Older builds switched the file to WAL mode, which fails with 'disk I/O error' on PythonAnywhere. Switch back (until it works)."""
    global _journal_ok
    try:
        if (raw.execute("PRAGMA journal_mode").fetchone()[0] or "").lower() == "wal":
            raw.execute("PRAGMA journal_mode=DELETE")
        _journal_ok = (raw.execute("PRAGMA journal_mode").fetchone()[0] or "").lower() != "wal"
    except sqlite3.Error:
        pass

def db():
    raw = sqlite3.connect(DB_PATH, timeout=15)
    raw.row_factory = sqlite3.Row
    if not _journal_ok:
        _fix_journal(raw)
    raw.execute("PRAGMA foreign_keys = ON")
    return Conn(raw)

def safe_db(fn, default=None):
    """Run a read that is not essential for the page. If the database hiccups, the page still opens."""
    try:
        with db() as conn:
            return fn(conn)
    except Exception:
        app.logger.exception("database read failed (page continues without it)")
        return default

_set_cache = {"t": 0, "v": {}}

def get_settings():
    """Owner-editable site settings (announcement, hidden genres ...). Cached for 30 seconds."""
    if time.time() - _set_cache["t"] > 30:
        rows = safe_db(lambda c: c.execute("SELECT k,v FROM site_settings").fetchall(), None)
        if rows is not None:
            _set_cache["v"] = {r["k"]: r["v"] for r in rows}
        _set_cache["t"] = time.time()
    return _set_cache["v"]

def set_setting(k, v):
    with db() as c:
        c.execute("INSERT INTO site_settings(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, str(v)))
    _set_cache["t"] = 0

_hid_cache = {"t": 0, "v": frozenset()}

def hidden_ids():
    if time.time() - _hid_cache["t"] > 30:
        rows = safe_db(lambda c: c.execute("SELECT anime_id FROM hidden_anime").fetchall(), None)
        if rows is not None:
            _hid_cache["v"] = frozenset(r["anime_id"] for r in rows)
        _hid_cache["t"] = time.time()
    return _hid_cache["v"]

def unhidden(items):
    h = hidden_ids()
    return [m for m in items if m and m.get("id") not in h] if h else items

def sec_log(event, actor="", detail=""):
    """One line in the security log: what happened and who did it. Never passwords, tokens or full personal data.
    The visitor's address is kept only as a short one-way hash, and entries older than 90 days are removed."""
    try:
        try:
            ip = hmac.new(app.secret_key.encode(), client_ip().encode(), hashlib.sha256).hexdigest()[:10]
        except RuntimeError:
            ip = ""
        with db() as c:
            c.execute("INSERT INTO security_log(event,actor,ip,detail) VALUES(?,?,?,?)", (str(event)[:40], str(actor)[:40], ip, str(detail)[:200]))
            if secrets.randbelow(50) == 0:
                c.execute("DELETE FROM security_log WHERE ts < datetime('now','-90 days')")
        app.logger.info("security event=%s actor=%s", event, actor)
    except Exception:
        app.logger.exception("security log failed (ignored)")

def delete_user_data(c, uid):
    """Removes an account and everything that belongs to it (list, reviews, comments, codes ...), then the profile picture file."""
    row = c.execute("SELECT avatar FROM users WHERE id=?", (uid,)).fetchone()
    for t in [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]:
        if t.startswith("sqlite_"):
            continue
        try:
            for fk in c.execute('PRAGMA foreign_key_list("%s")' % t.replace('"', "")).fetchall():
                if fk["table"] == "users":
                    c.execute('DELETE FROM "%s" WHERE "%s"=?' % (t.replace('"', ""), fk["from"].replace('"', "")), (uid,))
        except sqlite3.Error:
            continue
    for t, col in (("watchlist", "user_id"), ("reviews", "user_id"), ("comments", "user_id"), ("watch_links", "submitted_by"), ("email_codes", "user_id")):
        try:
            c.execute("DELETE FROM %s WHERE %s=?" % (t, col), (uid,))
        except sqlite3.Error:
            pass
    c.execute("DELETE FROM users WHERE id=?", (uid,))
    av = (row["avatar"] if row else "") or ""
    if re.fullmatch(r"[\w.\-]{1,100}", av):
        try:
            (UPLOAD_DIR / av).unlink()
        except OSError:
            pass

def init_db():
    with db() as conn:
        conn.executescript(SCHEMA)
        # Upgrade databases created by older builds (watch links had no language column).
        cols = [r["name"] for r in conn.execute("PRAGMA table_info(watch_links)")]
        if "language" not in cols:
            conn.execute("ALTER TABLE watch_links ADD COLUMN language TEXT NOT NULL DEFAULT 'original'")
        ucols = [r["name"] for r in conn.execute("PRAGMA table_info(users)")]
        for col, ddl in (("google_sub", "TEXT"), ("email_verified", "INTEGER NOT NULL DEFAULT 0"),
                         ("picture_url", "TEXT DEFAULT ''"), ("display_name", "TEXT DEFAULT ''"),
                         ("instagram", "TEXT DEFAULT ''"), ("youtube", "TEXT DEFAULT ''"), ("location", "TEXT DEFAULT ''"),
                         ("banned", "INTEGER NOT NULL DEFAULT 0")):
            if col not in ucols:
                conn.execute("ALTER TABLE users ADD COLUMN %s %s" % (col, ddl))
        conn.execute("CREATE TABLE IF NOT EXISTS email_codes (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
                     "purpose TEXT NOT NULL, code_hash TEXT NOT NULL, expires REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, "
                     "new_email TEXT DEFAULT '')")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_users_google ON users(google_sub)")
        ncols = [r["name"] for r in conn.execute("PRAGMA table_info(news)")]
        for col, ddl in (("published", "INTEGER NOT NULL DEFAULT 1"), ("category", "TEXT NOT NULL DEFAULT ''")):
            if col not in ncols:
                conn.execute("ALTER TABLE news ADD COLUMN %s %s" % (col, ddl))

def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in first.")
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapped


# ---- Security: human check, CSRF, rate limits, headers -----------------------
# Human verification: a distorted-letters image made with Pillow (answer is never stored, only an HMAC of it).
# Optional upgrade: set TURNSTILE_SITE_KEY + TURNSTILE_SECRET (free Cloudflare Turnstile) and it is used instead.
TURNSTILE_SITE = os.environ.get("TURNSTILE_SITE_KEY", "").strip()
TURNSTILE_SECRET = os.environ.get("TURNSTILE_SECRET", "").strip()
CAPTCHA_TTL = 600
CAPTCHA_CHARS = "ABCDEFGHJKMNPQRTUVWXY346789"      # no look-alikes (0/O, 1/I/L, 5/S, 2/Z)
_rnd = random.SystemRandom()
COMMON_PASSWORDS = {
    "password", "password1", "password123", "12345678", "123456789", "1234567890", "qwertyui", "qwerty123",
    "iloveyou", "11111111", "00000000", "abc12345", "abcd1234", "letmein1", "welcome1", "admin123", "anime123",
    "naruto123", "zenithverse", "animelover", "sasuke123", "onepiece1", "dragonball",
}

OWNER_USERNAME = os.environ.get("OWNER_USERNAME", "zenithverse").strip().lower()
_LOOK = str.maketrans({"0": "o", "1": "i", "l": "i", "3": "e", "4": "a", "5": "s", "7": "t", "$": "s", "@": "a", "!": "i"})
# Brand names: nobody else may use them, nor names that CONTAIN them (zenithverse_official, Zenith.Verse, zen1thverse ...)
RESERVED_BRANDS = ("zenithverse", "zenithvers", "jiaxun")
# Role words: blocked only when the whole name is that word (admin, admin1, admin_ ...)
RESERVED_ROLES = ("admin", "administrator", "owner", "support", "staff", "moderator", "mod", "official", "system",
                  "root", "help", "team", "zenith", "security", "webmaster", "ceo", "founder")

def _name_key(username):
    k = re.sub(r"[^a-z0-9$@!]", "", username.lower().translate(str.maketrans("", "", "._- ")))
    k = k.translate(_LOOK)
    return re.sub(r"(.)\1+", r"\1", k)          # zzenith -> zenith

def name_reserved(username):
    """True for the owner name, staff-sounding names and look-alikes of them."""
    k = _name_key(username)
    if any(_name_key(b) in k for b in RESERVED_BRANDS):
        return True
    raw = re.sub(r"[^a-z0-9]", "", username.lower()).rstrip("0123456789")     # admin123 -> admin
    base = re.sub(r"(.)\1+", r"\1", raw.translate(_LOOK))
    return any(base == _name_key(r) or k == _name_key(r) for r in RESERVED_ROLES) or k == _name_key(OWNER_USERNAME)

def _https(url):
    url = (url or "").strip()
    return url if url.startswith("https://") and len(url) < 300 else ""

@app.template_global()
def socials():
    """The owner's social pages. Change them with INSTAGRAM_URL / YOUTUBE_URL / FACEBOOK_URL (Facebook stays hidden until set)."""
    out = [("Instagram", _https(os.environ.get("INSTAGRAM_URL", "https://www.instagram.com/jiaxunquotes"))),
           ("YouTube", _https(os.environ.get("YOUTUBE_URL", "https://www.youtube.com/@JiaxunQuotes7"))),
           ("Facebook", _https(os.environ.get("FACEBOOK_URL", "")))]
    return [(n, u) for n, u in out if u]

@app.template_global()
def apk_url():
    """Where the Android app can be downloaded (GitHub Releases of the project; override with APK_URL)."""
    return _https(os.environ.get("APK_URL", "https://github.com/zenithverse-anime/Zenith_Verse/releases/latest"))

_IG_HANDLE = re.compile(r"[A-Za-z0-9._]{1,30}")
_YT_HANDLE = re.compile(r"[A-Za-z0-9._-]{3,30}")
_YT_PATH = re.compile(r"/(@[A-Za-z0-9._-]{3,30}|channel/UC[A-Za-z0-9_-]{20,30}|c/[A-Za-z0-9._-]{1,50}|user/[A-Za-z0-9._-]{1,50})")

def clean_social(kind, v):
    """Turns a handle (@name) or a link into one safe https address. Returns '' for empty and None when it is not valid."""
    v = str(v or "").strip()
    if not v:
        return ""
    if len(v) > 200 or re.search(r"[\s<>\"'`]", v):
        return None
    looks_like_link = bool(re.match(r"https?://", v, re.I)) or "/" in v or bool(re.match(r"(www\.|m\.)?(instagram|youtube)\.com", v, re.I))
    if not looks_like_link:                                   # a plain handle: @name or name
        h = v.lstrip("@")
        if kind == "instagram":
            return "https://www.instagram.com/%s/" % h.lower() if _IG_HANDLE.fullmatch(h) and not h.endswith(".") else None
        return "https://www.youtube.com/@%s" % h if _YT_HANDLE.fullmatch(h) else None
    if not re.match(r"https?://", v, re.I):
        v = "https://" + v
    from urllib.parse import urlparse
    u = urlparse(v)
    host = (u.hostname or "").lower()
    if u.username or u.password or u.port:
        return None
    path = u.path.rstrip("/")
    if kind == "instagram":
        if host not in ("instagram.com", "www.instagram.com", "m.instagram.com"):
            return None
        h = path.lstrip("/")
        return "https://www.instagram.com/%s/" % h.lower() if _IG_HANDLE.fullmatch(h) and not h.endswith(".") else None
    if host not in ("youtube.com", "www.youtube.com", "m.youtube.com"):
        return None
    return "https://www.youtube.com" + path if _YT_PATH.fullmatch(path) else None

def is_owner_row(u):
    """True only for the platform owner's own account (decided on the server, from the database row)."""
    return bool(u) and (u["username"] or "").lower() == OWNER_USERNAME

OWNER_ONLY_FIELDS = ("displayName", "location", "instagram", "youtube")

def clean_text(v, n):
    return re.sub(r"[\x00-\x1f\x7f<>]", "", str(v or "")).strip()[:n]

def apply_profile(user, d):
    """Validates and saves profile fields. d is a dict of the fields the person sent. Returns (error, new_username)."""
    uid = user["id"]
    sets, vals = [], []
    owner = is_owner_row(user)
    if not owner:
        # Display name, location and social links are owner-only. Other people may only keep them empty.
        if any(str(d.get(k) or "").strip() for k in OWNER_ONLY_FIELDS):
            return "These profile options are only available to the site owner.", None
        d = {k: v for k, v in d.items() if k not in OWNER_ONLY_FIELDS}
    if "username" in d:
        un = str(d["username"] or "").strip()
        if un and un != user["username"]:
            if not USERNAME_RE.fullmatch(un):
                return "Username must be 3–30 characters: letters, numbers, dot, dash or underscore.", None
            if un.lower() != user["username"].lower() and name_reserved(un):
                return "That username is reserved. Please choose another one.", None
            if un.lower() == OWNER_USERNAME and user["username"].lower() != OWNER_USERNAME:
                return "That username is reserved. Please choose another one.", None
            if safe_db(lambda c: c.execute("SELECT 1 FROM users WHERE lower(username)=lower(?) AND id!=?", (un, uid)).fetchone(), None):
                return "That username is already taken.", None
            if rate_count("rename", str(uid), 86400) >= 3:
                return "You changed your username too often today. Try again tomorrow.", None
            rate_hit("rename", str(uid))
            sets.append("username=?"); vals.append(un)
    if "displayName" in d:
        sets.append("display_name=?"); vals.append(clean_text(d["displayName"], 40))
    if "bio" in d:
        sets.append("bio=?"); vals.append(clean_text(d["bio"], 300))
    if "location" in d:
        sets.append("location=?"); vals.append(clean_text(d["location"], 60))
    for kind, label in (("instagram", "Instagram"), ("youtube", "YouTube")):
        if kind in d:
            u = clean_social(kind, d[kind])
            if u is None:
                return "That %s link is not valid. Use @yourname or your profile link." % label, None
            sets.append(kind + "=?"); vals.append(u)
    if sets:
        try:
            with db() as c:
                c.execute("UPDATE users SET %s WHERE id=?" % ",".join(sets), vals + [uid])
        except sqlite3.IntegrityError:
            return "That username is already taken.", None
    return None, None

_stats_cache = {"t": 0, "v": None}

@app.template_global()
def site_stats():
    """Real numbers from the site's own database, refreshed every 5 minutes."""
    if _stats_cache["v"] is None or time.time() - _stats_cache["t"] > 300:
        def q(c):
            n = lambda t: c.execute("SELECT count(*) FROM %s" % t).fetchone()[0]
            return [("Members", n("users")), ("Reviews", n("reviews")), ("Comments", n("comments")),
                    ("Saved to lists", n("watchlist")), ("Genres", len(GENRES))]
        _stats_cache["v"] = safe_db(q, _stats_cache["v"] or [("Genres", len(GENRES))])
        _stats_cache["t"] = time.time()
    return _stats_cache["v"]

@app.template_global()
def fdate(d):
    try:
        if not d or not d.get("year"):
            return "—"
        names = ["", "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
        return " ".join(x for x in (names[d["month"]] if d.get("month") else "", ("%d," % d["day"]) if d.get("day") else "", str(d["year"])) if x).replace(", ,", ",")
    except Exception:
        return "—"

@app.template_global()
def ico(name):
    return _ico(name)

@app.template_global()
def social_icon(name):
    return _ico({"Instagram": "camera", "YouTube": "video", "Facebook": "chat"}.get(name, "chat"), "sic")

@app.template_global()
def owner_badge(username):
    if username and username.lower() == OWNER_USERNAME:
        return Markup(' <span class="ownerbadge" title="Site owner">&#10004; Owner</span>')
    return ""

def client_ip():
    """Visitor address. Behind a host's proxy the real address is the LAST X-Forwarded-For entry (the one the proxy added)."""
    if PRODUCTION:
        xff = request.headers.get("X-Forwarded-For", "")
        if xff:
            return xff.split(",")[-1].strip()[:64]
        if request.headers.get("X-Real-IP"):
            return request.headers["X-Real-IP"].strip()[:64]
    return (request.remote_addr or "0.0.0.0")[:64]

def rate_count(kind, key, window):
    try:
        with db() as conn:
            return conn.execute("SELECT COUNT(*) FROM auth_attempts WHERE kind=? AND key=? AND created>?",
                                (kind, key, time.time() - window)).fetchone()[0]
    except Exception:
        app.logger.exception("rate_count failed (allowing the request)")
        return 0                                        # protection must never take the site down

def rate_hit(kind, key):
    try:
        with db() as conn:
            conn.execute("INSERT INTO auth_attempts(kind,key,created) VALUES(?,?,?)", (kind, key, time.time()))
            if _rnd.random() < 0.02:
                conn.execute("DELETE FROM auth_attempts WHERE created<?", (time.time() - 86400,))
    except Exception:
        app.logger.exception("rate_hit failed (ignored)")

def _sig(token, answer):
    return hmac.new(app.secret_key.encode(), ("%s:%s" % (token, answer.strip().upper())).encode(), hashlib.sha256).hexdigest()[:32]

def _captcha_image(text):
    from PIL import Image, ImageDraw, ImageFont
    W, H = 230, 76
    img = Image.new("RGB", (W, H), (233, 230, 245))
    d = ImageDraw.Draw(img)
    for _ in range(420):
        g = _rnd.randrange(130, 210)
        d.point((_rnd.randrange(W), _rnd.randrange(H)), fill=(g, g, min(255, g + 20)))
    font = None
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "DejaVuSans-Bold.ttf", "arialbd.ttf"):
        try:
            font = ImageFont.truetype(path, 44); break
        except Exception:
            pass
    if font is None:
        try:
            font = ImageFont.load_default(size=44)
        except TypeError:
            font = ImageFont.load_default()
    x = 14
    for ch in text:
        layer = Image.new("RGBA", (58, 66), (0, 0, 0, 0))
        ImageDraw.Draw(layer).text((8, 4), ch, font=font, fill=(_rnd.randrange(20, 90), _rnd.randrange(10, 60), _rnd.randrange(90, 170), 255))
        layer = layer.rotate(_rnd.randint(-24, 24), resample=Image.BICUBIC, expand=False)
        img.paste(layer, (x, _rnd.randint(0, 10)), layer)
        x += 40
    for _ in range(4):
        d.line([(_rnd.randrange(0, 40), _rnd.randrange(H)), (_rnd.randrange(W - 40, W), _rnd.randrange(H))],
               fill=(_rnd.randrange(60, 150), _rnd.randrange(60, 150), _rnd.randrange(120, 200)), width=2)
    buf = io.BytesIO(); img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

def make_captcha():
    """Returns (token, html). The token carries its own expiry and a signature of the answer, so no database is needed."""
    try:
        text = "".join(_rnd.choice(CAPTCHA_CHARS) for _ in range(5))
        shown = '<img src="%s" width="230" height="76" alt="Verification image: type the characters you see">' % _captcha_image(text)
        answer = text
    except Exception:                                   # Pillow missing: simple sum instead
        a, b = _rnd.randint(2, 9), _rnd.randint(2, 9)
        shown = '<span class="capq">%d + %d = ?</span>' % (a, b)
        answer = str(a + b)
    base = "%d.%s" % (int(time.time()) + CAPTCHA_TTL, secrets.token_urlsafe(9))
    return "%s.%s" % (base, _sig(base, answer)), shown

@app.template_global()
def captcha_widget():
    session["form_t"] = time.time()
    hp = '<div class="hp" aria-hidden="true"><label>Leave this empty<input name="website" tabindex="-1" autocomplete="off"></label></div>'
    if TURNSTILE_SITE:
        return Markup('<div class="captcha"><div class="cf-turnstile" data-sitekey="%s" data-theme="dark"></div>'
                      '<script src="https://challenges.cloudflare.com/turnstile/v0/api.js" async defer></script>%s</div>' % (escape(TURNSTILE_SITE), hp))
    token, shown = make_captcha()
    return Markup('<div class="captcha"><label>Human check</label><div class="capbox"><div class="capimg">%s</div>'
                  '<button type="button" class="secondary capnew" aria-label="Show a new image" title="New image">&#8635;</button></div>'
                  '<input name="captcha_answer" autocomplete="off" autocapitalize="characters" spellcheck="false" maxlength="8" placeholder="Type the characters you see" required>'
                  '<input type="hidden" name="captcha_token" value="%s">%s</div>' % (shown, escape(token), hp))

@app.template_global()
def honeypot():
    return Markup('<div class="hp" aria-hidden="true"><label>Leave this empty<input name="website" tabindex="-1" autocomplete="off"></label></div>')

def verify_human(form):
    if TURNSTILE_SECRET:
        try:
            r = requests.post("https://challenges.cloudflare.com/turnstile/v0/siteverify", timeout=8,
                              data={"secret": TURNSTILE_SECRET, "response": form.get("cf-turnstile-response", ""), "remoteip": client_ip()})
            return bool(r.json().get("success"))
        except Exception:
            return False                                 # fail closed
    token, ans = form.get("captcha_token", ""), (form.get("captcha_answer", "") or "").strip()
    if not token or not ans or len(ans) > 12 or len(token) > 120:
        return False
    try:
        base, sig = token.rsplit(".", 1)
        if time.time() > int(base.split(".", 1)[0]) or not hmac.compare_digest(sig, _sig(base, ans)):
            return False
    except (ValueError, IndexError):
        return False
    try:                                                 # every image works once (best effort: if the DB is busy we still accept)
        with db() as conn:
            conn.execute("DELETE FROM captchas WHERE expires<?", (time.time(),))
            conn.execute("INSERT INTO captchas(token,sig,expires,used) VALUES(?,?,?,1)", (base, sig, time.time() + CAPTCHA_TTL))
    except sqlite3.IntegrityError:
        return False                                     # already used
    except Exception:
        app.logger.exception("captcha replay table unavailable (ignored)")
    return True

def bot_trap(form, timed=False):
    if form.get("website"):
        return True
    if timed and time.time() - session.get("form_t", 0) < 2:
        return True                                      # submitted faster than a person can type
    return False

def password_problem(pw, username):
    low = pw.lower()
    if len(pw) < 8:
        return "Password must be at least 8 characters."
    if len(pw) > 128:
        return "Password is too long (128 characters max)."
    if username and username.lower() in low:
        return "Password must not contain your username."
    if low in COMMON_PASSWORDS or pw.isdigit() or len(set(pw)) < 4:
        return "That password is too easy to guess. Mix letters and numbers."
    return None

def csrf_token():
    t = session.get("_csrf")
    if not t:
        t = session["_csrf"] = secrets.token_urlsafe(24)
    return t

@app.url_value_preprocessor
def reject_absurd_ids(endpoint, values):
    """/anime/99999999999999999999 would overflow SQLite; ids beyond 32 bits cannot exist."""
    for k in ("anime_id",):
        if values and isinstance(values.get(k), int) and not 0 < values[k] < 2**31:
            abort(404)

_PROBE_BITS = ("/.env", "/.git", "wp-login", "wp-admin", "wp-content", "xmlrpc", "phpmyadmin", ".php", "cgi-bin", "/.aws", "/.ssh",
               "/etc/passwd", "../", "%2e%2e", "/actuator", "/vendor/", "/config.json", "/.ds_store", "/backup", ".sql", ".bak")
_BAD_UA = ("sqlmap", "nikto", "nmap", "masscan", "acunetix", "havij", "dirbuster", "wpscan", "nessus", "zgrab", "gobuster", "ffuf")

@app.before_request
def probe_guard():
    """Hacking tools hunt for well-known weak spots. Recognise them, answer 404, and shut them out after a few tries."""
    path = request.path.lower() + ("?" + request.query_string.decode("latin-1").lower() if request.query_string else "")
    ua = request.headers.get("User-Agent", "").lower()
    ip = client_ip()
    if any(b in ua for b in _BAD_UA):
        abort(403)
    if any(b in path for b in _PROBE_BITS):
        rate_hit("probe", ip)
        abort(404)
    if rate_count("probe", ip, 900) >= 5:
        abort(429)

@app.before_request
def guard_requests():
    if request.method == "POST":
        ip = client_ip()
        if rate_count("post", ip, 60) >= 120:
            abort(429)
        rate_hit("post", ip)
        if request.path.startswith("/api/v1/"):
            return None                                  # token-authenticated app API: no cookies, so no CSRF risk
        sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
        if not sent or not hmac.compare_digest(sent, session.get("_csrf", "")):
            return page("Session expired", "<h1>Please try again</h1><p class='muted'>Your page was open too long or cookies are blocked. Go back, reload the page and send the form again.</p><p><a class='btn' href='{{ url_for(\"home\") }}'>Home</a></p>"), 400

@app.after_request
def security_headers(resp):
    h = resp.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()")
    h.setdefault("Cross-Origin-Opener-Policy", "same-origin-allow-popups")
    h.setdefault("Content-Security-Policy", "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'")
    if PRODUCTION:
        h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        h["Content-Security-Policy"] = h["Content-Security-Policy"] + "; upgrade-insecure-requests"
    if resp.mimetype == "text/html":
        h.setdefault("Cache-Control", "private, max-age=0, must-revalidate")
    if (not resp.direct_passthrough and resp.status_code == 200 and "Content-Encoding" not in h
            and "gzip" in request.headers.get("Accept-Encoding", "")
            and resp.mimetype.startswith(("text/", "application/json", "application/xml", "application/manifest", "image/svg"))):
        body = resp.get_data()
        if len(body) > 700:
            resp.set_data(gzip.compress(body, 5)); h["Content-Encoding"] = "gzip"; h.add("Vary", "Accept-Encoding")
    return resp

@app.route("/captcha/new")
def captcha_new():
    ip = client_ip()
    if rate_count("captcha", ip, 600) >= 40:
        return jsonify({"error": "slow down"}), 429
    rate_hit("captcha", ip)
    token, shown = make_captcha()
    return jsonify({"token": token, "html": shown})

# ---- Content filter -------------------------------------------------------
# Adult content is hidden everywhere (lists, search, suggestions, detail pages).
# Edit BLOCKED_GENRES / BLOCKED_TAGS if you want a different rule.
BLOCKED_GENRES = ["Hentai", "Ecchi"]
BLOCKED_TAGS = ["Nudity"]

_ICON_PATHS = {
    "flame": '<path d="M12 3c1 3.5 5 5.5 5 10a5 5 0 0 1-10 0c0-2 1-3 2-4 .3 1.2 1 2 2 2 0-3-1-5 1-8z"/>',
    "star": '<path d="M12 3.5l2.7 5.6 6.1.8-4.5 4.2 1.1 6-5.4-3-5.4 3 1.1-6L3.2 9.9l6.1-.8z"/>',
    "trophy": '<path d="M8 4h8v5a4 4 0 0 1-8 0zM8 6H4.5c0 3 1.5 4.5 3.5 4.7M16 6h3.5c0 3-1.500 4.500-3.500 4.700M12 13v4M8.5 20h7M10 17h4"/>',
    "signal": '<circle cx="12" cy="12" r="2"/><path d="M7.8 7.8a6 6 0 0 0 0 8.4M16.2 7.8a6 6 0 0 1 0 8.4M4.900 4.900a10 10 0 0 0 0 14.200M19.100 4.900a10 10 0 0 1 0 14.200"/>',
    "calendar": '<rect x="3.500" y="5" width="17" height="15.500" rx="3"/><path d="M3.500 10h17M8 3v4M16 3v4"/>',
    "camera": '<path d="M4 8.500A2.500 2.500 0 0 1 6.500 6H8l1.200-2h5.600L16 6h1.500A2.500 2.500 0 0 1 20 8.500v8a2.500 2.500 0 0 1-2.500 2.500h-11A2.500 2.500 0 0 1 4 16.500z"/><circle cx="12" cy="12.500" r="3.500"/>',
    "video": '<rect x="3" y="5.500" width="18" height="13" rx="4"/><path d="M10.500 9.500v5l4.500-2.500z" fill="currentColor"/>',
    "chat": '<path d="M5 5h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-7l-5 4v-4H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2z"/>',
    "dice": '<rect x="4" y="4" width="16" height="16" rx="4"/><circle cx="9" cy="9" r="1" fill="currentColor"/><circle cx="15" cy="15" r="1" fill="currentColor"/><circle cx="15" cy="9" r="1" fill="currentColor"/><circle cx="9" cy="15" r="1" fill="currentColor"/>',
    "palette": '<path d="M12 3a9 9 0 1 0 0 18c1.500 0 2-1 1.500-2-.600-1.200.100-2.500 1.500-2.500H17a4 4 0 0 0 4-4C21 6.500 17 3 12 3z"/><circle cx="7.500" cy="11" r="1" fill="currentColor"/><circle cx="10" cy="7.500" r="1" fill="currentColor"/><circle cx="14.500" cy="7.500" r="1" fill="currentColor"/>',
    "home": '<path d="M4 11l8-7 8 7v8.500a1.500 1.500 0 0 1-1.500 1.500H15v-6H9v6H5.500A1.500 1.500 0 0 1 4 19.500z"/>',
    "film": '<rect x="3.500" y="4" width="17" height="16" rx="3"/><path d="M8 4v16M16 4v16M3.500 9h4.500M3.500 15h4.500M16 9h4.500M16 15h4.500"/>',
    "users": '<circle cx="9" cy="8.500" r="3.500"/><path d="M2.500 20c0-3.500 3-6 6.500-6s6.500 2.500 6.500 6M16 5.300a3.300 3.300 0 0 1 0 6.400M18 14.200c2 .700 3.500 2.700 3.500 5.800"/>',
    "menu": '<path d="M4 7h16M4 12h16M4 17h16"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.500M12 7.500v.1"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "playfill": '<path d="M7 4.500v15l12.500-7.500z" fill="currentColor"/>',
    "search": '<circle cx="10.500" cy="10.500" r="6.500"/><path d="M20 20l-4.800-4.800"/>',
    "shield": '<path d="M12 3l7.500 3v5.500c0 4.500-3 8-7.500 9.500-4.500-1.500-7.500-5-7.500-9.500V6z"/><path d="M8.500 12l2.500 2.500 4.500-5"/>',
}
def _ico(name, cls="ic"):
    return Markup('<svg class="%s" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">%s</svg>' % (cls, _ICON_PATHS[name]))

CATEGORIES = {
    "trending": {"label": "Trending", "icon": _ico("flame"), "sort": "TRENDING_DESC", "status": None},
    "popular":  {"label": "Popular",  "icon": _ico("star"), "sort": "POPULARITY_DESC", "status": None},
    "top":      {"label": "Top Rated", "icon": _ico("trophy"), "sort": "SCORE_DESC", "status": None},
    "airing":   {"label": "Airing Now", "icon": _ico("signal"), "sort": "POPULARITY_DESC", "status": "RELEASING"},
    "upcoming": {"label": "Upcoming", "icon": _ico("calendar"), "sort": "POPULARITY_DESC", "status": "NOT_YET_RELEASED"},
}
# "Isekai" is a tag on the data source, not a genre; it is searched as a tag but shown like any other genre.
MORE_GENRES = ["Shounen", "Seinen", "Shoujo", "Josei", "School", "Military", "Historical", "Martial Arts", "Super Power", "Vampire",
               "Samurai", "Space", "Parody", "Cyberpunk", "Time Manipulation", "Survival", "Reincarnation", "Magic", "Demons",
               "Iyashikei", "Post-Apocalyptic", "Detective", "Ninja", "Video Games", "Gods"]
TAG_GENRES = {"Isekai": "Isekai", **{g: g for g in MORE_GENRES}}
FORMATS = {"TV": "TV series", "MOVIE": "Movie", "OVA": "OVA", "ONA": "ONA (web)", "SPECIAL": "Special"}
STATUSES = {"RELEASING": "Airing now", "FINISHED": "Finished", "NOT_YET_RELEASED": "Upcoming"}
SORTS = {"POPULARITY_DESC": "Most popular", "TRENDING_DESC": "Trending", "SCORE_DESC": "Highest rated",
         "START_DATE_DESC": "Newest", "FAVOURITES_DESC": "Most loved"}
GENRES = ["Action", "Adventure", "Comedy", "Drama", "Fantasy", "Horror", "Isekai", "Mahou Shoujo", "Mecha",
          "Music", "Mystery", "Psychological", "Romance", "Sci-Fi", "Slice of Life", "Sports",
          "Supernatural", "Thriller"]
ALL_GENRES = GENRES + MORE_GENRES
PER_PAGE = 30

def active_genres(base=None):
    """The genres people can pick. The owner can switch genres off in the dashboard."""
    off = {x for x in (get_settings().get("genres_off") or "").split("|") if x}
    return [g for g in (base or ALL_GENRES) if g not in off]
# Each genre gets its own colour pair; the site re-themes itself when a genre is opened.
GENRE_COLORS = {
    "Action": ("#ef4444", "#f97316"), "Adventure": ("#10b981", "#84cc16"), "Comedy": ("#f59e0b", "#fbbf24"),
    "Drama": ("#ec4899", "#a855f7"), "Fantasy": ("#8b5cf6", "#d946ef"), "Horror": ("#dc2626", "#7f1d1d"),
    "Isekai": ("#0ea5e9", "#a855f7"),
    "Mahou Shoujo": ("#f472b6", "#c084fc"), "Mecha": ("#3b82f6", "#06b6d4"), "Music": ("#06b6d4", "#8b5cf6"),
    "Mystery": ("#64748b", "#6366f1"), "Psychological": ("#a21caf", "#4f46e5"), "Romance": ("#fb7185", "#f43f5e"),
    "Sci-Fi": ("#22d3ee", "#3b82f6"), "Slice of Life": ("#34d399", "#facc15"), "Sports": ("#f97316", "#eab308"),
    "Supernatural": ("#7c3aed", "#14b8a6"), "Thriller": ("#e11d48", "#475569"),
}
DEFAULT_COLORS = ("#8b5cf6", "#22d3ee")

def _mix(hex_a, hex_b, t):
    a = [int(hex_a[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(hex_b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(a[i] * (1 - t) + b[i] * t) for i in range(3))

def theme_css(genre):
    """Inline CSS variables that recolour the whole site for one genre."""
    if genre not in GENRE_COLORS:
        return ""
    c1, c2 = GENRE_COLORS[genre]
    return ("--on:#fff;--red:%s;--grad:linear-gradient(120deg,%s,%s);--link:%s;--soft:%s;--glow:%s;"
            % (c1, c1, c2, _mix(c1, "#ffffff", .5), _mix(c1, "#0b0b13", .78), _mix(c1, "#07070c", .72)))

_cache = {}
CACHE_TTL = 600  # AniList answers are cached 10 min (keeps free hosting CPU use and API calls low)

CACHE_DIR = ROOT / "instance" / "cache"

def _disk_key(key):
    return hashlib.sha1(repr(key).encode()).hexdigest()

def _disk_get(key):
    try:
        return json.loads((CACHE_DIR / (_disk_key(key) + ".json")).read_text())
    except Exception:
        return None

def _disk_put(key, data):
    """Keep every good answer on disk: after a restart or a data-source outage the site still has something to show."""
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        f = CACHE_DIR / (_disk_key(key) + ".json")
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(data)); tmp.replace(f)
        if _rnd.random() < 0.02:
            files = sorted(CACHE_DIR.glob("*.json"), key=lambda p: p.stat().st_mtime)
            for old in files[:-1500]:
                old.unlink()
    except Exception:
        pass

def _post_anilist(query, variables):
    last = None
    for attempt in range(2):
        try:
            r = requests.post(ANILIST_URL, json={"query": query, "variables": variables or {}}, timeout=15,
                              headers={"Content-Type": "application/json"})
            if r.status_code == 429:                    # rate limited: wait as long as the source asks, then retry
                try:
                    time.sleep(min(float(r.headers.get("Retry-After", "2")), 5))
                except ValueError:
                    time.sleep(2)
                continue
            if r.status_code == 404:
                raise LookupError("not found")
            r.raise_for_status()
            data = r.json()
            if data.get("errors"):
                if any(str(e.get("status")) == "404" for e in data["errors"] if isinstance(e, dict)):
                    raise LookupError("not found")
                raise ValueError("data source error")
            return data["data"]
        except LookupError:
            raise
        except Exception as e:
            last = e
            time.sleep(0.6)
    raise last or RuntimeError("data source unavailable")

def anilist(query, variables=None):
    key = (query, repr(sorted((variables or {}).items())))
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1]
    try:
        data = _post_anilist(query, variables)
    except LookupError:
        raise
    except Exception:
        if hit:                                          # source is slow/down: keep serving the last good answer
            return hit[1]
        old = _disk_get(key)
        if old is not None:                              # ...or the copy saved on disk
            _cache[key] = (time.time() - CACHE_TTL + 60, old)
            return old
        raise
    if len(_cache) > 400:                                # drop the oldest quarter instead of everything
        for k in sorted(_cache, key=lambda k: _cache[k][0])[:100]:
            _cache.pop(k, None)
    _cache[key] = (time.time(), data)
    _disk_put(key, data)
    return data

# ---- Seasons ---------------------------------------------------------------------
SEASONS = {"WINTER": ("❄️", "Winter"), "SPRING": ("🌸", "Spring"), "SUMMER": ("☀️", "Summer"), "FALL": ("🍂", "Fall")}
SEASON_ORDER = list(SEASONS)

def current_season(today=None):
    today = today or datetime.now(timezone.utc)
    return SEASON_ORDER[(today.month - 1) // 3], today.year

def season_shift(season, year, delta):
    i = SEASON_ORDER.index(season) + delta
    return SEASON_ORDER[i % 4], year + i // 4

@app.template_global()
def season_label(m):
    """'Fall 2024' (or just the year / 'Year TBA' when AniList has no season)."""
    year = m.get("seasonYear")
    if m.get("season") in SEASONS and year:
        return "%s %s" % (SEASONS[m["season"]][1], year)
    return str(year) if year else "Year TBA"

CARD_FIELDS = """id title { romaji english } episodes status season seasonYear averageScore
          coverImage { large extraLarge } format genres"""

def browse_anime(category="trending", genre=None, search=None, page=1, per_page=PER_PAGE, season=None, year=None,
                 fmt=None, status=None, sort=None, score=None):
    """One query for home grid, genre/category browsing and search. Always filters adult content.

    IMPORTANT: filters that are not in use are left OUT of the query completely. Sending them as
    explicit nulls makes AniList filter for "status = null / genre = null", which returns no results.
    """
    cat = CATEGORIES.get(category, CATEGORIES["trending"])
    decl = ["$page: Int", "$perPage: Int", "$bg: [String]", "$bt: [String]"]
    args = ["type: ANIME", "isAdult: false", "genre_not_in: $bg", "tag_not_in: $bt"]
    variables = {"page": page, "perPage": per_page, "bg": BLOCKED_GENRES, "bt": BLOCKED_TAGS}
    if search:
        decl.append("$search: String"); args.append("search: $search"); variables["search"] = search
        args.append("sort: [SEARCH_MATCH]")
    else:
        args.append("sort: [%s]" % (sort if sort in SORTS else cat["sort"]))     # only allow-listed constants reach the query
        st = status if status in STATUSES else cat["status"]
        if st:
            args.append("status: %s" % st)
        if fmt in FORMATS:
            args.append("format_in: [%s]" % fmt)
        if isinstance(score, int) and 1 <= score <= 95:
            args.append("averageScore_greater: %d" % score)
    if not search and season in SEASONS and isinstance(year, int) and 1960 <= year <= 2100:
        args.append("season: %s" % season); args.append("seasonYear: %d" % year)   # validated literals
    elif not search and isinstance(year, int) and 1960 <= year <= 2100:
        args.append("seasonYear: %d" % year)
    if genre in TAG_GENRES:
        decl.append("$tag: String"); args.append("tag: $tag"); variables["tag"] = TAG_GENRES[genre]
    elif genre in ALL_GENRES:
        decl.append("$genre: String"); args.append("genre: $genre"); variables["genre"] = genre
    query = """
    query (%s) {
      Page(page: $page, perPage: $perPage) {
        pageInfo { hasNextPage currentPage }
        media(%s) { %s }
      }
    }""" % (", ".join(decl), ", ".join(args), CARD_FIELDS)
    data = anilist(query, variables)["Page"]
    return unhidden(data["media"]), bool(data["pageInfo"]["hasNextPage"])

def suggest_anime(term):
    media, _ = browse_anime(search=term, per_page=8)
    return media

REL_SEASON_TYPES = {"PREQUEL", "SEQUEL", "PARENT"}
REL_NAMES = {"SIDE_STORY": "Side story", "SPIN_OFF": "Spin-off", "ALTERNATIVE": "Alternative", "SUMMARY": "Summary",
             "COMPILATION": "Compilation", "CONTAINS": "Contains", "OTHER": "Related", "CHARACTER": "Shared characters"}

def get_season_rows(anime):
    """Other seasons / related anime. Separate query, so a failure here never breaks the detail page."""
    try:
        q = """query ($id: Int) { Media(id: $id, type: ANIME) { relations { edges { relationType
                node { id type format season seasonYear isAdult genres title { romaji english } coverImage { large } } } } } }"""
        edges = anilist(q, {"id": anime["id"]})["Media"]["relations"]["edges"]
    except Exception:
        return [], []
    def row(n, label, here=False):
        return {"id": n["id"], "title": n["title"]["english"] or n["title"]["romaji"], "img": n["coverImage"]["large"],
                "label": label, "here": here, "key": ((n.get("seasonYear") or 9999), SEASON_ORDER.index(n["season"]) if n.get("season") in SEASONS else 0)}
    seasons_row, related_row = [], []
    for e in edges:
        n = e["node"]
        if n.get("type") != "ANIME" or n.get("isAdult") or any(g in BLOCKED_GENRES for g in n.get("genres") or []):
            continue
        if e["relationType"] in REL_SEASON_TYPES:
            seasons_row.append(row(n, season_label(n) + (" · " + n["format"].replace("_", " ") if n.get("format") else "")))
        elif e["relationType"] in REL_NAMES:
            related_row.append(row(n, REL_NAMES[e["relationType"]] + " · " + season_label(n)))
    if seasons_row:
        seasons_row.append(row(anime, season_label(anime) + (" · " + anime["format"].replace("_", " ") if anime.get("format") else ""), here=True))
        seasons_row.sort(key=lambda r: r["key"])
    return seasons_row, related_row

def get_anime(anime_id):
    query = """
    query ($id: Int) {
      Media(id: $id, type: ANIME) {
        id title { romaji english native } isAdult
        description(asHtml: false) episodes status season seasonYear averageScore
        genres format startDate { year month day } endDate { year month day }
        coverImage { large extraLarge } bannerImage siteUrl popularity favourites duration source
        studios(isMain: true) { nodes { name } }
        externalLinks { site url type }
      }
    }"""
    anime = anilist(query, {"id": anime_id})["Media"]
    if anime.get("isAdult") or any(g in BLOCKED_GENRES for g in anime.get("genres") or []) or anime_id in hidden_ids():
        raise LookupError("blocked")
    return anime

# ---- Home page sections (each loads independently so one failure never blanks the page) ----
BLOCK_VARS = {"bg": BLOCKED_GENRES, "bt": BLOCKED_TAGS}
BLOCK_DECL = "$bg: [String], $bt: [String]"
BASE_ARGS = "type: ANIME, isAdult: false, genre_not_in: $bg, tag_not_in: $bt"
RICH_FIELDS = """id title { romaji english native } bannerImage coverImage { extraLarge large }
  description(asHtml: false) episodes season seasonYear averageScore popularity genres format status
  studios(isMain: true) { nodes { name } } trailer { id site }"""

def _page(fields, per_page, sort, extra=""):
    q = ("query (%s) { Page(page: 1, perPage: %d) { media(%s, sort: [%s] %s) { %s } } }"
         % (BLOCK_DECL, per_page, BASE_ARGS, sort, extra, fields))
    return anilist(q, BLOCK_VARS)["Page"]["media"]

# ---- Hindi dub availability -------------------------------------------------------
# AniList has no dub data, so availability comes from hindi_dubs.json (edit it any time) plus the
# community links people add on anime pages.
HINDI_FILE = ROOT / "hindi_dubs.json"
PLATFORM_SEARCH = {"Crunchyroll": "https://www.crunchyroll.com/search?q=%s"}
_hindi_state = {"mtime": None, "data": {"platform": "Crunchyroll", "updated": "", "note": "", "titles": []}}

def _norm(t):
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()

def hindi_registry():
    try:
        mtime = HINDI_FILE.stat().st_mtime
    except OSError:
        return _hindi_state["data"]
    if _hindi_state["mtime"] != mtime:
        try:
            data = json.loads(HINDI_FILE.read_text(encoding="utf-8"))
            for e in data.get("titles", []):
                e["_keys"] = {_norm(e["title"])} | {_norm(a) for a in e.get("aliases", [])}
            _hindi_state.update(mtime=mtime, data=data)
        except (ValueError, KeyError):
            pass
    return _hindi_state["data"]

def hindi_entry(m, only=None):
    titles = [_norm(m["title"].get("english")), _norm(m["title"].get("romaji"))]
    for e in ([only] if only else hindi_registry().get("titles", [])):
        for k in e["_keys"]:
            if any(t and (t == k or t.startswith(k + " ")) for t in titles):
                return e
    return None

def hindi_url(m):
    reg = hindi_registry()
    return PLATFORM_SEARCH.get(reg.get("platform"), "").replace("%s", requests.utils.quote(display_title(m)))

def community_hindi_ids():
    try:
        with db() as conn:
            rows = conn.execute("SELECT DISTINCT anime_id,url FROM watch_links WHERE language='hindi'").fetchall()
        return {r["anime_id"] for r in rows if is_licensed_url(r["url"])}
    except Exception:
        return set()

@app.template_global()
def has_hindi(m):
    if "hindi_ids" not in g:
        g.hindi_ids = community_hindi_ids()
    return bool(m["id"] in g.hindi_ids or hindi_entry(m))

_hindi_mem = {}
HINDI_TTL = 3600

def _hindi_disk(featured_only, items=None):
    """Last good list is kept on disk so a slow or unreachable data source never empties the Hindi page."""
    f = ROOT / "instance" / ("hindi_cache_%s.json" % ("f" if featured_only else "all"))
    try:
        if items is None:
            return json.loads(f.read_text())
        f.parent.mkdir(exist_ok=True); f.write_text(json.dumps(items))
    except Exception:
        return None

def hindi_catalog(featured_only=False):
    """Records for the Hindi-dub registry (+ anime with community Hindi links), most popular first.
    Each batch can fail on its own; whatever loaded is shown, and the last good list is used if everything fails."""
    hit = _hindi_mem.get(featured_only)
    if hit and time.time() - hit[0] < HINDI_TTL:
        return hit[1]
    reg = hindi_registry().get("titles", [])
    entries = [e for e in reg if e.get("featured")] if featured_only else reg
    fields = RICH_FIELDS if featured_only else CARD_FIELDS + " popularity"
    def fetch(chunk):
        parts = ['h%d: Page(page: 1, perPage: 3) { media(%s, search: %s, sort: [SEARCH_MATCH]) { %s } }'
                 % (i, BASE_ARGS, json.dumps(e["title"]), fields) for i, e in chunk]
        q = "query (%s) { %s }" % (BLOCK_DECL, " ".join(parts))
        for attempt in (0, 1):
            try:
                data = anilist(q, BLOCK_VARS)
                break
            except Exception:
                if attempt:
                    return []
                time.sleep(1.2)
        found = []
        for i, e in chunk:
            hit = next((m for m in (data.get("h%d" % i) or {}).get("media", []) if hindi_entry(m, e)), None)   # must really be that series
            if hit:
                found.append(hit)
        return found
    indexed = list(enumerate(entries))
    chunks = [indexed[i:i + 8] for i in range(0, len(indexed), 8)]
    items, seen = [], set()
    with ThreadPoolExecutor(max_workers=3) as ex:
        for res in ex.map(fetch, chunks):
            for m in res:
                if m["id"] not in seen:
                    seen.add(m["id"]); items.append(m)
    if not featured_only:
        extra = [i for i in community_hindi_ids() if i not in seen][:30]
        if extra:
            q = "query (%s, $ids: [Int]) { Page(page: 1, perPage: 30) { media(%s, id_in: $ids) { %s } } }" % (BLOCK_DECL, BASE_ARGS, fields)
            try:
                items += anilist(q, dict(BLOCK_VARS, ids=extra))["Page"]["media"]
            except Exception:
                pass
    items.sort(key=lambda m: m.get("popularity") or 0, reverse=True)
    if items:
        _hindi_mem[featured_only] = (time.time(), items)
        if len(items) >= len(entries) * 0.5:
            _hindi_disk(featured_only, items)
        return items
    stale = (hit[1] if hit else None) or _hindi_disk(featured_only)
    if stale:
        _hindi_mem[featured_only] = (time.time() - HINDI_TTL + 120, stale)     # retry again in 2 minutes
        return stale
    raise RuntimeError("hindi list unavailable")

def sec_trending():
    return _page(RICH_FIELDS, 18, "TRENDING_DESC")

def sec_top():
    return _page(RICH_FIELDS, 9, "SCORE_DESC", ", popularity_greater: 100000")

def sec_airing():
    media = _page(RICH_FIELDS + " nextAiringEpisode { airingAt episode }", 20, "POPULARITY_DESC", ", status: RELEASING")
    return [m for m in media if m.get("nextAiringEpisode")][:6]

def sec_upcoming():
    return _page(RICH_FIELDS + " season startDate { year month day }", 8, "POPULARITY_DESC", ", status: NOT_YET_RELEASED")

def sec_genres():
    """One tile per genre, each with its OWN picture (no title is reused across tiles)."""
    parts = ['g%d: Page(page: 1, perPage: 25) { media(%s, %s: "%s", sort: [POPULARITY_DESC]) '
             '{ id bannerImage coverImage { large } } }' % (i, BASE_ARGS, "tag" if g in TAG_GENRES else "genre", TAG_GENRES.get(g, g))
             for i, g in enumerate(GENRES)]
    data = anilist("query (%s) { %s }" % (BLOCK_DECL, " ".join(parts)), BLOCK_VARS)
    used, tiles = set(), []
    for i, g in enumerate(GENRES):
        pool = data["g%d" % i]["media"]
        fresh = [m for m in pool if m["id"] not in used]
        pick = next((m for m in fresh if m.get("bannerImage")), None) or (fresh[0] if fresh else (pool[0] if pool else None))
        if pick:
            used.add(pick["id"])
        c1, c2 = GENRE_COLORS.get(g, DEFAULT_COLORS)
        tiles.append({"name": g, "c1": c1, "c2": c2,
                      "img": (pick.get("bannerImage") or pick["coverImage"]["large"]) if pick else None})
    return tiles

def sec_studios():
    q = """query { Page(page: 1, perPage: 12) { studios(sort: FAVOURITES_DESC) { id name siteUrl favourites
        media(isMain: true, sort: [POPULARITY_DESC], perPage: 3) { pageInfo { total }
          nodes { isAdult genres coverImage { large } } } } } }"""
    out = []
    for st in anilist(q)["Page"]["studios"]:
        covers = [n["coverImage"]["large"] for n in st["media"]["nodes"]
                  if not n.get("isAdult") and not any(g in BLOCKED_GENRES for g in n.get("genres") or [])]
        if covers:
            out.append({"name": st["name"], "url": st["siteUrl"], "fans": st["favourites"],
                        "total": st["media"]["pageInfo"]["total"], "covers": covers})
    return out[:8]

def home_sections():
    jobs = {"trending": sec_trending, "top": sec_top, "airing": sec_airing,
            "upcoming": sec_upcoming, "genres": sec_genres, "studios": sec_studios,
            "hindi": lambda: hindi_catalog(featured_only=True)[:16]}
    out = {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        futures = {k: ex.submit(fn) for k, fn in jobs.items()}
        for k, f in futures.items():
            try:
                out[k] = f.result()
            except Exception:
                out[k] = None
    return out

def trailer_url(m):
    t = m.get("trailer") or {}
    if t.get("site") == "youtube" and t.get("id"):
        return "https://www.youtube.com/watch?v=" + t["id"]
    if t.get("site") == "dailymotion" and t.get("id"):
        return "https://www.dailymotion.com/video/" + t["id"]
    return None

def display_title(m):
    return m["title"].get("english") or m["title"]["romaji"]

def upcoming_when(m):
    """Returns (label, epoch_or_None) for a not-yet-released title."""
    d = m.get("startDate") or {}
    if d.get("year") and d.get("month") and d.get("day"):
        dt = datetime(d["year"], d["month"], d["day"], tzinfo=timezone.utc)
        return "Premieres " + dt.strftime("%b %d, %Y").replace(" 0", " "), int(dt.timestamp())
    season = (m.get("season") or "").title()
    year = m.get("seasonYear") or d.get("year")
    when = (season + " " if season else "") + (str(year) if year else "TBA")
    return when + " · date unconfirmed", None

# ---- IMDb rating (optional) ----------------------------------------------
# IMDb has no free public API. If you set OMDB_API_KEY (free key from omdbapi.com),
# real IMDb ratings are looked up by title. Without a key, cards show the
# AniList score converted to /10 (labelled "AniList") so something is always shown.
OMDB_API_KEY = os.environ.get("OMDB_API_KEY", "")
_imdb_cache = {}

def imdb_rating(title, year=None):
    if not OMDB_API_KEY or not title:
        return None
    key = (title.lower(), year)
    if key in _imdb_cache:
        return _imdb_cache[key]
    result = None
    try:
        params = {"apikey": OMDB_API_KEY, "t": title, "type": "series"}
        if year:
            params["y"] = year
        r = requests.get("https://www.omdbapi.com/", params=params, timeout=8).json()
        if r.get("Response") == "True" and r.get("imdbRating") not in (None, "N/A"):
            result = {"rating": r["imdbRating"], "id": r.get("imdbID")}
    except Exception:
        result = None
    _imdb_cache[key] = result
    return result

def save_avatar(file, user_id):
    """Never store the uploaded bytes as they are: decode the picture, shrink it, strip metadata (GPS etc.) and re-save as WEBP."""
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = 25_000_000                 # refuses "decompression bomb" files
    data = file.read(6 * 1024 * 1024 + 1)
    if not data or len(data) > 6 * 1024 * 1024:
        raise ValueError("bad size")
    Image.open(io.BytesIO(data)).verify()
    img = Image.open(io.BytesIO(data)).convert("RGB")
    img.thumbnail((512, 512))
    name = "user_%d_%s.webp" % (user_id, secrets.token_hex(8))
    img.save(UPLOAD_DIR / name, "WEBP", quality=85)
    return name

def safe_image_name(filename):
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return ext in ALLOWED_IMAGE_EXTENSIONS

BASE_TEMPLATE = r"""
<!doctype html>
<html lang="en" data-skin="paper">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, viewport-fit=cover">
<title>{{ title }} · Zenith Verse</title>
<meta name="description" content="{{ desc }}"><meta name="theme-color" content="#f3f2ee"><meta name="color-scheme" content="light dark"><link rel="preconnect" href="https://s4.anilist.co" crossorigin><link rel="dns-prefetch" href="https://s4.anilist.co"><link rel="canonical" href="{{ canonical }}">
<meta property="og:site_name" content="Zenith Verse"><meta property="og:type" content="website"><meta property="og:title" content="{{ title }} · Zenith Verse"><meta property="og:description" content="{{ desc }}"><meta property="og:url" content="{{ canonical }}">{% if og_image %}<meta property="og:image" content="{{ og_image }}"><meta name="twitter:card" content="summary_large_image">{% endif %}
<script>(function(){var d=document.documentElement,t=null;try{t=localStorage.getItem("zv_theme")}catch(e){}if(t!=="paper"&&t!=="dark"){t=(window.matchMedia&&matchMedia("(prefers-color-scheme: dark)").matches)?"dark":"paper"}d.dataset.skin=t;var m=document.querySelector('meta[name=theme-color]');if(m)m.content=t==="dark"?"#0f0f0e":"#f3f2ee"})()</script><link rel="manifest" href="/manifest.webmanifest"><link rel="icon" href="/icon.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="/icon.svg">
<link rel="preconnect" href="https://fonts.googleapis.com"><link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@500;700&family=Inter:wght@400;500;600;700&family=Fraunces:ital,opsz,wght@0,9..144,600;0,9..144,700;1,9..144,500&family=DM+Sans:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
:root{color-scheme:dark;--bg:#050505;--panel:#0e0e0e;--muted:#9b9b9b;--red:#f2f2f2;--cyan:#d8d8d8;--line:#262626;--cream:#ededed;--link:#ffffff;--soft:#1b1b1b;--glow:#1d1d1d;--grad:linear-gradient(120deg,#ffffff,#c9c9c9);--on:#0a0a0a;--gs:grayscale(1) contrast(1.06);--gold:#ffffff;--display:'Space Grotesk',system-ui,sans-serif}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at 85% -10%,var(--glow) 0,transparent 40%),var(--bg);color:#f5f2f3;font:1rem/1.6 Inter,system-ui,sans-serif}
header{padding:16px clamp(16px,3.2vw,56px);border-bottom:1px solid var(--line);display:flex;justify-content:space-between;gap:18px;align-items:center;flex-wrap:wrap;background:#07070ce6;backdrop-filter:blur(10px);position:sticky;top:0;z-index:50}
a{color:var(--link);text-decoration:none}a:hover{text-decoration:underline}.brand{font-family:var(--display);font-size:1.3rem;font-weight:700;letter-spacing:.5px;color:#fff}.brand b{background:var(--grad);-webkit-background-clip:text;background-clip:text;color:transparent}
nav{display:flex;gap:15px;align-items:center;flex-wrap:wrap}.wrap{max-width:1760px;width:100%;margin:30px auto;padding:0 clamp(16px,3.2vw,56px)}
h1,h2,h3{line-height:1.2}h1{font-size:clamp(2rem,5vw,3.5rem);letter-spacing:-1px}.muted{color:var(--muted)}
input,textarea,select{width:100%;background:#101016;color:#fff;border:1px solid var(--line);padding:12px;border-radius:9px;font:inherit}
textarea{min-height:105px}button,.btn{background:var(--grad);color:white;border:0;border-radius:9px;padding:11px 17px;font:inherit;font-weight:700;cursor:pointer}
button.secondary{background:#2a2840}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:22px;padding:10px 0}
.card,.panel{background:var(--panel);border:1px solid var(--line);border-radius:14px;overflow:hidden}.card img{width:100%;height:290px;object-fit:cover;display:block;background:#292630}
.card .info{padding:12px}.card h3{font-size:.98rem;margin:0 0 7px;color:#f5f2f3}.card small{color:var(--muted)}
.card{position:relative;display:block;transition:transform .22s ease,box-shadow .22s ease,border-color .22s ease;transform-origin:center}
.card:hover,.card:focus-visible{transform:scale(1.14);z-index:20;box-shadow:0 18px 44px #000c,0 0 0 1px var(--red);border-color:var(--red);text-decoration:none}
.card .pic{position:relative;overflow:hidden}.card .pic img{transition:transform .35s ease}.card:hover .pic img{transform:scale(1.05)}
.card .peek{position:absolute;left:0;right:0;bottom:0;padding:34px 12px 10px;background:linear-gradient(transparent,#000d);color:#eee;font-size:.78rem;opacity:0;transition:opacity .2s}
.card:hover .peek,.card:focus-visible .peek{opacity:1}
.rate{position:absolute;top:9px;left:9px;background:#000b;backdrop-filter:blur(4px);color:#ffd166;font-weight:800;font-size:.82rem;padding:3px 9px;border-radius:20px;display:flex;gap:5px;align-items:center;z-index:2}
.rate small{color:#c9c6d1;font-weight:600;font-size:.68rem}.rate.imdb{color:#f5c518}.rate.imdb small{color:#f5c518}
.iconbtn{width:50px;height:50px;padding:0;display:grid;place-items:center;border-radius:50%;flex:none}.iconbtn svg{width:22px;height:22px}
.chips{display:flex;gap:9px;flex-wrap:wrap;margin:14px 0}.chip{border:1px solid var(--line);background:#17171d;color:#ddd;padding:7px 15px;border-radius:30px;font-size:.9rem;white-space:nowrap}
.chip:hover{border-color:var(--red);text-decoration:none;color:#fff}.chip.on{background:var(--red);border-color:var(--red);color:#fff;font-weight:700}
.chips.genres .chip{font-size:.82rem;padding:5px 12px}.pager{display:flex;gap:12px;justify-content:center;margin:28px 0}
.hero{display:grid;grid-template-columns:280px 1fr;gap:30px}.hero>img{width:100%;border-radius:12px}
.panel{padding:20px;margin:18px 0}.flash{background:var(--soft);padding:10px 14px;border-radius:8px;margin:10px 0}
label{display:block;margin:12px 0 5px}.profile-mini{width:30px;height:30px;border-radius:50%;object-fit:cover;vertical-align:middle}
.avatar{width:112px;height:112px;border-radius:50%;object-fit:cover;border:2px solid var(--red)}
.badge{display:inline-block;border:1px solid var(--red);color:var(--link);border-radius:30px;padding:3px 10px;font-size:.8rem}
footer{border-top:1px solid var(--line);padding:25px;text-align:center;color:var(--muted);margin-top:60px}
@media(max-width:650px){.hero{grid-template-columns:1fr}.hero>img{max-width:210px}header{position:static}.grid{grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:14px}.card img{height:220px}.card:hover{transform:none}}
@media(hover:none){.card:hover{transform:none}}

/* ---------- header ---------- */
.hright{display:flex;gap:10px;align-items:center}.hicon{width:40px;height:40px;padding:0;border-radius:50%;background:#171724;border:1px solid var(--line);display:grid;place-items:center;color:#ddd}
.hicon:hover{border-color:var(--red);color:#fff;text-decoration:none}.hicon svg{width:19px;height:19px}
.signin{background:var(--grad);color:#fff;padding:8px 18px;border-radius:30px;font-weight:700;font-size:.9rem}.signin:hover{text-decoration:none;filter:brightness(1.1)}
.searchpanel{position:fixed;left:0;right:0;top:0;z-index:60;background:#07070cf2;backdrop-filter:blur(14px);padding:78px clamp(16px,3.2vw,56px) 22px;border-bottom:1px solid var(--line);transform:translateY(-110%);transition:transform .25s;visibility:hidden}
.searchpanel.open{transform:none;visibility:visible}.searchpanel .inner{max-width:760px;margin:0 auto}.searchpanel form{display:flex;gap:10px}.searchpanel input{font-size:1.05rem}
.suggest{margin-top:10px;background:#121219;border:1px solid var(--line);border-radius:12px;overflow:hidden;display:none;max-height:60vh;overflow-y:auto}
.suggest.open{display:block}.suggest a{display:flex;gap:12px;align-items:center;padding:8px 12px;color:#f5f2f3}
.suggest a img{width:38px;height:54px;object-fit:cover;border-radius:5px;background:#292630}.suggest a:hover,.suggest a.active{background:var(--soft);text-decoration:none}
.suggest .t{font-weight:650;line-height:1.25}.suggest .m{color:var(--muted);font-size:.8rem}.suggest .none{padding:12px;color:var(--muted)}
.closesearch{position:absolute;right:clamp(16px,3.2vw,56px);top:84px;background:none;color:#aaa;font-size:1.6rem;padding:0 8px}
/* ---------- sections ---------- */
.sec{margin:64px 0}.eyebrow-s{font:700 .72rem/1 var(--display);letter-spacing:.2em;color:var(--muted);display:flex;gap:12px;align-items:center;margin:0 0 10px}
.eyebrow-s .num{color:var(--link)}.eyebrow-s .tag{font-size:.62rem;border:1px solid #1c5b6a;color:var(--cyan);padding:3px 8px;border-radius:5px;letter-spacing:.12em}
.sec-head{display:flex;justify-content:space-between;align-items:end;gap:12px;flex-wrap:wrap}.sec-head h2{font:700 clamp(1.7rem,3.2vw,2.5rem)/1.1 var(--display);margin:0;letter-spacing:-.5px}
.sec-head em,.hero2 em{font-style:normal;background:var(--grad);-webkit-background-clip:text;background-clip:text;color:transparent}.more{font-size:.9rem;color:var(--link)}.sub{margin:6px 0 18px}
.gold{color:#ffd166}
/* hero slider */
.hero2{position:relative;border-radius:22px;overflow:hidden;min-height:clamp(440px,62vh,640px);margin-top:-6px;border:1px solid var(--line);background:#0b0b13}
.slide{position:absolute;inset:0;opacity:0;visibility:hidden;transition:opacity .7s}.slide.on{opacity:1;visibility:visible}
.slide-bg{position:absolute;inset:0;background:linear-gradient(90deg,#07070c 8%,#07070ccc 40%,#07070c22 100%),linear-gradient(0deg,#07070c 0,transparent 45%),var(--bgimg) center/cover;transform:scale(1.04);transition:transform 8s ease-out}
.slide.on .slide-bg{transform:scale(1.12)}
.slide-body{position:relative;height:100%;display:flex;flex-direction:column;justify-content:flex-end;padding:clamp(22px,4vw,56px);padding-bottom:84px;max-width:780px}
.pill{background:var(--soft);border:1px solid var(--red);color:var(--link);padding:5px 11px;border-radius:5px}
.native{font-size:1rem;color:#c9c6d8;margin:0 0 4px}.slide h1{font:700 clamp(2.2rem,5.2vw,4.4rem)/1 var(--display);margin:0 0 14px;letter-spacing:-1.5px;text-transform:uppercase}
.meta{display:flex;gap:18px;flex-wrap:wrap;color:#cfcde0;font-size:.9rem;margin:0 0 12px}.meta b{color:#fff;font-size:1.05rem;margin-left:4px}
.syn{max-width:640px;color:#dcdae8;margin:0 0 20px}.cta{display:flex;gap:12px;flex-wrap:wrap}.cta .btn{padding:12px 26px;border-radius:30px;display:inline-block;color:#fff}
.btn.ghost{background:#ffffff14;border:1px solid #ffffff33}.btn:hover{text-decoration:none;filter:brightness(1.12)}
.hero-ctrl{position:absolute;left:clamp(22px,4vw,56px);right:clamp(22px,4vw,56px);bottom:26px;display:flex;gap:20px;align-items:center;z-index:3}
.segs{display:flex;gap:8px;flex:1}.seg{flex:1;height:4px;padding:0;border-radius:4px;background:#ffffff26;overflow:hidden;position:relative}.seg i{position:absolute;inset:0;background:var(--grad);transform:scaleX(0);transform-origin:left}
.seg.done i{transform:scaleX(1)}.seg.on i{animation:fill 7s linear forwards}.hero2.paused .seg.on i{animation-play-state:paused}@keyframes fill{to{transform:scaleX(1)}}
.arrows{display:flex;gap:8px}.arrows button{width:38px;height:38px;border-radius:50%;padding:0;background:#ffffff14;border:1px solid #ffffff2e;font-size:1.3rem;line-height:1}
/* trending rail */
.rail{display:flex;gap:16px;overflow-x:auto;padding:26px 4px 18px;margin:0 -4px;scroll-snap-type:x proximity;scrollbar-width:thin;scrollbar-color:#3a3560 transparent}
.tcard{flex:none;width:200px;scroll-snap-align:start;color:inherit;transition:width .3s ease}.tcard:hover{width:340px;text-decoration:none}
.tpic{position:relative;height:300px;border-radius:16px;overflow:hidden;border:1px solid var(--line);transition:box-shadow .3s,border-color .3s}.tcard:hover .tpic{border-color:var(--red);box-shadow:0 18px 44px #000c,0 0 0 1px var(--red)}
.tpic img{width:100%;height:100%;object-fit:cover;display:block;transition:transform .4s}.tcard:hover .tpic img{transform:scale(1.07)}
.airchip{position:absolute;left:9px;bottom:9px;font-size:.62rem;font-weight:800;letter-spacing:.1em;color:#4ade80;background:#000b;padding:3px 8px;border-radius:5px}
.tpeek{position:absolute;inset:auto 0 0 0;padding:60px 14px 12px;background:linear-gradient(transparent,#000e);opacity:0;transition:opacity .25s;font-size:.8rem;color:#e9e7f3}.tcard:hover .tpeek{opacity:1}.tcard:hover .airchip{opacity:0}.tpeek p{margin:0 0 6px}
.tinfo{padding:10px 2px}.tinfo h3{margin:0 0 3px;font:600 .98rem/1.25 var(--display);color:#fff;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.tinfo small{color:var(--muted);display:flex;justify-content:space-between;gap:8px}.pop{color:var(--link)}
/* ranking */
.ranking{display:grid;grid-template-columns:minmax(0,1.05fr) minmax(0,1fr);gap:20px;align-items:stretch}
.feature{position:relative;border-radius:20px;overflow:hidden;min-height:420px;display:flex;align-items:flex-end;color:#fff;border:1px solid var(--line);background:linear-gradient(0deg,#07070cf2 5%,#07070c33 70%),var(--bgimg) center/cover}.feature:hover{text-decoration:none;border-color:var(--red)}
.bignum{position:absolute;left:22px;bottom:70px;font:700 7.5rem/1 var(--display);background:var(--grad);-webkit-background-clip:text;background-clip:text;color:transparent;opacity:.9}
.ft{padding:22px 22px 22px 120px;width:100%}.ft h3{font:700 clamp(1.4rem,2.6vw,2.1rem)/1.1 var(--display);margin:6px 0}.hl{font:700 .7rem var(--display);letter-spacing:.14em;color:#ffd166}.ft p{margin:4px 0}.stats{display:flex;gap:20px;font-weight:700}
.rows{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:10px}.rows li{flex:1}
.rows a{display:flex;gap:14px;align-items:center;background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:10px 14px;color:inherit;height:100%;transition:border-color .2s,transform .2s}.rows a:hover{border-color:var(--red);transform:translateX(4px);text-decoration:none}
.rk{font:700 1.3rem var(--display);color:var(--link);width:32px}.rows img{width:42px;height:58px;object-fit:cover;border-radius:7px}
.rt{flex:1;min-width:0;display:flex;flex-direction:column;gap:3px}.rt b{font:600 1rem var(--display);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.rt small{color:var(--muted);font-size:.78rem}
.bar{display:block;height:3px;border-radius:3px;background:#ffffff14;margin-top:3px}.bar u{display:block;height:100%;border-radius:3px;background:var(--grad)}
.rs{display:flex;flex-direction:column;align-items:flex-end}.rs small{color:var(--muted);font-size:.72rem}
/* airing */
.airgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,430px),1fr));gap:16px}
.aircard{display:flex;gap:16px;background:var(--panel);border:1px solid var(--line);border-radius:18px;padding:14px;color:inherit;transition:border-color .2s,transform .2s,box-shadow .2s}
.aircard:hover{text-decoration:none;border-color:var(--red);transform:translateY(-3px);box-shadow:0 14px 38px #0009,0 0 24px color-mix(in srgb,var(--red) 14%,transparent)}.aircard img{width:112px;height:160px;object-fit:cover;border-radius:12px;flex:none;transition:transform .3s}.aircard:hover img{transform:scale(1.06)}
.ab{display:flex;flex-direction:column;gap:5px;min-width:0;flex:1}.ab h3{font:700 1.1rem/1.25 var(--display);margin:0}.live{font:800 .62rem var(--display);letter-spacing:.12em;color:#4ade80}.when{color:#b6b3c9;font-size:.78rem}
.cd{display:flex;gap:8px;margin-top:auto}.cd div{background:#0c0c16;border:1px solid var(--line);border-radius:10px;padding:6px 0;min-width:54px;text-align:center;font-size:.58rem;letter-spacing:.1em;color:var(--muted)}.cd b{display:block;font:700 1.25rem/1.1 var(--display);color:#fff;letter-spacing:0}
.cd.sm div{min-width:46px;padding:4px 0}.cd.sm b{font-size:1.05rem}
/* upcoming */
.rail.wide{gap:18px}.ucard{position:relative;flex:none;width:min(78vw,380px);height:480px;border-radius:20px;overflow:hidden;color:#fff;scroll-snap-align:start;border:1px solid var(--line);transition:transform .3s,border-color .3s}
.ucard:hover{text-decoration:none;transform:scale(1.03);border-color:var(--red)}.ucard img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;transition:transform .5s}.ucard:hover img{transform:scale(1.08)}
.fmt{position:absolute;top:12px;left:12px;background:#000a;font:700 .7rem var(--display);padding:4px 9px;border-radius:6px;letter-spacing:.08em}
.ub{position:absolute;inset:auto 0 0 0;padding:70px 18px 18px;background:linear-gradient(transparent,#05050af2);display:flex;flex-direction:column;gap:5px}.ub h3{font:700 1.3rem/1.15 var(--display);margin:0}.studio{font:700 .65rem var(--display);letter-spacing:.14em;color:var(--cyan)}
/* genres */
.gtiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:14px;margin-top:20px}
.gtile{position:relative;height:130px;border-radius:16px;overflow:hidden;display:flex;flex-direction:column;justify-content:flex-end;padding:14px 16px;color:#fff;border:1px solid var(--line);
 background:linear-gradient(0deg,color-mix(in srgb,var(--c1) 38%,#07070c) 4%,#07070c88 55%,#07070c22),var(--bgimg) center/cover;transition:transform .25s,border-color .25s,box-shadow .25s}.gtile:hover{text-decoration:none;transform:scale(1.06);z-index:5;border-color:var(--red);box-shadow:0 16px 40px #000b}
.gtile::after{content:'';position:absolute;left:0;right:0;bottom:0;height:4px;background:linear-gradient(90deg,var(--c1),var(--c2))}.gtile:hover{border-color:var(--c1)!important;box-shadow:0 16px 40px #000b,0 0 26px color-mix(in srgb,var(--c1) 40%,transparent)!important}.gtile .gn{color:color-mix(in srgb,var(--c1) 60%,#fff)}.gtile b{font:700 1.3rem var(--display)}.gn{font:600 .66rem var(--display);letter-spacing:.1em;color:#bdb9d6}
/* studios + community */
.studios{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,330px),1fr));gap:16px;margin-top:20px}
.studio-card{display:flex;justify-content:space-between;align-items:center;gap:12px;background:var(--panel);border:1px solid var(--line);border-radius:18px;padding:18px;color:#fff;transition:border-color .2s,transform .2s}
.studio-card:hover{text-decoration:none;border-color:var(--red);transform:translateY(-3px)}.studio-card b{display:block;font:700 1.15rem var(--display)}.studio-card small{display:block}
.stack{display:flex}.stack img{width:58px;height:82px;object-fit:cover;border-radius:9px;border:2px solid var(--panel);margin-left:-18px;box-shadow:0 6px 16px #0008;transition:transform .25s}.stack img:first-child{margin-left:0}.studio-card:hover .stack img{transform:translateY(-6px) rotate(-3deg)}
.reviews{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,340px),1fr));gap:16px;margin-top:20px}.rv{margin:0;color:inherit;transition:border-color .2s,transform .2s}.rv:hover{text-decoration:none;border-color:var(--red);transform:translateY(-3px)}
.rv h3{margin:4px 0 6px;font:700 1.05rem var(--display)}.rvh{display:flex;justify-content:space-between;margin:0}.rv p{margin:0}
@media(max-width:900px){.ranking{grid-template-columns:minmax(0,1fr)}.feature{min-height:340px}.bignum{font-size:5.5rem;bottom:84px}.ft{padding-left:96px}}
@media(max-width:650px){.sec{margin:46px 0}.tcard:hover{width:200px}.aircard img{width:88px;height:126px}.ucard{height:400px}.hero2{min-height:600px}.slide-body{padding-bottom:90px}.syn{display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}.slide h1{font-size:2.3rem}.nav-links{display:none}}
.adwrap{margin:30px auto;max-width:970px;text-align:center;min-height:90px}.adwrap small{display:block;color:var(--muted);font-size:.65rem;letter-spacing:.12em;text-transform:uppercase;margin-bottom:4px}.adwrap.preview div{border:1px dashed var(--line);border-radius:12px;padding:28px;color:var(--muted)}.legal h3{margin:18px 0 4px;font:700 1.05rem var(--display)}
footer small{opacity:.9}
.seasongrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:14px;margin-top:18px}
.stile{display:flex;flex-direction:column;gap:2px;padding:20px 18px;border-radius:18px;background:var(--panel);border:1px solid var(--line);color:#fff;transition:transform .25s,border-color .25s,box-shadow .25s}
.stile:hover{text-decoration:none;transform:translateY(-4px) scale(1.03);border-color:var(--red);box-shadow:0 14px 34px #000a}.stile .si{font-size:1.8rem}.stile b{font:700 1.15rem var(--display)}.stile small{color:var(--muted)}
.stile.now{background:linear-gradient(135deg,color-mix(in srgb,var(--red) 35%,#12121b),#12121b);border-color:var(--red)}.stile.now small{color:#4ade80;font-weight:700}
.rail.small{padding:10px 4px 8px;gap:12px}.relcard{flex:none;width:132px;color:inherit;scroll-snap-align:start;transition:transform .2s}.relcard:hover{text-decoration:none;transform:scale(1.06)}
.relcard img{width:132px;height:188px;object-fit:cover;border-radius:12px;border:2px solid var(--line);display:block}.relcard.here img{border-color:var(--red)}
.relcard b{display:block;font:600 .85rem/1.25 var(--display);margin-top:6px;color:#fff}.relcard small{color:var(--muted);font-size:.72rem}
.hchip{position:absolute;top:9px;right:9px;background:#ff9933;color:#1a1208;font:800 .62rem var(--display);letter-spacing:.06em;padding:4px 8px;border-radius:20px;z-index:2;box-shadow:0 2px 8px #0008}
.genre-hero{padding:8px 0 0}.genre-hero h1{margin:0 0 4px;font:700 clamp(2.2rem,5vw,3.8rem)/1.05 var(--display);letter-spacing:-1px}.genre-hero h1 em{font-style:normal;background:var(--grad);-webkit-background-clip:text;background-clip:text;color:transparent}
#endmsg{text-align:center;color:var(--muted);margin:30px 0}.loadmore{display:block;margin:26px auto}
.langtabs{display:flex;gap:10px;flex-wrap:wrap;margin:6px 0 14px}.ltab{background:#171724;border:1px solid var(--line);color:#ddd;border-radius:30px;padding:9px 18px}.ltab small{color:var(--muted);font-weight:500}.ltab .cnt{background:#ffffff18;border-radius:20px;padding:0 8px;margin-left:6px;font-size:.8rem}.ltab.on{background:var(--grad);border-color:transparent;color:#fff}.ltab.on small{color:#ffffffcc}.lpanel{display:none}.lpanel.on{display:block}

/* ---------- build 6: every screen (phone, tablet, laptop, desktop, TV) ---------- */
html{-webkit-text-size-adjust:100%;text-size-adjust:100%;overflow-x:hidden;scroll-behavior:smooth;scroll-padding-top:84px}
body{overflow-x:hidden;width:100%;min-width:0;min-height:100vh;min-height:100dvh}
img,svg,video,iframe{max-width:100%}
h1,h2,h3,.card h3,.slide h1,.brand{overflow-wrap:anywhere}
.wrap,.panel,.card,.slide,.hero,.hero>*,.grid>*,.hright,nav{min-width:0}
header{flex-wrap:nowrap;padding-left:max(clamp(16px,3.2vw,56px),env(safe-area-inset-left));padding-right:max(clamp(16px,3.2vw,56px),env(safe-area-inset-right))}
.brand{white-space:nowrap;flex:0 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis}.nav-links{flex:1;justify-content:center;gap:clamp(10px,1.4vw,22px)}.nav-links a{color:#e8e6f0;white-space:nowrap;font-weight:500}.nav-links a:hover{color:#fff}
.hright{flex:none}
.searchpanel{max-width:100%;overflow:hidden;padding-left:max(clamp(16px,3.2vw,56px),env(safe-area-inset-left));padding-right:max(clamp(16px,3.2vw,56px),env(safe-area-inset-right))}
.searchpanel .inner,.searchpanel form{min-width:0}.searchpanel input{min-width:0}.closesearch{max-width:44px}
.authlinks{display:flex;gap:12px;align-items:center}.menubtn{display:none}
.scrim{position:fixed;inset:0;background:#000b;opacity:0;visibility:hidden;transition:opacity .25s,visibility .25s;z-index:70}
.drawer{position:fixed;top:0;right:0;bottom:0;width:min(86vw,330px);background:#0d0d16;border-left:1px solid var(--line);z-index:71;transform:translateX(100%);visibility:hidden;transition:transform .25s,visibility .25s;padding:18px 18px calc(24px + env(safe-area-inset-bottom));display:flex;flex-direction:column;gap:2px;overflow-y:auto}
.drawer .dhead{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px}.drawer a{color:#f1eef8;padding:13px 12px;border-radius:10px;font-size:1.05rem;font-weight:500;display:block}
.drawer a:hover,.drawer a:focus-visible{background:var(--soft);text-decoration:none}.drawer hr{border:0;border-top:1px solid var(--line);margin:10px 0;width:100%}.drawer .signin{text-align:center;margin-top:6px}
body.menu-open{overflow:hidden}body.menu-open .scrim{opacity:1;visibility:visible}body.menu-open .drawer{transform:none;visibility:visible}
.totop{position:fixed;right:max(16px,env(safe-area-inset-right));bottom:max(18px,env(safe-area-inset-bottom));width:46px;height:46px;border-radius:50%;padding:0;font-size:1.2rem;z-index:40;opacity:0;visibility:hidden;transform:translateY(10px);transition:.25s;box-shadow:0 6px 20px #000a}
.totop.show{opacity:1;visibility:visible;transform:none}
.hp{position:absolute!important;left:-9999px;width:1px;height:1px;overflow:hidden;opacity:0}
.captcha{margin:12px 0}.capbox{display:flex;gap:10px;align-items:center;margin:6px 0 10px;flex-wrap:wrap}.capimg img{border-radius:9px;display:block;border:1px solid var(--line);height:auto}
.capq{display:inline-block;background:#e9e6f5;color:#2a1f6b;font:700 1.6rem var(--display);padding:12px 22px;border-radius:9px}.capnew{width:44px;height:44px;padding:0;border-radius:50%;font-size:1.3rem}
.panel form,form.panel{max-width:100%}.authbox{max-width:520px}
.sharebtn{display:inline-flex;gap:8px;align-items:center}
.errpage{text-align:center;padding:50px 0}.errpage .big{font:700 clamp(4rem,14vw,9rem)/1 var(--display);background:var(--grad);-webkit-background-clip:text;background-clip:text;color:transparent}
:focus-visible{outline:3px solid var(--cyan);outline-offset:3px;border-radius:8px}
@media(max-width:1100px){.nav-links{display:none}.menubtn{display:grid}}
@media(max-width:700px){.wrap{margin:20px auto}.grid{grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:14px}.card img{height:auto;aspect-ratio:2/3}.card .info{padding:10px}.card h3{font-size:.9rem}.hero{grid-template-columns:1fr}}
@media(max-width:520px){.authlinks{display:none}.brand{font-size:1rem;letter-spacing:0}header{gap:8px}header{gap:10px;padding-top:12px;padding-bottom:12px}.hright{gap:8px}.chips{gap:7px}.chip{padding:7px 12px;font-size:.85rem}.pager{flex-wrap:wrap}.sec h2{font-size:1.5rem}}
@media(max-width:360px){.brand{font-size:.92rem;letter-spacing:0}.grid{grid-template-columns:repeat(2,1fr);gap:10px}.hicon{width:38px;height:38px}}
@media(hover:none),(pointer:coarse){.tcard:hover{width:auto}.card:hover,.relcard:hover{transform:none}.card:hover .pic img{transform:none}.card .peek{opacity:1}button,.btn,.chip,.ltab{min-height:44px}.hicon{width:44px;height:44px}.drawer a{padding:15px 12px}}
@media(min-width:1920px){.wrap{max-width:2100px}.grid{grid-template-columns:repeat(auto-fill,minmax(230px,1fr))}.card img{height:auto;aspect-ratio:2/3}}
@media(min-width:2400px){html{font-size:125%}.wrap{max-width:none}.hicon{width:48px;height:48px}.grid{grid-template-columns:repeat(auto-fill,minmax(250px,1fr))}}
@media(min-width:3200px){html{font-size:175%}.grid{grid-template-columns:repeat(auto-fill,minmax(270px,1fr))}}
.aircard>*{min-width:0}.cd div{flex:1 1 0;min-width:0}.cd{gap:6px}
@media(max-width:400px){.aircard{gap:12px;padding:11px}.aircard img{width:78px;height:112px}.cd{gap:5px}.cd b{font-size:1.05rem}}

/* ---------- build 7 ---------- */
.ranking>*,.rows,.rows li,.rows a{min-width:0}.rt b{display:block}
.railwrap{position:relative}
.rarrow{position:absolute;top:calc(50% - 20px);transform:translateY(-50%);width:48px;height:48px;border-radius:50%;padding:0;z-index:9;display:grid;place-items:center;background:#0b0b14e6;border:1px solid var(--line);color:#fff;font-size:1.5rem;line-height:1;box-shadow:0 8px 24px #000b;opacity:0;visibility:hidden;transition:opacity .2s,background .2s,transform .2s}
.rarrow:hover{background:var(--red);transform:translateY(-50%) scale(1.08)}.rarrow.l{left:-12px}.rarrow.r{right:-12px}
.railwrap:hover .rarrow.on,.rarrow.on:focus-visible{opacity:1;visibility:visible}
@media(hover:none),(pointer:coarse){.rarrow{display:none}}
.pwwrap{position:relative}.pwwrap input{padding-right:64px}.pwtoggle{position:absolute;right:6px;top:50%;transform:translateY(-50%);background:transparent;color:var(--link);padding:6px 10px;font-size:.82rem;font-weight:700;border-radius:8px;min-height:0}
.pwtoggle:hover{background:var(--soft)}
.gtiles{grid-template-columns:repeat(auto-fill,minmax(min(100%,210px),1fr))}
@media(max-width:900px){.gtiles{grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}.gtile{height:112px}}
@media(max-width:560px){.gtiles{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}.gtile{height:92px;padding:10px 12px;border-radius:14px}.gtile b{font-size:1.02rem}.gtile:hover{transform:none}}
@media(max-width:340px){.gtile b{font-size:.92rem}}
@media(min-width:1920px){.gtiles{grid-template-columns:repeat(auto-fill,minmax(250px,1fr))}.gtile{height:160px}}
@media(min-width:2400px){.gtiles{grid-template-columns:repeat(auto-fill,minmax(240px,1fr))}}

/* ---------- build 7 (2) ---------- */
.chip{display:inline-flex;align-items:center;justify-content:center;text-align:center;line-height:1.2}
.chips{align-items:center}.chips.genres{gap:8px}
@media(max-width:700px){.chips .chip{font-size:.9rem;padding:8px 14px;min-height:40px}.chips.genres .chip{font-size:.84rem;padding:7px 12px;min-height:38px}}
@media(max-width:360px){.chips .chip,.chips.genres .chip{font-size:.78rem;padding:6px 10px;min-height:36px}}
@media(hover:none),(pointer:coarse){.chip{min-height:40px}.chips.genres .chip{min-height:38px}}
@media(min-width:1920px){.chips .chip{font-size:1.05rem;padding:10px 22px}.chips.genres .chip{font-size:.98rem;padding:8px 18px}}
@media(max-width:700px){.hright a[href$="/logout"]{display:none}.totop{width:40px;height:40px;font-size:1.05rem;opacity:.0}.totop.show{opacity:.85}}
.quote{margin:30px 0}.qcard{display:flex;gap:18px;align-items:center;background:linear-gradient(120deg,color-mix(in srgb,var(--red) 18%,var(--panel)),var(--panel) 60%);border:1px solid var(--line);border-radius:20px;padding:22px 26px}
.qmark{font:700 5rem/0.7 var(--display);background:var(--grad);-webkit-background-clip:text;background-clip:text;color:transparent;flex:none;align-self:flex-start;padding-top:14px}
.qbody{flex:1;min-width:0}.qcard blockquote{margin:0;font:600 clamp(1.15rem,2.2vw,1.6rem)/1.4 var(--display);color:#fff;overflow-wrap:anywhere}.qact{flex:none}
@media(max-width:600px){.qcard{flex-wrap:wrap;padding:18px}.qmark{font-size:3.4rem}.qact{width:100%}.qact button{width:100%}}
.statgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:14px 0}.stat{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:14px 16px}.stat b{display:block;font:700 1.8rem var(--display)}.stat small{color:var(--muted)}
.bars2{display:flex;align-items:flex-end;gap:6px;height:150px;padding:10px 0}.bars2 div{flex:1;min-width:0;display:flex;flex-direction:column;justify-content:flex-end;align-items:center;height:100%}.bars2 i{display:block;width:100%;background:var(--grad);border-radius:5px 5px 0 0;min-height:2px}.bars2 small{font-size:.62rem;color:var(--muted);margin-top:4px}
.tbl{width:100%;border-collapse:collapse}.tbl td,.tbl th{padding:8px 6px;border-bottom:1px solid var(--line);text-align:left;font-size:.92rem;overflow-wrap:anywhere}.tbl td:last-child,.tbl th:last-child{text-align:right;white-space:nowrap}
.twocol{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:16px}.fb{border-bottom:1px solid var(--line);padding:10px 0}.fb small{color:var(--muted)}

/* ---------- build 8 ---------- */
.wl-head h1{margin:0 0 4px}.wl-tabs{display:flex;gap:8px;overflow-x:auto;padding:14px 0 6px;scrollbar-width:none;-webkit-overflow-scrolling:touch}.wl-tabs::-webkit-scrollbar{display:none}
.wl-tab{flex:none;max-width:100%;display:inline-flex;gap:7px;align-items:center;justify-content:center;background:#171724;border:1px solid var(--line);color:#ddd;border-radius:30px;padding:9px 16px;font-weight:600;font-size:.92rem;white-space:nowrap}
.wl-tab b{background:#ffffff14;border-radius:20px;padding:1px 8px;font-size:.78rem}.wl-tab:hover{text-decoration:none;border-color:var(--c,var(--red));color:#fff}
.wl-tab.on{background:var(--c,var(--red));border-color:var(--c,var(--red));color:#fff}
.st-watching{--c:#22d3ee}.st-plan{--c:#8b5cf6}.st-completed{--c:#34d399}.st-dropped{--c:#f87171}.wl-tab.on.st-watching,.wl-tab.on.st-completed{color:#041016}
.wl-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,230px),1fr));gap:18px;margin-top:14px}
.wl-card{display:flex;gap:14px;background:var(--panel);border:1px solid var(--line);border-left:4px solid var(--c);border-radius:16px;padding:12px;min-width:0;transition:transform .2s,box-shadow .2s}
.wl-card:hover{transform:translateY(-3px);box-shadow:0 14px 34px #0009}
.wl-pic{position:relative;flex:none;width:92px;aspect-ratio:2/3;border-radius:11px;overflow:hidden;background:linear-gradient(160deg,#2a2150,#101018);display:block}.wl-pic img{width:100%;height:100%;object-fit:cover;display:block}
.wl-ph{display:grid;place-items:center;height:100%;font:700 2rem var(--display);color:#ffffff55}
.wl-badge{position:absolute;left:0;right:0;bottom:0;text-align:center;background:color-mix(in srgb,var(--c) 85%,#000);color:#fff;font:700 .62rem var(--display);letter-spacing:.03em;text-transform:uppercase;padding:4px 2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.st-watching .wl-badge,.st-completed .wl-badge{color:#041016}
.wl-body{flex:1;min-width:0;display:flex;flex-direction:column;gap:6px}.wl-body>*{max-width:100%}.wl-title{font:600 1rem/1.25 var(--display);color:#fff;overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.wl-pills{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;margin-top:auto}
.wl-pill{display:inline-flex;gap:5px;align-items:center;justify-content:center;background:#1b1b29;border:1px solid var(--line);color:#cfcde0;border-radius:10px;padding:6px 4px;font-size:.76rem;font-weight:600;min-height:34px}
.wl-pill{overflow:hidden;white-space:nowrap;line-height:1.1;padding-left:6px;padding-right:6px}.wl-pill span{flex:none}.wl-pill em{font-style:normal;min-width:0;overflow:hidden;text-overflow:ellipsis}.wl-pill:hover{border-color:var(--c);color:#fff}.wl-pill.on{background:var(--c);border-color:var(--c);color:#fff}.wl-pill.on.st-watching,.wl-pill.on.st-completed{color:#041016}
.wl-remove{background:transparent;color:var(--muted);font-size:.78rem;font-weight:600;padding:2px 0;min-height:0;text-align:left}.wl-remove:hover{color:#f87171}
.wl-empty{text-align:center;padding:44px 16px}.wl-empty .big{font-size:3rem}
@media(max-width:560px){.wl-grid{grid-template-columns:1fr}.wl-pic{width:84px}.wl-pill span{display:none}.wl-pill{font-size:.8rem}}
@media(min-width:1920px){.wl-grid{grid-template-columns:repeat(auto-fill,minmax(300px,1fr))}.wl-pic{width:120px}}
.pwtoggle{display:grid;place-items:center;width:40px;height:40px;padding:0;right:4px}.pwtoggle svg{width:20px;height:20px}
html{touch-action:manipulation}
@media(max-width:420px){.hright a[href^="/profile/"]:not(:has(img)){display:none}}

/* ---------- build 10 ---------- */
.admtabs{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:4px 0 18px}.admtabs a{padding:8px 14px;border:1px solid var(--line);border-radius:999px;font-weight:600;font-size:.9rem}
.admtabs a.on{background:var(--ink);color:var(--bg)}.admtabs form{margin-left:auto}.admtabs button{padding:7px 14px}
.admgrid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(280px,1fr))}.admrow{display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:10px 0;border-bottom:1px solid var(--line)}
.admrow>span{flex:1 1 200px;min-width:0;overflow-wrap:anywhere}.admrow form{display:inline}.admrow input,.admrow select{width:auto;max-width:100%}.tagoff{opacity:.55}
.ownerbadge{display:inline-block;background:var(--grad);color:#fff;border-radius:20px;padding:1px 9px;font:700 .68rem var(--display);letter-spacing:.04em;vertical-align:middle;margin-left:4px}
.socials{display:flex;gap:10px;flex-wrap:wrap;justify-content:center;margin:12px 0 8px}.socials.col{flex-direction:column;align-items:stretch}
.socials a{display:inline-flex;align-items:center;justify-content:center;background:#171724;border:1px solid var(--line);color:#f1eef8;border-radius:30px;padding:9px 18px;font-weight:600;font-size:.92rem}
.socials a:hover{background:var(--red);border-color:var(--red);color:#fff;text-decoration:none;transform:translateY(-2px)}
.filters{margin:10px 0 14px;background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:0 14px}
.filters summary{cursor:pointer;list-style:none;padding:13px 2px;font-weight:700;display:flex;align-items:center;gap:8px}.filters summary::-webkit-details-marker{display:none}
.filters summary b{background:var(--red);border-radius:20px;padding:0 9px;font-size:.78rem}
.fgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,170px),1fr));gap:12px;padding:4px 0 16px}
.fgrid label{display:flex;flex-direction:column;gap:5px;font-size:.78rem;color:var(--muted);font-weight:600;min-width:0}
.fgrid select{font-size:16px;padding:10px;border-radius:10px;background:#12121c;color:#fff;border:1px solid var(--line);width:100%;min-width:0}
.fgrid .chk{flex-direction:row;align-items:center;gap:9px;color:#e9e6f5;font-size:.9rem;align-self:end;min-height:44px}.fgrid .chk input{width:20px;height:20px;accent-color:var(--red)}
.factions{display:flex;gap:10px;align-items:end;flex-wrap:wrap;grid-column:1/-1}
.wl-tab .ico svg,.wl-pill svg{width:18px;height:18px;display:block}.wl-tab .ico{display:inline-flex}
.wl-pills{grid-template-columns:repeat(4,minmax(0,1fr))}.wl-pill{min-height:42px;padding:6px}.wl-pill svg{width:21px;height:21px}
.wl-badge{display:flex;justify-content:center;padding:5px 2px}.wl-badge svg{width:16px;height:16px}
@media(max-width:560px){.wl-tab .lbl{display:none}.wl-tab{padding:9px 14px}.wl-tab .ico svg{width:20px;height:20px}}

/* ---------- build 11 ---------- */
.ic,.sic{width:1.05em;height:1.05em;vertical-align:-.15em;flex:none}.chip .ic{width:17px;height:17px;margin-right:3px;vertical-align:-3px}.pop .ic,.stats .ic,.when .ic{width:14px;height:14px;vertical-align:-2px}
.drawer a .ic{width:18px;height:18px;margin-right:6px;vertical-align:-4px}
.socials a .sic{width:19px;height:19px}.socials a{gap:8px;padding:10px 18px}
.socials a.soc-instagram:hover{background:linear-gradient(45deg,#f58529,#dd2a7b 50%,#8134af);border-color:transparent}
.socials a.soc-youtube:hover{background:#e11d1d;border-color:transparent}.socials a.soc-facebook:hover{background:#1877f2;border-color:transparent}
.skinpick{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 12px;color:var(--muted);font-weight:600;font-size:.9rem}.skinpick span{display:inline-flex;align-items:center;gap:6px}.skinpick>div{display:flex;gap:9px}
.skin{width:26px;height:26px;min-height:26px;padding:0;border-radius:50%;border:2px solid transparent;box-shadow:0 0 0 1px #ffffff30}.skin.on{border-color:#fff;box-shadow:0 0 0 2px var(--red)}
::selection{background:var(--red);color:#fff}:focus-visible{outline:2px solid var(--link);outline-offset:2px;border-radius:6px}
*{scrollbar-width:thin;scrollbar-color:#3a3a52 transparent}
.sec-head h2::before{content:"";display:inline-block;width:5px;height:.95em;border-radius:4px;background:var(--grad);margin-right:11px;vertical-align:-.1em}
.card{transition:transform .22s,box-shadow .22s}.card:hover{box-shadow:0 0 0 1px var(--red),0 16px 44px var(--glow)}
.chip.on{box-shadow:0 6px 22px var(--glow)}
.panel{box-shadow:0 1px 0 #ffffff0d inset,0 10px 30px #0006}
/* My List: one horizontal row of status icons */
.wl-tabs{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:6px;overflow:visible;padding:14px 0 6px}
.wl-tab{flex-direction:row;padding:10px 4px;gap:5px;border-radius:14px;min-width:0;font-size:.85rem}.wl-tab b{padding:1px 6px}
.wl-tab .lbl{display:none}
@media(min-width:760px){.wl-tab .lbl{display:inline;overflow:hidden;text-overflow:ellipsis}.wl-tab{padding:10px 12px}}
@media(max-width:380px){.wl-tab b{display:none}.wl-tab{padding:11px 2px}}
.wl-pills{display:flex;gap:6px}.wl-pill{flex:1 1 0;min-width:0}

/* ---------- build 12: gold theme, floating bars ---------- */
button,.btn,.signin,.ownerbadge,.chip.on,.filters summary b,.wl-tab.on,.wl-pill.on{color:var(--on)}
.btn.ghost,button.secondary,.btn.secondary,.secondary{color:#fff}
.wl-tab.on.st-plan,.wl-tab.on.st-dropped,.wl-pill.on.st-plan,.wl-pill.on.st-dropped{color:#fff}
body{padding-top:82px;padding-bottom:104px}
header{position:fixed;top:10px;left:50%;transform:translateX(-50%);width:min(1120px,calc(100% - 20px));padding:9px 14px;border:1px solid #ffffff1f;border-radius:20px;background:#0a0a0acc;-webkit-backdrop-filter:blur(14px);backdrop-filter:blur(14px);box-shadow:0 10px 40px #000a;z-index:50}
.nav-links{display:none!important}.menubtn{display:grid!important}
@media(max-width:650px){header{position:fixed}}
.hero2{width:100vw;margin-left:calc(50% - 50vw);margin-top:-82px;border-radius:0;border:0;min-height:clamp(520px,86vh,860px)}
.slide-bg{background:linear-gradient(0deg,#050505 2%,#05050566 32%,transparent 60%),linear-gradient(90deg,#050505cc 0,#05050555 42%,transparent 75%),var(--bgimg) center/cover}
.slide-body{max-width:min(760px,100%);padding:clamp(20px,5vw,72px);padding-bottom:104px}
.slide h1{text-transform:none;letter-spacing:-1px;font-size:clamp(2.1rem,5.4vw,4.2rem);text-shadow:0 4px 30px #000a}
.hchips{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 14px}.hc{display:inline-flex;align-items:center;gap:6px;background:#0c0c0ccc;border:1px solid #ffffff1c;border-radius:10px;padding:6px 12px;font-size:.84rem;font-weight:600;color:#ecebf3}.hc .ic{width:14px;height:14px}.hc.gold{color:#f3c470;border-color:#e0a84a66;background:#2a1d0acc}
.cta .btn{display:inline-flex;align-items:center;gap:8px;border-radius:12px;padding:13px 24px}.cta .btn .ic{width:18px;height:18px}.cta form{margin:0}
.btn.ghost{background:#0c0c0cd0;border:1px solid #ffffff22}
.harrow{position:absolute;top:50%;transform:translateY(-50%);width:46px;height:46px;min-height:46px;padding:0;border-radius:50%;background:#0c0c0caa;border:1px solid #ffffff22;color:#fff;font-size:1.7rem;line-height:1;z-index:4}.harrow.l{left:14px}.harrow.r{right:14px}
.harrow:hover{background:var(--red);color:var(--on)}
@media(max-width:700px){.harrow{display:none}.hero2{min-height:620px}.slide h1{font-size:2.1rem}}
.hero-ctrl{left:0;right:0;bottom:92px;justify-content:center}.segs{flex:none;gap:7px}
.seg{flex:none;width:9px;height:9px;border-radius:9px;background:#ffffff40;transition:width .3s}.seg.on{width:38px}.seg i{background:var(--red)}
.findbar{max-width:760px;margin:-34px auto 22px;position:relative;z-index:5;padding:0 4px}
.findbar form{display:flex;align-items:center;gap:8px;background:#0c0c0cee;border:1px solid #ffffff22;border-radius:16px;padding:8px 8px 8px 14px;box-shadow:0 18px 50px #000a}
.findbar span{color:var(--muted);display:flex}.findbar span .ic{width:19px;height:19px}
.findbar input{flex:1;min-width:0;background:transparent;border:0;color:#fff;font-size:16px;padding:10px 4px;outline:none}
.findbar button{padding:11px 22px;border-radius:11px}
.statrow{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:12px;margin:0 0 6px}
.statrow div{background:#0e0e0e;border:1px solid var(--line);border-radius:16px;padding:16px 18px;min-width:0}
.statrow b{display:block;font:700 clamp(1.5rem,3.4vw,2.4rem)/1.1 var(--display);color:#fff}.statrow span{color:var(--muted);font-size:.85rem;font-weight:600}
@media(max-width:700px){.statrow{grid-template-columns:repeat(3,minmax(0,1fr));gap:9px}.statrow div{padding:12px}.statrow div:nth-child(n+4){display:none}}
.bnav{position:fixed;left:50%;bottom:max(12px,env(safe-area-inset-bottom));transform:translateX(-50%);width:min(520px,calc(100% - 20px));display:grid;grid-template-columns:repeat(5,1fr);gap:4px;padding:7px;background:#0a0a0add;-webkit-backdrop-filter:blur(16px);backdrop-filter:blur(16px);border:1px solid #ffffff1f;border-radius:22px;box-shadow:0 14px 44px #000c;z-index:55}
.bnav a,.bnav button{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;padding:8px 2px;min-height:54px;border-radius:15px;background:transparent;border:1px solid transparent;color:#a9a6b8;font:600 .68rem var(--display);text-decoration:none;min-width:0}
.bnav .ic{width:22px;height:22px}.bnav a:hover,.bnav button:hover{color:#fff;text-decoration:none;filter:none}
.bnav a.on{color:var(--red);background:var(--soft);border-color:color-mix(in srgb,var(--red) 40%,transparent)}
.totop{bottom:96px}
@media print{.bnav,header{display:none}}
.hero2{margin-top:-112px}
.seg{min-height:0;height:9px}
@media(max-width:700px){.hero2{margin-top:-102px;min-height:700px}.slide-body{padding-bottom:150px}.hero-ctrl{bottom:100px}}

/* ---------- build 13 ---------- */
header{padding:6px 10px;border-radius:18px;top:8px;width:min(1000px,calc(100% - 20px))}
header .brand{font-size:1.05rem}
.hright a.hicon{display:grid!important}@media(max-width:360px){header .brand{font-size:.9rem}.hright{gap:4px}.hicon{width:34px;height:34px}}
.hright{gap:6px}.hicon{width:36px;height:36px}.hicon svg{width:18px;height:18px}.hicon .profile-mini{width:100%;height:100%;border-radius:50%;object-fit:cover;display:block}
.hicon.menubtn{display:none!important}
.signin{padding:6px 14px;font-size:.85rem}.authlinks{display:flex;gap:10px;align-items:center}
body{padding-top:70px}.hero2{margin-top:-100px}
@media(max-width:700px){.hero2{margin-top:-90px}}
.hposter{display:none}
@media(min-width:960px){.hposter{display:block;position:absolute;right:clamp(60px,9vw,150px);bottom:130px;width:clamp(200px,19vw,300px);aspect-ratio:2/3;border-radius:18px;overflow:hidden;z-index:2;box-shadow:0 30px 70px #000c,0 0 0 1px #ffffff2a;transform:rotate(2.5deg);transition:transform .4s}.hposter:hover{transform:rotate(0) scale(1.03)}.hposter img{width:100%;height:100%;object-fit:cover;display:block}}
/* menu as a popover above the bottom bar */
body .drawer{left:50%;right:auto;top:auto;bottom:calc(88px + env(safe-area-inset-bottom));width:min(430px,calc(100% - 20px));max-height:min(74vh,680px);border:1px solid #ffffff22;border-radius:22px;background:#0b111fee;-webkit-backdrop-filter:blur(18px);backdrop-filter:blur(18px);box-shadow:0 24px 70px #000d;padding:12px 10px 14px;gap:0;transform:translate(-50%,18px) scale(.98);opacity:0;visibility:hidden;transition:transform .22s,opacity .22s,visibility .22s}
body.menu-open .drawer{transform:translate(-50%,0) scale(1);opacity:1;visibility:visible}
body .scrim{background:#0008}
.mhead{display:flex;align-items:center;justify-content:space-between;padding:4px 8px 8px;color:#c9c8d6;font-size:.82rem;font-weight:600}.mhead span{display:inline-flex;align-items:center;gap:8px}.mhead .ic{width:16px;height:16px}
.mclose{width:30px;height:30px;min-height:30px;padding:0;border-radius:50%;background:#ffffff14;color:#fff;font-size:1.2rem;line-height:1}
.msec{display:flex;align-items:center;gap:10px;margin:12px 8px 4px;color:#8f8da2;font-size:.74rem;font-weight:700;letter-spacing:.04em}.msec::after{content:"";flex:1;border-top:1px solid #ffffff14}
.drawer a.mrow{display:flex;align-items:center;gap:16px;padding:14px 12px;border-radius:12px;color:#e9e8f1;font-weight:600;font-size:.95rem;background:transparent}
.mrow .ic{width:20px;height:20px;margin:0;color:var(--red);flex:none}.mrow span{flex:1;min-width:0}.mrow i{font-style:normal;color:#77758a;font-size:1.4rem;line-height:1}
.drawer a.mrow:hover{background:#ffffff10;text-decoration:none}
.drawer .socials{justify-content:flex-start;padding:0 8px;margin:8px 0}.drawer .socials a{padding:8px 14px;font-size:.85rem;display:inline-flex}
.drawer .skinpick{margin-top:6px;border-top:1px solid #ffffff14;padding-top:12px}
body.menu-open #bnavMenu{color:var(--red);background:var(--soft);border-color:color-mix(in srgb,var(--red) 40%,transparent)}
/* news */
.ngrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,300px),1fr));gap:16px}
.ncard{display:flex;flex-direction:column;background:var(--panel);border:1px solid var(--line);border-radius:16px;overflow:hidden;min-width:0;transition:transform .2s,box-shadow .2s}.ncard:hover{transform:translateY(-3px);box-shadow:0 0 0 1px var(--red),0 14px 36px var(--glow)}
.nimg{display:grid;place-items:center;aspect-ratio:16/8;background:linear-gradient(135deg,var(--soft),#0b0b12);color:var(--red);overflow:hidden}.nimg img{width:100%;height:100%;object-fit:cover}.nimg span .ic{width:38px;height:38px}
.nbody{padding:14px 16px 16px;display:flex;flex-direction:column;gap:6px;min-width:0}.nbody h3{margin:0;font:600 1.05rem/1.3 var(--display)}.nbody h3 a{color:#fff}.nbody p{margin:0;color:#b9b7c8;font-size:.9rem;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.nsrc{color:var(--muted)}.nsrc b{color:var(--link)}
.newsfull{max-width:820px;margin:0 auto}.nbig{width:100%;border-radius:14px;margin:6px 0 14px}

.cta .btn.grad{color:var(--on)}

/* ---------- build 17: base bits for every theme ---------- */
.intro,.hbanner,.pmark,.pname,.ptoggle{display:none}
.dstats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));margin:18px 0;border:1px solid var(--line);border-radius:18px;background:var(--panel);overflow:hidden}
.dstats div{padding:16px 20px;border-right:1px solid var(--line);min-width:0}.dstats div:last-child{border-right:0}
.dstats small{display:block;color:var(--muted);font:700 .7rem var(--display);letter-spacing:.1em}.dstats b{font:700 clamp(1.5rem,3vw,2.2rem)/1.2 var(--display)}.dstats b i{font-size:.8rem;font-style:normal;color:var(--muted);font-weight:500}
@media(max-width:700px){.dstats{grid-template-columns:repeat(2,minmax(0,1fr))}.dstats div:nth-child(2){border-right:0}.dstats div:nth-child(-n+2){border-bottom:1px solid var(--line)}}
.dinfo{border:1px solid var(--line);border-radius:18px;background:var(--panel);padding:6px 20px;margin:18px 0}
.dinfo p{display:flex;justify-content:space-between;gap:16px;margin:0;padding:13px 0;border-bottom:1px solid var(--line)}.dinfo p:last-child{border-bottom:0}.dinfo span{color:var(--muted)}.dinfo b{text-align:right;min-width:0;overflow-wrap:anywhere}

/* ---------- build 18: one new look, in Light and Dark ---------- */
html[data-skin]{--display:'Fraunces',Georgia,'Times New Roman',serif;--red:var(--btn);--grad:linear-gradient(var(--btn),var(--btn));--link:var(--ink);--on:var(--btnink);--glow:transparent;--gs:none;--soft:var(--softc);--muted:var(--mutedc)}
html[data-skin=paper]{color-scheme:light;--bg:#f3f2ee;--surf:#ffffff;--panel:#fbfaf7;--ink:#16150f;--ink2:#5b5952;--mutedc:#6c6a62;--line:#e2dfd6;--line2:#d9d6cc;--softc:#ebe9e2;--btn:#111111;--btnink:#ffffff;--cyan:#444;--cream:#222;--gold:#a15c07}
html[data-skin=dark]{color-scheme:dark;--bg:#0f0f0e;--surf:#1b1b19;--panel:#161614;--ink:#f1efe8;--ink2:#b9b6ab;--mutedc:#9a978c;--line:#2b2b28;--line2:#3b3b36;--softc:#242422;--btn:#f1efe8;--btnink:#111111;--cyan:#cfcfc8;--cream:#ddd;--gold:#e9b457}
html[data-skin] body{--red:var(--btn)!important;--grad:linear-gradient(var(--btn),var(--btn))!important;--link:var(--ink)!important;--soft:var(--softc)!important;--glow:transparent!important;--on:var(--btnink)!important;background:var(--bg)!important;color:var(--ink);font-family:'DM Sans',Inter,system-ui,sans-serif;padding-top:0;padding-bottom:104px}
html[data-skin] h1,html[data-skin] h2,html[data-skin] h3,html[data-skin] .brand{color:var(--ink)}
html[data-skin] h1,html[data-skin] h2{font-family:var(--display);font-weight:700;letter-spacing:-.02em}
html[data-skin] a{color:var(--ink)}
/* header */
html[data-skin] header{position:sticky;top:0;left:auto;transform:none;width:100%;margin:0;border:0;border-bottom:1px solid var(--line);border-radius:0;background:color-mix(in srgb,var(--bg) 94%,transparent);box-shadow:none;padding:12px clamp(16px,3vw,48px);flex-wrap:nowrap}
html[data-skin] .brand{display:flex;align-items:center;gap:10px;font-size:1.45rem;letter-spacing:-.03em}
html[data-skin] .pmark{display:grid;place-items:center;width:38px;height:38px;background:transparent;color:#111;flex:none}html[data-skin=dark] .pmark{color:#f1efe8}html[data-skin] .pmark svg{width:34px;height:34px}
html[data-skin] .pname{display:inline;font-family:var(--display);font-weight:700}html[data-skin] .pname i{font-weight:500}
html[data-skin] .oldname{display:none}
html[data-skin] .ptoggle{display:flex;gap:2px;background:var(--softc);border:1px solid var(--line);border-radius:30px;padding:4px;margin-left:auto}
html[data-skin] .ptoggle a{padding:9px 18px;border-radius:30px;font-weight:700;font-size:.92rem;color:var(--muted);text-decoration:none}
html[data-skin] .ptoggle a.on{background:var(--btn);color:var(--btnink)}
html[data-skin] .hright{margin-left:6px}
html[data-skin] .hicon{background:var(--surf);border:1px solid var(--line);color:var(--ink)}html[data-skin] .hicon:hover{background:var(--softc)}
html[data-skin] .signin{background:var(--btn);color:var(--btnink)}
html[data-skin] .authlinks a{color:var(--ink)}
@media(max-width:640px){html[data-skin] .hright .hicon{display:none!important}html[data-skin] .hright .hicon[aria-label="My profile"]{display:grid!important}html[data-skin] .pname{font-size:1.2rem}html[data-skin] .ptoggle a{padding:8px 13px;font-size:.85rem}html[data-skin] .authlinks{display:none}}
@media(max-width:400px){html[data-skin] .hright{display:none}}
/* intro */
html[data-skin] .intro{display:block;max-width:760px;margin:clamp(28px,6vw,64px) 0 34px}
html[data-skin] .intro .pill{display:inline-flex;align-items:center;gap:9px;border:1px solid var(--line);background:var(--panel);border-radius:30px;padding:9px 16px;font:700 .74rem var(--display);font-family:'DM Sans',sans-serif;letter-spacing:.12em;color:var(--muted);margin:0 0 22px}
html[data-skin] .intro .pill i{width:11px;height:11px;border-radius:50%;background:var(--btn);box-shadow:0 0 0 3px var(--line)}
html[data-skin] .intro h1{font-size:clamp(2.6rem,7vw,5rem);line-height:1.02;margin:0 0 20px;letter-spacing:-.035em}
html[data-skin] .intro h1 em{color:var(--muted);font-weight:500}
html[data-skin] .intro .lede{font-size:clamp(1rem,1.6vw,1.15rem);color:var(--ink2);max-width:600px;margin:0 0 26px}
html[data-skin] .isearch{display:flex;align-items:center;gap:8px;background:var(--surf);border:1px solid var(--line);border-radius:20px;padding:10px 10px 10px 18px;box-shadow:0 12px 36px #1a190f12}
html[data-skin] .isearch span{color:var(--muted);display:flex}html[data-skin] .isearch .ic{width:20px;height:20px}
html[data-skin] .isearch input{flex:1;min-width:0;background:transparent;border:0;color:var(--ink);font-size:16px;padding:10px 4px;outline:none}
html[data-skin] .isearch .clr{width:34px;height:34px;min-height:34px;padding:0;border-radius:50%;background:var(--softc);color:var(--ink2);font-size:1.2rem;line-height:1}
html[data-skin] .isearch button:last-child{padding:14px 26px;border-radius:14px}
html[data-skin] .try{display:flex;gap:9px;flex-wrap:wrap;align-items:center;color:var(--muted);margin:16px 0 0;font-size:.9rem}
html[data-skin] .try a{border:1px solid var(--line);background:var(--surf);border-radius:30px;padding:8px 16px;font-weight:600;font-size:.84rem;text-decoration:none}
html[data-skin] .try a:hover{background:var(--btn);color:var(--btnink)}
html[data-skin] .istats{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin-top:34px;padding-top:26px;border-top:1px solid var(--line)}
html[data-skin] .istats b{display:block;font:700 clamp(1.8rem,4.5vw,2.8rem)/1.1 var(--display)}html[data-skin] .istats span{color:var(--muted);font-size:.85rem}
html[data-skin] .findbar,html[data-skin] .statrow{display:none}
/* hero slider becomes a rounded feature card */
html[data-skin] .hero2{width:auto;margin:0 0 30px;border-radius:26px;border:1px solid var(--line);min-height:clamp(440px,60vh,600px);box-shadow:0 24px 60px #1a190f22;background:#1b1b1b}
html[data-skin] .slide-bg{background:linear-gradient(0deg,#000d 0,#0007 38%,#0000 70%),linear-gradient(90deg,#000b 0,#0005 45%,#0000 80%),var(--bgimg) center/cover}
html[data-skin] .slide h1,html[data-skin] .slide .syn,html[data-skin] .slide .native{color:#fff}
html[data-skin] .slide .btn.grad{background:#fff;color:#111}
html[data-skin] .slide .btn.ghost{background:#ffffff22;color:#fff;border-color:#ffffff44}
html[data-skin] .harrow{background:#ffffffcc;color:#111;border:0}
html[data-skin] .seg.on{background:#ffffff55}html[data-skin] .seg i{background:#fff}
html[data-skin] .hc{background:#ffffff22;color:#fff;border-color:#ffffff40}
html[data-skin] .hc.gold{color:#ffd88a;border-color:#ffd88a88;background:#00000055}
html[data-skin] .hposter{box-shadow:0 20px 50px #0008}
@media(max-width:700px){html[data-skin] .hero2{min-height:620px}html[data-skin] .slide-body{padding-bottom:110px}html[data-skin] .hero-ctrl{bottom:70px}}
/* sections, cards, chips, panels */
html[data-skin] .sec{margin:58px 0}
html[data-skin] .sec-head h2::before{display:none}
html[data-skin] .eyebrow-s{color:var(--muted);font-family:'DM Sans',sans-serif}html[data-skin] .eyebrow-s .num{color:var(--ink)}
html[data-skin] .eyebrow-s .tag{border-color:var(--line2);color:var(--muted)}
html[data-skin] .more{color:var(--ink);text-decoration:underline;text-underline-offset:3px}
html[data-skin] .card h3,html[data-skin] .tcard b{color:var(--ink);font-family:'DM Sans',sans-serif;font-weight:700}
html[data-skin] .card,html[data-skin] .panel,html[data-skin] .aircard,html[data-skin] .ncard,html[data-skin] .filters,html[data-skin] .wl-card{background:var(--panel);border:1px solid var(--line);box-shadow:0 1px 0 #ffffff12 inset,0 8px 24px #1a190f0d}
html[data-skin] .card:hover,html[data-skin] .ncard:hover,html[data-skin] .aircard:hover{box-shadow:0 18px 44px #1a190f26;border-color:var(--line2)}
html[data-skin] .card .pic{border-radius:14px 14px 0 0}
html[data-skin] .card small,html[data-skin] .muted,html[data-skin] small{color:var(--muted)}
html[data-skin] .chip{background:var(--surf);color:var(--ink2);border-color:var(--line)}
html[data-skin] .chip.on,html[data-skin] .chip:hover{background:var(--btn);color:var(--btnink);border-color:var(--btn);box-shadow:none;text-decoration:none}
html[data-skin] .badge{border-color:var(--line2);color:var(--ink2);background:var(--surf)}
html[data-skin] input,html[data-skin] textarea,html[data-skin] select{background:var(--surf);color:var(--ink);border-color:var(--line2)}
html[data-skin] .fgrid select{background:var(--surf);color:var(--ink);border-color:var(--line2)}
html[data-skin] button,html[data-skin] .btn{background:var(--btn);color:var(--btnink);border-radius:30px}
html[data-skin] button.secondary,html[data-skin] .btn.secondary,html[data-skin] .btn.ghost,html[data-skin] .secondary{background:var(--surf);color:var(--ink);border:1px solid var(--line2)}
html[data-skin] .flash{background:var(--surf);border:1px solid var(--line)}
html[data-skin] footer{background:transparent;color:var(--muted);border-top:1px solid var(--line)}html[data-skin] footer a{color:var(--ink2)}
html[data-skin] .socials a{background:var(--surf);color:var(--ink);border-color:var(--line)}
html[data-skin] .socials a:hover{color:#fff}
html[data-skin] .ownerbadge{background:var(--btn);color:var(--btnink)}
html[data-skin] .statrow div,html[data-skin] .dstats,html[data-skin] .dinfo{background:var(--panel)}
html[data-skin] .ncard .nimg{background:var(--softc);color:var(--ink)}html[data-skin] .nbody h3 a{color:var(--ink)}html[data-skin] .nbody p{color:var(--ink2)}html[data-skin] .nsrc b{color:var(--ink)}
html[data-skin] .rt b,html[data-skin] .ab h3{color:var(--ink)}
html[data-skin] .syn,html[data-skin] .lede{color:var(--ink2)}
html[data-skin] .slide .syn{color:#e9e7e0}
/* menu + bottom bar */
html[data-skin] .bnav{background:color-mix(in srgb,var(--surf) 93%,transparent);border-color:var(--line);box-shadow:0 14px 40px #1a190f26}
html[data-skin] .bnav a,html[data-skin] .bnav button{color:var(--muted);background:transparent;border-radius:15px}
html[data-skin] .bnav a.on,html[data-skin] body.menu-open #bnavMenu{background:var(--btn);color:var(--btnink);border-color:var(--btn)}
html[data-skin] .drawer{background:color-mix(in srgb,var(--surf) 96%,transparent)!important;border-color:var(--line);box-shadow:0 24px 70px #1a190f40}
html[data-skin] .mhead,html[data-skin] .msec{color:var(--muted)}html[data-skin] .msec::after{border-color:var(--line)}
html[data-skin] .drawer a.mrow{color:var(--ink)}html[data-skin] .drawer a.mrow:hover{background:var(--bg)}
html[data-skin] .mrow .ic{color:var(--ink)}html[data-skin] .mrow i{color:var(--muted)}
html[data-skin] .mclose{background:var(--softc);color:var(--ink)}
html[data-skin] .scrim{background:#1a190f55!important}
html[data-skin] .skinpick{border-top-color:var(--line);color:var(--muted)}
html[data-skin] .searchpanel{background:color-mix(in srgb,var(--surf) 96%,transparent);color:var(--ink)}
/* detail page */
html[data-skin] .hero{position:relative;display:flex;flex-wrap:wrap;align-items:flex-start;gap:22px 30px;padding:clamp(150px,22vw,230px) 0 0;margin-top:0}
html[data-skin] .hbanner{display:block;position:absolute;left:calc(50% - 50vw);right:calc(50% - 50vw);top:-30px;height:clamp(240px,34vw,380px);background-size:cover;background-position:center;-webkit-mask-image:linear-gradient(#000 40%,transparent);mask-image:linear-gradient(#000 40%,transparent);z-index:0}
html[data-skin] .hero>img{margin-top:-70px;position:relative;z-index:1;flex:none;width:clamp(120px,16vw,190px);border-radius:16px;border:4px solid var(--surf);box-shadow:0 14px 36px #1a190f33}
html[data-skin] .hero>div:not(.hbanner){position:relative;z-index:1;flex:1 1 320px;min-width:0}
html[data-skin] .hero h1{text-transform:uppercase;font-size:clamp(2rem,6vw,3.6rem);letter-spacing:-.02em}
html[data-skin] .hero p{color:var(--ink2)}
html[data-skin] .bnav a,html[data-skin] .bnav button,html[data-skin] .chip,html[data-skin] .try a,html[data-skin] .skinpick,html[data-skin] .mhead,html[data-skin] .msec{font-family:'DM Sans',sans-serif}
@media(min-width:760px){html[data-skin] .hero{padding-top:clamp(120px,16vw,200px)}}
html[data-skin] .ltab{background:var(--surf);color:var(--ink2);border-color:var(--line)}html[data-skin] .ltab.on{background:var(--btn);color:var(--btnink)}
html[data-skin] .relcard{background:var(--panel);border-color:var(--line);color:var(--ink)}
html[data-skin] .pager a{color:var(--ink)}
html[data-skin] .genre-hero h1 em,html[data-skin] h1 em{color:var(--muted);font-weight:500}
html[data-skin] .wl-tab{background:var(--surf);border-color:var(--line);color:var(--ink2)}html[data-skin] .wl-tab.on{background:var(--btn);color:var(--btnink)}
html[data-skin] .wl-pill{background:var(--surf);color:var(--ink2);border-color:var(--line)}html[data-skin] .wl-pill.on{background:var(--btn);color:var(--btnink)}
html[data-skin] .wl-tab b{background:var(--softc);color:var(--ink)}html[data-skin] .wl-tab.on b{background:#ffffff30;color:#fff}
html[data-skin] ::selection{background:var(--btn);color:var(--btnink)}
html[data-skin] .totop{background:var(--btn);color:var(--btnink)}

/* text colours that older rules hard-coded for the dark site */
html[data-skin] .meta b,html[data-skin] .cd b,html[data-skin] .relcard b,html[data-skin] .wl-title,html[data-skin] .qcard blockquote,html[data-skin] .hicon:hover,html[data-skin] .rank b,html[data-skin] .tinfo h3{color:var(--ink)}
html[data-skin] .qcard{background:var(--panel);border-color:var(--line)}
html[data-skin] .qmark{color:var(--ink)}
html[data-skin] .qcard blockquote{font-family:var(--display);font-weight:600}
html[data-skin] .rate,html[data-skin] .gold,html[data-skin] .hl{color:var(--gold)}
html[data-skin] .nav-links a{color:var(--ink2)}
html[data-skin] .tmode{display:grid}
html[data-skin] .tmode{margin-left:auto}html[data-skin] .ptoggle{margin-left:0}html[data-skin] .ptoggle a{white-space:nowrap}
@media(max-width:480px){html[data-skin] .pname{font-size:1.05rem}html[data-skin] .pname .oldname{display:none}html[data-skin] .ptoggle a{padding:8px 12px;font-size:.85rem}html[data-skin] .pmark{width:32px;height:32px}html[data-skin] .pmark svg{width:30px;height:30px}html[data-skin] header{gap:8px}}
/* light / dark switch */
.tmode{display:none;place-items:center;width:38px;height:38px;min-height:38px;padding:0;border-radius:50%;background:var(--surf,#fff);color:var(--ink,#111);border:1px solid var(--line,#ddd);flex:none}
.tmode svg{width:18px;height:18px}.tmode .sun{display:none}
html[data-skin=dark] .tmode .sun{display:block}html[data-skin=dark] .tmode .moon{display:none}
.themepick{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:10px 12px;color:var(--muted);font-weight:600;font-size:.9rem}
.themepick>div{display:flex;gap:4px;background:var(--softc);border:1px solid var(--line);border-radius:30px;padding:3px}
.themepick button{min-height:34px;padding:6px 14px;border-radius:30px;background:transparent;color:var(--ink2);border:0;font:600 .85rem 'DM Sans',sans-serif}
.themepick button.on{background:var(--btn);color:var(--btnink)}
/* cat mark */
.pmark svg{width:24px;height:24px}
/* install button */
.installbtn{display:none}.installbtn.show{display:flex}
@media(max-width:400px){html[data-skin] .tmode{width:34px;height:34px}}
/* ---------- build 19: news thumbnails + article page ---------- */
.nimg{position:relative}.nimg img{position:absolute;inset:0;z-index:1;width:100%;height:100%;object-fit:cover;background:var(--softc,#222)}.nimg span{position:absolute;inset:0;display:grid;place-items:center}
.nimg{aspect-ratio:16/9}
.newsfull{max-width:860px;margin:0 auto}.newsfull h1{font-family:var(--display);font-size:clamp(1.7rem,4.6vw,2.7rem);line-height:1.12;margin:.2em 0 .35em;letter-spacing:-.01em}
.crumb{margin:0 0 14px;font-weight:600}.crumb a{color:var(--ink,inherit)}
.ncover{border-radius:18px;overflow:hidden;aspect-ratio:16/9;background:var(--softc,#222);margin:0 0 18px}.ncover img{width:100%;height:100%;object-fit:cover;display:block}
.nmeta{display:flex;flex-wrap:wrap;gap:6px 16px;color:var(--muted);font-size:.9rem;margin:0 0 14px}.nmeta span+span:before{content:"·";margin-right:16px}
.nlede{font-size:1.15rem;line-height:1.6;font-weight:600;color:var(--ink,inherit)}
.nbodytext p{font-size:1.05rem;line-height:1.75;color:var(--ink2,inherit);margin:0 0 1em;overflow-wrap:anywhere}
.nactions{display:flex;flex-wrap:wrap;gap:10px;margin:22px 0}.nactions .btn{text-decoration:none}
/* ---------- build 19: header on small phones, cat outline in dark ---------- */
html[data-skin] .pname{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}html[data-skin] .brand{min-width:0;flex:0 1 auto}
@media(max-width:430px){html[data-skin] .ptoggle{display:none}html[data-skin] .tmode{margin-left:auto}html[data-skin] .hright{margin-left:8px}}
html[data-skin=dark] .pmark path{stroke:#f1efe8;stroke-width:.9;stroke-linejoin:round}
html[data-skin] a.signin,html[data-skin] .authlinks a.signin{color:var(--btnink)!important;background:var(--btn)}
/* ---------- build 19: keyboard / TV remote focus ---------- */
a:focus-visible,button:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible,summary:focus-visible,[tabindex]:focus-visible{outline:3px solid var(--gold,#e9b457);outline-offset:3px;border-radius:10px}
/* ---------- build 19: phones turned sideways ---------- */
@media(orientation:landscape) and (max-height:520px){body{padding-bottom:72px!important}.bnav{padding:4px 6px;bottom:6px}.bnav a,.bnav button{padding:4px 10px;min-height:44px}.bnav svg{width:18px;height:18px}.bnav span,.bnav small{font-size:.68rem}
  .intro{padding-top:12px}.intro h1{font-size:clamp(1.6rem,5vw,2.2rem)}.slide{min-height:0!important}.hero2{min-height:0}.drawer{max-height:calc(100dvh - 90px);overflow:auto}
  header{position:static!important}}
/* ---------- build 19: tablets ---------- */
@media(min-width:700px) and (max-width:1100px){.ngrid{grid-template-columns:repeat(2,1fr)}.wrap{padding-left:28px;padding-right:28px}}
/* ---------- build 19: TVs and very large screens (zoom keeps every component proportional) ---------- */
@media(min-width:1900px){html{zoom:1.2}html[data-skin] .hbanner{left:calc(50% - 50vw/1.2);right:calc(50% - 50vw/1.2)}}
@media(min-width:2500px){html{zoom:1.6}html[data-skin] .hbanner{left:calc(50% - 50vw/1.6);right:calc(50% - 50vw/1.6)}}
@media(min-width:3400px){html{zoom:2.3}html[data-skin] .hbanner{left:calc(50% - 50vw/2.3);right:calc(50% - 50vw/2.3)}}
@media(min-width:1900px) and (hover:none),(min-width:1900px) and (pointer:none){a,button{min-height:48px}}
img{max-width:100%;height:auto}
@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation-duration:.01ms!important;animation-iteration-count:1!important;transition-duration:.01ms!important;scroll-behavior:auto!important}}
@media print{header,.searchpanel,.drawer,.scrim,.totop,footer{display:none!important}body{background:#fff;color:#000}}
</style>
{{ consent_script() }}
</head><body data-imdb="{{ '1' if imdb_enabled else '0' }}" style="{{ theme_style }}">
<header>
<a class="brand" href="{{ url_for('home') }}"><span class="pmark"><svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M3.600 2.800l5.200 3.400a9.500 9.500 0 0 1 6.400 0l5.200-3.400c.5 2.600.4 5-.3 7.100 1 1.400 1.600 3 1.600 4.700 0 4.300-4 7.200-8.700 7.200S3.300 18.900 3.300 14.600c0-1.700.6-3.300 1.600-4.700-.7-2.100-.8-4.500-.3-7.100z"/><ellipse cx="8.700" cy="13" rx="1.500" ry="1.800" fill="#e9b457"/><ellipse cx="15.300" cy="13" rx="1.500" ry="1.800" fill="#e9b457"/><rect x="8.300" y="11.800" width=".8" height="2.400" rx=".4" fill="#111"/><rect x="14.900" y="11.800" width=".8" height="2.400" rx=".4" fill="#111"/></svg></span><span class="pname">Zenith <i>Verse</i></span><span class="oldname">禅 · <b>ZENITH</b> VERSE</span></a>
<button type="button" class="tmode" aria-label="Switch light or dark mode" title="Light / dark"><svg class="moon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 14.500A8.500 8.500 0 0 1 9.500 4 8.500 8.500 0 1 0 20 14.500z"/></svg><svg class="sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2.500v2M12 19.500v2M2.500 12h2M19.500 12h2M5.200 5.200l1.400 1.400M17.400 17.400l1.400 1.400M5.200 18.800l1.400-1.400M17.400 6.600l1.400-1.400"/></svg></button>
<div class="ptoggle" role="navigation" aria-label="Sections">{% set ep0 = request.endpoint %}<a href="{{ url_for('home') }}" class="{{ 'on' if ep0 != 'watchlist' else '' }}">Discover</a><a href="{{ url_for('watchlist') }}" class="{{ 'on' if ep0 == 'watchlist' else '' }}">My list</a></div>
<nav class="nav-links"><a href="{{ url_for('home') }}">Home</a><a href="{{ url_for('home') }}#trending">Trending</a><a href="{{ url_for('home') }}#top-rated">Top Rated</a><a href="{{ url_for('home') }}#airing">Airing</a><a href="{{ url_for('home') }}#seasons">Seasons</a><a href="{{ url_for('home', audio='hindi') }}">Hindi Dub</a><a href="{{ url_for('home') }}#genres">Genres</a><a href="{{ url_for('random_anime') }}">{{ ico("dice") }} Surprise me</a></nav>
<div class="hright">
<button class="hicon" id="searchBtn" type="button" aria-label="Search anime" title="Search ( / )"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><circle cx="10.5" cy="10.5" r="6.5"/><path d="M20 20l-4.8-4.8"/></svg></button>
{% if session.get('user_id') %}<a class="hicon" href="{{ url_for('watchlist') }}" title="My List" aria-label="My List"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linejoin="round"><path d="M6 3h12v18l-6-4-6 4z"/></svg></a>
<a class="hicon" href="{{ url_for('profile', username=session.get('username')) }}" title="My profile" aria-label="My profile">{% if session.get('avatar') %}<img class="profile-mini" src="{{ url_for('static', filename='uploads/' + session.get('avatar')) }}" alt="">{% else %}<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="4"/><path d="M4.500 20.500c.7-4 3.800-6 7.500-6s6.800 2 7.500 6"/></svg>{% endif %}</a>
<a class="hicon" href="{{ url_for('logout') }}" title="Log out" aria-label="Log out"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 4.500H6.500A2 2 0 0 0 4.500 6.500v11a2 2 0 0 0 2 2H9M15 8l4 4-4 4M19 12H9.500"/></svg></a>
{% else %}<span class="authlinks"><a href="{{ url_for('login') }}">Login</a><a class="signin" href="{{ url_for('register') }}">Sign up</a></span>{% endif %}
<button class="hicon menubtn" id="menuBtn" type="button" aria-label="Open menu" aria-expanded="false" aria-controls="drawer"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="M4 7h16M4 12h16M4 17h16"/></svg></button>
</div>
</header>
<nav class="bnav" aria-label="Main">
{% set ep = request.endpoint %}{% set qa = request.args %}
<a href="{{ url_for('home') }}" class="{{ 'on' if ep=='home' and not qa else '' }}">{{ ico("home") }}<span>Home</span></a>
<a href="{{ url_for('home', cat='popular') }}#discover" class="{{ 'on' if ep=='home' and qa and qa.get('cat')!='airing' else '' }}">{{ ico("film") }}<span>Anime</span></a>
<a href="{{ url_for('home', cat='airing') }}#discover" class="{{ 'on' if qa.get('cat')=='airing' else '' }}">{{ ico("calendar") }}<span>Schedule</span></a>
<a href="{{ url_for('home') }}#community">{{ ico("users") }}<span>Community</span></a>
<button type="button" id="bnavMenu" aria-label="Open menu">{{ ico("menu") }}<span>Menu</span></button>
</nav>
<script>document.getElementById('bnavMenu').addEventListener('click',function(){document.getElementById('menuBtn').click()});</script>
<div class="scrim" id="scrim"></div>
<aside class="drawer" id="drawer" aria-label="Menu"><div class="mhead"><span>{{ ico("menu") }} Explore Zenith Verse</span><button class="mclose" id="menuClose" type="button" aria-label="Close menu">&times;</button></div>
<p class="msec">Your library</p>
{% if session.get('user_id') %}<a class="mrow" href="{{ url_for('watchlist') }}">{{ ico("film") }}<span>My list</span><i>&rsaquo;</i></a>
<a class="mrow" href="{{ url_for('profile', username=session.get('username')) }}">{{ ico("users") }}<span>My profile</span><i>&rsaquo;</i></a>
<a class="mrow" href="{{ url_for('edit_profile') }}">{{ ico("palette") }}<span>Edit profile</span><i>&rsaquo;</i></a>
{% else %}<a class="mrow" href="{{ url_for('login') }}">{{ ico("users") }}<span>Log in</span><i>&rsaquo;</i></a><a class="mrow" href="{{ url_for('register') }}">{{ ico("plus") }}<span>Create free account</span><i>&rsaquo;</i></a>{% endif %}
<p class="msec">Discover</p>
<a class="mrow" href="{{ url_for('home') }}#trending">{{ ico("flame") }}<span>Trending</span><i>&rsaquo;</i></a>
<a class="mrow" href="{{ url_for('home') }}#top-rated">{{ ico("trophy") }}<span>Top rated</span><i>&rsaquo;</i></a>
<a class="mrow" href="{{ url_for('home', cat='airing') }}#discover">{{ ico("signal") }}<span>Airing now</span><i>&rsaquo;</i></a>
<a class="mrow" href="{{ url_for('home') }}#seasons">{{ ico("calendar") }}<span>Seasons</span><i>&rsaquo;</i></a>
<a class="mrow" href="{{ url_for('home', audio='hindi') }}">{{ ico("video") }}<span>Hindi dub</span><i>&rsaquo;</i></a>
<a class="mrow" href="{{ url_for('home') }}#genres">{{ ico("star") }}<span>Genres</span><i>&rsaquo;</i></a>
<a class="mrow" href="{{ url_for('news_page') }}">{{ ico("chat") }}<span>Anime news</span><i>&rsaquo;</i></a>
<a class="mrow" href="{{ url_for('random_anime') }}">{{ ico("dice") }}<span>Surprise me</span><i>&rsaquo;</i></a>
<p class="msec">More</p>
<a class="mrow" href="{{ url_for('feedback') }}">{{ ico("chat") }}<span>Feedback</span><i>&rsaquo;</i></a>
<a class="mrow" href="{{ url_for('about') }}">{{ ico("info") }}<span>About</span><i>&rsaquo;</i></a>
{% if owner_name() %}<a class="mrow" href="{{ url_for('owner_login') }}">{{ ico("shield") }}<span>Owner dashboard</span><i>&rsaquo;</i></a>{% endif %}
{% if session.get('user_id') %}<a class="mrow" href="{{ url_for('logout') }}">{{ ico("menu") }}<span>Log out</span><i>&rsaquo;</i></a>{% endif %}
{% if apk_url() %}<p class="msec">Android app</p><div class="socials"><a href="{{ apk_url() }}" rel="noopener"><span>Download the APK</span></a></div>{% endif %}{% if socials() %}<p class="msec">Follow us</p><div class="socials">{% for n,u in socials() %}<a class="soc-{{ n|lower }}" href="{{ u }}" target="_blank" rel="noopener noreferrer me">{{ social_icon(n) }}<span>{{ n }}</span></a>{% endfor %}</div>{% endif %}
<div class="themepick" role="group" aria-label="Appearance"><span>{{ ico("palette") }} Appearance</span><div><button type="button" data-theme="paper">Light</button><button type="button" data-theme="dark">Dark</button><button type="button" data-theme="auto">Auto</button></div></div>
<button type="button" class="mrow installbtn" id="installBtn">{{ ico("plus") }}<span>Install the app</span><i>&rsaquo;</i></button>
</aside>
<script>(function(){var d=document.documentElement;function cur(){var t=null;try{t=localStorage.getItem("zv_theme")}catch(e){}return t==="paper"||t==="dark"?t:"auto"}
function apply(t){var real=t==="auto"?((window.matchMedia&&matchMedia("(prefers-color-scheme: dark)").matches)?"dark":"paper"):t;d.dataset.skin=real;var m=document.querySelector('meta[name=theme-color]');if(m)m.content=real==="dark"?"#0f0f0e":"#f3f2ee";try{t==="auto"?localStorage.removeItem("zv_theme"):localStorage.setItem("zv_theme",t)}catch(e){}mark()}
function mark(){var c=cur();document.querySelectorAll('.themepick button').forEach(function(b){b.classList.toggle('on',b.dataset.theme===c)})}
mark();document.querySelectorAll('.themepick button').forEach(function(b){b.addEventListener('click',function(){apply(b.dataset.theme)})});
document.querySelectorAll('.tmode').forEach(function(b){b.addEventListener('click',function(){apply(d.dataset.skin==="dark"?"paper":"dark")})});
if(window.matchMedia)matchMedia("(prefers-color-scheme: dark)").addEventListener&&matchMedia("(prefers-color-scheme: dark)").addEventListener("change",function(){if(cur()==="auto")apply("auto")});
var dp=null,ib=document.getElementById('installBtn');window.addEventListener('beforeinstallprompt',function(e){e.preventDefault();dp=e;if(ib)ib.classList.add('show')});
if(ib)ib.addEventListener('click',function(){if(dp){dp.prompt();dp=null;ib.classList.remove('show')}});
if('serviceWorker' in navigator){window.addEventListener('load',function(){navigator.serviceWorker.register('/sw.js').catch(function(){})})}})();</script>
<div class="searchpanel" id="searchPanel"><div class="inner">
<form method="get" action="{{ url_for('home') }}" role="search" autocomplete="off">
<input id="q" name="q" value="{{ request.args.get('q','') }}" placeholder="Search anime titles…" aria-label="Search anime" required maxlength="100">
<button class="iconbtn" aria-label="Search" title="Search"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><circle cx="10.5" cy="10.5" r="6.5"/><path d="M20 20l-4.8-4.8"/></svg></button></form>
<div class="suggest" id="suggest" role="listbox"></div></div>
<button class="closesearch" id="closeSearch" type="button" aria-label="Close search">×</button></div>
<button class="totop" id="toTop" type="button" aria-label="Back to top">&uarr;</button>
<main class="wrap">{% if announcement() %}<div class="flash annc">{% if announcement().link %}<a href="{{ announcement().link }}" target="_blank" rel="noopener noreferrer">{{ announcement().text }}</a>{% else %}{{ announcement().text }}{% endif %}</div>{% endif %}{% with messages=get_flashed_messages() %}{% for m in messages %}<div class="flash">{{ m }}</div>{% endfor %}{% endwith %}{{ content|safe }}</main>
<footer>Zenith Verse · Discover. Track. Review. Connect.<div class="socials" aria-label="Follow us">{% for n,u in socials() %}<a class="soc-{{ n|lower }}" href="{{ u }}" target="_blank" rel="noopener noreferrer me">{{ social_icon(n) }}<span>{{ n }}</span></a>{% endfor %}</div><small>{% if apk_url() %}<a href="{{ apk_url() }}" rel="noopener">Get the Android app</a> · {% endif %}<a href="{{ url_for('about') }}">About</a> · <a href="{{ url_for('privacy') }}">Privacy</a> · <a href="{{ url_for('terms') }}">Terms</a> · <a href="{{ url_for('feedback') }}">Feedback</a>{% if owner_name() %} · <a href="{{ url_for('owner_login') }}">Owner</a>{% endif %} · We do not host video.</small></footer><script>
(function(){
  var q=document.getElementById('q'), box=document.getElementById('suggest');
  if(q&&box){
    var timer, ctl, idx=-1, items=[];
    function esc(t){var d=document.createElement('div');d.textContent=t==null?'':t;return d.innerHTML;}
    function close(){box.classList.remove('open');idx=-1;}
    function render(list){
      items=list;idx=-1;
      if(!list.length){box.innerHTML='<div class="none">No matching anime</div>';}
      else box.innerHTML=list.map(function(a,i){
        return '<a role="option" href="'+esc(a.url)+'" data-i="'+i+'"><img src="'+esc(a.img)+'" alt="" loading="lazy"><span><span class="t">'+esc(a.title)+
        '</span><br><span class="m">'+esc([a.year,a.format,a.score?'★ '+a.score:''].filter(Boolean).join(' · '))+'</span></span></a>';}).join('');
      box.classList.add('open');
    }
    q.addEventListener('input',function(){
      clearTimeout(timer);var v=q.value.trim();
      if(v.length<2){close();return;}
      timer=setTimeout(function(){
        if(ctl)ctl.abort();ctl=new AbortController();
        fetch('/api/suggest?q='+encodeURIComponent(v),{signal:ctl.signal}).then(function(r){return r.json();})
          .then(function(l){if(q.value.trim()===v)render(l);}).catch(function(){});
      },220);
    });
    q.addEventListener('keydown',function(e){
      var links=box.querySelectorAll('a');
      if(e.key==='ArrowDown'||e.key==='ArrowUp'){
        if(!links.length)return;e.preventDefault();
        idx=(idx+(e.key==='ArrowDown'?1:-1)+links.length)%links.length;
        links.forEach(function(l,i){l.classList.toggle('active',i===idx);});
        links[idx].scrollIntoView({block:'nearest'});
      }else if(e.key==='Enter'&&idx>=0&&links[idx]){e.preventDefault();location.href=links[idx].href;}
      else if(e.key==='Escape'){close();}
    });
    q.addEventListener('focus',function(){if(box.innerHTML&&q.value.trim().length>=2)box.classList.add('open');});
    document.addEventListener('click',function(e){if(!box.contains(e.target)&&e.target!==q)close();});
  }
  // Upgrade the score to the real IMDb rating when OMDB_API_KEY is configured.
  window.upgradeImdb=function(root){
    root.querySelectorAll('.rate[data-title]:not([data-done])').forEach(function(el){
      el.dataset.done='1';
      fetch('/api/imdb?title='+encodeURIComponent(el.dataset.title)+'&year='+encodeURIComponent(el.dataset.year||''))
        .then(function(r){return r.json();}).then(function(d){
          if(d&&d.rating){el.classList.add('imdb');el.querySelector('.v').textContent=d.rating;el.querySelector('.src').textContent='IMDb';}
        }).catch(function(){});
    });
  };
  if(document.body.dataset.imdb==='1')window.upgradeImdb(document);
})();
</script>
<script>
(function(){
  // mobile menu, back-to-top, captcha refresh, share
  var mb=document.getElementById('menuBtn'),bd=document.body;
  function menu(o){bd.classList.toggle('menu-open',o);mb.setAttribute('aria-expanded',o?'true':'false');}
  mb.addEventListener('click',function(){menu(!bd.classList.contains('menu-open'));});
  document.getElementById('menuClose').addEventListener('click',function(){menu(false);});
  document.getElementById('scrim').addEventListener('click',function(){menu(false);});
  document.getElementById('drawer').addEventListener('click',function(e){if(e.target.closest('a'))menu(false);});
  document.addEventListener('keydown',function(e){if(e.key==='Escape')menu(false);});
  var tt=document.getElementById('toTop');
  window.addEventListener('scroll',function(){tt.classList.toggle('show',scrollY>700);},{passive:true});
  tt.addEventListener('click',function(){window.scrollTo({top:0,behavior:'smooth'});});
  document.addEventListener('click',function(e){
    var n=e.target.closest('.capnew');
    if(n){var box=n.closest('.captcha');fetch('/captcha/new').then(function(r){return r.json();}).then(function(d){
      if(d&&d.token){box.querySelector('.capimg').innerHTML=d.html;box.querySelector('input[name=captcha_token]').value=d.token;var a=box.querySelector('input[name=captcha_answer]');a.value='';a.focus();}}).catch(function(){});}
    var qb=e.target.closest('[data-quote]');
    if(qb){var qt=document.getElementById('qtext').textContent+' \u2014 Zenith Verse';
      if(navigator.share){navigator.share({text:qt,url:location.origin}).catch(function(){});}
      else if(navigator.clipboard){navigator.clipboard.writeText(qt).then(function(){var o=qb.textContent;qb.textContent='Copied \u2713';setTimeout(function(){qb.textContent=o;},1800);});}}
    var sh=e.target.closest('[data-share]');
    if(sh){var data={title:sh.dataset.title||document.title,url:location.href.split('#')[0]};
      if(navigator.share){navigator.share(data).catch(function(){});}
      else if(navigator.clipboard){navigator.clipboard.writeText(data.url).then(function(){var o=sh.innerHTML;sh.textContent='Link copied \u2713';setTimeout(function(){sh.innerHTML=o;},1800);});}}
  });
  // arrows on sliding rows (mouse users) + show/hide password
  document.querySelectorAll('.rail').forEach(function(r){
    var w=document.createElement('div');w.className='railwrap';r.parentNode.insertBefore(w,r);w.appendChild(r);
    function mk(c,t,l){var b=document.createElement('button');b.type='button';b.className='rarrow '+c;b.innerHTML=t;b.setAttribute('aria-label',l);w.appendChild(b);return b;}
    var L=mk('l','&#8249;','Scroll left'),R=mk('r','&#8250;','Scroll right');
    function upd(){var m=r.scrollWidth-r.clientWidth-4;L.classList.toggle('on',r.scrollLeft>4);R.classList.toggle('on',r.scrollLeft<m);}
    L.addEventListener('click',function(){r.scrollBy({left:-r.clientWidth*.85,behavior:'smooth'});});
    R.addEventListener('click',function(){r.scrollBy({left:r.clientWidth*.85,behavior:'smooth'});});
    r.addEventListener('scroll',upd,{passive:true});window.addEventListener('resize',upd);
    r.querySelectorAll('img').forEach(function(i){i.addEventListener('load',upd);});setTimeout(upd,300);upd();
  });
  var EYE='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
  var EYEOFF='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17.9 17.9A10.4 10.4 0 0 1 12 19C5.6 19 2 12 2 12a18 18 0 0 1 4.1-5M9.9 5.2A9.7 9.7 0 0 1 12 5c6.4 0 10 7 10 7a18 18 0 0 1-2.2 3.2M1 1l22 22M9.9 9.9a3 3 0 0 0 4.2 4.2"/></svg>';
  document.querySelectorAll('input[type=password]').forEach(function(i){
    var w=document.createElement('div');w.className='pwwrap';i.parentNode.insertBefore(w,i);w.appendChild(i);
    var b=document.createElement('button');b.type='button';b.className='pwtoggle';b.innerHTML=EYE;b.setAttribute('aria-label','Show password');w.appendChild(b);
    b.addEventListener('click',function(){var s=i.type==='password';i.type=s?'text':'password';b.innerHTML=s?EYEOFF:EYE;b.setAttribute('aria-label',s?'Hide password':'Show password');});
  });
  // search panel
  var panel=document.getElementById('searchPanel'),sb=document.getElementById('searchBtn'),qq=document.getElementById('q');
  function openS(){panel.classList.add('open');setTimeout(function(){qq.focus();qq.select();},120);}
  function closeS(){panel.classList.remove('open');}
  sb.addEventListener('click',function(){panel.classList.contains('open')?closeS():openS();});
  document.getElementById('closeSearch').addEventListener('click',closeS);
  document.addEventListener('keydown',function(e){
    if(e.key==='/'&&!/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)){e.preventDefault();openS();}
    else if(e.key==='Escape'&&panel.classList.contains('open')){closeS();}
  });
  // hero slider
  var hero=document.getElementById('heroSlider');
  if(hero){
    var slides=[].slice.call(hero.querySelectorAll('.slide')),segs=[].slice.call(hero.querySelectorAll('.seg')),cur=0,timer;
    function show(n){
      cur=(n+slides.length)%slides.length;
      slides.forEach(function(s,i){s.classList.toggle('on',i===cur);});
      segs.forEach(function(g,i){g.classList.remove('on','done');void g.offsetWidth;if(i<cur)g.classList.add('done');if(i===cur)g.classList.add('on');});
      clearTimeout(timer);timer=setTimeout(function(){show(cur+1);},7000);
    }
    segs.forEach(function(g,i){g.addEventListener('click',function(){show(i);});});
    document.getElementById('hPrev').addEventListener('click',function(){show(cur-1);});
    document.getElementById('hNext').addEventListener('click',function(){show(cur+1);});
    hero.addEventListener('mouseenter',function(){hero.classList.add('paused');clearTimeout(timer);});
    hero.addEventListener('mouseleave',function(){hero.classList.remove('paused');show(cur);});
    show(0);
  }
  // live countdowns
  var cds=[].slice.call(document.querySelectorAll('.cd[data-at]'));
  function tick(){
    var now=Date.now()/1000;
    cds.forEach(function(el){
      var t=Math.max(0,Math.floor(+el.dataset.at-now)),p=function(n){return String(n).padStart(2,'0');};
      el.querySelector('.d').textContent=p(Math.floor(t/86400));el.querySelector('.h').textContent=p(Math.floor(t%86400/3600));
      el.querySelector('.m').textContent=p(Math.floor(t%3600/60));el.querySelector('.s').textContent=p(t%60);
    });
  }
  if(cds.length){tick();setInterval(tick,1000);}
})();
</script>
</body></html>
"""

SITE_DESC = "Discover trending anime, check ratings, see Hindi-dub availability and seasons, and keep your own watch list on Zenith Verse."
FORM_POST_RE = re.compile(r'(<form\b[^>]*\bmethod="post"[^>]*>)', re.I)

def page(title, template, theme=None, **context):
    g.page_title = title
    desc = context.pop("desc", None) or SITE_DESC
    og_image = context.pop("og_image", None)
    content = render_template_string(template, **context)
    html = render_template_string(BASE_TEMPLATE, title=title, content=content, imdb_enabled=bool(OMDB_API_KEY), theme_style=theme_css(theme),
                                  desc=desc, og_image=og_image, canonical=request.url_root.rstrip("/") + request.path)
    tok = csrf_token()
    return FORM_POST_RE.sub(lambda m: m.group(1) + '<input type="hidden" name="csrf_token" value="%s">' % tok, html)

@app.template_filter("compact")
def compact_filter(n):
    n = n or 0
    if n >= 1_000_000:
        return "%.1fM" % (n / 1_000_000)
    if n >= 1_000:
        return "%.1fK" % (n / 1_000)
    return str(n)

@app.template_filter("utc")
def utc_filter(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%a, %b %d, %Y, %I:%M %p UTC").replace(" 0", " ")

def card_rating(a):
    """AniList score (0-100) shown on the familiar /10 star scale."""
    return f"{a['averageScore']/10:.1f}" if a.get("averageScore") else None

CARD_TEMPLATE = """{% for a in items %}<a class="card" href="{{ url_for('anime_detail', anime_id=a.id) }}">
  <div class="pic"><img src="{{ a.coverImage.large or a.coverImage.extraLarge }}"{% if a.coverImage.extraLarge and a.coverImage.large %} srcset="{{ a.coverImage.large }} 1x, {{ a.coverImage.extraLarge }} 2x"{% endif %} alt="{{ a.title.english or a.title.romaji }} poster" loading="lazy" decoding="async">
  {% set sc = rating(a) %}{% if has_hindi(a) %}<span class="hchip" title="Hindi dub available">हिन्दी DUB</span>{% endif %}
  <span class="rate" data-title="{{ a.title.english or a.title.romaji }}" data-year="{{ a.seasonYear or '' }}">★ <span class="v">{{ sc or 'N/A' }}</span><small class="src"></small></span>
  <div class="peek">{{ (a.genres or [])[:3]|join(' · ') }}<br>{{ a.format|replace('_',' ') if a.format else '' }}</div></div>
  <div class="info"><h3>{{ a.title.english or a.title.romaji }}</h3>
  <small>{{ season_label(a) }} · {{ a.episodes or '?' }} eps · {{ a.status|replace('_',' ')|title }}</small></div></a>{% endfor %}"""

def cards_html(items):
    return render_template_string(CARD_TEMPLATE, items=items, rating=card_rating)

def browse_args():
    term = request.args.get("q", "").strip()[:100]
    cat = request.args.get("cat", "trending")
    cat = cat if cat in CATEGORIES else "trending"
    genre = request.args.get("genre")
    genre = genre if genre in ALL_GENRES else None
    try:
        pg = max(1, min(int(request.args.get("page", 1)), 200))
    except ValueError:
        pg = 1
    season = request.args.get("season", "").upper()
    season = season if season in SEASONS else None
    try:
        year = int(request.args.get("year", ""))
    except ValueError:
        year = None
    if year is not None and not 1960 <= year <= 2100:
        year = None
    if season and year is None:
        season = None
    return term, cat, genre, pg, season, year

def filter_args():
    """Options picked in the Filters panel. Everything is checked against allow-lists."""
    fmt = request.args.get("format", "").upper()
    status = request.args.get("status", "").upper()
    sort = request.args.get("sort", "").upper()
    try:
        score = int(request.args.get("score", ""))
    except ValueError:
        score = None
    return {"fmt": fmt if fmt in FORMATS else None, "status": status if status in STATUSES else None,
            "sort": sort if sort in SORTS else None, "score": score if score and 1 <= score <= 95 else None}

def hindi_filter(items, genre, year, fa):
    out = []
    for m in items:
        if genre and genre not in TAG_GENRES and genre not in (m.get("genres") or []): continue
        if fa["fmt"] and m.get("format") != fa["fmt"]: continue
        if fa["status"] and m.get("status") != fa["status"]: continue
        if year and m.get("seasonYear") != year: continue
        if fa["score"] and (m.get("averageScore") or 0) < fa["score"]: continue
        out.append(m)
    if fa["sort"] == "SCORE_DESC": out.sort(key=lambda m: m.get("averageScore") or 0, reverse=True)
    elif fa["sort"] == "START_DATE_DESC": out.sort(key=lambda m: m.get("seasonYear") or 0, reverse=True)
    return out

@app.route("/fragment/cards")
def fragment_cards():
    """Next batch of cards for 'See all' infinite scrolling."""
    term, cat, genre, pg, season, year = browse_args()
    try:
        items, has_next = browse_anime(cat, genre, term or None, pg, season=season, year=year, **filter_args())
    except Exception:
        return jsonify(html="", has_next=True, error=True), 502
    return jsonify(html=cards_html(items), has_next=has_next)

def list_view():
    term, cat, genre, _, season, year = browse_args()
    if season and "cat" not in request.args:
        cat = "popular"
    audio = request.args.get("audio") == "hindi" and not term
    fa = filter_args()
    items, has_next, error = [], False, None
    try:
        if audio:
            items, has_next = hindi_filter(hindi_catalog(), genre, year, fa), False
        else:
            items, has_next = browse_anime(cat, genre, term or None, 1, season=season, year=year, **fa)
    except Exception:
        error = "The anime database is busy right now. Please wait a few seconds and refresh the page."
        app.logger.exception("list_view failed")
    season_nav = None
    if audio:
        heading = f"{len(items)} anime with a Hindi dub"
    elif term:
        heading = f"Search results for “{term}”"
    elif season:
        heading = (genre + " · " if genre else "") + f"{SEASONS[season][1]} {year} anime"
        season_nav = {"name": SEASONS[season][1], "icon": SEASONS[season][0], "prev": season_shift(season, year, -1), "next": season_shift(season, year, 1)}
    else:
        bits = [x for x in (genre, FORMATS.get(fa["fmt"]), STATUSES.get(fa["status"]), str(year) if year else None) if x]
        heading = " · ".join(bits + [SORTS[fa["sort"]] if fa["sort"] else CATEGORIES[cat]["label"]]) + " anime"
    if term:
        qd = {"q": term}
    elif season:
        qd = {"cat": cat, "season": season, "year": year}
    else:
        qd = {"cat": cat}
    if audio:
        qd = {"audio": "hindi"}
    if genre and not term and not audio:
        qd["genre"] = genre
    if not term and not audio:
        for k, v in (("format", fa["fmt"]), ("status", fa["status"]), ("sort", fa["sort"]), ("score", fa["score"])):
            if v:
                qd[k] = v
        if year and not season:
            qd["year"] = year
    qs = urlencode(qd)
    active_filters = len([x for x in (genre, fa["fmt"], fa["status"], fa["sort"], fa["score"], year if not season else None, audio) if x])
    years = list(range(datetime.now().year + 1, 1989, -1))
    template = """
    {% macro link() %}{{ url_for('home', **kwargs) }}#discover{% endmacro %}
    {% if audio %}<section class="genre-hero"><p class="eyebrow-s">AUDIO · हिन्दी</p><h1>Hindi <em>dubbed</em> anime</h1>
      <p class="muted">{{ hindi_note }}</p></section>
    {% elif season_nav %}<section class="genre-hero"><p class="eyebrow-s">SEASON</p><h1>{{ season_nav.icon }} {{ season_nav.name }} {{ year }} <em>anime</em></h1>
      <div class="chips"><a class="chip" href="{{ link(season=season_nav.prev[0], year=season_nav.prev[1], genre=genre) }}">← {{ seasons[season_nav.prev[0]][1] }} {{ season_nav.prev[1] }}</a>
        <a class="chip on" href="#discover">{{ season_nav.name }} {{ year }}</a>
        <a class="chip" href="{{ link(season=season_nav.next[0], year=season_nav.next[1], genre=genre) }}">{{ seasons[season_nav.next[0]][1] }} {{ season_nav.next[1] }} →</a>
        <a class="chip" href="{{ url_for('home') }}#seasons">All seasons</a></div></section>
    {% elif genre %}<section class="genre-hero"><p class="eyebrow-s">GENRE</p><h1>{{ genre }} <em>anime</em></h1></section>
    {% else %}<section style="padding:8px 0 0"><p class="eyebrow-s">アニメ · BROWSE</p></section>{% endif %}
    <section id="discover">
      {% if not season_nav and not audio %}<div class="chips" aria-label="Categories">{% for k,c in cats.items() %}<a class="chip {{ 'on' if (not term and cat==k) else '' }}" href="{{ link(cat=k, genre=genre) }}">{{ c.icon }} {{ c.label }}</a>{% endfor %}</div>{% endif %}
      {% if not audio %}<div class="chips genres" aria-label="Genres"><a class="chip {{ '' if genre else 'on' }}" href="{{ link(cat=cat, season=season, year=year) }}">All genres</a>
        {% for g in genres %}<a class="chip {{ 'on' if genre==g else '' }}" href="{{ link(cat=cat, genre=g, season=season, year=year) }}">{{ g }}</a>{% endfor %}</div>{% endif %}
      <details class="filters" {{ 'open' if active_filters else '' }}><summary>&#9881; Filters{% if active_filters %} <b>{{ active_filters }}</b>{% endif %}</summary>
        <form method="get" action="{{ url_for('home') }}#discover" class="fgrid" id="filterForm">
          {% if 'cat' in request.args %}<input type="hidden" name="cat" value="{{ cat }}">{% endif %}
          <label>Genre<select name="genre"><option value="">Any genre</option>{% for g in genres %}<option value="{{ g }}" {{ 'selected' if genre==g else '' }}>{{ g }}</option>{% endfor %}</select></label>
          <label>Type<select name="format"><option value="">Any type</option>{% for k,v in formats.items() %}<option value="{{ k }}" {{ 'selected' if fa.fmt==k else '' }}>{{ v }}</option>{% endfor %}</select></label>
          <label>Status<select name="status"><option value="">Any status</option>{% for k,v in statuses.items() %}<option value="{{ k }}" {{ 'selected' if fa.status==k else '' }}>{{ v }}</option>{% endfor %}</select></label>
          <label>Year<select name="year"><option value="">Any year</option>{% for y in years %}<option value="{{ y }}" {{ 'selected' if year==y and not season else '' }}>{{ y }}</option>{% endfor %}</select></label>
          <label>Sort by<select name="sort"><option value="">Default</option>{% for k,v in sorts.items() %}<option value="{{ k }}" {{ 'selected' if fa.sort==k else '' }}>{{ v }}</option>{% endfor %}</select></label>
          <label>Minimum score<select name="score"><option value="">Any score</option>{% for n in (60,70,75,80,85) %}<option value="{{ n }}" {{ 'selected' if fa.score==n else '' }}>{{ n/10 }}+ / 10</option>{% endfor %}</select></label>
          <label class="chk"><input type="checkbox" name="audio" value="hindi" {{ 'checked' if audio else '' }}> Hindi dub only</label>
          <div class="factions"><button>Show anime</button><a class="btn secondary" href="{{ url_for('home') }}#discover">Reset</a></div>
        </form>
        <script>(function(){var f=document.getElementById('filterForm');if(f)f.addEventListener('change',function(){f.submit();});})();</script>
      </details>
      {% if error %}<div class="flash">{{ error }}</div>{% endif %}
      <div style="display:flex;justify-content:space-between;align-items:end;gap:10px;flex-wrap:wrap"><h2>{{ heading }}</h2>{% if term %}<a href="{{ url_for('home') }}">Clear search</a>{% endif %}</div>
      {% if items %}<div class="grid" id="grid" data-more="{{ '1' if has_next else '0' }}" data-qs="{{ qs }}">{{ cards|safe }}</div>
        {{ ad() }}
        <button class="loadmore" id="more" type="button" {{ '' if has_next else 'hidden' }}>Load more</button>
        <p id="endmsg" {{ 'hidden' if has_next else '' }}>That's everything for now ✦</p>
        <script>
        (function(){var grid=document.getElementById('grid'),btn=document.getElementById('more'),end=document.getElementById('endmsg');
          var page=1,loading=false,done=grid.dataset.more!=='1',qs=grid.dataset.qs;
          function load(){if(loading||done)return;loading=true;btn.textContent='Loading…';
            fetch('/fragment/cards?'+qs+'&page='+(page+1)).then(function(r){return r.json();}).then(function(d){
              page++;grid.insertAdjacentHTML('beforeend',d.html);done=!d.has_next||!d.html.trim();
              btn.hidden=done;end.hidden=!done;btn.textContent='Load more';loading=false;
              if(document.body.dataset.imdb==='1'&&window.upgradeImdb)window.upgradeImdb(grid);
            }).catch(function(){loading=false;btn.textContent='Retry loading';});}
          btn.addEventListener('click',load);
          if('IntersectionObserver' in window){new IntersectionObserver(function(e){if(e[0].isIntersecting)load();},{rootMargin:'700px'}).observe(btn);}
        })();
        </script>
      {% elif not error %}<p class="muted">No results found.</p>{% endif %}
    </section>
    """
    return page(heading, template, theme=genre, term=term, items=items, error=error, cat=cat, genre=genre,
                has_next=has_next, heading=heading, cats=CATEGORIES, genres=active_genres(), qs=qs, cards=cards_html(items),
                season=season, year=year, season_nav=season_nav, seasons=SEASONS, audio=audio, fa=fa, formats=FORMATS, statuses=STATUSES, sorts=SORTS, years=years, active_filters=active_filters, hindi_note=hindi_registry().get('note', ''))

HOME_TEMPLATE = r"""
{% macro head(num, eyebrow, badge=None) %}<p class="eyebrow-s"><span class="num">{{ num }}</span>{{ eyebrow }}{% if badge %}<span class="tag">{{ badge }}</span>{% endif %}</p>{% endmacro %}
{% macro unavailable(name) %}<div class="flash">{{ name }} could not load right now. Please refresh in a moment.</div>{% endmacro %}

{% if hero %}
<section class="intro" aria-label="Welcome">
  <p class="pill"><i></i> YOUR ANIME DISCOVERY JOURNAL</p>
  <h1>Find stories<br>that <em>stay with you.</em></h1>
  <p class="lede">Search thousands of anime, see what everyone is watching, and keep every title you want to remember in one calm place.</p>
  <form action="{{ url_for('home') }}" method="get" role="search" class="isearch"><span>{{ ico("search") }}</span><input id="introQ" name="q" type="search" placeholder="Search anime, genres, studios..." maxlength="80" aria-label="Search anime" autocomplete="off"><button type="button" class="clr" id="introClr" aria-label="Clear" hidden>&times;</button><button>Search</button></form>
  <p class="try">Try {% for m in hero[:3] %}<a href="{{ url_for('home', q=m._title) }}">{{ m._title|truncate(18, True, '…') }}</a>{% endfor %}</p>
  <div class="istats">{% for n,v in site_stats()[:3] %}<div><b>{{ v|compact }}</b><span>{{ n }}</span></div>{% endfor %}</div>
  <script>(function(){var i=document.getElementById('introQ'),c=document.getElementById('introClr');if(!i)return;function t(){c.hidden=!i.value}i.addEventListener('input',t);c.addEventListener('click',function(){i.value='';t();i.focus()});})();</script>
</section>
<section class="hero2" id="heroSlider" aria-roledescription="carousel">
  {% for m in hero %}
  <article class="slide {{ 'on' if loop.first else '' }}" style="--bgimg:url('{{ m.bannerImage or m.coverImage.extraLarge }}')">
    <div class="slide-bg"></div>
    <a class="hposter" href="{{ url_for('anime_detail', anime_id=m.id) }}" tabindex="-1" aria-hidden="true"><img src="{{ m.coverImage.extraLarge or m.coverImage.large }}" alt="" loading="eager" decoding="async"></a>
    <div class="slide-body">
      {% if m.title.native %}<p class="native">{{ m.title.native }}</p>{% endif %}
      <h1>{{ m._title }}</h1>
      <p class="hchips"><span class="hc gold">&#9733; {{ '%.1f'|format(m.averageScore/10) if m.averageScore else 'N/A' }}</span>
        {% if m.seasonYear %}<span class="hc">{{ ico("calendar") }} {{ m.seasonYear }}</span>{% endif %}
        {% if m.format %}<span class="hc">{{ m.format|replace('_',' ') }}</span>{% endif %}
        {% if m.episodes %}<span class="hc">{{ m.episodes }} episodes</span>{% endif %}
        {% for g in (m.genres or [])[:2] %}<span class="hc">{{ g }}</span>{% endfor %}</p>
      <p class="syn">{{ (m.description or 'Synopsis unavailable.')|striptags|truncate(220) }}</p>
      <div class="cta">
        {% if m._trailer %}<a class="btn grad" href="{{ m._trailer }}" target="_blank" rel="noopener noreferrer">{{ ico("playfill") }} Trailer</a>
        {% else %}<a class="btn grad" href="{{ url_for('anime_detail', anime_id=m.id) }}">{{ ico("playfill") }} Open</a>{% endif %}
        <a class="btn ghost" href="{{ url_for('anime_detail', anime_id=m.id) }}">{{ ico("info") }} Details</a>
        {% if session.get('user_id') %}<form method="post" action="{{ url_for('toggle_watchlist', anime_id=m.id) }}" style="display:inline"><input type="hidden" name="title" value="{{ m._title }}"><button class="btn ghost">{{ ico("plus") }} My list</button></form>
        {% else %}<a class="btn ghost" href="{{ url_for('login') }}">{{ ico("plus") }} My list</a>{% endif %}
      </div>
    </div>
  </article>{% endfor %}
  <button class="harrow l" id="hPrev" aria-label="Previous">&lsaquo;</button><button class="harrow r" id="hNext" aria-label="Next">&rsaquo;</button>
  <div class="hero-ctrl"><div class="segs">{% for m in hero %}<button class="seg {{ 'on' if loop.first else '' }}" aria-label="Show slide {{ loop.index }}"><i></i></button>{% endfor %}</div></div>
</section>
<section class="findbar"><form action="{{ url_for('home') }}" method="get" role="search"><span>{{ ico("search") }}</span><input name="q" type="search" placeholder="Search anime, genres, studios..." maxlength="80" aria-label="Search anime"><button>Search</button></form></section>
<section class="statrow" aria-label="Site numbers">{% for n,v in site_stats() %}<div><b>{{ v|compact }}</b><span>{{ n }}</span></div>{% endfor %}</section>
{% endif %}

<section class="sec quote" id="quote"><div class="qcard"><div class="qmark">&ldquo;</div><div class="qbody"><p class="eyebrow-s" style="margin:0 0 6px">TODAY&rsquo;S QUOTE</p><blockquote id="qtext">{{ today_quote() }}</blockquote></div>
  <div class="qact"><button type="button" class="secondary" data-quote aria-label="Share today's quote">Share</button></div></div></section>
<section class="sec" id="trending">
  {{ head('01', 'TRENDING NOW') }}
  <div class="sec-head"><h2>What the universe is <em>watching</em></h2><a class="more" href="{{ url_for('home', cat='trending') }}">See all ↗</a></div>
  {% if trending %}<div class="rail">
    {% for m in trending %}<a class="tcard" href="{{ url_for('anime_detail', anime_id=m.id) }}">
      <div class="tpic"><img src="{{ m.coverImage.extraLarge or m.coverImage.large }}" alt="{{ m._title }} poster" loading="lazy">
        <span class="rate">★ <span class="v">{{ '%.1f'|format(m.averageScore/10) if m.averageScore else 'N/A' }}</span></span>
        {% if has_hindi(m) %}<span class="hchip">हिन्दी DUB</span>{% endif %}{% if m.status=='RELEASING' %}<span class="airchip">● AIRING</span>{% endif %}
        <div class="tpeek"><p>{{ (m.description or '')|striptags|truncate(120) }}</p>
          <small>▷ {{ m.episodes or '?' }} eps · {{ m.format|replace('_',' ') if m.format else 'ANIME' }} · {{ (m.status or '')|replace('_',' ')|title }}</small></div></div>
      <div class="tinfo"><h3>{{ m._title }}</h3><small>{{ season_label(m) }} · {{ (m.genres or [])[:1]|join }}<span class="pop">{{ ico("flame") }} {{ m.popularity|compact }}</span></small></div></a>{% endfor %}
  </div>{% else %}{{ unavailable('Trending anime') }}{% endif %}
</section>
{{ ad() }}

<section class="sec" id="top-rated">
  {{ head('02', 'TOP RATED', 'LIVE RANKING') }}
  <div class="sec-head"><h2>The all-time <em>hall of fame</em></h2><a class="more" href="{{ url_for('home', cat='top') }}">Full ranking ↗</a></div>
  <p class="muted sub">Ranked by average score.</p>
  {% if top %}<div class="ranking">
    {% set f = top[0] %}
    <a class="feature" href="{{ url_for('anime_detail', anime_id=f.id) }}" style="--bgimg:url('{{ f.bannerImage or f.coverImage.extraLarge }}')">
      <span class="bignum">1</span>
      <div class="ft"><span class="hl">♛ HIGHEST RATED</span><h3>{{ f._title }}</h3>
        <p class="muted">{{ f.title.native or '' }} · {{ f.seasonYear or '' }} · {{ (f.studios.nodes|map(attribute='name')|first) or '' }}</p>
        <p class="stats"><span class="gold">★ {{ '%.1f'|format(f.averageScore/10) }}</span><span>{{ ico("flame") }} {{ f.popularity|compact }} members</span></p></div></a>
    <ol class="rows">{% for m in top[1:] %}
      <li><a href="{{ url_for('anime_detail', anime_id=m.id) }}"><span class="rk">{{ '%02d'|format(loop.index+1) }}</span>
        <img src="{{ m.coverImage.large }}" alt="" loading="lazy">
        <span class="rt"><b>{{ m._title }}</b><small>{{ m.seasonYear or '' }} · {{ m.format|replace('_',' ') if m.format else '' }} · {{ (m.genres or [])[:2]|join(', ') }}</small>
          <i class="bar"><u style="width:{{ m.averageScore or 0 }}%"></u></i></span>
        <span class="rs"><b class="gold">★ {{ '%.1f'|format(m.averageScore/10) }}</b><small>{{ m.popularity|compact }}</small></span></a></li>{% endfor %}</ol>
  </div>{% else %}{{ unavailable('The ranking') }}{% endif %}
</section>

<section class="sec" id="airing">
  {{ head('03', 'CURRENTLY AIRING') }}
  <div class="sec-head"><h2>On air <em>this week</em></h2><a class="more" href="{{ url_for('home', cat='airing') }}">All airing ↗</a></div>
  <p class="muted sub">Next-episode times are shown in UTC.</p>
  {% if airing %}<div class="airgrid">
    {% for m in airing %}{% set n = m.nextAiringEpisode %}<a class="aircard" href="{{ url_for('anime_detail', anime_id=m.id) }}">
      <img src="{{ m.coverImage.large }}" alt="{{ m._title }} poster" loading="lazy">
      <div class="ab"><span class="live">● AIRING</span><h3>{{ m._title }}</h3>
        <small class="muted">Episode {{ n.episode-1 }} out{% if m.episodes %} · {{ m.episodes }} total{% endif %}</small>
        <small class="when">{{ ico("calendar") }} Ep {{ n.episode }} · {{ n.airingAt|utc }}</small>
        <div class="cd" data-at="{{ n.airingAt }}"><div><b class="d">--</b>DAYS</div><div><b class="h">--</b>HRS</div><div><b class="m">--</b>MIN</div><div><b class="s">--</b>SEC</div></div></div></a>{% endfor %}
  </div>{% else %}{{ unavailable('The airing schedule') }}{% endif %}
</section>

<section class="sec" id="seasons">
  {{ head('04', 'SEASONS') }}
  <div class="sec-head"><h2>Browse by <em>season</em></h2></div>
  <p class="muted sub">Every anime, sorted by the season it first aired in.</p>
  <div class="seasongrid">{% for t in season_tiles %}<a class="stile {{ 'now' if t.now else '' }}" href="{{ url_for('home', season=t.season, year=t.year, cat='popular') }}">
    <span class="si">{{ t.icon }}</span><b>{{ t.name }} {{ t.year }}</b><small>{{ t.tag }}</small></a>{% endfor %}</div>
</section>

<section class="sec" id="hindi">
  {{ head('05', 'HINDI DUBBED', 'हिन्दी') }}
  <div class="sec-head"><h2>Now in <em>Hindi</em></h2><a class="more" href="{{ url_for('home', audio='hindi') }}">All Hindi dubs ↗</a></div>
  <p class="muted sub">Series with an official Hindi dub on Crunchyroll (some seasons only). Open a title to find where to watch.</p>
  {% if hindi %}<div class="rail">
    {% for m in hindi %}<a class="tcard" href="{{ url_for('anime_detail', anime_id=m.id) }}#watch">
      <div class="tpic"><img src="{{ m.coverImage.extraLarge or m.coverImage.large }}" alt="{{ m._title }} poster" loading="lazy">
        <span class="rate">★ <span class="v">{{ '%.1f'|format(m.averageScore/10) if m.averageScore else 'N/A' }}</span></span><span class="hchip">हिन्दी DUB</span>
        <div class="tpeek"><p>{{ (m.description or '')|striptags|truncate(120) }}</p><small>▷ {{ m.episodes or '?' }} eps · {{ m.format|replace('_',' ') if m.format else 'ANIME' }}</small></div></div>
      <div class="tinfo"><h3>{{ m._title }}</h3><small>{{ season_label(m) }} · {{ (m.genres or [])[:1]|join }}</small></div></a>{% endfor %}
  </div>{% else %}{{ unavailable('Hindi dubs') }}{% endif %}
</section>
{{ ad() }}

<section class="sec" id="upcoming">
  {{ head('06', 'UPCOMING') }}
  <div class="sec-head"><h2>Coming to your <em>screens</em></h2><a class="more" href="{{ url_for('home', cat='upcoming') }}">Release calendar ↗</a></div>
  {% if upcoming %}<div class="rail wide">
    {% for m in upcoming %}<a class="ucard" href="{{ url_for('anime_detail', anime_id=m.id) }}">
      <img src="{{ m.coverImage.extraLarge or m.coverImage.large }}" alt="{{ m._title }} poster" loading="lazy"><span class="fmt">{{ m.format|replace('_',' ') if m.format else 'TBA' }}</span>
      <div class="ub"><small class="studio">{{ (m.studios.nodes|map(attribute='name')|first or '')|upper }}</small><h3>{{ m._title }}</h3>
        <small class="muted">{{ ico("calendar") }} {{ m._when }}</small>
        {% if m._epoch %}<div class="cd sm" data-at="{{ m._epoch }}"><div><b class="d">--</b>DAYS</div><div><b class="h">--</b>HRS</div><div><b class="m">--</b>MIN</div><div><b class="s">--</b>SEC</div></div>{% endif %}</div></a>{% endfor %}
  </div>{% else %}{{ unavailable('Upcoming anime') }}{% endif %}
</section>

{{ ad() }}
<section class="sec" id="genres">
  {{ head('07', 'GENRES') }}
  <div class="sec-head"><h2>Choose your <em>dimension</em></h2></div>
  {% if genre_tiles %}<div class="gtiles">
    {% for g in genre_tiles %}<a class="gtile" href="{{ url_for('home', genre=g.name, cat='popular') }}" style="--bgimg:url('{{ g.img or '' }}');--c1:{{ g.c1 }};--c2:{{ g.c2 }}">
      <span class="gn">{{ '%02d'|format(loop.index) }} · EXPLORE ↗</span><b>{{ g.name }}</b></a>{% endfor %}
  </div>{% else %}{{ unavailable('Genres') }}{% endif %}
</section>

<section class="sec" id="studios">
  {{ head('08', 'STUDIOS') }}
  <div class="sec-head"><h2>The minds <em>behind the magic</em></h2></div>
  {% if studios %}<div class="studios">
    {% for st in studios %}<a class="studio-card" href="{{ st.url }}" target="_blank" rel="noopener noreferrer">
      <div><b>{{ st.name }}</b><small class="muted">{{ st.fans|compact }} fans</small></div>
      <span class="stack">{% for c in st.covers %}<img src="{{ c }}" alt="" loading="lazy">{% endfor %}</span></a>{% endfor %}
  </div>{% else %}{{ unavailable('Studios') }}{% endif %}
</section>

{% if news %}<section class="sec" id="news">
  <div class="sec-head"><h2>Anime <em>news</em></h2><a class="more" href="{{ url_for('news_page') }}">All news &#8599;</a></div>
  {{ ncards(news) }}
</section>{% endif %}

<section class="sec" id="community">
  {{ head('09', 'LATEST UPDATES') }}
  <div class="sec-head"><h2>Fresh from the <em>community</em></h2></div>
  {% if recent %}<div class="reviews">
    {% for r in recent %}<a class="panel rv" href="{{ url_for('anime_detail', anime_id=r.anime_id) }}">
      <p class="rvh"><b>{{ r.username }}</b>{{ owner_badge(r.username) }}<span class="gold">★ {{ r.rating }}/10</span></p><h3>{{ r.anime_title }}</h3>
      <p class="muted">{{ r.body|truncate(150) }}</p></a>{% endfor %}
  </div>{% else %}<p class="muted">No reviews yet. <a href="{{ url_for('register') }}">Join</a> and write the first one.</p>{% endif %}
</section>
"""

def season_tiles():
    cs, cy = current_season()
    tiles = []
    for d in range(-2, 4):
        se, ye = season_shift(cs, cy, d)
        tag = {-2: "Earlier", -1: "Last season", 0: "Airing now", 1: "Next season", 2: "Coming soon", 3: "Coming soon"}[d]
        tiles.append({"season": se, "year": ye, "icon": SEASONS[se][0], "name": SEASONS[se][1], "tag": tag, "now": d == 0})
    return tiles

_page_cache = {}

# ---- Anime news -------------------------------------------------------------------
# Headlines come from public news feeds (shown as a short excerpt with a link to the original article and the source's
# name) plus posts the owner writes. Everything is cached; a feed that is down can never slow or break a page.
import html as _html
import xml.etree.ElementTree as _ET
from email.utils import parsedate_to_datetime

# Each source is tried on its own; one being blocked or down never affects the others. Reddit is on PythonAnywhere's free allow-list.
NEWS_FEEDS = [("Anime News Network", "https://www.animenewsnetwork.com/all/rss.xml?ann-edition=w"),
              ("r/animenews", "https://www.reddit.com/r/animenews/.rss?limit=30")]
ADULT_WORDS = re.compile(r"hentai|porn|nsfw|r-?18|18\+|erotic|ecchi|xxx|sex", re.I)
NEWS_TTL = 1800
_news = {"t": 0, "items": None, "busy": False, "status": {}}
NEWS_FILE = ROOT / "instance" / "cache" / "news.json"

def _plain(text, n=190):
    text = _html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + "…"

def _paras(text, limit=4000):
    """Keeps paragraph breaks from feed HTML, strips every tag, returns a list of plain paragraphs."""
    text = re.sub(r"(?i)</p>|<br\s*/?>|</div>|</li>", "\n", text or "")
    text = _html.unescape(re.sub(r"<[^>]+>", " ", text))
    out = [re.sub(r"[ \t\r\f\v]+", " ", p).strip() for p in text.split("\n")]
    out = [p for p in out if len(p) > 1]
    joined, total = [], 0
    for p in out:
        total += len(p)
        if total > limit:
            break
        joined.append(p)
    return joined

def _first_img(html_text):
    m = re.search(r"""<img[^>]+src=["'](https://[^"']+)["']""", html_text or "", re.I)
    return m.group(1) if m else ""

_MEDIA = "{http://search.yahoo.com/mrss/}"
_CONTENT = "{http://purl.org/rss/1.0/modules/content/}"
_DC = "{http://purl.org/dc/elements/1.1/}"

def _feed_image(el, html_text):
    for tag in (_MEDIA + "thumbnail", _MEDIA + "content"):
        for m in el.iter(tag):
            u = m.get("url", "")
            if u.startswith("https://") and len(u) < 400:
                return u
    for m in el.iter("enclosure"):
        if (m.get("type") or "").startswith("image") and (m.get("url") or "").startswith("https://"):
            return m.get("url")
    img = _first_img(html_text)
    return img if len(img) < 400 else ""

def _parse_feed(source, xml_bytes):
    if len(xml_bytes) > 1_500_000 or b"<!DOCTYPE" in xml_bytes[:2000].upper() or b"<!ENTITY" in xml_bytes.upper():
        return []                                           # refuses entity-expansion tricks
    root = _ET.fromstring(xml_bytes)
    A_NS = "{http://www.w3.org/2005/Atom}"
    out = []
    if root.tag.endswith("feed"):                           # Atom (Reddit)
        rows = []
        for e in root.iter(A_NS + "entry"):
            link = ""
            for l in e.findall(A_NS + "link"):
                link = l.get("href", "")
            content = e.findtext(A_NS + "content") or e.findtext(A_NS + "summary") or ""
            au = e.find(A_NS + "author")
            rows.append((e.findtext(A_NS + "title"), link, content, e.findtext(A_NS + "updated") or e.findtext(A_NS + "published"), True,
                         _feed_image(e, _html.unescape(content)), (au.findtext(A_NS + "name") if au is not None else "") or ""))
    else:                                                   # RSS
        rows = []
        for it in root.iter("item"):
            full = it.findtext(_CONTENT + "encoded") or it.findtext("description") or ""
            rows.append((it.findtext("title"), (it.findtext("link") or "").strip(), full, it.findtext("pubDate"), False,
                         _feed_image(it, full), it.findtext(_DC + "creator") or it.findtext("author") or ""))
    for title, link, desc, when, atom, image, author in rows:
        title = _plain(title, 160)
        link = (link or "").strip()
        if not title or not link.startswith("https://") or ADULT_WORDS.search(title) or ADULT_WORDS.search(desc or ""):
            continue
        try:
            ts = datetime.fromisoformat(when.replace("Z", "+00:00")).timestamp() if atom else parsedate_to_datetime(when).timestamp()
        except Exception:
            ts = 0
        summary = "" if atom else _plain(desc)               # Reddit's body is link boilerplate, so only the headline is shown
        body = [] if atom else _paras(desc)
        author = _plain(author.replace("/u/", ""), 60)
        out.append({"key": "f" + hashlib.sha1(link.encode()).hexdigest()[:12], "title": title, "summary": summary, "body": body, "link": link,
                    "source": source, "ts": ts, "own": False, "image": image, "author": author})
        if len(out) >= 24:
            break
    return out

def _refresh_news():
    items = []
    for source, url in NEWS_FEEDS:
        try:
            r = requests.get(url, timeout=6, headers={"User-Agent": "Mozilla/5.0 (compatible; ZenithVerse/1.0; +news headlines)"})
            r.raise_for_status()
            got = _parse_feed(source, r.content)
            items += got
            _news["status"][source] = "OK, %d stories" % len(got)
        except Exception as e:
            _news["status"][source] = "blocked or unavailable (%s)" % str(e)[:90]
            app.logger.warning("news feed %s failed: %s", source, e)
    if items:
        items.sort(key=lambda x: x["ts"], reverse=True)
        _news["items"] = items
        try:
            NEWS_FILE.parent.mkdir(parents=True, exist_ok=True)
            NEWS_FILE.write_text(json.dumps(items))
        except Exception:
            pass
    _news["t"] = time.time()
    _news["busy"] = False

def feed_news(wait=False):
    """Cached headlines. Never blocks a page unless wait=True and nothing at all is saved yet."""
    if _news["items"] is None:
        try:
            _news["items"] = json.loads(NEWS_FILE.read_text())
        except Exception:
            _news["items"] = []
    if time.time() - _news["t"] > NEWS_TTL and not _news["busy"]:
        _news["busy"] = True
        if wait and not _news["items"]:
            _refresh_news()
        else:
            _news["t"] = time.time() - NEWS_TTL + 120          # try again in 2 minutes if this attempt fails
            threading.Thread(target=_refresh_news, daemon=True).start()
    return _news["items"] or []

def own_news(limit=30):
    rows = safe_db(lambda c: c.execute("SELECT id,title,body,link,image,created_at,category FROM news WHERE published=1 ORDER BY id DESC LIMIT ?", (limit,)).fetchall(), [])
    out = []
    for r in rows:
        try:
            ts = datetime.strptime(r["created_at"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
        except Exception:
            ts = 0
        out.append({"id": r["id"], "key": "o%d" % r["id"], "title": r["title"], "summary": _plain(r["body"], 190),
                    "body": [p.strip() for p in r["body"].split("\n") if p.strip()], "link": r["link"] or "",
                    "image": r["image"] or "", "source": "Zenith Verse", "author": "Zenith Verse Team", "ts": ts, "own": True,
                    "category": r["category"] or ""})
    return out

def _anime_name(m):
    t = m.get("title") or {}
    return t.get("english") or t.get("romaji") or "Untitled"

def _anime_pic(m):
    c = m.get("coverImage") or {}
    return m.get("bannerImage") or c.get("extraLarge") or c.get("large") or ""

def auto_news(limit=12):
    """Always-available stories made from the site's own anime data (airing schedule, upcoming, trending), so the news page is never empty
    even when outside news sites are blocked. Each one opens its own article page on this site."""
    out, now = [], time.time()
    name = _anime_name
    try:
        for m in sec_airing():
            n = m["nextAiringEpisode"]
            out.append({"key": "air%d" % m["id"], "title": "Episode %s of %s airs %s" % (n["episode"], name(m), datetime.fromtimestamp(n["airingAt"], timezone.utc).strftime("%b %d")),
                        "summary": "Now airing" + (" · score %.1f/10" % (m["averageScore"] / 10) if m.get("averageScore") else "") + ". Tap to see the countdown and where to watch.",
                        "image": _anime_pic(m), "link": "", "source": "Airing schedule", "ts": now - 600 - len(out), "own": False, "internal": True})
    except Exception:
        pass
    try:
        for m in sec_upcoming()[:4]:
            out.append({"key": "up%d" % m["id"], "title": "%s is coming soon" % name(m), "summary": _plain(m.get("description"), 150),
                        "image": _anime_pic(m), "link": "", "source": "Coming soon", "ts": now - 3600 - len(out), "own": False, "internal": True})
    except Exception:
        pass
    try:
        for m in sec_trending()[:4]:
            out.append({"key": "tr%d" % m["id"], "title": "%s is trending right now" % name(m), "summary": _plain(m.get("description"), 150),
                        "image": _anime_pic(m), "link": "", "source": "Trending", "ts": now - 7200 - len(out), "own": False, "internal": True})
    except Exception:
        pass
    return out[:limit]

_extra_news = {"t": 0, "v": []}

def auto_news_extra():
    """More stories from the anime data itself: trailers, movies and new seasons. Cached 30 minutes; never raises."""
    if _extra_news["v"] and time.time() - _extra_news["t"] < 1800:
        return _extra_news["v"]
    f = "id title { romaji english } bannerImage coverImage { extraLarge large } description(asHtml: false) format status season seasonYear"
    q = """query (%s) {
      tl: Page(page: 1, perPage: 10) { media(%s, sort: [TRENDING_DESC], status_in: [RELEASING, NOT_YET_RELEASED]) { %s trailer { id site } } }
      mvu: Page(page: 1, perPage: 6) { media(%s, format: MOVIE, status: NOT_YET_RELEASED, sort: [POPULARITY_DESC]) { %s } }
      mvn: Page(page: 1, perPage: 4) { media(%s, format: MOVIE, status: FINISHED, sort: [START_DATE_DESC]) { %s } }
      ns: Page(page: 1, perPage: 14) { media(%s, format: TV, status: NOT_YET_RELEASED, sort: [POPULARITY_DESC]) { %s relations { edges { relationType } } } }
    }""" % (BLOCK_DECL, BASE_ARGS, f, BASE_ARGS, f, BASE_ARGS, f, BASE_ARGS, f)
    out, now = [], time.time()
    try:
        d = anilist(q, BLOCK_VARS)
    except Exception:
        return _extra_news["v"]
    def add(kind, m, title, summary, source, age):
        if m["id"] in hidden_ids():
            return
        out.append({"key": "%s%d" % (kind, m["id"]), "title": title, "summary": summary, "image": _anime_pic(m), "link": "", "source": source,
                    "ts": now - age - len(out), "own": False, "internal": True})
    try:
        for m in d["tl"]["media"]:
            t = m.get("trailer") or {}
            if t.get("site") == "youtube" and t.get("id"):
                add("tl", m, "Watch the trailer for %s" % _anime_name(m), _plain(m.get("description"), 150) or "A new trailer is out.", "Trailers", 1800)
        for m in d["mvu"]["media"]:
            add("mv", m, "%s movie is coming" % _anime_name(m), _plain(m.get("description"), 150), "Movies", 5400)
        for m in d["mvn"]["media"]:
            add("mv", m, "%s movie is out now" % _anime_name(m), _plain(m.get("description"), 150), "Movies", 9000)
        for m in d["ns"]["media"]:
            if any(e["relationType"] == "PREQUEL" for e in m["relations"]["edges"]):
                add("ns", m, "%s: a new season is on the way" % _anime_name(m), _plain(m.get("description"), 150), "New seasons", 3600)
    except Exception:
        app.logger.exception("extra news failed (ignored)")
        return _extra_news["v"]
    _extra_news["v"], _extra_news["t"] = out, time.time()
    return out

def _auto_article(key):
    """Builds the full article for a site-generated story from the anime's data."""
    m = re.fullmatch(r"(air|up|tr|tl|mv|ns)(\d{1,9})", key)
    if not m:
        return None
    kind, aid = m.group(1), int(m.group(2))
    try:
        a = get_anime(aid)
    except Exception:
        return None
    name = _anime_name(a)
    facts = []
    if a.get("format"): facts.append(a["format"].replace("_", " "))
    if a.get("episodes"): facts.append("%s episodes" % a["episodes"])
    studio = ((a.get("studios") or {}).get("nodes") or [{}])[0].get("name")
    if studio: facts.append("studio " + studio)
    if a.get("averageScore"): facts.append("community score %.1f/10" % (a["averageScore"] / 10))
    if a.get("genres"): facts.append("genres: " + ", ".join(a["genres"][:4]))
    paras = []
    when = time.time()
    if kind == "air":
        nxt = None
        try:
            for x in sec_airing():
                if x["id"] == aid:
                    nxt = x["nextAiringEpisode"]
        except Exception:
            pass
        if nxt:
            when = nxt["airingAt"]
            paras.append("Episode %s of %s is scheduled to air on %s (UTC). The series is currently airing, so a new episode arrives every week." % (
                nxt["episode"], name, datetime.fromtimestamp(nxt["airingAt"], timezone.utc).strftime("%B %d, %Y")))
        title = "Episode %s of %s airs %s" % (nxt["episode"], name, datetime.fromtimestamp(nxt["airingAt"], timezone.utc).strftime("%b %d")) if nxt else "%s is airing now" % name
    elif kind == "up":
        title = "%s is coming soon" % name
        paras.append("%s has not aired yet. Add it to your list so you do not miss the premiere." % name)
    elif kind == "tl":
        title = "Watch the trailer for %s" % name
        paras.append("The official trailer for %s is on its page. Open the anime to watch it inside the app." % name)
    elif kind == "mv":
        title = "%s: movie news" % name
        paras.append("%s is a movie. Open the page to see its release date, rating and where it streams officially." % name)
    elif kind == "ns":
        title = "%s: a new season is on the way" % name
        paras.append("A new season of %s has been announced. Add it to your list to follow its release." % name)
    else:
        title = "%s is trending right now" % name
        paras.append("%s is one of the most-watched anime at the moment, with %s fans following it." % (name, "{:,}".format(a.get("popularity") or 0)))
    desc = _plain(a.get("description"), 1400)
    if desc:
        paras.append("About the story: " + desc)
    if facts:
        paras.append("Quick facts: " + "; ".join(facts) + ".")
    return {"key": key, "title": title, "summary": _plain(a.get("description"), 160), "body": paras, "image": _anime_pic(a), "link": "", "source": {"tl": "Trailers", "mv": "Movies", "ns": "New seasons", "air": "Airing schedule", "up": "Coming soon", "tr": "Trending"}[kind],
            "author": "Zenith Verse Desk", "ts": when, "own": False, "internal": True, "anime_id": aid}

def find_news(key):
    """One story by key: owner post (o123), feed story (f...), or site-generated story (air/up/tr + anime id)."""
    if key[:1] == "o" and key[1:].isdigit():
        for n in own_news(200):
            if n["key"] == key:
                return n
        return None
    if key[:1] == "f":
        for n in feed_news():
            if n.get("key") == key:
                return n
        return None
    return _auto_article(key)

def all_news(limit, wait=False):
    feed = feed_news(wait)
    for n in feed:                                           # items cached by an older build have no key yet
        if "key" not in n:
            n["key"] = "f" + hashlib.sha1(n["link"].encode()).hexdigest()[:12]
    items = own_news(limit) + feed
    items.sort(key=lambda x: x["ts"], reverse=True)
    if len(items) < limit:
        items += auto_news(limit - len(items))
    return items[:limit]

@app.template_filter("ago")
def ago_filter(ts):
    d = time.time() - (ts or 0)
    if not ts or d < 0: return ""
    for n, u in ((86400, "d"), (3600, "h"), (60, "m")):
        if d >= n: return "%d%s ago" % (d // n, u)
    return "just now"

NEWS_CARDS = """
{% macro ncard(n) %}<article class="ncard"><a class="nimg" href="{{ url_for('news_article', key=n.key) }}" tabindex="-1" aria-hidden="true">{% if n.image %}<img src="{{ n.image }}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" onerror="this.remove()">{% endif %}<span>{{ ico('signal') }}</span></a>
  <div class="nbody"><small class="nsrc"><b>{{ n.source }}</b>{% if n.ts and not n.internal %} · {{ n.ts|ago }}{% endif %}</small>
    <h3><a href="{{ url_for('news_article', key=n.key) }}">{{ n.title }}</a></h3>
    {% if n.summary %}<p>{{ n.summary }}</p>{% endif %}
    <a class="more" href="{{ url_for('news_article', key=n.key) }}">Read story &rsaquo;</a></div></article>{% endmacro %}"""

@app.template_global()
def ncards(items):
    return Markup(render_template_string(NEWS_CARDS + "<div class='ngrid'>{% for n in items %}{{ ncard(n) }}{% endfor %}</div>", items=items))

@app.route("/news")
def news_page():
    cat = request.args.get("cat", "")
    items = news_pool(wait=True)
    if cat in NEWS_CATS:
        items = [n for n in items if cat in news_cats(n)]
    else:
        cat = ""
    items = items[:48]
    return page("Anime news", NEWS_CARDS + """
    <section class="genre-hero"><p class="eyebrow-s">LATEST</p><h1>Anime <em>news</em></h1>
      <p class="muted">Headlines from around the anime world. Tap any story to read it here.</p></section>
    <div class="chips" style="margin-bottom:14px"><a class="chip {{ '' if cat else 'on' }}" href="{{ url_for('news_page') }}">All</a>{% for c in cats %}<a class="chip {{ 'on' if c == cat else '' }}" href="{{ url_for('news_page', cat=c) }}">{{ c }}</a>{% endfor %}</div>
    {% if is_admin() %}<p><a class="btn ghost" href="{{ url_for('admin_news') }}">Manage news posts</a></p>{% endif %}
    {% if False %}<details class="filters"><summary>{{ ico('plus') }} Write a news post</summary>
      <form method="post" action="{{ url_for('news_add') }}" class="fgrid" style="display:block;padding-bottom:16px">
        <label>Title<input name="title" maxlength="140" required></label>
        <label>Story<textarea name="body" maxlength="5000" required></textarea></label>
        <label>Picture link (optional, https)<input name="image" type="url" maxlength="300" placeholder="https://..."></label>
        <label>Source link (optional, https)<input name="link" type="url" maxlength="300" placeholder="https://..."></label>
        <p><button>Publish</button></p></form></details>{% endif %}
    {% if is_admin() %}<p class="muted" style="font-size:.8rem">Feed status (owner only): {% for k,v in status.items() %}<b>{{ k }}</b> — {{ v }}{% if not loop.last %} · {% endif %}{% else %}not checked yet, reload in a minute{% endfor %}</p>{% endif %}
    {% if items %}<div class="ngrid">{% for n in items %}{{ ncard(n) }}{% endfor %}</div>
    {% else %}<div class="panel"><h2>News is taking a break</h2><p class="muted">Headlines could not load right now. Please check again in a few minutes.</p></div>{% endif %}
    """, items=items, status=_news["status"], cat=cat, cats=NEWS_CATS, desc="Latest anime news and updates on Zenith Verse.")

def _https_or_empty(v):
    v = (v or "").strip()
    return v if v.startswith("https://") and len(v) <= 300 else ""

@app.route("/news/add", methods=["POST"])
def news_add():
    if not is_admin():
        abort(404)
    title, body = request.form.get("title", "").strip()[:140], request.form.get("body", "").strip()[:5000]
    if not title or not body:
        flash("A news post needs a title and a story.")
    else:
        with db() as c:
            c.execute("INSERT INTO news(title,body,link,image) VALUES(?,?,?,?)",
                      (title, body, _https_or_empty(request.form.get("link")), _https_or_empty(request.form.get("image"))))
        _page_cache.clear()
        flash("News published.")
    return redirect(url_for("news_page"))

def _fmt_news_date(ts):
    try:
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%B %d, %Y") if ts else ""
    except Exception:
        return ""

@app.route("/news/<key>")
def news_article(key):
    if not re.fullmatch(r"[a-z]{1,3}[0-9a-f]{1,16}", key):
        abort(404)
    n = find_news(key)
    if not n:
        abort(404)
    related = [x for x in all_news(14) if x["key"] != key][:6]
    return page(n["title"], NEWS_CARDS + """
    <article class="newsfull">
      <p class="crumb"><a href="{{ url_for('news_page') }}">&larr; All news</a></p>
      {% if n.image %}<div class="ncover"><img src="{{ n.image }}" alt="" decoding="async" fetchpriority="high" referrerpolicy="no-referrer" onerror="this.parentNode.remove()"></div>{% endif %}
      <p class="eyebrow-s">{{ n.source|upper }}</p>
      <h1>{{ n.title }}</h1>
      <p class="nmeta">{% if date %}<span>{{ date }}</span>{% endif %}{% if n.author %}<span>By {{ n.author }}</span>{% endif %}</p>
      {% if n.summary %}<p class="nlede">{{ n.summary }}</p>{% endif %}
      <div class="nbodytext">{% for para in n.body if para != n.summary %}<p>{{ para }}</p>{% endfor %}</div>
      <p class="nactions">
        {% if n.anime_id %}<a class="btn" href="{{ url_for('anime_detail', anime_id=n.anime_id) }}">Open this anime</a>{% endif %}
        {% if n.link %}<a class="btn ghost" href="{{ n.link }}" target="_blank" rel="noopener noreferrer nofollow">Read the full story on {{ n.source }} &#8599;</a>{% endif %}
        <a class="btn ghost" href="{{ url_for('news_page') }}">Back to news</a></p>
      {% if n.own and is_admin() %}<form method="post" action="{{ url_for('news_delete', post_id=n.id) }}"><button class="secondary">Delete this post</button></form>{% endif %}
    </article>
    {% if related %}<section class="sec"><div class="sh"><h2>More <em>news</em></h2><a href="{{ url_for('news_page') }}">All news &#8599;</a></div>
      <div class="ngrid">{% for x in related %}{{ ncard(x) }}{% endfor %}</div></section>{% endif %}""",
        n=n, date=_fmt_news_date(n.get("ts")), related=related, desc=_plain(n.get("summary") or " ".join(n.get("body") or []), 150), og_image=n.get("image") or None)

@app.route("/news/<int:post_id>/delete", methods=["POST"])
def news_delete(post_id):
    if not is_admin():
        abort(404)
    with db() as c:
        c.execute("DELETE FROM news WHERE id=?", (post_id,))
    _page_cache.clear()
    flash("News post deleted.")
    return redirect(url_for("news_page"))


def anon_cache(ttl=120):
    """Visitors who are not logged in get a saved copy of busy pages for 2 minutes: much faster and far fewer calls to the data source."""
    def deco(fn):
        @wraps(fn)
        def inner(*a, **kw):
            use = request.method == "GET" and not session.get("user_id") and not session.get("_flashes")
            key = request.full_path
            if use:
                hit = _page_cache.get(key)
                if hit and time.time() - hit[0] < ttl:
                    return Response(hit[1], mimetype="text/html")
            out = fn(*a, **kw)
            if use and isinstance(out, str) and 'name="csrf_token"' not in out and "could not load" not in out and "busy right now" not in out:
                if len(_page_cache) > 300:
                    _page_cache.clear()
                _page_cache[key] = (time.time(), out)
            return out
        return inner
    return deco

@app.route("/")
@anon_cache(120)
def home():
    if any(k in request.args for k in ("q", "cat", "genre", "page", "season", "year", "audio", "format", "status", "sort", "score")):
        return list_view()
    sec = home_sections()
    for key in ("trending", "top", "airing", "upcoming", "hindi"):
        for m in sec.get(key) or []:
            m["_title"] = display_title(m)
            m["_trailer"] = trailer_url(m)
            if key == "upcoming":
                m["_when"], m["_epoch"] = upcoming_when(m)
    trending = sec.get("trending") or []
    hero = [m for m in trending if m.get("bannerImage")][:6] or trending[:6]
    if OMDB_API_KEY and hero:
        with ThreadPoolExecutor(max_workers=6) as ex:
            for m, r in zip(hero, ex.map(lambda x: imdb_rating(x["_title"], x.get("seasonYear")), hero)):
                m["_imdb"] = r
    recent = safe_db(lambda conn: conn.execute("""SELECT r.anime_id,r.anime_title,r.rating,r.body,u.username FROM reviews r
        JOIN users u ON u.id=r.user_id ORDER BY r.created_at DESC LIMIT 6""").fetchall(), [])
    return page("Home", HOME_TEMPLATE, hero=hero, trending=sec.get("trending"), top=sec.get("top"),
                airing=sec.get("airing"), upcoming=sec.get("upcoming"), genre_tiles=sec.get("genres"),
                studios=sec.get("studios"), recent=recent, season_tiles=season_tiles(), hindi=sec.get("hindi"),
                news=all_news(6))

# ---- Ads (Google AdSense) ----------------------------------------------------------
# Nothing is shown until you set these (see DEPLOY.md):  ADSENSE_CLIENT="ca-pub-1234567890123456"  ADSENSE_SLOT="1234567890"
ADSENSE_CLIENT = os.environ.get("ADSENSE_CLIENT", "").strip()
ADSENSE_SLOT = os.environ.get("ADSENSE_SLOT", "").strip()
ADS_PREVIEW = os.environ.get("ADS_PREVIEW") == "1"      # grey boxes so you can see where ads will go
CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "").strip()
if not re.fullmatch(r"ca-pub-\d{8,24}", ADSENSE_CLIENT):
    ADSENSE_CLIENT = ""
if not re.fullmatch(r"\d{6,20}", ADSENSE_SLOT):
    ADSENSE_SLOT = ""

@app.template_global()
def ad_script():
    if not ADSENSE_CLIENT:
        return ""
    return Markup('<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=%s" crossorigin="anonymous"></script>' % ADSENSE_CLIENT)

@app.template_global()
def ad():
    """One responsive display-ad slot. Renders nothing unless AdSense is configured (or ADS_PREVIEW=1)."""
    if ADSENSE_CLIENT and ADSENSE_SLOT:
        return Markup('<aside class="adwrap" aria-label="Advertisement"><small>Advertisement</small>'
                      '<ins class="adsbygoogle" style="display:block" data-ad-client="%s" data-ad-slot="%s" '
                      'data-ad-format="auto" data-full-width-responsive="true"></ins>'
                      '<script>(adsbygoogle=window.adsbygoogle||[]).push({});</script></aside>' % (ADSENSE_CLIENT, ADSENSE_SLOT))
    if ADS_PREVIEW:
        return Markup('<aside class="adwrap preview"><small>Advertisement</small><div>Ad space (preview)</div></aside>')
    return ""

@app.route("/ads.txt")
def ads_txt():
    if not ADSENSE_CLIENT:
        abort(404)
    return Response("google.com, %s, DIRECT, f08c47fec0942fa0\n" % ADSENSE_CLIENT.replace("ca-pub-", "pub-"), mimetype="text/plain")

@app.route("/healthz")
def healthz():
    try:
        with db() as conn:
            conn.execute("SELECT 1 FROM users LIMIT 1").fetchone()
        return "ok"
    except Exception:
        app.logger.exception("healthz: database problem")
        return "database problem", 503

@app.route("/privacy")
def privacy():
    contact = ('Contact: <a href="mailto:%s">%s</a>.' % (escape(CONTACT_EMAIL), escape(CONTACT_EMAIL))) if CONTACT_EMAIL else "Contact the site owner to ask about your data."
    return page("Privacy Policy", """<h1>Privacy Policy</h1><div class="panel legal">
    <p class="muted">Last updated: {{ today }}</p>
    <h3>What we store</h3><p>If you create an account we store your username, a hashed (not readable) password, and anything you choose to add: profile bio, avatar, reviews, comments, your anime list and watch links you submit. We do not ask for or store your email address.</p>
    <h3>Cookies</h3><p>We use one essential session cookie to keep you logged in. If advertising is enabled, Google and its partners may also set cookies to show and measure ads.</p>
    <h3>Advertising</h3><p>This site may show ads served by Google AdSense. Google uses cookies to serve ads based on your visits to this and other sites. You can manage or opt out of personalised ads at <a href="https://www.google.com/settings/ads" rel="noopener" target="_blank">google.com/settings/ads</a>. Visitors in the EEA/UK/Switzerland are asked for consent before personalised ads are shown.</p>
    <h3>Third-party services</h3><p>Anime information, posters and ratings come from public anime databases; your browser loads poster images from their servers, and fonts from Google Fonts, so those services can see your IP address. Optional IMDb ratings come from OMDb. If analytics is enabled we also measure visits with our own privacy-friendly counter (no cookies; the visitor code is a daily-rotating hash, never your raw IP) and, optionally, Google Analytics.</p>
    <h3>Streaming links</h3><p>Zenith Verse does not host or stream any video. Links point to third-party licensed services and may change or be unavailable in your country.</p>
    <h3>How long we keep it</h3><p>Account data is kept until you delete your account. Security logs (sign-in problems, owner actions) are kept 90 days and hold only a short one-way hash of an address, never passwords. Reset and verification codes expire within minutes.</p>
    <h3>Deleting your data</h3><p>Use Customize profile, then Delete my account, to remove your account and everything attached to it right away. Our <a href="{{ url_for('terms') }}">Terms of Use</a> explain the rules of the site.</p>
    <h3>Security</h3><p>Passwords are stored hashed, connections use HTTPS, and sign-in attempts are rate limited. To report a security problem, see <a href="/.well-known/security.txt">security.txt</a>.</p>
    <h3>Your choices</h3><p>You can edit your profile and reviews at any time. {{ contact|safe }}</p></div>""",
        today=datetime.now(timezone.utc).strftime("%B %d, %Y"), contact=Markup(contact))

@app.route("/terms")
def terms():
    return page("Terms of Use", """<h1>Terms of Use</h1><div class="panel legal">
    <p class="muted">Last updated: {{ today }}</p>
    <h3>Using Zenith Verse</h3><p>Zenith Verse is a free anime discovery and tracking site and app. By creating an account you agree to these terms and to the <a href="{{ url_for('privacy') }}">Privacy Policy</a>. If you are under 18, please use the service only with the permission of a parent or guardian.</p>
    <h3>Your account</h3><p>Keep your password private and use an email address that belongs to you. You are responsible for what happens on your account. Usernames that copy or imitate the owner or other members may be refused.</p>
    <h3>What you post</h3><p>Reviews, comments, profile text and links must be your own and must not be hateful, harassing, sexual, illegal, spam or misleading. You keep ownership of what you write, and you let us display it on the site. We may remove content or suspend accounts that break these rules.</p>
    <h3>No video hosting</h3><p>We do not host or stream video. Links go to third-party services that have their own terms.</p>
    <h3>Deleting your account</h3><p>You can delete your account yourself from Customize profile, then Delete my account. Your data is removed from our database straight away.</p>
    <h3>No guarantees</h3><p>The service is provided as it is, without promises that it will always be available or free of mistakes. Anime information comes from public databases and may be incomplete.</p>
    <h3>Changes and contact</h3><p>We may update these terms; the date above shows the latest version. {{ contact|safe }}</p></div>""",
        today=datetime.now(timezone.utc).strftime("%B %d, %Y"),
        contact=Markup(('Contact: <a href="mailto:%s">%s</a>.' % (escape(CONTACT_EMAIL), escape(CONTACT_EMAIL))) if CONTACT_EMAIL else "Contact the site owner through the feedback form."))

@app.route("/about")
def about():
    return page("About", """<h1>About Zenith Verse</h1><div class="panel legal">
    <p>Zenith Verse is a community site for discovering anime: browse what is trending, find shows by season and genre, see which titles have a Hindi dub, keep your own list, and share reviews.</p>
    <p>Zenith Verse is an independent project and is not affiliated with any studio, publisher or streaming service. All titles, artwork and trademarks belong to their owners.</p>
    <p>We do not host video. “Where to watch” links point to licensed services only. Hindi-dub information is compiled from public announcements and can be out of date, so check the service for the current audio options.</p>
    {% if socials() %}<h3>Follow us</h3><div class="socials">{% for n,u in socials() %}<a class="soc-{{ n|lower }}" href="{{ u }}" target="_blank" rel="noopener noreferrer me">{{ social_icon(n) }}<span>{{ n }}</span></a>{% endfor %}</div>{% endif %}
    <p><a href="{{ url_for('privacy') }}">Privacy policy</a></p></div>""")

@app.route("/api/suggest")
def api_suggest():
    term = request.args.get("q", "").strip()[:100]
    if len(term) < 2:
        return jsonify([])
    try:
        media = suggest_anime(term)
    except Exception:
        return jsonify([])
    return jsonify([{
        "id": a["id"], "url": url_for("anime_detail", anime_id=a["id"]),
        "title": a["title"]["english"] or a["title"]["romaji"],
        "img": a["coverImage"]["large"], "year": a.get("seasonYear"),
        "format": (a.get("format") or "").replace("_", " "), "score": card_rating(a),
    } for a in media])

@app.route("/api/imdb")
def api_imdb():
    res = imdb_rating(request.args.get("title", "")[:150], request.args.get("year") or None)
    return jsonify(res or {})

@app.route("/anime/<int:anime_id>")
def anime_detail(anime_id):
    try:
        anime = get_anime(anime_id)
    except LookupError:
        abort(404)
    except Exception:
        return error_page(503, "Taking a breather", "The anime database is slow right now. Please refresh in a few seconds.")
    with db() as conn:
        reviews = conn.execute("""SELECT r.*,u.username FROM reviews r JOIN users u ON u.id=r.user_id
            WHERE anime_id=? ORDER BY created_at DESC""", (anime_id,)).fetchall()
        comments = conn.execute("""SELECT c.*,u.username FROM comments c JOIN users u ON u.id=c.user_id
            WHERE anime_id=? ORDER BY created_at DESC""", (anime_id,)).fetchall()
        links = [l for l in conn.execute("SELECT provider,url,language FROM watch_links WHERE anime_id=? ORDER BY provider", (anime_id,)).fetchall() if is_licensed_url(l["url"])]
        avg = conn.execute("SELECT AVG(rating) FROM reviews WHERE anime_id=?", (anime_id,)).fetchone()[0]
        saved = bool(session.get("user_id") and conn.execute(
            "SELECT 1 FROM watchlist WHERE user_id=? AND anime_id=?", (session.get("user_id"), anime_id)).fetchone())
    seasons_row, related_row = get_season_rows(anime)
    try:
        more = _related_json(anime_id)
    except Exception:
        more = {"upcoming": [], "extras": [], "similar": [], "sameGenre": [], "genres": []}
    template = """
    <section class="hero">{% if anime.bannerImage %}<div class="hbanner" style="background-image:url('{{ anime.bannerImage }}')"></div>{% endif %}<img src="{{ anime.coverImage.extraLarge or anime.coverImage.large }}" alt="Anime poster"><div>
      <p class="badge">{{ anime.format or 'ANIME' }} · {{ season_label(anime)|upper }}</p>
      <h1>{{ anime.title.english or anime.title.romaji }}</h1>
      <p>{{ (anime.description or 'Synopsis unavailable.')|striptags }}</p>
      <p><b>Season:</b> {% if anime.season and anime.seasonYear %}<a href="{{ url_for('home', season=anime.season, year=anime.seasonYear, cat='popular') }}">{{ season_label(anime) }}</a>{% else %}{{ season_label(anime) }}{% endif %} &nbsp; <b>Episodes:</b> {{ anime.episodes or 'Not announced' }} &nbsp; <b>Status:</b> {{ anime.status|replace('_',' ')|title }}</p>
      <p><b>Genres:</b> {{ anime.genres|join(', ') }}</p><p><b>Studio:</b> {{ anime.studios.nodes|map(attribute='name')|join(', ') or 'Unknown' }}</p>
      <p>{% if imdb %}<b style="color:#f5c518">IMDb ★ {{ imdb.rating }}/10</b> · {% endif %}<b>Score:</b> {{ '%.1f'|format(anime.averageScore/10) if anime.averageScore else 'N/A' }}/10 · <b>Zenith Verse:</b> {{ ('%.1f/10'|format(avg)) if avg else 'No ratings yet' }}</p>
      <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">{% if session.get('user_id') %}<form method="post" action="{{ url_for('toggle_watchlist', anime_id=anime.id) }}"><input type="hidden" name="title" value="{{ anime.title.english or anime.title.romaji }}"><button>{{ 'Remove from My List' if saved else 'Add to My List' }}</button></form>{% endif %}
      <button type="button" class="secondary sharebtn" data-share data-title="{{ anime.title.english or anime.title.romaji }}"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="M8.6 10.5l6.8-4M8.6 13.5l6.8 4"/></svg> Share</button></div>
    </div></section>
    <section class="dstats" aria-label="Numbers"><div><small>COMMUNITY SCORE</small><b>{{ '%.1f'|format(anime.averageScore/10) if anime.averageScore else '—' }}{% if anime.averageScore %}<i>/10</i>{% endif %}</b></div>
      <div><small>MEMBERS</small><b>{{ (anime.popularity or 0)|compact if anime.popularity else '—' }}</b></div>
      <div><small>FAVOURITES</small><b>{{ (anime.favourites or 0)|compact if anime.favourites else '—' }}</b></div>
      <div><small>EPISODES</small><b>{{ anime.episodes or '—' }}</b></div></section>
    <section class="dinfo" aria-label="Details">
      <p><span>Japanese title</span><b>{{ anime.title.native or anime.title.romaji }}</b></p>
      <p><span>Format</span><b>{{ (anime.format or '—')|replace('_',' ') }}</b></p>
      <p><span>Status</span><b>{{ (anime.status or '—')|replace('_',' ')|title }}</b></p>
      <p><span>Episodes</span><b>{{ anime.episodes or 'Still airing' }}</b></p>
      {% if anime.duration %}<p><span>Episode length</span><b>{{ anime.duration }} min</b></p>{% endif %}
      <p><span>Season</span><b>{{ season_label(anime) }}</b></p>
      <p><span>Studio</span><b>{{ anime.studios.nodes|map(attribute='name')|join(', ') or 'Unknown' }}</b></p>
      {% if anime.source %}<p><span>Source</span><b>{{ anime.source|replace('_',' ')|title }}</b></p>{% endif %}
      <p><span>Started</span><b>{{ fdate(anime.startDate) }}</b></p></section>
    {% if seasons_row or related_row %}<section class="panel" id="seasons-related"><h2>Seasons &amp; related</h2>
      {% if seasons_row %}<p class="muted">All seasons of this series</p><div class="rail small">{% for r in seasons_row %}<a class="relcard {{ 'here' if r.here else '' }}" href="{{ url_for('anime_detail', anime_id=r.id) }}"><img src="{{ r.img }}" alt="" loading="lazy"><b>{{ r.title }}</b><small>{{ r.label }}{% if r.here %} · you are here{% endif %}</small></a>{% endfor %}</div>{% endif %}
      {% if related_row %}<p class="muted">Related</p><div class="rail small">{% for r in related_row %}<a class="relcard" href="{{ url_for('anime_detail', anime_id=r.id) }}"><img src="{{ r.img }}" alt="" loading="lazy"><b>{{ r.title }}</b><small>{{ r.label }}</small></a>{% endfor %}</div>{% endif %}
    </section>{% endif %}
    {% for title, key in (('Upcoming and next seasons', 'upcoming'), ('OVAs, movies and specials', 'extras'), ('Similar anime', 'similar'), ('More ' + (more.genres[0] if more.genres else 'anime') + ' anime', 'sameGenre')) %}{% if more[key] %}<section class="panel"><h2>{{ title }}</h2><div class="rail small">{% for r in more[key] %}<a class="relcard" href="{{ url_for('anime_detail', anime_id=r.id) }}"><img src="{{ r.image }}" alt="" loading="lazy"><b>{{ r.title }}</b><small>{{ r.relation or r.format }}{% if r.year %} · {{ r.year }}{% endif %}</small></a>{% endfor %}</div></section>{% endif %}{% endfor %}
    <section class="panel" id="watch"><h2>Where to watch</h2>
      <div class="langtabs" role="tablist">
        <button type="button" class="ltab on" data-lang="original" role="tab">🇯🇵 Original <small>Japanese + subtitles</small> <span class="cnt">{{ orig_links|length + official|length }}</span></button>
        <button type="button" class="ltab" data-lang="hindi" role="tab">🇮🇳 Hindi Dubbed <span class="cnt">{{ hindi_links|length + (1 if hindi_entry else 0) }}</span></button>
      </div>
      <div class="lpanel on" data-lang="original">
        {% for l in official %}<p><a href="{{ l.url }}" target="_blank" rel="noopener noreferrer">{{ l.site }} ↗</a> <span class="badge">official</span></p>{% endfor %}
        {% for link in orig_links %}<p><a href="{{ link.url }}" target="_blank" rel="noopener noreferrer">{{ link.provider }} ↗</a> <span class="badge">community</span></p>{% endfor %}
        {% if not official and not orig_links %}<p class="muted">No original-audio watch links yet.</p>{% endif %}
      </div>
      <div class="lpanel" data-lang="hindi">
        {% if hindi_entry %}<p><a href="{{ hindi_link }}" target="_blank" rel="noopener noreferrer">{{ hindi_platform }} ↗</a> <span class="badge">Hindi dub listed</span><br>
          <small class="muted">{{ hindi_platform }} lists a Hindi dub for this series (usually some seasons only). Open it there and pick Hindi in the audio menu. Based on public announcements, last updated {{ hindi_updated }}.</small></p>{% endif %}
        {% for link in hindi_links %}<p><a href="{{ link.url }}" target="_blank" rel="noopener noreferrer">{{ link.provider }} ↗</a> <span class="badge">community</span></p>{% endfor %}
        {% if not hindi_links and not hindi_entry %}<p class="muted">No Hindi-dub links yet. Not every anime has an official Hindi dub — if you know a licensed service that carries it, add it below.</p>{% endif %}
      </div>
      <p class="muted"><small>Availability varies by country. Community links are user-submitted and unverified; only add links to licensed services, and check the provider and region before subscribing.</small></p>
      {% if session.get('user_id') %}<form method="post" action="{{ url_for('add_watch_link', anime_id=anime.id) }}"><label>Audio</label><select name="language"><option value="original">Original (Japanese)</option><option value="hindi">Hindi Dubbed</option></select><label>Streaming service / provider</label><input name="provider" placeholder="e.g. Crunchyroll" maxlength="80" required><label>Official title or provider URL</label><input name="url" type="url" placeholder="https://..." required>{{ captcha_widget() }}<p><button>Add watch option</button></p></form>
      {% else %}<p><a href="{{ url_for('login') }}">Log in</a> to suggest a watch option.</p>{% endif %}
      <script>(function(){var t=document.querySelectorAll('.ltab'),p=document.querySelectorAll('.lpanel');
        t.forEach(function(b){b.addEventListener('click',function(){t.forEach(function(x){x.classList.toggle('on',x===b);});p.forEach(function(x){x.classList.toggle('on',x.dataset.lang===b.dataset.lang);});});});})();</script>
    </section>
    {{ ad() }}
    <section class="panel"><h2>Community reviews</h2>
      {% if session.get('user_id') %}<form method="post" action="{{ url_for('add_review', anime_id=anime.id) }}"><input type="hidden" name="title" value="{{ anime.title.english or anime.title.romaji }}"><label>Rating (1–10)</label><input name="rating" type="number" min="1" max="10" required><label>Review</label><textarea name="body" maxlength="3000" required></textarea><p><button>Publish review</button></p></form>
      {% else %}<p><a href="{{ url_for('login') }}">Log in</a> to write a review.</p>{% endif %}
      {% for r in reviews %}<article class="panel"><b>{{ r.username }}</b>{{ owner_badge(r.username) }} · {{ r.rating }}/10 <small class="muted">{{ r.created_at }}</small><p>{{ r.body }}</p></article>{% else %}<p class="muted">No reviews yet.</p>{% endfor %}
    </section>
    <section class="panel"><h2>Discussion</h2>
      {% if session.get('user_id') %}<form method="post" action="{{ url_for('add_comment', anime_id=anime.id) }}"><textarea name="body" maxlength="1000" placeholder="Join the discussion..." required></textarea><p><button>Post comment</button></p></form>{% else %}<p><a href="{{ url_for('login') }}">Log in</a> to comment.</p>{% endif %}
      {% for c in comments %}<p><b>{{ c.username }}</b>{{ owner_badge(c.username) }}: {{ c.body }}</p>{% else %}<p class="muted">No comments yet.</p>{% endfor %}
    </section>
    """
    return page(anime["title"]["english"] or anime["title"]["romaji"], template,
                desc=re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", anime.get("description") or ""))[:155].strip() or None,
                og_image=(anime.get("coverImage") or {}).get("extraLarge"),
                anime=anime, reviews=reviews, comments=comments, avg=avg, saved=saved, seasons_row=seasons_row, related_row=related_row, more=more,
                hindi_entry=bool(hindi_entry(anime)), hindi_link=hindi_url(anime), hindi_platform=hindi_registry().get('platform', ''), hindi_updated=hindi_registry().get('updated', ''),
                orig_links=[l for l in links if l["language"] != "hindi"], hindi_links=[l for l in links if l["language"] == "hindi"],
                official=[{"site": x["site"], "url": x["url"]} for x in (anime.get("externalLinks") or []) if x.get("type") == "STREAMING"],
                imdb=imdb_rating(anime["title"]["english"] or anime["title"]["romaji"], anime.get("seasonYear")))

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        ip = client_ip()
        if rate_count("signup", ip, 3600) >= 5:
            flash("Too many sign-ups from your network. Please try again in an hour.")
        elif bot_trap(request.form, timed=True):
            flash("Verification failed. Please wait a moment and try again.")
        elif not USERNAME_RE.fullmatch(username):
            flash("Username must be 3–30 characters: letters, numbers, dot, dash or underscore.")
        elif name_reserved(username):
            flash("That username is reserved. Please choose another one.")
        elif password_problem(password, username):
            flash(password_problem(password, username))
        elif not verify_human(request.form):
            flash("Human check failed. Type the characters from the new image.")
        else:
            try:
                with db() as conn:
                    if conn.execute("SELECT 1 FROM users WHERE lower(username)=lower(?)", (username,)).fetchone():
                        raise sqlite3.IntegrityError
                    # The users table still has an email column from the first version; no real email is
                    # collected any more, so a unique placeholder is stored there.
                    cur = conn.execute("INSERT INTO users(username,email,password_hash,is_verified) VALUES(?,?,?,1)",
                        (username, username.lower() + "@users.invalid", hash_pw(password)))
                    user_id = cur.lastrowid
                rate_hit("signup", ip)
                session.clear(); session["user_id"] = user_id; session["username"] = username; session["avatar"] = ""
                flash("Welcome to Zenith Verse! Your account is ready.")
                return redirect(url_for("home"))
            except sqlite3.IntegrityError:
                flash("That username is already taken.")
    return page("Create account", """
    <div class="authbox"><h1>Join Zenith Verse</h1><p class="muted">Pick a username and password. No email needed.</p>
    <form method="post" class="panel"><label>Username</label><input name="username" minlength="3" maxlength="30" pattern="[A-Za-z0-9_.\\-]{3,30}" title="3–30 letters, numbers, . - or _" autocomplete="username" autocapitalize="none" required>
    <label>Password (8+ characters, not too common)</label><input name="password" type="password" minlength="8" maxlength="128" autocomplete="new-password" required>
    {{ captcha_widget() }}
    <p class="muted">By creating an account you agree to the <a href="{{ url_for('terms') }}">Terms</a> and <a href="{{ url_for('privacy') }}">Privacy Policy</a>.</p><p><button>Create account</button></p><p class="muted">Already a member? <a href="{{ url_for('login') }}">Log in</a></p></form></div>""")

@app.route("/login", methods=["GET", "POST"])
def login():
    ip = client_ip()
    username = request.form.get("username", "").strip() if request.method == "POST" else ""
    ukey = ip + "|" + username.lower()
    need_captcha = _login_need_captcha(ip, username)
    if request.method == "POST":
        password = request.form.get("password", "")
        if rate_count("loginfail", ukey, 900) >= 8 or rate_count("loginfail_ip", ip, 900) >= 30 or (username and rate_count("loginfail_acct", username.lower(), 900) >= 40):
            flash("Too many failed attempts. Please wait 15 minutes and try again.")
        elif bot_trap(request.form):
            flash("Verification failed. Please try again.")
        elif need_captcha and not verify_human(request.form):
            flash("Please complete the human check.")
        else:
            with db() as conn:
                user = conn.execute("SELECT * FROM users WHERE lower(username)=lower(?)", (username,)).fetchone()
            if user and user["banned"]:
                flash("This account has been suspended.")
            elif user and check_password_hash(user["password_hash"], password):
                session.clear(); session["user_id"] = user["id"]; session["username"] = user["username"]; session["avatar"] = user["avatar"]
                return redirect(url_for("home"))
            if not (user and user["banned"]):
                rate_hit("loginfail", ukey); rate_hit("loginfail_ip", ip); rate_hit("loginfail_acct", username.lower()); sec_log("login_fail", username.lower()[:30])
                flash("Incorrect username or password.")
            need_captcha = need_captcha or rate_count("loginfail", ukey, 900) >= 3
    return page("Login", """<div class="authbox"><h1>Welcome back</h1><form method="post" class="panel">
    <label>Username</label><input name="username" autocomplete="username" autocapitalize="none" value="{{ uname }}" required><label>Password</label><input name="password" type="password" autocomplete="current-password" required>
    {% if need_captcha %}{{ captcha_widget() }}{% else %}{{ honeypot() }}{% endif %}
    <p><button>Login</button></p><p class="muted">New here? <a href="{{ url_for('register') }}">Create an account</a></p></form></div>""", need_captcha=bool(need_captcha), uname=username)

@app.route("/logout")
def logout():
    session.clear(); return redirect(url_for("home"))

@app.route("/profile/<username>")
def profile(username):
    with db() as conn:
        user=conn.execute("SELECT id,username,bio,avatar,created_at,display_name,picture_url,instagram,youtube,location FROM users WHERE lower(username)=lower(?)",(username,)).fetchone()
        if not user: abort(404)
        reviews=conn.execute("SELECT anime_id,anime_title,rating,body,created_at FROM reviews WHERE user_id=? ORDER BY created_at DESC",(user["id"],)).fetchall()
    own=session.get("user_id")==user["id"]
    return page(username+"'s profile", """
    <section class="panel"><div style="display:flex;gap:22px;align-items:center;flex-wrap:wrap">
    {% if user.avatar %}<img class="avatar" src="{{ url_for('static',filename='uploads/'+user.avatar) }}">{% else %}<div class="avatar" style="display:grid;place-items:center;font-size:2rem">人</div>{% endif %}
    <div><h1>{{ user.display_name or user.username }}{{ owner_badge(user.username) }}</h1>{% if user.display_name %}<p class="muted">@{{ user.username }}</p>{% endif %}<p class="muted">{{ user.bio or 'Anime fan · Zenith Verse member' }}</p>{% if user.location %}<p class="muted">{{ user.location }}</p>{% endif %}{% if user.instagram or user.youtube %}<div class="socials">{% if user.instagram %}<a class="soc-instagram" href="{{ user.instagram }}" target="_blank" rel="noopener noreferrer me">{{ social_icon('Instagram') }}<span>Instagram</span></a>{% endif %}{% if user.youtube %}<a class="soc-youtube" href="{{ user.youtube }}" target="_blank" rel="noopener noreferrer me">{{ social_icon('YouTube') }}<span>YouTube</span></a>{% endif %}</div>{% endif %}{% if own %}<a class="btn" href="{{ url_for('edit_profile') }}">Customize profile</a>{% endif %}</div></div></section>
    <h2>Reviews</h2>{% for r in reviews %}<div class="panel"><a href="{{ url_for('anime_detail',anime_id=r.anime_id) }}">{{ r.anime_title }}</a> · {{ r.rating }}/10<p>{{ r.body }}</p></div>{% else %}<p class="muted">No reviews yet.</p>{% endfor %}
    """,user=user,reviews=reviews,own=own)

@app.route("/settings/profile",methods=["GET","POST"])
@login_required
def edit_profile():
    with db() as conn: user=conn.execute("SELECT * FROM users WHERE id=?",(session["user_id"],)).fetchone()
    if request.method=="POST":
        f=request.form
        data={"username":f.get("username",""),"bio":f.get("bio","")}
        if is_owner_row(user):
            data.update({"displayName":f.get("display_name",""),"location":f.get("location",""),
                         "instagram":f.get("instagram",""),"youtube":f.get("youtube","")})
        err,_=apply_profile(user,data)
        if err:
            flash(err); return redirect(url_for("edit_profile"))
        avatar=user["avatar"]
        file=request.files.get("avatar")
        if file and file.filename:
            if not safe_image_name(file.filename):
                flash("Use PNG, JPG, JPEG or WEBP image files."); return redirect(url_for("edit_profile"))
            try:
                filename=save_avatar(file, session["user_id"])
            except Exception:
                app.logger.exception("avatar rejected")
                flash("That file is not a valid picture. Use a normal PNG, JPG or WEBP photo."); return redirect(url_for("edit_profile"))
            if avatar:
                old=UPLOAD_DIR/avatar
                if old.exists(): old.unlink()
            avatar=filename
        elif f.get("remove_avatar")=="1" and avatar:
            old=UPLOAD_DIR/avatar
            if old.exists(): old.unlink()
            avatar=""
        with db() as conn:
            conn.execute("UPDATE users SET avatar=? WHERE id=?",(avatar,session["user_id"]))
            nu=conn.execute("SELECT username FROM users WHERE id=?",(session["user_id"],)).fetchone()["username"]
        session["username"]=nu; session["avatar"]=avatar
        flash("Profile updated.")
        return redirect(url_for("profile",username=nu))
    return page("Customize profile", """
    <h1>Customize your profile</h1><form method="post" enctype="multipart/form-data" class="panel">
    <label>Username</label><input name="username" value="{{ user.username }}" minlength="3" maxlength="30" required>
    {% if is_owner %}<label>Display name (shown on your profile)</label><input name="display_name" value="{{ user.display_name or '' }}" maxlength="40">{% endif %}
    <label>About you (max 300 characters)</label><textarea name="bio" maxlength="300">{{ user.bio }}</textarea>
    {% if is_owner %}<label>Location (optional)</label><input name="location" value="{{ user.location or '' }}" maxlength="60">
    <label>Instagram (@name or profile link)</label><input name="instagram" value="{{ user.instagram or '' }}" maxlength="200" placeholder="@yourname">
    <label>YouTube (@handle or channel link)</label><input name="youtube" value="{{ user.youtube or '' }}" maxlength="200" placeholder="@yourchannel">{% endif %}
    <label>Profile picture (PNG, JPG or WEBP)</label><input type="file" name="avatar" accept=".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp">
    {% if user.avatar %}<label><input type="checkbox" name="remove_avatar" value="1" style="width:auto"> Remove my current picture</label>{% endif %}
    <p><button>Save profile</button></p>{% if not is_owner %}<p><a href="{{ url_for('delete_account') }}" class="muted">Delete my account</a></p>{% endif %}</form>""",user=user,is_owner=is_owner_row(user))

@app.route("/settings/delete", methods=["GET", "POST"])
@login_required
def delete_account():
    uid = session["user_id"]
    with db() as conn:
        user = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not user:
        session.clear(); return redirect(url_for("home"))
    if is_owner_row(user):
        flash("The owner account can't be deleted here."); return redirect(url_for("edit_profile"))
    if request.method == "POST":
        if rate_count("delacct", str(uid), 3600) >= 5:
            flash("Too many tries. Please wait a while."); return redirect(url_for("delete_account"))
        if request.form.get("confirm", "").strip().upper() != "DELETE" or not check_password_hash(user["password_hash"], request.form.get("password", "")[:200]):
            rate_hit("delacct", str(uid))
            flash("Type DELETE and enter your correct password to confirm."); return redirect(url_for("delete_account"))
        with db() as conn:
            delete_user_data(conn, uid)
        sec_log("account_deleted", user["username"])
        session.clear()
        flash("Your account and its data were deleted.")
        return redirect(url_for("home"))
    return page("Delete account", """<h1>Delete your account</h1><form method="post" class="panel">
    <p>This permanently removes your account, profile picture, anime list, reviews, comments and submitted links. It cannot be undone.</p>
    <label>Your password</label><input type="password" name="password" autocomplete="current-password" required>
    <label>Type DELETE to confirm</label><input name="confirm" autocomplete="off" required>
    <p><button>Delete my account forever</button> <a href="{{ url_for('edit_profile') }}">Cancel</a></p></form>""")

def throttled(kind, limit, window):
    """True (and a message) when this person posts too fast. Protects against spam floods."""
    key = str(session.get("user_id") or client_ip())
    if rate_count(kind, key, window) >= limit:
        flash("You are doing that too fast. Please wait a few minutes and try again.")
        return True
    rate_hit(kind, key)
    return False

def resolve_title(anime_id):
    """Title sent by the page itself (no lookup needed); falls back to the data source, then a plain label."""
    title = request.form.get("title", "").strip()[:200]
    if title:
        return title
    try:
        anime = get_anime(anime_id)
        return anime["title"]["english"] or anime["title"]["romaji"]
    except LookupError:
        raise
    except Exception:
        return "Anime #%d" % anime_id

@app.route("/anime/<int:anime_id>/review",methods=["POST"])
@login_required
def add_review(anime_id):
    if throttled("review", 8, 600): return redirect(url_for("anime_detail", anime_id=anime_id))
    body=request.form.get("body","").strip()
    try: rating=int(request.form.get("rating","0"))
    except ValueError: rating=0
    if not body or len(body)>3000 or not 1<=rating<=10:
        flash("Write a review and choose a rating from 1 to 10.")
        return redirect(url_for("anime_detail",anime_id=anime_id))
    try:
        title=resolve_title(anime_id)
        with db() as conn:
            conn.execute("""INSERT INTO reviews(user_id,anime_id,anime_title,rating,body) VALUES(?,?,?,?,?)
            ON CONFLICT(user_id,anime_id) DO UPDATE SET rating=excluded.rating,body=excluded.body,created_at=CURRENT_TIMESTAMP""",
            (session["user_id"],anime_id,title,rating,body))
    except Exception:
            app.logger.exception("action failed"); flash("Could not save review.")
    return redirect(url_for("anime_detail",anime_id=anime_id))

@app.route("/anime/<int:anime_id>/comment",methods=["POST"])
@login_required
def add_comment(anime_id):
    if throttled("comment", 12, 600): return redirect(url_for("anime_detail", anime_id=anime_id))
    body=request.form.get("body","").strip()
    if not body or len(body)>1000: flash("Comment must be 1–1000 characters.")
    else:
        with db() as conn: conn.execute("INSERT INTO comments(user_id,anime_id,body) VALUES(?,?,?)",(session["user_id"],anime_id,body))
    return redirect(url_for("anime_detail",anime_id=anime_id))

@app.route("/anime/<int:anime_id>/watch-link",methods=["POST"])
@login_required
def add_watch_link(anime_id):
    if throttled("link", 6, 600): return redirect(url_for("anime_detail", anime_id=anime_id))
    if bot_trap(request.form, True) or not verify_human(request.form):
        flash("Human check failed. Type the characters from the image and send again.")
        return redirect(url_for("anime_detail", anime_id=anime_id))
    provider=request.form.get("provider","").strip()[:80]
    language="hindi" if request.form.get("language")=="hindi" else "original"
    raw_url=request.form.get("url","").strip()
    parsed=urlparse(raw_url)
    if not provider or parsed.scheme!="https" or not parsed.netloc:
        flash("Enter a provider name and a valid HTTPS link.")
    elif not is_licensed_url(raw_url):
        flash("Only links to licensed services are accepted (Crunchyroll, Netflix, Prime Video, JioHotstar, Disney+, SonyLIV, HIDIVE, Hulu, Tubi, official YouTube channels…).")
    else:
        try:
            with db() as conn: conn.execute("INSERT INTO watch_links(anime_id,provider,url,language,submitted_by) VALUES(?,?,?,?,?)",
                                            (anime_id,provider,raw_url,language,session["user_id"]))
            flash("Hindi-dub link submitted." if language=="hindi" else "Watch option submitted.")  # community links are unverified
        except Exception:
            app.logger.exception("action failed"); flash("Could not add watch option.")
    return redirect(url_for("anime_detail",anime_id=anime_id))

@app.route("/anime/<int:anime_id>/watchlist",methods=["POST"])
@login_required
def toggle_watchlist(anime_id):
    try:
        title=resolve_title(anime_id)
        with db() as conn:
            found=conn.execute("SELECT 1 FROM watchlist WHERE user_id=? AND anime_id=?",(session["user_id"],anime_id)).fetchone()
            if found: conn.execute("DELETE FROM watchlist WHERE user_id=? AND anime_id=?",(session["user_id"],anime_id))
            else: conn.execute("INSERT INTO watchlist(user_id,anime_id,anime_title,status) VALUES(?,?,?,'Plan to Watch')",(session["user_id"],anime_id,title))
    except Exception:
            app.logger.exception("action failed"); flash("Could not update your list.")
    return redirect(url_for("anime_detail",anime_id=anime_id))

_SV = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">%s</svg>'
WL_ICONS = {
    "Watching": Markup(_SV % '<path d="M7 4.5v15l12-7.5z" fill="currentColor"/>'),
    "Plan to Watch": Markup(_SV % '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>'),
    "Completed": Markup(_SV % '<circle cx="12" cy="12" r="9"/><path d="M7.5 12.5l3 3 6-6.5"/>'),
    "Dropped": Markup(_SV % '<circle cx="12" cy="12" r="9"/><path d="M8.5 8.5l7 7M15.5 8.5l-7 7"/>'),
}
WL_STATUSES = [("watching", "Watching", WL_ICONS["Watching"]), ("plan", "Plan to Watch", WL_ICONS["Plan to Watch"]),
               ("completed", "Completed", WL_ICONS["Completed"]), ("dropped", "Dropped", WL_ICONS["Dropped"])]
WL_BY_SLUG = {k: n for k, n, _ in WL_STATUSES}

def poster_map(ids):
    out = {}
    q = "query ($ids: [Int]) { Page(page: 1, perPage: 50) { media(id_in: $ids, type: ANIME) { id coverImage { large } episodes format } } }"
    for i in range(0, min(len(ids), 150), 50):
        try:
            for m in anilist(q, {"ids": ids[i:i + 50]})["Page"]["media"]:
                out[m["id"]] = m
        except Exception:
            pass
    return out

@app.route("/watchlist")
@login_required
def watchlist():
    with db() as conn:
        rows = conn.execute("SELECT * FROM watchlist WHERE user_id=? ORDER BY added_at DESC", (session["user_id"],)).fetchall()
    slug = request.args.get("s", "all")
    slug = slug if slug in WL_BY_SLUG else "all"
    counts = {k: sum(1 for r in rows if r["status"] == n) for k, n, _ in WL_STATUSES}
    shown = [r for r in rows if slug == "all" or r["status"] == WL_BY_SLUG[slug]]
    posters = poster_map([r["anime_id"] for r in shown])
    return page("My Anime List", """
    <section class="wl-head"><h1>My Anime List</h1><p class="muted">{{ total }} saved · tap a status to move an anime between lists.</p></section>
    <nav class="wl-tabs" aria-label="Filter list">
      <a class="wl-tab {{ 'on' if slug=='all' else '' }}" title="All" aria-label="All" href="{{ url_for('watchlist') }}"><span class="ico">{{ ico("star") }}</span><span class="lbl">All</span> <b>{{ total }}</b></a>
      {% for k, n, ic in statuses %}<a class="wl-tab st-{{ k }} {{ 'on' if slug==k else '' }}" title="{{ n }}" aria-label="{{ n }}" href="{{ url_for('watchlist', s=k) }}"><span class="ico">{{ ic }}</span><span class="lbl">{{ n }}</span> <b>{{ counts[k] }}</b></a>{% endfor %}
    </nav>
    {% if shown %}<div class="wl-grid">{% for r in shown %}{% set k = slugs[r.status] %}{% set p = posters.get(r.anime_id) %}
      <article class="wl-card st-{{ k }}">
        <a class="wl-pic" href="{{ url_for('anime_detail', anime_id=r.anime_id) }}" aria-label="{{ r.anime_title }}">
          {% if p %}<img src="{{ p.coverImage.large }}" alt="" loading="lazy">{% else %}<span class="wl-ph">禅</span>{% endif %}
          <span class="wl-badge" title="{{ r.status }}">{{ icons[r.status] }}</span>
        </a>
        <div class="wl-body"><a class="wl-title" href="{{ url_for('anime_detail', anime_id=r.anime_id) }}">{{ r.anime_title }}</a>
          <small class="muted">{% if p %}{{ p.episodes or '?' }} eps · {{ (p.format or 'ANIME')|replace('_',' ') }}{% endif %}</small>
          <form method="post" action="{{ url_for('update_watchlist', anime_id=r.anime_id) }}" class="wl-pills">
            {% for k2, n2, ic2 in statuses %}<button name="status" value="{{ n2 }}" class="wl-pill st-{{ k2 }} {{ 'on' if r.status==n2 else '' }}" title="{{ n2 }}" aria-label="{{ n2 }}" aria-pressed="{{ 'true' if r.status==n2 else 'false' }}">{{ ic2 }}</button>{% endfor %}
          </form>
          <form method="post" action="{{ url_for('remove_watchlist', anime_id=r.anime_id) }}"><button class="wl-remove" aria-label="Remove {{ r.anime_title }}">Remove</button></form>
        </div></article>{% endfor %}</div>
    {% else %}<div class="wl-empty panel"><div class="big">📺</div><h2>{{ 'Nothing here yet' if total else 'Your list is empty' }}</h2>
      <p class="muted">{{ 'No anime with this status.' if total else 'Open any anime and tap Add to My List.' }}</p><p><a class="btn" href="{{ url_for('home') }}">Discover anime</a></p></div>{% endif %}
    """, rows=rows, shown=shown, total=len(rows), counts=counts, slug=slug, statuses=WL_STATUSES, slugs={n: k for k, n, _ in WL_STATUSES}, posters=posters, icons=WL_ICONS)

@app.route("/watchlist/<int:anime_id>/remove", methods=["POST"])
@login_required
def remove_watchlist(anime_id):
    with db() as conn:
        conn.execute("DELETE FROM watchlist WHERE user_id=? AND anime_id=?", (session["user_id"], anime_id))
    flash("Removed from your list.")
    return redirect(url_for("watchlist"))

@app.route("/watchlist/<int:anime_id>/update",methods=["POST"])
@login_required
def update_watchlist(anime_id):
    status=request.form.get("status")
    if status in ("Plan to Watch","Watching","Completed","Dropped"):
        with db() as conn: conn.execute("UPDATE watchlist SET status=? WHERE user_id=? AND anime_id=?",(status,session["user_id"],anime_id))
    return redirect(request.referrer if request.referrer and request.referrer.startswith(request.url_root) else url_for("watchlist"))


# ---- Quote of the day (original lines, rotates at midnight site time) -------------------------
QUOTES = [
    "Every episode you finish was once a first episode you almost skipped.",
    "A slow start is still a start. Keep walking.",
    "Heroes aren't born strong; they just refuse to stay down.",
    "Your story needs a rival, a rest day and a second season. Allow all three.",
    "Even the longest arc ends with a single, brave next step.",
    "Dream big, train quietly, shine loudly.",
    "The strongest power-up is showing up again tomorrow.",
    "Friends are the real plot armour.",
    "You don't need a perfect plan, just a stubborn heart.",
    "Fall seven times, stand up as the protagonist.",
    "Today's filler is tomorrow's favourite memory.",
    "Be the kind of person a flashback would be proud of.",
    "Courage is the quiet voice that says, 'one more try.'",
    "Every great journey begins with leaving the village.",
    "Don't compare your chapter one to someone else's finale.",
    "The best plot twist is you not giving up.",
    "Rest is not the end of the training arc; it is part of it.",
    "Believe in the version of you that finishes what it starts.",
    "A calm mind sees what a loud one misses.",
    "Small steps still count as character development.",
    "Your potential doesn't need a transformation scene to be real.",
    "Kindness is the rarest special move.",
    "Grow through it, not around it.",
    "Not every battle is fought with swords; some are fought with patience.",
    "Light a lantern for someone else and your own path brightens.",
    "The sky looks bigger when you stop looking down.",
    "Make the ordinary day your training montage.",
    "If the road is hard, you are probably in the right arc.",
    "Be loyal to your dream, flexible with your plan.",
    "Strength is built in the scenes nobody watches.",
    "Let your effort be louder than your doubt.",
    "Every ending is just a season break for something new.",
    "Smile first; the opening theme will find you.",
    "You are allowed to restart, rewrite and rise again.",
    "Treasure the quiet episodes; they hold the best conversations.",
    "Bravery is being scared and pressing play anyway.",
    "Dark clouds make the sunrise scene worth waiting for.",
    "Carry your goals like a promise, not a weight.",
    "Today, be someone's favourite character.",
    "The finish line is just the next opening.",
]

@app.template_global()
def today_quote():
    return QUOTES[datetime.now(SITE_TZ).date().toordinal() % len(QUOTES)]

# ---- Feedback (saved in the database, and e-mailed to you when SMTP is configured) -------------
FEEDBACK_KINDS = ["Feedback", "Bug report", "Suggestion", "Hindi dub request", "Other"]

def mail_configured():
    return bool(os.environ.get("SMTP_USER", "").strip() and os.environ.get("SMTP_PASS", "").strip())

def send_mail_async(subject, body, reply_to=None, to_addr=None):
    to = to_addr or os.environ.get("FEEDBACK_TO", "").strip() or CONTACT_EMAIL or os.environ.get("SMTP_USER", "").strip()
    user, pw = os.environ.get("SMTP_USER", "").strip(), os.environ.get("SMTP_PASS", "").strip()
    if not (to and user and pw):
        return False
    host, port = os.environ.get("SMTP_HOST", "smtp.gmail.com"), int(os.environ.get("SMTP_PORT", "587"))
    def run():
        try:
            msg = EmailMessage()
            msg["Subject"] = re.sub(r"[\r\n]+", " ", subject)[:150]
            msg["From"], msg["To"] = user, to
            if reply_to and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", reply_to):
                msg["Reply-To"] = reply_to
            msg.set_content(body)
            with smtplib.SMTP(host, port, timeout=15) as srv:
                srv.starttls(); srv.login(user, pw); srv.send_message(msg)
        except Exception:
            pass
    threading.Thread(target=run, daemon=True).start()
    return True

@app.route("/feedback", methods=["GET", "POST"])
def feedback():
    if request.method == "POST":
        ip = client_ip()
        kind = request.form.get("kind", "Feedback")
        kind = kind if kind in FEEDBACK_KINDS else "Feedback"
        message = (request.form.get("message", "") or "").strip()
        contact = (request.form.get("contact", "") or "").strip()[:120]
        if rate_count("feedback", ip, 3600) >= 3:
            flash("You have sent a few messages already. Please try again in an hour.")
        elif bot_trap(request.form, timed=True):
            flash("Verification failed. Please wait a moment and try again.")
        elif len(message) < 10 or len(message) > 2000:
            flash("Please write between 10 and 2000 characters.")
        elif not verify_human(request.form):
            flash("Human check failed. Type the characters from the new image.")
        else:
            who = session.get("username") or ""
            with db() as conn:
                conn.execute("INSERT INTO feedback(kind,message,contact,username) VALUES(?,?,?,?)", (kind, message, contact, who))
            rate_hit("feedback", ip)
            send_mail_async("[Zenith Verse] %s" % kind, "Type: %s\nFrom user: %s\nContact: %s\n\n%s" % (kind, who or "guest", contact or "-", message), reply_to=contact)
            flash("Thank you! Your message was sent.")
            return redirect(url_for("feedback"))
    return page("Feedback", """<div class="authbox"><h1>Send feedback</h1>
    <p class="muted">Found a bug, want a Hindi dub added, or have an idea? Tell us. {% if contact %}You can also write to <a href="mailto:{{ contact }}">{{ contact }}</a>.{% endif %}</p>
    <form method="post" class="panel"><label>Type</label><select name="kind">{% for k in kinds %}<option>{{ k }}</option>{% endfor %}</select>
    <label>Your message</label><textarea name="message" minlength="10" maxlength="2000" required placeholder="Tell us what's on your mind…"></textarea>
    <label>Email or Instagram (optional, only if you want a reply)</label><input name="contact" maxlength="120" autocomplete="off">
    {{ captcha_widget() }}<p><button>Send</button></p></form></div>""", kinds=FEEDBACK_KINDS, contact=CONTACT_EMAIL)

# ---- Traffic tracking: privacy-friendly, first-party (no cookies, no raw IPs stored) --------------
BOT_RE = re.compile(r"bot|crawl|spider|slurp|facebookexternalhit|preview|monitor|uptime|curl|wget|python-requests|headless|lighthouse|pingdom", re.I)
GA_ID = os.environ.get("GA_MEASUREMENT_ID", "").strip()
if not re.fullmatch(r"G-[A-Z0-9]{6,14}", GA_ID):
    GA_ID = ""

@app.template_global()
def consent_script():
    """Ads and analytics only load after the visitor says yes. Renders nothing at all when neither is configured."""
    if not (ADSENSE_CLIENT or GA_ID):
        return ""
    return Markup('''<script>(function(){var A=%s,G=%s,K="zv_consent";
function g(){try{return localStorage.getItem(K)}catch(e){return null}}
function sset(v){try{localStorage.setItem(K,v)}catch(e){}}
function load(){if(window.__zvc)return;window.__zvc=1;
if(A){var a=document.createElement("script");a.async=1;a.crossOrigin="anonymous";a.src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client="+A;document.head.appendChild(a)}
if(G){var t=document.createElement("script");t.async=1;t.src="https://www.googletagmanager.com/gtag/js?id="+G;document.head.appendChild(t);
window.dataLayer=window.dataLayer||[];window.gtag=function(){dataLayer.push(arguments)};gtag("js",new Date());gtag("config",G,{anonymize_ip:true})}}
function bar(){if(document.getElementById("zvcb"))return;var d=document.createElement("div");d.id="zvcb";d.setAttribute("role","dialog");d.setAttribute("aria-label","Cookie choices");
d.style.cssText="position:fixed;left:10px;right:10px;bottom:10px;z-index:99999;background:#fffaf0;color:#222;border:1px solid #c9b99a;border-radius:12px;padding:12px 14px;box-shadow:0 6px 24px rgba(0,0,0,.25);font:14px/1.4 system-ui,sans-serif;max-width:560px;margin:auto";
d.innerHTML='We use cookies for ads and visit statistics only if you agree. <a href="/privacy" style="color:#7a4b00">Details</a><div style="margin-top:8px;display:flex;gap:8px"><button id="zvy" style="padding:7px 14px;border-radius:8px;border:0;background:#7a4b00;color:#fff;cursor:pointer">Accept</button><button id="zvn" style="padding:7px 14px;border-radius:8px;border:1px solid #7a4b00;background:transparent;color:#7a4b00;cursor:pointer">No thanks</button></div>';
document.body.appendChild(d);
document.getElementById("zvy").onclick=function(){sset("yes");d.remove();load()};document.getElementById("zvn").onclick=function(){sset("no");d.remove()}}
var c=g();if(c==="yes")load();else if(c!=="no")document.addEventListener("DOMContentLoaded",bar);
window.zvCookieChoices=function(){sset("");bar()}})();</script>''' % (json.dumps(ADSENSE_CLIENT), json.dumps(GA_ID)))

@app.template_global()
def analytics_script():
    if not GA_ID:
        return ""
    return Markup('<script async src="https://www.googletagmanager.com/gtag/js?id=%s"></script><script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments)}gtag("js",new Date());gtag("config","%s",{anonymize_ip:true});</script>' % (GA_ID, GA_ID))

def device_kind(ua):
    u = ua.lower()
    if re.search(r"smart-?tv|hbbtv|tizen|webos|appletv|crkey|bravia|roku|aftb|android tv|googletv", u):
        return "tv"
    if "ipad" in u or "tablet" in u or ("android" in u and "mobile" not in u):
        return "tablet"
    if re.search(r"mobi|iphone|android", u):
        return "phone"
    return "desktop"

@app.after_request
def track_visit(resp):
    try:
        ep = request.endpoint or ""
        if (request.method != "GET" or resp.status_code != 200 or resp.mimetype != "text/html" or not ep
                or ep in ("static", "healthz") or ep.startswith("admin") or request.headers.get("DNT") == "1"):
            return resp
        ua = request.headers.get("User-Agent", "")
        if not ua or BOT_RE.search(ua) or (request.headers.get("Sec-Purpose", "") + request.headers.get("Purpose", "")).lower().find("prefetch") >= 0:
            return resp
        now = datetime.now(SITE_TZ)
        day = now.strftime("%Y-%m-%d")
        path = request.path
        if ep == "home" and request.args:
            keep = ["%s=%s" % (k, request.args[k][:30]) for k in ("cat", "genre", "season", "year", "audio") if request.args.get(k)]
            if request.args.get("q"):
                keep.append("q=…")                     # search words are not stored
            path = "/?" + "&".join(keep) if keep else "/"
        vid = hmac.new(app.secret_key.encode(), ("%s|%s|%s" % (day, client_ip(), ua)).encode(), hashlib.sha256).hexdigest()[:14]
        ref = urlparse(request.referrer or "").hostname or ""
        if ref == request.host.split(":")[0]:
            ref = ""
        with db() as conn:
            conn.execute("INSERT INTO visits(day,ts,path,title,vid,ref,device) VALUES(?,?,?,?,?,?,?)",
                         (day, time.time(), path[:200], (getattr(g, "page_title", "") or "")[:120], vid, ref[:60], device_kind(ua)))
            if _rnd.random() < 0.01:
                conn.execute("DELETE FROM visits WHERE ts<?", (time.time() - 400 * 86400,))
    except Exception:
        pass
    return resp

def admin_names():
    names = {OWNER_USERNAME} | {n.strip().lower() for n in os.environ.get("ADMIN_USERS", "").split(",") if n.strip()}
    f = ROOT / "instance" / "admin_users.txt"
    if f.exists():
        names |= {l.strip().lower() for l in f.read_text().splitlines() if l.strip() and not l.startswith("#")}
    return names

OWNER_MAX_SECONDS = 2 * 3600       # the owner session ends after 2 hours at most ...
OWNER_IDLE_SECONDS = 30 * 60       # ... or after 30 minutes without activity

@app.template_global()
def owner_name():
    """True when the logged-in member is the owner account (it may still need to unlock the dashboard)."""
    u = session.get("username")
    return bool(u) and u.lower() in admin_names()

@app.template_global()
def is_admin():
    """True only for an owner account that signed in on the owner page recently. A normal login is never enough."""
    if not owner_name():
        return False
    t, seen, now = session.get("owner_t"), session.get("owner_seen"), time.time()
    if not t or now - t > OWNER_MAX_SECONDS or now - (seen or t) > OWNER_IDLE_SECONDS:
        session.pop("owner_t", None); session.pop("owner_seen", None)
        return False
    if now - (seen or 0) > 60:
        session["owner_seen"] = now
    return True

def admin_only(fn):
    @wraps(fn)
    def w(*a, **k):
        if not is_admin():
            if owner_name():
                flash("Please sign in again to open the owner dashboard.")
                return redirect(url_for("owner_login"))
            abort(404)                                    # everyone else: the page simply does not exist
        if request.method == "POST":
            sec_log("admin_action", session.get("username", ""), request.path)
        return fn(*a, **k)
    return w

OWNER_SETUP_KEY = os.environ.get("OWNER_SETUP_KEY", "").strip()

@app.route("/owner", methods=["GET", "POST"])
def owner_login():
    ip = client_ip()
    if is_admin():
        return redirect(url_for("admin"))
    exists = safe_db(lambda c: c.execute("SELECT 1 FROM users WHERE lower(username)=?", (OWNER_USERNAME,)).fetchone(), None)
    setup = (not exists) and bool(OWNER_SETUP_KEY)
    if request.method == "POST":
        if rate_count("ownerfail", ip, 900) >= 6:
            flash("Too many attempts. Please wait 15 minutes.")
        elif bot_trap(request.form):
            flash("Verification failed. Please try again.")
        elif not verify_human(request.form):
            flash("Human check failed. Type the characters from the new image.")
        elif setup:
            key, pw = request.form.get("setup_key", ""), request.form.get("password", "")
            if not hmac.compare_digest(key.encode()[:200], OWNER_SETUP_KEY.encode()):
                rate_hit("ownerfail", ip); flash("Setup key is not right.")
            elif password_problem(pw, OWNER_USERNAME):
                flash(password_problem(pw, OWNER_USERNAME))
            else:
                with db() as c:
                    c.execute("INSERT INTO users(username,email,password_hash,is_verified) VALUES(?,?,?,1)", (OWNER_USERNAME, OWNER_USERNAME + "@users.invalid", hash_pw(pw)))
                flash("Owner account created. Now sign in below. Remove OWNER_SETUP_KEY from your WSGI file.")
                return redirect(url_for("owner_login"))
        else:
            username, password = request.form.get("username", "").strip()[:40], request.form.get("password", "")[:200]
            user = safe_db(lambda c: c.execute("SELECT * FROM users WHERE lower(username)=lower(?)", (username,)).fetchone(), None)
            if user and user["username"].lower() in admin_names() and not user["banned"] and check_password_hash(user["password_hash"], password):
                session.clear()
                session["user_id"], session["username"], session["avatar"] = user["id"], user["username"], user["avatar"]
                session["owner_t"] = session["owner_seen"] = time.time()
                sec_log("owner_login_ok", user["username"])
                return redirect(url_for("admin"))
            rate_hit("ownerfail", ip)
            sec_log("owner_login_fail", username[:30])
            flash("Owner sign-in failed. Check the username and password.")     # same message for every kind of failure
    return page("Owner sign-in", """<div class="authbox"><h1>Owner sign-in</h1>
    {% if not exists and not setup %}<p class="muted">The owner account has not been created yet. In a PythonAnywhere Bash console run <code>python create_owner.py</code>, then come back.</p>{% endif %}
    <form method="post" class="panel">
    {% if setup %}<p class="muted">First-time setup: choose the owner password. The account name will be <b>{{ owner }}</b>.</p>
      <label>Setup key (OWNER_SETUP_KEY)</label><input name="setup_key" type="password" autocomplete="off" required>
      <label>New password (8+ characters)</label><input name="password" type="password" minlength="8" autocomplete="new-password" required>
    {% else %}<label>Owner username</label><input name="username" autocomplete="username" autocapitalize="none" required>
      <label>Password</label><input name="password" type="password" autocomplete="current-password" required>{% endif %}
    {{ captcha_widget() }}<p><button>{{ 'Create owner account' if setup else 'Sign in' }}</button></p>
    <p class="muted">This page is only for the site owner. Sessions end after 2 hours or 30 minutes of no activity.</p></form></div>""",
        exists=bool(exists), setup=setup, owner=OWNER_USERNAME)

@app.route("/owner/logout", methods=["POST"])
def owner_logout():
    session.pop("owner_t", None); session.pop("owner_seen", None)
    flash("Owner dashboard locked.")
    return redirect(url_for("home"))

ADMIN_TABS = [("admin", "Overview"), ("admin_anime", "Anime"), ("admin_genres", "Genres"), ("admin_news", "News"),
              ("admin_users", "Users"), ("admin_content", "Content"), ("admin_log", "Log")]

@app.template_global()
def admin_tabs(active):
    links = "".join('<a href="%s"%s>%s</a>' % (url_for(ep), ' class="on"' if ep == active else "", label) for ep, label in ADMIN_TABS)
    return Markup('<nav class="admtabs" aria-label="Owner dashboard">%s<form method="post" action="%s"><button class="secondary">Lock</button></form></nav>'
                  % (links, url_for("owner_logout")))

@app.route("/admin")
@admin_only
def admin():
    now = datetime.now(SITE_TZ)
    days = [(now - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(13, -1, -1)]
    since30 = (now - timedelta(days=29)).strftime("%Y-%m-%d")
    since7 = (now - timedelta(days=6)).strftime("%Y-%m-%d")
    today = now.strftime("%Y-%m-%d")
    with db() as c:
        daily = {r["day"]: (r["v"], r["u"]) for r in c.execute("SELECT day,COUNT(*) v,COUNT(DISTINCT vid) u FROM visits WHERE day>=? GROUP BY day", (days[0],))}
        def tot(since):
            r = c.execute("SELECT COUNT(*) v, COALESCE(SUM(u),0) u FROM (SELECT COUNT(DISTINCT vid) u FROM visits WHERE day>=? GROUP BY day)", (since,)).fetchone()
            v = c.execute("SELECT COUNT(*) FROM visits WHERE day>=?", (since,)).fetchone()[0]
            return v, r["u"]
        t_today, t7, t30 = tot(today), tot(since7), tot(since30)
        live = c.execute("SELECT COUNT(DISTINCT vid) FROM visits WHERE ts>?", (time.time() - 300,)).fetchone()[0]
        pages = c.execute("SELECT path, MAX(title) title, COUNT(*) n FROM visits WHERE day>=? GROUP BY path ORDER BY n DESC LIMIT 15", (since30,)).fetchall()
        anime = c.execute("SELECT path, MAX(title) title, COUNT(*) n FROM visits WHERE day>=? AND path LIKE '/anime/%' GROUP BY path ORDER BY n DESC LIMIT 10", (since30,)).fetchall()
        refs = c.execute("SELECT ref, COUNT(*) n FROM visits WHERE day>=? AND ref<>'' GROUP BY ref ORDER BY n DESC LIMIT 10", (since30,)).fetchall()
        devs = c.execute("SELECT device, COUNT(*) n FROM visits WHERE day>=? GROUP BY device ORDER BY n DESC", (since30,)).fetchall()
        users = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        fb = c.execute("SELECT * FROM feedback ORDER BY id DESC LIMIT 40").fetchall()
        fbn = c.execute("SELECT COUNT(*) FROM feedback").fetchone()[0]
    peak = max([daily.get(d, (0, 0))[0] for d in days] + [1])
    bars = [{"label": d[5:], "v": daily.get(d, (0, 0))[0], "u": daily.get(d, (0, 0))[1], "pct": max(2, int(100 * daily.get(d, (0, 0))[0] / peak))} for d in days]
    return page("Dashboard", """{{ admin_tabs('admin') }}<h1>Site dashboard</h1><p class="muted">Your own traffic counter. No cookies, no IP addresses stored. Bots and “Do Not Track” visitors are not counted. Times are {{ tz }}.</p>
    <div class="statgrid"><div class="stat"><b>{{ live }}</b><small>online now (last 5 min)</small></div>
    <div class="stat"><b>{{ t_today[0] }}</b><small>page views today · {{ t_today[1] }} visitors</small></div>
    <div class="stat"><b>{{ t7[0] }}</b><small>views, 7 days · {{ t7[1] }} visitors/day summed</small></div>
    <div class="stat"><b>{{ t30[0] }}</b><small>views, 30 days · {{ t30[1] }} visitors/day summed</small></div>
    <div class="stat"><b>{{ users }}</b><small>registered members</small></div><div class="stat"><b>{{ fbn }}</b><small>feedback messages</small></div></div>
    <section class="panel"><h2>Last 14 days (page views)</h2><div class="bars2">{% for b in bars %}<div title="{{ b.label }}: {{ b.v }} views, {{ b.u }} visitors"><i style="height:{{ b.pct }}%"></i><small>{{ b.label[3:] }}</small></div>{% endfor %}</div></section>
    <div class="twocol"><section class="panel"><h2>Top pages (30 days)</h2><table class="tbl">{% for p in pages %}<tr><td><a href="{{ p.path }}">{{ p.title or p.path }}</a><br><small class="muted">{{ p.path }}</small></td><td>{{ p.n }}</td></tr>{% else %}<tr><td class="muted">No visits yet.</td></tr>{% endfor %}</table></section>
    <section class="panel"><h2>Top anime pages</h2><table class="tbl">{% for p in anime %}<tr><td><a href="{{ p.path }}">{{ p.title or p.path }}</a></td><td>{{ p.n }}</td></tr>{% else %}<tr><td class="muted">None yet.</td></tr>{% endfor %}</table></section>
    <section class="panel"><h2>Where visitors come from</h2><table class="tbl">{% for r in refs %}<tr><td>{{ r.ref }}</td><td>{{ r.n }}</td></tr>{% else %}<tr><td class="muted">Direct visits only so far.</td></tr>{% endfor %}</table></section>
    <section class="panel"><h2>Devices</h2><table class="tbl">{% for d in devs %}<tr><td>{{ d.device|title }}</td><td>{{ d.n }}</td></tr>{% else %}<tr><td class="muted">No data yet.</td></tr>{% endfor %}</table></section></div>
    <section class="panel"><h2>Feedback inbox</h2>{% for f in fb %}<div class="fb"><b>{{ f.kind }}</b> · <small>{{ f.created_at }} · {{ f.username or 'guest' }}{% if f.contact %} · {{ f.contact }}{% endif %}</small><p style="margin:6px 0 0;white-space:pre-wrap">{{ f.message }}</p></div>{% else %}<p class="muted">No messages yet.</p>{% endfor %}</section>""",
        tz="IST" if SITE_TZ.utcoffset(None) == timedelta(hours=5.5) else "site time", live=live, t_today=t_today, t7=t7, t30=t30, users=users, fbn=fbn, bars=bars, pages=pages, anime=anime, refs=refs, devs=devs, fb=fb)



# ======================================================================================
# Owner dashboard: anime, genres, news, users, content. Every route needs a fresh owner sign-in (see is_admin).
# ======================================================================================
def _anime_title(anime_id):
    try:
        q = "query ($id: Int) { Media(id: $id, type: ANIME) { title { romaji english } isAdult genres } }"
        m = anilist(q, {"id": anime_id})["Media"]
        return (m["title"]["english"] or m["title"]["romaji"] or "Anime #%d" % anime_id), m
    except LookupError:
        return None, None
    except Exception:
        return "Anime #%d" % anime_id, {}

def _int(v, lo=1, hi=2**31 - 1):
    try:
        n = int(str(v).strip())
        return n if lo <= n <= hi else None
    except (TypeError, ValueError):
        return None

@app.route("/admin/anime")
@admin_only
def admin_anime():
    with db() as c:
        feat = c.execute("SELECT * FROM featured ORDER BY position, created_at DESC").fetchall()
        hid = c.execute("SELECT * FROM hidden_anime ORDER BY created_at DESC").fetchall()
    return page("Manage anime", """{{ admin_tabs('admin_anime') }}<h1>Manage anime</h1>
    <p class="muted">Anime data comes from the public anime database, so you choose which titles to <b>feature</b> on the home slider (website and app) or <b>hide</b> everywhere. Find the number in an anime page address: <code>/anime/<b>16498</b></code>.</p>
    <div class="admgrid"><section class="panel"><h2>Featured on the home slider</h2>
      <form method="post" action="{{ url_for('admin_feature_add') }}" class="admrow"><input name="anime_id" inputmode="numeric" placeholder="Anime number" required style="width:9rem"><input name="note" placeholder="Short note (optional)" maxlength="80"><input name="position" inputmode="numeric" placeholder="Order" style="width:5rem"><button>Feature</button></form>
      {% for f in feat %}<div class="admrow {{ '' if f.published else 'tagoff' }}"><span><a href="{{ url_for('anime_detail', anime_id=f.anime_id) }}">{{ f.title }}</a> <small class="muted">#{{ f.anime_id }} · order {{ f.position }}{% if f.note %} · {{ f.note }}{% endif %}{% if not f.published %} · draft{% endif %}</small></span>
        <form method="post" action="{{ url_for('admin_feature_toggle', anime_id=f.anime_id) }}"><button class="secondary">{{ 'Unpublish' if f.published else 'Publish' }}</button></form>
        <form method="post" action="{{ url_for('admin_feature_delete', anime_id=f.anime_id) }}" onsubmit="return confirm('Remove from featured?')"><button class="secondary">Remove</button></form></div>
      {% else %}<p class="muted">Nothing featured yet.</p>{% endfor %}</section>
    <section class="panel"><h2>Hidden anime</h2>
      <form method="post" action="{{ url_for('admin_hide_add') }}" class="admrow"><input name="anime_id" inputmode="numeric" placeholder="Anime number" required style="width:9rem"><button>Hide</button></form>
      {% for h in hid %}<div class="admrow"><span>{{ h.title }} <small class="muted">#{{ h.anime_id }}</small></span>
        <form method="post" action="{{ url_for('admin_hide_remove', anime_id=h.anime_id) }}"><button class="secondary">Show again</button></form></div>
      {% else %}<p class="muted">No hidden anime.</p>{% endfor %}</section></div>""", feat=feat, hid=hid)

@app.route("/admin/anime/feature", methods=["POST"])
@admin_only
def admin_feature_add():
    aid = _int(request.form.get("anime_id"))
    pos = _int(request.form.get("position"), 0, 999) or 0
    if not aid:
        flash("Enter the anime number.")
    else:
        try:
            a = get_anime(aid)
            title = a["title"]["english"] or a["title"]["romaji"]
            with db() as c:
                c.execute("INSERT INTO featured(anime_id,title,note,position,published) VALUES(?,?,?,?,1) ON CONFLICT(anime_id) DO UPDATE SET title=excluded.title, note=excluded.note, position=excluded.position, published=1",
                          (aid, title[:200], request.form.get("note", "").strip()[:80], pos))
            flash("Featured: %s" % title)
        except LookupError:
            flash("That anime was not found (or it is blocked or hidden).")
        except Exception:
            flash("The anime data is busy. Please try again.")
    return redirect(url_for("admin_anime"))

@app.route("/admin/anime/feature/<int:anime_id>/toggle", methods=["POST"])
@admin_only
def admin_feature_toggle(anime_id):
    with db() as c:
        c.execute("UPDATE featured SET published=1-published WHERE anime_id=?", (anime_id,))
    return redirect(url_for("admin_anime"))

@app.route("/admin/anime/feature/<int:anime_id>/delete", methods=["POST"])
@admin_only
def admin_feature_delete(anime_id):
    with db() as c:
        c.execute("DELETE FROM featured WHERE anime_id=?", (anime_id,))
    return redirect(url_for("admin_anime"))

@app.route("/admin/anime/hide", methods=["POST"])
@admin_only
def admin_hide_add():
    aid = _int(request.form.get("anime_id"))
    if not aid:
        flash("Enter the anime number.")
    else:
        title, _m = _anime_title(aid)
        with db() as c:
            c.execute("INSERT OR REPLACE INTO hidden_anime(anime_id,title) VALUES(?,?)", (aid, (title or "Anime #%d" % aid)[:200]))
            c.execute("DELETE FROM featured WHERE anime_id=?", (aid,))
        _hid_cache["t"] = 0; _page_cache.clear(); _rand_pool.clear()
        flash("Hidden everywhere on the website and in the app.")
    return redirect(url_for("admin_anime"))

@app.route("/admin/anime/hide/<int:anime_id>/remove", methods=["POST"])
@admin_only
def admin_hide_remove(anime_id):
    with db() as c:
        c.execute("DELETE FROM hidden_anime WHERE anime_id=?", (anime_id,))
    _hid_cache["t"] = 0; _page_cache.clear(); _rand_pool.clear()
    return redirect(url_for("admin_anime"))

@app.route("/admin/genres", methods=["GET", "POST"])
@admin_only
def admin_genres():
    if request.method == "POST":
        on = set(request.form.getlist("on"))
        off = [g for g in ALL_GENRES if g not in on]
        if len(off) >= len(ALL_GENRES) - 3:
            flash("Keep at least 4 genres switched on.")
        else:
            set_setting("genres_off", "|".join(off)); _page_cache.clear()
            flash("Genres saved. The website and the app use them now.")
        return redirect(url_for("admin_genres"))
    off = {x for x in (get_settings().get("genres_off") or "").split("|") if x}
    return page("Manage genres", """{{ admin_tabs('admin_genres') }}<h1>Manage genres</h1>
    <p class="muted">Tick the genres people can pick on the website and in the app. Adult genres stay blocked no matter what.</p>
    <form method="post" class="panel"><div class="chips">{% for g in genres %}<label class="chip" style="cursor:pointer"><input type="checkbox" name="on" value="{{ g }}" {{ '' if g in off else 'checked' }} style="width:auto;margin-right:6px">{{ g }}</label>{% endfor %}</div>
    <p><button>Save genres</button></p></form>""", genres=ALL_GENRES, off=off)

@app.route("/admin/news")
@admin_only
def admin_news():
    with db() as c:
        rows = c.execute("SELECT id,title,body,link,image,category,published,created_at FROM news ORDER BY id DESC LIMIT 100").fetchall()
    edit = next((r for r in rows if str(r["id"]) == request.args.get("edit", "")), None)
    return page("Manage news", """{{ admin_tabs('admin_news') }}<h1>Manage news</h1>
    <section class="panel"><h2>{{ 'Edit post' if edit else 'New post' }}</h2>
    <form method="post" action="{{ url_for('admin_news_save') }}">
      {% if edit %}<input type="hidden" name="id" value="{{ edit.id }}">{% endif %}
      <label>Title</label><input name="title" maxlength="140" value="{{ edit.title if edit else '' }}" required>
      <label>Story</label><textarea name="body" rows="7" maxlength="5000" required>{{ edit.body if edit else '' }}</textarea>
      <label>Category</label><select name="category"><option value="">Zenith Verse</option>{% for c in cats %}<option {{ 'selected' if edit and edit.category == c else '' }}>{{ c }}</option>{% endfor %}</select>
      <label>Picture link (https, optional)</label><input name="image" maxlength="300" value="{{ edit.image if edit and edit.image else '' }}">
      <label>Source link (https, optional)</label><input name="link" maxlength="300" value="{{ edit.link if edit and edit.link else '' }}">
      <label><input type="checkbox" name="published" value="1" style="width:auto" {{ 'checked' if (not edit or edit.published) else '' }}> Published (untick to keep it as a draft)</label>
      <p><button>{{ 'Save changes' if edit else 'Publish post' }}</button>{% if edit %} <a class="btn ghost" href="{{ url_for('admin_news') }}">Cancel</a>{% endif %}</p></form></section>
    <section class="panel"><h2>Your posts</h2>{% for r in rows %}<div class="admrow {{ '' if r.published else 'tagoff' }}"><span><b>{{ r.title }}</b> <small class="muted">{{ r.created_at[:10] }}{% if r.category %} · {{ r.category }}{% endif %}{% if not r.published %} · draft{% endif %}</small></span>
      <a class="btn ghost" href="{{ url_for('admin_news', edit=r.id) }}">Edit</a>
      <form method="post" action="{{ url_for('admin_news_toggle', post_id=r.id) }}"><button class="secondary">{{ 'Unpublish' if r.published else 'Publish' }}</button></form>
      <form method="post" action="{{ url_for('admin_news_delete', post_id=r.id) }}" onsubmit="return confirm('Delete this post?')"><button class="secondary">Delete</button></form></div>
    {% else %}<p class="muted">No posts yet.</p>{% endfor %}</section>""", rows=rows, edit=edit, cats=NEWS_CATS)

@app.route("/admin/news/save", methods=["POST"])
@admin_only
def admin_news_save():
    f = request.form
    title, body = f.get("title", "").strip()[:140], f.get("body", "").strip()[:5000]
    cat = f.get("category", "") if f.get("category", "") in NEWS_CATS else ""
    pub = 1 if f.get("published") else 0
    pid = _int(f.get("id"))
    if not title or not body:
        flash("A news post needs a title and a story.")
        return redirect(url_for("admin_news"))
    with db() as c:
        if pid:
            c.execute("UPDATE news SET title=?,body=?,link=?,image=?,category=?,published=? WHERE id=?",
                      (title, body, _https_or_empty(f.get("link")), _https_or_empty(f.get("image")), cat, pub, pid))
        else:
            c.execute("INSERT INTO news(title,body,link,image,category,published) VALUES(?,?,?,?,?,?)",
                      (title, body, _https_or_empty(f.get("link")), _https_or_empty(f.get("image")), cat, pub))
    _page_cache.clear()
    flash("Saved." if pid else ("Published." if pub else "Saved as a draft."))
    return redirect(url_for("admin_news"))

@app.route("/admin/news/<int:post_id>/toggle", methods=["POST"])
@admin_only
def admin_news_toggle(post_id):
    with db() as c:
        c.execute("UPDATE news SET published=1-published WHERE id=?", (post_id,))
    _page_cache.clear()
    return redirect(url_for("admin_news"))

@app.route("/admin/news/<int:post_id>/delete", methods=["POST"])
@admin_only
def admin_news_delete(post_id):
    with db() as c:
        c.execute("DELETE FROM news WHERE id=?", (post_id,))
    _page_cache.clear()
    flash("Post deleted.")
    return redirect(url_for("admin_news"))

@app.route("/admin/users")
@admin_only
def admin_users():
    q = request.args.get("q", "").strip()[:40]
    with db() as c:
        if q:
            like = "%" + q.replace("%", "").replace("_", "") + "%"
            rows = c.execute("SELECT id,username,email,email_verified,created_at,banned FROM users WHERE username LIKE ? OR email LIKE ? ORDER BY id DESC LIMIT 60", (like, like)).fetchall()
        else:
            rows = c.execute("SELECT id,username,email,email_verified,created_at,banned FROM users ORDER BY id DESC LIMIT 60").fetchall()
        total = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    return page("Manage users", """{{ admin_tabs('admin_users') }}<h1>Manage users</h1>
    <p class="muted">{{ total }} members. Suspending stops them from logging in (website and app). Deleting removes the account, its list, reviews and comments.</p>
    <form method="get" class="admrow"><input name="q" value="{{ q }}" placeholder="Search username or email"><button>Search</button></form>
    <section class="panel">{% for u in rows %}{% set locked = u.username.lower() in protected %}<div class="admrow {{ 'tagoff' if u.banned else '' }}">
      <span><a href="{{ url_for('profile', username=u.username) }}">{{ u.username }}</a> <small class="muted">joined {{ (u.created_at or '')[:10] }}{% if not u.email.endswith('@users.invalid') %} · {{ u.email }}{% if not u.email_verified %} (unverified){% endif %}{% endif %}{% if u.banned %} · suspended{% endif %}{% if locked %} · owner{% endif %}</small></span>
      {% if not locked %}<form method="post" action="{{ url_for('admin_user_ban', user_id=u.id) }}"><button class="secondary">{{ 'Reinstate' if u.banned else 'Suspend' }}</button></form>
      <form method="post" action="{{ url_for('admin_user_delete', user_id=u.id) }}" onsubmit="return confirm('Delete {{ u.username }} for good?')"><button class="secondary">Delete</button></form>{% endif %}</div>
    {% else %}<p class="muted">No members found.</p>{% endfor %}</section>""", rows=rows, q=q, total=total, protected=admin_names())

def _user_for_action(user_id):
    u = safe_db(lambda c: c.execute("SELECT id,username FROM users WHERE id=?", (user_id,)).fetchone(), None)
    if not u or u["username"].lower() in admin_names() or u["username"].lower() == (session.get("username") or "").lower():
        return None                                       # the owner can never suspend or delete an owner account
    return u

@app.route("/admin/users/<int:user_id>/ban", methods=["POST"])
@admin_only
def admin_user_ban(user_id):
    if _user_for_action(user_id):
        with db() as c:
            c.execute("UPDATE users SET banned=1-banned WHERE id=?", (user_id,))
    return redirect(url_for("admin_users"))

@app.route("/admin/users/<int:user_id>/delete", methods=["POST"])
@admin_only
def admin_user_delete(user_id):
    if _user_for_action(user_id):
        with db() as c:
            delete_user_data(c, user_id)
        flash("Account deleted.")
    return redirect(url_for("admin_users"))

@app.route("/admin/content", methods=["GET", "POST"])
@admin_only
def admin_content():
    if request.method == "POST":
        set_setting("ann_on", "1" if request.form.get("ann_on") else "0")
        set_setting("ann_text", request.form.get("ann_text", "").strip()[:240])
        set_setting("ann_link", _https_or_empty(request.form.get("ann_link")))
        _page_cache.clear()
        flash("Saved. The notice shows on the website and in the app within a minute.")
        return redirect(url_for("admin_content"))
    st = get_settings()
    return page("Site content", """{{ admin_tabs('admin_content') }}<h1>Website and app content</h1>
    <form method="post" class="panel"><h2>Announcement notice</h2><p class="muted">One short line shown at the top of the website and on the app's home screen (for example a new feature, or a maintenance warning).</p>
      <label><input type="checkbox" name="ann_on" value="1" style="width:auto" {{ 'checked' if st.get('ann_on') == '1' else '' }}> Show the notice</label>
      <label>Text (240 characters max)</label><input name="ann_text" maxlength="240" value="{{ st.get('ann_text', '') }}">
      <label>Link (https, optional)</label><input name="ann_link" maxlength="300" value="{{ st.get('ann_link', '') }}">
      <p><button>Save</button></p></form>""", st=st)

@app.route("/admin/log")
@admin_only
def admin_log():
    rows = safe_db(lambda c: c.execute("SELECT ts,event,actor,ip,detail FROM security_log ORDER BY id DESC LIMIT 200").fetchall(), [])
    return page("Security log", """{{ admin_tabs('admin_log') }}<h1>Security log</h1>
    <p class="muted">Failed and successful sign-ins to the owner page, owner actions, password resets and account deletions. Kept 90 days. Addresses are stored only as a short hash.</p>
    <section class="panel">{% for r in rows %}<div class="admrow"><span><b>{{ r.event }}</b> <small class="muted">{{ r.ts }} UTC{% if r.actor %} · {{ r.actor }}{% endif %}{% if r.ip %} · {{ r.ip }}{% endif %}{% if r.detail %} · {{ r.detail }}{% endif %}</small></span></div>
    {% else %}<p class="muted">Nothing logged yet.</p>{% endfor %}</section>""", rows=rows)

@app.before_request
def suspended_guard():
    """A suspended member is signed out on their next page view."""
    uid = session.get("user_id")
    if uid and not request.path.startswith(("/static/", "/api/")) and safe_db(lambda c: c.execute("SELECT banned FROM users WHERE id=?", (uid,)).fetchone()[0], 0):
        session.clear()
        flash("This account has been suspended.")
        return redirect(url_for("home"))


# ======================================================================================
# JSON API v1 for the native mobile app (Android / iOS). Same data and same safety rules as the website:
# adult content filtered, human check on sign-up, rate limits, hashed passwords. Auth = signed Bearer token.
# ======================================================================================
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
_api_ser = URLSafeTimedSerializer(app.secret_key, salt="zenith-api-v1")
API_TOKEN_DAYS = 60

def _api_json(data, status=200, cache=0):
    r = jsonify(data); r.status_code = status
    r.headers["Cache-Control"] = ("public, max-age=%d" % cache) if cache else "no-store"
    return r

def _api_err(msg, status=400):
    return _api_json({"ok": False, "error": msg}, status)

def _api_user(required=False):
    """Returns the user row for a valid Bearer token, else None."""
    h = request.headers.get("Authorization", "")
    if h.startswith("Bearer ") and len(h) < 400:
        try:
            tok = _api_ser.loads(h[7:], max_age=API_TOKEN_DAYS * 86400)
            uid, pv = tok["u"], tok["pv"]
            row = safe_db(lambda c: c.execute("SELECT id,username,bio,avatar,created_at,email,email_verified,picture_url,display_name,google_sub,password_hash,instagram,youtube,location FROM users WHERE id=?", (uid,)).fetchone(), None)
            if row and safe_db(lambda c: c.execute("SELECT banned FROM users WHERE id=?", (uid,)).fetchone()[0], 0):
                return None
            return row if row and hmac.compare_digest(row["password_hash"][-10:], pv) else None
        except (BadSignature, SignatureExpired, KeyError, TypeError):
            return None
    return None

def api_auth(fn):
    @wraps(fn)
    def wrapped(*a, **kw):
        u = _api_user()
        if not u:
            return _api_err("Please log in again.", 401)
        request.api_user = u
        return fn(*a, **kw)
    return wrapped

def _api_login_payload(user):
    return {"ok": True, "token": _api_ser.dumps({"u": user["id"], "pv": user["password_hash"][-10:]}), "user": _api_public(user)}

def _real_email(u):
    e = (u["email"] or "")
    return "" if e.endswith("@users.invalid") else e

def _api_public(u):
    av = ""
    if u["avatar"] and "/" not in u["avatar"]:
        av = url_for("static", filename="uploads/" + u["avatar"], _external=True)
    elif u["picture_url"] and u["picture_url"].startswith("https://"):
        av = u["picture_url"]
    return {"id": u["id"], "username": u["username"], "displayName": u["display_name"] or u["username"], "bio": u["bio"] or "",
            "joined": (u["created_at"] or "")[:10], "avatar": av, "email": _real_email(u),
            "emailVerified": bool(u["email_verified"]), "google": bool(u["google_sub"]),
            "instagram": u["instagram"] or "", "youtube": u["youtube"] or "", "location": u["location"] or "",
            "owner": is_owner_row(u)}

def _api_body():
    d = request.get_json(silent=True)
    return d if isinstance(d, dict) else {}

@app.template_global()
def announcement():
    st = get_settings()
    txt = (st.get("ann_text") or "").strip()
    if st.get("ann_on") != "1" or not txt:
        return None
    return {"text": txt[:240], "link": _https(st.get("ann_link", ""))}

def featured_cards():
    """Anime the owner pinned to the top of the home slider."""
    rows = safe_db(lambda c: c.execute("SELECT anime_id FROM featured WHERE published=1 ORDER BY position, created_at DESC LIMIT 6").fetchall(), [])
    out = []
    for r in rows:
        try:
            out.append(get_anime(r["anime_id"]))
        except Exception:
            continue
    return out

def _card_json(m):
    c = m.get("coverImage") or {}
    t = m.get("title") or {}
    return {"id": m["id"], "title": t.get("english") or t.get("romaji") or "Untitled", "native": t.get("native") or "",
            "image": c.get("large") or c.get("extraLarge") or "", "imageXl": c.get("extraLarge") or c.get("large") or "",
            "banner": m.get("bannerImage") or "", "score": round(m["averageScore"] / 10, 1) if m.get("averageScore") else None,
            "year": m.get("seasonYear"), "season": m.get("season"), "format": (m.get("format") or "").replace("_", " "),
            "episodes": m.get("episodes"), "status": m.get("status"), "genres": (m.get("genres") or [])[:4],
            "popularity": m.get("popularity"), "description": _plain(m.get("description"), 260) if m.get("description") else "",
            "nextEpisode": ({"episode": m["nextAiringEpisode"]["episode"], "at": m["nextAiringEpisode"]["airingAt"]} if m.get("nextAiringEpisode") else None)}

NEWS_CATS = ["Trailers", "Movies", "New seasons", "Airing", "Upcoming", "Trending", "Jump Festa", "Manga", "Studios", "Industry", "Rumors", "Zenith Verse"]
_CAT_RE = {"Trailers": r"\b(trailer|teaser|pv|promo video|key visual)\b", "Movies": r"\b(movie|film|theatrical)\b",
           "New seasons": r"\b(season \d|new season|second season|third season|sequel|cour)\b", "Jump Festa": r"jump festa",
           "Manga": r"\b(manga|light novel|webtoon|chapter)\b", "Studios": r"\b(studio|mappa|ufotable|wit studio|bones|madhouse|kyoto animation|a-1 pictures|cloverworks|trigger|sunrise|toei)\b",
           "Industry": r"\b(announce|licen[cs]e|crunchyroll|netflix|funimation|aniplex|stream(ing)?|simulcast|game|collaboration|cast|voice actor|staff)\b",
           "Rumors": r"\b(rumou?r|leak|leaked|reportedly|unconfirmed|speculation)\b"}
_SRC_CAT = {"Trailers": "Trailers", "Movies": "Movies", "New seasons": "New seasons", "Airing schedule": "Airing", "Coming soon": "Upcoming", "Trending": "Trending"}

def news_cats(n):
    low = (n["title"] + " " + (n.get("summary") or "")).lower()
    cats = []
    if _SRC_CAT.get(n.get("source")):
        cats.append(_SRC_CAT[n["source"]])
    if n.get("own"):
        cats.append(n.get("category") if n.get("category") in NEWS_CATS else "Zenith Verse")
    for c, rx in _CAT_RE.items():
        if c not in cats and re.search(rx, low):
            cats.append(c)
    return cats

def news_pool(wait=False):
    """Every story we have: owner posts, outside feeds and site-made stories."""
    items = all_news(60, wait=wait)
    have = {n["key"] for n in items}
    items += [n for n in auto_news(12) + auto_news_extra() if n["key"] not in have]
    items.sort(key=lambda x: x["ts"], reverse=True)
    return items

def _news_json(n, full=False):
    low = (n["title"] + " " + (n.get("summary") or "")).lower()
    out = {"rumor": bool(re.search(r"\b(rumou?r|leak|leaked|reportedly|unconfirmed|speculation)\b", low)),
           "tag": "Jump Festa" if "jump festa" in low else "",
           "cats": news_cats(n), "key": n["key"], "title": n["title"], "summary": n.get("summary", ""), "image": n.get("image", ""), "source": n.get("source", ""),
           "ts": int(n.get("ts") or 0), "author": n.get("author", "")}
    if full:
        out.update({"body": n.get("body") or [], "link": n.get("link", ""), "animeId": n.get("anime_id")})
    return out

@app.route("/api/v1/ping")
def api_ping():
    return _api_json({"ok": True, "name": "Zenith Verse", "api": 1, "time": int(time.time())})

def _new_captcha():
    try:
        text = "".join(_rnd.choice(CAPTCHA_CHARS) for _ in range(5))
        image, question, answer = _captcha_image(text), "", text
    except Exception:
        a, b = _rnd.randint(2, 9), _rnd.randint(2, 9)
        image, question, answer = "", "%d + %d = ?" % (a, b), str(a + b)
    base = "%d.%s" % (int(time.time()) + CAPTCHA_TTL, secrets.token_urlsafe(9))
    return {"token": "%s.%s" % (base, _sig(base, answer)), "image": image, "question": question}

@app.route("/api/v1/captcha")
def api_captcha():
    if rate_count("apicap", client_ip(), 600) >= 60:
        return _api_err("Too many requests.", 429)
    rate_hit("apicap", client_ip())
    return _api_json({"ok": True, **_new_captcha()})

def _login_need_captcha(ip, username=""):
    u = username.lower()
    return (rate_count("loginfail_ip", ip, 900) >= 3 or bool(u and rate_count("loginfail", ip + "|" + u, 900) >= 3)
            or bool(u and rate_count("loginfail_acct", u, 900) >= 5))      # many tries on ONE account from many addresses also needs the human check

@app.route("/api/v1/auth/status")
def api_auth_status():
    """Tells the app, before the person types anything, whether the human check is needed (so it can show it at once)."""
    return _api_json({"ok": True, "needCaptcha": _login_need_captcha(client_ip())})

@app.route("/api/v1/register", methods=["POST"])
def api_register():
    d = _api_body(); ip = client_ip()
    username, password = str(d.get("username", "")).strip(), str(d.get("password", ""))
    if rate_count("signup", ip, 3600) >= 5:
        return _api_err("Too many sign-ups from your network. Try again in an hour.", 429)
    if not USERNAME_RE.fullmatch(username):
        return _api_err("Username must be 3–30 characters: letters, numbers, dot, dash or underscore.")
    if name_reserved(username):
        return _api_err("That username is reserved. Please choose another one.")
    pp = password_problem(password, username)
    if pp:
        return _api_err(pp)
    if not verify_human({"captcha_token": str(d.get("captchaToken", "")), "captcha_answer": str(d.get("captchaAnswer", ""))}):
        return _api_err("Human check failed. Type the characters from the new image.")
    try:
        with db() as conn:
            if conn.execute("SELECT 1 FROM users WHERE lower(username)=lower(?)", (username,)).fetchone():
                return _api_err("That username is already taken.", 409)
            cur = conn.execute("INSERT INTO users(username,email,password_hash,is_verified) VALUES(?,?,?,1)",
                               (username, username.lower() + "@users.invalid", hash_pw(password)))
            uid = cur.lastrowid
    except sqlite3.IntegrityError:
        return _api_err("That username is already taken.", 409)
    rate_hit("signup", ip)
    user = safe_db(lambda c: c.execute("SELECT id,username,bio,avatar,created_at,email,email_verified,picture_url,display_name,google_sub,password_hash,instagram,youtube,location FROM users WHERE id=?", (uid,)).fetchone(), None)
    return _api_json(_api_login_payload(user), 201)

@app.route("/api/v1/login", methods=["POST"])
def api_login():
    d = _api_body(); ip = client_ip()
    username, password = str(d.get("username", "")).strip()[:40], str(d.get("password", ""))[:200]
    ukey = ip + "|" + username.lower()
    if rate_count("loginfail", ukey, 900) >= 8 or rate_count("loginfail_ip", ip, 900) >= 30:
        return _api_err("Too many failed attempts. Please wait 15 minutes.", 429)
    need = _login_need_captcha(ip, username)
    if need and not verify_human({"captcha_token": str(d.get("captchaToken", "")), "captcha_answer": str(d.get("captchaAnswer", ""))}):
        return _api_json({"ok": False, "error": "Please complete the human check." if d.get("captchaAnswer") else "Please type the characters you see.",
                          "needCaptcha": True, "captcha": _new_captcha()}, 403)
    if "@" in username:
        user = safe_db(lambda c: c.execute("SELECT * FROM users WHERE lower(email)=lower(?)", (username,)).fetchone(), None)
    else:
        user = safe_db(lambda c: c.execute("SELECT * FROM users WHERE lower(username)=lower(?)", (username,)).fetchone(), None)
    if user and user["banned"]:
        return _api_err("This account has been suspended.", 403)
    if user and check_password_hash(user["password_hash"], password):
        if _real_email(user) and not user["email_verified"] and not user["google_sub"]:
            _send_code(user, "verify", user["email"])
            return _api_json({"ok": False, "error": "Please verify your email first. We sent you a new code.", "needVerify": True, "email": user["email"]}, 403)
        return _api_json(_api_login_payload(user))
    rate_hit("loginfail", ukey); rate_hit("loginfail_ip", ip); rate_hit("loginfail_acct", username.lower()); sec_log("login_fail", username.lower()[:30])
    need = _login_need_captcha(ip, username)
    out = {"ok": False, "error": "Incorrect username or password.", "needCaptcha": bool(need)}
    if need:
        out["captcha"] = _new_captcha()                    # sent with the error: the app shows it at once, no extra request
    return _api_json(out, 401)

@app.route("/api/v1/me", methods=["GET", "POST"])
@api_auth
def api_me():
    u = request.api_user
    if request.method == "POST":
        apply_profile(u, {"bio": str(_api_body().get("bio", ""))})
        u = safe_db(lambda c: c.execute("SELECT id,username,bio,avatar,created_at,email,email_verified,picture_url,display_name,google_sub,password_hash,instagram,youtube,location FROM users WHERE id=?", (u["id"],)).fetchone(), u)
    n = safe_db(lambda c: c.execute("SELECT COUNT(*) FROM watchlist WHERE user_id=?", (u["id"],)).fetchone()[0], 0)
    r = safe_db(lambda c: c.execute("SELECT COUNT(*) FROM reviews WHERE user_id=?", (u["id"],)).fetchone()[0], 0)
    return _api_json({"ok": True, "user": _api_public(u), "stats": {"list": n, "reviews": r}})

@app.route("/api/v1/home")
def api_home():
    sec = home_sections()
    trending = unhidden(sec.get("trending") or [])
    hero = [m for m in trending if m.get("bannerImage")][:6] or trending[:6]
    feat = featured_cards()
    if feat:
        ids = {m["id"] for m in feat}
        hero = feat + [m for m in hero if m["id"] not in ids]
        hero = hero[:7]
    return _api_json({"ok": True, "hero": [_card_json(m) for m in hero], "trending": [_card_json(m) for m in trending],
                      "top": [_card_json(m) for m in unhidden(sec.get("top") or [])], "airing": [_card_json(m) for m in unhidden(sec.get("airing") or [])],
                      "upcoming": [_card_json(m) for m in unhidden(sec.get("upcoming") or [])],
                      "hindi": [_card_json(m) for m in unhidden((sec.get("hindi") or [])[:12])],
                      "genres": active_genres(), "news": [_news_json(n) for n in all_news(6)], "announcement": announcement()}, cache=60)

@app.route("/api/v1/browse")
def api_browse():
    a = request.args
    try:
        page_no = max(1, min(int(a.get("page", 1)), 50))
    except ValueError:
        page_no = 1
    def num(k):
        try:
            return int(a.get(k)) if a.get(k) else None
        except ValueError:
            return None
    q = (a.get("q") or "").strip()[:80] or None
    try:
        media, more = browse_anime(category=a.get("category") if a.get("category") in CATEGORIES else "trending", genre=a.get("genre") or None,
                                   search=q, page=page_no, per_page=24, fmt=a.get("format"), status=a.get("status"), sort=a.get("sort"),
                                   year=num("year"), score=num("score"))
    except Exception:
        return _api_err("Anime data is busy. Please try again.", 503)
    return _api_json({"ok": True, "items": [_card_json(m) for m in media], "hasNext": more, "page": page_no}, cache=60)

@app.route("/api/v1/genres")
def api_genres():
    return _api_json({"ok": True, "genres": active_genres(),
                      "formats": [{"id": k, "label": v} for k, v in FORMATS.items()],
                      "statuses": [{"id": k, "label": v} for k, v in STATUSES.items()],
                      "sorts": [{"id": k, "label": v} for k, v in SORTS.items()]}, cache=300)

_rand_pool = {}

def _random_pool(genre):
    """A few cached pages of popular anime per genre, so the dice answers instantly after the first use."""
    hit = _rand_pool.get(genre)
    if hit and time.time() - hit[0] < 1800 and hit[1]:
        return hit[1]
    items = []
    for pg in random.sample(range(1, 9), 2):
        try:
            media, _ = browse_anime(category="popular", genre=genre, page=pg, per_page=40)
        except Exception:
            continue
        items += [m for m in media if m and m.get("id")]
    if items:
        _rand_pool[genre] = (time.time(), items)
    elif hit:
        return hit[1]
    return items

@app.route("/api/v1/random")
def api_random():
    g = request.args.get("genre") or None
    g = g if g in ALL_GENRES else None
    pool = _random_pool(g)
    if not pool:
        return _api_err("Couldn't pick one right now. Please try again.", 503)
    skip = request.args.get("not", type=int)
    pick = random.choice([m for m in pool if m["id"] != skip] or pool)
    return _api_json({"ok": True, "anime": _card_json(pick)})

def _related_json(anime_id):
    q = """query ($id: Int) { Media(id: $id, type: ANIME) { genres
        relations { edges { relationType node { id type format status season seasonYear isAdult genres averageScore episodes
            title { romaji english } coverImage { large extraLarge } } } }
        recommendations(perPage: 14, sort: RATING_DESC) { nodes { mediaRecommendation { id type format status season seasonYear isAdult genres averageScore episodes
            title { romaji english } coverImage { large extraLarge } } } } } }"""
    m = anilist(q, {"id": anime_id})["Media"]
    ok = lambda n: n and n.get("type") == "ANIME" and not n.get("isAdult") and not any(g in BLOCKED_GENRES for g in n.get("genres") or []) and n["id"] != anime_id
    seasons, upcoming, extras, seen = [], [], [], {anime_id}
    for e in m["relations"]["edges"]:
        n = e["node"]
        if not ok(n) or n["id"] in seen or n["id"] in hidden_ids():
            continue
        seen.add(n["id"])
        card = _card_json(n); card["relation"] = REL_NAMES.get(e["relationType"], e["relationType"].title())
        if e["relationType"] in ("PREQUEL", "PARENT"):
            card["relation"] = "Previous season" if e["relationType"] == "PREQUEL" else "Main story"
        elif e["relationType"] == "SEQUEL":
            card["relation"] = "Next season"
        if n.get("status") == "NOT_YET_RELEASED":
            upcoming.append(card)
        elif e["relationType"] in REL_SEASON_TYPES and n.get("format") not in ("OVA", "ONA", "SPECIAL", "MOVIE"):
            seasons.append(card)
        elif n.get("format") in ("MOVIE", "OVA", "ONA", "SPECIAL") or e["relationType"] in REL_NAMES:
            extras.append(card)
    seasons.sort(key=lambda c: (c["year"] or 9999))
    similar = []
    for node in m["recommendations"]["nodes"]:
        n = node.get("mediaRecommendation")
        if ok(n) and n["id"] not in seen and n["id"] not in hidden_ids():
            seen.add(n["id"]); similar.append(_card_json(n))
    same = []
    for g in [x for x in (m.get("genres") or []) if x not in BLOCKED_GENRES][:2]:
        try:
            media, _ = browse_anime(category="popular", genre=g, per_page=16)
        except Exception:
            continue
        for n in media:
            if n["id"] not in seen:
                seen.add(n["id"]); same.append(_card_json(n))
        if len(same) >= 12:
            break
    return {"seasons": seasons, "upcoming": upcoming, "extras": extras, "similar": similar[:12], "sameGenre": same[:12],
            "genres": [x for x in (m.get("genres") or []) if x not in BLOCKED_GENRES]}

@app.route("/api/v1/anime/<int:anime_id>/related")
def api_anime_related(anime_id):
    if anime_id in hidden_ids():
        return _api_err("Anime not found.", 404)
    try:
        return _api_json({"ok": True, **_related_json(anime_id)}, cache=600)
    except LookupError:
        return _api_err("Anime not found.", 404)
    except Exception:
        return _api_err("Related anime are busy. Please try again.", 503)

@app.route("/api/v1/schedule")
def api_schedule():
    try:
        media = _page(RICH_FIELDS + " nextAiringEpisode { airingAt episode }", 40, "POPULARITY_DESC", ", status: RELEASING")
    except Exception:
        return _api_err("Schedule is busy. Please try again.", 503)
    items = sorted([m for m in media if m.get("nextAiringEpisode")], key=lambda m: m["nextAiringEpisode"]["airingAt"])
    return _api_json({"ok": True, "items": [_card_json(m) for m in items]}, cache=300)

@app.route("/api/v1/anime/<int:anime_id>")
def api_anime(anime_id):
    try:
        a = get_anime(anime_id)
    except LookupError:
        return _api_err("Anime not found.", 404)
    except Exception:
        return _api_err("Anime data is busy. Please try again.", 503)
    out = _card_json(a)
    out.update({"description": _plain(a.get("description"), 3000), "duration": a.get("duration"), "source": a.get("source"), "favourites": a.get("favourites"),
                "studios": [n["name"] for n in (a.get("studios") or {}).get("nodes", [])], "start": fdate(a.get("startDate")), "end": fdate(a.get("endDate")),
                "seasonLabel": season_label(a), "hindi": bool(has_hindi(a)),
                "trailer": ({"site": (a.get("trailer") or {}).get("site"), "id": (a.get("trailer") or {}).get("id")}
                            if (a.get("trailer") or {}).get("site") == "youtube" and re.fullmatch(r"[A-Za-z0-9_-]{6,20}", str((a.get("trailer") or {}).get("id") or "")) else None),
                "watch": [{"site": x["site"], "url": x["url"]} for x in (a.get("externalLinks") or [])
                          if x.get("type") == "STREAMING" and _https(x.get("url"))][:8],
                "officialLinks": [{"site": x["site"], "url": x["url"]} for x in (a.get("externalLinks") or [])
                          if x.get("type") == "INFO" and _https(x.get("url"))][:4]})
    u = _api_user()
    out["inList"] = None
    if u:
        row = safe_db(lambda c: c.execute("SELECT status FROM watchlist WHERE user_id=? AND anime_id=?", (u["id"], anime_id)).fetchone(), None)
        out["inList"] = row["status"] if row else None
    out["reviews"] = [{"user": r["username"], "rating": r["rating"], "body": r["body"], "at": (r["created_at"] or "")[:10]} for r in
        safe_db(lambda c: c.execute("SELECT u.username,r.rating,r.body,r.created_at FROM reviews r JOIN users u ON u.id=r.user_id WHERE r.anime_id=? ORDER BY r.created_at DESC LIMIT 20", (anime_id,)).fetchall(), [])]
    return _api_json({"ok": True, "anime": out}, cache=60 if not u else 0)

@app.route("/api/v1/anime/<int:anime_id>/review", methods=["POST"])
@api_auth
def api_review(anime_id):
    d = _api_body(); u = request.api_user
    try:
        rating = int(d.get("rating"))
    except (TypeError, ValueError):
        return _api_err("Choose a rating from 1 to 10.")
    body = str(d.get("body", "")).strip()[:2000]
    if not 1 <= rating <= 10 or len(body) < 3:
        return _api_err("Write a short review and choose a rating from 1 to 10.")
    if rate_count("apireview", str(u["id"]), 600) >= 10:
        return _api_err("You are doing that too fast. Please wait a few minutes.", 429)
    rate_hit("apireview", str(u["id"]))
    title = str(d.get("title", "")).strip()[:200] or "Anime #%d" % anime_id
    with db() as c:
        c.execute("INSERT INTO reviews(user_id,anime_id,anime_title,rating,body) VALUES(?,?,?,?,?)", (u["id"], anime_id, title, rating, body))
    return _api_json({"ok": True}, 201)

@app.route("/api/v1/news/categories")
def api_news_cats():
    items = news_pool()
    counts = {c: sum(1 for n in items if c in news_cats(n)) for c in NEWS_CATS}
    return _api_json({"ok": True, "categories": [{"name": c, "count": counts[c]} for c in NEWS_CATS if counts[c]]}, cache=300)

@app.route("/api/v1/news")
def api_news():
    try:
        pn = max(1, min(int(request.args.get("page", 1)), 5))
    except ValueError:
        pn = 1
    items = news_pool(wait=True)
    cat = request.args.get("cat", "")
    if cat in NEWS_CATS:
        items = [n for n in items if cat in news_cats(n)]
    q = re.sub(r"[^\w\s-]", "", (request.args.get("q") or "").lower())[:40].strip()
    if q:
        words = q.split()
        items = [n for n in items if all(w in (n["title"] + " " + (n.get("summary") or "")).lower() for w in words)]
    return _api_json({"ok": True, "items": [_news_json(n) for n in items[(pn - 1) * 12: pn * 12]], "hasNext": len(items) > pn * 12}, cache=120)

@app.route("/api/v1/news/<key>")
def api_news_article(key):
    if not re.fullmatch(r"[a-z]{1,3}[0-9a-f]{1,16}", key):
        return _api_err("Story not found.", 404)
    n = find_news(key)
    if not n:
        return _api_err("Story not found.", 404)
    related = [x for x in all_news(14) if x["key"] != key][:6]
    return _api_json({"ok": True, "article": _news_json(n, full=True), "related": [_news_json(x) for x in related]}, cache=120)

@app.route("/api/v1/list")
@api_auth
def api_list():
    u = request.api_user
    rows = safe_db(lambda c: c.execute("SELECT anime_id,anime_title,status,added_at FROM watchlist WHERE user_id=? ORDER BY added_at DESC", (u["id"],)).fetchall(), [])
    posters = poster_map([r["anime_id"] for r in rows][:150])
    items = []
    for r in rows:
        p = posters.get(r["anime_id"]) or {}
        items.append({"id": r["anime_id"], "title": r["anime_title"], "status": r["status"], "image": (p.get("coverImage") or {}).get("large", ""),
                      "episodes": p.get("episodes"), "format": (p.get("format") or "").replace("_", " ")})
    return _api_json({"ok": True, "items": items})

@app.route("/api/v1/list/<int:anime_id>", methods=["POST", "DELETE"])
@api_auth
def api_list_set(anime_id):
    u = request.api_user
    if request.method == "DELETE":
        with db() as c:
            c.execute("DELETE FROM watchlist WHERE user_id=? AND anime_id=?", (u["id"], anime_id))
        return _api_json({"ok": True, "status": None})
    d = _api_body()
    status = d.get("status") if d.get("status") in ("Plan to Watch", "Watching", "Completed", "Dropped") else "Plan to Watch"
    title = str(d.get("title", "")).strip()[:200] or "Anime #%d" % anime_id
    with db() as c:
        if c.execute("SELECT 1 FROM watchlist WHERE user_id=? AND anime_id=?", (u["id"], anime_id)).fetchone():
            c.execute("UPDATE watchlist SET status=? WHERE user_id=? AND anime_id=?", (status, u["id"], anime_id))
        else:
            c.execute("INSERT INTO watchlist(user_id,anime_id,anime_title,status) VALUES(?,?,?,?)", (u["id"], anime_id, title, status))
    return _api_json({"ok": True, "status": status})

@app.route("/api/v1/notifications")
@api_auth
def api_notifications():
    """Latest stories plus airing alerts for anime on the user's list. The app remembers what it has already shown."""
    u = request.api_user
    items = [{"id": "n-" + n["key"], "type": "news", "title": n["title"], "body": n.get("summary", ""), "image": n.get("image", ""),
              "ts": int(n.get("ts") or 0), "newsKey": n["key"]} for n in all_news(8)]
    try:
        ids = [r["anime_id"] for r in safe_db(lambda c: c.execute("SELECT anime_id FROM watchlist WHERE user_id=? AND status IN ('Watching','Plan to Watch')", (u["id"],)).fetchall(), [])][:40]
        if ids:
            q = "query ($ids: [Int]) { Page(page: 1, perPage: 50) { media(id_in: $ids, type: ANIME, status: RELEASING) { id title { romaji english } coverImage { large } nextAiringEpisode { airingAt episode } } } }"
            for m in anilist(q, {"ids": ids})["Page"]["media"]:
                n = m.get("nextAiringEpisode")
                if n and n["airingAt"] - time.time() < 3 * 86400:
                    nm = (m["title"].get("english") or m["title"].get("romaji"))
                    items.append({"id": "a-%d-%d" % (m["id"], n["episode"]), "type": "airing", "title": "Episode %d of %s airs soon" % (n["episode"], nm),
                                  "body": "Airs " + datetime.fromtimestamp(n["airingAt"], timezone.utc).strftime("%b %d, %H:%M UTC"), "image": m["coverImage"]["large"],
                                  "ts": int(n["airingAt"]), "animeId": m["id"]})
    except Exception:
        pass
    items.sort(key=lambda x: x["ts"], reverse=True)
    return _api_json({"ok": True, "items": items[:30]})

# ---- Email accounts (any provider) and e-mail codes ------------------------------------
EMAIL_RE = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+")
CODE_TTL, CODE_TRIES = 15 * 60, 5

def clean_email(v):
    v = str(v or "").strip().lower()
    if len(v) > 254 or not EMAIL_RE.fullmatch(v) or v.endswith(".invalid") or ".." in v:
        return None
    return v

def _code_hash(uid, purpose, code):
    return hmac.new(app.secret_key.encode() if isinstance(app.secret_key, str) else app.secret_key,
                    ("%s|%s|%s" % (uid, purpose, code)).encode(), hashlib.sha256).hexdigest()

def _send_code(user, purpose, to_addr):
    """Creates a fresh 6-digit code (old ones for this purpose are dropped) and e-mails it."""
    code = "%06d" % secrets.randbelow(1000000)
    with db() as c:
        c.execute("DELETE FROM email_codes WHERE user_id=? AND purpose=?", (user["id"], purpose))
        c.execute("INSERT INTO email_codes(user_id,purpose,code_hash,expires,new_email) VALUES(?,?,?,?,?)",
                  (user["id"], purpose, _code_hash(user["id"], purpose, code), time.time() + CODE_TTL, to_addr if purpose == "change" else ""))
    what = {"verify": "confirm your email address", "reset": "reset your password", "change": "confirm your new email address"}[purpose]
    send_mail_async("Your Zenith Verse code: %s" % code,
                    "Hi %s,\n\nUse this code to %s on Zenith Verse:\n\n    %s\n\nIt works for 15 minutes. "
                    "If you did not ask for it, you can ignore this message - nobody can use your account without the code.\n\n- Zenith Verse"
                    % (user["username"], what, code), to_addr=to_addr)
    return code

def _check_code(user, purpose, code):
    """Returns (ok, error, new_email). Wrong guesses are counted; after 5 the code is burned."""
    code = re.sub(r"\D", "", str(code or ""))[:6]
    with db() as c:
        row = c.execute("SELECT * FROM email_codes WHERE user_id=? AND purpose=? ORDER BY id DESC LIMIT 1", (user["id"], purpose)).fetchone()
        if not row or row["expires"] < time.time():
            return False, "That code has expired. Ask for a new one.", ""
        if row["attempts"] >= CODE_TRIES:
            c.execute("DELETE FROM email_codes WHERE id=?", (row["id"],))
            return False, "Too many wrong tries. Ask for a new code.", ""
        if len(code) != 6 or not hmac.compare_digest(row["code_hash"], _code_hash(user["id"], purpose, code)):
            c.execute("UPDATE email_codes SET attempts=attempts+1 WHERE id=?", (row["id"],))
            return False, "That code is not right. Check it and try again.", ""
        c.execute("DELETE FROM email_codes WHERE id=?", (row["id"],))
        return True, "", row["new_email"]

def _user_by_email(email):
    return safe_db(lambda c: c.execute("SELECT * FROM users WHERE lower(email)=?", (email,)).fetchone(), None)

def _user_by_id(uid):
    return safe_db(lambda c: c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone(), None)

def _mail_gate():
    if not mail_configured():
        return _api_err("Email codes are not available right now. Please try again later.", 503)
    return None

@app.route("/api/v1/auth/email/register", methods=["POST"])
def api_email_register():
    d = _api_body(); ip = client_ip()
    g_ = _mail_gate()
    if g_: return g_
    username, password = str(d.get("username", "")).strip(), str(d.get("password", ""))
    email = clean_email(d.get("email"))
    if rate_count("signup", ip, 3600) >= 5:
        return _api_err("Too many sign-ups from your network. Try again in an hour.", 429)
    if not email:
        return _api_err("Enter a valid email address, like name@example.com.")
    if not USERNAME_RE.fullmatch(username):
        return _api_err("Username must be 3–30 characters: letters, numbers, dot, dash or underscore.")
    if name_reserved(username):
        return _api_err("That username is reserved. Please choose another one.")
    pp = password_problem(password, username)
    if pp:
        return _api_err(pp)
    if not verify_human({"captcha_token": str(d.get("captchaToken", "")), "captcha_answer": str(d.get("captchaAnswer", ""))}):
        return _api_err("Human check failed. Type the characters from the new image.")
    try:
        with db() as conn:
            old = conn.execute("SELECT id,email_verified,google_sub FROM users WHERE lower(email)=?", (email,)).fetchone()
            if old and (old["email_verified"] or old["google_sub"]):
                return _api_err("That email already has an account. Log in, or use Forgot password.", 409)
            if old:                                              # never verified: nobody owns it yet, safe to replace
                conn.execute("DELETE FROM email_codes WHERE user_id=?", (old["id"],))
                conn.execute("DELETE FROM users WHERE id=?", (old["id"],))
            if conn.execute("SELECT 1 FROM users WHERE lower(username)=lower(?)", (username,)).fetchone():
                return _api_err("That username is already taken.", 409)
            cur = conn.execute("INSERT INTO users(username,email,password_hash,is_verified,email_verified) VALUES(?,?,?,1,0)",
                               (username, email, hash_pw(password)))
            uid = cur.lastrowid
    except sqlite3.IntegrityError:
        return _api_err("That username or email is already taken.", 409)
    rate_hit("signup", ip)
    _send_code(_user_by_id(uid), "verify", email)
    return _api_json({"ok": True, "needVerify": True, "email": email}, 201)

@app.route("/api/v1/auth/email/resend", methods=["POST"])
def api_email_resend():
    d = _api_body(); ip = client_ip()
    g_ = _mail_gate()
    if g_: return g_
    email = clean_email(d.get("email"))
    if rate_count("mailsend_ip", ip, 3600) >= 12 or (email and rate_count("mailsend", email, 3600) >= 5):
        return _api_err("Too many emails requested. Please wait a while and try again.", 429)
    rate_hit("mailsend_ip", ip)
    if email:
        rate_hit("mailsend", email)
        u = _user_by_email(email)
        if u and not u["email_verified"] and not u["google_sub"]:
            _send_code(u, "verify", email)
    return _api_json({"ok": True, "message": "If that email is waiting for verification, a new code is on its way."})

@app.route("/api/v1/auth/email/verify", methods=["POST"])
def api_email_verify():
    d = _api_body(); ip = client_ip()
    email = clean_email(d.get("email"))
    if rate_count("codefail_ip", ip, 900) >= 20:
        return _api_err("Too many tries. Please wait 15 minutes.", 429)
    u = _user_by_email(email) if email else None
    if not u:
        rate_hit("codefail_ip", ip)
        return _api_err("That code is not right. Check it and try again.", 400)
    ok, err, _ = _check_code(u, "verify", d.get("code"))
    if not ok:
        rate_hit("codefail_ip", ip)
        return _api_err(err, 400)
    with db() as c:
        c.execute("UPDATE users SET email_verified=1 WHERE id=?", (u["id"],))
    return _api_json(_api_login_payload(_user_by_id(u["id"])))

@app.route("/api/v1/auth/password/forgot", methods=["POST"])
def api_password_forgot():
    d = _api_body(); ip = client_ip()
    g_ = _mail_gate()
    if g_: return g_
    email = clean_email(d.get("email"))
    if not email:
        return _api_err("Enter the email address of your account.")
    if rate_count("mailsend_ip", ip, 3600) >= 12 or rate_count("mailsend", email, 3600) >= 5:
        return _api_err("Too many emails requested. Please wait a while and try again.", 429)
    rate_hit("mailsend_ip", ip); rate_hit("mailsend", email)
    u = _user_by_email(email)
    if u and (u["email_verified"] or u["google_sub"]):
        _send_code(u, "reset", email)
    return _api_json({"ok": True, "message": "If that email has an account, a reset code is on its way."})

@app.route("/api/v1/auth/password/reset", methods=["POST"])
def api_password_reset():
    d = _api_body(); ip = client_ip()
    email = clean_email(d.get("email")); password = str(d.get("password", ""))
    if rate_count("codefail_ip", ip, 900) >= 20:
        return _api_err("Too many tries. Please wait 15 minutes.", 429)
    u = _user_by_email(email) if email else None
    if not u:
        rate_hit("codefail_ip", ip)
        return _api_err("That code is not right. Check it and try again.", 400)
    pp = password_problem(password, u["username"])
    if pp:
        return _api_err(pp)
    ok, err, _ = _check_code(u, "reset", d.get("code"))
    if not ok:
        rate_hit("codefail_ip", ip)
        return _api_err(err, 400)
    with db() as c:
        c.execute("UPDATE users SET password_hash=?, email_verified=1 WHERE id=?", (hash_pw(password), u["id"]))
    return _api_json({"ok": True, "message": "Password changed. You can log in now."})

@app.route("/api/v1/me/email", methods=["POST"])
@api_auth
def api_change_email():
    u = request.api_user; d = _api_body()
    g_ = _mail_gate()
    if g_: return g_
    new = clean_email(d.get("email"))
    if not new:
        return _api_err("Enter a valid email address, like name@example.com.")
    if rate_count("mailsend_user", str(u["id"]), 3600) >= 5:
        return _api_err("Too many emails requested. Please wait a while and try again.", 429)
    if not check_password_hash(u["password_hash"], str(d.get("password", ""))[:200]):
        rate_hit("mailsend_user", str(u["id"]))
        return _api_err("Password is not right.", 403)
    other = _user_by_email(new)
    if other and other["id"] != u["id"]:
        return _api_err("That email is used by another account.", 409)
    rate_hit("mailsend_user", str(u["id"]))
    _send_code(u, "change", new)
    return _api_json({"ok": True, "email": new})

@app.route("/api/v1/me/delete", methods=["POST"])
@api_auth
def api_delete_account():
    u = request.api_user; d = _api_body()
    if is_owner_row(u):
        return _api_err("The owner account can't be deleted here.", 403)
    if rate_count("delacct", str(u["id"]), 3600) >= 5:
        return _api_err("Too many tries. Please wait a while.", 429)
    if not check_password_hash(u["password_hash"], str(d.get("password", ""))[:200]):
        rate_hit("delacct", str(u["id"]))
        return _api_err("Password is not right.", 403)
    with db() as c:
        delete_user_data(c, u["id"])
    sec_log("account_deleted", u["username"], "app")
    return _api_json({"ok": True})

@app.route("/api/v1/me/email/confirm", methods=["POST"])
@api_auth
def api_change_email_confirm():
    u = request.api_user; d = _api_body()
    if rate_count("codefail_user", str(u["id"]), 900) >= 10:
        return _api_err("Too many tries. Please wait 15 minutes.", 429)
    ok, err, new = _check_code(u, "change", d.get("code"))
    if not ok:
        rate_hit("codefail_user", str(u["id"]))
        return _api_err(err, 400)
    try:
        with db() as c:
            c.execute("UPDATE users SET email=?, email_verified=1 WHERE id=?", (new, u["id"]))
    except sqlite3.IntegrityError:
        return _api_err("That email is used by another account.", 409)
    return _api_json({"ok": True, "user": _api_public(_user_by_id(u["id"]))})

def _unique_username(email, name):
    base = re.sub(r"[^A-Za-z0-9_.-]", "", (email.split("@")[0] or name or "user"))[:22] or "user"
    if len(base) < 3: base = (base + "user")[:8]
    for i in range(60):
        cand = base if i == 0 else "%s%d" % (base, secrets.randbelow(9000) + 1000)
        if USERNAME_RE.fullmatch(cand) and not name_reserved(cand) and not safe_db(
                lambda c: c.execute("SELECT 1 FROM users WHERE lower(username)=lower(?)", (cand,)).fetchone(), None):
            return cand
    return "viewer%d" % secrets.randbelow(10**8)

@app.route("/api/v1/me/profile", methods=["POST"])
@api_auth
def api_profile():
    u = request.api_user; d = _api_body()
    err, _ = apply_profile(u, d)
    if err:
        return _api_err(err, 400)
    u2 = safe_db(lambda c: c.execute("SELECT %s FROM users WHERE id=?" % "id,username,bio,avatar,created_at,email,email_verified,picture_url,display_name,google_sub,password_hash,instagram,youtube,location", (u["id"],)).fetchone(), u)
    return _api_json({"ok": True, "user": _api_public(u2)})

@app.route("/api/v1/me/avatar", methods=["POST"])
@api_auth
def api_avatar():
    u = request.api_user
    if rate_count("avatar", str(u["id"]), 3600) >= 10:
        return _api_err("Too many picture changes. Try again later.", 429)
    rate_hit("avatar", str(u["id"]))
    old = u["avatar"]
    if request.form.get("remove") == "1":
        name = ""
    else:
        f = request.files.get("avatar")
        if not f or not f.filename or not safe_image_name(f.filename):
            return _api_err("Choose a PNG, JPG or WEBP picture.", 400)
        try:
            name = save_avatar(f, u["id"])
        except Exception:
            return _api_err("That file is not a valid picture.", 400)
    with db() as c:
        c.execute("UPDATE users SET avatar=? WHERE id=?", (name, u["id"]))
    if old and "/" not in old:
        try:
            (UPLOAD_DIR / old).unlink()
        except OSError:
            pass
    u2 = safe_db(lambda c: c.execute("SELECT %s FROM users WHERE id=?" % "id,username,bio,avatar,created_at,email,email_verified,picture_url,display_name,google_sub,password_hash,instagram,youtube,location", (u["id"],)).fetchone(), u)
    return _api_json({"ok": True, "user": _api_public(u2)})


@app.route("/api/v1/<path:_rest>", methods=["GET", "POST", "DELETE"])
def api_not_found(_rest):
    return _api_err("Unknown endpoint.", 404)

@app.route("/random")
def random_anime():
    g = request.args.get("genre")
    g = g if g in ALL_GENRES else None
    try:
        media = _random_pool(g)
        if media:
            return redirect(url_for("anime_detail", anime_id=random.choice(media)["id"]))
    except Exception:
        pass
    flash("Couldn't pick one right now, please try again.")
    return redirect(url_for("home"))

@app.route("/.well-known/security.txt")
def security_txt():
    exp = (datetime.now(timezone.utc) + timedelta(days=300)).strftime("%Y-%m-%dT00:00:00Z")
    return Response("Contact: mailto:%s\nExpires: %s\nPreferred-Languages: en\nPolicy: https://github.com/zenithverse-anime/Zenith_Verse/blob/main/SECURITY.md\n" % (CONTACT_EMAIL or "zenithverse07@gmail.com", exp), mimetype="text/plain")

@app.route("/robots.txt")
def robots():
    base = request.url_root.rstrip("/")
    return Response("User-agent: *\nDisallow: /login\nDisallow: /register\nDisallow: /watchlist\nDisallow: /api/\nDisallow: /fragment/\nDisallow: /captcha/\nAllow: /\n\nSitemap: %s/sitemap.xml\n" % base, mimetype="text/plain")

@app.route("/sitemap.xml")
def sitemap():
    base = request.url_root.rstrip("/")
    paths = ["/", "/?audio=hindi", "/news", "/about", "/privacy"] + ["/?cat=" + c for c in CATEGORIES] + ["/?genre=" + g.replace(" ", "%20") for g in GENRES]
    body = "".join("<url><loc>%s</loc></url>" % escape(base + p) for p in paths)
    return Response('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">%s</urlset>' % body, mimetype="application/xml")

def _cat_icon_png(size, maskable=False):
    """Black cat app icon (drawn with Pillow). Maskable icons keep the art inside the safe centre."""
    from PIL import Image, ImageDraw
    S = size * 4
    bgc = (243, 242, 238)
    im = Image.new("RGB", (S, S), bgc)
    d = ImageDraw.Draw(im)
    k = S * (0.62 if maskable else 0.74) / 24.0
    o = (S - 24 * k) / 2
    P = lambda x, y: (o + x * k, o + y * k)
    pts = [(3.6, 2.8), (8.8, 6.2), (10.5, 6.6), (13.5, 6.6), (15.2, 6.2), (20.4, 2.8), (20.8, 6), (20.1, 9.9), (21.7, 14.6), (19.5, 18.5), (15.8, 20.6), (12, 21.2), (8.2, 20.6), (4.5, 18.5), (2.3, 14.6), (3.9, 9.9), (3.2, 6)]
    d.polygon([P(*p) for p in pts], fill=(17, 17, 17))
    for cx in (8.7, 15.3):
        x, y = P(cx, 13); rx, ry = 1.5 * k, 1.8 * k
        d.ellipse((x - rx, y - ry, x + rx, y + ry), fill=(233, 180, 87))
        d.rounded_rectangle((x - .4 * k, y - 1.2 * k, x + .4 * k, y + 1.2 * k), radius=int(.4 * k), fill=(17, 17, 17))
    d.polygon([P(11, 16.2), P(13, 16.2), P(12, 17.2)], fill=(214, 140, 150))
    if not maskable:
        m = Image.new("L", (S, S), 0); ImageDraw.Draw(m).rounded_rectangle((0, 0, S, S), radius=int(S * 0.22), fill=255)
        out = Image.new("RGB", (S, S), bgc); out.paste(im, mask=m); im = out
    return im.resize((size, size), Image.LANCZOS)

@app.route("/icon-<int:size>.png")
def icon_png(size):
    if size not in (96, 144, 180, 192, 256, 384, 512):
        abort(404)
    buf = io.BytesIO(); _cat_icon_png(size).save(buf, "PNG")
    r = Response(buf.getvalue(), mimetype="image/png"); r.headers["Cache-Control"] = "public, max-age=604800"; return r

@app.route("/icon-maskable-512.png")
def icon_maskable():
    buf = io.BytesIO(); _cat_icon_png(512, True).save(buf, "PNG")
    r = Response(buf.getvalue(), mimetype="image/png"); r.headers["Cache-Control"] = "public, max-age=604800"; return r

@app.route("/manifest.webmanifest")
def manifest():
    return Response(json.dumps({"name": "Zenith Verse", "short_name": "Zenith", "id": "/", "start_url": "/?source=app", "scope": "/", "display": "standalone",
        "orientation": "portrait-primary", "background_color": "#f3f2ee", "theme_color": "#f3f2ee", "description": SITE_DESC, "categories": ["entertainment"],
        "icons": [{"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                  {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                  {"src": "/icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}],
        "shortcuts": [{"name": "My list", "url": "/watchlist"}, {"name": "Anime news", "url": "/news"}, {"name": "Airing now", "url": "/?cat=airing"}]}),
        mimetype="application/manifest+json")

@app.route("/icon.svg")
def icon_svg():
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><rect width="24" height="24" rx="5.500" fill="#f3f2ee"/>'
           '<path fill="#111" d="M3.600 2.800l5.200 3.400a9.500 9.500 0 0 1 6.400 0l5.200-3.400c.5 2.600.4 5-.3 7.100 1 1.400 1.600 3 1.600 4.700 0 4.300-4 7.200-8.700 7.200S3.300 18.900 3.300 14.600c0-1.700.6-3.300 1.600-4.700-.7-2.100-.8-4.500-.3-7.100z"/>'
           '<ellipse cx="8.700" cy="13" rx="1.500" ry="1.800" fill="#e9b457"/><ellipse cx="15.300" cy="13" rx="1.500" ry="1.800" fill="#e9b457"/></svg>')
    r = Response(svg, mimetype="image/svg+xml"); r.headers["Cache-Control"] = "public, max-age=86400"; return r

SW_JS = r"""/* Zenith Verse service worker: keeps the app opening even with a weak connection. */
const V = 'zv-v18', OFFLINE = '/offline';
self.addEventListener('install', e => { e.waitUntil(caches.open(V).then(c => c.addAll([OFFLINE, '/icon-192.png', '/icon-512.png'])).then(() => self.skipWaiting())); });
self.addEventListener('activate', e => { e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== V).map(k => caches.delete(k)))).then(() => self.clients.claim())); });
self.addEventListener('fetch', e => {
  const r = e.request;
  if (r.method !== 'GET') return;
  const u = new URL(r.url);
  if (u.origin !== location.origin) return;
  if (r.mode === 'navigate') { e.respondWith(fetch(r).catch(() => caches.match(OFFLINE))); return; }
  if (/\.(png|svg|webp|jpg|woff2?)$/.test(u.pathname)) { e.respondWith(caches.match(r).then(h => h || fetch(r).then(res => { const c = res.clone(); caches.open(V).then(x => x.put(r, c)); return res; }))); }
});
"""

@app.route("/sw.js")
def service_worker():
    r = Response(SW_JS, mimetype="application/javascript"); r.headers["Cache-Control"] = "no-cache"; r.headers["Service-Worker-Allowed"] = "/"; return r

@app.route("/offline")
def offline_page():
    return page("You are offline", """<section class="errpage"><h1>You are offline</h1>
      <p class="muted">Zenith Verse needs the internet to load anime. Check your connection and try again.</p>
      <p><a class="btn" href="/">Try again</a></p></section>""")

@app.route("/.well-known/assetlinks.json")
def assetlinks():
    """Needed only when the website is wrapped as an Android app (TWA). Set ANDROID_PACKAGE and ANDROID_SHA256 in the WSGI file."""
    pkg, sha = os.environ.get("ANDROID_PACKAGE", "").strip(), os.environ.get("ANDROID_SHA256", "").strip()
    if not pkg or not sha:
        abort(404)
    return Response(json.dumps([{"relation": ["delegate_permission/common.handle_all_urls"],
                                 "target": {"namespace": "android_app", "package_name": pkg, "sha256_cert_fingerprints": [sha]}}]), mimetype="application/json")

def error_page(code, title, msg):
    if request.path.startswith("/api/v1/"):              # the mobile app always gets JSON, never a web page
        return _api_json({"ok": False, "error": msg}, code)
    try:
        return page(title, """<section class="errpage"><div class="big">%d</div><h1>%s</h1><p class="muted">%s</p>
        <p><a class="btn" href="{{ url_for('home') }}">Back to home</a> &nbsp; <a class="btn secondary" href="{{ url_for('random_anime') }}" style="background:#2a2840">{{ ico("dice") }} Surprise me</a></p></section>""" % (code, title, msg)), code
    except Exception:
        return "%s: %s" % (code, title), code

@app.errorhandler(sqlite3.Error)
def database_error(e):
    app.logger.exception("database error")
    return error_page(503, "Just a moment", "The site is busy saving data. Please wait a few seconds and try again.")

@app.errorhandler(404)
def not_found(_):
    return error_page(404, "Page not found", "That page doesn't exist, or the anime was removed.")

@app.errorhandler(429)
def too_many(_):
    return error_page(429, "Slow down a little", "Too many requests from your network. Please wait a minute and try again.")

@app.errorhandler(500)
def server_error(_):
    return error_page(500, "Something went wrong", "Our side hiccuped. Please try again in a moment.")

@app.errorhandler(413)
def too_large(_):
    return "Image is too large. Maximum upload size is 3 MB.",413

init_db()   # safe to run every start (CREATE IF NOT EXISTS + small migrations); also needed under WSGI hosts

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=os.environ.get("FLASK_DEBUG") == "1")
