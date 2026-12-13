# Arnav's Healthcare — instructor demo

The app displays **Arnav's Healthcare**. Its persistent PostgreSQL database is
`arnav_healthcare_demo`. All people, suppliers, stock, prices, and transactions
in this database are synthetic demonstration data. Pune city coordinates supply
the optional weather example. No real customer or patient records are included.

## Prepared dataset

Verified on 9 October 2026 before any instructor demonstration transactions:

| Data | Count |
| --- | ---: |
| Medicines | 20 |
| Suppliers | 4 |
| Batches | 28 |
| Purchase invoices | 22 |
| Sales transactions | 429 |
| Completed sales history | 400 days |
| Units on hand (including expired) | 455 |
| Usable units | 407 |
| Medicines below reorder level | 12 |
| Medicines with zero usable stock | 4 |
| Expired batches | 3 |

Forecast examples: **Paracetamol 500 mg (10 tablets)** uses Random Forest,
**Vitamin C Chewable (20 tablets)** uses the recent-average fallback, and
**Digital Thermometer** has no sales history or batches and uses its minimum
reorder level. **Saline Nasal Spray 20 ml** demonstrates sold-out stock.
Expired samples include **Glucose Powder 100 g** and an older Vitamin C batch.
These counts will change as you make purchases and sales during the demo.

## First setup after cloning

Install the backend dependencies and configure the root `.env` using the
[project setup guide](../README.md#1-prepare-the-backend). A running PostgreSQL 18
server is required. The role in `DATABASE_URL` must be able to connect to the
`postgres` maintenance database and create databases.

From the repository root:

```powershell
.\.venv\Scripts\python.exe scripts\arnav_demo.py setup
```

This creates `arnav_healthcare_demo`, applies the schema and migrations, seeds
the synthetic history, and generates private demo credentials in `.env.arnav-demo`.
You do not need to create the ordinary `pharmacy_db` database to use this demo;
setup uses the connection's server and role to create the separate demo database.
It refuses to adopt an existing database with that name unless it is paired with
this local demo configuration. The database and private configuration are not
included in the repository, so a fresh clone needs this setup step.

Install the frontend dependencies once:

```powershell
cd pharmacy-frontend
npm ci
cd ..
```

## Open the demo

For everyday use after setup, double-click **Start PharmaSys Demo.cmd** in the
project folder. It opens `http://127.0.0.1:8765`, serves the built interface and API
together, and uses this demo's existing database. Double-click **Stop PharmaSys.cmd**
to stop it. No npm commands or separate terminals are needed. **Start PharmaSys.cmd**
without "Demo" uses your normal `.env` database instead.

The manual development workflow below is still available:

From the project root, start the backend in PowerShell:

```powershell
.\.venv\Scripts\python.exe scripts\arnav_demo.py serve
```

In a second PowerShell terminal:

```powershell
cd pharmacy-frontend
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open [the demo](http://127.0.0.1:5173/). Sign in as `arnav@healthcare.example`.
Display your generated password locally with:

```powershell
.\.venv\Scripts\python.exe scripts\arnav_demo.py login
```

The private `.env.arnav-demo` stores the demo database connection, signing secret,
and login. It is ignored by Git. The normal root `.env` is unchanged. Start this
demo with the command above; running `uvicorn main:app` directly selects the
normal project database instead. Stop an existing API on port 8000 before switching.

## Five-to-eight-minute presentation

1. **Overview:** explain the sales total, inventory value, medicine count, and
   stock/expiry alerts. Inventory value excludes expired batches.
2. **Medicines → suppliers → batches:** show the database relationships. A medicine
   can have multiple batches with different expiry dates. A purchase belongs to
   a supplier and contains several batch items.
3. **Low stock:** show that stock is aggregated per medicine across unexpired
   batches. A medicine without batches still appears when its reorder level is positive.
4. **Expiry analysis:** switch between expired, 30-day, 60-day, and 90-day views.
   The report includes sold-out batches; the dashboard's soon-expiring count only
   includes batches with stock.
5. **Purchases:** choose a supplier, enter a unique invoice (for example
   `INSTRUCTOR-001`), select a batch, and purchase 10 units. Show that the inventory increases.
6. **Sales:** sell 2 units from an available batch. The form prefills its price;
   the saved sale immediately reduces inventory and increases revenue. Expired
   and out-of-stock batches cannot be selected.
7. **Demand forecast:** show a Random Forest medicine, a recent-average medicine,
   and a medicine without history. Expand “Why this recommendation?”. The order
   quantity fills the gap between usable stock and the larger of forecast demand
   or reorder level.
8. **Weather (optional):** enable weather adjustments. An available forecast may
   change ORS/cold-cough demand when the demonstration rules match current conditions.
   Without internet, the sales-based forecast remains usable. AI explanations
   are optional and disabled by default; local explanations work without paid APIs.

Today's sales change stock immediately. Forecast training excludes today's
incomplete sales, so predicted demand need not change after your demonstration sale.
Suggested reorder quantities can still change because usable stock changed.

## Scan the sample invoice

Set up Tesseract on the backend computer using the [invoice scanning setup](../README.md#scan-a-purchase-invoice). Sign into the demo pharmacy, open **Purchases**, and choose **Scan invoice**. Select [sample-purchase-invoice.png](sample-purchase-invoice.png) from the `docs` folder.

Compare the draft with the image. The supplier is **Demo Healthcare Distributors**, the invoice number is **DEMO-248**, and the printed date is **9 October 2026**. The prepared catalog contains both batches.

| Medicine | Batch | Quantity | Unit cost | Line total |
| --- | --- | ---: | ---: | ---: |
| ORS Sachet 21 g | SYNTH-06 | 12 | ₹15.00 | ₹180.00 |
| Daily Multivitamin (15 tablets) | SYNTH-08 | 4 | ₹60.00 | ₹240.00 |

The draft should total **₹420.00 for 16 units**. For a repeatable preview, leave the purchase unsaved. To demonstrate the database update, record it once in the demo pharmacy and find **DEMO-248** in purchase history. The two batch balances increase by 12 and 4 units respectively.

## Useful database points to explain

- Foreign keys connect users, pharmacies, medicines, batches, suppliers, purchases,
  sales, and their line items.
- Authentication scopes records to the signed-in pharmacy owner.
- A transaction saves the sale header and every line together, or rolls them all back.
- Row locks and database triggers prevent concurrent sales from overselling.
- Views calculate stock as imported opening units plus purchased units minus sold units.
- Forecasting reads the database; it never places an order or changes inventory.
- Synthetic seasonal data demonstrates model behavior, not real-world accuracy.

In pgAdmin, expand **Databases → arnav_healthcare_demo → Schemas → public** to
show the tables, views, constraints, and triggers.

## Setup and verification

After first setup, this command applies pending migrations while preserving the demo:

```powershell
.\.venv\Scripts\python.exe scripts\arnav_demo.py setup
```

Repeating setup preserves existing demo records, credentials, and presentation
transactions. It does not reset stock or duplicate the seeded history.

Verify integrity, historical stock balances, login, screen APIs, and forecasts:

```powershell
.\.venv\Scripts\python.exe scripts\arnav_demo.py verify
```

Expiry dates are relative to the first setup day and age naturally afterward.
Your demonstration purchases and sales persist across restarts.
