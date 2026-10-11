"""Owner-scoped, reviewed ledger imports. The caller owns the transaction.

Preview never writes. Commit revalidates the reviewed rows under locks, then
writes the entire import or raises; callers must let errors roll back their
connection context. Opening balances are real stock entries, not fake invoices.
"""
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import hashlib
import json

from psycopg.types.json import Jsonb


MAX_ROWS = 10000
KINDS = {"opening", "purchase", "sale"}
MEDICINE_FIELDS = ("category", "generic_name", "manufacturer", "reorder_level")
ROW_FIELDS = ("row_number", "kind", "date", "reference", "medicine_name", "batch_number",
              "quantity", "expiry_date", "selling_price", "unit_cost", "unit_price",
              "supplier_name", *MEDICINE_FIELDS)


class ImportValidationError(ValueError):
    def __init__(self, errors):
        self.errors = errors if isinstance(errors, list) else [{"row": None, "message": str(errors)}]
        super().__init__("Import validation failed. Review the row errors before importing.")


def _key(value):
    return " ".join(str(value).split()).casefold()


def _text(value, label, maximum, required=False):
    if value is None:
        value = ""
    result = " ".join(str(value).split())
    if required and not result:
        raise ValueError(f"{label} is required.")
    if len(result) > maximum:
        raise ValueError(f"{label} must be at most {maximum} characters.")
    return result or None


def _money(value, label, required=False):
    if value is None or value == "":
        if required:
            raise ValueError(f"{label} is required.")
        return None
    try:
        result = Decimal(str(value))
        if not result.is_finite() or not 0 <= result <= Decimal("99999999.99") or result != result.quantize(Decimal("0.01")):
            raise ValueError
        return format(result.quantize(Decimal("0.01")), "f")
    except (InvalidOperation, ValueError):
        raise ValueError(f"{label} must be a non-negative amount with at most two decimal places.") from None


def _integer(value, label, minimum=1):
    try:
        parsed = Decimal(str(value))
        if isinstance(value, bool) or not parsed.is_finite() or parsed != parsed.to_integral_value() or not minimum <= parsed <= 1000000:
            raise ValueError
        return int(parsed)
    except (InvalidOperation, ValueError):
        raise ValueError(f"{label} must be a whole number between {minimum} and 1,000,000.") from None


def _when(value, label):
    if not value:
        raise ValueError(f"{label} is required.")
    try:
        result = datetime.fromisoformat(str(value).strip())
        if result.tzinfo is not None:
            raise ValueError
        return result
    except (ValueError, TypeError):
        raise ValueError(f"{label} must be an ISO date or local date/time without a timezone.") from None


def _canonical(source, ordinal, now):
    row_number = source.get("row_number", ordinal)
    if not isinstance(row_number, int) or isinstance(row_number, bool) or row_number < 1:
        row_number = ordinal
    kind = str(source.get("kind", "")).strip().lower()
    if kind not in KINDS:
        raise ValueError("Kind must be opening, purchase, or sale.")
    moment = _when(source.get("date"), "Transaction date")
    if (kind == "sale" and moment > now) or (kind != "sale" and moment.date() > now.date()):
        raise ValueError("Transaction date cannot be in the future.")
    medicine = _text(source.get("medicine_name"), "Medicine name", 150, True)
    batch = _text(source.get("batch_number"), "Batch number", 50, True)
    reference = _text(source.get("reference"), "Reference", 100, kind != "opening")
    if not reference:
        reference = "opening-" + hashlib.sha256(f"{_key(medicine)}\0{_key(batch)}".encode()).hexdigest()[:32]
    expiry = source.get("expiry_date")
    expiry = _when(expiry, "Expiry date").date().isoformat() if expiry else None
    cost = _money(source.get("unit_cost"), "Unit cost", kind == "purchase")
    price = _money(source.get("unit_price"), "Unit price", kind == "sale")
    return {
        "row_number": row_number, "kind": kind,
        "date": moment.isoformat(timespec="microseconds") if kind == "sale" else moment.date().isoformat(),
        "reference": reference, "medicine_name": medicine, "batch_number": batch,
        "quantity": _integer(source.get("quantity"), "Quantity"), "expiry_date": expiry,
        "selling_price": _money(source.get("selling_price"), "Selling price"),
        "unit_cost": cost if kind != "sale" else None,
        "unit_price": price if kind == "sale" else None,
        "supplier_name": _text(source.get("supplier_name"), "Supplier name", 150, True) if kind == "purchase" else None,
        "category": _text(source.get("category"), "Category", 100),
        "generic_name": _text(source.get("generic_name"), "Generic name", 150),
        "manufacturer": _text(source.get("manufacturer"), "Manufacturer", 150),
        "reorder_level": _integer(source["reorder_level"], "Reorder level", 0) if source.get("reorder_level") not in (None, "") else None,
    }


