"""Serve the compiled PharmaSys UI and API together on loopback only."""
import argparse
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def create_app(mode='normal', instance='test'):
    if mode == 'demo':
        from scripts.arnav_demo import load_demo
        load_demo()
    from fastapi import FastAPI
    from starlette.exceptions import HTTPException
    from starlette.staticfiles import StaticFiles
    from main import app as api

    class Frontend(StaticFiles):
        async def get_response(self, path, scope):
            try:
                return await super().get_response(path, scope)
            except HTTPException as error:
                # BrowserRouter routes need index.html; missing assets remain 404.
                if error.status_code != 404 or Path(path).suffix:
                    raise
                return await super().get_response('index.html', scope)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get('/_pharmasys/health')
    def health():
        return {'application': 'PharmaSys-local', 'instance': instance, 'mode': mode}

    app.mount('/api', api)
    app.mount('/', Frontend(directory=ROOT / 'pharmacy-frontend' / 'dist', html=True))
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=('normal', 'demo'), default='normal')
    parser.add_argument('--instance', required=True)
    args = parser.parse_args()
    try:
        app = create_app(args.mode, args.instance)
        # Check connectivity without creating, migrating or seeding any database.
        import psycopg
        from config import DATABASE_URL
        with psycopg.connect(DATABASE_URL, connect_timeout=5) as conn:
            conn.execute('SELECT 1')
        import uvicorn
        uvicorn.run(app, host='127.0.0.1', port=8765, access_log=False)
    except Exception as error:
        print(f'PharmaSys could not start ({type(error).__name__}). '
              'Check PostgreSQL, the selected private environment file, and the frontend build.',
              file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
