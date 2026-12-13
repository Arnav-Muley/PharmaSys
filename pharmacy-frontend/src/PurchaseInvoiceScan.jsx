import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import RequestState from "./RequestState";
import "./invoice-scan.css";

const normalize = (value) => String(value ?? "").trim().toLowerCase().replace(/\s+/g, " ");

function expiryMatches(scanned, stored) {
  if (!scanned) return true;
  const monthYear = /^(\d{1,2})\/(\d{4})$/.exec(scanned);
  if (monthYear) return stored?.slice(0, 7) === `${monthYear[2]}-${monthYear[1].padStart(2, "0")}`;
  if (/^\d{4}-\d{2}$/.test(scanned)) return stored?.slice(0, 7) === scanned;
  return scanned === stored;
}

function prepareDraft(preview, suppliers, batches) {
  const matchingSuppliers = suppliers.filter((supplier) =>
    normalize(supplier.supplier_name) === normalize(preview.supplier_name));
  const lines = preview.items.map((item) => {
    const candidates = batches.filter((batch) =>
      normalize(batch.medicine_name) === normalize(item.medicine_name) &&
      normalize(batch.batch_number) === normalize(item.batch_number) &&
      expiryMatches(item.expiry_date, batch.expiry_date));
    const uncertainIdentity = item.uncertain_fields.some((field) =>
      ["medicine_name", "batch_number", "expiry_date"].includes(field));
    return {
      source: item,
      batch_id: (!uncertainIdentity && candidates.length === 1) ? String(candidates[0].batch_id) : "",
      quantity: item.quantity ?? "",
      price: item.unit_cost ?? "",
    };
  });
  return {
    supplierId: matchingSuppliers.length === 1 ? String(matchingSuppliers[0].supplier_id) : "",
    invoice: preview.invoice_number || "",
    purchaseDate: preview.invoice_date || "",
    lines,
  };
}