def _hash(row):
    value = {field: row[field] for field in ROW_FIELDS if field != "row_number"}
    for field in ("reference", "medicine_name", "batch_number", "supplier_name", "category", "generic_name", "manufacturer"):
        if value[field] is not None:
            value[field] = _key(value[field])
    # Blank opening cost and explicit zero have the same ledger meaning.
    if value["kind"] == "opening":
        value["unit_cost"] = value["unit_cost"] or "0.00"
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _fetch(conn, statement, parameters=()):
    cursor = conn.execute(statement, parameters)
    names = [column.name for column in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]


def _summary(rows, total_rows):
    new = [row for row in rows if row.get("action") == "import"]
    return {
        "total_rows": total_rows, "new_rows": len(new),
        "duplicate_rows": sum(row.get("action") == "skip" for row in rows),
        "new_medicines": len({row["_medicine_key"] for row in new if row.get("new_medicine")}),
        "new_batches": len({row["_batch_key"] for row in new if row.get("new_batch")}),
        "new_suppliers": len({_key(row["supplier_name"]) for row in new if row.get("new_supplier")}),
        "opening_units": sum(row["quantity"] for row in new if row["kind"] == "opening"),
        "purchased_units": sum(row["quantity"] for row in new if row["kind"] == "purchase"),
        "sold_units": sum(row["quantity"] for row in new if row["kind"] == "sale"),
    }


def _public(rows, errors, total):
    return {"rows": [{key: value for key, value in row.items() if not key.startswith("_")} for row in rows],
            "errors": errors, "duplicates": [row["row_number"] for row in rows if row.get("action") == "skip"],
            "summary": _summary(rows, total)}


