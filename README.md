# rewards_app_backend

# 🏗️ Upahaar Rewards Platform — Backend API

FastAPI backend for the Contractor Loyalty Rewards Platform, connected to **NileDB** (serverless PostgreSQL).

## 🚀 Quick Start

### Prerequisites
- Python 3.11+
- A NileDB database (or any PostgreSQL instance)

### 1. Setup

```bash
cd backend
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure Environment

Copy `.env.example` to `.env` and update with your credentials:

```bash
cp .env.example .env
# Edit .env with your DATABASE_URL and SECRET_KEY
```

### 3. Run

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

### 4. Access

- **API**: http://localhost:8000
- **Swagger Docs**: http://localhost:8000/docs
- **ReDoc**: http://localhost:8000/redoc
- **Health Check**: http://localhost:8000/health

> **Default Admin**: `admin@upahaar.app` / `Admin@123456`

---

## 🐳 Docker

```bash
docker compose up -d
```

---

## 📦 Project Structure

```
backend/
├── app/
│   ├── main.py              # FastAPI entry point
│   ├── config.py             # Pydantic Settings
│   ├── dependencies.py       # Auth dependencies
│   ├── core/
│   │   ├── security.py       # JWT + bcrypt
│   │   ├── permissions.py    # Role-based access
│   │   ├── exceptions.py     # Custom HTTP errors
│   │   ├── audit.py          # Admin audit logging
│   │   ├── rate_limiter.py   # In-memory rate limiter
│   │   ├── logging.py        # Structured logging
│   │   └── otp.py            # OTP generation+verify
│   ├── models/               # 15 SQLAlchemy models
│   ├── modules/
│   │   ├── auth/             # Register, login, logout, OTP, refresh
│   │   ├── users/            # Profile CRUD, FCM token
│   │   ├── bills/            # Upload, duplicate check
│   │   ├── wallet/           # Balance, ledger, expiring
│   │   ├── catalog/          # Categories, products, offers
│   │   ├── redemptions/      # Create, track, cancel
│   │   ├── support/          # Tickets, threaded messages
│   │   ├── notifications/    # In-app notifications
│   │   ├── admin/            # Dashboard, mgmt, reports, CSV export
│   │   ├── faq/              # FAQ CRUD (public + admin)
│   │   └── tasks/            # Points expiry, low stock alerts
│   ├── utils/
│   │   ├── storage.py        # File upload + S3 support
│   │   ├── validators.py     # Phone, GST, PAN, amount
│   │   └── pagination.py     # Pagination helper
│   └── db/
│       └── session.py        # Async engine + session
├── migrations/               # Alembic migrations
├── tests/                    # Unit + integration tests
├── uploads/                  # Uploaded files (gitignored)
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── .env.example
```

---

## 🔌 API Endpoints (110+ Routes)

| Module | Prefix | Key Endpoints |
|--------|--------|---------------|
| **Auth** | `/api/v1/auth` | register, login, logout, refresh, OTP, password reset |
| **Users** | `/api/v1/users` | me, update profile, FCM token |
| **Bills** | `/api/v1/bills` | upload, check invoice, list, detail |
| **Wallet** | `/api/v1/wallet` | balance, transactions, expiring, stats |
| **Catalog** | `/api/v1/catalog` | categories, products, search |
| **Redemptions** | `/api/v1/redemptions` | create, list, cancel, detail |
| **Support** | `/api/v1/support` | create ticket, list, messages |
| **Notifications** | `/api/v1/notifications` | list, mark read |
| **FAQ** | `/api/v1/faq` | list (public), admin CRUD |
| **Admin** | `/api/v1/admin` | dashboard, bills, users, products, offers, redemptions, points rules, reports (CSV export), notifications broadcast, admin management |
| **Tasks** | `/api/v1/tasks` | expire-points, check-low-stock, notify-expiring-points |

---

## 🔑 Authentication

1. `POST /api/v1/auth/register` — Create account
2. `POST /api/v1/auth/login` — Get JWT tokens
3. Use `Authorization: Bearer <access_token>` header for all authenticated requests
4. `POST /api/v1/auth/refresh` — Refresh access token
5. `POST /api/v1/auth/logout` — Revoke refresh token

Access tokens expire in 15 minutes. Refresh tokens expire in 30 days.

---

## 🗄️ Database Schema

**15 tables**: users, admins, bills, points_ledger, products, product_categories, product_images, offers, redemptions, support_tickets, support_ticket_messages, points_rules, audit_logs, notifications, refresh_tokens

---

## 🔄 Background Tasks

These can be called manually or via cron:

```bash
# Daily: Expire points past their expiry date
curl -X POST http://localhost:8000/api/v1/tasks/expire-points -H "Authorization: Bearer <admin_token>"

# Daily: Check low stock products
curl -X POST http://localhost:8000/api/v1/tasks/check-low-stock -H "Authorization: Bearer <admin_token>"

# Weekly: Notify users of expiring points (30 days before)
curl -X POST "http://localhost:8000/api/v1/tasks/notify-expiring-points?days_before=30" -H "Authorization: Bearer <admin_token>"
```

---

## 📊 Key Features

- ✅ **JWT Auth** with refresh token revocation
- ✅ **Role-based access** (Super Admin, Manager, Support Staff)
- ✅ **Multi-layer duplicate bill detection** (normalized invoice + DB unique constraint)
- ✅ **Audit logging** on all admin actions
- ✅ **Rate limiting** (auth: 10/min, API: 60/min)
- ✅ **Points expiry engine** with pre-expiry notifications
- ✅ **CSV report exports**
- ✅ **FAQ management**
- ✅ **Structured logging**
- ✅ **File upload with MIME validation**
- ✅ **Docker support**
- ✅ **Alembic migrations**
