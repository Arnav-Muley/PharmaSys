"""Install the original schema or apply additive migrations without deleting data."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from database import get_connection


CHECKS = {
    "duplicate normalized emails": "SELECT count(*) FROM (SELECT lower(email) FROM users GROUP BY lower(email) HAVING count(*) > 1) duplicates",
    "null reorder levels": "SELECT count(*) FROM medicines WHERE reorder_level IS NULL",
    "negative inventory": "SELECT count(*) FROM current_inventory_view WHERE current_stock < 0",
    "invalid batch date order": "SELECT count(*) FROM batches WHERE manufacture_date > expiry_date",
    "invalid latitude": "SELECT count(*) FROM pharmacies WHERE latitude NOT BETWEEN -90 AND 90",
    "invalid longitude": "SELECT count(*) FROM pharmacies WHERE longitude NOT BETWEEN -180 AND 180",
    "blank pharmacy names": "SELECT count(*) FROM pharmacies WHERE length(trim(pharmacy_name)) = 0",
    "blank medicine names": "SELECT count(*) FROM medicines WHERE length(trim(medicine_name)) = 0",
    "blank supplier names": "SELECT count(*) FROM suppliers WHERE length(trim(supplier_name)) = 0",
    "blank batch numbers": "SELECT count(*) FROM batches WHERE length(trim(batch_number)) = 0",
    "cross-owner batches": "SELECT count(*) FROM batches b JOIN medicines m USING(medicine_id) WHERE b.pharmacy_id <> m.pharmacy_id",
    "cross-owner purchases": "SELECT count(*) FROM purchases p JOIN suppliers s USING(supplier_id) WHERE p.pharmacy_id <> s.pharmacy_id",
    "cross-owner purchase items": "SELECT count(*) FROM purchase_items i JOIN purchases p USING(purchase_id) JOIN batches b USING(batch_id) WHERE p.pharmacy_id <> b.pharmacy_id",
    "cross-owner sale items": "SELECT count(*) FROM sale_items i JOIN sales s USING(sale_id) JOIN batches b USING(batch_id) WHERE s.pharmacy_id <> b.pharmacy_id",
}


def verify_existing_data(conn):
    problems = {name: conn.execute(sql).fetchone()[0] for name, sql in CHECKS.items()}
    problems = {name: count for name, count in problems.items() if count}
    if problems:
        details = "; ".join(f"{name}: {count}" for name, count in problems.items())
        raise RuntimeError(f"Migration stopped; existing rows need review ({details}). No rows were deleted or corrected.")


def setup(check_only=False):
    with get_connection() as conn:
        # Serialize setup processes; this lock ends with the transaction.
        conn.execute("SELECT pg_advisory_xact_lock(78204001)")
        exists = conn.execute("SELECT to_regclass('public.users')").fetchone()[0]
        if not exists:
            if check_only:
                print("Database is empty. Run setup without --check to install the schema.")
                return
            conn.execute((ROOT / "db" / "schema.sql").read_text(encoding="utf-8"))
            conn.execute("SET search_path TO public")
            print("Installed original schema into the empty database.")
        verify_existing_data(conn)
        print("Existing data integrity checks passed.")
        if check_only:
            return
        conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
            version text PRIMARY KEY,
            applied_at timestamp NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        applied = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
        for path in sorted((ROOT / "db" / "migrations").glob("*.sql")):
            if path.name in applied:
                print(f"Already applied: {path.name}")
                continue
            conn.execute(path.read_text(encoding="utf-8"))
            conn.execute("INSERT INTO schema_migrations(version) VALUES (%s)", (path.name,))
            print(f"Applied: {path.name}")
        verify_existing_data(conn)
    print("Database is ready. Existing records were preserved.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Only check the current schema and data")
    args = parser.parse_args()
    try:
        setup(args.check)
    except Exception as exc:
        # PostgreSQL connection strings may contain credentials; never echo them.
        if isinstance(exc, RuntimeError):
            parser.exit(1, f"{exc}\n")
        parser.exit(1, f"Database setup failed ({type(exc).__name__}). Check DATABASE_URL and PostgreSQL availability. The transaction was rolled back.\n")
