import psycopg
from fastapi import HTTPException
from config import DATABASE_URL


def get_connection():

    try:
        return psycopg.connect(DATABASE_URL, connect_timeout=5)
    except psycopg.OperationalError as exc:
        raise HTTPException(503, 'Database unavailable. Check PostgreSQL and DATABASE_URL.') from exc


def get_user_pharmacy_id(user_id: int):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('SELECT pharmacy_id FROM pharmacies WHERE user_id = %s', (user_id,))
        row = cur.fetchone()
    if row is None:
        raise HTTPException(404, 'No pharmacy found for this user')
    return row[0]
