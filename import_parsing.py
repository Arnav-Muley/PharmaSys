"""Bounded, offline import readers and explicit transaction normalization.

Readers never execute spreadsheet formulas or OCR images. A preview preserves
source row numbers and reports unsupported structures instead of guessing them.
Database ownership, creation of batches, and stock rules belong to the service.
"""

from __future__ import annotations

import csv
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import io
import math
from pathlib import Path
import re
import struct
import zipfile


MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_ROWS = 2000
MAX_COLUMNS = 40
MAX_PDF_PAGES = 25
MAX_ZIP_BYTES = 50 * 1024 * 1024
MAX_ZIP_ENTRIES = 1000
MAX_COMPRESSION_RATIO = 200
MAX_CELL_CHARS = 10000
MAX_SCANNED_ROWS = 10000

CANONICAL_FIELDS = (
    "kind", "date", "reference", "medicine_name", "batch_number", "quantity",
    "expiry_date", "selling_price", "unit_cost", "unit_price", "supplier_name",
    "category", "generic_name", "manufacturer", "reorder_level",
)


class ImportParsingError(ValueError):
    """An actionable file or mapping error safe to display to the owner."""


def _header_key(value):
    return re.sub(r"[^a-z0-9]+", " ", str(value).casefold()).strip()


_ALIASES = {
    "kind": ("kind", "type", "transaction type", "transaction kind", "movement type"),
    "date": ("date", "transaction date", "sale date", "purchase date", "invoice date", "opening date"),
    "reference": ("reference", "ref", "reference number", "invoice", "invoice no", "invoice number", "bill no", "bill number", "receipt no", "transaction id"),
    "medicine_name": ("medicine", "medicine name", "product", "product name", "item", "item name", "drug", "drug name"),
    "batch_number": ("batch", "batch number", "batch no", "lot", "lot number", "lot no"),
    "quantity": ("quantity", "qty", "units", "quantity sold", "quantity purchased", "opening quantity", "opening stock"),
    "expiry_date": ("expiry", "expiry date", "expiration", "expiration date", "exp date", "expires", "expires on"),
    "selling_price": ("selling price", "sale price", "retail price", "batch selling price"),
    "unit_cost": ("unit cost", "cost", "cost price", "purchase price", "purchase rate", "buying price"),
    "unit_price": ("unit price", "price", "rate", "sale unit price"),
    "supplier_name": ("supplier", "supplier name", "vendor", "vendor name", "distributor", "distributor name"),
    "category": ("category", "medicine category", "product category"),
    "generic_name": ("generic", "generic name", "composition"),
    "manufacturer": ("manufacturer", "manufacturer name", "company", "brand manufacturer"),
    "reorder_level": ("reorder level", "reorder point", "minimum stock", "min stock"),
}
_ALIAS_LOOKUP = {_header_key(alias): field for field, aliases in _ALIASES.items()
                 for alias in (field, *aliases)}


def _suggest_mapping(headers):
    result = {}
    for header in headers:
        field = _ALIAS_LOOKUP.get(_header_key(header))
        if field and field not in result:
            result[field] = header
    return result


def _text(value, row_number=None):
    if value is None:
        return ""
    if isinstance(value, datetime):
        result = value.isoformat()
    elif isinstance(value, date):
        result = value.isoformat()
    elif isinstance(value, bool):
        result = "true" if value else "false"
    elif isinstance(value, Decimal):
        if not value.is_finite():
            raise ImportParsingError(f"Row {row_number}: non-finite numeric cell. Correct the source file.")
        result = format(value, "f")
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ImportParsingError(f"Row {row_number}: non-finite numeric cell. Correct the source file.")
        result = str(value)
    else:
        result = str(value)
    result = result.strip()
    if len(result) > MAX_CELL_CHARS:
        raise ImportParsingError(f"Row {row_number}: a cell exceeds {MAX_CELL_CHARS:,} characters. Split or shorten that cell.")
    if "\x00" in result:
        raise ImportParsingError(f"Row {row_number}: a cell contains invalid null characters.")
    if result.startswith("="):
        raise ImportParsingError(f"Row {row_number}: formulas are not accepted. Replace formulas with their values and upload again.")
    return result


