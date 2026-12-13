"""Edit/delete operations and a SQL-backed dashboard for the authenticated owner."""
from fastapi import APIRouter, Depends, HTTPException
from psycopg.rows import dict_row

from auth import get_current_user
from database import get_connection, get_user_pharmacy_id
from models import MedicineCreate, SupplierCreate, BatchCreate, PharmacyCreate

router = APIRouter()


@router.put('/pharmacy')
def edit_pharmacy(pharmacy: PharmacyCreate, user=Depends(get_current_user)):
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('''UPDATE pharmacies SET pharmacy_name=%s,address=%s,city=%s,state=%s,
            latitude=%s,longitude=%s WHERE user_id=%s RETURNING pharmacy_id''',
            (pharmacy.pharmacy_name, pharmacy.address, pharmacy.city, pharmacy.state,
             pharmacy.latitude, pharmacy.longitude, user['user_id']))
        if cur.fetchone() is None:
            raise HTTPException(404, 'No pharmacy found for this user')
    return {'message': 'Pharmacy settings saved'}


@router.put('/medicines/{medicine_id}')
def edit_medicine(medicine_id: int, medicine: MedicineCreate, user=Depends(get_current_user)):
    pharmacy_id = get_user_pharmacy_id(user['user_id'])
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('''UPDATE medicines SET medicine_name=%s, generic_name=%s, category=%s,
                       manufacturer=%s, mrp=%s, reorder_level=%s
                       WHERE medicine_id=%s AND pharmacy_id=%s RETURNING medicine_id''',
                    (medicine.medicine_name, medicine.generic_name, medicine.category,
                     medicine.manufacturer, medicine.mrp, medicine.reorder_level,
                     medicine_id, pharmacy_id))
        if cur.fetchone() is None:
            raise HTTPException(404, 'Medicine not found')
    return {'message': 'Medicine updated successfully'}


@router.delete('/medicines/{medicine_id}')
def delete_medicine(medicine_id: int, user=Depends(get_current_user)):
    pharmacy_id = get_user_pharmacy_id(user['user_id'])
    with get_connection() as conn, conn.cursor() as cur:
        # RESTRICT foreign keys preserve existing batches and transaction history.
        cur.execute('DELETE FROM medicines WHERE medicine_id=%s AND pharmacy_id=%s RETURNING medicine_id',
                    (medicine_id, pharmacy_id))
        if cur.fetchone() is None:
            raise HTTPException(404, 'Medicine not found')
    return {'message': 'Medicine deleted successfully'}


@router.put('/suppliers/{supplier_id}')
def edit_supplier(supplier_id: int, supplier: SupplierCreate, user=Depends(get_current_user)):
    pharmacy_id = get_user_pharmacy_id(user['user_id'])
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('''UPDATE suppliers SET supplier_name=%s, contact_person=%s, phone=%s,
                       email=%s, address=%s WHERE supplier_id=%s AND pharmacy_id=%s
                       RETURNING supplier_id''',
                    (supplier.supplier_name, supplier.contact_person, supplier.phone,
                     supplier.email, supplier.address, supplier_id, pharmacy_id))
        if cur.fetchone() is None:
            raise HTTPException(404, 'Supplier not found')
    return {'message': 'Supplier updated successfully'}


@router.delete('/suppliers/{supplier_id}')
def delete_supplier(supplier_id: int, user=Depends(get_current_user)):
    pharmacy_id = get_user_pharmacy_id(user['user_id'])
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('DELETE FROM suppliers WHERE supplier_id=%s AND pharmacy_id=%s RETURNING supplier_id',
                    (supplier_id, pharmacy_id))
        if cur.fetchone() is None:
            raise HTTPException(404, 'Supplier not found')
    return {'message': 'Supplier deleted successfully'}


@router.put('/batches/{batch_id}')
def edit_batch(batch_id: int, batch: BatchCreate, user=Depends(get_current_user)):
    pharmacy_id = get_user_pharmacy_id(user['user_id'])
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('SELECT medicine_id FROM batches WHERE batch_id=%s AND pharmacy_id=%s FOR UPDATE',
                    (batch_id, pharmacy_id))
        existing = cur.fetchone()
        if existing is None:
            raise HTTPException(404, 'Batch not found')
        cur.execute('SELECT medicine_id FROM medicines WHERE medicine_id=%s AND pharmacy_id=%s',
                    (batch.medicine_id, pharmacy_id))
        if cur.fetchone() is None:
            raise HTTPException(404, 'Medicine not found')
        if existing[0] != batch.medicine_id:
            cur.execute('''SELECT EXISTS(SELECT 1 FROM purchase_items WHERE batch_id=%s)
                           OR EXISTS(SELECT 1 FROM sale_items WHERE batch_id=%s)
                           OR EXISTS(SELECT 1 FROM stock_openings WHERE batch_id=%s)''', (batch_id, batch_id, batch_id))
            if cur.fetchone()[0]:
                raise HTTPException(409, 'A batch with transaction history cannot change medicine')
        cur.execute('''UPDATE batches SET medicine_id=%s, batch_number=%s, manufacture_date=%s,
                       expiry_date=%s, selling_price=%s WHERE batch_id=%s AND pharmacy_id=%s''',
                    (batch.medicine_id, batch.batch_number, batch.manufacture_date,
                     batch.expiry_date, batch.selling_price, batch_id, pharmacy_id))
    return {'message': 'Batch updated successfully'}


