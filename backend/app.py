"""BookmyPackers lead-distribution REST API (FastAPI + SQLite).

Run:  uvicorn backend.app:app --reload --port 8000   (from project root)
Docs: http://localhost:8000/docs
"""
import json
import os
import re
import secrets
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(__file__))

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import database as db
from distribution import (MAX_VENDORS, can_transition, duplicate_key,
                          normalise_phone, select_vendors, validate_lead)

app = FastAPI(title="BookmyPackers Lead Distribution API", version="1.1.0",
              description="Lead validation, duplicate prevention and fair "
                          "round-robin distribution to verified movers.")


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response
FRONTEND = os.path.join(os.path.dirname(__file__), "..", "frontend")


from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(_app):
    db.init_db()
    yield

app.router.lifespan_context = lifespan


# ---------------------------------------------------------------- auth ----
class RegisterIn(BaseModel):
    name: str
    email: str
    phone: str = ""
    password: str = Field(min_length=6)
    role: str = "customer"          # customer | vendor
    company: str = ""               # vendor only
    city: str = ""                  # vendor only
    service_areas: list[str] = []   # vendor only


class LoginIn(BaseModel):
    email: str
    password: str


def current_user(authorization: str = Header(default="")) -> dict:
    token = authorization.removeprefix("Bearer ").strip()
    conn = db.connect()
    row = conn.execute(
        "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=?",
        (token,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(401, "Invalid or missing token")
    return dict(row)


def optional_user(authorization: str = Header(default="")) -> dict | None:
    try:
        return current_user(authorization)
    except HTTPException:
        return None


def require_role(*roles):
    def guard(user: dict = Depends(current_user)) -> dict:
        if user["role"] not in roles:
            raise HTTPException(403, f"Requires role: {'/'.join(roles)}")
        return user
    return guard


@app.post("/api/auth/register", status_code=201)
def register(body: RegisterIn):
    if body.role not in ("customer", "vendor"):
        raise HTTPException(422, "role must be customer or vendor")
    if body.role == "vendor" and not (body.company and body.city):
        raise HTTPException(422, "vendor registration needs company and city")
    if len(body.name.strip()) < 3:
        raise HTTPException(422, "name must be at least 3 characters")
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", body.email.strip()):
        raise HTTPException(422, "email is invalid")
    if len(body.password) < 6:
        raise HTTPException(422, "password must be at least 6 characters")
    conn = db.connect()
    try:
        uid = db.create_user(conn, body.name, body.email, body.phone,
                             body.password, body.role)
        if body.role == "vendor":
            areas = body.service_areas or [body.city]
            conn.execute(
                "INSERT INTO vendors(user_id,company,city,service_areas)"
                " VALUES (?,?,?,?)",
                (uid, body.company, body.city, json.dumps(areas)))
        conn.commit()
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Email already registered")
    finally:
        conn.close()
    return {"id": uid, "email": body.email.lower(), "role": body.role}


@app.post("/api/auth/login")
def login(body: LoginIn):
    conn = db.connect()
    row = conn.execute("SELECT * FROM users WHERE email=?",
                       (body.email.lower(),)).fetchone()
    if not row or not db.verify_password(body.password, row["password_hash"], row["salt"]):
        conn.close()
        raise HTTPException(401, "Wrong email or password")
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO sessions(token,user_id) VALUES (?,?)", (token, row["id"]))
    conn.commit()
    conn.close()
    return {"token": token, "role": row["role"], "name": row["name"],
            "email": row["email"]}


@app.post("/api/auth/logout")
def logout(authorization: str = Header(default=""),
           user: dict = Depends(current_user)):
    token = authorization.removeprefix("Bearer ").strip()
    conn = db.connect()
    conn.execute("DELETE FROM sessions WHERE token=?", (token,))
    conn.commit()
    conn.close()
    return {"status": "logged_out"}


@app.get("/api/auth/me")
def me(user: dict = Depends(current_user)):
    return {k: user[k] for k in ("id", "name", "email", "phone", "role")}


# --------------------------------------------------------------- leads ----
class LeadIn(BaseModel):
    name: str
    phone: str
    email: str
    from_city: str
    to_city: str
    move_date: str
    home_size: str
    services: str = ""


def _vendor_dicts(conn) -> list[dict]:
    rows = conn.execute(
        """SELECT v.*, COUNT(a.id) AS open_assignments FROM vendors v
           LEFT JOIN lead_assignments a
             ON a.vendor_id=v.id AND a.status IN ('assigned','accepted')
           GROUP BY v.id""").fetchall()
    vendors = []
    for r in rows:
        v = dict(r)
        v["service_areas"] = json.loads(v["service_areas"])
        v["active"] = bool(v["active"])
        vendors.append(v)
    return vendors


def distribute(conn, lead: dict, max_vendors: int = MAX_VENDORS) -> list[dict]:
    """Assign a lead to matched vendors fairly; returns assignment summaries."""
    existing = {r["vendor_id"]: r["status"] for r in conn.execute(
        "SELECT vendor_id, status FROM lead_assignments WHERE lead_id=?",
        (lead["id"],))}
    active_count = sum(1 for s in existing.values() if s != "rejected")
    slots = max(0, max_vendors - active_count)
    # Exclude every vendor who ever saw this lead (incl. rejected) so a
    # reassign can never re-add, double-count or re-notify the same vendor.
    chosen = select_vendors(_vendor_dicts(conn), lead, slots,
                            exclude_ids=set(existing))
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    result = []
    for v in chosen:
        conn.execute(
            "INSERT OR IGNORE INTO lead_assignments(lead_id,vendor_id) VALUES (?,?)",
            (lead["id"], v["id"]))
        conn.execute(
            "UPDATE vendors SET total_assigned=total_assigned+1,"
            " last_assigned_at=? WHERE id=?", (now, v["id"]))
        db.notify(conn, v["user_id"],
                  f"New lead: {lead['home_size']} move {lead['from_city']} -> "
                  f"{lead['to_city']} on {lead['move_date']}.")
        result.append({"vendor_id": v["id"], "company": v["company"],
                       "city": v["city"], "rating": v["rating"]})
    if active_count or result:
        conn.execute("UPDATE leads SET status='assigned' WHERE id=? AND status='new'",
                     (lead["id"],))
    return result


@app.post("/api/leads", status_code=201)
def create_lead(body: LeadIn, user: dict | None = Depends(optional_user)):
    data = body.model_dump()
    errors = validate_lead(data)
    if errors:
        raise HTTPException(422, {"errors": errors})
    data["phone"] = normalise_phone(data["phone"])
    conn = db.connect()
    # Duplicate prevention: same phone+route+date within 24 hours.
    since = (datetime.now(timezone.utc) - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
    dup = conn.execute(
        "SELECT * FROM leads WHERE phone=? AND lower(from_city)=lower(?)"
        " AND lower(to_city)=lower(?) AND move_date=? AND created_at>=?"
        " AND status!='cancelled'",
        (data["phone"], data["from_city"], data["to_city"],
         data["move_date"], since)).fetchone()
    if dup:
        conn.close()
        raise HTTPException(409, {"error": "Duplicate lead within 24 hours",
                                  "existing_lead_id": dup["id"]})
    cur = conn.execute(
        "INSERT INTO leads(customer_id,name,phone,email,from_city,to_city,"
        "move_date,home_size,services) VALUES (?,?,?,?,?,?,?,?,?)",
        (user["id"] if user and user["role"] == "customer" else None,
         data["name"], data["phone"], data["email"], data["from_city"],
         data["to_city"], data["move_date"], data["home_size"], data["services"]))
    lead_id = cur.lastrowid
    lead = dict(conn.execute("SELECT * FROM leads WHERE id=?", (lead_id,)).fetchone())
    assigned = distribute(conn, lead)
    conn.commit()
    status = conn.execute("SELECT status FROM leads WHERE id=?",
                          (lead_id,)).fetchone()["status"]
    conn.close()
    return {"lead_id": lead_id, "status": status,
            "vendors_assigned": len(assigned), "vendors": assigned,
            "message": f"Lead shared with {len(assigned)} verified vendor(s). "
                       "Expect quotes shortly."}


@app.get("/api/leads/mine")
def my_leads(user: dict = Depends(require_role("customer"))):
    conn = db.connect()
    rows = conn.execute("SELECT * FROM leads WHERE customer_id=? ORDER BY id DESC",
                        (user["id"],)).fetchall()
    out = []
    for r in rows:
        lead = dict(r)
        lead["quotes"] = [dict(q) for q in conn.execute(
            """SELECT q.amount,q.note,v.company FROM quotes q
               JOIN lead_assignments a ON a.id=q.assignment_id
               JOIN vendors v ON v.id=q.vendor_id WHERE a.lead_id=?""",
            (lead["id"],))]
        out.append(lead)
    conn.close()
    return out


class StatusIn(BaseModel):
    status: str


@app.patch("/api/leads/{lead_id}/status")
def update_lead_status(lead_id: int, body: StatusIn,
                       user: dict = Depends(require_role("admin", "customer"))):
    conn = db.connect()
    lead = conn.execute("SELECT * FROM leads WHERE id=?", (lead_id,)).fetchone()
    if not lead:
        raise HTTPException(404, "Lead not found")
    if user["role"] == "customer":
        if lead["customer_id"] != user["id"]:
            raise HTTPException(403, "You can only update your own leads")
        if body.status not in ("booked", "completed", "cancelled"):
            raise HTTPException(
                422, "Customers can only book, complete or cancel a lead")
    if not can_transition(lead["status"], body.status):
        raise HTTPException(422, f"Cannot move {lead['status']} -> {body.status}")
    conn.execute("UPDATE leads SET status=? WHERE id=?", (body.status, lead_id))
    conn.commit()
    conn.close()
    return {"lead_id": lead_id, "status": body.status}


# -------------------------------------------------------------- vendor ----
def _my_vendor(conn, user) -> dict:
    row = conn.execute("SELECT * FROM vendors WHERE user_id=?",
                       (user["id"],)).fetchone()
    if not row:
        raise HTTPException(404, "Vendor profile not found")
    return dict(row)


@app.get("/api/vendor/assignments")
def vendor_assignments(user: dict = Depends(require_role("vendor"))):
    conn = db.connect()
    vendor = _my_vendor(conn, user)
    rows = conn.execute(
        """SELECT a.id AS assignment_id, a.status AS assignment_status,
                  a.assigned_at, l.* FROM lead_assignments a
           JOIN leads l ON l.id=a.lead_id
           WHERE a.vendor_id=? ORDER BY a.id DESC""", (vendor["id"],)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _assignment_action(assignment_id: int, user: dict, action: str):
    conn = db.connect()
    vendor = _my_vendor(conn, user)
    row = conn.execute("SELECT * FROM lead_assignments WHERE id=? AND vendor_id=?",
                       (assignment_id, vendor["id"])).fetchone()
    if not row:
        raise HTTPException(404, "Assignment not found")
    allowed = {"accepted": {"assigned"}, "rejected": {"assigned", "accepted"}}
    if row["status"] not in allowed[action]:
        raise HTTPException(
            422, f"Cannot move assignment {row['status']} -> {action}")
    conn.execute(
        "UPDATE lead_assignments SET status=?, responded_at=CURRENT_TIMESTAMP"
        " WHERE id=?", (action, assignment_id))
    lead = conn.execute("SELECT * FROM leads WHERE id=?",
                        (row["lead_id"],)).fetchone()
    if lead["customer_id"]:
        db.notify(conn, lead["customer_id"],
                  f"{vendor['company']} {action} your {lead['from_city']} -> "
                  f"{lead['to_city']} lead.")
    conn.commit()
    conn.close()
    return {"assignment_id": assignment_id, "status": action}


@app.post("/api/vendor/assignments/{assignment_id}/accept")
def accept(assignment_id: int, user: dict = Depends(require_role("vendor"))):
    return _assignment_action(assignment_id, user, "accepted")


@app.post("/api/vendor/assignments/{assignment_id}/reject")
def reject(assignment_id: int, user: dict = Depends(require_role("vendor"))):
    return _assignment_action(assignment_id, user, "rejected")


class QuoteIn(BaseModel):
    amount: float = Field(gt=0)
    note: str = ""


@app.post("/api/vendor/assignments/{assignment_id}/quote", status_code=201)
def quote(assignment_id: int, body: QuoteIn,
          user: dict = Depends(require_role("vendor"))):
    conn = db.connect()
    vendor = _my_vendor(conn, user)
    row = conn.execute("SELECT * FROM lead_assignments WHERE id=? AND vendor_id=?",
                       (assignment_id, vendor["id"])).fetchone()
    if not row:
        raise HTTPException(404, "Assignment not found")
    if row["status"] not in ("assigned", "accepted"):
        raise HTTPException(
            422, f"Cannot quote an assignment in state '{row['status']}'")
    if conn.execute("SELECT 1 FROM quotes WHERE assignment_id=?",
                    (assignment_id,)).fetchone():
        raise HTTPException(409, "Quote already sent for this assignment")
    cur = conn.execute(
        "INSERT INTO quotes(assignment_id,vendor_id,amount,note) VALUES (?,?,?,?)",
        (assignment_id, vendor["id"], body.amount, body.note))
    conn.execute("UPDATE lead_assignments SET status='quoted',"
                 " responded_at=CURRENT_TIMESTAMP WHERE id=?", (assignment_id,))
    conn.execute("UPDATE leads SET status='quoted' WHERE id=? AND status='assigned'",
                 (row["lead_id"],))
    lead = conn.execute("SELECT * FROM leads WHERE id=?",
                        (row["lead_id"],)).fetchone()
    if lead["customer_id"]:
        db.notify(conn, lead["customer_id"],
                  f"{vendor['company']} quoted Rs {body.amount:,.0f} for your move.")
    conn.commit()
    conn.close()
    return {"quote_id": cur.lastrowid, "amount": body.amount}


# --------------------------------------------------------------- admin ----
@app.get("/api/admin/leads")
def admin_leads(user: dict = Depends(require_role("admin")),
                city: str = Query(default=""), status: str = Query(default=""),
                date_from: str = Query(default="")):
    sql, params = "SELECT * FROM leads WHERE 1=1", []
    if city:
        sql += " AND lower(from_city)=lower(?)"; params.append(city)
    if status:
        sql += " AND status=?"; params.append(status)
    if date_from:
        sql += " AND move_date>=?"; params.append(date_from)
    conn = db.connect()
    rows = [dict(r) for r in conn.execute(sql + " ORDER BY id DESC", params)]
    for lead in rows:
        lead["assignments"] = [dict(a) for a in conn.execute(
            """SELECT a.id,a.status,v.company FROM lead_assignments a
               JOIN vendors v ON v.id=a.vendor_id WHERE a.lead_id=?""",
            (lead["id"],))]
    conn.close()
    return rows


@app.post("/api/admin/leads/{lead_id}/reassign")
def reassign(lead_id: int, user: dict = Depends(require_role("admin"))):
    """Top up a lead with fresh vendors (never duplicates, max 5 active)."""
    conn = db.connect()
    lead = conn.execute("SELECT * FROM leads WHERE id=?", (lead_id,)).fetchone()
    if not lead:
        raise HTTPException(404, "Lead not found")
    added = distribute(conn, dict(lead))
    conn.commit()
    conn.close()
    return {"lead_id": lead_id, "vendors_added": added}


@app.get("/api/admin/vendors")
def admin_vendors(user: dict = Depends(require_role("admin"))):
    conn = db.connect()
    vendors = _vendor_dicts(conn)
    conn.close()
    return vendors


@app.patch("/api/admin/vendors/{vendor_id}/active")
def set_vendor_active(vendor_id: int, body: StatusIn,
                      user: dict = Depends(require_role("admin"))):
    active = 1 if body.status in ("active", "true", "1") else 0
    conn = db.connect()
    cur = conn.execute("UPDATE vendors SET active=? WHERE id=?",
                       (active, vendor_id))
    if cur.rowcount == 0:
        conn.close()
        raise HTTPException(404, "Vendor not found")
    conn.commit()
    conn.close()
    return {"vendor_id": vendor_id, "active": bool(active)}


@app.get("/api/admin/stats")
def stats(user: dict = Depends(require_role("admin"))):
    conn = db.connect()
    def count(sql):
        return conn.execute(sql).fetchone()["c"]
    result = {
        "total_leads": count("SELECT COUNT(*) c FROM leads"),
        "leads_by_status": {r["status"]: r["c"] for r in conn.execute(
            "SELECT status,COUNT(*) c FROM leads GROUP BY status")},
        "leads_by_city": {r["from_city"]: r["c"] for r in conn.execute(
            "SELECT from_city,COUNT(*) c FROM leads GROUP BY from_city")},
        "total_vendors": count("SELECT COUNT(*) c FROM vendors"),
        "active_vendors": count("SELECT COUNT(*) c FROM vendors WHERE active=1"),
        "total_assignments": count("SELECT COUNT(*) c FROM lead_assignments"),
        "total_quotes": count("SELECT COUNT(*) c FROM quotes"),
        "avg_quote": round(conn.execute(
            "SELECT COALESCE(AVG(amount),0) a FROM quotes").fetchone()["a"], 2),
        "vendor_load": [dict(r) for r in conn.execute(
            "SELECT company,city,total_assigned FROM vendors"
            " ORDER BY total_assigned DESC")],
    }
    conn.close()
    return result


@app.get("/api/notifications")
def notifications(user: dict = Depends(current_user)):
    conn = db.connect()
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 50",
        (user["id"],))]
    conn.close()
    return rows


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/")
def index():
    return FileResponse(os.path.join(FRONTEND, "index.html"))


if os.path.isdir(FRONTEND):
    app.mount("/static", StaticFiles(directory=FRONTEND), name="static")