def _build_preview(records, *, sheet_names=None, selected_sheet=None, warnings=None):
    """records contains (source row number, cell values), including the header."""
    warnings = list(warnings or [])
    header = None
    rows, row_numbers = [], []
    skipped_blank = skipped_headers = 0
    for scanned, (number, values) in enumerate(records, start=1):
        if scanned > MAX_SCANNED_ROWS:
            raise ImportParsingError("The file contains too many physical rows. Remove unused rows and keep at most 2,000 data rows.")
        values = [_text(value, number) for value in values]
        while values and values[-1] == "":
            values.pop()
        if not values:
            skipped_blank += 1
            continue
        if len(values) > MAX_COLUMNS:
            raise ImportParsingError(f"Row {number}: more than {MAX_COLUMNS} columns. Remove unneeded columns before uploading.")
        if header is None:
            header = values
            continue
        if len(values) > len(header):
            raise ImportParsingError(f"Row {number}: has {len(values)} columns but the header has {len(header)}. Correct the header or delimiter; no rows were imported.")
        values += [""] * (len(header) - len(values))
        if [_header_key(value) for value in values] == [_header_key(value) for value in header]:
            skipped_headers += 1
            continue
        rows.append(values)
        row_numbers.append(number)
        if len(rows) > MAX_ROWS:
            raise ImportParsingError(f"The file exceeds {MAX_ROWS:,} data rows. Split it into smaller files.")
    if header is None:
        raise ImportParsingError("No readable rows were found. Add a header row and transaction rows.")
    if not rows:
        raise ImportParsingError("A header was found, but no data rows. Add transaction rows below the header.")
    headers, used = [], set()
    renamed = False
    for index, original in enumerate(header, start=1):
        base = original or f"Column {index}"
        candidate, suffix = base, 2
        while candidate in used:
            candidate = f"{base} ({suffix})"
            suffix += 1
        headers.append(candidate)
        used.add(candidate)
        renamed |= candidate != original
    if renamed:
        warnings.append("Blank or duplicate headers were given unique labels. Review the column mapping before importing.")
    if skipped_blank:
        warnings.append(f"Skipped {skipped_blank} completely blank row(s).")
    if skipped_headers:
        warnings.append(f"Skipped {skipped_headers} repeated header row(s).")
    return {"headers": headers, "rows": rows, "row_numbers": row_numbers,
            "sheet_names": list(sheet_names or []), "selected_sheet": selected_sheet,
            "warnings": warnings, "suggested_mapping": _suggest_mapping(headers)}


def _decode_csv(content):
    try:
        if content.startswith((b"\xff\xfe", b"\xfe\xff")):
            return content.decode("utf-16")
        return content.decode("utf-8-sig")
    except UnicodeError as exc:
        raise ImportParsingError("The CSV encoding is not UTF-8 or BOM-marked UTF-16. Save it as CSV UTF-8 and upload again.") from exc


def _csv_records(text, delimiter=None):
    if "\x00" in text:
        raise ImportParsingError("This is not a readable CSV. Save the source as CSV UTF-8.")
    if delimiter is None:
        try:
            delimiter = csv.Sniffer().sniff(text[:65536], delimiters=",;\t|").delimiter
        except csv.Error:
            # A one-column file can still be previewed; required mappings will
            # identify the missing transaction fields without guessing data.
            delimiter = ","
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    try:
        while True:
            number = reader.line_num + 1
            try:
                values = next(reader)
            except StopIteration:
                break
            yield number, values
    except csv.Error as exc:
        raise ImportParsingError(f"CSV near line {reader.line_num}: invalid quoting or an oversized field. Export a clean CSV UTF-8 file.") from exc


