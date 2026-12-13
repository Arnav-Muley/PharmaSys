# PharmaSys

PharmaSys helps pharmacy owners track stock, spot expiring medicines, and plan replenishment from their sales history. Owners can bring records from a previous application through a reviewed file import, then manage day-to-day purchases and sales in one place.

Built with React, FastAPI, and PostgreSQL. Each owner manages one pharmacy; inventory, transactions, and reports are scoped to that owner.

![PharmaSys dashboard with synthetic demo data](docs/demo-dashboard.png)

## Core features

- **Batch-level inventory:** medicine and supplier management, opening balances, multi-item purchases and sales, and stock/expiry checks.
- **Invoice scanning:** upload a photo of a printed English supplier invoice, check the extracted items against the image, and record the purchase.
- **History migration:** Excel, CSV, and searchable-table PDF uploads with column mapping, row validation, duplicate checks, and confirmation before records are saved. Scanned PDFs require conversion to a supported format first.
- **Seven-day demand planning:** Random Forest forecasts when sufficient history exists, recent-average fallbacks, and reorder quantities based on usable stock.
- **Operational reports:** low-stock medicines, expiry analysis, sales totals, and searchable transaction history.
- **Optional forecast context:** weather adjustments and AI explanations, with local fallbacks when external services are unavailable.

For the prepared **Arnav's Healthcare** course presentation, use the
[persistent demo login, startup commands, and walkthrough](docs/arnav-demo.md).
The demo has its own database and does not replace the normal project configuration.

## Architecture

```mermaid
flowchart LR
    UI[React / Vite interface] -->|Authenticated API requests| API[FastAPI: main.py and route modules]
    API --> Auth[auth.py: JWT and Argon2]
    API --> Import[import_routes.py: upload and review]
    Import --> Parse[import_parsing.py: file readers]
    Import --> Commit[import_service.py: validation and commit]
    API --> Forecast[forecasting_routes.py and forecasting.py]
    API -->|Inventory and transactions| DB[(PostgreSQL: tables, views, triggers)]
    Auth --> DB
    Commit --> DB
    Forecast -->|Stock and sales history| DB
    Forecast -. Optional .-> Weather[weather.py: Open-Meteo]
    Forecast -. Optional .-> Explain[restocking_explanations.py: OpenAI]
```

PostgreSQL constraints, transactions, and row locks protect inventory consistency. Imports are reviewed before an atomic commit; forecasts read stock and history without placing orders. See the [forecasting guide](docs/forecasting.md) and [import guide](docs/importing-history.md) for behavior and limits.

## Run locally on Windows

### Double-click startup after initial setup

- **LaunchPharmaSys.cmd** opens the prepared Arnav's Healthcare app when its demo configuration exists, otherwise the normal app. Keep its window open and **press Enter to stop**. Run `LaunchPharmaSys.cmd normal` to explicitly use the normal database.
- **Start PharmaSys.cmd** opens your normal pharmacy database from `.env`.
- **Start PharmaSys Demo.cmd** opens the prepared Arnav's Healthcare database from `.env.arnav-demo`.
- **Stop PharmaSys.cmd** stops the local app, preserving PostgreSQL and saved records.

The launcher opens **http://127.0.0.1:8765** and runs one background Python
server for the built frontend and the API. You do not need separate terminals or
daily npm commands. PostgreSQL must be running. The first launch builds the
frontend automatically; subsequent launches reuse it until frontend source changes.
Restart the app after code changes. Closing the browser does not stop the server.
Double-click Start again to reopen it. Stop before switching normal/demo mode.
The launcher does not create, migrate, seed or reset a database.

Right-click either Start file and use **Show more options → Send to → Desktop
(create shortcut)** if you want a desktop icon. Startup logs are in `.local-runtime`.
This serves only your own computer; it does not publish a judge-accessible online demo.

### One-time installation

You need Python 3.11 or newer, Node.js 22.12 or newer, npm, and a running PostgreSQL 18 server. The checked-in schema targets PostgreSQL 18. The commands below use PowerShell. Clone the repository, or start in its root if you already have it:

```powershell
git clone https://github.com/Arnav-Muley/PharmaSys.git
cd PharmaSys
```

### 1. Prepare the backend

