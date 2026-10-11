"""Provision, verify, or run the persistent Arpit's Healthcare course demo."""
import argparse
import json
import os
from pathlib import Path
import secrets
import sys

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
ENV_PATH = ROOT / '.env.arpit-demo'
DB_NAME = 'arpit_healthcare_demo'
DB_MARKER = 'DBMS_CP: persistent synthetic Arpit Healthcare course demo v1'


def load_demo():
    if not ENV_PATH.exists():
        raise RuntimeError('Run scripts/arpit_demo.py setup first.')
    values = dict(dotenv_values(ENV_PATH))
    required = ('DATABASE_URL', 'JWT_SECRET', 'DEMO_EMAIL', 'DEMO_PASSWORD')
    if any(not values.get(key) for key in required):
        raise RuntimeError('The private .env.arpit-demo configuration is incomplete.')
    if conninfo_to_dict(values['DATABASE_URL']).get('dbname') != DB_NAME:
        raise RuntimeError('Demo configuration must target arpit_healthcare_demo.')
    for key, value in values.items():
        if value is not None:
            os.environ[key] = value
    return values


def provision():
    existing = dict(dotenv_values(ENV_PATH)) if ENV_PATH.exists() else None
    base = existing or dict(dotenv_values(ROOT / '.env'))
    source = base.get('DATABASE_URL') or os.environ.get('DATABASE_URL')
    if not source:
        raise RuntimeError('Configure PostgreSQL DATABASE_URL in the root .env first.')
    demo_url = make_conninfo(source, dbname=DB_NAME)
    with psycopg.connect(make_conninfo(source, dbname='postgres'), autocommit=True,
                         connect_timeout=5) as conn:
        # Session lock serializes database creation, which must run outside a transaction.
        conn.execute('SELECT pg_advisory_lock(78204030)')
        row = conn.execute("SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname=%s",
                           (DB_NAME,)).fetchone()
        if row and (row[0] != DB_MARKER or not existing):
            raise RuntimeError('An existing database is not paired with this demo configuration. Nothing was overwritten.')
        if not row:
            conn.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(DB_NAME)))
            conn.execute(sql.SQL('COMMENT ON DATABASE {} IS {}').format(sql.Identifier(DB_NAME), sql.Literal(DB_MARKER)))
            print(f'Created persistent database: {DB_NAME}')
        else:
            print(f'Reusing managed demo database: {DB_NAME}')
        if not existing:
            values = {
                'DATABASE_URL': demo_url,
                'JWT_SECRET': secrets.token_urlsafe(48),
                'CORS_ORIGINS': 'http://localhost:5173,http://127.0.0.1:5173',
                'DEMO_EMAIL': 'arpit@healthcare.example',
                'DEMO_PASSWORD': 'ArpitDemo-' + secrets.token_urlsafe(9),
                # The instructor demo works without a paid AI account.
                'OPENAI_API_KEY': '', 'OPENAI_MODEL': '',
            }
            with ENV_PATH.open('x', encoding='utf-8') as file:
                file.write('# Private persistent course-demo configuration. Do not commit.\n')
                for key, value in values.items():
                    file.write(f'{key}={json.dumps(value)}\n')
    values = load_demo()
    from scripts.setup_database import setup
    from scripts.seed_arpit_demo import seed_arpit_demo
    setup()
    seed_arpit_demo(values['DEMO_EMAIL'], values['DEMO_PASSWORD'])
    verify(values)
    print('Ready. Run: .\\.venv\\Scripts\\python.exe scripts\\arpit_demo.py serve')
    print('Login details: .\\.venv\\Scripts\\python.exe scripts\\arpit_demo.py login')