def _check_xlsx_archive(content):
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ZIP_ENTRIES:
                raise ImportParsingError("The workbook contains too many ZIP entries. Export only the sheet being imported.")
            if sum(entry.file_size for entry in entries) > MAX_ZIP_BYTES:
                raise ImportParsingError("The workbook expands beyond 50 MB. Export a smaller workbook or CSV.")
            names = [entry.filename for entry in entries]
            if len(set(names)) != len(names):
                raise ImportParsingError("The workbook has duplicate archive entries. Re-save it as a new XLSX file.")
            if not {"[Content_Types].xml", "xl/workbook.xml"}.issubset(names):
                raise ImportParsingError("This is not a valid XLSX workbook. Export a new XLSX or CSV file.")
            for entry in entries:
                if entry.flag_bits & 1:
                    raise ImportParsingError("Encrypted workbooks are not supported. Upload an unencrypted copy.")
                if entry.file_size and (entry.compress_size == 0 or entry.file_size / entry.compress_size > MAX_COMPRESSION_RATIO):
                    raise ImportParsingError("The workbook has an unsafe compression ratio. Export the required rows to a fresh CSV or XLSX file.")
                if entry.filename.lower().endswith((".xml", ".rels")):
                    xml = archive.read(entry)
                    if re.search(br"<!\s*(DOCTYPE|ENTITY)\b", xml, re.IGNORECASE):
                        raise ImportParsingError("Workbook XML contains unsupported document declarations. Export a clean CSV or XLSX file.")
    except ImportParsingError:
        raise
    except (zipfile.BadZipFile, RuntimeError, OSError, ValueError, NotImplementedError) as exc:
        raise ImportParsingError("The XLSX is malformed or encrypted. Open it locally and export an unencrypted XLSX or CSV copy.") from exc


def _read_xlsx(content, sheet):
    _check_xlsx_archive(content)
    import openpyxl
    workbook = None
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=False, keep_links=False)
        names = workbook.sheetnames
        if sheet is not None and sheet not in names:
            raise ImportParsingError("The selected worksheet does not exist. Choose a worksheet listed in the preview.")
        candidates = [workbook[sheet]] if sheet is not None else workbook.worksheets
        chosen = None
        for candidate in candidates:
            # Reset untrusted dimension metadata. Actual cells, including any
            # beyond a misleading declared range, must be checked by the reader.
            candidate.reset_dimensions()
            for number, cells in enumerate(candidate.iter_rows(), start=1):
                if number > MAX_SCANNED_ROWS:
                    raise ImportParsingError("The worksheet contains excessive blank rows. Export its used range to CSV.")
                if any(cell.value is not None and str(cell.value).strip() for cell in cells):
                    chosen = candidate
                    break
            if chosen is not None:
                break
        if chosen is None:
            raise ImportParsingError("The selected workbook or sheet is empty. Add headers and data rows.")

        def records():
            for number, cells in enumerate(chosen.iter_rows(), start=1):
                if len(cells) > MAX_COLUMNS:
                    raise ImportParsingError(f"Worksheet row {number} exceeds {MAX_COLUMNS} columns. Export only the columns you need.")
                values = []
                for cell in cells:
                    if cell.data_type == "f":
                        raise ImportParsingError(f"Row {number}: formulas are not accepted. Paste values into an import copy first.")
                    if cell.data_type == "e":
                        raise ImportParsingError(f"Row {number}: spreadsheet error cell. Correct the source before importing.")
                    values.append(cell.value)
                yield number, values
        warnings = []
        if sheet is None and len(names) > 1:
            warnings.append(f"Selected the first nonempty worksheet, '{chosen.title}'. Only this worksheet is included; choose another sheet to preview it.")
        return _build_preview(records(), sheet_names=names, selected_sheet=chosen.title, warnings=warnings)
    except ImportParsingError:
        raise
    except Exception as exc:
        raise ImportParsingError("Could not read this XLSX workbook. It may be malformed or encrypted; export an unencrypted XLSX or CSV copy.") from exc
    finally:
        if workbook is not None:
            workbook.close()


def _reject_xls_formulas(book, sheet_index):
    """xlrd exposes cached formula results; inspect BIFF before trusting them."""
    memory = getattr(book, "mem", None)
    positions = getattr(book, "_sh_abs_posn", None)
    if memory is None or positions is None or sheet_index >= len(positions):
        raise ImportParsingError("This older XLS format cannot be safely checked for formulas. Export an XLSX or CSV containing values only.")
    offset = positions[sheet_index]
    while offset + 4 <= len(memory):
        opcode, length = struct.unpack_from("<HH", memory, offset)
        offset += 4
        if offset + length > len(memory):
            raise ImportParsingError("The XLS contains a truncated worksheet. Export a new workbook.")
        if opcode in {0x0006, 0x0206, 0x0406, 0x0221, 0x04BC}:
            raise ImportParsingError("The selected XLS sheet contains formulas. Paste values into an import copy first.")
        if opcode == 0x000A:  # End of worksheet substream.
            return
        offset += length
    raise ImportParsingError("The XLS worksheet is incomplete. Export a new workbook.")


