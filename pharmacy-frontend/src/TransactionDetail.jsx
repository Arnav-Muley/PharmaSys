import { useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, downloadFile } from "./api";
import useApi from "./useApi";
import RequestState from "./RequestState";

const money = value => Number(value).toLocaleString("en-IN", { style: "currency", currency: "INR" });

function AdjustmentForm({ data, mode, onSaved, onCancel }) {
  const correction = mode === "correct";
  const purchase = data.kind === "purchases";
  const [rows, setRows] = useState(() => data.items.map(item => ({ ...item, quantity: correction ? item.quantity : 0, restock: false })));
  const [invoice, setInvoice] = useState(data.header.invoice_number || "");
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const submitting = useRef(false);
  const update = (id, key, value) => setRows(current => current.map(row => row.item_id === id ? { ...row, [key]: value } : row));
  const total = rows.reduce((sum, row) => sum + Number(row.quantity) * Number(row.unit_price), 0);
  async function submit(event) {
    event.preventDefault();
    if (submitting.current) return;
    const selected = correction ? rows : rows.filter(row => Number(row.quantity) > 0);
    if (!selected.length) { setError(new Error("Enter a return quantity for at least one item.")); return; }
    submitting.current = true; setSaving(true); setError(null);
    try {
      await api(`/transactions/${data.kind}/${data.id}/${mode}`, { method: "POST", body: {
        revision: data.header.revision, reason,
        ...(correction && purchase ? { invoice_number: invoice } : {}),
        items: selected.map(row => ({ item_id: row.item_id, quantity: Number(row.quantity),
          ...(correction ? { unit_price: String(row.unit_price) } : { restock: row.restock }),
        })),
      } });
      onSaved();
    } catch (failure) { setError(failure); }
    finally { submitting.current = false; setSaving(false); }
  }
  return <section className="section"><h2>{correction ? "Correct recorded values" : purchase ? "Return to supplier" : "Record customer return"}</h2>
    <p className="muted">{correction ? "Use this to fix entry mistakes. Set quantity to zero to void a line. The date and batches stay linked to the original record; previous values remain in the audit history. Use a return for goods returned after a real sale or purchase." : purchase ? "Returned units leave your inventory. The return cannot exceed available stock or the quantity remaining on this purchase." : "Returns reduce net sales. They do not re-enter sellable stock unless you explicitly select restock for verified saleable goods. Expired goods cannot be restocked."}</p>
    <form className="data-form" onSubmit={submit}><fieldset disabled={saving} className="plain-fieldset">
      {correction && purchase && <label className="field"><span>Supplier invoice number</span><input value={invoice} required maxLength={100} onChange={e => setInvoice(e.target.value)} /></label>}
      {rows.map(row => {
        const original = data.items.find(item => item.item_id === row.item_id);
        const remaining = original.quantity - original.returned_quantity;
        return <div className="adjustment-line" key={row.item_id}>
          <h3>{row.medicine_name} · {row.batch_number}</h3>
          <p className="muted">Recorded: {original.quantity} · Already returned: {original.returned_quantity}</p>
          <div className="form-grid"><label className="field"><span>{correction ? "Correct quantity" : "Return quantity"}</span><input aria-label={`${correction ? "Correct" : "Return"} quantity for line ${row.item_id}`} type="number" required min="0" max={correction ? 1000000 : remaining} step="1" value={row.quantity} onChange={e => update(row.item_id, "quantity", e.target.value)} /></label>
            {correction && <label className="field"><span>Correct unit {purchase ? "cost" : "price"} (₹)</span><input aria-label={`Unit price for line ${row.item_id}`} type="number" required min="0" max="99999999.99" step="0.01" value={row.unit_price} onChange={e => update(row.item_id, "unit_price", e.target.value)} /></label>}
          </div>
          {!correction && !purchase && <label className="toggle-label"><input type="checkbox" checked={row.restock} onChange={e => update(row.item_id, "restock", e.target.checked)} /> Restock these verified saleable units</label>}
        </div>;
      })}
      <label className="field"><span>Reason (required)</span><textarea required minLength={3} maxLength={1000} value={reason} onChange={e => setReason(e.target.value)} rows={3} /></label>
      <p><strong>{correction ? "Corrected total" : "Return credit"}: {money(total)}</strong></p>
      <div className="button-row"><button className="primary-button">{saving ? "Saving…" : correction ? "Save correction" : "Record return"}</button><button type="button" className="secondary-button" onClick={onCancel}>Cancel</button></div>
    </fieldset><RequestState error={error} /></form>
  </section>;
}