export default function PurchaseInvoiceScan({ suppliers, batches, hasDraft, onApply, onDismiss }) {
  const dialog = useRef(null);
  const request = useRef(null);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState(null);
  const [preview, setPreview] = useState(null);
  const [draft, setDraft] = useState(null);
  const [imageUrl, setImageUrl] = useState("");

  useEffect(() => {
    dialog.current.showModal();
    return () => request.current?.abort();
  }, []);
  useEffect(() => () => {
    if (imageUrl) URL.revokeObjectURL(imageUrl);
  }, [imageUrl]);

  async function scan(file) {
    if (!file) return;
    setPreview(null);
    setDraft(null);
    setImageUrl("");
    setError(null);
    if (file.size > 10 * 1024 * 1024) {
      setError(new Error("Choose a JPG or PNG image of 10 MB or less."));
      return;
    }
    const controller = new AbortController();
    request.current = controller;
    setReading(true);
    try {
      const body = new FormData();
      body.append("file", file);
      const result = await api("/ocr/purchase-preview", { method: "POST", body, signal: controller.signal });
      const signature = new Uint8Array(await file.slice(0, 2).arrayBuffer());
      if (controller.signal.aborted) return;
      setDraft(prepareDraft(result, suppliers, batches));
      setPreview(result);
      const mediaType = signature[0] === 0xff && signature[1] === 0xd8 ? "image/jpeg" : "image/png";
      setImageUrl(URL.createObjectURL(file.slice(0, file.size, mediaType)));
    } catch (failure) {
      if (!controller.signal.aborted) setError(failure);
    } finally {
      if (!controller.signal.aborted) setReading(false);
    }
  }

  function changeHeader(key, value) {
    setDraft((current) => ({ ...current, [key]: value }));
  }

  function changeLine(index, key, value) {
    setDraft((current) => ({
      ...current,
      lines: current.lines.map((line, i) => i === index ? { ...line, [key]: value } : line),
    }));
  }

  return (
    <dialog ref={dialog} className="invoice-scan" aria-labelledby="scan-heading" onClose={onDismiss}>
      <header className="section-header">
        <div><h2 id="scan-heading">Scan purchase invoice</h2><p>Choose a clear JPG or PNG of one printed English invoice, up to 10 MB.</p></div>
        <button type="button" className="secondary-button" onClick={() => dialog.current.close()}>Cancel</button>
      </header>
      <label className="field"><span>Invoice image</span><input type="file" accept="image/jpeg,image/png" disabled={reading}
        onChange={(event) => { const file = event.target.files[0]; event.target.value = ""; scan(file); }} /></label>
      {reading && <p role="status" className="loading-message">Reading invoice…</p>}
      <RequestState error={error} />
      {draft && (
        <>
          <div className="invoice-review">
            <figure>
              <figcaption><strong>Original invoice</strong><a href={imageUrl} target="_blank" rel="noreferrer">Open full size ↗</a></figcaption>
              <img src={imageUrl} alt="Uploaded supplier invoice for comparison with the extracted fields" />
            </figure>
            <section aria-label="Review extracted details">
              <h3>Review extracted details</h3>
              <p>Compare each item with the invoice. Add or remove items in the purchase form before recording.</p>
              {!!preview.warnings.length && <ul className="scan-warnings">{preview.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
              <div className="form-grid">
                <label className="field scan-wide"><span>Supplier</span>
                  <select value={draft.supplierId} onChange={(e) => changeHeader("supplierId", e.target.value)}>
                    <option value="">Choose a supplier</option>
                    {suppliers.map((s) => <option key={s.supplier_id} value={s.supplier_id}>{s.supplier_name}</option>)}
                  </select>
                  <small>Scanned supplier · {preview.supplier_name || "Unreadable"}</small>
                </label>
                <label className="field"><span>Invoice number</span><input maxLength={100} value={draft.invoice} onChange={(e) => changeHeader("invoice", e.target.value)} /></label>
                <label className="field"><span>Invoice date</span><input type="date" value={draft.purchaseDate} onChange={(e) => changeHeader("purchaseDate", e.target.value)} /></label>
              </div>
              {draft.lines.map((line, index) => (
                <fieldset className="scan-line" key={index}>
                  <legend>Item {index + 1}</legend>
                  <p>{[line.source.medicine_name, line.source.batch_number && `Batch ${line.source.batch_number}`, line.source.expiry_date && `Exp ${line.source.expiry_date}`].filter(Boolean).join(" · ")}</p>
                  {!!line.source.uncertain_fields.length && <p className="scan-warning">Check the scan for {line.source.uncertain_fields.map((field) => field.replaceAll("_", " ")).join(", ")}.</p>}
                  <div className="form-grid">
                    <label className="field scan-wide"><span>Medicine · batch</span>
                      <select value={line.batch_id} onChange={(e) => changeLine(index, "batch_id", e.target.value)}>
                        <option value="">Choose a matching batch</option>
                        {batches.map((b) => <option key={b.batch_id} value={b.batch_id}>{b.medicine_name} · {b.batch_number} · Exp {b.expiry_date}</option>)}
                      </select>
                      {!line.batch_id && <small>Check the medicine, batch number and expiry against your stock records.</small>}
                    </label>
                    <label className="field"><span>Quantity</span><input type="number" min="1" step="1" value={line.quantity} onChange={(e) => changeLine(index, "quantity", e.target.value)} /></label>
                    <label className="field"><span>Unit cost (₹)</span><input type="number" min="0" step="0.01" value={line.price} onChange={(e) => changeLine(index, "price", e.target.value)} /></label>
                  </div>
                </fieldset>
              ))}
            </section>
          </div>
          <footer className="form-actions">
            {hasDraft && <span>The reviewed details will replace your current purchase draft.</span>}
            <button type="button" className="primary-button" onClick={() => { onApply(draft); dialog.current.close(); }}>Use reviewed details</button>
          </footer>
        </>
      )}
    </dialog>
  );
}
