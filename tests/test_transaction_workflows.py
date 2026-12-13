"""Returns, corrections, settings and PDFs against a disposable PostgreSQL DB.

Run this script separately: python tests/test_transaction_workflows.py.
The configured role must be able to create a database; live records are never used.
"""
from datetime import date, timedelta
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from io import BytesIO
import os
from pathlib import Path
import re
import sys
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_api_integration as integration_helpers


class TransactionWorkflowTests(unittest.TestCase):
    # Reuse fixture helpers without inheriting/re-running the original tests.
    request = integration_helpers.PharmacyApiTests.request
    owner = integration_helpers.PharmacyApiTests.owner
    stock_fixture = integration_helpers.PharmacyApiTests.stock_fixture

    @classmethod
    def setUpClass(cls):
        load_dotenv(ROOT / '.env')
        cls.original_url = os.environ['DATABASE_URL']
        cls.dbname = 'pharmacy_workflow_test_' + uuid4().hex[:12]
        cls.admin_url = make_conninfo(cls.original_url, dbname='postgres')
        cls.test_url = make_conninfo(cls.original_url, dbname=cls.dbname)
        with psycopg.connect(cls.admin_url, autocommit=True) as conn:
            conn.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(cls.dbname)))
        cls.addClassCleanup(cls.cleanup_database)
        os.environ['DATABASE_URL'] = cls.test_url
        # Also redirect already-imported modules when invoked through discovery.
        cls.saved_config_url = getattr(sys.modules.get('config'), 'DATABASE_URL', cls.original_url)
        cls.saved_database_url = getattr(sys.modules.get('database'), 'DATABASE_URL', cls.original_url)
        import config
        import database
        config.DATABASE_URL = database.DATABASE_URL = cls.test_url
        with database.get_connection() as conn:
            assert conn.execute('SELECT current_database()').fetchone()[0] == cls.dbname
        from scripts.setup_database import setup
        setup()
        from fastapi.testclient import TestClient
        from main import app
        cls.client = TestClient(app)
        cls.addClassCleanup(cls.client.close)

    @classmethod
    def cleanup_database(cls):
        os.environ['DATABASE_URL'] = cls.original_url
        if hasattr(cls, 'saved_config_url'):
            import config
            import database
            config.DATABASE_URL = cls.saved_config_url
            database.DATABASE_URL = cls.saved_database_url
        assert re.fullmatch(r'pharmacy_workflow_test_[0-9a-f]{12}', cls.dbname)
        with psycopg.connect(cls.admin_url, autocommit=True) as conn:
            conn.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(cls.dbname)))

    def stock(self, headers, batch):
        return next(row['current_stock'] for row in self.request('GET', '/inventory', headers)
                    if row['batch_id'] == batch)

    def sell(self, headers, batch, quantity, price=12):
        result = self.request('POST', '/sales', headers,
                              {'items': [{'batch_id': batch, 'quantity': quantity, 'unit_price': price}]})
        return self.request('GET', f"/transactions/sales/{result['sale_id']}", headers)

    def return_payload(self, detail, quantity, restock=False):
        return {'revision': detail['header']['revision'], 'reason': 'Customer returned goods',
                'items': [{'item_id': detail['items'][0]['item_id'], 'quantity': quantity, 'restock': restock}]}

    def test_customer_returns_restock_disposal_partial_limits_and_stale_revision(self):
        headers, *_ = self.owner()
        _, _, batch, *_ = self.stock_fixture(headers, stock=20)
        sale = self.sell(headers, batch, 8)
        path = f"/transactions/sales/{sale['id']}"
        first = self.request('POST', path + '/return', headers, self.return_payload(sale, 2))
        self.assertEqual(self.stock(headers, batch), 12)
        self.assertEqual(Decimal(str(first['net_total'])), Decimal(72))
        self.assertEqual(first['items'][0]['returned_quantity'], 2)
        self.request('POST', path + '/return', headers, self.return_payload(sale, 1), status=409)
        second = self.request('POST', path + '/return', headers, self.return_payload(first, 3, True))
        self.assertEqual(self.stock(headers, batch), 15)
        self.assertEqual(Decimal(str(second['net_total'])), Decimal(36))
        self.assertEqual(second['header']['revision'], 2)
        self.assertEqual([r['restock'] for r in second['returns']], [False, True])
        self.request('POST', path + '/return', headers, self.return_payload(second, 4), status=422)
        self.request('POST', path + '/correct', headers, {
            'revision': 2, 'reason': 'Attempt after return', 'items': [
                {'item_id': second['items'][0]['item_id'], 'quantity': 7, 'unit_price': 12}]}, status=409)
        final = self.request('GET', path, headers)
        self.assertEqual(len(final['audit']), 2)
        self.assertEqual(final['header']['revision'], 2)
        dashboard = self.request('GET', '/dashboard', headers)
        self.assertEqual(Decimal(str(dashboard['total_sales_value'])), Decimal(36))

    def test_supplier_return_stock_failure_rolls_back_earlier_lines_and_audit(self):
        headers, *_ = self.owner()
        _, supplier, batch_a, *_ = self.stock_fixture(headers, stock=0)
        _, _, batch_b, *_ = self.stock_fixture(headers, stock=0)
        bought = self.request('POST', '/purchases', headers, {'supplier_id': supplier,
            'invoice_number': 'MULTI-' + uuid4().hex[:8], 'items': [
                {'batch_id': batch_a, 'quantity': 10, 'unit_cost': 8},
                {'batch_id': batch_b, 'quantity': 10, 'unit_cost': 8}]})
        self.sell(headers, batch_b, 9)
        path = f"/transactions/purchases/{bought['purchase_id']}"
        purchase = self.request('GET', path, headers)
        payload = {'revision': 0, 'reason': 'Supplier return', 'items': [
            {'item_id': item['item_id'], 'quantity': 2, 'restock': False}
            for item in purchase['items']]}
        self.request('POST', path + '/return', headers, payload, status=409)
        unchanged = self.request('GET', path, headers)
        self.assertEqual(unchanged['audit'], [])
        self.assertEqual(unchanged['returns'], [])
        self.assertEqual(unchanged['header']['revision'], 0)
        self.assertEqual((self.stock(headers, batch_a), self.stock(headers, batch_b)), (10, 1))
        payload['items'][0]['quantity'] = 3
        payload['items'][1]['quantity'] = 1
        changed = self.request('POST', path + '/return', headers, payload)
        self.assertEqual((self.stock(headers, batch_a), self.stock(headers, batch_b)), (7, 0))
        self.assertEqual(Decimal(str(changed['net_total'])), Decimal(128))

    def test_correction_audit_preserves_before_after_and_stale_request_has_no_effect(self):
        headers, *_ = self.owner()
        _, _, batch, *_ = self.stock_fixture(headers)
        sale = self.sell(headers, batch, 5)
        path = f"/transactions/sales/{sale['id']}"
        payload = {'revision': 0, 'reason': 'Correct entered quantity and price', 'items': [
            {'item_id': sale['items'][0]['item_id'], 'quantity': 3, 'unit_price': 10}]}
        corrected = self.request('POST', path + '/correct', headers, payload)
        self.assertEqual(self.stock(headers, batch), 17)
        self.assertEqual(Decimal(str(corrected['net_total'])), Decimal(30))
        self.assertEqual(corrected['header']['revision'], 1)
        audit = corrected['audit'][0]
        self.assertEqual(audit['action'], 'correction')
        self.assertEqual(audit['reason'], payload['reason'])
        self.assertEqual(audit['before_snapshot']['items'][0]['quantity'], 5)
        self.assertEqual(audit['after_snapshot']['items'][0]['quantity'], 3)
        self.request('POST', path + '/correct', headers, payload, status=409)
        self.assertEqual(self.request('GET', path, headers), corrected)
        # Voiding a line retains its ID and its audit trail.
        payload['revision'] = 1
        payload['items'][0]['quantity'] = 0
        voided = self.request('POST', path + '/correct', headers, payload)
        self.assertEqual(voided['items'][0]['item_id'], sale['items'][0]['item_id'])
        self.assertEqual(self.stock(headers, batch), 20)
        self.assertEqual(len(voided['audit']), 2)

    def test_historical_negative_correction_rejected_even_with_positive_current_stock(self):
        headers, *_ = self.owner()
        _, supplier, batch, *_ = self.stock_fixture(headers, stock=0)
        owner = self.request('GET', '/pharmacy', headers)['pharmacy_id']
        # These dated fixture writes go only to the generated test database.
        with psycopg.connect(self.test_url) as conn:
            today = conn.execute('SELECT CURRENT_DATE').fetchone()[0]
            first = conn.execute('''INSERT INTO purchases(pharmacy_id,supplier_id,invoice_number,purchase_date)
                VALUES (%s,%s,%s,%s) RETURNING purchase_id''',
                (owner, supplier, 'EARLY-' + uuid4().hex[:8], today - timedelta(days=10))).fetchone()[0]
            conn.execute('INSERT INTO purchase_items(purchase_id,batch_id,quantity,unit_cost) VALUES (%s,%s,10,8)', (first, batch))
            sale = conn.execute('INSERT INTO sales(pharmacy_id,sale_date) VALUES (%s,%s) RETURNING sale_id',
                                (owner, today - timedelta(days=5))).fetchone()[0]
            conn.execute('INSERT INTO sale_items(sale_id,batch_id,quantity,unit_price) VALUES (%s,%s,8,12)', (sale, batch))
            later = conn.execute('''INSERT INTO purchases(pharmacy_id,supplier_id,invoice_number,purchase_date)
                VALUES (%s,%s,%s,%s) RETURNING purchase_id''',
                (owner, supplier, 'LATER-' + uuid4().hex[:8], today - timedelta(days=1))).fetchone()[0]
            conn.execute('INSERT INTO purchase_items(purchase_id,batch_id,quantity,unit_cost) VALUES (%s,%s,10,8)', (later, batch))
        path = f'/transactions/purchases/{first}'
        before = self.request('GET', path, headers)
        rejected = self.request('POST', path + '/correct', headers, {'revision': 0,
            'reason': 'Invalid historical reduction', 'items': [
                {'item_id': before['items'][0]['item_id'], 'quantity': 5, 'unit_price': 8}]}, status=409)
        self.assertIn('historical stock negative', rejected['detail'])
        self.assertEqual(self.stock(headers, batch), 12)
        self.assertEqual(self.request('GET', path, headers), before)

    def test_expired_customer_return_cannot_restock_but_can_be_recorded_as_disposal(self):
        headers, *_ = self.owner()
        _, _, batch, _, _, batch_data = self.stock_fixture(headers)
        sale = self.sell(headers, batch, 2)
        self.request('PUT', f'/batches/{batch}', headers,
                     {**batch_data, 'expiry_date': (date.today() - timedelta(days=1)).isoformat()})
        path = f"/transactions/sales/{sale['id']}"
        self.request('POST', path + '/return', headers, self.return_payload(sale, 1, True), status=409)
        self.assertEqual(self.request('GET', path, headers)['audit'], [])
        returned = self.request('POST', path + '/return', headers, self.return_payload(sale, 1))
        self.assertEqual(returned['header']['revision'], 1)
        self.assertEqual(self.stock(headers, batch), 18)

    def test_sale_waiting_for_restock_is_dated_after_the_return(self):
        """A real lock wait must not backdate a sale before the stock it consumes."""
        import transaction_routes
        headers, *_ = self.owner()
        _, _, batch, *_ = self.stock_fixture(headers, stock=1)
        original = self.sell(headers, batch, 1)
        owns_batch = Event()
        allow_return = Event()
        real_audit = transaction_routes.write_audit

        def pause_after_batch_lock(*args, **kwargs):
            owns_batch.set()
            if not allow_return.wait(10):
                raise RuntimeError('Timed out coordinating the concurrent return test')
            return real_audit(*args, **kwargs)

        with ThreadPoolExecutor(max_workers=2) as pool:
            with patch('transaction_routes.write_audit', side_effect=pause_after_batch_lock):
                returning = pool.submit(self.client.post,
                    f"/transactions/sales/{original['id']}/return", headers=headers,
                    json=self.return_payload(original, 1, True))
                try:
                    self.assertTrue(owns_batch.wait(10), 'Return did not reach the locked audit step')
                    selling = pool.submit(self.client.post, '/sales', headers=headers,
                        json={'items': [{'batch_id': batch, 'quantity': 1, 'unit_price': 12}]})
                    deadline = monotonic() + 8
                    blocked = False
                    with psycopg.connect(self.test_url, autocommit=True) as observer:
                        while monotonic() < deadline:
                            blocked = observer.execute('''SELECT EXISTS (
                                SELECT 1 FROM pg_stat_activity WHERE datname=current_database()
                                AND wait_event_type='Lock' AND cardinality(pg_blocking_pids(pid))>0
                                AND query ILIKE '%%FROM batches%%')''').fetchone()[0]
                            if blocked:
                                break
                            sleep(0.02)
                    self.assertTrue(blocked, 'Sale never reached the real PostgreSQL row-lock wait')
                finally:
                    allow_return.set()
                returned = returning.result(timeout=10)
                sold = selling.result(timeout=10)
        self.assertEqual(returned.status_code, 200, returned.text)
        self.assertEqual(sold.status_code, 200, sold.text)
        self.assertEqual(self.stock(headers, batch), 0)
        with psycopg.connect(self.test_url) as conn:
            sale_time = conn.execute('SELECT sale_date FROM sales WHERE sale_id=%s',
                                    (sold.json()['sale_id'],)).fetchone()[0]
            return_time = conn.execute('SELECT created_at FROM transaction_returns WHERE return_id=%s',
                                      (returned.json()['returns'][0]['return_id'],)).fetchone()[0]
            self.assertGreaterEqual(sale_time, return_time)
            lowest = conn.execute('''SELECT MIN(balance) FROM (
                SELECT SUM(delta) OVER (ORDER BY moment,ordering) AS balance
                FROM stock_movements WHERE batch_id=%s) ledger''', (batch,)).fetchone()[0]
            self.assertGreaterEqual(lowest, 0)

    def test_settings_transaction_and_pdf_owner_boundaries(self):
        owner_a, *_ = self.owner()
        owner_b, *_ = self.owner()
        _, _, batch, *_ = self.stock_fixture(owner_b)
        sale = self.sell(owner_b, batch, 3)
        path = f"/transactions/sales/{sale['id']}"
        for suffix in ('', '/invoice'):
            self.request('GET', path + suffix, owner_a, status=404)
        self.request('POST', path + '/return', owner_a, self.return_payload(sale, 1), status=404)
        self.request('POST', path + '/correct', owner_a, {'revision': 0, 'reason': 'Other owner',
            'items': [{'item_id': sale['items'][0]['item_id'], 'quantity': 1, 'unit_price': 12}]}, status=404)
        settings = {'pharmacy_name': 'Owner A Pharmacy', 'city': 'Pune', 'latitude': 18.52, 'longitude': 73.85}
        self.request('PUT', '/pharmacy', owner_a, settings)
        self.assertEqual(self.request('GET', '/pharmacy', owner_a)['pharmacy_name'], 'Owner A Pharmacy')
        self.assertEqual(self.request('GET', '/pharmacy', owner_b)['pharmacy_name'], 'Test Pharmacy')
        self.request('PUT', '/pharmacy', owner_a, {**settings, 'longitude': None}, status=422)
        self.request('PUT', '/pharmacy', owner_a, {**settings, 'pharmacy_id':
                     self.request('GET', '/pharmacy', owner_b)['pharmacy_id']}, status=422)
        self.request('PUT', '/pharmacy', owner_a, {**settings, 'latitude': None, 'longitude': None})
        self.assertIsNone(self.request('GET', '/pharmacy', owner_a)['latitude'])
        pdf = self.client.get(path + '/invoice', headers=owner_b)
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf.headers['content-type'], 'application/pdf')
        self.assertEqual(pdf.headers['cache-control'], 'no-store')
        self.assertTrue(pdf.content.startswith(b'%PDF-'))
        import pdfplumber
        with pdfplumber.open(BytesIO(pdf.content)) as document:
            text = '\n'.join(page.extract_text() or '' for page in document.pages)
        self.assertIn('Test Pharmacy', text)
        self.assertIn('Sales invoice', text)
        self.assertIn('ORS', text)
        self.assertIn('36.00', text)
        self.assertNotIn('Owner A Pharmacy', text)


if __name__ == '__main__':
    unittest.main(verbosity=2)
