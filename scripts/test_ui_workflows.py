from pathlib import Path
import argparse
import os
import subprocess
import sys
import shutil
import threading
import time
from urllib.request import urlopen
ROOT = Path(__file__).resolve().parents[1]
(ROOT/'.local-runtime').mkdir(exist_ok=True)
parser = argparse.ArgumentParser(description='Run browser workflows against a disposable PostgreSQL database.')
parser.add_argument('--node', default=shutil.which('node'))
parser.add_argument('--playwright', default='playwright', help='Installed Playwright package name or absolute directory')
args = parser.parse_args()
if not args.node:
    parser.error('Node.js is required')
sys.path[:0] = [str(ROOT),str(ROOT/'tests')]
from test_api_integration import PharmacyApiTests
PharmacyApiTests.setUpClass()
server = None
try:
    fixture = PharmacyApiTests()
    headers, email, _ = fixture.owner()
    med,supplier,batch,*_ = fixture.stock_fixture(headers,stock=200)
    from database import get_connection
    with get_connection() as conn:
        conn.execute('UPDATE purchases SET purchase_date=CURRENT_DATE-100 WHERE supplier_id=%s',(supplier,))
        pharmacy = conn.execute('SELECT pharmacy_id FROM batches WHERE batch_id=%s',(batch,)).fetchone()[0]
        for days in range(90,0,-1):
            sale = conn.execute('INSERT INTO sales(pharmacy_id,sale_date) VALUES (%s,CURRENT_DATE-%s) RETURNING sale_id',(pharmacy,days)).fetchone()[0]
            conn.execute('INSERT INTO sale_items(sale_id,batch_id,quantity,unit_price) VALUES (%s,%s,1,12)',(sale,batch))
    fixture.request('POST','/sales',headers,{'items':[{'batch_id':batch,'quantity':4,'unit_price':12}]})
    import uvicorn
    from scripts.local_app import create_app
    server=uvicorn.Server(uvicorn.Config(create_app(),host='127.0.0.1',port=8877,log_level='error'))
    thread=threading.Thread(target=server.run,daemon=True)
    thread.start()
    for _ in range(40):
        try:
            with urlopen('http://127.0.0.1:8877/_pharmasys/health',timeout=1): break
        except Exception: time.sleep(.25)
    childenv={**os.environ,'UI_EMAIL':email,'PHARMASYS_PLAYWRIGHT':args.playwright}
    subprocess.run([args.node,str(ROOT/'tests'/'ui_workflows.cjs')],env=childenv,cwd=ROOT,check=True,timeout=150)
finally:
    if server:
        server.should_exit=True
        thread.join(10)
    PharmacyApiTests.cleanup_database()
