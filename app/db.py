import sqlite3, hashlib, secrets, json, time, hmac, re
from contextlib import contextmanager
from .config import DB_PATH
from .models import Profile, CITIES

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS users (
 id TEXT PRIMARY KEY, email TEXT UNIQUE, password_hash TEXT, profile TEXT NOT NULL,
 cart_version INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
 token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS cart_items (
 user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, dish_id TEXT NOT NULL,
 quantity INTEGER NOT NULL CHECK(quantity>0), PRIMARY KEY(user_id,dish_id)
);
CREATE TABLE IF NOT EXISTS confirmations (
 id_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 digest TEXT NOT NULL, expires_at REAL NOT NULL, used INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS orders (
 id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 snapshot TEXT NOT NULL, created_at REAL NOT NULL, cancelled INTEGER NOT NULL DEFAULT 0, cancelled_at REAL
);
CREATE INDEX IF NOT EXISTS orders_by_user ON orders(user_id,created_at);
CREATE INDEX IF NOT EXISTS confirmations_by_user ON confirmations(user_id);
CREATE TABLE IF NOT EXISTS group_links (
 token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_state (
 user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, state TEXT NOT NULL
);
"""
def connect():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn

def init():
    with connect() as conn:
        conn.executescript(SCHEMA)
        if "cancelled_at" not in [r[1] for r in conn.execute("PRAGMA table_info(orders)")]:
            conn.execute("ALTER TABLE orders ADD COLUMN cancelled_at REAL")

@contextmanager
def transaction():
    conn=connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally: conn.close()

def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()

def password_hash(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    result = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2**14, r=8,p=1).hex()
    return salt + ":" + result

def issue_token(conn, uid):
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO tokens VALUES(?,?,?)",(digest(token),uid,time.time()+30*86400))
    return token

def create_user(profile: Profile, email=None, password=None):
    if email:
        email = email.strip().lower()
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",email): raise ValueError("Enter a valid email address.")
    uid = secrets.token_hex(16)
    if not profile.address:
        profile.address = profile.city + " (city centre)"
    if profile.lat is None or profile.lng is None:
        profile.lat,profile.lng=CITIES[profile.city]
    try:
        with transaction() as conn:
            conn.execute("INSERT INTO users(id,email,password_hash,profile,created_at) VALUES(?,?,?,?,?)",
                (uid,email,password_hash(password) if password else None,profile.model_dump_json(),time.time()))
            token=issue_token(conn,uid)
    except sqlite3.IntegrityError: raise ValueError("An account already exists with that email.")
    return token,uid

def login(email,password):
    with transaction() as conn:
        row=conn.execute("SELECT * FROM users WHERE email=?",(email.strip().lower(),)).fetchone()
        if not row or not row["password_hash"]: raise ValueError("Invalid email or password.")
        candidate=password_hash(password,row["password_hash"].split(":")[0])
        if not hmac.compare_digest(candidate,row["password_hash"]): raise ValueError("Invalid email or password.")
        return issue_token(conn,row["id"]), row["id"]

def user_for_token(token):
    if not token or len(token)>512: return None
    with connect() as conn:
        row=conn.execute("SELECT user_id FROM tokens WHERE token_hash=? AND expires_at>?",(digest(token),time.time())).fetchone()
    return row["user_id"] if row else None

def profile_for(conn, uid):
    row=conn.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone()
    if not row: raise ValueError("User not found")
    return Profile.model_validate_json(row["profile"]), row["cart_version"]

def save_profile(uid,p):
    with transaction() as conn:
        if not p.address: p.address=p.city+" (city centre)"
        if p.lat is None or p.lng is None: p.lat,p.lng=CITIES[p.city]
        conn.execute("UPDATE users SET profile=?,cart_version=cart_version+1 WHERE id=?",(p.model_dump_json(),uid))
        conn.execute("DELETE FROM confirmations WHERE user_id=?",(uid,))
        conn.execute("DELETE FROM chat_state WHERE user_id=?",(uid,))
        # On a profile change, remove incompatible cart items atomically.
        from . import commerce
        for row in conn.execute("SELECT dish_id FROM cart_items WHERE user_id=?",(uid,)).fetchall():
            if commerce.reasons(commerce.DISHES[row["dish_id"]],p):
                conn.execute("DELETE FROM cart_items WHERE user_id=? AND dish_id=?",(uid,row["dish_id"]))
    return p

def read_profile(uid):
    with connect() as conn: return profile_for(conn,uid)[0]

def revoke(token):
    with transaction() as conn: conn.execute("DELETE FROM tokens WHERE token_hash=?",(digest(token),))

def read_state(uid):
    with connect() as conn:
        row=conn.execute("SELECT state FROM chat_state WHERE user_id=?",(uid,)).fetchone()
        return json.loads(row["state"]) if row else {}

def save_state(uid,state):
    with transaction() as conn:
        conn.execute("INSERT INTO chat_state VALUES (?,?) ON CONFLICT(user_id) DO UPDATE SET state=excluded.state",(uid,json.dumps(state)))

def invalidate_preview(uid):
    with transaction() as conn:
        conn.execute("DELETE FROM confirmations WHERE user_id=?",(uid,))
        conn.execute("DELETE FROM chat_state WHERE user_id=?",(uid,))

def create_group(uid):
    code=secrets.token_urlsafe(24)
    with transaction() as conn:
        conn.execute("DELETE FROM group_links WHERE user_id=?",(uid,))
        conn.execute("INSERT INTO group_links VALUES(?,?,?)",(digest(code),uid,time.time()+7200))
    return code

def group_owner(code):
    if not code or len(code)>128:return None
    with connect() as conn:
        row=conn.execute("SELECT user_id FROM group_links WHERE token_hash=? AND expires_at>?",(digest(code),time.time())).fetchone()
        return row["user_id"] if row else None

def revoke_group(uid):
    with transaction() as conn:conn.execute("DELETE FROM group_links WHERE user_id=?",(uid,))
