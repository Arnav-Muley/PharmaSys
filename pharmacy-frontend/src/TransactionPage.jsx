import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "./api";
import useApi from "./useApi";
import RequestState from "./RequestState";
import PurchaseInvoiceScan from "./PurchaseInvoiceScan";

const currency = (value) => new Intl.NumberFormat("en-IN", {
  style: "currency", currency: "INR", maximumFractionDigits: 2,
}).format(value);

const displayDate = (value, includeTime = false) => {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return new Intl.DateTimeFormat("en-IN", {
    day: "numeric", month: "short", year: "numeric",
    ...(includeTime ? { hour: "2-digit", minute: "2-digit" } : {}),
  }).format(date);
};

function todayKey() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

const emptyLine = (id) => ({ id, batch_id: "", quantity: "", price: "" });
const lineTotal = (line) => Math.round(Number(line.price || 0) * 100) * Number(line.quantity || 0) / 100;

export default function TransactionPage({ type, suppliers }) {
  const isPurchase = type === "purchase";
  const title = isPurchase ? "Purchases" : "Sales";
  const endpoint = isPurchase ? "/purchases" : "/sales";
  const history = useApi(endpoint, []);
  const batches = useApi("/batches", []);
  const inventory = useApi("/inventory", []);
  const nextLineId = useRef(2);
  const submitting = useRef(false);
  const [lines, setLines] = useState([emptyLine(1)]);
  const [supplierId, setSupplierId] = useState("");
  const [invoice, setInvoice] = useState("");
  const [scanOpen, setScanOpen] = useState(false);
  const [purchaseDate, setPurchaseDate] = useState(null);
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState(null);
  const [success, setSuccess] = useState("");

  const stockByBatch = new Map(inventory.data.map((item) => [String(item.batch_id), Number(item.current_stock)]));
  const batchById = new Map(batches.data.map((batch) => [String(batch.batch_id), batch]));
  const today = todayKey();
  const expired = (batch) => batch.expiry_date && String(batch.expiry_date).slice(0, 10) < today;
  const saleable = batches.data.filter((batch) => !expired(batch) && (stockByBatch.get(String(batch.batch_id)) || 0) > 0);
  const orderedBatches = [...batches.data].sort((a, b) => String(a.expiry_date).localeCompare(String(b.expiry_date)) || a.medicine_name.localeCompare(b.medicine_name));
  const loading = batches.loading || inventory.loading || (isPurchase && suppliers.loading);
  const loadError = batches.error || inventory.error || (isPurchase && suppliers.error);
  const prerequisitesMissing = !batches.data.length || (isPurchase ? !suppliers.data.length : !saleable.length);
  const total = lines.reduce((sum, line) => sum + lineTotal(line), 0);
  const unitCount = lines.reduce((sum, line) => sum + Number(line.quantity || 0), 0);
  const query = search.trim().toLowerCase();
  const filteredHistory = history.data.filter((entry) => [
    entry.purchase_id, entry.sale_id, entry.invoice_number, entry.supplier_name,
    entry.purchase_date, entry.sale_date, displayDate(entry.purchase_date || entry.sale_date, !isPurchase),
  ].some((value) => String(value ?? "").toLowerCase().includes(query)));
  const pageCount = Math.max(1, Math.ceil(filteredHistory.length / 15));
  const currentPage = Math.min(page, pageCount);
  const visibleHistory = filteredHistory.slice((currentPage - 1) * 15, currentPage * 15);

  function searchHistory(value) {
    setSearch(value);
    setPage(1);
  }

  function reloadData() {
    batches.reload();
    inventory.reload();
    if (isPurchase) suppliers.reload();
  }

  function changeLine(id, field, value) {
    setSaveError(null);
    setSuccess("");
    setLines((current) => current.map((line) => {
      if (line.id !== id) return line;
      if (field === "batch_id" && !isPurchase) {
        const batch = batchById.get(value);
        return { ...line, batch_id: value, price: batch?.selling_price == null ? "" : String(batch.selling_price) };
      }
      return { ...line, [field]: value };
    }));
  }

  function addLine() {
    const line = emptyLine(nextLineId.current++);
    setLines((current) => [...current, line]);
  }

  function applyScan(draft) {
    setSupplierId(draft.supplierId);
    setInvoice(draft.invoice);
    setPurchaseDate(draft.purchaseDate);
    setLines(draft.lines.length ? draft.lines.map(({ batch_id, quantity, price }) => ({
      id: nextLineId.current++, batch_id, quantity, price,
    })) : [emptyLine(nextLineId.current++)]);
    setSaveError(null);
    setSuccess("");
  }

  async function recordTransaction(event) {
    event.preventDefault();
    if (submitting.current) return;
    setSaveError(null);
    setSuccess("");
    const quantities = new Map();
    try {
      if (isPurchase && (!supplierId || !invoice.trim())) throw new Error("Choose a supplier and enter an invoice number.");
      for (const line of lines) {
        const batch = batchById.get(line.batch_id);
        if (!batch) throw new Error("Choose a batch for every item.");
        const quantity = Number(line.quantity);
        const price = Number(line.price);
        if (!Number.isInteger(quantity) || quantity < 1 || quantity > 1000000) throw new Error("Enter a whole-number quantity between 1 and 1,000,000 for every item.");
        if (line.price === "" || !Number.isFinite(price) || price < 0 || price > 99999999.99 || Math.abs(price * 100 - Math.round(price * 100)) > 0.00001) throw new Error("Enter a valid price with at most two decimal places for every item.");
        if (!isPurchase && expired(batch)) throw new Error(`${batch.medicine_name}, batch ${batch.batch_number}, has expired and cannot be sold.`);
        quantities.set(line.batch_id, (quantities.get(line.batch_id) || 0) + quantity);
      }
      if (!isPurchase) {
        for (const [batchId, quantity] of quantities) {
          const available = stockByBatch.get(batchId) || 0;
          if (quantity > available) {
            const batch = batchById.get(batchId);
            throw new Error(`${batch.medicine_name}, batch ${batch.batch_number}, has ${available} units available. Your items use ${quantity} units.`);
          }
        }
      }
      submitting.current = true;
      setSaving(true);
      const result = await api(endpoint, {
        method: "POST",
        body: {
          ...(isPurchase ? { supplier_id: Number(supplierId), invoice_number: invoice.trim() } : {}),
          ...(isPurchase && purchaseDate !== null ? { purchase_date: purchaseDate } : {}),
          items: lines.map((line) => ({
            batch_id: Number(line.batch_id), quantity: Number(line.quantity),
            [isPurchase ? "unit_cost" : "unit_price"]: Number(line.price),
          })),
        },
      });
      setSuccess(`${isPurchase ? "Purchase" : "Sale"} #${isPurchase ? result.purchase_id : result.sale_id} recorded. ${unitCount.toLocaleString("en-IN")} units ${isPurchase ? "added to" : "deducted from"} inventory · ${currency(total)}.`);
      setLines([emptyLine(nextLineId.current++)]);
      setInvoice("");
      setPurchaseDate(null);
      setPage(1);
      history.reload();
      reloadData();
    } catch (error) {
      setSaveError(error);
      if (error.status === 409 && !isPurchase) inventory.reload();
    } finally {
      submitting.current = false;
      setSaving(false);
    }
  }

  return (
    <div>
      <header className="page-header">
        <div>
          <p className="eyebrow">{isPurchase ? "Stock coming in" : "Daily operations"}</p>
          <h1>{title}</h1>
          <p>{isPurchase ? "Receive supplier deliveries and keep every batch accounted for." : "Record a sale with live stock availability at every step."}</p>
        </div>
      </header>

      <div className="stat-grid">
        <div className="stat-card"><span className="muted">Recorded {title.toLowerCase()}</span><strong>{history.loading || history.error ? "—" : history.data.length.toLocaleString("en-IN")}</strong><span className="muted">All time</span></div>
        <div className="stat-card"><span className="muted">{isPurchase ? "Suppliers" : "Batches ready to sell"}</span><strong>{loading || loadError ? "—" : isPurchase ? suppliers.data.length : saleable.length}</strong><span className="muted">{isPurchase ? "Your supplier network" : "In stock and within expiry"}</span></div>
        <div className="stat-card"><span className="muted">This {type}</span><strong>{currency(total)}</strong><span className="muted">{unitCount.toLocaleString("en-IN")} units across {lines.length} {lines.length === 1 ? "item" : "items"}</span></div>
      </div>

      {success && <p className="success-message" role="status">{success}</p>}

      <section className="section">
        <div className="section-header">
          <div><h2>New {type}</h2><p className="muted">{isPurchase ? "Add all items from one supplier invoice." : "Batches are listed in expiry order to help you sell older stock first."}</p></div>
          <div className="button-row">
            {isPurchase && <button type="button" className="secondary-button" disabled={loading || !!loadError || prerequisitesMissing || saving} onClick={() => setScanOpen(true)}>Scan invoice</button>}
            <span className="badge neutral">{lines.length} {lines.length === 1 ? "item" : "items"}</span>
          </div>
        </div>
        {isPurchase && scanOpen && <PurchaseInvoiceScan suppliers={suppliers.data} batches={orderedBatches}
          hasDraft={!!(supplierId || invoice || purchaseDate !== null || lines.length > 1 || lines.some((line) => line.price || line.batch_id || line.quantity))}
          onApply={applyScan} onDismiss={() => setScanOpen(false)} />}
        <RequestState loading={loading} error={loadError} onRetry={reloadData} />
        {!loading && !loadError && prerequisitesMissing && (
          <div className="empty-state">
            <h3>{isPurchase ? "Set up your stock sources" : "No batches are ready to sell"}</h3>
            <p>{isPurchase ? "You need a supplier and a medicine batch before recording a purchase." : "Record a purchase for a batch within its expiry date to make stock available."}</p>
            <div className="button-row">
              {isPurchase && !suppliers.data.length && <Link className="secondary-button" to="/suppliers">Add a supplier</Link>}
              {!batches.data.length && <Link className="secondary-button" to="/batches">Add a batch</Link>}
              {!isPurchase && batches.data.length > 0 && <Link className="primary-button" to="/purchases">Record a purchase</Link>}
            </div>
          </div>
        )}
        {!loading && !loadError && !prerequisitesMissing && (
          <form className="data-form" onSubmit={recordTransaction}>
            <fieldset disabled={saving} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
              {isPurchase && (
                <div className="form-grid" style={{ marginBottom: 24 }}>
                  <label className="field"><span>Supplier</span><select required value={supplierId} onChange={(event) => setSupplierId(event.target.value)}><option value="">Select a supplier</option>{suppliers.data.map((supplier) => <option key={supplier.supplier_id} value={supplier.supplier_id}>{supplier.supplier_name}</option>)}</select></label>
                  <label className="field"><span>Invoice number</span><input required maxLength={100} value={invoice} onChange={(event) => setInvoice(event.target.value)} placeholder="e.g. INV-2026-001" /></label>
                  {purchaseDate !== null && <label className="field"><span>Invoice date</span><input type="date" required max={today} value={purchaseDate} onChange={(event) => setPurchaseDate(event.target.value)} /></label>}
                </div>
              )}
              {lines.map((line, index) => {
                const batch = batchById.get(line.batch_id);
                const available = stockByBatch.get(line.batch_id) || 0;
                return (
                  <div key={line.id} className="transaction-line" style={{ borderTop: "1px solid var(--border, #e5e9e8)", padding: "20px 0" }}>
                    <div className="section-header" style={{ marginBottom: 12 }}>
                      <strong>Item {String(index + 1).padStart(2, "0")}</strong>
                      <button type="button" className="icon-button" disabled={lines.length === 1} aria-label={`Remove item ${index + 1}`} onClick={() => setLines((current) => current.filter((item) => item.id !== line.id))}>Remove</button>
                    </div>
                    <div className="form-grid">
                      <label className="field" style={{ gridColumn: "1 / -1" }}><span>Medicine · batch</span>
                        <select value={line.batch_id} required onChange={(event) => changeLine(line.id, "batch_id", event.target.value)}>
                          <option value="">Choose a medicine batch</option>
                          {orderedBatches.map((item) => {
                            const stock = stockByBatch.get(String(item.batch_id)) || 0;
                            const isExpired = expired(item);
                            return <option key={item.batch_id} value={item.batch_id} disabled={!isPurchase && (isExpired || stock < 1)}>{item.medicine_name} · {item.batch_number} · {isExpired ? "Expired" : `Exp ${displayDate(item.expiry_date)}`}{!isPurchase ? ` · ${stock} available` : ""}</option>;
                          })}
                        </select>
                        {batch && <span className="muted">{available.toLocaleString("en-IN")} units currently in stock{!isPurchase ? ` · Expires ${displayDate(batch.expiry_date)}` : ""}</span>}
                      </label>
                      <label className="field"><span>Quantity</span><input type="number" min="1" max={isPurchase ? 1000000 : Math.min(available || 1000000, 1000000)} step="1" required inputMode="numeric" value={line.quantity} onChange={(event) => changeLine(line.id, "quantity", event.target.value)} placeholder="0" /></label>
                      <label className="field"><span>Unit {isPurchase ? "cost" : "price"} (₹)</span><input type="number" min="0" max="99999999.99" step="0.01" required inputMode="decimal" value={line.price} onChange={(event) => changeLine(line.id, "price", event.target.value)} placeholder="0.00" /></label>
                    </div>
                    <p className="muted" style={{ marginBottom: 0, textAlign: "right" }}>Item total <strong style={{ color: "var(--text, #182a25)", marginLeft: 12 }}>{currency(lineTotal(line))}</strong></p>
                  </div>
                );
              })}
              <button type="button" className="secondary-button" disabled={lines.length >= 100} onClick={addLine}>+ Add another item</button>
              <div className="form-actions" style={{ justifyContent: "space-between", alignItems: "center", marginTop: 24 }}>
                <div><span className="muted">Total {isPurchase ? "purchase value" : "sale value"}</span><strong style={{ display: "block", fontSize: 24 }}>{currency(total)}</strong></div>
                <button className="primary-button" type="submit">{saving ? "Recording…" : `Record ${type}`}</button>
              </div>
            </fieldset>
          </form>
        )}
        <RequestState error={saveError} />
      </section>

      <section className="section">
        <div className="section-header"><div><h2>{isPurchase ? "Purchase" : "Sales"} history</h2><p className="muted">Your latest records, newest first.</p></div><button type="button" className="secondary-button" disabled={history.loading} onClick={history.reload}>Refresh</button></div>
        <div className="toolbar"><input className="search-input" type="search" aria-label={`Search ${title.toLowerCase()} history`} placeholder={isPurchase ? "Search invoice, supplier or date…" : "Search sale number or date…"} value={search} onChange={(event) => searchHistory(event.target.value)} /><span className="muted">{filteredHistory.length} records</span></div>
        <RequestState loading={history.loading} error={history.error} onRetry={history.reload} />
        {!history.loading && !history.error && (filteredHistory.length ? (
          <>
            <div className="table-wrap"><table className="data-table"><thead><tr><th>{isPurchase ? "Purchase" : "Sale"}</th>{isPurchase && <th>Invoice</th>}{isPurchase && <th>Supplier</th>}<th>Date</th><th>Details</th></tr></thead><tbody>{visibleHistory.map((entry) => <tr key={entry.purchase_id || entry.sale_id}><td><strong>#{entry.purchase_id || entry.sale_id}</strong></td>{isPurchase && <td>{entry.invoice_number}</td>}{isPurchase && <td>{entry.supplier_name}</td>}<td>{displayDate(entry.purchase_date || entry.sale_date, !isPurchase)}</td><td><Link className="secondary-button" to={`/transactions/${isPurchase ? "purchases" : "sales"}/${entry.purchase_id || entry.sale_id}`}>View / adjust</Link></td></tr>)}</tbody></table></div>
            {pageCount > 1 && <div className="form-actions" style={{ justifyContent: "space-between" }}><span className="muted">Page {currentPage} of {pageCount}</span><div className="button-row"><button type="button" className="secondary-button" disabled={currentPage === 1} onClick={() => setPage(currentPage - 1)}>Previous</button><button type="button" className="secondary-button" disabled={currentPage === pageCount} onClick={() => setPage(currentPage + 1)}>Next</button></div></div>}
          </>
        ) : (
          <div className="empty-state"><h3>{search ? "No matching records" : `Your first ${type} starts here`}</h3><p>{search ? "Try another search term or clear the search." : `Recorded ${title.toLowerCase()} will appear here automatically.`}</p>{search && <button type="button" className="secondary-button" onClick={() => searchHistory("")}>Clear search</button>}</div>
        ))}
      </section>
    </div>
  );
}
