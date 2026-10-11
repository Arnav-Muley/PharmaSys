import { useState } from "react";
import { Link } from "react-router-dom";
import useApi from "./useApi";
import RequestState from "./RequestState";

export default function LowStock() {
  const { data: items, loading, error, reload } = useApi("/low-stock", []);
  const [search, setSearch] = useState("");
  const visible = items.filter((item) => item.medicine_name.toLowerCase().includes(search.trim().toLowerCase()));
  const shortage = items.reduce((total, item) => total + Math.max(0, Number(item.reorder_level) - Number(item.current_stock)), 0);

  return (
    <div>
      <header className="page-header">
        <div><p className="eyebrow">Inventory health</p><h1>Low stock</h1><p>Keep your essentials available. See which medicines need replenishing.</p></div>
        <Link className="primary-button" to="/forecast">View restock forecast <span aria-hidden="true">↗</span></Link>
      </header>
      <RequestState loading={loading} error={error} onRetry={reload} />
      {!loading && !error && <>
        <div className="stat-grid">
          <div className="stat-card"><span>Below reorder level</span><strong>{items.length}</strong><small>Medicines that need attention</small></div>
          <div className="stat-card"><span>Out of stock</span><strong>{items.filter((item) => Number(item.current_stock) === 0).length}</strong><small>No usable units available</small></div>
          <div className="stat-card"><span>Units to minimum</span><strong>{shortage.toLocaleString()}</strong><small>To reach your configured reorder levels</small></div>
        </div>
        <section className="section">
          <div className="section-header"><div><h2>Replenishment watchlist</h2><p className="muted">Usable stock is combined across each medicine’s unexpired batches.</p></div><span className="badge warning">{items.length} medicines</span></div>
          <div className="toolbar">
            <input className="search-input" type="search" aria-label="Search low-stock medicines" placeholder="Search medicines…" value={search} onChange={(event) => setSearch(event.target.value)} />
            <button className="secondary-button" type="button" onClick={reload}>Refresh</button>
          </div>
          {visible.length > 0 ? <div className="table-wrap"><table className="data-table">
            <thead><tr><th>Medicine</th><th>Usable stock</th><th>Reorder level</th><th>Shortfall</th><th>Status</th></tr></thead>
            <tbody>{visible.map((item) => <tr key={item.medicine_id}>
              <td><strong>{item.medicine_name}</strong></td>
              <td>{Number(item.current_stock).toLocaleString()} units</td>
              <td>{Number(item.reorder_level).toLocaleString()} units</td>
              <td><strong>{Math.max(0, Number(item.reorder_level) - Number(item.current_stock)).toLocaleString()} units</strong></td>
              <td><span className={`badge ${Number(item.current_stock) === 0 ? "danger" : "warning"}`}>{Number(item.current_stock) === 0 ? "Out of stock" : "Low stock"}</span></td>
            </tr>)}</tbody>
          </table></div> : <div className="empty-state">
            <h3>{items.length ? "No matching medicines" : "Your watchlist is clear"}</h3>
            <p>{items.length ? "Try a different medicine name." : "No medicines are below their configured reorder level. Add medicines and set reorder levels to start monitoring."}</p>
            {items.length === 0 && <Link className="secondary-button" to="/medicines">Manage medicines</Link>}
          </div>}
          <p className="muted">Shortfalls use your reorder levels. The forecast also considers predicted demand over the next seven days.</p>
        </section>
      </>}
    </div>
  );
}
