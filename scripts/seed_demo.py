"""Opt-in, repeatable synthetic sales history for a separate demonstration owner."""
import argparse
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
import math
import os
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from database import get_connection
from pwdlib import PasswordHash


# Each unit means one retail pack, bottle or sachet, consistently across stock
# and sales. Prices are synthetic INR values, not pharmacy/medical guidance.
MEDICINES = [
    ("Paracetamol 500 mg (10 tablets)", "Paracetamol", "analgesics", "24.00", 7.0, 50),
    ("Ibuprofen 200 mg (10 tablets)", "Ibuprofen", "analgesics", "32.00", 3.2, 30),
    ("Amoxicillin 500 mg (10 capsules)", "Amoxicillin", "antibiotics", "95.00", 2.2, 8),
    ("Cetirizine 10 mg (10 tablets)", "Cetirizine", "antihistamines", "28.00", 4.0, 18),
    ("Cough Relief Syrup 100 ml", "Dextromethorphan", "cold/cough", "88.00", 3.2, 12),
    ("ORS Sachet 21 g", "Oral rehydration salts", "ORS", "22.00", 5.5, 18),
    ("Antacid Chewable (10 tablets)", "Calcium carbonate", "antacids", "38.00", 3.5, 35),
    ("Daily Multivitamin (15 tablets)", "Multivitamin", "vitamins", "110.00", 2.6, 32),
]


def seasonal_multiplier(category, day):
    """Deliberately simple Indian-season demand patterns for model practice."""
    if category == "cold/cough":
        return 1.9 if day.month in (11, 12, 1, 2) else 0.75
    if category == "ORS":
        return 2.0 if day.month in (3, 4, 5, 6) else 0.65
    if category == "antihistamines":
        return 1.45 if day.month in (2, 3, 7, 8, 9) else 0.9
    if category == "vitamins":
        return 1.15 if day.month in (11, 12, 1) else 1.0
    return 1.0


def generate_history(days, end_date, random_seed):
    rng = random.Random(random_seed)
    start = end_date - timedelta(days=days - 1)
    history = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        quantities = []
        for _, _, category, _, daily_average, _ in MEDICINES:
            weekend = 1.12 if day.weekday() >= 5 else 1.0
            trend = 0.9 + 0.2 * offset / max(days - 1, 1)
            average = daily_average * seasonal_multiplier(category, day) * weekend * trend
            # Moderate noise and occasional zero-sales days retain realistic
            # variability while keeping the seasonal pattern explainable.
            quantity = max(0, round(rng.gauss(average, math.sqrt(average))))
            if rng.random() < 0.03:
                quantity = 0
            quantities.append(quantity)
        history.append((day, quantities))
    return history


