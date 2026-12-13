"""Paginated invoices generated locally; no customer data leaves the server."""
from io import BytesIO
from pathlib import Path
from threading import Lock
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

fonts = Path(__file__).parent / 'assets' / 'fonts'
pdfmetrics.registerFont(TTFont('Invoice', str(fonts / 'NotoSansDevanagari-Regular.ttf')))
pdfmetrics.registerFont(TTFont('InvoiceBold', str(fonts / 'NotoSansDevanagari-Bold.ttf')))
_render_lock = Lock()


def invoice_pdf(data):
    # Shaping extends shared font subset maps; serialize document rendering.
    with _render_lock:
        return _render_invoice(data)


def _render_invoice(data):
    stream = BytesIO()
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name='InvoiceBody', fontName='Invoice', fontSize=9, leading=15, spaceAfter=6, shaping=True))
    styles.add(ParagraphStyle(name='InvoiceHeading', fontName='InvoiceBold', fontSize=21, leading=29, spaceAfter=10, shaping=True, textColor=colors.HexColor('#16665a')))
    styles.add(ParagraphStyle(name='InvoiceSmall', fontName='Invoice', fontSize=8, leading=13, spaceAfter=4, shaping=True))
    def p(value, style='InvoiceBody'):
        text = escape('' if value is None else str(value)).replace('\n', '<br/>')
        return Paragraph(text, styles[style])
    def money(value):
        return f'{value:,.2f}'
    purchase = data['kind'] == 'purchases'
    header = data['header']
    pharmacy = data['pharmacy']
    title = 'Purchase record' if purchase else 'Sales invoice'
    document = SimpleDocTemplate(stream, pagesize=A4, rightMargin=36, leftMargin=36, topMargin=36, bottomMargin=42,
                                 title=f'{title} #{data["id"]}', author='PharmaSys')
    story = [p(pharmacy['pharmacy_name'], 'InvoiceHeading'),
             p(', '.join(str(pharmacy[k]) for k in ('address', 'city', 'state') if pharmacy.get(k))),
             p(f'{title} #{data["id"]} | Revision {header["revision"]}'),
             p(f'Date: {header["purchase_date" if purchase else "sale_date"]}')]
    if purchase:
        story += [p(f'Supplier: {header["supplier_name"]}'), p(f'Supplier invoice: {header["invoice_number"]}')]
    story += [p('Currency: INR. Amounts reflect recorded line prices.'), Spacer(1, 10)]
    rows = [[p(x, 'InvoiceSmall') for x in ('Medicine / batch / expiry', 'Qty', 'Returned', 'Unit price', 'Net amount')]]
    for item in data['items']:
        rows.append([p(f'Line {item["item_id"]}: {item["medicine_name"]}\nBatch: {item["batch_number"]}\nExpiry: {item["expiry_date"]}', 'InvoiceSmall'),
                     p(item['quantity'], 'InvoiceSmall'), p(str(item['returned_quantity']), 'InvoiceSmall'),
                     p(money(item['unit_price']), 'InvoiceSmall'),
                     p(money((item['quantity']-item['returned_quantity'])*item['unit_price']), 'InvoiceSmall')])
    table = Table(rows, colWidths=[225, 42, 52, 85, 119-36], repeatRows=1, hAlign='LEFT')
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e6f2ef')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f7f9fa')]),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 7),
        ('RIGHTPADDING', (0, 0), (-1, -1), 7), ('TOPPADDING', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8), ('LINEBELOW', (0, 0), (-1, 0), 0.7, colors.HexColor('#16665a')),
    ]))
    story += [table, Spacer(1, 14), p(f'Recorded total: INR {money(data["gross_total"])}'),
              p(f'Return credits: INR {money(data["returned_total"])}'),
              p(f'Net total: INR {money(data["net_total"])}')]
    if data.get('audit'):
        story += [Spacer(1, 10), p('Adjustment history', 'InvoiceHeading')]
        for event in data['audit']:
            story.append(p(f'{event["created_at"]} | {event["action"].title()} | {event["reason"]}', 'InvoiceSmall'))
    for returned in data.get('returns', []):
        treatment = 'restocked' if returned['restock'] else ('sent to supplier' if purchase else 'not restocked')
        story.append(p(f'Return #{returned["return_id"]}: line {returned["item_id"]}, {returned["quantity"]} units, {treatment}.', 'InvoiceSmall'))
    story += [Spacer(1, 12), p('Generated from PharmaSys records. Taxes and customer billing details are not captured by this application.', 'InvoiceSmall')]
    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont('Invoice', 8)
        canvas.setFillColor(colors.HexColor('#62717a'))
        canvas.drawString(36, 23, f'PharmaSys | {title} #{data["id"]}')
        canvas.drawRightString(A4[0]-36, 23, f'Page {doc.page}')
        canvas.restoreState()
    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return stream.getvalue()
