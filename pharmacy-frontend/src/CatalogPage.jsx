import { useEffect, useId, useRef, useState } from "react";
import { api } from "./api";
import RequestState from "./RequestState";
import useApi from "./useApi";

function Modal({ title, busy, onClose, children }) {
  const ref = useRef(null);
  const titleId = useId();
  useEffect(() => {
    const previousFocus = document.activeElement;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    (ref.current.querySelector("[data-autofocus]") || ref.current.querySelector("input, select, textarea, button"))?.focus();
    return () => {
      document.body.style.overflow = previousOverflow;
      previousFocus?.focus();
    };
  }, []);

  useEffect(() => {
    if (busy) ref.current?.focus();
  }, [busy]);

  function handleKeyDown(event) {
    if (event.key === "Escape" && !busy) { event.preventDefault(); onClose(); }
    if (event.key !== "Tab") return;
    const focusable = [...ref.current.querySelectorAll("button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href]")];
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (!first) { event.preventDefault(); return; }
    if (event.shiftKey && (document.activeElement === first || document.activeElement === ref.current)) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && (document.activeElement === last || document.activeElement === ref.current)) { event.preventDefault(); first.focus(); }
  }

  return <div className="modal-backdrop">
    <section ref={ref} className="modal-card" role="dialog" aria-modal="true" aria-labelledby={titleId} aria-busy={busy} tabIndex={-1} onKeyDown={handleKeyDown}>
      <div className="section-header"><h2 id={titleId}>{title}</h2><button className="icon-button" type="button" aria-label="Close dialog" disabled={busy} onClick={onClose}>×</button></div>
      {children}
    </section>
  </div>;
}

