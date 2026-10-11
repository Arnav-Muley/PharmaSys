import { useState } from "react";
import { Link } from "react-router-dom";
import useApi from "./useApi";
import RequestState from "./RequestState";

const buckets = [
  { value: "Expired", label: "Expired", tone: "danger" },
  { value: "Expiring within 30 days", label: "Within 30 days", tone: "warning" },
  { value: "Expiring within 60 days", label: "31–60 days", tone: "warning" },
  { value: "Expiring within 90 days", label: "61–90 days", tone: "neutral" },
  { value: "Safe", label: "Beyond 90 days", tone: "success" },
];

function dateLabel(value) {
  return new Date(`${value}T12:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
}

export default function Expiry() {
  const { data: batches, loading, error, reload } = useApi("/expiry", []);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const query = search.trim().toLowerCase();
  const visible = batches.filter((batch) => (!status || batch.expiry_status === status)
    && `${batch.medicine_name} ${batch.batch_number}`.toLowerCase().includes(query));

  return (
    <div>
      <header className="page-header">
        <div><p className="eyebrow">Inventory health</p><h1>Expiry monitor</h1><p>Spot approaching expiry dates and prioritize batches that need attention.</p></div>
        <Link className="secondary-button" to="/batches">Manage batches <span aria-hidden="true">↗</span></Link>
      </header>
      <RequestState loading={loading} error={error} onRetry={reload} />
      {!loading && !error && <>
        <div className="stat-grid">
          <div className="stat-card"><span>Expired batches</span><strong>{batches.filter((batch) => batch.expiry_status === "Expired").length}</strong><small>Review and separate from saleable stock</small></div>
          <div className="stat-card"><span>Expiring in 30 days</span><strong>{batches.filter((batch) => batch.expiry_status === "Expiring within 30 days").length}</strong><small>Prioritize these batches</small></div>
          <div className="stat-card"><span>Expiring in 31–90 days</span><strong>{batches.filter((batch) => ["Expiring within 60 days", "Expiring within 90 days"].includes(batch.expiry_status)).length}</strong><small>Plan ahead for upcoming expiry</small></div>
        </div>
        <section className="section">
          <div className="section-header"><div><h2>Batch expiry register</h2><p className="muted">All recorded batches, including batches with no stock. Earliest expiry first.</p></div><span className="badge neutral">{batches.length} batches</span></div>
          <div className="toolbar">
            <input className="search-input" type="search" aria-label="Search expiry register" placeholder="Search medicine or batch…" value={search} onChange={(event) => setSearch(event.target.value)} />
            <select aria-label="Filter expiry period" value={status} onChange={(event) => setStatus(event.target.value)}>
              <option value="">All expiry periods</option>
              {buckets.map((bucket) => <option key={bucket.value} value={bucket.value}>{bucket.label} ({batches.filter((batch) => batch.expiry_status === bucket.value).length})</option>)}
            </select>
            <button className="secondary-button" type="button" onClick={reload}>Refresh</button>
          </div>
          {visible.length > 0 ? <div className="table-wrap"><table className="data-table">
            <thead><tr><th>Medicine</th><th>Batch number</th><th>Expiry date</th><th>Expiry period</th></tr></thead>
            <tbody>{visible.map((batch, index) => {
              const bucket = buckets.find((entry) => entry.value === batch.expiry_status);
              return <tr key={`${batch.medicine_name}-${batch.batch_number}-${batch.expiry_date}-${index}`}>
                <td><strong>{batch.medicine_name}</strong></td><td>{batch.batch_number}</td>
                <td><time dateTime={batch.expiry_date}>{dateLabel(batch.expiry_date)}</time></td>
                <td><span className={`badge ${bucket?.tone || "neutral"}`}>{bucket?.label || batch.expiry_status}</span></td>
              </tr>;
            })}</tbody>
          </table></div> : <div className="empty-state">
            <h3>{batches.length ? "No batches match this view" : "No batches to monitor yet"}</h3>
            <p>{batches.length ? "Try another expiry period or search term." : "Add a batch with its expiry date to see it here."}</p>
            {batches.length === 0 && <Link className="primary-button" to="/batches">Add a batch</Link>}
          </div>}
        </section>
      </>}
    </div>
  );
}