def seed_demo(email, password, days=400, random_seed=42, *,
              pharmacy_name="Seasonal Demo Pharmacy", owner_name="Synthetic Demo Owner"):
    if days < 365:
        raise ValueError("Use at least 365 days so the history contains all seasons.")
    if len(password) < 8:
        raise ValueError("Set DEMO_PASSWORD to a password of at least 8 characters.")
    pharmacy_name, owner_name = pharmacy_name.strip(), owner_name.strip()
    if not pharmacy_name or len(pharmacy_name) > 150 or not owner_name or len(owner_name) > 100:
        raise ValueError("Provide a pharmacy name of 1–150 characters and owner name of 1–100 characters.")
    email = email.strip().lower()
    with get_connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(78204002)")
        if not conn.execute("SELECT to_regclass('public.demo_seed_runs')").fetchone()[0]:
            raise ValueError("Run scripts/setup_database.py before seeding.")
        row = conn.execute("""SELECT u.user_id, d.days FROM users u
            LEFT JOIN demo_seed_runs d USING(user_id) WHERE lower(u.email) = %s""", (email,)).fetchone()
        if row:
            if row[1] is not None:
                print(f"Synthetic demo already exists for {email} ({row[1]} days). No data changed.")
                return
            raise ValueError("This email already belongs to an existing account. Choose a new --email; existing accounts are never modified.")

        # Use the database's date so history ends before the application reports
        # today's sales, regardless of the shell's timezone.
        today = conn.execute("SELECT CURRENT_DATE").fetchone()[0]
        history = generate_history(days, today - timedelta(days=1), random_seed)
        first_day, last_day = history[0][0], history[-1][0]
        user_id = conn.execute("""INSERT INTO users(full_name, email, password_hash)
            VALUES (%s, %s, %s) RETURNING user_id""",
            (owner_name, email, PasswordHash.recommended().hash(password))).fetchone()[0]
        pharmacy_id = conn.execute("""INSERT INTO pharmacies
            (user_id, pharmacy_name, address, city, state, latitude, longitude)
            VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING pharmacy_id""",
            (user_id, pharmacy_name, "Synthetic demonstration address", "Pune", "Maharashtra", 18.5204, 73.8567)).fetchone()[0]
        supplier_id = conn.execute("""INSERT INTO suppliers
            (pharmacy_id, supplier_name, contact_person, email, address)
            VALUES (%s, %s, %s, %s, %s) RETURNING supplier_id""",
            (pharmacy_id, "Demo Healthcare Distributors", "Synthetic Contact", "supplier@example.invalid", "Synthetic Pune warehouse")).fetchone()[0]

        batch_ids = []
        for index, (name, generic, category, price, average, _) in enumerate(MEDICINES):
            medicine_id = conn.execute("""INSERT INTO medicines
                (pharmacy_id, medicine_name, generic_name, category, manufacturer, mrp, reorder_level)
                VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING medicine_id""",
                (pharmacy_id, name, generic, category, "Synthetic Pharma Ltd", Decimal(price), math.ceil(average * 5))).fetchone()[0]
            # Two soon-expiring batches make the expiry report useful to demo.
            expiry = today + timedelta(days=25 if index in (2, 4) else 270)
            batch_id = conn.execute("""INSERT INTO batches
                (pharmacy_id, medicine_id, batch_number, manufacture_date, expiry_date, selling_price)
                VALUES (%s, %s, %s, %s, %s, %s) RETURNING batch_id""",
                (pharmacy_id, medicine_id, f"SYNTH-{index + 1:02d}", first_day - timedelta(days=30), expiry, Decimal(price))).fetchone()[0]
            batch_ids.append(batch_id)

        by_month = defaultdict(list)
        for day, quantities in history:
            by_month[(day.year, day.month)].append((day, quantities))
        stock = [0] * len(MEDICINES)
        sale_count = item_count = purchase_count = 0
        for (year, month), rows in sorted(by_month.items()):
            monthly_demand = [sum(q[index] for _, q in rows) for index in range(len(MEDICINES))]
            order = [max(0, demand + MEDICINES[index][5] - stock[index]) for index, demand in enumerate(monthly_demand)]
            purchase_id = conn.execute("""INSERT INTO purchases
                (pharmacy_id, supplier_id, invoice_number, purchase_date)
                VALUES (%s, %s, %s, %s) RETURNING purchase_id""",
                (pharmacy_id, supplier_id, f"SYNTH-{year}-{month:02d}", rows[0][0] - timedelta(days=1))).fetchone()[0]
            purchase_count += 1
            for index, quantity in enumerate(order):
                if not quantity:
                    continue
                conn.execute("INSERT INTO purchase_items(purchase_id, batch_id, quantity, unit_cost) VALUES (%s,%s,%s,%s)",
                    (purchase_id, batch_ids[index], quantity, (Decimal(MEDICINES[index][3]) * Decimal('0.72')).quantize(Decimal('0.01'))))
                stock[index] += quantity

            for day, quantities in rows:
                if not any(quantities):
                    continue
                sale_id = conn.execute("INSERT INTO sales(pharmacy_id, sale_date) VALUES (%s,%s) RETURNING sale_id",
                    (pharmacy_id, datetime.combine(day, time(18, 0)))).fetchone()[0]
                sale_count += 1
                for index, quantity in enumerate(quantities):
                    if not quantity:
                        continue
                    conn.execute("INSERT INTO sale_items(sale_id, batch_id, quantity, unit_price) VALUES (%s,%s,%s,%s)",
                        (sale_id, batch_ids[index], quantity, Decimal(MEDICINES[index][3])))
                    stock[index] -= quantity
                    item_count += 1
        conn.execute("""INSERT INTO demo_seed_runs(user_id, seed_version, days, first_sale_date, last_sale_date)
            VALUES (%s,1,%s,%s,%s)""", (user_id, days, first_day, last_day))
    print(f"Created separate synthetic owner: {email}")
    print(f"History: {first_day} to {last_day}; {len(MEDICINES)} medicines, {purchase_count} purchases, {sale_count} daily sales, {item_count} sale items.")
    print("Login with this email and your DEMO_PASSWORD. Existing owners and their data were unchanged.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--email", default="demo@pharmacy.example")
    parser.add_argument("--days", type=int, default=400)
    parser.add_argument("--random-seed", type=int, default=42)
    parser.add_argument("--pharmacy-name", default="Seasonal Demo Pharmacy")
    parser.add_argument("--owner-name", default="Synthetic Demo Owner")
    args = parser.parse_args()
    try:
        seed_demo(args.email, os.getenv("DEMO_PASSWORD", ""), args.days, args.random_seed,
                  pharmacy_name=args.pharmacy_name, owner_name=args.owner_name)
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    except Exception as exc:
        parser.exit(1, f"Seeding failed ({type(exc).__name__}); the transaction was rolled back. Check database setup and configuration.\n")