def verify(values):
    from fastapi.testclient import TestClient
    from main import app
    from database import get_connection
    from scripts.setup_database import verify_existing_data
    with get_connection() as conn:
        verify_existing_data(conn)
        name = conn.execute('SELECT current_database()').fetchone()[0]
        if name != DB_NAME:
            raise RuntimeError('Refusing to verify an unexpected database.')
        negative_history = conn.execute('''WITH movements AS (
            SELECT batch_id, opening_date::timestamp AS occurred_at,
                   -1 AS kind, opening_id AS event_id, quantity AS delta FROM stock_openings
            UNION ALL
            SELECT i.batch_id, p.purchase_date::timestamp AS occurred_at,
                   0 AS kind, i.purchase_item_id AS event_id, i.quantity AS delta
            FROM purchase_items i JOIN purchases p USING (purchase_id)
            UNION ALL
            SELECT i.batch_id, s.sale_date, 1, i.sale_item_id, -i.quantity
            FROM sale_items i JOIN sales s USING (sale_id)
        ), balances AS (
            SELECT SUM(delta) OVER (PARTITION BY batch_id ORDER BY occurred_at, kind, event_id
                                   ROWS UNBOUNDED PRECEDING) AS balance FROM movements
        ) SELECT count(*) FROM balances WHERE balance < 0''').fetchone()[0]
        if negative_history:
            raise RuntimeError('A historical sale precedes sufficient stock receipts.')
    with TestClient(app) as client:
        login = client.post('/login', json={'email': values['DEMO_EMAIL'], 'password': values['DEMO_PASSWORD']})
        if login.status_code != 200:
            raise RuntimeError('Demo login verification failed; credentials were not changed.')
        headers = {'Authorization': 'Bearer ' + login.json()['access_token']}
        results = {}
        for path in ('/pharmacy', '/dashboard', '/medicines', '/batches', '/suppliers', '/purchases',
                     '/sales', '/inventory', '/low-stock', '/expiry', '/forecast', '/imports'):
            response = client.get(path, headers=headers)
            if response.status_code != 200:
                raise RuntimeError(f'Demo endpoint failed: {path} ({response.status_code})')
            results[path] = response.json()
        if results['/pharmacy']['pharmacy_name'] != "Arpit's Healthcare":
            raise RuntimeError('Unexpected demo pharmacy name.')
        inventory = results['/inventory']
        if any(item['current_stock'] < 0 for item in inventory):
            raise RuntimeError('Demo inventory contains negative stock.')
        for item in results['/forecast']['medicines']:
            expected = max(0, max(item['weather_adjusted_demand'], item['reorder_level']) - item['usable_stock'])
            if item['recommended_reorder_quantity'] != expected or not 0 <= item['usable_stock'] <= item['current_stock']:
                raise RuntimeError('Forecast stock/reorder consistency check failed.')
        counts = {path[1:]: len(results[path]) for path in ('/medicines', '/batches', '/suppliers', '/purchases', '/sales')}
        counts['low_stock_medicines'] = len(results['/low-stock'])
        counts['expired_batches'] = sum(item['expiry_status'] == 'Expired' for item in results['/expiry'])
        counts['forecast_methods'] = sorted({item['method'] for item in results['/forecast']['medicines']})
        print(json.dumps({'database': name, 'pharmacy': "Arpit's Healthcare", **counts}, indent=2))
        print('Integrity, login, all demo screens, and forecast verified. No verification transactions were added.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('setup', 'serve', 'verify', 'login'))
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    try:
        if args.action == 'setup':
            provision()
            return
        values = load_demo()
        if args.action == 'verify':
            verify(values)
        elif args.action == 'login':
            print("Pharmacy: Arpit's Healthcare")
            print('Email:', values['DEMO_EMAIL'])
            print('Password:', values['DEMO_PASSWORD'])
        else:
            import uvicorn
            print(f"Arpit's Healthcare | persistent database: {DB_NAME}", flush=True)
            uvicorn.run('main:app', host='127.0.0.1', port=args.port)
    except RuntimeError as exc:
        parser.exit(1, f'{exc}\n')
    except Exception as exc:
        # Never log a connection string, PostgreSQL password, or credential-bearing traceback.
        parser.exit(1, f'Demo operation failed ({type(exc).__name__}). Check PostgreSQL and the private configuration. Existing records were preserved.\n')


if __name__ == '__main__':
    main()
