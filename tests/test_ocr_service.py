import io
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ocr_service as ocr


def tsv(*lines):
    # Words are (x, text[, confidence]); each physical row is 30 pixels apart.
    rows = ["level\tleft\ttop\theight\tconf\ttext"]
    for i, words in enumerate(lines):
        for x, word, *confidence in words:
            rows.append(f"5\t{x}\t{i * 30}\t16\t{confidence[0] if confidence else 95}\t{word}")
    return "\n".join(rows)


def image_bytes(image_format):
    output = io.BytesIO()
    Image.new("RGB", (20, 20), "white").save(output, format=image_format)
    return output.getvalue()


class InvoicePreviewTests(unittest.TestCase):
    def test_demo_invoice_with_installed_engine(self):
        try:
            ocr._tesseract_command()
        except ocr.InvoiceScanError:
            self.skipTest("Install Tesseract to exercise the sample invoice end to end.")
        demo = Path(__file__).resolve().parents[1] / "docs" / "sample-purchase-invoice.png"
        preview = ocr.extract_purchase_preview(demo.read_bytes())
        self.assertEqual(preview["invoice_number"], "DEMO-248")
        self.assertEqual(preview["supplier_name"], "Demo Healthcare Distributors")
        self.assertEqual([(item["quantity"], item["unit_cost"]) for item in preview["items"]],
                         [("12", "15.00"), ("4", "60.00")])

    def test_metadata_columns_missing_cells_and_uncertain_words(self):
        preview = ocr._parse_tsv(tsv(
            [(0, "Supplier:"), (55, "Acme"), (100, "Pharma")],
            [(0, "Bill"), (30, "No:"), (60, "A-75"), (270, "Date:"), (340, "15/03/2026")],
            [(0, "Medicine"), (250, "Batch"), (310, "Expiry"), (390, "Qty"), (460, "Unit"), (510, "cost"), (610, "Amount")],
            [(0, "ORS"), (55, "Sachet"), (250, "AB1", 55), (310, "08/2029"), (390, "12"), (460, "15.00"), (610, "180.00")],
            [(0, "Sample"), (250, "AX3"), (310, "2028-03-06"), (460, "INR"), (510, "1,000.25"), (610, "6,001.50")],
            [(0, "Total"), (610, "6,181.50")],
        ))
        self.assertEqual(preview["supplier_name"], "Acme Pharma")
        self.assertEqual(preview["invoice_number"], "A-75")
        self.assertEqual(preview["invoice_date"], "2026-03-15")
        self.assertEqual(len(preview["items"]), 2)
        first, second = preview["items"]
        self.assertEqual(first, dict(medicine_name="ORS Sachet", batch_number="AB1", quantity="12",
                                     expiry_date="08/2029", unit_cost="15.00", uncertain_fields=["batch_number"]))
        self.assertEqual(second["quantity"], "")
        self.assertEqual(second["uncertain_fields"], ["quantity"])
        self.assertEqual(second["unit_cost"], "1000.25")

    def test_never_guesses_values_from_unlabeled_table_or_total(self):
        document = tsv([(0, "Supplier:"), (80, "Acme")], [(0, "Medicine"), (100, "amount")],
                       [(0, "ORS"), (100, "500.00")])
        preview = ocr._parse_tsv(document)
        self.assertEqual(preview["items"], [])
        self.assertTrue(preview["warnings"])

    def test_ambiguous_unit_cost_headers_require_new_image(self):
        document = tsv([(0, "Medicine"), (150, "Qty"), (220, "Cost"), (300, "Rate")],
                       [(0, "ORS"), (150, "6"), (220, "5.00"), (300, "6.50")])
        with self.assertRaisesRegex(ocr.InvoiceScanError, "column labels are repeated"):
            ocr._parse_tsv(document)

    def test_requires_real_supported_image_and_bounds_pixel_count_before_ocr(self):
        for data in (b"garbage", image_bytes("GIF")):
            with self.assertRaises(ocr.InvoiceScanError) as caught:
                ocr.extract_purchase_preview(data)
            self.assertEqual(caught.exception.status_code, 415)
        with patch.object(ocr, "MAX_PIXELS", 64), self.assertRaises(ocr.InvoiceScanError) as caught:
            ocr.extract_purchase_preview(image_bytes("PNG"))
        self.assertEqual(caught.exception.status_code, 413)

    def test_timeout_releases_scanner_and_missing_engine_reports_setup(self):
        data = image_bytes("JPEG")
        with patch.object(ocr, "_tesseract_command", return_value="engine"), patch.object(
                subprocess, "run", side_effect=subprocess.TimeoutExpired("engine", 35)):
            for _ in range(3):
                with self.assertRaisesRegex(ocr.InvoiceScanError, "timed out"):
                    ocr.extract_purchase_preview(data)
        with patch.object(ocr, "_tesseract_command", return_value="absent"), patch.object(
                subprocess, "run", side_effect=FileNotFoundError), self.assertRaises(ocr.InvoiceScanError) as caught:
            ocr.extract_purchase_preview(data)
        self.assertEqual(caught.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
