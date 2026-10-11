"""Offline reader/normalization checks; no database or network is required."""

from datetime import date, datetime
import io
from pathlib import Path
import struct
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from import_parsing import (ImportParsingError, MAX_FILE_BYTES, MAX_ROWS,
                            _reject_xls_formulas, normalize_rows, parse_file)


TODAY = date(2026, 10, 9)
HEADERS = "Type,Date,Invoice,Medicine,Batch,Qty,Expiry Date,Unit Price,Unit Cost,Selling Price,Supplier\n"
VALID = "sale,2026-10-08,SALE-1,ORS sachet,ORS-01,4,2027-06-01,22.00,,,\n"


def workbook_bytes(sheets):
    import openpyxl
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    for name, rows in sheets:
        sheet = workbook.create_sheet(name)
        for row in rows:
            sheet.append(row)
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def pdf_bytes(pages):
    """Construct tiny genuine PDFs with selectable text and optional table rules."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    page_ids = []
    for rows, bordered in pages:
        page_id = len(objects) + 1
        content_id = page_id + 1
        page_ids.append(page_id)
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>".encode())
        commands = []
        if bordered:
            for x in range(30, 511, 120):
                commands.append(f"{x} 750 m {x} {750 - len(rows) * 30} l S")
            for y in range(750, 750 - (len(rows) + 1) * 30, -30):
                commands.append(f"30 {y} m 510 {y} l S")
        for row_index, row in enumerate(rows):
            for column, text in enumerate(row):
                text = str(text).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                commands.append(f"BT /F1 10 Tf {35 + column * 120} {730 - row_index * 30} Td ({text}) Tj ET")
        stream = "\n".join(commands).encode("ascii")
        objects.append(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
    objects[1] = (f"<< /Type /Pages /Count {len(page_ids)} /Kids [" + " ".join(f"{ident} 0 R" for ident in page_ids) + "] >>").encode()
    result = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, value in enumerate(objects, 1):
        offsets.append(len(result))
        result.extend(f"{number} 0 obj\n".encode() + value + b"\nendobj\n")
    xref = len(result)
    result.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        result.extend(f"{offset:010d} 00000 n \n".encode())
    result.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(result)


class CsvReaderTests(unittest.TestCase):
    def test_utf8_bom_quoted_cells_and_physical_row_numbers(self):
        data = '\ufeffDate,Medicine,Batch,Qty\n2026-10-01,"Cough, relief\nsyrup",B1,2\n\n2026-10-02,ORS,B2,3\n'.encode()
        result = parse_file("file.CSV", data)
        self.assertEqual(result["rows"][0][1], "Cough, relief\nsyrup")
        self.assertEqual(result["row_numbers"], [2, 5])
        self.assertEqual(result["suggested_mapping"]["quantity"], "Qty")
        self.assertTrue(any("blank" in warning for warning in result["warnings"]))

    def test_utf16_and_semicolon(self):
        result = parse_file("file.csv", "Medicine;Qty\nORS;2\n".encode("utf-16"))
        self.assertEqual(result["rows"], [["ORS", "2"]])

    def test_repeated_headers_and_unique_labels(self):
        result = parse_file("file.csv", b"Medicine,Qty,Qty\nORS,2,3\nMedicine,Qty,Qty\nCough,4,5\n")
        self.assertEqual(result["headers"], ["Medicine", "Qty", "Qty (2)"])
        self.assertEqual(result["row_numbers"], [2, 4])
        self.assertEqual(len(result["rows"]), 2)
        self.assertTrue(any("repeated" in warning for warning in result["warnings"]))

    def test_incompatible_row_is_not_dropped(self):
        with self.assertRaisesRegex(ImportParsingError, "Row 3"):
            parse_file("file.csv", b"Medicine,Qty\nORS,2\nA,3,unexpected\n")

    def test_formula_text_rejected(self):
        with self.assertRaisesRegex(ImportParsingError, "formulas"):
            parse_file("file.csv", b"Medicine,Qty\nORS,=SUM(1)\n")

    def test_empty_malformed_unsupported_and_oversize(self):
        for filename, content in (("a.csv", b""), ("a.exe", b"data"),
                                  ("a.csv", b'Date,Qty\n"unterminated,1'),
                                  ("a.csv", b"x" * (MAX_FILE_BYTES + 1))):
            with self.subTest(filename=filename, size=len(content)), self.assertRaises(ImportParsingError):
                parse_file(filename, content)

    def test_limits_are_enforced(self):
        with self.assertRaisesRegex(ImportParsingError, "2,000"):
            parse_file("a.csv", ("Medicine,Qty\n" + "ORS,1\n" * (MAX_ROWS + 1)).encode())
        with self.assertRaisesRegex(ImportParsingError, "40"):
            parse_file("a.csv", (",".join(f"C{i}" for i in range(41)) + "\n" + ",".join("1" for _ in range(41))).encode())


class ExcelReaderTests(unittest.TestCase):
    def test_default_first_nonempty_and_selection(self):
        content = workbook_bytes([("Blank", []), ("Sales", [["Date", "Medicine", "Qty"], [datetime(2026, 10, 8), "ORS", 2]]), ("Other", [["Medicine", "Qty"], ["Vitamin", 3]])])
        result = parse_file("a.xlsx", content)
        self.assertEqual(result["selected_sheet"], "Sales")
        self.assertEqual(result["sheet_names"], ["Blank", "Sales", "Other"])
        self.assertEqual(result["rows"][0], ["2026-10-08T00:00:00", "ORS", "2"])
        self.assertTrue(result["warnings"])
        self.assertEqual(parse_file("a.xlsx", content, sheet="Other")["rows"], [["Vitamin", "3"]])
        with self.assertRaises(ImportParsingError):
            parse_file("a.xlsx", content, sheet="Missing")

    def test_formulas_and_error_cells_rejected(self):
        for value in ("=1+1", "#DIV/0!"):
            with self.subTest(value=value), self.assertRaises(ImportParsingError):
                parse_file("a.xlsx", workbook_bytes([("Sheet1", [["Medicine", "Qty"], ["ORS", value]])]))

    def test_zip_bomb_and_invalid_workbook(self):
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("[Content_Types].xml", "x")
            archive.writestr("xl/workbook.xml", "x")
            archive.writestr("huge.txt", "0" * 1000000)
        with self.assertRaisesRegex(ImportParsingError, "compression ratio"):
            parse_file("a.xlsx", output.getvalue())
        with self.assertRaises(ImportParsingError):
            parse_file("a.xlsx", b"not a workbook")

    def test_untrusted_dimensions_do_not_hide_formula(self):
        original = workbook_bytes([("Sheet1", [["Medicine", "Qty"], ["ORS", "=2+2"]])])
        output = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(original)) as source, zipfile.ZipFile(output, "w") as target:
            for entry in source.infolist():
                content = source.read(entry.filename)
                if entry.filename == "xl/worksheets/sheet1.xml":
                    content = content.replace(b'ref="A1:B2"', b'ref="A1:A1"')
                target.writestr(entry.filename, content)
        with self.assertRaisesRegex(ImportParsingError, "formulas"):
            parse_file("a.xlsx", output.getvalue())

    def test_xls_cached_formula_record_cannot_slip_through(self):
        memory = struct.pack("<HH", 0x0809, 0) + struct.pack("<HH", 0x0006, 0) + struct.pack("<HH", 0x000A, 0)
        with self.assertRaisesRegex(ImportParsingError, "formulas"):
            _reject_xls_formulas(SimpleNamespace(mem=memory, _sh_abs_posn=[0]), 0)
        with self.assertRaisesRegex(ImportParsingError, "truncated"):
            _reject_xls_formulas(SimpleNamespace(mem=struct.pack("<HH", 0x0203, 100), _sh_abs_posn=[0]), 0)


class PdfReaderTests(unittest.TestCase):
    def test_genuine_multipage_tables_skip_repeat_header(self):
        header = ["Medicine", "Batch", "Qty", "Date"]
        content = pdf_bytes([([header, ["ORS", "B1", "2", "2026-10-01"]], True),
                             ([header, ["Vitamin", "B2", "3", "2026-10-02"]], True)])
        result = parse_file("a.pdf", content)
        self.assertEqual(result["headers"], header)
        self.assertEqual(len(result["rows"]), 2)
        self.assertEqual(result["row_numbers"], [2, 4])

    def test_incompatible_second_table_rejects_whole_file(self):
        content = pdf_bytes([([["Medicine", "Batch", "Qty", "Date"], ["ORS", "B1", "2", "2026-10-01"]], True),
                             ([["Different", "Table", "Columns", "Here"], ["x", "y", "z", "w"]], True)])
        with self.assertRaisesRegex(ImportParsingError, "different or missing"):
            parse_file("a.pdf", content)

    def test_delimited_text_only_when_confident(self):
        content = pdf_bytes([([["Medicine,Qty,Batch,Date"], ["ORS,2,B1,2026-10-01"]], False)])
        self.assertEqual(parse_file("a.pdf", content)["rows"], [["ORS", "2", "B1", "2026-10-01"]])
        prose = pdf_bytes([([["This document contains prose without a transaction table."]], False)])
        with self.assertRaisesRegex(ImportParsingError, "no reliably readable table"):
            parse_file("a.pdf", prose)

    def test_scan_encryption_and_page_limit(self):
        from contextlib import nullcontext
        scan = SimpleNamespace(extract_tables=lambda: [], extract_text=lambda: "", images=[{}])
        for document, message in ((SimpleNamespace(doc=SimpleNamespace(encryption=None), pages=[scan]), "OCR"),
                                  (SimpleNamespace(doc=SimpleNamespace(encryption=(1, {})), pages=[]), "Encrypted"),
                                  (SimpleNamespace(doc=SimpleNamespace(encryption=None), pages=[scan] * 26), "25 pages")):
            with self.subTest(message=message), patch("pdfplumber.open", return_value=nullcontext(document)), self.assertRaisesRegex(ImportParsingError, message):
                parse_file("a.pdf", b"placeholder")


class NormalizationTests(unittest.TestCase):
    def normalize(self, row=VALID, **kwargs):
        parsed = parse_file("a.csv", (HEADERS + row).encode())
        return normalize_rows(parsed, parsed["suggested_mapping"], kwargs.get("kind", "mixed"), kwargs.get("date_format", "YMD"), TODAY)

    def test_valid_row_precision_and_optional_fields(self):
        result = self.normalize()
        self.assertEqual(result["errors"], [])
        row = result["rows"][0]
        self.assertEqual(row["quantity"], 4)
        self.assertEqual(row["unit_price"], "22.00")
        self.assertEqual(row["date"], "2026-10-08")
        self.assertIsNone(row["unit_cost"])
        self.assertEqual(row["row_number"], 2)

    def test_date_order_is_explicit_not_guessed(self):
        row = VALID.replace("2026-10-08", "04/05/2026")
        self.assertEqual(self.normalize(row, date_format="DMY")["rows"][0]["date"], "2026-05-04")
        self.assertEqual(self.normalize(row, date_format="MDY")["rows"][0]["date"], "2026-04-05")
        self.assertTrue(self.normalize(row)["errors"])
        for format_name in ("DMY", "MDY", "YMD"):
            self.assertEqual(self.normalize(date_format=format_name)["rows"][0]["date"], "2026-10-08")

    def test_invalid_dates_future_dates_and_two_digit_years(self):
        for invalid in ("2026-02-30", "2026-10-10", "08/10/26"):
            with self.subTest(invalid=invalid):
                self.assertTrue(self.normalize(VALID.replace("2026-10-08", invalid))["errors"])

    def test_expiry_can_be_past_or_future(self):
        self.assertEqual(self.normalize(VALID.replace("2027-06-01", "2020-01-01"))["errors"], [])

    def test_reference_required_for_purchase_sale_not_opening(self):
        for kind in ("sale", "purchase"):
            result = self.normalize(VALID.replace("sale,", kind + ",").replace("SALE-1", ""))
            self.assertIn("reference", result["errors"][0]["message"])
        self.assertEqual(self.normalize(VALID.replace("sale,", "opening,").replace("SALE-1", ""))["errors"], [])

    def test_quantity_money_and_return_failures_keep_row_number(self):
        invalid_rows = [VALID.replace(",4,", f",{value},") for value in ("0", "-1", "1.5", "1000001", "NaN")]
        invalid_rows += [VALID.replace("22.00", value) for value in ("-0.01", "1.001", "100000000", "Infinity", "₹22")]
        invalid_rows.append(VALID.replace("sale,", "return,"))
        for row in invalid_rows:
            with self.subTest(row=row):
                result = self.normalize(row)
                self.assertEqual(result["rows"], [])
                self.assertEqual(result["errors"][0]["row"], 2)

    def test_default_kind_and_exact_mapping_names(self):
        row = VALID.replace("sale,", ",")
        self.assertEqual(self.normalize(row, kind="sale")["rows"][0]["kind"], "sale")
        self.assertTrue(self.normalize(row)["errors"])
        parsed = parse_file("a.csv", (HEADERS + VALID).encode())
        with self.assertRaises(ImportParsingError):
            normalize_rows(parsed, {"quantity": "qty"}, "sale", "YMD", TODAY)
        with self.assertRaises(ImportParsingError):
            normalize_rows(parsed, parsed["suggested_mapping"], "sale", "auto", TODAY)

    def test_no_silent_loss_of_bad_rows(self):
        result = self.normalize(VALID + VALID.replace(",4,", ",-2,"))
        self.assertEqual(len(result["rows"]), 1)
        self.assertEqual(result["errors"][0]["row"], 3)


if __name__ == "__main__":
    unittest.main()
