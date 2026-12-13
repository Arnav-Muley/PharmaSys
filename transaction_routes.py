"""Owner-scoped transaction details, audited corrections, returns and invoices."""
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import Field, StringConstraints

from auth import get_current_user
from database import get_connection, get_user_pharmacy_id
from models import InputModel, Money, PositiveId

router = APIRouter(tags=['Transactions'])
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]


class CorrectionItem(InputModel):
    item_id: PositiveId
    quantity: int = Field(ge=0, le=1000000)
    unit_price: Money


class Correction(InputModel):
    revision: int = Field(ge=0)
    reason: Reason
    items: list[CorrectionItem] = Field(min_length=1, max_length=10000)
    invoice_number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)] | None = None


class ReturnItem(InputModel):
    item_id: PositiveId
    quantity: int = Field(gt=0, le=1000000)
    restock: bool = False


class Return(InputModel):
    revision: int = Field(ge=0)
    reason: Reason
    items: list[ReturnItem] = Field(min_length=1, max_length=100)


def identifiers(kind):
    # Identifiers only come from this whitelist, never request strings.
    if kind == 'sales':
        return 'sales', 'sale', 'unit_price'
    if kind == 'purchases':
        return 'purchases', 'purchase', 'unit_cost'
    raise HTTPException(404, 'Transaction type not found')


def detail(cur, kind, ident, owner, lock=False, include_audit=True):
    table, stem, price = identifiers(kind)
    cur.execute(f'SELECT * FROM {table} WHERE {stem}_id=%s AND pharmacy_id=%s' + (' FOR UPDATE' if lock else ''), (ident, owner))
    header = cur.fetchone()
    if not header:
        raise HTTPException(404, 'Transaction not found')
    cur.execute('SELECT pharmacy_name,address,city,state FROM pharmacies WHERE pharmacy_id=%s', (owner,))
    pharmacy = cur.fetchone()
    if kind == 'purchases':
        cur.execute('SELECT supplier_name FROM suppliers WHERE supplier_id=%s AND pharmacy_id=%s', (header['supplier_id'], owner))
        header.update(cur.fetchone())
    cur.execute(f'''SELECT i.{stem}_item_id AS item_id,i.batch_id,i.quantity,i.{price} AS unit_price,
        m.medicine_name,b.batch_number,b.expiry_date,
        COALESCE((SELECT SUM(r.quantity) FROM transaction_returns r WHERE r.{stem}_item_id=i.{stem}_item_id),0)::int AS returned_quantity
        FROM {stem}_items i JOIN batches b USING(batch_id) JOIN medicines m USING(medicine_id)
        WHERE i.{stem}_id=%s ORDER BY i.{stem}_item_id''', (ident,))
    items = cur.fetchall()
    gross = sum((i['quantity'] * i['unit_price'] for i in items), Decimal(0))
    returned = sum((i['returned_quantity'] * i['unit_price'] for i in items), Decimal(0))
    result = {'kind': kind, 'id': ident, 'header': header, 'pharmacy': pharmacy, 'items': items,
              'gross_total': gross, 'returned_total': returned, 'net_total': gross-returned,
              'has_returns': any(i['returned_quantity'] for i in items)}
    if include_audit:
        cur.execute(f'''SELECT audit_id,action,reason,created_at,before_snapshot,after_snapshot
            FROM transaction_audit WHERE {stem}_id=%s AND pharmacy_id=%s ORDER BY audit_id''', (ident, owner))
        result['audit'] = cur.fetchall()
        cur.execute(f'''SELECT r.return_id,r.{stem}_item_id AS item_id,r.quantity,r.restock,r.created_at
            FROM transaction_returns r JOIN transaction_audit a USING(audit_id)
            WHERE a.{stem}_id=%s AND a.pharmacy_id=%s ORDER BY r.return_id''', (ident, owner))
        result['returns'] = cur.fetchall()
    return result


def check_revision(before, request):
    if before['header']['revision'] != request.revision:
        raise HTTPException(409, 'This transaction changed. Close and reopen its details before trying again.')
    ids = [i.item_id for i in request.items]
    if len(ids) != len(set(ids)):
        raise HTTPException(422, 'Each line item must appear only once')


def check_chronology(cur, batches):
    cur.execute('''SELECT batch_id,moment FROM (
        SELECT batch_id,moment,SUM(delta) OVER (PARTITION BY batch_id ORDER BY moment,ordering
            RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS balance
        FROM stock_movements WHERE batch_id=ANY(%s)) ledger WHERE balance<0 LIMIT 1''', (batches,))
    if cur.fetchone():
        raise HTTPException(409, 'This correction would make historical stock negative. Review the earlier purchases and sales.')


def write_audit(cur, stem, ident, owner, user, action, reason, before, after):
    cur.execute(f'''INSERT INTO transaction_audit(pharmacy_id,user_id,{stem}_id,action,reason,before_snapshot,after_snapshot)
        VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING audit_id''',
        (owner, user, ident, action, reason, Jsonb(jsonable_encoder(before)), Jsonb(jsonable_encoder(after))))
    return cur.fetchone()['audit_id']


