"""Opt-in instructor showcase for Arnav's Healthcare; every record is synthetic.

Creates a separate seeded owner, never adopts a real account, and never resets
passwords or later demo activity. The 400-day baseline and showcase extension
are separate transactions; a failed extension can be safely retried. No stock
or medication data here is a medical recommendation.
"""
import argparse
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from database import get_connection
from scripts.seed_demo import MEDICINES as BASE_MEDICINES, seed_demo


PHARMACY_NAME = "Arnav's Healthcare"
OWNER_NAME = "Arnav Muley"
SHOWCASE_KEY = "arnav_healthcare"
SEED_VERSION = 1

# (name, generic/product, category, synthetic INR price, reorder level)
EXTRA_MEDICINES = [
    ("Vitamin C Chewable (20 tablets)", "Ascorbic acid", "vitamins", "90.00", 20),
    ("Zinc 20 mg (10 tablets)", "Zinc", "vitamins", "55.00", 15),
    ("Saline Nasal Spray 20 ml", "Sodium chloride", "cold/cough", "65.00", 12),
    ("Calamine Lotion 100 ml", "Calamine", "skin-care", "80.00", 10),
    ("Antiseptic Solution 100 ml", "Povidone iodine", "antiseptics", "95.00", 12),
    ("Orange ORS Sachet 21 g", "Oral rehydration salts", "ORS", "24.00", 25),
    ("Digital Thermometer", "Digital thermometer", "devices", "180.00", 8),
    ("Sterile Gauze (10 pieces)", "Sterile gauze", "dressings", "40.00", 15),
    ("Adhesive Bandages (20 pieces)", "Adhesive bandages", "first-aid", "50.00", 20),
    ("Hand Sanitizer 100 ml", "Hand sanitizer", "hygiene", "60.00", 15),
    ("Glucose Powder 100 g", "Glucose", "nutrition", "45.00", 20),
    ("Vitamin D3 (10 tablets)", "Cholecalciferol", "vitamins", "75.00", 12),
]

SUPPLIERS = [
    ("Sahyadri Pharma Supply (Demo)", "Synthetic Contact A", "sahyadri@example.invalid"),
    ("Deccan Wellness Distributors (Demo)", "Synthetic Contact B", "deccan@example.invalid"),
    ("Pune Care Essentials (Demo)", "Synthetic Contact C", "punecare@example.invalid"),
]

# (medicine index, batch suffix, expiry days from seed date, purchased units)
# Medicine 6 intentionally has no batch: a catalogue-only / no-history example.
BATCH_SPECS = [
    (0, "A", 180, 138), (1, "A", 45, 61), (2, "A", 15, 56),
    (3, "A", 75, 70), (4, "A", -12, 25), (5, "A", 210, 170),
    (7, "A", 60, 7), (8, "A", 90, 0), (9, "A", 25, 18),
    (10, "A", -5, 14), (11, "A", 365, 38),
    (0, "B", -18, 9), (1, "B", 150, 0), (2, "B", 22, 0),
    (3, "B", 52, 12), (4, "B", 82, 4), (5, "B", 270, 20),
    (7, "B", 200, 0), (9, "B", 330, 35), (11, "B", 46, 0),
]

RECENT_HISTORY_MEDICINES = (0, 1, 2, 3, 5, 11)


def recent_quantity(medicine_index, day_index):
    """28 days of small deterministic sales, separate from baseline seasonality."""
    return {0: 4, 1: 1 + day_index % 3, 2: 2, 3: 1, 5: 5, 11: 1}[medicine_index]


def _summary(conn, pharmacy_id):
    counts = conn.execute("""SELECT
        (SELECT count(*) FROM medicines WHERE pharmacy_id=%s),
        (SELECT count(*) FROM suppliers WHERE pharmacy_id=%s),
        (SELECT count(*) FROM batches WHERE pharmacy_id=%s),
        (SELECT count(*) FROM purchases WHERE pharmacy_id=%s),
        (SELECT count(*) FROM sales WHERE pharmacy_id=%s)""", (pharmacy_id,) * 5).fetchone()
    result = dict(zip(("medicines", "suppliers", "batches", "purchases", "sales"), counts))
    stocks = conn.execute("""SELECT
        COALESCE(sum(current_stock),0),
        COALESCE(sum(current_stock) FILTER (WHERE expiry_date >= CURRENT_DATE),0)
        FROM current_inventory_view WHERE pharmacy_id=%s""", (pharmacy_id,)).fetchone()
    result.update(current_stock=int(stocks[0]), usable_stock=int(stocks[1]))
    result["expiry_buckets"] = dict(conn.execute("""SELECT expiry_status, count(*)
        FROM expiry_analysis_view WHERE pharmacy_id=%s GROUP BY expiry_status""", (pharmacy_id,)).fetchall())
    return result


