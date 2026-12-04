# Echo Enterprise ERP

Echo Enterprise is a Django REST Framework application with a decoupled,
vanilla JavaScript single-page frontend. It combines employee management,
direct purchasing and accounting with a role-based, 14-stage procurement
workflow. The SPA is served by Django at `/` and its assets are also suitable
for static hosting with a serverless rewrite to the Django API.

## Features

- **Employee Master:** Employee CRUD, multi-field search, and department
  filtering.
- **Direct Purchase:** Purchase orders with line items, tax and fixed or
  percentage discounts; goods receipts; and supplier invoice entry with PDF
  field extraction.
- **Accounting:** PO, GRN, invoice, and payment ledger with full, half, and
  custom partial payments.
- **14-stage procurement:** Requisitions; HOD decisions; procurement queue and
  officer assignment; RFQs and quotations; technical and commercial
  evaluations; comparative statements; procurement and final HOD approvals;
  purchase orders; goods receipts and stock; invoice matching and exceptions;
  and process completion.
- **Controls and audit:** Role-based endpoint authorization, department and
  assignment scoping, workflow history, audit logs, notifications, reports,
  dashboards, and PDF exports.
- **Enterprise UI:** Light-mode HTML, CSS, and JavaScript with SVG icons and
  Indian-numbering INR formatting.

## Roles

The `UserProfile` model supports `ADMIN`, `ADMIN_LITE`, `REQUESTER`, `HOD`,
`PROCUREMENT_HEAD`, `PROCUREMENT_OFFICER`, `ACCOUNTANT`, and `STORE_USER`.
Permissions are enforced by the API; hiding or disabling a frontend control is
not treated as authorization. `ADMIN_LITE` is denied access to all
`/api/procurement/` endpoints.

## Technology

- Python 3.12 recommended; Django 5.1–6.0 and Django REST Framework
- Session authentication with CSRF protection and configurable CORS
- ReportLab PDFs for requisitions, RFQs, comparative statements, and purchase
  orders
- PostgreSQL, MySQL, or SQLite
- Vanilla JavaScript, HTML, and CSS

## Run locally

Run these commands from the directory containing this README and `manage.py`.
Python 3.12 is recommended.

### Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

### macOS or Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Open `http://127.0.0.1:8000/`. Sign in with an application account. Use
`/admin/` to manage Django users and records. An account without a profile is
assigned the default role on first login; set its intended role and department
in the `UserProfile` before granting access.

## Database selection

`erp_project/settings.py` selects a database in this order:

1. `DATABASE_URL` (must be a PostgreSQL URL).
2. Configured, reachable local MySQL (`MYSQL_DATABASE`, with optional
   `MYSQL_HOST`, `MYSQL_PORT`, `MYSQL_USER`, and `MYSQL_PASSWORD`).
3. Configured, reachable local PostgreSQL (`POSTGRES_DB` or `PGDATABASE`, with
   optional `POSTGRES_HOST`/`PGHOST`, `POSTGRES_PORT`/`PGPORT`,
   `POSTGRES_USER`/`PGUSER`, and `POSTGRES_PASSWORD`/`PGPASSWORD`).
4. SQLite (`db.sqlite3`) for local development.

Set `FORCE_SQLITE=1` to choose SQLite explicitly during local development.
Vercel rejects SQLite and requires `DATABASE_URL`; if a configured local
database is reachable but its credentials, database name, or driver are
invalid, startup raises a configuration error rather than silently switching
to SQLite.

## Configuration

| Variable | Purpose |
|---|---|
| `DJANGO_SECRET_KEY` | Required when `DJANGO_DEBUG` is false. Use a private, random value. |
| `DJANGO_DEBUG` | Defaults to enabled locally and disabled on Vercel. Disable it in production. |
| `DATABASE_URL` | PostgreSQL connection URL; takes priority over local database detection. |
| `DATABASE_SSL` | Set to `1`, `true`, or `yes` to require SSL for `DATABASE_URL`. |
| `FORCE_SQLITE` | Set to `1` to force SQLite instead of database auto-detection locally. |
| `BLOB_READ_WRITE_TOKEN` | Required on Vercel for durable private invoice and quotation uploads. |
| `CORS_ALLOWED_ORIGINS` | Optional comma-separated list of exact frontend origins. |
| `CSRF_TRUSTED_ORIGINS` | Optional comma-separated CSRF trusted origins. |
| `DJANGO_ALLOWED_HOSTS` | Optional comma-separated allowed host names. |
| `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE` | Set secure-cookie behavior explicitly when needed. |
| `ECHO_SEED_PASSWORD` | Required by the optional `seed_erp` command; never use a default or example password. |

Keep credentials and tokens in the deployment platform's secret settings or a
local, untracked environment file. Do not commit secrets, local databases, or
uploaded documents.

## API overview