export default function CatalogPage({ endpoint, idKey, nameKey, title, singular, eyebrow, description, emptyDescription, searchPlaceholder, searchFields, initialForm, fields, columns, filter, toPayload, validate, deleteDescription, formDescription, editorDisabled = false, children }) {
  const { data, loading, error, reload } = useApi(endpoint, []);
  const [search, setSearch] = useState("");
  const [filterValue, setFilterValue] = useState("");
  const [dialog, setDialog] = useState(null);
  const [form, setForm] = useState(initialForm);
  const [busy, setBusy] = useState(false);
  const [mutationError, setMutationError] = useState("");
  const [message, setMessage] = useState("");
  const label = singular.charAt(0).toUpperCase() + singular.slice(1);
  const query = search.trim().toLowerCase();
  const filterOptions = filter?.options(data) || [];
  const activeFilter = filterOptions.some((option) => option.value === filterValue) ? filterValue : "";
  const visibleRows = data.filter((row) => (!query || searchFields.some((key) => String(row[key] ?? "").toLowerCase().includes(query))) && (!activeFilter || filter.matches(row, activeFilter)));

  function openEditor(mode, item = null) {
    setMutationError("");
    setMessage("");
    setForm(mode === "edit" ? Object.fromEntries(Object.keys(initialForm).map((key) => [key, item[key] ?? ""])) : { ...initialForm });
    setDialog({ mode, item });
  }

  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    const missing = fields.find((field) => field.required && !String(form[field.name]).trim());
    const validationError = missing ? `${missing.label} is required.` : validate?.(form);
    if (validationError) { setMutationError(validationError); return; }
    setBusy(true);
    setMutationError("");
    try {
      const editing = dialog.mode === "edit";
      await api(editing ? `${endpoint}/${dialog.item[idKey]}` : endpoint, { method: editing ? "PUT" : "POST", body: toPayload(form) });
      setMessage(`${label} ${editing ? "updated" : "added"} successfully.`);
      setDialog(null);
      reload();
    } catch (failure) { setMutationError(failure.message); }
    finally { setBusy(false); }
  }

  async function remove() {
    if (busy) return;
    setBusy(true);
    setMutationError("");
    try {
      await api(`${endpoint}/${dialog.item[idKey]}`, { method: "DELETE" });
      setMessage(`${label} deleted successfully.`);
      setDialog(null);
      reload();
    } catch (failure) { setMutationError(failure.message); }
    finally { setBusy(false); }
  }

  return <div>
    <div className="page-header">
      <div><span className="eyebrow">{eyebrow}</span><h1>{title}</h1><p>{description}</p></div>
      <button type="button" className="primary-button" disabled={editorDisabled || loading || Boolean(error)} onClick={() => openEditor("create")}><span aria-hidden="true">＋</span> Add {singular}</button>
    </div>
    {children}
    {message && <p className="form-message success" role="status">{message}</p>}
    <section className="section">
      <div className="section-header"><div><h2>{title} directory</h2><p className="muted">Your pharmacy’s {singular === "batch" ? "batch records" : singular === "supplier" ? "supplier contacts" : "medicine catalog"}, in one place.</p></div><span className="badge neutral">{data.length} {data.length === 1 ? singular : title.toLowerCase()}</span></div>
      <div className="toolbar">
        <input className="search-input" type="search" aria-label={`Search ${title.toLowerCase()}`} value={search} onChange={(event) => setSearch(event.target.value)} placeholder={searchPlaceholder} />
        {filter && <select className="filter-select" aria-label={filter.label} value={activeFilter} onChange={(event) => setFilterValue(event.target.value)}><option value="">{filter.allLabel}</option>{filterOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select>}
      </div>
      <RequestState loading={loading} error={error} onRetry={reload} />
      {!loading && !error && (visibleRows.length ? <>
        <div className="table-wrap"><table className="data-table"><thead><tr>{columns.map((column) => <th key={column.label} scope="col">{column.label}</th>)}<th scope="col">Actions</th></tr></thead><tbody>{visibleRows.map((row) => <tr key={row[idKey]}>{columns.map((column) => <td key={column.label}>{column.render(row)}</td>)}<td><div className="button-row"><button type="button" className="secondary-button" aria-label={`Edit ${row[nameKey]}`} disabled={editorDisabled} onClick={() => openEditor("edit", row)}>Edit</button><button type="button" className="danger-button" aria-label={`Delete ${row[nameKey]}`} onClick={() => openEditor("delete", row)}>Delete</button></div></td></tr>)}</tbody></table></div>
        <p className="result-count">Showing {visibleRows.length} of {data.length} {title.toLowerCase()}</p>
      </> : <div className="empty-state"><h3>{data.length ? "No matches found" : `Your ${title.toLowerCase()} start here`}</h3><p>{data.length ? "Try a different search or clear your filters." : emptyDescription}</p>{data.length ? <button type="button" className="secondary-button" onClick={() => { setSearch(""); setFilterValue(""); }}>Clear filters</button> : <button type="button" className="primary-button" disabled={editorDisabled} onClick={() => openEditor("create")}>Add {singular}</button>}</div>)}
    </section>
    {dialog && <Modal title={dialog.mode === "delete" ? `Delete ${singular}?` : `${dialog.mode === "edit" ? "Edit" : "Add"} ${singular}`} busy={busy} onClose={() => setDialog(null)}>
      {dialog.mode === "delete" ? <>
        <p>Delete <strong>{dialog.item[nameKey]}</strong>? This cannot be undone.</p><p className="muted">{deleteDescription}</p>
        {mutationError && <div className="error-message" role="alert">{mutationError}</div>}
        <div className="form-actions"><button type="button" data-autofocus className="secondary-button" disabled={busy} onClick={() => setDialog(null)}>Cancel</button><button type="button" className="danger-button" disabled={busy} onClick={remove}>{busy ? "Deleting…" : `Delete ${singular}`}</button></div>
      </> : <form onSubmit={submit}>
        <p className="muted">{formDescription || `Keep your ${singular} details up to date.`} Required fields are marked with *.</p>
        <div className="form-grid">{fields.map((field, index) => {
          const id = `${endpoint.slice(1)}-${field.name}`;
          const inputProps = { id, name: field.name, value: form[field.name], required: field.required, disabled: busy, maxLength: field.maxLength, placeholder: field.placeholder, "data-autofocus": index === 0 ? true : undefined, "aria-describedby": field.hint ? `${id}-hint` : undefined, onChange: (event) => setForm({ ...form, [field.name]: event.target.value }) };
          return <div className="field" key={field.name}><label htmlFor={id}>{field.label}{field.required && " *"}</label>{field.type === "select" ? <select {...inputProps}><option value="">Select {field.label.toLowerCase()}</option>{field.options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select> : field.type === "textarea" ? <textarea {...inputProps} rows={3} /> : <input {...inputProps} type={field.type || "text"} min={field.min} max={field.max} step={field.step} pattern={field.pattern} />}{field.hint && <small className="muted" id={`${id}-hint`}>{field.hint}</small>}</div>;
        })}</div>
        {mutationError && <div className="error-message" role="alert">{mutationError}</div>}
        <div className="form-actions"><button type="button" className="secondary-button" disabled={busy} onClick={() => setDialog(null)}>Cancel</button><button className="primary-button" type="submit" disabled={busy}>{busy ? "Saving…" : dialog.mode === "edit" ? "Save changes" : `Add ${singular}`}</button></div>
      </form>}
    </Modal>}
  </div>;
}