Create the environment once, or reuse your working `.venv`:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

The commands call Python directly, so activating the environment is optional. If an old environment points to a missing Python installation, create a fresh environment rather than relying on that old interpreter.

Keep your existing root `.env`. Create it from the example only if it does not exist:

```powershell
if (!(Test-Path -LiteralPath .env)) {
    Copy-Item -LiteralPath .env.example -Destination .env
}
```

Edit the root `.env` with your local settings:

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection string, for example `postgresql://postgres:YOUR_PASSWORD@localhost:5432/pharmacy_db`. URL-encode special characters in the password. |
| `JWT_SECRET` | A private random secret of at least 32 characters. Replace the example placeholder. |
| `CORS_ORIGINS` | Frontend origins allowed by the API. The example includes `http://localhost:5173` and `http://127.0.0.1:5173`. |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | Optional configuration for AI forecast explanations. Ordinary inventory and forecasting work without them. |
| `DEMO_PASSWORD` | Optional password used only when creating the synthetic demo account. |

Generate a JWT secret once, then save the output as `JWT_SECRET`:

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

Environment variables already set in your terminal override `.env`. Keep private `.env` files out of source control; never put backend secrets in a frontend `VITE_` variable.

### 2. Create or update the database

Create `pharmacy_db` in pgAdmin if it does not already exist. Alternatively, with PostgreSQL command-line tools on your PATH, run this once for a new database:

```powershell
createdb -h localhost -U postgres pharmacy_db
```

Use the database name and role from your own `DATABASE_URL` if they differ. The setup script connects to an existing database; it does not create the database itself.

From the project root:

```powershell
.\.venv\Scripts\python.exe scripts\setup_database.py
```

This installs `db/schema.sql` into an empty database, then applies pending files in `db/migrations`. On an existing project database it preserves records, checks integrity, and tracks applied migrations. If integrity checks fail, it stops for review instead of deleting or correcting rows. Setup runs inside a transaction and rolls back on failure.

To inspect existing data without applying migrations:

```powershell
.\.venv\Scripts\python.exe scripts\setup_database.py --check
```

### 3. Start the API

Leave this terminal running:

```powershell
.\.venv\Scripts\python.exe -m uvicorn main:app --reload
```

API documentation: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

### 4. Start the frontend

Open a second PowerShell terminal in the project folder:

```powershell
cd pharmacy-frontend
npm ci
npm run dev
```