function Details({ data, reload, onSaved }) {
  const [mode, setMode] = useState(null);
  const [error, setError] = useState(null);
  const [downloading, setDownloading] = useState(false);
  const purchase = data.kind === "purchases";
  async function download() {
    setDownloading(true); setError(null);
    try { await downloadFile(`/transactions/${data.kind}/${data.id}/invoice`, `PharmaSys-${data.kind}-${data.id}.pdf`); }
    catch (failure) { setError(failure); }
    finally { setDownloading(false); }
  }
  return <>
    <header className="page-header"><div><Link to={`/${data.kind}`}>← Back to {data.kind}</Link><h1>{purchase ? "Purchase" : "Sale"} #{data.id}</h1><p>{String(data.header.purchase_date || data.header.sale_date).replace("T", " ")} · Revision {data.header.revision}</p></div><button className="primary-button" disabled={downloading} onClick={download}>{downloading ? "Preparing PDF…" : "Download invoice PDF"}</button></header>
    <RequestState error={error} />
    <section className="section">
      {purchase && <p><strong>{data.header.supplier_name}</strong> · Invoice {data.header.invoice_number}</p>}
      <div className="table-wrap"><table className="data-table"><thead><tr><th>Medicine / batch</th><th>Quantity</th><th>Returned</th><th>Unit {purchase ? "cost" : "price"}</th><th>Net amount</th></tr></thead><tbody>{data.items.map(item => <tr key={item.item_id}><td><strong>{item.medicine_name}</strong><br />{item.batch_number} · Exp {item.expiry_date}</td><td>{item.quantity}</td><td>{item.returned_quantity}</td><td>{money(item.unit_price)}</td><td>{money((item.quantity-item.returned_quantity)*Number(item.unit_price))}</td></tr>)}</tbody></table></div>
      <p>Recorded total: {money(data.gross_total)} · Return credits: {money(data.returned_total)} · <strong>Net total: {money(data.net_total)}</strong></p>
      <div className="button-row"><button className="secondary-button" disabled={Boolean(mode) || data.has_returns} onClick={() => setMode("correct")}>Correct transaction</button><button className="secondary-button" disabled={Boolean(mode) || !data.items.some(item => item.quantity > item.returned_quantity)} onClick={() => setMode("return")}>{purchase ? "Return to supplier" : "Record return"}</button><button className="secondary-button" disabled={Boolean(mode)} onClick={reload}>Refresh</button></div>
      {data.has_returns && <p className="muted">Corrections are locked after a return to preserve its quantities and credit amounts.</p>}
    </section>
    {mode && <AdjustmentForm key={mode} data={data} mode={mode} onSaved={onSaved} onCancel={() => setMode(null)} />}
    <section className="section"><h2>Audit history</h2>
      {!data.audit.length && <p className="muted">No adjustments. This is the original recorded transaction.</p>}
      {data.audit.map(event => <details className="audit-entry" key={event.audit_id}><summary>{event.action === "correction" ? "Correction" : "Return"} · {String(event.created_at).replace("T", " ")} · {event.reason}</summary>
        {event.action === "correction" ? <><p>Previous total: {money(event.before_snapshot.gross_total)} → Corrected total: {money(event.after_snapshot.gross_total)}</p>{purchase && <p>Invoice: {event.before_snapshot.header.invoice_number} → {event.after_snapshot.header.invoice_number}</p>}<ul>{event.before_snapshot.items.map(old => {
          const changed = event.after_snapshot.items.find(item => item.item_id === old.item_id);
          return <li key={old.item_id}>{old.medicine_name} · {old.batch_number}: {old.quantity} → {changed.quantity} units; {money(old.unit_price)} → {money(changed.unit_price)} per unit.</li>;
        })}</ul></> : <ul>{event.after_snapshot.return_items.map(item => <li key={item.item_id}>Line {item.item_id}: {item.quantity} units · {item.restock ? "Restocked" : purchase ? "Sent to supplier" : "Not restocked"}</li>)}</ul>}
      </details>)}
    </section>
  </>;
}

export default function TransactionDetail() {
  const { kind, id } = useParams();
  const { data, loading, error, reload } = useApi(`/transactions/${kind}/${id}`);
  const [saved, setSaved] = useState(false);
  return <div>{saved && <p className="success-message" role="status">Adjustment saved. Stock and totals have been updated.</p>}<RequestState loading={loading} error={error} onRetry={reload} />{!loading && !error && data && <Details key={`${kind}-${id}-${data.header.revision}`} data={data} reload={reload} onSaved={() => { setSaved(true); reload(); }} />}</div>;
}
