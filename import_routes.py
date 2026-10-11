"""Authenticated upload, review, and atomic confirmation of historical records."""
import csv
import hashlib
import io
from datetime import date, timedelta
from typing import Literal
from uuid import UUID, uuid4

import psycopg
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from api_errors import database_error
from auth import get_current_user
from database import get_connection, get_user_pharmacy_id
from import_parsing import parse_file, normalize_rows
from import_service import ImportValidationError, preview_import, commit_import

router = APIRouter(prefix="/imports", tags=["History imports"])
MAX_BYTES = 10 * 1024 * 1024
FIELDS = {"kind", "date", "reference", "medicine_name", "batch_number", "quantity",
          "expiry_date", "selling_price", "unit_cost", "unit_price", "supplier_name",
          "category", "generic_name", "manufacturer", "reorder_level"}


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mapping: dict[str, str | None] = Field(max_length=16)
    default_kind: Literal["mixed", "opening", "purchase", "sale"] = "mixed"
    date_format: Literal["YMD", "DMY", "MDY"] = "DMY"


class CommitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    review_id: UUID


def _owned_upload(conn, upload_id, pharmacy_id, user_id, *, lock=False):
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT *, expires_at <= CURRENT_TIMESTAMP AS expired
            FROM import_uploads WHERE import_id=%s AND pharmacy_id=%s AND user_id=%s"""
            + (" FOR UPDATE" if lock else ""), (upload_id, pharmacy_id, user_id))
        row = cur.fetchone()
    if row is None:
        raise HTTPException(404, "Import not found for your pharmacy.")
    return row


def _stage(filename, content, sheet, user_id):
    pharmacy_id = get_user_pharmacy_id(user_id)
    try:
        parsed = parse_file(filename, content, sheet=sheet)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    upload_id = uuid4()
    digest = hashlib.sha256(content).hexdigest()
    with get_connection() as conn:
        # Serialize staging quotas for one owner, and retain committed audit records.
        conn.execute("SELECT pg_advisory_xact_lock(78204011,%s)", (pharmacy_id,))
        conn.execute("DELETE FROM import_uploads WHERE pharmacy_id=%s AND status='staged' AND expires_at<=CURRENT_TIMESTAMP", (pharmacy_id,))
        active = conn.execute("SELECT COUNT(*) FROM import_uploads WHERE pharmacy_id=%s AND status='staged'", (pharmacy_id,)).fetchone()[0]
        if active >= 20:
            # Old unconfirmed previews can be safely replaced; they changed no stock.
            conn.execute("""DELETE FROM import_uploads WHERE import_id IN
                (SELECT import_id FROM import_uploads WHERE pharmacy_id=%s AND status='staged'
                 ORDER BY created_at LIMIT %s)""", (pharmacy_id, active - 19))
        if conn.execute("SELECT 1 FROM import_uploads WHERE pharmacy_id=%s AND file_hash=%s AND status='committed' LIMIT 1", (pharmacy_id, digest)).fetchone():
            parsed["warnings"].append("This file was imported before. The review will identify unchanged duplicate rows.")
        conn.execute("""INSERT INTO import_uploads(import_id,pharmacy_id,user_id,filename,file_hash,headers,rows)
            VALUES (%s,%s,%s,%s,%s,%s,%s)""", (upload_id, pharmacy_id, user_id, filename, digest, Jsonb(parsed["headers"]), Jsonb(parsed)))
    return {"upload_id": str(upload_id), "filename": filename,
            "headers": parsed["headers"], "sample_rows": parsed["rows"][:8],
            "row_count": len(parsed["rows"]), **{key: parsed[key] for key in
            ("sheet_names", "selected_sheet", "warnings", "suggested_mapping")}}


@router.post("/upload")
async def upload_history(file: UploadFile = File(...), sheet: str | None = Form(None),
                         current_user=Depends(get_current_user)):
    try:
        content = await file.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES:
            raise HTTPException(413, "Use a file smaller than 10 MB. Split large exports into smaller files.")
        if not content:
            raise HTTPException(422, "The file is empty.")
        filename = (file.filename or "upload").replace("\\", "/").rsplit("/", 1)[-1]
        filename = "".join(char for char in filename if char.isprintable())[:200]
        return await run_in_threadpool(_stage, filename, content, sheet, current_user["user_id"])
    finally:
        await file.close()


@router.post("/{upload_id}/preview")
def review_history(upload_id: UUID, request: ReviewRequest, current_user=Depends(get_current_user)):
    pharmacy_id = get_user_pharmacy_id(current_user["user_id"])
    with get_connection() as conn:
        upload = _owned_upload(conn, upload_id, pharmacy_id, current_user["user_id"], lock=True)
        if upload["status"] == "committed":
            raise HTTPException(409, "This file was already confirmed. Upload it again to review additional records.")
        if upload["expired"]:
            raise HTTPException(410, "This upload expired. Upload the file again.")
        parsed = upload["rows"]
        mapping = {key: value for key, value in request.mapping.items() if value}
        if set(mapping) - FIELDS or any(value not in parsed["headers"] for value in mapping.values()):
            raise HTTPException(422, "Choose valid file columns for the supported fields.")
        if len(set(mapping.values())) != len(mapping):
            raise HTTPException(422, "Map each file column to one field only.")
        today = conn.execute("SELECT CURRENT_DATE").fetchone()[0]
        try:
            normalized = normalize_rows(parsed, mapping, request.default_kind, request.date_format, today)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        result = preview_import(conn, pharmacy_id, normalized["rows"])
        result["errors"] = normalized["errors"] + result["errors"]
        result["summary"]["total_rows"] = len(parsed["rows"])
        review_id = uuid4() if not result["errors"] else None
        conn.execute("UPDATE import_uploads SET review_id=%s,review_rows=%s WHERE import_id=%s",
                     (review_id, Jsonb(normalized["rows"]) if review_id else None, upload_id))
    return {**result, "review_id": str(review_id) if review_id else None}


@router.post("/{upload_id}/commit")
def confirm_history(upload_id: UUID, request: CommitRequest, current_user=Depends(get_current_user)):
    pharmacy_id = get_user_pharmacy_id(current_user["user_id"])
    try:
        with get_connection() as conn:
            _owned_upload(conn, upload_id, pharmacy_id, current_user["user_id"])
            return commit_import(conn, pharmacy_id, current_user["user_id"], upload_id, request.review_id)
    except ImportValidationError as exc:
        details = "; ".join((f"Row {item['row']}: " if item.get("row") else "") + item["message"] for item in exc.errors[:5])
        raise HTTPException(409, details) from exc
    except psycopg.Error as exc:
        raise database_error(exc) from exc


@router.get("")
def import_history(current_user=Depends(get_current_user)):
    pharmacy_id = get_user_pharmacy_id(current_user["user_id"])
    with get_connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute("""SELECT import_id,filename,created_at,committed_at,status,result
            FROM import_uploads WHERE pharmacy_id=%s AND user_id=%s
            AND (status='committed' OR expires_at>CURRENT_TIMESTAMP)
            ORDER BY created_at DESC LIMIT 50""", (pharmacy_id, current_user["user_id"]))
        return cur.fetchall()


@router.get("/template")
def import_template(kind: Literal["ledger", "opening", "purchase", "sale"] = "ledger",
                    current_user=Depends(get_current_user)):
    get_user_pharmacy_id(current_user["user_id"])
    today = date.today()
    columns = ["kind", "date", "reference", "medicine_name", "batch_number", "quantity",
               "expiry_date", "selling_price", "unit_cost", "unit_price", "supplier_name",
               "category", "generic_name", "manufacturer", "reorder_level"]
    common = {"medicine_name": "Demo Vitamin C", "batch_number": "LEGACY-VC-01",
              "expiry_date": (today + timedelta(days=365)).isoformat(), "selling_price": "25.00",
              "category": "Vitamins", "reorder_level": "20"}
    examples = [
        {**common, "kind": "opening", "date": (today - timedelta(days=30)).isoformat(), "reference": "OPEN-001", "quantity": "100", "unit_cost": "15.00"},
        {**common, "kind": "purchase", "date": (today - timedelta(days=20)).isoformat(), "reference": "OLD-P-001", "quantity": "50", "unit_cost": "15.00", "supplier_name": "Demo Supplier"},
        {**common, "kind": "sale", "date": (today - timedelta(days=2)).isoformat(), "reference": "OLD-S-001", "quantity": "5", "unit_price": "25.00"},
    ]
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()
    writer.writerows(row for row in examples if kind == "ledger" or row["kind"] == kind)
    return Response(content=output.getvalue().encode("utf-8-sig"), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="pharmacy-{kind}-template.csv"'})