Open [http://localhost:5173](http://localhost:5173), or the address printed by Vite. The frontend defaults to `http://127.0.0.1:8000` for its API. To change it, create or edit `pharmacy-frontend/.env` using `.env.example` in that directory, set `VITE_API_URL`, then restart Vite. Preserve any existing frontend `.env` values.

If Vite selects a different port, include that exact frontend origin in the backend `CORS_ORIGINS` and restart the API. Stop either server with `Ctrl+C` in its terminal.

## Using the application

1. Register an owner account and sign in.
2. Complete pharmacy setup. Enter both latitude and longitude if you want optional weather adjustments. Coordinates may also be left blank.
3. Add medicines with their reorder levels, then add suppliers.
4. Create medicine batches with expiry dates and selling prices.
5. Record a purchase with a supplier, invoice number, and one or more items. **Creating a batch alone does not add stock; purchases and imported opening balances add stock.**
6. Record sales. The form prefills batch selling prices and shows availability. Expired and out-of-stock batches cannot be selected for a sale. The backend also checks stock and expiry when saving.
7. Review Overview, Low stock, Expiry analysis, and Demand forecast.

To bring existing records into a pharmacy, use **Import history** for Excel,
CSV, or searchable-table PDF files. Follow the
[history import guide](docs/importing-history.md) for file limits, column mapping,
opening balances, duplicate checks, and the review-before-confirm workflow.

The interface includes responsive navigation, searchable management tables, medicine/supplier/batch editing and deletion, multi-item purchase and sale forms, transaction totals, and paginated transaction history. Records already used by other records may be protected from deletion; the API explains the conflict.

| Screen | What it provides |
| --- | --- |
| Overview | Inventory and sales totals, attention items, and stock visibility. |
| Medicines | Medicine catalog, reorder levels, search, and create/edit/delete controls. |
| Batches & stock | Batch expiry and price details with current stock. |
| Suppliers | Supplier contact details and management controls. |
| Purchases | Scan a supplier invoice or enter items manually, search invoice history, review item details, record corrections and returns, and download PDFs. |
| Sales | Multi-item sales, availability checks, audited corrections, partial customer returns, and PDF invoices. |
| Demand forecast | Seven-day estimates, reorder suggestions, optional weather and AI explanations, plus chronological evaluation against a recent-average baseline. |
| Low stock | Medicine-level stock shortages, including medicines without batches. |
| Expiry analysis | Batch expiry visibility and filtering for stock needing attention. |
| Import history | Excel/CSV/PDF upload, worksheet and column matching, complete row preview, duplicate checks, and confirmed historical imports. |
| Settings | Edit pharmacy name, address, city, state and paired weather coordinates. |

### Scan a purchase invoice

Invoice scanning runs on the computer hosting FastAPI. Install Tesseract OCR with English language data on that computer. On Windows, choose a [Windows installer listed by the Tesseract project](https://tesseract-ocr.github.io/tessdoc/Downloads.html#binaries-for-windows). PharmaSys checks the standard `Program Files\Tesseract-OCR` folder and the system PATH. For another location, set `TESSERACT_CMD` to the full path to `tesseract.exe` in the backend environment. Check that the language list includes `eng` with your installed executable:

```powershell
& "C:\Program Files\Tesseract-OCR\tesseract.exe" --list-langs
```

Restart PharmaSys. In **Purchases**, choose **Scan invoice** and select a JPG or PNG image. Start with a straight, well-lit image of one page. The [classroom sample invoice](docs/sample-purchase-invoice.png) shows the supported layout, with supplier, invoice number and date above a table of medicine names, batch numbers, quantities and unit costs.

Compare each suggested item with the image, correct any numbers, and select the matching supplier and batches from your pharmacy. If the scan misses a row, add it manually before saving. Recording the reviewed purchase adds the units to inventory. See the [instructor walkthrough](docs/arnav-demo.md#scan-the-sample-invoice) for expected values.

### Returns, corrections and invoices

Open **Sales / Purchases → View / adjust**. Corrections fix quantities/prices and purchase invoice numbers while preserving before/after snapshots and the reason. Set a quantity to zero to void a line; dates and batches remain linked to the original entry. Historical stock must remain nonnegative. Record a new transaction for a different batch or supplier.

Returns are dated when recorded, limited to the remaining original quantity, and reduce net transaction/report totals. Supplier returns remove stock. Customer returns default to **not restocked**; explicitly select restock only for verified saleable goods. Expired goods cannot be restocked. Corrections are locked after any return to protect its recorded credit amounts. Stale edits are rejected; reopen the transaction to refresh it.

**Download invoice PDF** includes line items, return credits, net totals and adjustment history. This is a record of the application's prices; tax calculations and customer billing information are not captured. The PDF includes Latin and Devanagari font support.

### Forecast evaluation

In **Demand forecast → Evaluate forecast accuracy**, select a medicine and run evaluation. Up to four completed, non-overlapping seven-day windows are tested. Each fit sees only preceding data, with at least 28 training days. The comparison baseline uses the previous 14-day average. MAE/RMSE measure units per week; WAPE is unavailable when observed units total zero. Weather heuristics are excluded because historical weather forecasts are not retained.

The reproducible synthetic demo results and interpretation are in [docs/forecast-evaluation.md](docs/forecast-evaluation.md). Rerun without modifying data:

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_forecasts.py --demo --output .local-runtime\forecast-evaluation.json
```

For an existing installation, install the updated requirements and run `scripts/setup_database.py` once. The additive migration preserves existing IDs and records. The local normal and dedicated demo databases were backed up and migrated during this update.

## Optional synthetic demo

Seeding is explicit and optional. Run database setup first, then set `DEMO_PASSWORD` in the root `.env` to a password of at least eight characters:

```powershell
.\.venv\Scripts\python.exe scripts\seed_demo.py
```

Sign in as `demo@pharmacy.example` with that password. The script creates a separate demonstration owner and pharmacy, eight medicines, stock transactions, and 400 days of synthetic history. It uses the database's current date, includes pharmacy coordinates, and leaves existing owners' records unchanged.

Rerunning it for the same seeded account makes no changes. It refuses to overwrite an existing non-demo account. To create another demo, supply a new email:

```powershell
.\.venv\Scripts\python.exe scripts\seed_demo.py --email another-demo@example.test
```

`--days` is optional and must be at least 365; `--random-seed` defaults to `42`. Synthetic data is for demonstrating behavior, not measuring real-world forecasting accuracy.

## Validation

Run backend checks from the project root. A valid root `.env` is required because configuration is imported by the application.

Offline forecasting, weather, explanation, and import parser regression tests:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_forecasting.py" -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_forecast_evaluation.py" -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_invoices.py" -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_import_parsing.py" -v
```

These tests mock external services and do not need a running database or provider credentials.

PostgreSQL integration tests:

```powershell
.\.venv\Scripts\python.exe tests\test_api_integration.py
.\.venv\Scripts\python.exe tests\test_imports_integration.py
.\.venv\Scripts\python.exe tests\test_transaction_workflows.py
```

Run these integration scripts separately as shown. They require a running PostgreSQL 18 server and a role that can connect to the `postgres` maintenance database and has `CREATEDB` permission. Each suite uses the connection settings in `DATABASE_URL` to create a uniquely named `pharmacy_api_test_*` or `pharmacy_import_test_*` database, installs the schema there, and drops that generated database during cleanup. Test transactions do not run against `pharmacy_db`. Checks cover authentication, owner isolation, CRUD, transaction rollback, stock/expiry enforcement, concurrent sales, import chronology, duplicate handling, and stock changes between review and confirmation.

Frontend lint and production compilation:

```powershell
cd pharmacy-frontend
npm run lint
npm run build
```

The production frontend is written to `pharmacy-frontend/dist`. It still requires the backend; building the frontend does not deploy either service.

Optional browser regression: `scripts/test_ui_workflows.py --playwright <absolute-path-to-installed-playwright>` uses headless Microsoft Edge, an unused local port 8877 and a disposable test database. Build with `VITE_API_URL=/api` first. It covers login, settings, corrections, returns, invoice download, evaluation and mobile overflow; it removes its database afterward.

## Current limits and next work

- Forecasts use corrected recorded sales as a demand proxy; returns are not deducted from demand history. Random Forest is used with sufficient history, otherwise a recent average. Rolling backtests now quantify accuracy against a baseline. Synthetic-demo results do not establish real-world accuracy, and missing sales dates are treated as zero.
- Reorder suggestions use `max(0, max(weather_adjusted_demand, reorder_level) - usable_stock)`. They do not place supplier orders or record purchases automatically.
- Usable stock excludes batches already expired. Supplier lead times, stockout-censored demand, and stock expiring during the forecast period are not modeled yet.
- Weather adjustments use category-based project heuristics and the pharmacy's stored coordinates. Missing coordinates or an unavailable service produce a fallback status. Coordinates can be edited in Settings. The weather multipliers have not been validated by the sales-only backtest.
- AI explanations are optional and use the application's calculated quantities. When configuration is absent or the service fails, local explanations remain available. AI does not calculate stock or reorder quantities.
- Further work includes supplier lead-time planning, demand estimation during stockouts, and production deployment configuration.

## Project layout

```text
main.py                    FastAPI inventory, transaction, and reporting routes
auth.py                    Registration, login, and JWT authentication
models.py                  Shared request validation
management_routes.py       Medicine, supplier, and batch edit/delete routes
forecasting.py             Demand model and reorder arithmetic
forecasting_routes.py      Forecast API and owner-scoped data loading
weather.py                 Optional weather lookup and adjustment rules
restocking_explanations.py  Local and optional AI explanations
import_routes.py           Upload, preview, confirmation, and import history API
import_parsing.py          Excel, CSV, and PDF parsing and normalization
import_service.py          Import validation, duplicate detection, and atomic commit
db/                        PostgreSQL schema and migrations
scripts/                   Database setup and optional demo seeding
tests/                     Forecasting, file parsing, and PostgreSQL API tests
pharmacy-frontend/         React/Vite application
```