def _prepare(conn, pharmacy_id, sources):
    errors, rows = [], []
    if not isinstance(sources, list) or not 1 <= len(sources) <= MAX_ROWS:
        return _public([], [{"row": None, "message": f"Provide between 1 and {MAX_ROWS:,} rows."}], 0), None
    now = conn.execute("SELECT CURRENT_TIMESTAMP AT TIME ZONE current_setting('TimeZone')").fetchone()[0]
    for ordinal, source in enumerate(sources, 1):
        try:
            if not isinstance(source, dict):
                raise ValueError("Each imported row must be an object.")
            row = _canonical(source, ordinal, now)
            row.update(_medicine_key=_key(row["medicine_name"]),
                       _batch_key=(_key(row["medicine_name"]), _key(row["batch_number"])),
                       _reference_key=_key(row["reference"]), _row_hash=_hash(row), action="import")
            rows.append(row)
        except ValueError as exc:
            errors.append({"row": source.get("row_number", ordinal) if isinstance(source, dict) else ordinal, "message": str(exc)})
    if errors:
        return _public(rows, errors, len(sources)), None

    def fail(row, message):
        item = {"row": row["row_number"], "message": message}
        if item not in errors:
            errors.append(item)

    medicines = defaultdict(list)
    for item in _fetch(conn, "SELECT medicine_id,medicine_name,category,generic_name,manufacturer,reorder_level FROM medicines WHERE pharmacy_id=%s", (pharmacy_id,)):
        medicines[_key(item["medicine_name"])].append(item)
    suppliers = defaultdict(list)
    for item in _fetch(conn, "SELECT supplier_id,supplier_name FROM suppliers WHERE pharmacy_id=%s", (pharmacy_id,)):
        suppliers[_key(item["supplier_name"])].append(item)
    batches = defaultdict(list)
    for item in _fetch(conn, """SELECT b.batch_id,b.batch_number,b.medicine_id,b.expiry_date,b.selling_price,m.medicine_name
        FROM batches b JOIN medicines m USING(medicine_id) WHERE b.pharmacy_id=%s""", (pharmacy_id,)):
        batches[_key(item["medicine_name"]), _key(item["batch_number"])].append(item)
    existing_records = _fetch(conn, """SELECT r.kind,r.reference,r.batch_id,r.row_hash,r.purchase_id,r.sale_id,
        p.purchase_date,p.supplier_id,s.sale_date
        FROM import_records r LEFT JOIN purchases p USING(purchase_id) LEFT JOIN sales s USING(sale_id)
        WHERE r.pharmacy_id=%s""", (pharmacy_id,))
    record_map = {(item["kind"], _key(item["reference"]), item["batch_id"]): item for item in existing_records}
    purchase_headers = defaultdict(list)
    for item in _fetch(conn, "SELECT purchase_id,invoice_number,purchase_date,supplier_id FROM purchases WHERE pharmacy_id=%s", (pharmacy_id,)):
        if item["invoice_number"]:
            purchase_headers[_key(item["invoice_number"])].append(item)
    imported_headers = defaultdict(list)
    for item in existing_records:
        if item["kind"] != "opening":
            imported_headers[item["kind"], _key(item["reference"])].append(item)
    opening_map = {item["batch_id"]: item for item in _fetch(conn,
        "SELECT batch_id,opening_date,quantity FROM stock_openings WHERE pharmacy_id=%s", (pharmacy_id,))}

    med_groups, batch_groups = defaultdict(list), defaultdict(list)
    for row in rows:
        med_groups[row["_medicine_key"]].append(row)
        batch_groups[row["_batch_key"]].append(row)
        existing_med = medicines[row["_medicine_key"]]
        existing_batch = batches[row["_batch_key"]]
        if len(existing_med) > 1:
            fail(row, "Medicine name matches multiple existing medicines. Rename the ambiguous catalog records first.")
        if len(existing_batch) > 1:
            fail(row, "Medicine and batch number match multiple existing batches. Resolve the duplicate batch numbers first.")
        row["new_medicine"], row["new_batch"] = not existing_med, not existing_batch
        row["_batch_id"] = existing_batch[0]["batch_id"] if len(existing_batch) == 1 else None
        row["new_supplier"] = False
        if row["kind"] == "purchase":
            matches = suppliers[_key(row["supplier_name"])]
            row["new_supplier"] = not matches
            if len(matches) > 1:
                fail(row, "Supplier name matches multiple existing suppliers. Resolve the duplicate names first.")

    med_meta, batch_meta = {}, {}
    for key, group in med_groups.items():
        existing = medicines[key][0] if len(medicines[key]) == 1 else None
        metadata = {}
        for field in MEDICINE_FIELDS:
            values = [row[field] for row in group if row[field] is not None]
            distinct = {_key(value) for value in values}
            if len(distinct) > 1:
                for row in group:
                    fail(row, f"Rows for this medicine have conflicting {field.replace('_', ' ')} values.")
            value = values[0] if values else None
            if existing and value is not None and _key(value) != _key(existing[field] if existing[field] is not None else ""):
                for row in group:
                    if row[field] is not None:
                        fail(row, f"Imported {field.replace('_', ' ')} differs from the existing medicine. Edit the catalog separately or omit this field.")
            metadata[field] = existing[field] if existing else (10 if field == "reorder_level" and value is None else value)
        metadata["medicine_name"] = existing["medicine_name"] if existing else group[0]["medicine_name"]
        metadata["medicine_id"] = existing["medicine_id"] if existing else None
        med_meta[key] = metadata

    for key, group in batch_groups.items():
        existing = batches[key][0] if len(batches[key]) == 1 else None
        metadata = {"batch_id": existing["batch_id"] if existing else None,
                    "batch_number": existing["batch_number"] if existing else group[0]["batch_number"]}
        for field in ("expiry_date", "selling_price"):
            values = {row[field] for row in group if row[field] is not None}
            if len(values) > 1:
                for row in group:
                    fail(row, f"Rows for this batch have conflicting {field.replace('_', ' ')} values.")
            incoming = next(iter(values), None)
            value = str(existing[field]) if existing and existing[field] is not None else None
            if field == "selling_price" and value is not None:
                value = _money(value, "Selling price")
            if existing and incoming is not None and incoming != value:
                for row in group:
                    if row[field] is not None:
                        fail(row, f"Imported {field.replace('_', ' ')} differs from the existing batch. Edit the batch separately or omit this field.")
            if not existing:
                value = incoming
                if field == "selling_price" and value is None:
                    fallbacks = {row["unit_price"] for row in group if row["kind"] == "sale"}
                    if len(fallbacks) == 1:
                        value = next(iter(fallbacks))
                if value is None:
                    for row in group:
                        fail(row, f"A new batch needs an unambiguous {field.replace('_', ' ')}.")
            metadata[field] = value
        batch_meta[key] = metadata

    identities, transaction_groups = {}, defaultdict(list)
    for row in rows:
        identity = row["kind"], row["_reference_key"], row["_batch_key"]
        prior = identities.get(identity)
        persisted = record_map.get((row["kind"], row["_reference_key"], row["_batch_id"]))
        if prior:
            if prior["_row_hash"] == row["_row_hash"]:
                row["action"] = "skip"
            else:
                fail(row, "The same kind, reference, and batch occurs with different values in this file.")
        elif persisted:
            if persisted["row_hash"] == row["_row_hash"]:
                row["action"] = "skip"
            else:
                fail(row, "This reference and batch were already imported with different values. Existing ledger rows cannot be overwritten.")
        identities.setdefault(identity, row)
        if row["kind"] == "opening" and row["action"] == "import" and row["_batch_id"] in opening_map:
            fail(row, "This batch already has an opening balance. Import later movements instead of another balance.")
        if row["kind"] != "opening":
            transaction_groups[row["kind"], row["_reference_key"]].append(row)
        if row["kind"] == "sale":
            expiry = batch_meta[row["_batch_key"]]["expiry_date"]
            if expiry and row["date"][:10] > expiry:
                fail(row, "Sale date is after the batch expiry date.")

    # Different opening references must not create two balances for one batch.
    for group in batch_groups.values():
        openings = [row for row in group if row["kind"] == "opening" and row["action"] == "import"]
        if len(openings) > 1:
            for row in openings:
                fail(row, "Only one opening balance may be imported for a batch.")

    header_ids = {}
    for identity, group in transaction_groups.items():
        kind, ref = identity
        dates = {row["date"] for row in group}
        supplier_keys = {_key(row["supplier_name"]) for row in group} if kind == "purchase" else set()
        if len(dates) > 1 or len(supplier_keys) > 1:
            for row in group:
                fail(row, "All rows sharing a transaction reference must have the same date/time and supplier.")
        existing = imported_headers[identity]
        id_field = "purchase_id" if kind == "purchase" else "sale_id"
        ids = {item[id_field] for item in existing}
        if existing:
            if None in ids or len(ids) != 1:
                for row in group:
                    fail(row, "Existing imported reference has inconsistent transaction headers.")
            else:
                header_ids[identity] = next(iter(ids))
            for row in group:
                prior = existing[0]
                prior_date = prior["purchase_date"].isoformat() if kind == "purchase" else prior["sale_date"].isoformat(timespec="microseconds")
                if prior_date != row["date"]:
                    fail(row, "This imported reference already exists with a different date/time.")
                if kind == "purchase":
                    supplier_matches = suppliers[_key(row["supplier_name"])]
                    if len(supplier_matches) != 1 or supplier_matches[0]["supplier_id"] != prior["supplier_id"]:
                        fail(row, "This imported purchase reference already exists with a different supplier.")
        if kind == "purchase" and purchase_headers[ref]:
            matches = purchase_headers[ref]
            if len(matches) != 1 or not existing or matches[0]["purchase_id"] not in ids:
                for row in group:
                    fail(row, "This invoice reference already exists in purchase history. A manual or ambiguous invoice cannot be adopted by an import.")

    if not errors:
        _check_ledger(conn, pharmacy_id, rows, batch_meta, opening_map, fail)
    plan = {"rows": rows, "medicines": med_meta, "batches": batch_meta,
            "suppliers": {key: items[0]["supplier_id"] for key, items in suppliers.items() if len(items) == 1},
            "headers": header_ids}
    return _public(rows, errors, len(sources)), plan


