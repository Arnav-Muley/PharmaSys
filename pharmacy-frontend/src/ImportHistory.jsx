import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, downloadFile } from "./api";
import RequestState from "./RequestState";
import useApi from "./useApi";
import "./imports.css";

const FILE_LIMIT = 10 * 1024 * 1024;
const PAGE_SIZE = 25;
const fields = [
  { key: "kind", label: "Record type", hint: "opening, purchase or sale" },
  { key: "date", label: "Record date", required: true, hint: "The actual date of this stock movement" },
  { key: "reference", label: "Reference / invoice", hint: "Your original invoice or record reference" },
  { key: "medicine_name", label: "Medicine name", required: true, hint: "Include strength where needed, e.g. 500 mg" },
  { key: "batch_number", label: "Batch number", required: true, hint: "The batch this quantity belongs to" },
  { key: "quantity", label: "Quantity", required: true, hint: "Number of units for this record" },
  { key: "expiry_date", label: "Expiry date", hint: "Batch expiry, when available in your file" },
  { key: "selling_price", label: "Batch selling price", hint: "Selling price per unit, in rupees" },
  { key: "unit_cost", label: "Purchase unit cost", hint: "Cost per unit on a purchase record" },
  { key: "unit_price", label: "Sale unit price", hint: "Actual price per unit on a sale record" },
  { key: "supplier_name", label: "Supplier name", hint: "Supplier for purchase records" },
  { key: "category", label: "Category", hint: "Optional medicine category" },
  { key: "generic_name", label: "Generic name", hint: "Optional generic medicine name" },
  { key: "manufacturer", label: "Manufacturer", hint: "Optional medicine manufacturer" },
  { key: "reorder_level", label: "Reorder level", hint: "Optional minimum stock threshold" },
];
const kindLabels = { mixed: "Mixed ledger", opening: "Opening stock", purchase: "Purchases", sale: "Sales" };
const templates = [
  { kind: "ledger", name: "Complete ledger", note: "Opening stock, purchases and sales together" },
  { kind: "opening", name: "Opening stock", note: "A starting balance for every batch" },
  { kind: "purchase", name: "Purchase history", note: "Historical receipts from suppliers" },
  { kind: "sale", name: "Sales history", note: "Historical sales and their quantities" },
];
const number = (value) => Number(value || 0).toLocaleString("en-IN");
const rowNumber = (row, index) => row.row_number ?? row.row ?? index + 2;
const displayCell = (value) => value === null || value === undefined || value === "" ? "—" : String(value);
const formatTimestamp = (value) => {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString("en-IN", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
};

function Pagination({ page, count, onChange, label, size = PAGE_SIZE, disabled = false }) {
  const pages = Math.max(1, Math.ceil(count / size));
  if (count <= size) return <p className="result-count">{number(count)} {label}</p>;
  return <div className="import-pagination">
    <p className="muted" aria-live="polite">{number((page - 1) * size + 1)}–{number(Math.min(page * size, count))} of {number(count)} {label}</p>
    <div className="button-row"><button type="button" className="secondary-button" disabled={disabled || page <= 1} onClick={() => onChange(page - 1)}>Previous</button><span className="muted">Page {page} of {pages}</span><button type="button" className="secondary-button" disabled={disabled || page >= pages} onClick={() => onChange(page + 1)}>Next</button></div>
  </div>;
}

function ImportTotals({ data, completed = false }) {
  const items = [
    [completed ? "Rows imported" : "New rows", completed ? data.imported_rows : data.new_rows],
    [completed ? "Duplicates skipped" : "Duplicates to skip", completed ? data.skipped_rows : data.duplicate_rows],
    ["New medicines", completed ? data.medicines_created : data.new_medicines],
    ["New batches", completed ? data.batches_created : data.new_batches],
    ["New suppliers", completed ? data.suppliers_created : data.new_suppliers],
    ["Opening units", data.opening_units],
    ["Purchased units", data.purchased_units],
    ["Sold units", data.sold_units],
  ];
  return <dl className="import-totals">{items.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{number(value)}</dd></div>)}</dl>;
}

