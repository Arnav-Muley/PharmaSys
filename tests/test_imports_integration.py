"""Import API regression tests in a generated, disposable PostgreSQL database.

Run separately: python tests/test_imports_integration.py
The configured role needs access to postgres and CREATE DATABASE permission.
"""
import csv
from datetime import timedelta
import importlib
import io
import os
from pathlib import Path
import sys
import unittest
from uuid import uuid4

from dotenv import load_dotenv
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
FIELDS = ["kind", "date", "reference", "medicine_name", "batch_number", "quantity",
          "expiry_date", "selling_price", "unit_cost", "unit_price", "supplier_name",
          "category", "generic_name", "manufacturer", "reorder_level"]


class ImportApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        load_dotenv(ROOT / ".env")
        cls.original_url = os.environ["DATABASE_URL"]
        cls.dbname = "pharmacy_import_test_" + uuid4().hex[:12]
        cls.admin_url = make_conninfo(cls.original_url, dbname="postgres")
        with psycopg.connect(cls.admin_url, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(cls.dbname)))
        cls.addClassCleanup(cls.cleanup_database)
        os.environ["DATABASE_URL"] = make_conninfo(cls.original_url, dbname=cls.dbname)
        # Never retain a previously imported development connection setting.
        for module in ("config", "database"):
            if module in sys.modules:
                importlib.reload(sys.modules[module])
        from scripts.setup_database import setup
        setup()
        from fastapi.testclient import TestClient
        from main import app
        cls.client = TestClient(app)
        cls.addClassCleanup(cls.client.close)
        from database import get_connection
        with get_connection() as conn:
            cls.today = conn.execute("SELECT CURRENT_DATE").fetchone()[0]

    @classmethod
    def cleanup_database(cls):
        os.environ["DATABASE_URL"] = cls.original_url
        assert cls.dbname.startswith("pharmacy_import_test_")
        with psycopg.connect(cls.admin_url, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(cls.dbname)))
        for module in ("config", "database"):
            if module in sys.modules:
                importlib.reload(sys.modules[module])

    def request(self, method, path, headers=None, data=None, status=200):
        response = self.client.request(method, path, headers=headers, json=data)
        self.assertEqual(response.status_code, status, f"{method} {path}: {response.text}")
        return response.json()

    def owner(self):
        email = f"{uuid4().hex}@example.test"
        owner = self.request("POST", "/register", data={"full_name": "Import Test Owner", "email": email,
            "password": "ImportTestPassword123!"}, status=201)
        login = self.request("POST", "/login", data={"email": email, "password": "ImportTestPassword123!"})
        headers = {"Authorization": "Bearer " + login["access_token"]}
        self.request("POST", "/pharmacy", headers, {"pharmacy_name": "Import test pharmacy"})
        pharmacy = self.request("GET", "/pharmacy", headers)
        return headers, owner["user_id"], pharmacy["pharmacy_id"]

    def row(self, kind="opening", **changes):
        defaults = {"kind": kind, "date": (self.today - timedelta(days=30)).isoformat(),
            "reference": {"opening": "OPEN-1", "purchase": "P-1", "sale": "S-1"}[kind],
            "medicine_name": "Imported Vitamin", "batch_number": "IMP-01", "quantity": 20,
            "expiry_date": (self.today + timedelta(days=90)).isoformat(), "selling_price": "10.00",
            "reorder_level": 10}
        if kind == "purchase":
            defaults.update(supplier_name="Imported Supplier", unit_cost="6.00")
        if kind == "sale":
            defaults.update(unit_price="10.00", date=(self.today - timedelta(days=2)).isoformat())
        return {**defaults, **changes}

    def upload(self, headers, rows):
        content = io.StringIO(newline="")
        writer = csv.DictWriter(content, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
        response = self.client.post("/imports/upload", headers=headers,
            files={"file": ("ledger.csv", content.getvalue().encode(), "text/csv")})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def preview(self, headers, upload, status=200):
        return self.request("POST", f"/imports/{upload['upload_id']}/preview", headers,
            {"mapping": {field: field for field in FIELDS}, "default_kind": "mixed", "date_format": "YMD"}, status)

    def commit(self, headers, upload, preview, status=200):
        return self.request("POST", f"/imports/{upload['upload_id']}/commit", headers,
            {"review_id": preview["review_id"]}, status)

    def import_rows(self, headers, rows):
        upload = self.upload(headers, rows)
        preview = self.preview(headers, upload)
        self.assertEqual(preview["errors"], [])
        return self.commit(headers, upload, preview), upload, preview

    def test_opening_purchase_sale_lifecycle_and_forecast(self):
        headers, _, _ = self.owner()
        rows = [self.row(), self.row("purchase", quantity=10, date=(self.today - timedelta(days=5)).isoformat()),
                self.row("sale", quantity=5)]
        upload = self.upload(headers, rows)
        preview = self.preview(headers, upload)
        self.assertEqual(preview["errors"], [])
        self.assertEqual(preview["summary"], {"total_rows": 3, "new_rows": 3, "duplicate_rows": 0,
            "new_medicines": 1, "new_batches": 1, "new_suppliers": 1,
            "opening_units": 20, "purchased_units": 10, "sold_units": 5})
        self.assertEqual(self.request("GET", "/medicines", headers), [])
        result = self.commit(headers, upload, preview)
        self.assertEqual(result["imported_rows"], 3)
        inventory = self.request("GET", "/inventory", headers)[0]
        self.assertEqual((inventory["opening_quantity"], inventory["purchased_quantity"], inventory["sold_quantity"], inventory["current_stock"]), (20, 10, 5, 25))
        self.assertEqual(len(self.request("GET", "/purchases", headers)), 1)
        self.assertEqual(len(self.request("GET", "/sales", headers)), 1)
        dashboard = self.request("GET", "/dashboard", headers)
        self.assertEqual(dashboard["total_current_stock"], 25)
        forecast = self.request("GET", "/forecast", headers)["medicines"][0]
        self.assertEqual((forecast["usable_stock"], forecast["history_days"], forecast["method"]), (25, 2, "recent_average"))
        self.assertGreater(forecast["predicted_demand"], 0)
        from database import get_connection
        with get_connection() as conn:
            self.assertEqual(conn.execute("SELECT get_current_stock(%s)", (inventory["medicine_id"],)).fetchone()[0], 25)
        history = self.request("GET", "/imports", headers)
        self.assertEqual(history[0]["status"], "committed")
        self.assertIsNotNone(history[0]["committed_at"])

    def test_idempotence_duplicate_conflict_and_stale_review(self):
        headers, _, _ = self.owner()
        rows = [self.row()]
        upload = self.upload(headers, rows)
        first = self.preview(headers, upload)
        second = self.preview(headers, upload)
        self.assertNotEqual(first["review_id"], second["review_id"])
        self.commit(headers, upload, first, 409)
        result = self.commit(headers, upload, second)
        self.assertEqual(self.commit(headers, upload, second), result)
        again, _, duplicate = self.import_rows(headers, rows)
        self.assertEqual(duplicate["summary"]["duplicate_rows"], 1)
        self.assertEqual((again["imported_rows"], again["skipped_rows"]), (0, 1))
        conflict = self.preview(headers, self.upload(headers, [self.row(quantity=21)]))
        self.assertTrue(conflict["errors"])
        self.assertIsNone(conflict["review_id"])
        self.assertEqual(self.request("GET", "/inventory", headers)[0]["current_stock"], 20)

    def test_owner_isolation(self):
        owner_a, _, _ = self.owner()
        owner_b, _, _ = self.owner()
        upload = self.upload(owner_a, [self.row()])
        preview = self.preview(owner_a, upload)
        self.preview(owner_b, upload, 404)
        self.commit(owner_b, upload, preview, 404)
        self.assertEqual(self.request("GET", "/imports", owner_b), [])
        self.assertEqual(self.request("GET", "/medicines", owner_a), [])
        self.commit(owner_a, upload, preview)
        self.assertEqual(self.request("GET", "/inventory", owner_b), [])

    def test_invalid_rows_and_chronology_do_not_write_inventory(self):
        headers, _, _ = self.owner()
        invalid = self.preview(headers, self.upload(headers, [self.row(), self.row("sale", quantity=-2)]))
        self.assertTrue(invalid["errors"])
        self.assertIsNone(invalid["review_id"])
        rows = [self.row("purchase", quantity=10, date=(self.today - timedelta(days=5)).isoformat()),
                self.row("sale", quantity=5, date=(self.today - timedelta(days=10)).isoformat())]
        chronological = self.preview(headers, self.upload(headers, rows))
        self.assertTrue(any("negative stock" in error["message"] for error in chronological["errors"]))
        self.assertEqual(self.request("GET", "/medicines", headers), [])
        self.assertEqual(self.request("GET", "/purchases", headers), [])
        self.assertEqual(self.request("GET", "/sales", headers), [])

    def test_expired_batch_allows_history_but_rejects_later_sales(self):
        headers, _, _ = self.owner()
        expiry = (self.today - timedelta(days=10)).isoformat()
        self.import_rows(headers, [self.row(expiry_date=expiry), self.row("sale", quantity=5,
            expiry_date=expiry, date=(self.today - timedelta(days=20)).isoformat())])
        forecast = self.request("GET", "/forecast", headers)["medicines"][0]
        self.assertEqual((forecast["current_stock"], forecast["usable_stock"]), (15, 0))
        invalid = self.preview(headers, self.upload(headers, [self.row("sale", reference="AFTER-EXPIRY", quantity=1,
            expiry_date=expiry, date=(self.today - timedelta(days=5)).isoformat())]))
        self.assertTrue(any("expiry" in error["message"] for error in invalid["errors"]))
        self.assertEqual(len(self.request("GET", "/sales", headers)), 1)

    def test_stock_changed_after_preview_requires_new_review(self):
        headers, _, _ = self.owner()
        self.import_rows(headers, [self.row(quantity=10)])
        sale_upload = self.upload(headers, [self.row("sale", quantity=8)])
        preview = self.preview(headers, sale_upload)
        self.assertEqual(preview["errors"], [])
        batch_id = self.request("GET", "/batches", headers)[0]["batch_id"]
        self.request("POST", "/sales", headers, {"items": [{"batch_id": batch_id, "quantity": 5, "unit_price": 10}]})
        self.commit(headers, sale_upload, preview, 409)
        self.assertEqual(self.request("GET", "/inventory", headers)[0]["current_stock"], 5)
        self.assertEqual(len(self.request("GET", "/sales", headers)), 1)

    def test_backfill_preserves_later_sale_stock(self):
        headers, _, _ = self.owner()
        self.import_rows(headers, [self.row("purchase", quantity=100, date=(self.today - timedelta(days=20)).isoformat()),
            self.row("sale", quantity=90, date=(self.today - timedelta(days=1)).isoformat())])
        # Current stock is only 10, but the entire combined historical ledger
        # supports this sale and a later receipt that replenishes the old sale.
        self.import_rows(headers, [self.row("sale", reference="BACK-S", quantity=50, date=(self.today - timedelta(days=15)).isoformat()),
            self.row("purchase", reference="BACK-P", quantity=50, date=(self.today - timedelta(days=10)).isoformat())])
        self.assertEqual(self.request("GET", "/inventory", headers)[0]["current_stock"], 10)
        invalid = self.preview(headers, self.upload(headers, [self.row(reference="TOO-LATE-OPENING",
            date=(self.today - timedelta(days=3)).isoformat())]))
        self.assertTrue(any("first recorded movement" in error["message"] for error in invalid["errors"]))

    def test_reference_groups_and_manual_invoice_collision(self):
        headers, _, _ = self.owner()
        rows = [self.row("purchase", batch_number=batch, quantity=10) for batch in ("IMP-A", "IMP-B")]
        rows += [self.row("sale", batch_number=batch, quantity=2) for batch in ("IMP-A", "IMP-B")]
        self.import_rows(headers, rows)
        self.assertEqual(len(self.request("GET", "/purchases", headers)), 1)
        self.assertEqual(len(self.request("GET", "/sales", headers)), 1)
        # Another batch can extend an imported header with matching metadata.
        self.import_rows(headers, [self.row("purchase", batch_number="IMP-C", quantity=4)])
        self.assertEqual(len(self.request("GET", "/purchases", headers)), 1)
        batch_id = self.request("GET", "/batches", headers)[0]["batch_id"]
        supplier_id = self.request("GET", "/suppliers", headers)[0]["supplier_id"]
        self.request("POST", "/purchases", headers, {"supplier_id": supplier_id, "invoice_number": "MANUAL-1",
            "items": [{"batch_id": batch_id, "quantity": 1, "unit_cost": 6}]})
        collision = self.preview(headers, self.upload(headers, [self.row("purchase", batch_number="IMP-D", reference="MANUAL-1")]))
        self.assertTrue(any("manual" in error["message"].lower() for error in collision["errors"]))
        conflicting_group = self.preview(headers, self.upload(headers, [self.row("sale", reference="S-1", batch_number="IMP-C", quantity=1,
            date=(self.today - timedelta(days=1)).isoformat())]))
        self.assertTrue(any("different date" in error["message"] for error in conflicting_group["errors"]))

    def test_opening_immutability_and_no_invented_sales(self):
        headers, _, _ = self.owner()
        self.import_rows(headers, [self.row(quantity=3)])
        forecast = self.request("GET", "/forecast", headers)["medicines"][0]
        self.assertEqual((forecast["method"], forecast["predicted_demand"], forecast["recommended_reorder_quantity"]), ("no_sales_history", 0, 7))
        self.assertEqual(self.request("GET", "/sales", headers), [])
        self.assertEqual(self.request("GET", "/purchases", headers), [])
        batch = self.request("GET", "/batches", headers)[0]
        from database import get_connection
        with self.assertRaises(psycopg.errors.CheckViolation):
            with get_connection() as conn:
                conn.execute("UPDATE stock_openings SET quantity=500 WHERE batch_id=%s", (batch["batch_id"],))
        self.assertEqual(self.request("GET", "/inventory", headers)[0]["current_stock"], 3)
        self.request("DELETE", f"/batches/{batch['batch_id']}", headers, status=409)
        new_medicine = self.request("POST", "/medicines", headers, {"medicine_name": "Different Medicine"})
        self.request("PUT", f"/batches/{batch['batch_id']}", headers,
            {"medicine_id": new_medicine["medicine_id"], "batch_number": batch["batch_number"],
             "expiry_date": batch["expiry_date"], "selling_price": batch["selling_price"]}, 409)

    def test_multisheet_xlsx_selection(self):
        from openpyxl import Workbook
        headers, _, _ = self.owner()
        workbook = Workbook()
        workbook.active.title = "Other"
        workbook.active.append(FIELDS)
        workbook.active.append([self.row(medicine_name="Unselected Medicine").get(field, "") for field in FIELDS])
        ledger = workbook.create_sheet("Ledger")
        ledger.append(FIELDS)
        ledger.append([self.row().get(field, "") for field in FIELDS])
        content = io.BytesIO()
        workbook.save(content)
        response = self.client.post("/imports/upload", headers=headers, data={"sheet": "Ledger"},
            files={"file": ("workbook.xlsx", content.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
        self.assertEqual(response.status_code, 200, response.text)
        upload = response.json()
        self.assertEqual(upload["selected_sheet"], "Ledger")
        preview = self.preview(headers, upload)
        self.assertEqual(preview["errors"], [])
        self.commit(headers, upload, preview)
        medicines = self.request("GET", "/medicines", headers)
        self.assertEqual([item["medicine_name"] for item in medicines], ["Imported Vitamin"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