def _check_ledger(conn, pharmacy_id, rows, batch_meta, opening_map, fail):
    """Check complete chronological balances, including already-recorded sales."""
    new_rows = [row for row in rows if row["action"] == "import"]
    affected = {row["_batch_key"] for row in new_rows}
    rows_by_batch = defaultdict(list)
    for row in new_rows:
        rows_by_batch[row["_batch_key"]].append(row)
    keys_by_id = {metadata["batch_id"]: key for key, metadata in batch_meta.items() if key in affected and metadata["batch_id"] is not None}
    events = defaultdict(list)
    if keys_by_id:
        movements = _fetch(conn, """SELECT i.batch_id,p.purchase_date::timestamp AS moment,
            i.quantity AS delta,1 AS ordering FROM purchase_items i JOIN purchases p USING(purchase_id)
            WHERE p.pharmacy_id=%s AND i.batch_id=ANY(%s)
            UNION ALL SELECT i.batch_id,s.sale_date,-i.quantity,2 FROM sale_items i JOIN sales s USING(sale_id)
            WHERE s.pharmacy_id=%s AND i.batch_id=ANY(%s)
            UNION ALL SELECT batch_id,opening_date::timestamp,quantity,0 FROM stock_openings
            WHERE pharmacy_id=%s AND batch_id=ANY(%s)""", (pharmacy_id, list(keys_by_id)) * 3)
        for movement in movements:
            key = keys_by_id[movement["batch_id"]]
            events[key].append((movement["moment"], movement["ordering"], movement["delta"], None))
    for row in new_rows:
        ordering = {"opening": 0, "purchase": 1, "sale": 2}[row["kind"]]
        events[row["_batch_key"]].append((_when(row["date"], "Date"), ordering,
            -row["quantity"] if row["kind"] == "sale" else row["quantity"], row))
    for key in affected:
        batch_rows = rows_by_batch[key]
        default_row = batch_rows[0]
        chronological = sorted(events[key], key=lambda event: (event[0], event[1]))
        first_date = chronological[0][0].date()
        for row in batch_rows:
            if row["kind"] == "opening" and date.fromisoformat(row["date"]) > first_date:
                fail(row, "Opening balance must be dated at or before this batch's first recorded movement.")
        opening = opening_map.get(batch_meta[key]["batch_id"])
        if opening and opening["opening_date"] > first_date:
            fail(default_row, "These rows precede the existing opening balance. Its balance already represents earlier stock, so older movements cannot be added.")
        balance = 0
        for moment, ordering, delta, source in chronological:
            if ordering == 2 and moment.date().isoformat() > batch_meta[key]["expiry_date"]:
                fail(source or default_row, f"Batch {default_row['batch_number']} has a sale after expiry on {moment.date().isoformat()}.")
            balance += delta
            if balance < 0:
                fail(source or default_row, f"Batch {default_row['batch_number']} would have negative stock ({balance}) on {moment.isoformat(sep=' ', timespec='seconds')}. Import an earlier opening balance or purchase, or correct the quantities/dates.")
                break