All API routes use the `/api/` prefix. Session-authenticated write requests
must include a valid CSRF token.

| Prefix or route | Function |
|---|---|
| `/api/auth/csrf/` | Issue a CSRF token |
| `/api/auth/login/`, `/api/auth/logout/`, `/api/auth/user/` | Session authentication |
| `/api/employees/` | Employee CRUD, search, and department filter |
| `/api/purchase-orders/`, `/api/goods-receipts/`, `/api/supplier-invoices/`, `/api/payments/` | Direct purchase and accounting |
| `/api/accounting/ledger/` | Reconciliation and payment ledger |
| `/api/supplier-invoices/parse-invoice/` | Extract invoice fields from an uploaded PDF |
| `/api/procurement/` | Users, vendors, stock, requisitions, RFQs, quotations, comparative statements, procurement orders, GRNs, invoices, reports, audit logs, and notifications |

Procurement stage actions are exposed as DRF actions under their corresponding
resource routes. Examples include `prs/{id}/hod-decision/`,
`prs/{id}/assign-officer/`, `quotations/{id}/technical-evaluate/`,
`comparative-statements/{id}/proc-head-decision/`, `prs/{id}/create-po/`,
`grns/{id}/confirm/`, and `invoices/{id}/resolve-exception/`.

## Tests and migrations

Run all tests and Django checks:

```bash
python manage.py test
python manage.py check
python manage.py makemigrations --check --dry-run
```

When models change, create and apply migrations:

```bash
python manage.py makemigrations
python manage.py migrate
```

## Deploy to Vercel

The Django application serves the SPA and API from one Vercel project. Vercel
detects `manage.py`, uses `erp_project.wsgi.application`, and collects Django
static files during its build.

1. Push this project to a Git repository and import it into Vercel. Set the
   **Root Directory** to this project directory (the directory containing
   `manage.py`, `requirements.txt`, and `vercel.json`).
2. Create a persistent PostgreSQL database, such as a Neon database. Do not
   use SQLite or a database file under `/tmp` for production. Vercel Functions
   are pinned to Singapore (`sin1`) to match the available Neon region.
3. Add these environment variables in the Vercel project settings for the
   deployment environments you intend to use:
   - `DATABASE_URL`: the private PostgreSQL connection URL. Use a separate
     database for Preview deployments if you enable them.
   - `DJANGO_SECRET_KEY`: a private, randomly generated Django secret. Never
     commit it or paste it into source files.
   - `DJANGO_DEBUG`: `False`.
   - `BLOB_READ_WRITE_TOKEN`: the token from the private Vercel Blob store.
   - `DJANGO_ALLOWED_HOSTS`: optionally list the Vercel deployment hostname
     and any custom domain, separated by commas.
4. Deploy. The Vercel build command runs Django migrations using the
   configured `DATABASE_URL`; Vercel collects the static files. The app fails
   clearly if deployed without a persistent PostgreSQL URL instead of
   silently starting with temporary SQLite.
5. Create the first administrator using a secure environment connected to the
   same database, for example by pulling the Vercel environment variables
   locally with the Vercel CLI and running
   `python manage.py createsuperuser`. Assign its `UserProfile` role as
   `ADMIN` in Django admin.
6. Create and connect a private Vercel Blob store. Uploads are private and are
   downloaded through an authenticated, role-checked application route.
   Vercel deployment fails if the token is not configured.

Do not share `DATABASE_URL`, `DJANGO_SECRET_KEY`, or storage tokens in chat or
commit them to Git. A Vercel project must be linked to an authorized Vercel
account and the required environment variables configured before it can be
deployed successfully.

The repository also includes `render.yaml` for a separate Render deployment.
Do not deploy the same branch to both platforms unless each deployment has
its own correctly configured database and environment.

## Application workflow

1. Requester creates a draft purchase requisition and submits it.
2. Department HOD approves, rejects, or requests clarification.
3. Procurement Head reviews the queue and assigns an officer.
4. Officer issues an RFQ to vendors and records quotations. Late submissions
   require Procurement Head approval.
5. Requester evaluates seven technical criteria for each quotation.
6. Accountant verifies landed cost and records any reasoned quotation
   corrections.
7. Officer prepares a comparative statement, manually recommends a compliant
   quote, and submits it for procurement approval.
8. Procurement Head decides; the department HOD provides final vendor approval.
9. Officer issues the purchase order.
10. Store User records received, rejected, damaged, or disputed quantities.
    Confirmation updates stock once using a database transaction.
11. Accountant records the supplier invoice. The 3-way match checks vendor,
    quantities, line items, net price, GST, and grand total; amount comparisons
    use INR 2 tolerance.
12. Resolve any invoice exception before marking the requisition complete.

The live dashboard, reports, audit trail, workflow history, and notifications
reflect procurement activity and role/department scope.