def seed_arnav_demo(email, password):
    """Create this named demo once and return a non-secret inventory summary."""
    email = email.strip().lower()
    if not email or "@" not in email or len(email) > 150:
        raise ValueError("Provide a valid, unused demonstration email.")
    seed_demo(email, password, days=400, random_seed=42,
              pharmacy_name=PHARMACY_NAME, owner_name=OWNER_NAME)

    with get_connection() as conn:
        # Match the base seed's lock so concurrent base/extension runs serialize.
        conn.execute("SELECT pg_advisory_xact_lock(78204002)")
        owner = conn.execute("""SELECT u.user_id, u.full_name, p.pharmacy_id,
            p.pharmacy_name, d.days, d.seed_version
            FROM users u JOIN pharmacies p USING(user_id)
            JOIN demo_seed_runs d USING(user_id)
            WHERE lower(u.email)=%s FOR UPDATE OF u, p, d""", (email,)).fetchone()
        if not owner or owner[1] not in (OWNER_NAME, "Arnav (Demo Owner)") or owner[3] != PHARMACY_NAME or owner[4:] != (400, 1):
            raise ValueError("The email is not this script's named 400-day demo owner. No showcase records were changed.")
        user_id, _, pharmacy_id, _, _, _ = owner
        conn.execute("""CREATE TABLE IF NOT EXISTS demo_showcase_runs (
            user_id integer NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
            showcase_key text NOT NULL,
            seed_version integer NOT NULL,
            seeded_on date NOT NULL,
            created_at timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, showcase_key)
        )""")
        marker = conn.execute("""SELECT seed_version, seeded_on FROM demo_showcase_runs
            WHERE user_id=%s AND showcase_key=%s""", (user_id, SHOWCASE_KEY)).fetchone()
        if marker:
            if marker[0] != SEED_VERSION:
                raise ValueError("A different showcase version exists; no records were changed.")
            result = {"email": email, "pharmacy_id": pharmacy_id, "seeded_on": str(marker[1]),
                      "created_extension": False, **_summary(conn, pharmacy_id)}
            print("Arnav's Healthcare showcase already exists. Demo activity and credentials were preserved.")
            return result

        # Only append to the pristine baseline created for this named owner.
        # This prevents an interrupted/retried seed from adopting manual records.
        counts = _summary(conn, pharmacy_id)
        baseline = conn.execute("""SELECT b.batch_number, m.medicine_name
            FROM batches b JOIN medicines m USING(medicine_id)
            WHERE b.pharmacy_id=%s ORDER BY b.batch_number""", (pharmacy_id,)).fetchall()
        expected = [(f"SYNTH-{index + 1:02d}", item[0]) for index, item in enumerate(BASE_MEDICINES)]
        if (counts["medicines"], counts["suppliers"], counts["batches"]) != (8, 1, 8) or baseline != expected:
            raise ValueError("The named baseline has been edited. Showcase seeding stopped without changing records.")

        today = conn.execute("SELECT CURRENT_DATE").fetchone()[0]
        supplier_ids = []
        for name, contact, address in SUPPLIERS:
            supplier_ids.append(conn.execute("""INSERT INTO suppliers
                (pharmacy_id, supplier_name, contact_person, email, address)
                VALUES (%s,%s,%s,%s,%s) RETURNING supplier_id""",
                (pharmacy_id, name, contact, address, "Synthetic Pune warehouse; demonstration only")).fetchone()[0])

        medicine_ids = []
        for name, generic, category, price, reorder in EXTRA_MEDICINES:
            medicine_ids.append(conn.execute("""INSERT INTO medicines
                (pharmacy_id, medicine_name, generic_name, category, manufacturer, mrp, reorder_level)
                VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING medicine_id""",
                (pharmacy_id, name, generic, category, "Arnav Showcase Pharma (Synthetic)", Decimal(price), reorder)).fetchone()[0])

        batch_ids = {}
        receipts = defaultdict(list)
        for medicine_index, suffix, expiry_days, quantity in BATCH_SPECS:
            price = Decimal(EXTRA_MEDICINES[medicine_index][3])
            batch_id = conn.execute("""INSERT INTO batches
                (pharmacy_id, medicine_id, batch_number, manufacture_date, expiry_date, selling_price)
                VALUES (%s,%s,%s,%s,%s,%s) RETURNING batch_id""",
                (pharmacy_id, medicine_ids[medicine_index], f"AH-DEMO-{medicine_index + 1:02d}-{suffix}",
                 today - timedelta(days=180), today + timedelta(days=expiry_days), price)).fetchone()[0]
            batch_ids[medicine_index, suffix] = batch_id
            if quantity:
                # Expired stock was received before expiry; recent-history stock
                # was received before the first sale, not merely inserted first.
                days_ago = 90 if expiry_days < 0 else 35 if suffix == "A" and medicine_index in RECENT_HISTORY_MEDICINES else 7
                receipts[medicine_index % 3, days_ago].append((batch_id, quantity, price))

        for (supplier_index, days_ago), items in sorted(receipts.items()):
            purchase_id = conn.execute("""INSERT INTO purchases
                (pharmacy_id, supplier_id, invoice_number, purchase_date)
                VALUES (%s,%s,%s,%s) RETURNING purchase_id""",
                (pharmacy_id, supplier_ids[supplier_index], f"AH-DEMO-S{supplier_index + 1}-D{days_ago}",
                 today - timedelta(days=days_ago))).fetchone()[0]
            for batch_id, quantity, price in sorted(items):
                conn.execute("""INSERT INTO purchase_items(purchase_id,batch_id,quantity,unit_cost)
                    VALUES (%s,%s,%s,%s)""",
                    (purchase_id, batch_id, quantity, (price * Decimal("0.70")).quantize(Decimal("0.01"))))

        for day_index in range(28):
            sale_day = today - timedelta(days=28 - day_index)
            sale_id = conn.execute("INSERT INTO sales(pharmacy_id,sale_date) VALUES (%s,%s) RETURNING sale_id",
                (pharmacy_id, datetime.combine(sale_day, time(16, 30)))).fetchone()[0]
            for medicine_index in RECENT_HISTORY_MEDICINES:
                conn.execute("INSERT INTO sale_items(sale_id,batch_id,quantity,unit_price) VALUES (%s,%s,%s,%s)",
                    (sale_id, batch_ids[medicine_index, "A"], recent_quantity(medicine_index, day_index),
                     Decimal(EXTRA_MEDICINES[medicine_index][3])))

        # One current sale gives the instructor a recent transaction to inspect.
        # These units are excluded from completed-day forecasting until tomorrow.
        sale_id = conn.execute("INSERT INTO sales(pharmacy_id,sale_date) VALUES (%s,CURRENT_TIMESTAMP) RETURNING sale_id",
            (pharmacy_id,)).fetchone()[0]
        for medicine_index, quantity in ((0, 2), (3, 1), (5, 3)):
            conn.execute("INSERT INTO sale_items(sale_id,batch_id,quantity,unit_price) VALUES (%s,%s,%s,%s)",
                (sale_id, batch_ids[medicine_index, "A"], quantity, Decimal(EXTRA_MEDICINES[medicine_index][3])))

        counts = _summary(conn, pharmacy_id)
        if (counts["medicines"], counts["suppliers"], counts["batches"]) != (20, 4, 28):
            raise ValueError("Showcase count verification failed. The extension transaction was rolled back.")
        conn.execute("""INSERT INTO demo_showcase_runs(user_id,showcase_key,seed_version,seeded_on)
            VALUES (%s,%s,%s,%s)""", (user_id, SHOWCASE_KEY, SEED_VERSION, today))
        result = {"email": email, "pharmacy_id": pharmacy_id, "seeded_on": today.isoformat(),
                  "created_extension": True, **counts}
    print("Created Arnav's Healthcare instructor showcase. All added records are synthetic.")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", default="arnav.demo@pharmacy.example")
    args = parser.parse_args()
    try:
        print(json.dumps(seed_arnav_demo(args.email, os.getenv("DEMO_PASSWORD", "")), indent=2))
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    except Exception as exc:
        # Do not echo connection strings, passwords, or raw database exceptions.
        parser.exit(1, f"Showcase seeding failed ({type(exc).__name__}). The current transaction was rolled back; a completed baseline may remain. Check setup and configuration, then retry.\n")