def _read_xls(content, sheet):
    import xlrd
    book = None
    try:
        book = xlrd.open_workbook(file_contents=content, on_demand=True, ragged_rows=True)
        names = book.sheet_names()
        if sheet is not None and sheet not in names:
            raise ImportParsingError("The selected worksheet does not exist. Choose a worksheet listed in the preview.")
        chosen = None
        for index in ([names.index(sheet)] if sheet is not None else range(len(names))):
            _reject_xls_formulas(book, index)
            candidate = book.sheet_by_index(index)
            if candidate.ncols > MAX_COLUMNS or candidate.nrows > MAX_SCANNED_ROWS:
                raise ImportParsingError("The XLS used range is too large. Keep at most 40 columns and 2,000 data rows.")
            if any(any(str(value).strip() for value in candidate.row_values(row)) for row in range(candidate.nrows)):
                chosen = candidate
                break
        if chosen is None:
            raise ImportParsingError("The selected workbook or sheet is empty. Add headers and data rows.")

        def records():
            for row in range(chosen.nrows):
                values = []
                for cell in chosen.row(row):
                    if cell.ctype == xlrd.XL_CELL_ERROR:
                        raise ImportParsingError(f"Row {row + 1}: spreadsheet error cell. Correct it before importing.")
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        values.append(xlrd.xldate_as_datetime(cell.value, book.datemode))
                    elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                        values.append(bool(cell.value))
                    else:
                        values.append(cell.value)
                yield row + 1, values
        warnings = []
        if sheet is None and len(names) > 1:
            warnings.append(f"Selected the first nonempty worksheet, '{chosen.name}'. Only this worksheet is included; choose another sheet to preview it.")
        return _build_preview(records(), sheet_names=names, selected_sheet=chosen.name, warnings=warnings)
    except ImportParsingError:
        raise
    except Exception as exc:
        raise ImportParsingError("Could not read this XLS workbook. It may be encrypted, malformed, or in an unsupported older format. Export an unencrypted XLSX or CSV copy.") from exc
    finally:
        if book is not None:
            book.release_resources()


def _delimited_pdf_rows(text, page_number):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for delimiter in ("\t", "|", ";", ",", "spaces"):
        try:
            if delimiter == "spaces":
                rows = [re.split(r"\s{2,}", line) for line in lines]
            else:
                rows = list(csv.reader(lines, delimiter=delimiter, strict=True))
            if not rows or len(rows[0]) < 2 or any(len(row) != len(rows[0]) for row in rows):
                continue
            recognized = _suggest_mapping([cell.strip() for cell in rows[0]])
            if len(recognized) >= 2 and ({"medicine_name", "quantity"} & recognized.keys()):
                return rows
        except csv.Error:
            continue
    raise ImportParsingError(f"PDF page {page_number} has no reliably readable table. Upload the original CSV/XLSX, or a PDF with repeated column headers and consistently delimited rows. Scanned/image PDFs require OCR, which is not supported.")


