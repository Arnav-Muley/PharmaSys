# Importing existing pharmacy records

Open **Import history** in the signed-in pharmacy workspace to bring existing
opening stock, purchase records, and sales into PharmaSys. The import can create
missing medicines, batches, and suppliers after you review the proposed changes.
It uses the same owner boundaries and stock checks as the rest of the application.

## Prepare a supported file

| Format | Requirements |
| --- | --- |
| Excel `.xlsx` or `.xls` | A worksheet with column headings and one record per row. Select the worksheet to import. |
| CSV `.csv` | A consistent table with column headings. The downloadable templates can be edited in Excel. |
| PDF `.pdf` | Searchable, selectable text in a readable table with consistent column headings across pages. |

Each upload is limited to **10 MB, 2,000 data rows, and 40 columns**. PDFs are also
limited to **25 pages**. Split larger exports into smaller files with the same
column headings. Import older stock movements before newer ones when splitting
history across files.

Scanned or image-only PDFs are not supported, and the importer does not run OCR.
Use the original spreadsheet or convert the scan with OCR into a checked table
before uploading. Selectable text alone is not enough if a PDF has no reliably
readable table. Inconsistent or unreadable tables produce an error instead of
silently omitting records.

Use an unencrypted copy containing values, not formulas. Replace spreadsheet
formulas with their results and correct spreadsheet error cells before uploading.
Put the header row above the records and remove report titles or unrelated notes.
Customer and patient information is not needed.

The **Download a template** section provides CSV examples for a complete ledger,
opening stock, purchases, or sales. **Replace the example rows with your own
records** before importing; they are demonstration records, not placeholders that
the importer automatically ignores.

## Get the opening balance right

An opening row is the stock held **before the history being imported**. It is not
a current stock snapshot to add on top of those same historical transactions.
Each batch can have only one opening balance.

For example, suppose a batch started with 100 units, then received 50 units and
sold 30 units:

| Record | Units | Balance afterward |
| --- | ---: | ---: |
| Opening balance before the first transaction | 100 | 100 |
| Purchase | 50 | 150 |
| Sale | 30 | 120 |

Import the opening quantity as **100**, not the final balance of 120. Starting
with 120 and then importing those same movements would incorrectly leave 140.

Sales-only files need sufficient earlier opening stock or purchases already in
PharmaSys. Import those earlier records first, or include them in a mixed ledger.
The importer checks balances in chronological order and never invents stock to
make a sale fit. A later purchase cannot cover an earlier stock shortage.

## Upload, match, review, confirm

1. **Choose a file.** Upload it and inspect the source sample and any parsing
   warnings. This creates an import draft; it does not change catalog or stock.
2. **Choose a worksheet.** For a workbook with multiple sheets, only the selected
   sheet is included. Changing it reloads the sample and suggested column matches.
3. **Select the record type.** Choose a mixed ledger when rows contain different
   types, or opening stock, purchases, or sales for a single-type file. A mapped
   record-type value takes precedence over the single-type default.
4. **Choose the date order.** Select day/month/year, month/day/year, or
   year/month/day. Ambiguous dates such as `04/05/2025` use this explicit choice.
   ISO dates such as `2025-05-04` are accepted. Check the interpreted dates in the
   preview, which displays dates in year-month-day order.
5. **Match columns.** Verify the suggestions rather than assuming similar column
   names have the right meaning. Match each source column to at most one field.
   Leave unrelated columns unused.
6. **Generate the preview.** Inspect the proposed new records, duplicate counts,
   opening/purchase/sale quantities, and row errors. The complete typed preview
   is paginated at 25 rows; scroll horizontally to see all mapped fields.
7. **Correct any errors.** Return to matching for a column or date-order change.
   For incorrect source values, correct the file and upload it again. Every error
   must be resolved before confirmation is enabled.
8. **Confirm the import.** This is the step that saves records. Review the result,
   then open the dashboard or demand forecast. Import history shows completed
   imports and row counts.

Changing the mapping requires a fresh preview. Uploads expire after 24 hours;
upload the file again if its review expires. Unconfirmed drafts do not affect
inventory. The history screen displays the most recent 50 available uploads.

## Columns and record rules

| Field | Meaning / requirement |
| --- | --- |
| `kind` | `opening`, `purchase`, or `sale`. Required for mixed files unless every row is given an applicable single-type default. |
| `date` | Actual stock movement date; required and cannot be in the future. |
| `reference` | Original invoice, receipt, or stable transaction reference. Required for purchases and sales. |
| `medicine_name` | Required medicine name, including strength where needed to distinguish products. |
| `batch_number` | Required batch identifier for that medicine. |
| `quantity` | Required positive whole number of units, up to 1,000,000. |
| `expiry_date` | Needed to establish a new batch; consistent across rows for that batch. |
| `selling_price` | Selling price per unit for a batch. Supply it when creating new batches. |
| `unit_cost` | Cost per unit, required on purchases. Optional on opening balances. |
| `unit_price` | Actual sale price per unit, required on sales. |
| `supplier_name` | Required for purchase records. |
| `category`, `generic_name`, `manufacturer` | Optional medicine information. |
| `reorder_level` | Optional minimum stock threshold; new medicines default to 10 when omitted. |

Prices are non-negative rupee amounts with at most two decimal places. Quantities
are per transaction and batch. Returns, negative adjustments, and replacement of
existing history are not supported by this import workflow.

New batches need an unambiguous expiry date and selling price. A sale cannot be
dated after its batch expiry. Medicine names and batch numbers must identify a
single existing record if they already exist. Conflicting existing catalog or
batch details must be edited separately or left out of the import; imports do
not silently overwrite them.

## References, duplicates, and safe retries

Keep stable references from the source system. Rows from one transaction can
share a reference across different batches; they must agree on the transaction
date and, for purchases, supplier. Use one row per transaction and batch.

Duplicate detection uses record type, reference, and batch within the pharmacy,
then compares the normalized row values. Unchanged repeats within a file or from
a previous import are marked and skipped. The same identity with changed values
is an error, not an update. Renaming the file does not make a duplicate new.
Changing transaction references can make genuinely different records, so do not
change them just to get around a duplicate or conflict message.

An existing manually entered purchase invoice cannot be adopted or overwritten
by importing the same reference. Review the existing transaction instead.

Confirmation rechecks the reviewed records against current database state and
saves the import in one transaction. A failed validation rolls back the entire
import; it does not leave some new stock or catalog records saved. If another
transaction changes the stock between preview and confirmation, correct the
reported issue and create a fresh preview.

If the connection drops during confirmation, refresh import history or retry the
**same review**. A committed review returns its saved result on retry rather than
importing a second time. Successful historical sales feed forecasting through
their original dates; forecasts still use the model's configured history window.