@router.get('/transactions/{kind}/{ident}')
def get_detail(kind: Literal['sales', 'purchases'], ident: int, user=Depends(get_current_user)):
    owner = get_user_pharmacy_id(user['user_id'])
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        return detail(cur, kind, ident, owner)


@router.post('/transactions/{kind}/{ident}/correct')
def correct(kind: Literal['sales', 'purchases'], ident: int, request: Correction, user=Depends(get_current_user)):
    table, stem, price = identifiers(kind)
    owner = get_user_pharmacy_id(user['user_id'])
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute('SELECT pg_advisory_xact_lock(78204010,%s)', (owner,))
        before = detail(cur, kind, ident, owner, lock=True, include_audit=False)
        check_revision(before, request)
        if before['has_returns']:
            raise HTTPException(409, 'Transactions with returns cannot be corrected. Their original amounts must remain traceable.')
        existing = {i['item_id']: i for i in before['items']}
        if set(existing) != {i.item_id for i in request.items}:
            raise HTTPException(422, 'Include every original line once. Record another transaction to add a new batch.')
        if kind == 'sales' and request.invoice_number is not None:
            raise HTTPException(422, 'Supplier invoice numbers apply only to purchases')
        batches = sorted({i['batch_id'] for i in existing.values()})
        cur.execute('SELECT batch_id FROM batches WHERE batch_id=ANY(%s) ORDER BY batch_id FOR UPDATE', (batches,))
        cur.fetchall()
        changed = any(i.quantity != existing[i.item_id]['quantity'] or i.unit_price != existing[i.item_id]['unit_price'] for i in request.items)
        changed = changed or (request.invoice_number is not None and request.invoice_number != before['header'].get('invoice_number'))
        if not changed:
            raise HTTPException(422, 'No transaction values changed')
        # Apply stock-increasing changes first, avoiding temporary overdraw on repeated batches.
        ordered = sorted(request.items, key=lambda i: (i.quantity-existing[i.item_id]['quantity']) * (1 if kind == 'sales' else -1))
        for item in ordered:
            cur.execute(f'UPDATE {stem}_items SET quantity=%s,{price}=%s WHERE {stem}_item_id=%s',
                        (item.quantity, item.unit_price, item.item_id))
        check_chronology(cur, batches)
        cur.execute(f'UPDATE {table} SET revision=revision+1 WHERE {stem}_id=%s', (ident,))
        if request.invoice_number is not None:
            cur.execute('UPDATE purchases SET invoice_number=%s WHERE purchase_id=%s', (request.invoice_number, ident))
        after = detail(cur, kind, ident, owner, include_audit=False)
        write_audit(cur, stem, ident, owner, user['user_id'], 'correction', request.reason, before, after)
        return detail(cur, kind, ident, owner)


@router.post('/transactions/{kind}/{ident}/return')
def record_return(kind: Literal['sales', 'purchases'], ident: int, request: Return, user=Depends(get_current_user)):
    table, stem, _ = identifiers(kind)
    owner = get_user_pharmacy_id(user['user_id'])
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute('SELECT pg_advisory_xact_lock(78204010,%s)', (owner,))
        before = detail(cur, kind, ident, owner, lock=True, include_audit=False)
        check_revision(before, request)
        existing = {i['item_id']: i for i in before['items']}
        for item in request.items:
            original = existing.get(item.item_id)
            if not original or item.quantity > original['quantity']-original['returned_quantity']:
                raise HTTPException(422, 'Return quantity exceeds the remaining quantity on this transaction')
            if kind == 'purchases' and item.restock:
                raise HTTPException(422, 'Supplier returns remove stock; they cannot be restocked')
        batches = sorted({existing[i.item_id]['batch_id'] for i in request.items})
        cur.execute('SELECT batch_id FROM batches WHERE batch_id=ANY(%s) ORDER BY batch_id FOR UPDATE', (batches,))
        cur.fetchall()
        # The audit is immutable: record the intended return lines; all inserts commit together.
        audit_id = write_audit(cur, stem, ident, owner, user['user_id'], 'return', request.reason,
                              before, {'return_items': [i.model_dump() for i in request.items], 'revision': request.revision+1})
        for item in request.items:
            cur.execute(f'''INSERT INTO transaction_returns(audit_id,{stem}_item_id,batch_id,quantity,restock)
                VALUES (%s,%s,%s,%s,%s)''', (audit_id, item.item_id, existing[item.item_id]['batch_id'], item.quantity, item.restock))
        check_chronology(cur, batches)
        cur.execute(f'UPDATE {table} SET revision=revision+1 WHERE {stem}_id=%s', (ident,))
        return detail(cur, kind, ident, owner)


@router.get('/transactions/{kind}/{ident}/invoice')
def invoice(kind: Literal['sales', 'purchases'], ident: int, user=Depends(get_current_user)):
    from invoices import invoice_pdf
    owner = get_user_pharmacy_id(user['user_id'])
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        data = detail(cur, kind, ident, owner)
    return Response(invoice_pdf(data), media_type='application/pdf', headers={
        'Content-Disposition': f'attachment; filename="PharmaSys-{kind}-{ident}.pdf"',
        'Cache-Control': 'no-store',
    })