def preview_import(conn, pharmacy_id, rows):
    """Validate canonical rows without creating any records."""
    result, _ = _prepare(conn, pharmacy_id, rows)
    return result


def commit_import(conn, pharmacy_id, user_id, upload_id, review_id):
    """Commit exactly the last reviewed rows, atomically in the caller transaction."""
    upload = _fetch(conn, """SELECT import_id,status,review_id,review_rows,result,
        expires_at<=CURRENT_TIMESTAMP AS expired FROM import_uploads
        WHERE import_id=%s AND pharmacy_id=%s AND user_id=%s FOR UPDATE""", (upload_id, pharmacy_id, user_id))
    if not upload:
        raise ImportValidationError("Import was not found for this pharmacy.")
    upload = upload[0]
    if not review_id or str(upload["review_id"]) != str(review_id):
        raise ImportValidationError("This preview is no longer current. Preview the file again before confirming.")
    if upload["status"] == "committed":
        return upload["result"]
    if upload["expired"]:
        raise ImportValidationError("This upload has expired. Upload and preview the file again.")
    if not isinstance(upload["review_rows"], list) or not upload["review_rows"]:
        raise ImportValidationError("Preview and review the mapped rows before confirming the import.")
    conn.execute("SELECT pg_advisory_xact_lock(78204010,%s)", (pharmacy_id,))
    # Existing APIs do not share the import advisory lock. Catalog table locks
    # prevent concurrent create/edit requests from making name matching ambiguous.
    # They are held only for the short commit transaction, never during preview.
    conn.execute("LOCK TABLE medicines,suppliers,batches IN SHARE ROW EXCLUSIVE MODE")
    result, plan = _prepare(conn, pharmacy_id, upload["review_rows"])
    if result["errors"]:
        raise ImportValidationError(result["errors"])
    involved = sorted({row["_batch_id"] for row in plan["rows"] if row["_batch_id"] is not None})
    if involved:
        conn.execute("SELECT batch_id FROM batches WHERE pharmacy_id=%s AND batch_id=ANY(%s) ORDER BY batch_id FOR UPDATE", (pharmacy_id, involved)).fetchall()
    # A sale or purchase could have finished while row locks were being acquired.
    result, plan = _prepare(conn, pharmacy_id, upload["review_rows"])
    if result["errors"]:
        raise ImportValidationError(result["errors"])
    rows = [row for row in plan["rows"] if row["action"] == "import"]
    for key in {row["_medicine_key"] for row in rows}:
        meta = plan["medicines"][key]
        if meta["medicine_id"] is None:
            meta["medicine_id"] = conn.execute("""INSERT INTO medicines
                (pharmacy_id,medicine_name,category,generic_name,manufacturer,reorder_level)
                VALUES (%s,%s,%s,%s,%s,%s) RETURNING medicine_id""",
                (pharmacy_id, meta["medicine_name"], meta["category"], meta["generic_name"], meta["manufacturer"], meta["reorder_level"])).fetchone()[0]
    for row in rows:
        if row["kind"] == "purchase":
            key = _key(row["supplier_name"])
            if key not in plan["suppliers"]:
                plan["suppliers"][key] = conn.execute("INSERT INTO suppliers(pharmacy_id,supplier_name) VALUES (%s,%s) RETURNING supplier_id",
                    (pharmacy_id, row["supplier_name"])).fetchone()[0]
    for key in {row["_batch_key"] for row in rows}:
        meta = plan["batches"][key]
        if meta["batch_id"] is None:
            meta["batch_id"] = conn.execute("""INSERT INTO batches(pharmacy_id,medicine_id,batch_number,expiry_date,selling_price)
                VALUES (%s,%s,%s,%s,%s) RETURNING batch_id""",
                (pharmacy_id, plan["medicines"][key[0]]["medicine_id"], meta["batch_number"], meta["expiry_date"], Decimal(meta["selling_price"]))).fetchone()[0]
    order = {"opening": 0, "purchase": 1, "sale": 2}
    # The complete dated ledger has already passed chronology checks. Insert
    # incoming receipts first because the stock trigger also sees pre-existing
    # later sales; otherwise a valid historical backfill could fail temporarily
    # before its replenishing receipt is inserted. Dates remain unchanged.
    for row in sorted(rows, key=lambda row: (row["kind"] == "sale", _when(row["date"], "Date"), order[row["kind"]], row["row_number"])):
        batch_id = plan["batches"][row["_batch_key"]]["batch_id"]
        purchase_id = sale_id = None
        header_key = row["kind"], row["_reference_key"]
        if row["kind"] == "opening":
            conn.execute("""INSERT INTO stock_openings(pharmacy_id,batch_id,opening_date,quantity,unit_cost,import_id)
                VALUES (%s,%s,%s,%s,%s,%s)""", (pharmacy_id, batch_id, row["date"], row["quantity"], Decimal(row["unit_cost"] or "0"), upload_id))
        elif row["kind"] == "purchase":
            if header_key not in plan["headers"]:
                plan["headers"][header_key] = conn.execute("""INSERT INTO purchases(pharmacy_id,supplier_id,invoice_number,purchase_date)
                    VALUES (%s,%s,%s,%s) RETURNING purchase_id""", (pharmacy_id, plan["suppliers"][_key(row["supplier_name"])], row["reference"], row["date"])).fetchone()[0]
            purchase_id = plan["headers"][header_key]
            conn.execute("INSERT INTO purchase_items(purchase_id,batch_id,quantity,unit_cost) VALUES (%s,%s,%s,%s)",
                (purchase_id, batch_id, row["quantity"], Decimal(row["unit_cost"])))
        else:
            if header_key not in plan["headers"]:
                plan["headers"][header_key] = conn.execute("INSERT INTO sales(pharmacy_id,sale_date) VALUES (%s,%s) RETURNING sale_id", (pharmacy_id, row["date"])).fetchone()[0]
            sale_id = plan["headers"][header_key]
            conn.execute("INSERT INTO sale_items(sale_id,batch_id,quantity,unit_price) VALUES (%s,%s,%s,%s)",
                (sale_id, batch_id, row["quantity"], Decimal(row["unit_price"])))
        conn.execute("""INSERT INTO import_records(pharmacy_id,kind,reference,batch_id,row_hash,import_id,purchase_id,sale_id)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""", (pharmacy_id, row["kind"], row["_reference_key"], batch_id, row["_row_hash"], upload_id, purchase_id, sale_id))
    summary = result["summary"]
    committed = {"import_id": str(upload_id), "imported_rows": summary["new_rows"], "skipped_rows": summary["duplicate_rows"],
                 "medicines_created": summary["new_medicines"], "batches_created": summary["new_batches"], "suppliers_created": summary["new_suppliers"],
                 **{field: summary[field] for field in ("opening_units", "purchased_units", "sold_units")}}
    conn.execute("UPDATE import_uploads SET status='committed',result=%s,committed_at=CURRENT_TIMESTAMP WHERE import_id=%s", (Jsonb(committed), upload_id))
    return committed