function FileSample({ upload }) {
  return <details className="import-source" open>
    <summary>Source sample · {upload.sample_rows.length} of {number(upload.row_count)} parsed rows</summary>
    <p className="muted">Check that each heading and value was read correctly. The review step shows every parsed record.</p>
    <div className="table-wrap"><table className="data-table" aria-label="Parsed source sample"><thead><tr>{upload.headers.map((header, index) => <th key={`${index}-${header}`} scope="col">{header}</th>)}</tr></thead><tbody>{upload.sample_rows.map((row, index) => <tr key={index}>{upload.headers.map((header, column) => <td key={`${column}-${header}`}>{displayCell(row[column])}</td>)}</tr>)}</tbody></table></div>
  </details>;
}

export default function ImportHistory() {
  const history = useApi("/imports", []);
  const request = useRef(null);
  const requestInFlight = useRef(false);
  const downloadInFlight = useRef(false);
  const stepHeading = useRef(null);
  const [file, setFile] = useState(null);
  const [upload, setUpload] = useState(null);
  const [mapping, setMapping] = useState({});
  const [defaultKind, setDefaultKind] = useState("mixed");
  const [dateFormat, setDateFormat] = useState("DMY");
  const [preview, setPreview] = useState(null);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState(null);
  const [downloading, setDownloading] = useState("");
  const [downloadError, setDownloadError] = useState(null);
  const [page, setPage] = useState(1);
  const [historyPage, setHistoryPage] = useState(1);
  const step = result ? 4 : preview ? 3 : upload ? 2 : 1;

  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => { if (step > 1) stepHeading.current?.focus(); }, [step]);

  function reset() {
    if (requestInFlight.current) return;
    setFile(null); setUpload(null); setMapping({}); setPreview(null); setResult(null);
    setError(null); setPage(1); setDefaultKind("mixed"); setDateFormat("DMY");
  }

  function selectFile(event) {
    const selected = event.target.files?.[0] || null;
    setError(null);
    if (selected && !/\.(xlsx|xls|csv|pdf)$/i.test(selected.name)) {
      setFile(null); setError(new Error("Choose an Excel workbook (.xlsx or .xls), CSV, or PDF file.")); return;
    }
    if (selected && selected.size > FILE_LIMIT) {
      setFile(null); setError(new Error("This file is larger than 10 MB. Export a smaller date range or split the file, keeping its column headings.")); return;
    }
    if (selected && selected.size === 0) {
      setFile(null); setError(new Error("This file is empty. Choose a file that contains your pharmacy records.")); return;
    }
    setFile(selected);
  }

  async function uploadFile(sheet = "") {
    if (!file || requestInFlight.current) return;
    requestInFlight.current = true;
    const controller = new AbortController(); request.current = controller;
    setBusy("upload"); setError(null);
    try {
      const body = new FormData();
      body.append("file", file);
      if (sheet) body.append("sheet", sheet);
      const received = await api("/imports/upload", { method: "POST", body, signal: controller.signal });
      if (controller.signal.aborted) return;
      if (!received?.upload_id || !Array.isArray(received.headers) || !Array.isArray(received.sample_rows)) throw new Error("The file response could not be read. Please upload the file again.");
      setUpload(received);
      setMapping(Object.fromEntries(fields.map(({ key }) => [key, received.headers.includes(received.suggested_mapping?.[key]) ? received.suggested_mapping[key] : ""])));
      setPreview(null); setResult(null); setPage(1); history.reload();
    } catch (failure) { if (!controller.signal.aborted) setError(failure); }
    finally { requestInFlight.current = false; if (!controller.signal.aborted) setBusy(""); }
  }

  async function reviewFile(event) {
    event.preventDefault();
    if (requestInFlight.current) return;
    const missing = fields.filter((field) => (field.required || (field.key === "kind" && defaultKind === "mixed")) && !mapping[field.key]);
    if (missing.length) { setError(new Error(`Match these fields before reviewing: ${missing.map((field) => field.label).join(", ")}.`)); return; }
    requestInFlight.current = true;
    const controller = new AbortController(); request.current = controller;
    setBusy("preview"); setError(null);
    try {
      const received = await api(`/imports/${upload.upload_id}/preview`, { method: "POST", body: { mapping: Object.fromEntries(Object.entries(mapping).filter(([, value]) => value)), default_kind: defaultKind, date_format: dateFormat }, signal: controller.signal });
      if (controller.signal.aborted) return;
      if (!Array.isArray(received?.rows) || !Array.isArray(received?.errors) || !received?.summary) throw new Error("The review response could not be read. Please generate the preview again.");
      setPreview(received); setPage(1); history.reload();
    } catch (failure) { if (!controller.signal.aborted) setError(failure); }
    finally { requestInFlight.current = false; if (!controller.signal.aborted) setBusy(""); }
  }

  async function commitFile() {
    if (requestInFlight.current || !preview?.review_id || preview.errors.length || result) return;
    requestInFlight.current = true;
    const controller = new AbortController(); request.current = controller;
    setBusy("commit"); setError(null);
    try {
      const received = await api(`/imports/${upload.upload_id}/commit`, { method: "POST", body: { review_id: preview.review_id }, signal: controller.signal });
      if (controller.signal.aborted) return;
      if (received?.imported_rows === undefined) throw new Error("The server did not return an import summary. Check import history below, or retry this same review.");
      setResult(received); history.reload();
    } catch (failure) { if (!controller.signal.aborted) { setError(failure); history.reload(); } }
    finally { requestInFlight.current = false; if (!controller.signal.aborted) setBusy(""); }
  }

  async function getTemplate(kind) {
    if (downloadInFlight.current) return;
    downloadInFlight.current = true; setDownloading(kind); setDownloadError(null);
    try { await downloadFile(`/imports/template?kind=${kind}`, `pharmasys-${kind}-template.csv`); }
    catch (failure) { setDownloadError(failure); }
    finally { downloadInFlight.current = false; setDownloading(""); }
  }

  const pages = Math.max(1, Math.ceil((preview?.rows.length || 0) / PAGE_SIZE));
  const currentPage = Math.min(page, pages);
  const rows = preview?.rows.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE) || [];
  const duplicates = new Set((preview?.duplicates || []).map(String));
  const errorRows = new Set((preview?.errors || []).map((item) => String(item.row)));
  const historyPages = Math.max(1, Math.ceil(history.data.length / 10));
  const currentHistoryPage = Math.min(historyPage, historyPages);
  const recentImports = history.data.slice((currentHistoryPage - 1) * 10, currentHistoryPage * 10);
  const canCommit = Boolean(preview?.review_id) && !preview.errors.length && !busy;

  return <div className="import-page">
    <header className="page-header"><div><p className="eyebrow">BRING YOUR HISTORY WITH YOU</p><h1>Import pharmacy records</h1><p>Turn your existing spreadsheets and reports into stock records and better demand forecasts.</p></div><a className="secondary-button" href="#import-templates">Download a template ↓</a></header>
    <ol className="import-steps" aria-label="Import progress">{["Choose a file", "Match columns", "Review & import"].map((label, index) => <li key={label} className={step > index + 1 ? "is-complete" : step === index + 1 ? "is-current" : ""} aria-current={step === index + 1 ? "step" : undefined}><span aria-hidden="true">{step > index + 1 ? "✓" : index + 1}</span><strong>{label}</strong></li>)}</ol>

    {step === 1 && <section className="section import-upload-section" aria-labelledby="import-upload-title">
      <div className="section-header"><div><h2 id="import-upload-title">Start with your records</h2><p>Upload one file, choose its worksheet, and check every row before saving.</p></div><span className="badge neutral">Excel · CSV · PDF</span></div>
      <div className="import-upload-layout"><form onSubmit={(event) => { event.preventDefault(); uploadFile(); }} className="import-upload-box">
        <span className="import-upload-mark" aria-hidden="true">↑</span><h3>A fresh start, with your history intact</h3><p>Select a workbook, CSV export, or a PDF with a readable table.</p>
        <label htmlFor="history-file" className="import-file-label">Choose your records file</label><input id="history-file" type="file" accept=".xlsx,.xls,.csv,.pdf" onChange={selectFile} disabled={Boolean(busy)} aria-describedby="import-file-help" />
        <p id="import-file-help" className="muted">Maximum 10 MB, 2,000 rows and 40 columns; PDFs up to 25 pages. Column headings should appear above your records.</p>
        {file && <p className="import-selected-file"><strong>{file.name}</strong><span>{(file.size / 1024 / 1024).toFixed(2)} MB</span></p>}
        <button type="submit" className="primary-button" disabled={!file || Boolean(busy)}>{busy === "upload" ? "Reading your file…" : "Upload & match columns →"}</button>
      </form><aside className="import-guidance"><p className="eyebrow">A GOOD IMPORT STARTS HERE</p><h3>Keep the stock story complete</h3><ul><li><strong>Opening stock</strong> is the balance before the history you import. It is not today’s closing balance.</li><li><strong>Sales need stock to sell.</strong> Include earlier opening balances or purchases so historical sales can be checked.</li><li><strong>PDFs need selectable text and tables.</strong> For scanned reports, export the original Excel file or run OCR first.</li><li>Use medicine and stock records. No customer or patient details are needed.</li></ul><p className="notice">Stock is never guessed. Any missing information or invalid rows must be resolved in the preview.</p></aside></div>
      {busy === "upload" && <p className="loading-message" role="status">Reading the file and checking its structure…</p>}
      {error && <RequestState error={error} />}
    </section>}

    {upload && step < 4 && <section className="section import-file-overview">
      <div><p className="eyebrow">SELECTED SOURCE</p><h2>{upload.filename}</h2><p className="muted">{number(upload.row_count)} parsed rows{upload.selected_sheet ? ` · Worksheet: ${upload.selected_sheet}` : ""}</p></div><button type="button" className="secondary-button" disabled={Boolean(busy)} onClick={reset}>Choose another file</button>
      {upload.warnings?.length > 0 && <div className="notice import-full-width"><strong>Check these source notes</strong><ul>{upload.warnings.map((warning, index) => <li key={index}>{typeof warning === "string" ? warning : warning.message || String(warning)}</li>)}</ul></div>}
    </section>}

    {step === 2 && <section className="section" aria-labelledby="import-map-title">
      <div className="section-header"><div><h2 ref={stepHeading} tabIndex={-1} id="import-map-title">Match your columns</h2><p>Check the suggested matches. Leave fields unused if the information is not in your file.</p></div><span className="badge neutral">Step 2 of 3</span></div>
      {upload.sheet_names?.length > 1 && <div className="field import-sheet-field"><label htmlFor="import-sheet">Worksheet to import</label><select id="import-sheet" value={upload.selected_sheet || ""} disabled={Boolean(busy)} onChange={(event) => uploadFile(event.target.value)}>{upload.sheet_names.map((sheet) => <option key={sheet} value={sheet}>{sheet}</option>)}</select><small className="muted">Only this worksheet is included. Changing it reloads the sample and column matches.</small></div>}
      {busy === "upload" && <p role="status" className="loading-message">Reading the selected worksheet…</p>}
      <FileSample upload={upload} />
      <form onSubmit={reviewFile}>
        <div className="form-grid import-settings"><div className="field"><label htmlFor="import-kind">What does this file contain?</label><select id="import-kind" disabled={Boolean(busy)} value={defaultKind} onChange={(event) => { setDefaultKind(event.target.value); setError(null); }}>{Object.entries(kindLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select><small className="muted">Mixed ledgers need a record type column. Choose a single type when every row has that type.</small></div><div className="field"><label htmlFor="import-date-format">Date order in your file</label><select id="import-date-format" disabled={Boolean(busy)} value={dateFormat} onChange={(event) => { setDateFormat(event.target.value); setError(null); }}><option value="DMY">Day / month / year (31/12/2025)</option><option value="MDY">Month / day / year (12/31/2025)</option><option value="YMD">Year / month / day (2025-12-31)</option></select><small className="muted">Choose explicitly for dates such as 04/05/2025, then check the interpreted dates in the preview.</small></div></div>
        <div className="notice"><strong>Start from an earlier balance.</strong> Opening rows represent stock before your imported history. Historical sales need earlier opening stock or purchases; the import will not invent missing inventory.</div>
        <div className="import-mapping-grid">{fields.map((field) => {
          const required = field.required || (field.key === "kind" && defaultKind === "mixed");
          const sampleIndex = upload.headers.indexOf(mapping[field.key]);
          const example = sampleIndex >= 0 ? upload.sample_rows.find((row) => row[sampleIndex] !== "" && row[sampleIndex] != null)?.[sampleIndex] : null;
          return <div className={`field import-mapping-field ${mapping[field.key] ? "is-mapped" : ""}`} key={field.key}><label htmlFor={`map-${field.key}`}>{field.label}{required && <span className="import-required"> *</span>}</label><small className="muted" id={`map-${field.key}-hint`}>{field.hint}</small><select id={`map-${field.key}`} aria-describedby={`map-${field.key}-hint map-${field.key}-example`} value={mapping[field.key] || ""} required={required} disabled={Boolean(busy)} onChange={(event) => { setMapping({ ...mapping, [field.key]: event.target.value }); setError(null); }}><option value="">{required ? "Choose a source column" : "Leave unused / ignore"}</option>{upload.headers.map((header) => <option key={header} value={header}>{header}</option>)}</select><small className="import-example" id={`map-${field.key}-example`}>{example == null ? "No source column selected" : <>Example: <span>{String(example)}</span></>}</small></div>;
        })}</div>
        <p className="muted">* Required match. Preview validates any additional dates, prices or suppliers needed by individual records. Source columns left unused are ignored.</p>
        {busy === "preview" && <p className="loading-message" role="status">Checking dates, duplicates and historical stock balances…</p>}
        {error && <RequestState error={error} />}
        <div className="form-actions"><button type="button" className="secondary-button" disabled={Boolean(busy)} onClick={reset}>Back to file</button><button className="primary-button" type="submit" disabled={Boolean(busy)}>{busy === "preview" ? "Validating records…" : "Generate preview →"}</button></div>
      </form>
    </section>}

    {step === 3 && <section className="section" aria-labelledby="import-review-title">
      <div className="section-header"><div><h2 id="import-review-title" ref={stepHeading} tabIndex={-1}>Review before importing</h2><p>{kindLabels[defaultKind]} · Date order: {dateFormat} · {number(preview.summary.total_rows)} source rows</p></div><span className={`badge ${preview.errors.length ? "danger" : "success"}`}>{preview.errors.length ? "Corrections needed" : "Ready for your review"}</span></div>
      <ImportTotals data={preview.summary} />
      {preview.errors.length > 0 ? <div className="error-message" role="alert"><h3>Resolve these rows before importing</h3><p>No records have been imported. Adjust the column matches or correct your source file and upload it again.</p><div className="table-wrap"><table><thead><tr><th scope="col">Source row</th><th scope="col">What needs attention</th></tr></thead><tbody>{preview.errors.slice(0, 100).map((item, index) => <tr key={index}><td>{item.row ?? "File"}</td><td>{item.message}</td></tr>)}</tbody></table></div>{preview.errors.length > 100 && <p>Showing the first 100 of {number(preview.errors.length)} errors. Correct these and generate a fresh preview.</p>}</div> : <div className="notice"><strong>Your records are ready to review.</strong> Check the interpreted dates, medicines, batches, quantities and prices below. The inventory changes only after you confirm.</div>}
      {Number(preview.summary.duplicate_rows) > 0 && <p className="notice"><strong>{number(preview.summary.duplicate_rows)} duplicate rows will be skipped.</strong> They are marked in the table so you can check what will be included.</p>}
      <div className="section-header import-review-heading"><div><h3>Every parsed record</h3><p>Scroll across for all mapped fields. Dates are shown in year-month-day order; prices are in rupees.</p></div><span className="badge neutral">{number(preview.rows.length)} review rows</span></div>
      {rows.length ? <><div className="table-wrap import-preview-table"><table className="data-table" aria-label="Records prepared for import"><thead><tr><th scope="col">Source row</th><th scope="col">Import status</th>{fields.map((field) => <th scope="col" key={field.key}>{field.label}</th>)}</tr></thead><tbody>{rows.map((row, index) => {
        const sourceRow = rowNumber(row, (currentPage - 1) * PAGE_SIZE + index);
        const duplicate = duplicates.has(String(sourceRow));
        const invalid = errorRows.has(String(sourceRow));
        return <tr key={`${sourceRow}-${index}`}><td>{sourceRow}</td><td><span className={`badge ${invalid ? "danger" : duplicate ? "neutral" : "success"}`}>{invalid ? "Needs correction" : duplicate ? "Skip duplicate" : "New record"}</span></td>{fields.map((field) => <td key={field.key}>{field.key === "kind" ? kindLabels[row[field.key]] || displayCell(row[field.key]) : displayCell(row[field.key])}</td>)}</tr>;
      })}</tbody></table></div><Pagination page={currentPage} count={preview.rows.length} onChange={setPage} label="review rows" disabled={Boolean(busy)} /></> : <div className="empty-state"><h3>No valid records to display yet</h3><p>Correct the errors above and generate a fresh preview.</p></div>}
      {error && <RequestState error={error} />}
      {error && <p className="muted">If a connection was interrupted, check import history below or retry this same review. Retrying a committed review does not import it twice.</p>}
      <div className="import-commit"><div><strong>{preview.errors.length ? "Import is blocked until every error is resolved." : `${number(preview.summary.new_rows)} new rows will be added to your pharmacy.`}</strong><p className="muted">{preview.errors.length ? "Return to column matching, or correct and re-upload your file." : "This records stock movements and creates any new medicines, batches and suppliers shown above."}</p></div><div className="button-row"><button type="button" className="secondary-button" disabled={Boolean(busy)} onClick={() => { setPreview(null); setError(null); setPage(1); }}>Back to matching</button><button type="button" className="primary-button" disabled={!canCommit} onClick={commitFile}>{busy === "commit" ? "Importing records…" : `Confirm import (${number(preview.summary.new_rows)} new rows)`}</button></div></div>
      {busy === "commit" && <p role="status" className="loading-message">Saving this reviewed import. Please wait for the result.</p>}
    </section>}

    {step === 4 && <section className="section import-complete" aria-labelledby="import-complete-title"><span className="import-success-mark" aria-hidden="true">✓</span><p className="eyebrow">YOUR HISTORY IS IN PLACE</p><h2 ref={stepHeading} tabIndex={-1} id="import-complete-title">Import complete</h2><p><strong>{upload.filename}</strong> has been processed. Your stock and sales history now include the imported records.</p><ImportTotals data={result} completed /><div className="button-row"><Link to="/dashboard" className="primary-button">View dashboard →</Link><Link to="/forecast" className="secondary-button">Explore demand forecast</Link><button type="button" className="secondary-button" onClick={reset}>Import another file</button></div></section>}

    <section className="section" id="import-templates" aria-labelledby="import-template-title"><div className="section-header"><div><h2 id="import-template-title">Start with a familiar format</h2><p>Download a CSV template, replace its example rows with your records, and upload the saved file.</p></div><span className="badge neutral">CSV templates</span></div><div className="import-template-grid">{templates.map((template) => <div className="import-template" key={template.kind}><span className="import-template-icon" aria-hidden="true">▤</span><h3>{template.name}</h3><p>{template.note}</p><button type="button" className="secondary-button" aria-label={`Download ${template.name.toLowerCase()} CSV template`} disabled={Boolean(downloading)} onClick={() => getTemplate(template.kind)}>{downloading === template.kind ? "Downloading…" : "Download CSV ↓"}</button></div>)}</div>{downloading && <p className="loading-message" role="status">Preparing the template download…</p>}{downloadError && <RequestState error={downloadError} />}</section>

    <section className="section" aria-labelledby="import-history-title"><div className="section-header"><div><h2 id="import-history-title">Import history</h2><p>A record of the files you have uploaded and the imports you have completed.</p></div><button type="button" className="secondary-button" disabled={history.loading} onClick={history.reload}>Refresh history</button></div><RequestState loading={history.loading} error={history.error} onRetry={history.reload} />{!history.loading && !history.error && (recentImports.length ? <><div className="table-wrap"><table className="data-table"><thead><tr><th scope="col">File</th><th scope="col">Uploaded</th><th scope="col">Status</th><th scope="col">Rows imported</th><th scope="col">Duplicates skipped</th></tr></thead><tbody>{recentImports.map((entry) => <tr key={entry.import_id}><td><span className="cell-primary">{entry.filename}</span>{entry.committed_at && <span className="cell-secondary">Completed {formatTimestamp(entry.committed_at)}</span>}</td><td>{formatTimestamp(entry.created_at)}</td><td><span className={`badge ${entry.status === "committed" ? "success" : entry.status === "failed" ? "danger" : "neutral"}`}>{String(entry.status || "uploaded").replaceAll("_", " ")}</span></td><td>{entry.result?.imported_rows == null ? "—" : number(entry.result.imported_rows)}</td><td>{entry.result?.skipped_rows == null ? "—" : number(entry.result.skipped_rows)}</td></tr>)}</tbody></table></div><Pagination page={currentHistoryPage} count={history.data.length} onChange={setHistoryPage} label="imports" size={10} /></> : <div className="empty-state"><h3>Your first import starts above</h3><p>Completed imports will appear here with their saved row counts.</p></div>)}</section>
  </div>;
}