def _read_pdf(content):
    import pdfplumber
    records, expected_header = [], None
    fallback = False
    skipped_blank_pages = 0
    try:
        with pdfplumber.open(io.BytesIO(content)) as document:
            if getattr(document.doc, "encryption", None):
                raise ImportParsingError("Encrypted PDFs are not supported. Upload an unencrypted PDF or the original spreadsheet.")
            if len(document.pages) > MAX_PDF_PAGES:
                raise ImportParsingError(f"PDFs are limited to {MAX_PDF_PAGES} pages. Split the document or use CSV/XLSX.")
            if not document.pages:
                raise ImportParsingError("The PDF has no pages.")
            for page_number, page in enumerate(document.pages, start=1):
                tables = page.extract_tables()
                if not tables:
                    text = page.extract_text() or ""
                    if not text.strip() and not page.images:
                        skipped_blank_pages += 1
                        continue
                    tables = [_delimited_pdf_rows(text, page_number)]
                    fallback = True
                for table in tables:
                    nonblank = [row for row in table if any(str(value or "").strip() for value in row)]
                    if not nonblank or len(nonblank[0]) < 2:
                        raise ImportParsingError(f"PDF page {page_number} contains an incompatible table. Export one consistently headed table to CSV/XLSX.")
                    header = [_text(value, len(records) + 1) for value in nonblank[0]]
                    normalized = [_header_key(value) for value in header]
                    if expected_header is None:
                        expected_header = normalized
                    elif normalized != expected_header:
                        raise ImportParsingError(f"PDF page {page_number} has different or missing column headers. No table was omitted; export consistent tables as CSV/XLSX.")
                    for values in table:
                        records.append((len(records) + 1, values))
                        if len(records) > MAX_SCANNED_ROWS:
                            raise ImportParsingError("The PDF contains too many table rows. Split it into files of at most 2,000 data rows.")
        warnings = ["PDF row numbers refer to the combined table rows across pages. Review the preview against the source.",
                    "Only detected tables are treated as transactions; surrounding PDF text is not imported."]
        if fallback:
            warnings.append("Some PDF pages used consistently delimited text instead of table borders. Verify every preview row.")
        if skipped_blank_pages:
            warnings.append(f"Skipped {skipped_blank_pages} blank PDF page(s).")
        return _build_preview(records, warnings=warnings)
    except ImportParsingError:
        raise
    except Exception as exc:
        raise ImportParsingError("Could not read the PDF. It may be encrypted or malformed. Upload an unencrypted PDF with selectable tables, or the original CSV/XLSX file.") from exc


def parse_file(filename, content, sheet=None):
    """Return a bounded preview; all errors are actionable ValueError subclasses."""
    if not isinstance(content, (bytes, bytearray)) or not content:
        raise ImportParsingError("The uploaded file is empty or unreadable.")
    if len(content) > MAX_FILE_BYTES:
        raise ImportParsingError("Files are limited to 10 MB. Split this file before uploading.")
    extension = Path(str(filename or "")).suffix.lower()
    if extension not in {".csv", ".xlsx", ".xls", ".pdf"}:
        raise ImportParsingError("Choose a CSV, XLSX, XLS, or readable table PDF file.")
    if sheet is not None and extension not in {".xlsx", ".xls"}:
        raise ImportParsingError("Worksheet selection applies only to XLSX and XLS files.")
    try:
        if extension == ".csv":
            return _build_preview(_csv_records(_decode_csv(content)))
        if extension == ".xlsx":
            return _read_xlsx(content, sheet)
        if extension == ".xls":
            return _read_xls(content, sheet)
        return _read_pdf(content)
    except ImportError as exc:
        raise ImportParsingError("The server is missing this file reader. Install the project import dependencies and restart the backend.") from exc


_NUMERIC = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\Z")
_KINDS = {
    "opening": "opening", "opening balance": "opening", "opening stock": "opening",
    "purchase": "purchase", "purchases": "purchase", "stock in": "purchase", "receipt": "purchase",
    "sale": "sale", "sales": "sale", "stock out": "sale",
}


def _decimal(value, label):
    if not _NUMERIC.fullmatch(value):
        raise ValueError(f"{label} must be a number without currency symbols or grouping separators.")
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"{label} is not a valid number.") from exc
    if not number.is_finite():
        raise ValueError(f"{label} must be finite.")
    return number


def _integer(value, label, minimum):
    number = _decimal(value, label)
    if number < minimum or number > 1000000 or number != number.to_integral_value():
        raise ValueError(f"{label} must be a whole number from {minimum:,} to 1,000,000.")
    return int(number)


def _money(value, label):
    number = _decimal(value, label)
    if number < 0 or number > Decimal("99999999.99") or number.as_tuple().exponent < -2:
        raise ValueError(f"{label} must be between 0 and 99,999,999.99 with at most two decimal places.")
    return format(number.quantize(Decimal("0.01")), "f")


def _date(value, label, date_format):
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return date.fromisoformat(value)
        if re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", value):
            return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
        order = {"YMD": (0, 1, 2), "DMY": (2, 1, 0), "MDY": (2, 0, 1)}[date_format]
        parts = re.split(r"[/.-]", value)
        if len(parts) != 3 or not all(part.isdigit() for part in parts) or len(parts[order[0]]) != 4:
            raise ValueError()
        return date(*(int(parts[index]) for index in order))
    except (ValueError, OverflowError) as exc:
        raise ValueError(f"{label} must be a valid {date_format} date with a four-digit year, or ISO YYYY-MM-DD. Change the selected date format if needed.") from exc


