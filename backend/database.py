"""SQLite schema + seed data. Zero external DB setup for local/demo use."""
import hashlib
import json
import os
import secrets
import sqlite3
from datetime import date, timedelta

DB_PATH = os.environ.get(
    "BMP_DB",
    os.path.join(os.path.dirname(__file__), "bookmypackers.db"),
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    phone TEXT,
    password_hash TEXT NOT NULL,
    salt TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('customer','vendor','admin')),
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS vendors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER UNIQUE NOT NULL REFERENCES users(id),
    company TEXT NOT NULL,
    city TEXT NOT NULL,
    service_areas TEXT NOT NULL DEFAULT '[]',
    capacity INTEGER NOT NULL DEFAULT 10,
    rating REAL NOT NULL DEFAULT 4.0,
    active INTEGER NOT NULL DEFAULT 1,
    total_assigned INTEGER NOT NULL DEFAULT 0,
    last_assigned_at TEXT
);
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER REFERENCES users(id),
    name TEXT NOT NULL, phone TEXT NOT NULL, email TEXT NOT NULL,
    from_city TEXT NOT NULL, to_city TEXT NOT NULL,
    move_date TEXT NOT NULL, home_size TEXT NOT NULL,
    services TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'new'
        CHECK (status IN ('new','assigned','quoted','booked','completed','cancelled')),
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS lead_assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER NOT NULL REFERENCES leads(id),
    vendor_id INTEGER NOT NULL REFERENCES vendors(id),
    status TEXT NOT NULL DEFAULT 'assigned'
        CHECK (status IN ('assigned','accepted','rejected','quoted')),
    assigned_at TEXT DEFAULT CURRENT_TIMESTAMP,
    responded_at TEXT,
    UNIQUE (lead_id, vendor_id)
);
CREATE TABLE IF NOT EXISTS quotes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    assignment_id INTEGER NOT NULL REFERENCES lead_assignments(id),
    vendor_id INTEGER NOT NULL REFERENCES vendors(id),
    amount REAL NOT NULL CHECK (amount > 0),
    note TEXT DEFAULT '',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    message TEXT NOT NULL,
    is_read INTEGER NOT NULL DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_leads_duplicate
    ON leads(phone, from_city, to_city, move_date, created_at);
CREATE INDEX IF NOT EXISTS idx_assignments_vendor
    ON lead_assignments(vendor_id, status);
CREATE INDEX IF NOT EXISTS idx_notifications_user
    ON notifications(user_id, id);
"""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 120_000)
    return digest.hex(), salt


def verify_password(password: str, stored_hash: str, salt: str) -> bool:
    candidate, _ = hash_password(password, salt)
    return secrets.compare_digest(candidate, stored_hash)


def create_user(conn, name, email, phone, password, role) -> int:
    pw_hash, salt = hash_password(password)
    cur = conn.execute(
        "INSERT INTO users(name,email,phone,password_hash,salt,role) VALUES (?,?,?,?,?,?)",
        (name, email.lower(), phone, pw_hash, salt, role),
    )
    return cur.lastrowid


def notify(conn, user_id: int, message: str) -> None:
    """Simulated notification (stored + shown in UI; swap for SMS/email/WhatsApp)."""
    conn.execute("INSERT INTO notifications(user_id,message) VALUES (?,?)", (user_id, message))


DEMO_VENDORS = [
    ("SwiftMove Packers", "Bengaluru", ["Bengaluru", "Mysuru"], 4.8),
    ("SafeHands Movers", "Bengaluru", ["Bengaluru", "Hosur"], 4.6),
    ("CityShift Logistics", "Bengaluru", ["Bengaluru"], 4.4),
    ("MetroPack Relocations", "Bengaluru", ["Bengaluru", "Tumakuru"], 4.5),
    ("QuickCart Movers", "Bengaluru", ["Bengaluru"], 4.2),
    ("Royal Packers", "Bengaluru", ["Bengaluru", "Mysuru"], 4.7),
    ("Capital Movers", "Delhi", ["Delhi", "Noida", "Gurugram"], 4.6),
    ("Harbour Packers", "Mumbai", ["Mumbai", "Pune", "Thane"], 4.5),
    ("Deccan Relocations", "Hyderabad", ["Hyderabad"], 4.4),
]


def init_db(seed: bool = True) -> None:
    conn = connect()
    conn.executescript(SCHEMA)
    if seed and conn.execute("SELECT COUNT(*) c FROM users").fetchone()["c"] == 0:
        create_user(conn, "Admin", "admin@bookmypackers.demo", "9000000001",
                    "admin123", "admin")
        create_user(conn, "Demo Customer", "customer@demo.com", "9876543210",
                    "customer123", "customer")
        for i, (company, city, areas, rating) in enumerate(DEMO_VENDORS, start=1):
            uid = create_user(conn, company, f"vendor{i}@demo.com",
                              f"98000000{i:02d}", "vendor123", "vendor")
            conn.execute(
                "INSERT INTO vendors(user_id,company,city,service_areas,rating)"
                " VALUES (?,?,?,?,?)",
                (uid, company, city, json.dumps(areas), rating),
            )
        # Two sample leads (distribution runs through the API in tests/demo).
        future = (date.today() + timedelta(days=14)).isoformat()
        conn.execute(
            "INSERT INTO leads(customer_id,name,phone,email,from_city,to_city,"
            "move_date,home_size,services,status) VALUES (2,'Demo Customer',"
            "'9876543210','customer@demo.com','Bengaluru','Pune',?,'2BHK',"
            "'packing,transport','new')", (future,))
    conn.commit()
    conn.close()
