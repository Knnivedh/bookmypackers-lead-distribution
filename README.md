# 🚚 BookmyPackers — Lead Distribution System

Full-stack assignment: a customer submits **one moving lead**; the system
validates it, blocks duplicates, and distributes it fairly to **3–5 verified
vendors** matched by city. Vendors accept/reject/quote; customers compare
quotes; admins monitor, filter, reassign and view stats.

## Stack choice (and why)

| Layer | Choice | Why |
|---|---|---|
| Backend | **Python FastAPI** | Fast to build, automatic OpenAPI docs at `/docs`, typed validation |
| Database | **SQLite** | Zero setup for demo/local; schema ports directly to PostgreSQL |
| Frontend | **Static HTML/CSS/JS** served by FastAPI | No build step; runs anywhere Python runs |
| Notebook | `bookmypackers_lead_distribution.ipynb` | Colab-ready proof of the distribution engine, outputs executed |

## Run locally (2 minutes)

```bash
cd bookmypackers-lead-distribution
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run.py
# open http://localhost:8000        (app)
# open http://localhost:8000/docs   (API docs)
```

Run tests:

```bash
python -m pytest -q     # 10 tests: validation, fairness, duplicate block,
                        # distribution cap, vendor quote flow, role guards,
                        # admin filters/stats/reassign, notifications
```

The SQLite DB (`backend/bookmypackers.db`) is created and **seeded
automatically** on first start: 1 admin, 1 customer, 9 vendors
(6 Bengaluru, Delhi, Mumbai, Hyderabad), 1 sample lead.
Delete the `.db` file to reset the demo.

## Demo accounts (demo only — change before any real deployment)

| Role | Email | Password |
|---|---|---|
| Admin | `admin@bookmypackers.demo` | `admin123` |
| Customer | `customer@demo.com` | `customer123` |
| Vendor 1–9 | `vendor1@demo.com` … `vendor9@demo.com` | `vendor123` |

Vendor 1–6 serve Bengaluru, 7 Delhi, 8 Mumbai, 9 Hyderabad — submit a
Bengaluru lead from the **Get Quotes** tab, then login as `vendor1@demo.com`
to see it in the Vendor Dashboard and send a quote.

## How distribution works (`backend/distribution.py`)

1. **Validation** — name, 10-digit Indian mobile, email, cities, future move
   date, home size (checked on frontend *and* backend).
2. **Duplicate prevention** — same phone + from/to city + move date within
   24 hours → `409` with the existing lead id.
3. **City matching** — vendor must be active and serve the lead's
   `from_city` (base city or service areas), and be under open-lead capacity.
4. **Round-robin fairness** — sort by fewest lifetime assignments, then
   longest-waiting, then rating. **Max 5 vendors per lead** (target ≥3).
   Notebook simulation: 12 leads × 6 vendors → load spread **0** (perfectly even).
5. **Lifecycle** — `new → assigned → quoted → booked → completed`
   (`cancelled` from any open state); illegal transitions rejected.
6. **Notifications** — simulated (stored in DB, shown in UI) on new lead /
   accept / reject / quote; swap `database.notify()` for SMS/WhatsApp/email.

## Database schema

```
users            id, name, email(unique), phone, password_hash, salt,
                 role(customer|vendor|admin), created_at
vendors          id, user_id→users, company, city, service_areas(JSON),
                 capacity, rating, active, total_assigned, last_assigned_at
leads            id, customer_id→users, name, phone, email, from_city,
                 to_city, move_date, home_size, services, status, created_at
lead_assignments id, lead_id→leads, vendor_id→vendors,
                 status(assigned|accepted|rejected|quoted),
                 assigned_at, responded_at, UNIQUE(lead_id, vendor_id)
quotes           id, assignment_id→lead_assignments, vendor_id→vendors,
                 amount, note, created_at
notifications    id, user_id→users, message, is_read, created_at
sessions         token, user_id→users, created_at
```

Passwords are PBKDF2-HMAC-SHA256 hashed with per-user salt; auth is a
bearer session token with role guards (`customer` / `vendor` / `admin`).

## API summary

| Method | Endpoint | Role | Purpose |
|---|---|---|---|
| POST | `/api/auth/register` | public | Register customer/vendor |
| POST | `/api/auth/login` | public | Login → bearer token |
| POST | `/api/leads` | public/customer | Submit lead → auto-distribute |
| GET | `/api/leads/mine` | customer | My leads + received quotes |
| PATCH | `/api/leads/{id}/status` | customer/admin | Lifecycle transition |
| GET | `/api/vendor/assignments` | vendor | My assigned leads |
| POST | `/api/vendor/assignments/{id}/accept` \| `/reject` \| `/quote` | vendor | Respond / quote |
| GET | `/api/admin/leads?city=&status=&date_from=` | admin | Filtered leads |
| POST | `/api/admin/leads/{id}/reassign` | admin | Top-up vendors (no dup, max 5) |
| GET | `/api/admin/vendors`, PATCH `.../{id}/active` | admin | Vendor management |
| GET | `/api/admin/stats` | admin | Totals, by city/status, vendor load |
| GET | `/api/notifications` | any login | Simulated notifications |

## Project structure

```
bookmypackers-lead-distribution/
├── bookmypackers_lead_distribution.ipynb   # Colab demo (executed outputs)
├── run.py                                 # python run.py
├── requirements.txt
├── backend/
│   ├── app.py            # FastAPI routes, auth, distribution wiring
│   ├── distribution.py   # pure engine logic (validation/matching/fairness)
│   └── database.py       # SQLite schema, seeding, password hashing
├── frontend/
│   ├── index.html        # customer form / vendor dashboard / admin panel
│   ├── app.js
│   └── styles.css
└── tests/test_api.py     # 10 end-to-end tests
```

## Deploy (when ready)

- **Render/Railway/Fly.io:** start command `python run.py`
  (reads `PORT` env), Python 3.11+. SQLite file persists on a mounted disk;
  for multi-instance scale, point `BMP_DB`/connection layer at PostgreSQL.
- **Colab notebook:** upload the `.ipynb` to Google Colab → Run all.
- Before production: change demo passwords, add HTTPS, real SMS/email
  notifications, rate-limiting, and vendor KYC/verification workflow.

## Assumptions

- Lead goes to vendors serving the **pickup (`from_city`)**; destination
  vendors can be added with the same matching function.
- "3–5 vendors" = assign up to 5, minimum target 3 when enough vendors exist
  in that city; otherwise assign all available and admin can reassign later.
- Quotes are price + note; booking/payment is out of scope for this assignment.
