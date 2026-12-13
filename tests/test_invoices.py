"""Regression for shaped text, voided lines, and paginated invoice totals."""
from decimal import Decimal
from io import BytesIO
import unittest
import pdfplumber
from invoices import invoice_pdf


class InvoiceTests(unittest.TestCase):
    def test_unicode_multi_page_invoice_preserves_zero_and_final_totals(self):
        items = [{'item_id': n+1, 'medicine_name': 'श्री आरोग्य औषध - Long medicine description for invoice layout',
                  'batch_number': f'BATCH-{n+1:04}', 'expiry_date': '2027-12-31',
                  'quantity': 0 if n == 0 else 3, 'returned_quantity': 0, 'unit_price': Decimal('12.50')}
                 for n in range(70)]
        data = {'kind': 'sales', 'id': 123, 'header': {'sale_date': '2026-10-24', 'revision': 1},
                'pharmacy': {'pharmacy_name': 'श्री आरोग्य Pharmacy', 'address': 'पुणे, महाराष्ट्र'},
                'items': items, 'gross_total': Decimal('2587.50'), 'returned_total': Decimal(0),
                'net_total': Decimal('2587.50'), 'audit': [], 'returns': []}
        with pdfplumber.open(BytesIO(invoice_pdf(data))) as pdf:
            self.assertGreater(len(pdf.pages), 1)
            text = '\n'.join(page.extract_text() or '' for page in pdf.pages)
            self.assertIn('BATCH-0070', text)
            self.assertIn('2,587.50', text)
            self.assertIn('0.00', pdf.pages[0].extract_text())
            self.assertIn('Page 1', pdf.pages[0].extract_text())


if __name__ == '__main__':
    unittest.main()
