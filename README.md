# 🚚 BookmyPackers — Lead Distribution System

**By [K N Nivedh Bhat](https://github.com/Knnivedh)** · M.Tech by Research (DSAI), IIIT Dharwad · nivedhbhat15@gmail.com

![Python](https://img.shields.io/badge/Python-3.11%2B-blue) ![FastAPI](https://img.shields.io/badge/FastAPI-REST-009688) ![SQLite](https://img.shields.io/badge/SQLite-zero--setup-lightgrey) ![Tests](https://img.shields.io/badge/tests-16%20passing-brightgreen)

Full-stack assignment: a customer submits **one moving lead**; the system
validates it, blocks duplicates, and distributes it fairly to **3–5 verified
vendors** matched by city. Vendors accept / reject / quote; customers compare
quotes; admins monitor, filter, reassign and view stats.

![BookmyPackers home — request moving quotes](docs/screenshots/home.png)

| Mobile | |
|---|---|
| ![Mobile view](docs/screenshots/home-mobile.png) | Responsive single-column layout; same flows on phone and desktop. Screenshots captured from the running app (headless Chromium, local server). |

## Architecture

```mermaid
flowchart LR
    C[Customer] -->|submit lead| FE[Static frontend<br/>HTML/CSS/JS]
    V[Vendor] -->|accept / reject / quote| FE
    A[Admin] -->|filter / reassign / stats| FE
    FE -->|REST + bearer token| API[FastAPI backend<br/>backend/app.py]
    API --> ENG[Distribution engine<br/>backend/distribution.py<br/>validation · matching · round-robin]
    API --> DB[(SQLite<br/>backend/database.py)]
    ENG --> DB
    API -.->|simulated notifications| DB
    NB[Colab notebook] -.->|pure-Python proof| ENG
```

```mermaid
sequenceDiagram
    participant Cu as Customer
    participant API as FastAPI
    participant E as Engine
    participant Ve as Vendors (3-5)
    Cu->>API: POST /api/leads
    API->>E: validate + duplicate check (24h)
    E-->>API: ok / 409 duplicate
    API->>E: select_vendors (city, capacity, round-robin)
    E-->>API: up to 5 vendors
    API->>Ve: assignment + notification
    Ve->>API: accept / quote
    API-->>Cu: quotes to compare -> booked
```

## Features

| Area | Implemented |
|---|---|
| Lead capture | Validated form (name, 10-digit Indian mobile, email, cities, future move date, home size) — checked on frontend **and** backend |
| Duplicate prevention | Same phone + route + move date within 24h → `409` with existing lead id |
| Fair distribution | City/service-area matching, capacity guard, round-robin (fewest lifetime assignments → longest-waiting → rating), max 5 / target ≥3 vendors |
| Vendor flow | Dashboard with accept / reject / quote (one quote per assignment, state-guarded) |
| Customer flow | My leads + quote comparison, lifecycle `new → assigned → quoted → booked → completed` |
| Admin panel | Filter by city/status/date, reassign/top-up (never duplicates, never re-adds a rejected vendor), vendor activate/deactivate, stats cards + vendor load |
| Auth & security | PBKDF2-HMAC-SHA256 password hashing with per-user salt, bearer sessions with server-side logout, role guards, lead-ownership checks, XSS-escaped rendering, security headers |
| Notifications | Simulated (stored in DB, shown in UI) on new lead / accept / reject / quote — swap `database.notify()` for SMS/WhatsApp/email |
| Notebook | `bookmypackers_lead_distribution.ipynb` — Colab-ready, executed outputs; fairness simulation: 12 leads × 6 vendors → load spread **0** |

## Stack choice (and why)

| Layer | Choice | Why |
|---|---|---|
| Backend | **Python FastAPI** | Fast to build, automatic OpenAPI docs at `/docs`, typed validation |
| Database | **SQLite** | Zero setup for demo/local; schema ports directly to PostgreSQL |
| Frontend | **Static HTML/CSS/JS** served by FastAPI | No build step; runs anywhere Python runs |
| Tests | **pytest + FastAPI TestClient** | 16 end-to-end tests, no external services |

## Run locally (2 minutes)

```bash
git clone https://github.com/Knnivedh/bookmypackers-lead-distribution.git
cd bookmypackers-lead-distribution
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run.py
# open http://localhost:8000        (app)
# open http://localhost:8000/docs   (API docs)
```

Run tests:

```bash
python -m pytest -q     # 16 tests: validation, fairness, duplicate block,
                        # distribution cap, vendor quote flow, role/ownership
                        # guards, admin filters/stats/reassign, notifications,
                        # registration validation, logout, security headers
```

The SQLite DB (`backend/bookmypackers.db`, override with `BMP_DB`) is created
and **seeded automatically** on first start: 1 admin, 1 customer, 9 vendors
(6 Bengaluru, Delhi, Mumbai, Hyderabad), 1 sample lead.
Delete the `.db` file to reset the demo.

Docker:

```bash
docker build -t bookmypackers . && docker run -p 8000:8000 bookmypackers
```

## Demo accounts (demo only — change before any real deployment)

| Role | Email | Password |
|---|---|---|
| Admin | `admin@bookmypackers.demo` | `admin123` |
| Customer | `customer@demo.com` | `customer123` |
| Vendor 1–9 | `vendor1@demo.com` … `vendor9@demo.com` | `vendor123` |

Vendor 1–6 serve Bengaluru, 7 Delhi, 8 Mumbai, 9 Hyderabad — submit a
Bengaluru lead from the **Get Quotes** tab, then use the demo quick-login
(Vendor) on the **Login / Register** tab to see it in the Vendor Dashboard
and send a quote.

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

Indexed for the duplicate check, vendor assignment lookups and notifications.

## API summary

| Method | Endpoint | Role | Purpose |
|---|---|---|---|
| POST | `/api/auth/register` | public | Register customer/vendor |
| POST | `/api/auth/login` · `/api/auth/logout` | public / any | Login → bearer token; logout invalidates it |
| GET | `/api/auth/me` | any login | Current user |
| POST | `/api/leads` | public/customer | Submit lead → auto-distribute |
| GET | `/api/leads/mine` | customer | My leads + received quotes |
| PATCH | `/api/leads/{id}/status` | customer(owner)/admin | Lifecycle transition |
| GET | `/api/vendor/assignments` | vendor | My assigned leads |
| POST | `/api/vendor/assignments/{id}/accept` \| `/reject` \| `/quote` | vendor | Respond / quote |
| GET | `/api/admin/leads?city=&status=&date_from=` | admin | Filtered leads |
| POST | `/api/admin/leads/{id}/reassign` | admin | Top-up vendors (no dup, max 5) |
| GET | `/api/admin/vendors`, PATCH `.../{id}/active` | admin | Vendor management |
| GET | `/api/admin/stats` | admin | Totals, by city/status, vendor load |
| GET | `/api/notifications` | any login | Simulated notifications |
| GET | `/api/health` | public | Health check |

## Project structure

```
bookmypackers-lead-distribution/
├── README.md
├── bookmypackers_lead_distribution.ipynb   # Colab demo (executed outputs)
├── run.py                                 # python run.py
├── requirements.txt
├── Dockerfile · render.yaml · Procfile    # deploy bundle
├── backend/
│   ├── app.py            # FastAPI routes, auth, distribution wiring
│   ├── distribution.py   # pure engine logic (validation/matching/fairness)
│   └── database.py       # SQLite schema, seeding, password hashing
├── frontend/
│   ├── index.html        # customer form / vendor dashboard / admin panel
│   ├── app.js
│   └── styles.css
├── docs/screenshots/     # home.png, home-mobile.png
└── tests/test_api.py     # 16 end-to-end tests
```

## Deploy

This is a Python (FastAPI) service — static/edge hosts (GitHub Pages,
Cloudflare Workers/Pages) cannot run it as-is. Ready-to-use bundle included:

- **Render (free tier):** `render.yaml` Blueprint included — connect this
  repo in your own Render account → New Blueprint. Start command
  `python run.py` (reads `PORT`). SQLite is ephemeral on the free tier, so
  demo data reseeds on restart; use a mounted disk or PostgreSQL for real data.
- **Docker anywhere:** `Dockerfile` included (Fly.io / Railway / a VPS).
- **Colab notebook:** upload the `.ipynb` to Google Colab → Run all
  (zero-signup proof of the distribution engine).
- Before production: change demo passwords, add HTTPS, real SMS/email
  notifications, rate-limiting, and vendor KYC/verification workflow.

No live URL is claimed here — deployment needs the owner's hosting account.

## Assumptions

- Lead goes to vendors serving the **pickup (`from_city`)**; destination
  vendors can be added with the same matching function.
- "3–5 vendors" = assign up to 5, minimum target 3 when enough vendors exist
  in that city; otherwise assign all available and admin can reassign later.
- Quotes are price + note; booking/payment is out of scope for this assignment.

## About the author

**K N Nivedh Bhat** — M.Tech by Research (DSAI), IIIT Dharwad.
AI/ML engineer working on retrieval and agentic systems; previously
AI/ML Research Intern – Legal AI (LAW-GPT) at IIIT Dharwad, a hybrid
agentic RAG system over Indian case law (live index 3,000+ precedents;
156,000+ judgments corpus scale).
GitHub: [github.com/Knnivedh](https://github.com/Knnivedh) ·
Email: nivedhbhat15@gmail.com

## License

MIT — see [LICENSE](LICENSE).