def normalize_rows(parsed, mapping, default_kind, date_format, today):
    """Validate mapped rows without guessing dates or mutating any database state.

    Opening rows describe stock before the imported history, never a current
    snapshot to add on top of that same history. The service checks ordering.
    """
    if default_kind not in {"mixed", "opening", "purchase", "sale"}:
        raise ImportParsingError("Choose mixed, opening, purchase, or sale as the import type.")
    if date_format not in {"YMD", "DMY", "MDY"}:
        raise ImportParsingError("Choose an explicit YMD, DMY, or MDY date format. Dates are never guessed.")
    if isinstance(today, datetime):
        today = today.date()
    elif isinstance(today, str):
        today = date.fromisoformat(today)
    if not isinstance(today, date):
        raise ImportParsingError("The import needs the database's current date for transaction validation.")
    if not isinstance(mapping, dict) or any(key not in CANONICAL_FIELDS for key in mapping):
        raise ImportParsingError("The column mapping contains an unsupported field.")
    headers = parsed.get("headers", [])
    indices = {}
    for field, header in mapping.items():
        if header is None or header == "":
            continue
        if not isinstance(header, str) or header not in headers:
            raise ImportParsingError(f"Mapping for {field} does not match a preview header. Select an exact column name.")
        indices[field] = headers.index(header)
    source_rows, numbers = parsed.get("rows", []), parsed.get("row_numbers", [])
    if len(source_rows) != len(numbers) or len(source_rows) > MAX_ROWS:
        raise ImportParsingError("The preview row numbers are invalid or the file exceeds 2,000 rows. Upload it again.")
    results, errors = [], []
    lengths = {"medicine_name": 150, "batch_number": 50, "reference": 100,
               "supplier_name": 150, "category": 100, "generic_name": 150, "manufacturer": 150}
    for source, number in zip(source_rows, numbers):
        try:
            values = {field: (_text(source[index], number) or None) for field, index in indices.items()}
            row = {field: values.get(field) for field in CANONICAL_FIELDS}
            row["row_number"] = number
            kind = _KINDS.get(_header_key(row["kind"])) if row["kind"] else None
            if row["kind"] and kind is None:
                raise ValueError("Type must be opening, purchase, or sale. Returns and negative adjustments are not supported.")
            row["kind"] = kind or (None if default_kind == "mixed" else default_kind)
            if row["kind"] is None:
                raise ValueError("Map a transaction type for mixed imports, or select one import type for all rows.")
            for field, label in (("date", "Transaction date"), ("medicine_name", "Medicine name"),
                                 ("batch_number", "Batch number"), ("quantity", "Quantity")):
                if row[field] is None:
                    raise ValueError(f"{label} is required. Map its column and supply a value.")
            if row["kind"] in {"sale", "purchase"} and not row["reference"]:
                raise ValueError("A reference or invoice number is required for each sale or purchase.")
            for field, maximum in lengths.items():
                if row[field] and len(row[field]) > maximum:
                    raise ValueError(f"{field.replace('_', ' ').capitalize()} must be at most {maximum} characters.")
            transaction_date = _date(row["date"], "Transaction date", date_format)
            if transaction_date > today:
                raise ValueError("Transaction dates cannot be in the future.")
            row["date"] = transaction_date.isoformat()
            if row["expiry_date"]:
                row["expiry_date"] = _date(row["expiry_date"], "Expiry date", date_format).isoformat()
            row["quantity"] = _integer(row["quantity"], "Quantity", 1)
            if row["reorder_level"] is not None:
                row["reorder_level"] = _integer(row["reorder_level"], "Reorder level", 0)
            for field in ("selling_price", "unit_cost", "unit_price"):
                if row[field] is not None:
                    row[field] = _money(row[field], field.replace("_", " ").capitalize())
            results.append(row)
        except (ValueError, IndexError, TypeError) as exc:
            errors.append({"row": number, "message": str(exc) if not isinstance(exc, IndexError) else "The row does not match the mapped columns. Upload a consistent table."})
    return {"rows": results, "errors": errors}