@router.delete('/batches/{batch_id}')
def delete_batch(batch_id: int, user=Depends(get_current_user)):
    pharmacy_id = get_user_pharmacy_id(user['user_id'])
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute('DELETE FROM batches WHERE batch_id=%s AND pharmacy_id=%s RETURNING batch_id',
                    (batch_id, pharmacy_id))
        if cur.fetchone() is None:
            raise HTTPException(404, 'Batch not found')
    return {'message': 'Batch deleted successfully'}


def medicine_stock(cur, pharmacy_id):
    """Reorder is per medicine, including medicines with no batches and zero stock."""
    cur.execute('''SELECT m.medicine_id, m.medicine_name, m.reorder_level,
                   COALESCE(SUM(i.current_stock) FILTER (WHERE b.expiry_date >= CURRENT_DATE), 0)
                   AS current_stock
                   FROM medicines m LEFT JOIN batches b ON b.medicine_id=m.medicine_id
                   AND b.pharmacy_id=m.pharmacy_id
                   LEFT JOIN current_inventory_view i ON i.batch_id=b.batch_id
                   WHERE m.pharmacy_id=%s
                   GROUP BY m.medicine_id ORDER BY m.medicine_name''', (pharmacy_id,))
    return cur.fetchall()


@router.get('/dashboard')
def dashboard(user=Depends(get_current_user)):
    pharmacy_id = get_user_pharmacy_id(user['user_id'])
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        # One consistent snapshot prevents cards from disagreeing during a concurrent sale.
        cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        cur.execute('SELECT pharmacy_id, pharmacy_name FROM pharmacies WHERE pharmacy_id=%s', (pharmacy_id,))
        pharmacy = cur.fetchone()
        stocks = medicine_stock(cur, pharmacy_id)
        cur.execute('''SELECT COUNT(*) AS total_batches, COALESCE(SUM(i.current_stock),0) AS total_current_stock,
                       COUNT(*) FILTER (WHERE b.expiry_date BETWEEN CURRENT_DATE AND CURRENT_DATE + 30
                                          AND i.current_stock > 0) AS expiring_soon_count,
                       COALESCE(SUM(i.current_stock * b.selling_price)
                           FILTER (WHERE b.expiry_date >= CURRENT_DATE),0) AS total_inventory_value
                       FROM batches b JOIN current_inventory_view i ON i.batch_id=b.batch_id
                       WHERE b.pharmacy_id=%s''', (pharmacy_id,))
        totals = cur.fetchone()
        cur.execute('''SELECT COALESCE(SUM(si.quantity * si.unit_price),0) AS total_sales_value
                       FROM sales s JOIN net_sale_items si ON si.sale_id=s.sale_id
                       WHERE s.pharmacy_id=%s''', (pharmacy_id,))
        totals.update(cur.fetchone())
        cur.execute('''SELECT m.medicine_id, m.medicine_name, SUM(si.quantity) AS total_units_sold
                       FROM sales s JOIN net_sale_items si ON si.sale_id=s.sale_id
                       JOIN batches b ON b.batch_id=si.batch_id JOIN medicines m ON m.medicine_id=b.medicine_id
                       WHERE s.pharmacy_id=%s AND b.pharmacy_id=%s AND m.pharmacy_id=%s
                       GROUP BY m.medicine_id ORDER BY total_units_sold DESC, m.medicine_id LIMIT 1''',
                    (pharmacy_id, pharmacy_id, pharmacy_id))
        top = cur.fetchone()
        cur.execute('''SELECT s.sale_id,s.sale_date, SUM(si.quantity) AS total_quantity,
                       SUM(si.quantity * si.unit_price) AS total_amount
                       FROM sales s JOIN net_sale_items si ON si.sale_id=s.sale_id WHERE s.pharmacy_id=%s
                       GROUP BY s.sale_id ORDER BY s.sale_date DESC,s.sale_id DESC LIMIT 5''', (pharmacy_id,))
        recent_sales = cur.fetchall()
    return {'pharmacy': pharmacy, 'total_medicines': len(stocks), **totals,
            'low_stock_count': sum(row['current_stock'] < row['reorder_level'] for row in stocks),
            'top_selling_medicine': top, 'recent_sales': recent_sales}
