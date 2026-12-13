from fastapi import FastAPI, HTTPException, Depends
import psycopg
from fastapi.responses import JSONResponse
from config import CORS_ORIGINS
from api_errors import database_error
from models import (PharmacyCreate, MedicineCreate, SupplierCreate, BatchCreate,
                    PurchaseCreate, SaleCreate)
from fastapi.middleware.cors import CORSMiddleware


from database import get_connection
from auth import router as auth_router, get_current_user
from forecasting_routes import router as forecasting_router
from import_routes import router as import_router
from ocr_routes import router as ocr_router
from transaction_routes import router as transaction_router


# =========================================================
# FASTAPI APPLICATION
# =========================================================

app = FastAPI(
    title="Pharmacy Management System API"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Adds /register and /login routes from auth.py
app.include_router(auth_router)
from management_routes import router as management_router
app.include_router(management_router)
app.include_router(forecasting_router)
app.include_router(import_router)
app.include_router(ocr_router)
app.include_router(transaction_router)


# =========================================================
# PYDANTIC DATA MODELS
# =========================================================


# -----------------------------
# PHARMACY
# -----------------------------

# =========================================================
# HELPER FUNCTIONS
# =========================================================


# Finds the pharmacy belonging to the currently logged-in user
def get_user_pharmacy_id(user_id: int):

    with get_connection() as conn, conn.cursor() as cur:

        cur.execute("""
            SELECT pharmacy_id
            FROM pharmacies
            WHERE user_id = %s;
        """, (
            user_id,
        ))

        result = cur.fetchone()


        if result is None:
            raise HTTPException(
                status_code=404,
                detail="No pharmacy found for this user"
            )

        return result[0]


# =========================================================
# HOME
# =========================================================

@app.get("/")
def home():

    return {
        "message": "Pharmacy API is running"
    }


# =========================================================
# PHARMACY
# =========================================================


# -----------------------------
# CREATE PHARMACY
# -----------------------------

@app.post("/pharmacy")
def create_pharmacy(
    pharmacy: PharmacyCreate,
    current_user=Depends(get_current_user)
):

    with get_connection() as conn, conn.cursor() as cur:

        try:

            user_id = current_user["user_id"]

            # Check whether this user already has a pharmacy
            cur.execute("""
                SELECT pharmacy_id
                FROM pharmacies
                WHERE user_id = %s;
            """, (
                user_id,
            ))

            existing = cur.fetchone()

            if existing:
                raise HTTPException(
                    status_code=400,
                    detail="Pharmacy already exists for this user"
                )

            # Create pharmacy linked to logged-in user
            cur.execute("""
                INSERT INTO pharmacies
                (
                    user_id,
                    pharmacy_name,
                    address,
                    city,
                    state,
                    latitude,
                    longitude
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING pharmacy_id;
            """, (
                user_id,
                pharmacy.pharmacy_name,
                pharmacy.address,
                pharmacy.city,
                pharmacy.state,
                pharmacy.latitude,
                pharmacy.longitude
            ))

            pharmacy_id = cur.fetchone()[0]

            conn.commit()

            return {
                "message": "Pharmacy created successfully",
                "pharmacy_id": pharmacy_id
            }

        except HTTPException:

            conn.rollback()
            raise

        except Exception as e:

            conn.rollback()

            raise database_error(e) from e


# -----------------------------
# GET PHARMACY
# -----------------------------

@app.get("/pharmacy")
def get_pharmacy(
    current_user=Depends(get_current_user)
):

    user_id = current_user["user_id"]

    with get_connection() as conn, conn.cursor() as cur:

        cur.execute("""
            SELECT
                pharmacy_id,
                pharmacy_name,
                address,
                city,
                state,
                latitude,
                longitude
            FROM pharmacies
            WHERE user_id = %s;
        """, (
            user_id,
        ))

        row = cur.fetchone()


        if row is None:

            raise HTTPException(
                status_code=404,
                detail="No pharmacy found"
            )

        return {
            "pharmacy_id": row[0],
            "pharmacy_name": row[1],
            "address": row[2],
            "city": row[3],
            "state": row[4],
            "latitude": float(row[5]) if row[5] is not None else None,
            "longitude": float(row[6]) if row[6] is not None else None
        }


# =========================================================
# MEDICINES
# =========================================================


# -----------------------------
# GET ALL MEDICINES
# -----------------------------

@app.get("/medicines")
def get_medicines(
    current_user=Depends(get_current_user)
):

    pharmacy_id = get_user_pharmacy_id(
        current_user["user_id"]
    )

    with get_connection() as conn, conn.cursor() as cur:

        cur.execute("""
            SELECT
                medicine_id,
                medicine_name,
                generic_name,
                category,
                manufacturer,
                mrp,
                reorder_level
            FROM medicines
            WHERE pharmacy_id = %s
            ORDER BY medicine_id;
        """, (
            pharmacy_id,
        ))

        rows = cur.fetchall()

        result = []

        for row in rows:

            result.append({
                "medicine_id": row[0],
                "medicine_name": row[1],
                "generic_name": row[2],
                "category": row[3],
                "manufacturer": row[4],
                "mrp": float(row[5]) if row[5] is not None else None,
                "reorder_level": row[6]
            })


        return result


# -----------------------------
# ADD MEDICINE
# -----------------------------

@app.post("/medicines")
def add_medicine(
    medicine: MedicineCreate,
    current_user=Depends(get_current_user)
):

    pharmacy_id = get_user_pharmacy_id(
        current_user["user_id"]
    )

    with get_connection() as conn, conn.cursor() as cur:

        cur.execute("""
            INSERT INTO medicines
            (
                pharmacy_id,
                medicine_name,
                generic_name,
                category,
                manufacturer,
                mrp,
                reorder_level
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING medicine_id;
        """, (
            pharmacy_id,
            medicine.medicine_name,
            medicine.generic_name,
            medicine.category,
            medicine.manufacturer,
            medicine.mrp,
            medicine.reorder_level
        ))

        medicine_id = cur.fetchone()[0]

        conn.commit()


        return {
            "message": "Medicine added successfully",
            "medicine_id": medicine_id
        }


# =========================================================
# SUPPLIERS
# =========================================================


# -----------------------------
# GET ALL SUPPLIERS
# -----------------------------

@app.get("/suppliers")
def get_suppliers(
    current_user=Depends(get_current_user)
):

    pharmacy_id = get_user_pharmacy_id(
        current_user["user_id"]
    )

    with get_connection() as conn, conn.cursor() as cur:

        cur.execute("""
            SELECT
                supplier_id,
                supplier_name,
                contact_person,
                phone,
                email,
                address
            FROM suppliers
            WHERE pharmacy_id = %s
            ORDER BY supplier_id;
        """, (
            pharmacy_id,
        ))

        rows = cur.fetchall()

        result = []

        for row in rows:

            result.append({
                "supplier_id": row[0],
                "supplier_name": row[1],
                "contact_person": row[2],
                "phone": row[3],
                "email": row[4],
                "address": row[5]
            })


        return result


# -----------------------------
# ADD SUPPLIER
# -----------------------------

@app.post("/suppliers")
def add_supplier(
    supplier: SupplierCreate,
    current_user=Depends(get_current_user)
):

    pharmacy_id = get_user_pharmacy_id(
        current_user["user_id"]
    )

    with get_connection() as conn, conn.cursor() as cur:

        cur.execute("""
            INSERT INTO suppliers
            (
                pharmacy_id,
                supplier_name,
                contact_person,
                phone,
                email,
                address
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING supplier_id;
        """, (
            pharmacy_id,
            supplier.supplier_name,
            supplier.contact_person,
            supplier.phone,
            supplier.email,
            supplier.address
        ))

        supplier_id = cur.fetchone()[0]

        conn.commit()


        return {
            "message": "Supplier added successfully",
            "supplier_id": supplier_id
        }


# =========================================================
# BATCHES
# =========================================================


# -----------------------------
# GET ALL BATCHES
# -----------------------------

@app.get("/batches")
def get_batches(
    current_user=Depends(get_current_user)
):

    pharmacy_id = get_user_pharmacy_id(
        current_user["user_id"]
    )

    with get_connection() as conn, conn.cursor() as cur:

        cur.execute("""
            SELECT
                b.batch_id,
                m.medicine_name,
                b.batch_number,
                b.manufacture_date,
                b.expiry_date,
                b.selling_price,
                b.medicine_id
            FROM batches b

            JOIN medicines m
            ON b.medicine_id = m.medicine_id

            WHERE b.pharmacy_id = %s

            ORDER BY b.batch_id;
        """, (
            pharmacy_id,
        ))

        rows = cur.fetchall()

        result = []

        for row in rows:

            result.append({
                "batch_id": row[0],
                "medicine_name": row[1],
                "batch_number": row[2],
                "manufacture_date": row[3],
                "expiry_date": row[4],
                "selling_price": float(row[5]) if row[5] is not None else None,
                "medicine_id": row[6]
            })


        return result


# -----------------------------
# ADD BATCH
# -----------------------------

@app.post("/batches")
def add_batch(
    batch: BatchCreate,
    current_user=Depends(get_current_user)
):

    pharmacy_id = get_user_pharmacy_id(
        current_user["user_id"]
    )

    with get_connection() as conn, conn.cursor() as cur:

        try:

            # Ensure medicine belongs to logged-in pharmacy
            cur.execute("""
                SELECT medicine_id
                FROM medicines
                WHERE medicine_id = %s
                AND pharmacy_id = %s;
            """, (
                batch.medicine_id,
                pharmacy_id
            ))

            medicine = cur.fetchone()

            if medicine is None:

                raise HTTPException(
                    status_code=403,
                    detail="Medicine does not belong to your pharmacy"
                )

            cur.execute("""
                INSERT INTO batches
                (
                    pharmacy_id,
                    medicine_id,
                    batch_number,
                    manufacture_date,
                    expiry_date,
                    selling_price
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING batch_id;
            """, (
                pharmacy_id,
                batch.medicine_id,
                batch.batch_number,
                batch.manufacture_date,
                batch.expiry_date,
                batch.selling_price
            ))

            batch_id = cur.fetchone()[0]

            conn.commit()

            return {
                "message": "Batch added successfully",
                "batch_id": batch_id
            }

        except HTTPException:

            conn.rollback()
            raise

        except Exception as e:

            conn.rollback()

            raise database_error(e) from e


# =========================================================
# PURCHASES
# =========================================================


# -----------------------------
# GET ALL PURCHASES
# -----------------------------

@app.get("/purchases")
def get_purchases(
    current_user=Depends(get_current_user)
):

    pharmacy_id = get_user_pharmacy_id(
        current_user["user_id"]
    )

    with get_connection() as conn, conn.cursor() as cur:

        cur.execute("""
            SELECT
                p.purchase_id,
                p.invoice_number,
                p.purchase_date,
                s.supplier_name
            FROM purchases p

            JOIN suppliers s
            ON p.supplier_id = s.supplier_id

            WHERE p.pharmacy_id = %s

            ORDER BY p.purchase_id DESC;
        """, (
            pharmacy_id,
        ))

        rows = cur.fetchall()

        result = []

        for row in rows:

            result.append({
                "purchase_id": row[0],
                "invoice_number": row[1],
                "purchase_date": row[2],
                "supplier_name": row[3]
            })


        return result


# -----------------------------
# ADD PURCHASE
# -----------------------------

@app.post("/purchases")
def add_purchase(
    purchase: PurchaseCreate,
    current_user=Depends(get_current_user)
):

    pharmacy_id = get_user_pharmacy_id(
        current_user["user_id"]
    )

    with get_connection() as conn, conn.cursor() as cur:

        try:

            if purchase.purchase_date is not None:
                # Serialize dated entries with history imports that establish opening balances.
                cur.execute("SELECT pg_advisory_xact_lock(78204010, %s)", (pharmacy_id,))
            # Ensure supplier belongs to this pharmacy
            cur.execute("""
                SELECT CURRENT_DATE
                FROM suppliers
                WHERE supplier_id = %s
                AND pharmacy_id = %s;
            """, (
                purchase.supplier_id,
                pharmacy_id
            ))

            supplier = cur.fetchone()

            if supplier is None:

                raise HTTPException(
                    status_code=403,
                    detail="Supplier does not belong to your pharmacy"
                )

            purchase_date = purchase.purchase_date or supplier[0]
            if purchase_date > supplier[0]:
                raise HTTPException(422, "Purchase date cannot be in the future.")
            # Create main purchase
            cur.execute("""
                INSERT INTO purchases
                (
                    pharmacy_id,
                    supplier_id,
                    invoice_number,
                    purchase_date
                )
                VALUES (%s, %s, %s, %s)
                RETURNING purchase_id;
            """, (
                pharmacy_id,
                purchase.supplier_id,
                purchase.invoice_number,
                purchase_date
            ))

            purchase_id = cur.fetchone()[0]

            # A consistent batch order avoids deadlocks between multi-item transactions.
            for item in sorted(purchase.items, key=lambda item: item.batch_id):

                # Ensure batch belongs to this pharmacy
                cur.execute("""
                    SELECT o.opening_date
                    FROM batches b LEFT JOIN stock_openings o USING (batch_id)
                    WHERE b.batch_id = %s AND b.pharmacy_id = %s;
                """, (
                    item.batch_id,
                    pharmacy_id
                ))

                batch = cur.fetchone()

                if batch is None:

                    raise HTTPException(
                        status_code=403,
                        detail=f"Batch {item.batch_id} does not belong to your pharmacy"
                    )

                if batch[0] and purchase_date < batch[0]:
                    raise HTTPException(422, f"Purchase date precedes the opening balance for batch {item.batch_id}.")
                cur.execute("""
                    INSERT INTO purchase_items
                    (
                        purchase_id,
                        batch_id,
                        quantity,
                        unit_cost
                    )
                    VALUES (%s, %s, %s, %s);
                """, (
                    purchase_id,
                    item.batch_id,
                    item.quantity,
                    item.unit_cost
                ))

            conn.commit()

            return {
                "message": "Purchase added successfully",
                "purchase_id": purchase_id
            }

        except HTTPException:

            conn.rollback()
            raise

        except Exception as e:

            conn.rollback()

            raise database_error(e) from e


# =========================================================
# SALES
# =========================================================


# -----------------------------
# GET ALL SALES
# -----------------------------

@app.get("/sales")
def get_sales(
    current_user=Depends(get_current_user)
):

    pharmacy_id = get_user_pharmacy_id(
        current_user["user_id"]
    )

    with get_connection() as conn, conn.cursor() as cur:

        cur.execute("""
            SELECT
                sale_id,
                sale_date
            FROM sales

            WHERE pharmacy_id = %s

            ORDER BY sale_id DESC;
        """, (
            pharmacy_id,
        ))

        rows = cur.fetchall()

        result = []

        for row in rows:

            result.append({
                "sale_id": row[0],
                "sale_date": row[1]
            })


        return result


# -----------------------------
# ADD SALE
# -----------------------------

@app.post("/sales")
def add_sale(
    sale: SaleCreate,
    current_user=Depends(get_current_user)
):

    pharmacy_id = get_user_pharmacy_id(
        current_user["user_id"]
    )

    with get_connection() as conn, conn.cursor() as cur:

        try:

            # Lock all stock before dating the sale. A sale waiting for a return
            # must be dated after that return, not at transaction start.
            for batch_id in sorted({item.batch_id for item in sale.items}):
                cur.execute('''SELECT batch_id,expiry_date<CURRENT_DATE FROM batches
                    WHERE batch_id=%s AND pharmacy_id=%s FOR UPDATE''', (batch_id, pharmacy_id))
                batch = cur.fetchone()
                if batch is None:
                    raise HTTPException(403, f"Batch {batch_id} does not belong to your pharmacy")
                if batch[1]:
                    raise HTTPException(409, "Expired batches cannot be sold")

            # Create main sale
            cur.execute("""
                INSERT INTO sales
                (
                    pharmacy_id,
                    sale_date
                )
                VALUES (%s, clock_timestamp())
                RETURNING sale_id;
            """, (
                pharmacy_id,
            ))

            sale_id = cur.fetchone()[0]

            # A consistent lock order also covers concurrent multi-item sales.
            for item in sorted(sale.items, key=lambda item: item.batch_id):

                # Ensure batch belongs to logged-in pharmacy
                cur.execute("""
                    SELECT batch_id, expiry_date < CURRENT_DATE
                    FROM batches
                    WHERE batch_id = %s
                    AND pharmacy_id = %s
                    FOR UPDATE;
                """, (
                    item.batch_id,
                    pharmacy_id
                ))

                batch = cur.fetchone()

                if batch is None:

                    raise HTTPException(
                        status_code=403,
                        detail=f"Batch {item.batch_id} does not belong to your pharmacy"
                    )

                if batch[1]:
                    raise HTTPException(409, "Expired batches cannot be sold")

                # PostgreSQL trigger checks stock availability after the row lock.
                cur.execute("""
                    INSERT INTO sale_items
                    (
                        sale_id,
                        batch_id,
                        quantity,
                        unit_price
                    )
                    VALUES (%s, %s, %s, %s);
                """, (
                    sale_id,
                    item.batch_id,
                    item.quantity,
                    item.unit_price
                ))

            conn.commit()

            return {
                "message": "Sale added successfully",
                "sale_id": sale_id
            }

        except HTTPException:

            conn.rollback()
            raise

        except Exception as e:

            conn.rollback()

            raise database_error(e) from e


# =========================================================
# INVENTORY
# =========================================================

@app.get("/inventory")
def get_inventory(
    current_user=Depends(get_current_user)
):

    pharmacy_id = get_user_pharmacy_id(
        current_user["user_id"]
    )

    with get_connection() as conn, conn.cursor() as cur:

        cur.execute("""
            SELECT
                medicine_id, medicine_name, batch_id, batch_number,
                expiry_date, reorder_level, purchased_quantity, sold_quantity,
                current_stock, opening_quantity, return_stock_change
            FROM current_inventory_view
            WHERE pharmacy_id = %s
            ORDER BY medicine_name, batch_id;
        """, (
            pharmacy_id,
        ))

        rows = cur.fetchall()

        result = []

        for row in rows:

            purchased_quantity = row[6]
            sold_quantity = row[7]

            current_stock = row[8]

            result.append({
                "medicine_id": row[0],
                "medicine_name": row[1],
                "batch_id": row[2],
                "batch_number": row[3],
                "expiry_date": row[4],
                "reorder_level": row[5],
                "purchased_quantity": purchased_quantity,
                "sold_quantity": sold_quantity,
                "opening_quantity": row[9],
                "return_stock_change": row[10],
                "current_stock": current_stock
            })


        return result


# =========================================================
# EXPIRY ANALYSIS
# =========================================================

@app.get("/expiry")
def get_expiry_analysis(
    current_user=Depends(get_current_user)
):

    pharmacy_id = get_user_pharmacy_id(
        current_user["user_id"]
    )

    with get_connection() as conn, conn.cursor() as cur:

        cur.execute("""
            SELECT
                m.medicine_name,
                b.batch_number,
                b.expiry_date,

                CASE

                    WHEN b.expiry_date < CURRENT_DATE
                        THEN 'Expired'

                    WHEN b.expiry_date <= CURRENT_DATE + INTERVAL '30 days'
                        THEN 'Expiring within 30 days'

                    WHEN b.expiry_date <= CURRENT_DATE + INTERVAL '60 days'
                        THEN 'Expiring within 60 days'

                    WHEN b.expiry_date <= CURRENT_DATE + INTERVAL '90 days'
                        THEN 'Expiring within 90 days'

                    ELSE 'Safe'

                END AS expiry_status

            FROM batches b

            JOIN medicines m
            ON b.medicine_id = m.medicine_id

            WHERE b.pharmacy_id = %s

            ORDER BY b.expiry_date;
        """, (
            pharmacy_id,
        ))

        rows = cur.fetchall()

        result = []

        for row in rows:

            result.append({
                "medicine_name": row[0],
                "batch_number": row[1],
                "expiry_date": row[2],
                "expiry_status": row[3]
            })


        return result


# =========================================================
# LOW STOCK
# =========================================================

@app.get("/low-stock")
def get_low_stock(current_user=Depends(get_current_user)):
    from psycopg.rows import dict_row
    from management_routes import medicine_stock

    pharmacy_id = get_user_pharmacy_id(current_user["user_id"])
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        return [row for row in medicine_stock(cur, pharmacy_id)
                if row["current_stock"] < row["reorder_level"]]

@app.get("/sales-summary")
def get_sales_summary(
    current_user=Depends(get_current_user)
):

    pharmacy_id = get_user_pharmacy_id(
        current_user["user_id"]
    )

    with get_connection() as conn, conn.cursor() as cur:

        cur.execute("""
            SELECT
                m.medicine_id,
                m.medicine_name,
                SUM(si.quantity) AS total_units_sold,
                SUM(si.quantity * si.unit_price)
                    AS total_sales_amount

            FROM net_sale_items si

            JOIN batches b
            ON si.batch_id = b.batch_id

            JOIN medicines m
            ON b.medicine_id = m.medicine_id

            WHERE m.pharmacy_id = %s

            GROUP BY
                m.medicine_id,
                m.medicine_name

            ORDER BY total_units_sold DESC;
        """, (
            pharmacy_id,
        ))

        rows = cur.fetchall()

        result = []

        for row in rows:

            result.append({
                "medicine_id": row[0],
                "medicine_name": row[1],
                "total_units_sold": row[2],
                "total_sales_amount": float(row[3])
            })


        return result


@app.exception_handler(psycopg.Error)
def handle_database_error(request, exc):
    error = database_error(exc)
    return JSONResponse(status_code=error.status_code, content={"detail": error.detail})
