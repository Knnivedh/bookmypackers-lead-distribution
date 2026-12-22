"""End-to-end API tests. Run: pytest -q  (from project root)"""
import os
import sys
import tempfile
from datetime import date, timedelta

os.environ["BMP_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from fastapi.testclient import TestClient  # noqa: E402
import app as app_module  # noqa: E402
import database as db  # noqa: E402
from distribution import select_vendors, validate_lead  # noqa: E402

db.init_db()
client = TestClient(app_module.app)
FUTURE = (date.today() + timedelta(days=10)).isoformat()
LEAD = {"name": "Test Customer", "phone": "9876501234",
        "email": "test@example.com", "from_city": "Bengaluru",
        "to_city": "Pune", "move_date": FUTURE, "home_size": "2BHK",
        "services": "packing,transport"}


def login(email, password):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_health_and_frontend():
    assert client.get("/api/health").json() == {"status": "ok"}
    assert "BookmyPackers" in client.get("/").text


def test_lead_validation_unit():
    assert validate_lead(LEAD) == []
    bad = dict(LEAD, phone="12345", move_date="2020-01-01")
    errors = validate_lead(bad)
    assert any("phone" in e for e in errors)
    assert any("past" in e for e in errors)


def test_round_robin_fairness_unit():
    vendors = [{"id": i, "company": f"V{i}", "city": "Bengaluru",
                "service_areas": ["Bengaluru"], "active": True,
                "capacity": 10, "open_assignments": 0,
                "total_assigned": i, "last_assigned_at": "", "rating": 4.0}
               for i in range(1, 9)]
    picked = select_vendors(vendors, {"from_city": "Bengaluru"})
    assert [v["id"] for v in picked] == [1, 2, 3, 4, 5]  # least-loaded, max 5


def test_lead_created_and_distributed_max5():
    r = client.post("/api/leads", json=LEAD)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "assigned"
    assert 3 <= body["vendors_assigned"] <= 5


def test_duplicate_lead_rejected():
    r = client.post("/api/leads", json=LEAD)
    assert r.status_code == 409


def test_invalid_lead_rejected():
    r = client.post("/api/leads", json=dict(LEAD, phone="111", email="bad"))
    assert r.status_code == 422


def test_vendor_accept_and_quote_flow():
    headers = login("vendor1@demo.com", "vendor123")
    assignments = client.get("/api/vendor/assignments", headers=headers).json()
    assert assignments, "vendor1 should have received the Bengaluru lead"
    aid = assignments[0]["assignment_id"]
    assert client.post(f"/api/vendor/assignments/{aid}/accept",
                       headers=headers).json()["status"] == "accepted"
    r = client.post(f"/api/vendor/assignments/{aid}/quote",
                    json={"amount": 18500, "note": "Includes packing"},
                    headers=headers)
    assert r.status_code == 201


def test_role_guard():
    headers = login("customer@demo.com", "customer123")
    assert client.get("/api/admin/stats", headers=headers).status_code == 403
    assert client.get("/api/admin/stats").status_code == 401


def test_admin_filters_stats_reassign():
    headers = login("admin@bookmypackers.demo", "admin123")
    leads = client.get("/api/admin/leads?city=Bengaluru", headers=headers).json()
    assert leads and all(l["from_city"] == "Bengaluru" for l in leads)
    stats = client.get("/api/admin/stats", headers=headers).json()
    assert stats["total_leads"] >= 2 and stats["total_quotes"] >= 1
    assert stats["vendor_load"], "vendor load report expected"
    r = client.post(f"/api/admin/leads/{leads[0]['id']}/reassign", headers=headers)
    assert r.status_code == 200
    # Reassign must never exceed 5 active vendors or duplicate a vendor.
    after = client.get("/api/admin/leads?city=Bengaluru", headers=headers).json()
    target = [l for l in after if l["id"] == leads[0]["id"]][0]
    companies = [a["company"] for a in target["assignments"]
                 if a["status"] != "rejected"]
    assert len(companies) == len(set(companies)) <= 5


def test_notifications_simulated():
    headers = login("vendor1@demo.com", "vendor123")
    notes = client.get("/api/notifications", headers=headers).json()
    assert any("New lead" in n["message"] for n in notes)


def test_register_validation_and_duplicate_email():
    bad = {"name": "X", "email": "not-an-email", "password": "123"}
    assert client.post("/api/auth/register", json=bad).status_code == 422
    dup = {"name": "Demo Customer", "email": "customer@demo.com",
           "password": "secret123"}
    assert client.post("/api/auth/register", json=dup).status_code == 409


def test_customer_cannot_touch_others_lead():
    # Seeded sample lead belongs to customer@demo.com (id order: sample first).
    headers = login("customer@demo.com", "customer123")
    mine = client.get("/api/leads/mine", headers=headers).json()
    assert mine, "seeded lead should belong to demo customer"
    # A fresh customer must not be able to cancel someone else's lead.
    client.post("/api/auth/register", json={
        "name": "Other Person", "email": "other@example.com",
        "password": "secret123"})
    other = login("other@example.com", "secret123")
    r = client.patch(f"/api/leads/{mine[0]['id']}/status",
                     json={"status": "cancelled"}, headers=other)
    assert r.status_code == 403
    # Nor set workflow states that belong to the system/admin.
    r = client.patch(f"/api/leads/{mine[0]['id']}/status",
                     json={"status": "assigned"}, headers=headers)
    assert r.status_code == 422


def test_duplicate_quote_and_rejected_quote_blocked():
    headers = login("vendor1@demo.com", "vendor123")
    assignments = client.get("/api/vendor/assignments", headers=headers).json()
    quoted = [a for a in assignments if a["assignment_status"] == "quoted"]
    assert quoted, "earlier flow should have produced a quoted assignment"
    r = client.post(
        f"/api/vendor/assignments/{quoted[0]['assignment_id']}/quote",
        json={"amount": 17000, "note": "second quote"}, headers=headers)
    assert r.status_code in (409, 422)


def test_admin_vendor_toggle_404_and_toggle():
    headers = login("admin@bookmypackers.demo", "admin123")
    assert client.patch("/api/admin/vendors/99999/active",
                        json={"status": "inactive"},
                        headers=headers).status_code == 404
    vendors = client.get("/api/admin/vendors", headers=headers).json()
    vid = vendors[-1]["id"]
    r = client.patch(f"/api/admin/vendors/{vid}/active",
                     json={"status": "inactive"}, headers=headers)
    assert r.json()["active"] is False
    r = client.patch(f"/api/admin/vendors/{vid}/active",
                     json={"status": "active"}, headers=headers)
    assert r.json()["active"] is True


def test_logout_invalidates_token():
    headers = login("customer@demo.com", "customer123")
    assert client.get("/api/auth/me", headers=headers).status_code == 200
    assert client.post("/api/auth/logout", headers=headers).status_code == 200
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_security_headers_present():
    r = client.get("/api/health")
    assert r.headers.get("x-content-type-options") == "nosniff"
    assert r.headers.get("x-frame-options") == "DENY"
