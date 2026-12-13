"""Real PostgreSQL API tests in a temporary database, never in pharmacy_db.

Run: python tests/test_api_integration.py
The configured PostgreSQL role needs CREATE DATABASE permission.
"""
import os
from pathlib import Path
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

import jwt
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class PharmacyApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        load_dotenv(ROOT / '.env')
        cls.original_url = os.environ['DATABASE_URL']
        cls.dbname = 'pharmacy_api_test_' + uuid4().hex[:12]
        cls.admin_url = make_conninfo(cls.original_url, dbname='postgres')
        with psycopg.connect(cls.admin_url, autocommit=True) as conn:
            conn.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(cls.dbname)))
        cls.addClassCleanup(cls.cleanup_database)
        os.environ['DATABASE_URL'] = make_conninfo(cls.original_url, dbname=cls.dbname)
        # Import only after selecting the isolated database.
        from scripts.setup_database import setup
        setup()
        from fastapi.testclient import TestClient
        from main import app
        cls.client = TestClient(app)

    @classmethod
    def cleanup_database(cls):
        os.environ['DATABASE_URL'] = cls.original_url
        # The exact generated name is the only database this test can delete.
        assert cls.dbname.startswith('pharmacy_api_test_')
        with psycopg.connect(cls.admin_url, autocommit=True) as conn:
            conn.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(cls.dbname)))

    def request(self, method, path, headers=None, data=None, status=200):
        response = self.client.request(method, path, headers=headers, json=data)
        self.assertEqual(response.status_code, status, f'{method} {path}: {response.text}')
        return response.json()

    def owner(self, pharmacy=True):
        email = f'{uuid4().hex}@example.test'
        user_id = self.request('POST', '/register', data={
            'full_name': 'Test Owner', 'email': email, 'password': 'TestPassword123!'
        }, status=201)['user_id']
        login = self.request('POST', '/login', data={'email': email, 'password': 'TestPassword123!'})
        headers = {'Authorization': 'Bearer ' + login['access_token']}
        self.request('GET', '/pharmacy', headers, status=404)
        if pharmacy:
            self.request('POST', '/pharmacy', headers, {'pharmacy_name': 'Test Pharmacy'})
        return headers, email, user_id

    def stock_fixture(self, headers, stock=20):
        medicine = {'medicine_name': 'ORS', 'category': 'ORS', 'mrp': 15, 'reorder_level': 10}
        medicine_id = self.request('POST', '/medicines', headers, medicine)['medicine_id']
        supplier = {'supplier_name': 'Test Supplier'}
        supplier_id = self.request('POST', '/suppliers', headers, supplier)['supplier_id']
        batch = {'medicine_id': medicine_id, 'batch_number': 'TEST-' + uuid4().hex[:8],
                 'expiry_date': (date.today() + timedelta(days=20)).isoformat(), 'selling_price': 12}
        batch_id = self.request('POST', '/batches', headers, batch)['batch_id']
        if stock:
            self.request('POST', '/purchases', headers, {'supplier_id': supplier_id,
                'invoice_number': 'INV-' + uuid4().hex[:8],
                'items': [{'batch_id': batch_id, 'quantity': stock, 'unit_cost': 8}]})
        return medicine_id, supplier_id, batch_id, medicine, supplier, batch

    def test_core_lifecycle_and_integrity(self):
        headers, email, _ = self.owner()
        self.request('POST', '/pharmacy', headers, {'pharmacy_name': 'Second'}, status=400)
        med, supplier, batch, medicine, supplier_data, batch_data = self.stock_fixture(headers)
        self.assertEqual(self.request('GET', '/inventory', headers)[0]['current_stock'], 20)
        sale = {'items': [{'batch_id': batch, 'quantity': 5, 'unit_price': 12}]}
        self.request('POST', '/sales', headers, sale)
        self.assertEqual(self.request('GET', '/inventory', headers)[0]['current_stock'], 15)
        sale['items'][0]['quantity'] = 16
        self.request('POST', '/sales', headers, sale, status=409)
        self.assertEqual(len(self.request('GET', '/sales', headers)), 1)
        # A later invalid line rolls back the valid earlier line and header too.
        self.request('POST', '/sales', headers, {'items': [
            {'batch_id': batch, 'quantity': 1, 'unit_price': 12},
            {'batch_id': batch, 'quantity': 30, 'unit_price': 12}]}, status=409)
        self.assertEqual(self.request('GET', '/inventory', headers)[0]['current_stock'], 15)
        summary = self.request('GET', '/dashboard', headers)
        self.assertEqual(summary['total_current_stock'], 15)
        self.assertEqual(summary['total_inventory_value'], 180)
        self.assertEqual(summary['total_sales_value'], 60)
        self.assertEqual(summary['top_selling_medicine']['medicine_name'], 'ORS')
        self.assertEqual(summary['expiring_soon_count'], 1)
        self.request('PUT', f'/medicines/{med}', headers, {**medicine, 'medicine_name': 'ORS Updated'})
        self.request('PUT', f'/suppliers/{supplier}', headers, {**supplier_data, 'phone': '1234567890'})
        self.request('PUT', f'/batches/{batch}', headers, {**batch_data, 'selling_price': 13})
        for entity, ident in [('medicines', med), ('suppliers', supplier), ('batches', batch)]:
            self.request('DELETE', f'/{entity}/{ident}', headers, status=409)
        med2, supplier2, batch2, _, _, _ = self.stock_fixture(headers, stock=0)
        self.request('DELETE', f'/batches/{batch2}', headers)
        self.assertIn(med2, [row['medicine_id'] for row in self.request('GET', '/low-stock', headers)])
        self.request('DELETE', f'/medicines/{med2}', headers)
        self.request('DELETE', f'/suppliers/{supplier2}', headers)
        # Expired inventory remains visible but cannot be sold or counted as usable.
        self.request('PUT', f'/batches/{batch}', headers,
                     {**batch_data, 'expiry_date': (date.today() - timedelta(days=1)).isoformat()})
        sale['items'][0]['quantity'] = 1
        self.request('POST', '/sales', headers, sale, status=409)
        self.assertEqual(self.request('GET', '/low-stock', headers)[0]['current_stock'], 0)
        self.assertEqual(self.request('GET', '/dashboard', headers)['total_inventory_value'], 0)
        forecasts = self.request('GET', '/forecast', headers)
        self.assertEqual(forecasts['medicines'][0]['usable_stock'], 0)
        self.assertEqual(forecasts['medicines'][0]['recommended_reorder_quantity'], 10)
        self.request('POST', '/forecast/explain', headers)
        self.request('GET', '/forecast?use_weather=true', headers)  # Missing location is graceful.
        login = self.request('POST', '/login', data={'email': email, 'password': 'TestPassword123!'})
        self.request('GET', '/pharmacy', {'Authorization': 'Bearer ' + login['access_token']})

    def test_reviewed_purchase_date_and_scan_validation(self):
        headers, _, _ = self.owner()
        _, supplier, batch, *_ = self.stock_fixture(headers, stock=0)
        scan = {'file': ('invoice.png', b'not an image', 'image/png')}
        self.assertEqual(self.client.post('/ocr/purchase-preview', files=scan).status_code, 401)
        self.assertEqual(self.client.post('/ocr/purchase-preview', headers=headers, files=scan).status_code, 415)
        self.assertEqual(self.request('GET', '/purchases', headers), [])
        from database import get_connection
        with get_connection() as conn:
            today = conn.execute('SELECT CURRENT_DATE').fetchone()[0]
        draft = {'supplier_id': supplier, 'invoice_number': 'REVIEW-001',
                 'items': [{'batch_id': batch, 'quantity': 3, 'unit_cost': 12}]}
        self.request('POST', '/purchases', headers,
                     {**draft, 'purchase_date': (today + timedelta(days=1)).isoformat()}, status=422)
        yesterday = (today - timedelta(days=1)).isoformat()
        self.request('POST', '/purchases', headers, {**draft, 'purchase_date': yesterday})
        self.assertEqual(self.request('GET', '/purchases', headers)[0]['purchase_date'], yesterday)
        self.assertEqual(self.request('GET', '/inventory', headers)[0]['current_stock'], 3)

    def test_two_owner_isolation(self):
        owner_a, _, _ = self.owner()
        owner_b, _, _ = self.owner()
        med, supplier, batch, medicine, supplier_data, batch_data = self.stock_fixture(owner_b)
        for path in ['/medicines', '/suppliers', '/batches', '/purchases', '/sales', '/inventory',
                     '/low-stock', '/expiry', '/sales-summary']:
            self.assertEqual(self.request('GET', path, owner_a), [])
        pharmacy_b = self.request('GET', '/pharmacy', owner_b)['pharmacy_id']
        self.assertEqual(self.request('GET', f'/medicines?pharmacy_id={pharmacy_b}', owner_a), [])
        for entity, ident, data in [('medicines', med, medicine), ('suppliers', supplier, supplier_data),
                                    ('batches', batch, batch_data)]:
            self.request('PUT', f'/{entity}/{ident}', owner_a, data, status=404)
            self.request('DELETE', f'/{entity}/{ident}', owner_a, status=404)
        self.request('POST', '/batches', owner_a, batch_data, status=403)
        self.request('POST', '/purchases', owner_a, {'supplier_id': supplier, 'invoice_number': 'NO',
            'items': [{'batch_id': batch, 'quantity': 1, 'unit_cost': 2}]}, status=403)
        self.request('POST', '/sales', owner_a, {'items': [{'batch_id': batch, 'quantity': 1,
                                                         'unit_price': 2}]}, status=403)
        for path, data in [('/medicines', medicine), ('/suppliers', supplier_data), ('/batches', batch_data)]:
            self.request('POST', path, owner_a, {**data, 'pharmacy_id': pharmacy_b}, status=422)
        self.assertEqual(self.request('GET', '/forecast', owner_a)['medicines'], [])
        self.assertEqual(self.request('POST', '/forecast/explain', owner_a)['medicines'], [])
        self.assertEqual(self.request('GET', '/dashboard', owner_a)['total_current_stock'], 0)
        self.assertEqual(self.request('GET', '/inventory', owner_b)[0]['current_stock'], 20)

    def test_auth_validation_and_cors(self):
        from auth import SECRET_KEY
        headers, email, user_id = self.owner(pharmacy=False)
        self.request('GET', '/dashboard', headers, status=404)
        self.request('GET', '/pharmacy', status=401)
        self.request('GET', '/pharmacy', {'Authorization': 'Bearer garbage'}, status=401)
        token = jwt.encode({'user_id': user_id, 'email': email,
            'exp': datetime.now(timezone.utc) - timedelta(minutes=1)}, SECRET_KEY, algorithm='HS256')
        self.request('GET', '/pharmacy', {'Authorization': 'Bearer ' + token}, status=401)
        no_exp = jwt.encode({'user_id': user_id, 'email': email}, SECRET_KEY, algorithm='HS256')
        self.request('GET', '/pharmacy', {'Authorization': 'Bearer ' + no_exp}, status=401)
        self.request('POST', '/login', data={'email': email, 'password': 'wrong'}, status=401)
        self.request('POST', '/register', data={'full_name': 'Duplicate', 'email': email.upper(),
                                               'password': 'TestPassword123!'}, status=409)
        self.request('POST', '/pharmacy', headers, {'pharmacy_name': ' ', 'latitude': 91}, status=422)
        self.request('POST', '/pharmacy', headers, {'pharmacy_name': 'Valid', 'latitude': 20}, status=422)
        self.request('POST', '/pharmacy', headers, {'pharmacy_name': 'Valid'})
        for path, payload in [('/medicines', {'medicine_name': 'Bad', 'mrp': -1}),
                              ('/sales', {'items': []}),
                              ('/sales', {'items': [{'batch_id': 1, 'quantity': -1, 'unit_price': 2}]})]:
            self.request('POST', path, headers, payload, status=422)
        for origin in ['http://localhost:5173', 'http://127.0.0.1:5173']:
            response = self.client.options('/pharmacy', headers={'Origin': origin,
                'Access-Control-Request-Method': 'GET', 'Access-Control-Request-Headers': 'authorization'})
            self.assertEqual(response.headers['access-control-allow-origin'], origin)

    def test_concurrent_sales_cannot_oversell(self):
        headers, _, _ = self.owner()
        _, _, batch, *_ = self.stock_fixture(headers, stock=10)
        def sell(_):
            return self.client.post('/sales', headers=headers,
                json={'items': [{'batch_id': batch, 'quantity': 7, 'unit_price': 12}]}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = sorted(pool.map(sell, range(2)))
        self.assertEqual(results, [200, 409])
        self.assertEqual(self.request('GET', '/inventory', headers)[0]['current_stock'], 3)


if __name__ == '__main__':
    unittest.main(verbosity=2)
