import { useState } from "react";
import { Link } from "react-router-dom";
import useApi from "./useApi";
import RequestState from "./RequestState";
import Icon from "./Icon";
const money = (value) => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(value || 0);
const number = (value) => Number(value || 0).toLocaleString("en-IN");

export default function Dashboard() {
  const summary = useApi("/dashboard");
  const inventory = useApi("/inventory", []);
  const [search, setSearch] = useState("");
  const data = summary.data;
  const firstName = (localStorage.getItem("full_name") || "there").split(" ")[0];
  const rows = inventory.data.filter((item) => [item.medicine_name, item.batch_number].join(" ").toLowerCase().includes(search.toLowerCase()));
  const stock = Object.values(inventory.data.reduce((all, item) => {
    all[item.medicine_id] ||= { name: item.medicine_name, stock: 0 };
    all[item.medicine_id].stock += Number(item.current_stock);
    return all;
  }, {})).sort((a, b) => b.stock - a.stock).slice(0, 5);
  const max = Math.max(1, ...stock.map((item) => item.stock));
  return <div className="page-stack">
    <div className="page-header"><div><p className="eyebrow">YOUR PHARMACY AT A GLANCE</p><h1>Overview</h1><p>Welcome back, {firstName}. Here’s where things stand.</p></div><Link className="primary-button" to="/sales"><Icon name="plus" size={18} /> Record a sale</Link></div>
    <RequestState loading={summary.loading} error={summary.error} onRetry={summary.reload} />
    {data && !summary.error && <>
      <div className="stat-grid dashboard-stats">{[
        ["Sales revenue", money(data.total_sales_value), "Across all recorded sales", "wallet", "mint"],
        ["Inventory value", money(data.total_inventory_value), "Usable stock at selling price", "batch", "blue"],
        ["Medicines", number(data.total_medicines), number(data.total_batches) + " batches in your inventory", "medicine", "lilac"],
        ["Low stock", number(data.low_stock_count), "Medicines below reorder level", "stock", "amber"],
      ].map(([label, value, hint, icon, color]) => <article className="stat-card" key={label}><div className="stat-top"><span>{label}</span><span className={"stat-icon " + color}><Icon name={icon} /></span></div><strong className="stat-value">{value}</strong><p>{hint}</p></article>)}</div>
      <div className="overview-grid"><section className="section stock-overview"><div className="section-header"><div><h2>Stock overview</h2><p>Your five most-stocked medicines · includes expired units</p></div><Link className="text-link" to="/batches">All batches <Icon name="arrow" size={16} /></Link></div><RequestState loading={inventory.loading} error={inventory.error} onRetry={inventory.reload} />{!inventory.loading && !inventory.error && (stock.length ? <div className="stock-chart" aria-label="Current stock by medicine">{stock.map((item) => <div className="stock-chart-row" key={item.name}><div><span title={item.name}>{item.name}</span><strong>{number(item.stock)} <small>units</small></strong></div><div className="stock-track"><div style={{ width: Math.max(0, item.stock) / max * 100 + "%" }} /></div></div>)}</div> : <div className="empty-state"><Icon name="batch" size={32} /><h3>Your inventory starts here</h3><p>Bring your previous records with you, or add medicines and record your first purchase.</p><Link className="secondary-button" to="/imports">Import your history <Icon name="arrow" size={16} /></Link></div>)}</section>
      <section className="section attention-panel"><div className="section-header"><div><h2>Needs your attention</h2><p>A little planning goes a long way.</p></div><span className="attention-dot" /></div><Link className="attention-item" to="/low-stock"><span className="stat-icon amber"><Icon name="stock" /></span><div><strong>{number(data.low_stock_count)} medicines running low</strong><p>Review stock below reorder levels</p></div><Icon name="arrow" size={17} /></Link><Link className="attention-item" to="/expiry"><span className="stat-icon rose"><Icon name="expiry" /></span><div><strong>{number(data.expiring_soon_count)} batches expiring soon</strong><p>In-stock batches within 30 days</p></div><Icon name="arrow" size={17} /></Link><div className="forecast-promo"><span className="eyebrow">PLAN THE NEXT 7 DAYS</span><h3>Stay a step ahead of demand.</h3><p>Turn your sales history into practical restocking suggestions.</p><Link to="/forecast">Explore demand forecast <Icon name="arrow" size={16} /></Link></div></section></div>
    </>}
    <section className="section inventory-section"><div className="section-header"><div><h2>Current inventory <span className="count-badge">{inventory.data.length}</span></h2><p>Stock movement across your medicine batches</p></div><label className="search-box"><Icon name="search" size={18} /><input className="search-input" aria-label="Search inventory" placeholder="Search medicine or batch…" value={search} onChange={(e) => setSearch(e.target.value)} /></label></div><RequestState loading={inventory.loading} error={inventory.error} onRetry={inventory.reload} />{!inventory.loading && !inventory.error && (rows.length ? <div className="table-wrap"><table className="data-table"><thead><tr><th>Medicine / batch</th><th>Opening</th><th>Purchased</th><th>Sold</th><th>On hand</th><th>Expiry date</th></tr></thead><tbody>{rows.map((item) => <tr key={item.batch_id}><td><span className="cell-primary">{item.medicine_name}</span><span className="cell-secondary">{item.batch_number}</span></td><td>{number(item.opening_quantity)}</td><td>{number(item.purchased_quantity)}</td><td>{number(item.sold_quantity)}</td><td><span className={"badge " + (item.current_stock > 0 ? "success" : "neutral")}>{number(item.current_stock)} units</span></td><td>{new Date(item.expiry_date + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}</td></tr>)}</tbody></table></div> : <div className="empty-state"><h3>{search ? "No matching batches" : "No inventory yet"}</h3><p>{search ? "Try another medicine or batch number." : "Create a batch and record a purchase to see stock here."}</p></div>)}</section>
    {data?.recent_sales?.length > 0 && <section className="section"><div className="section-header"><div><h2>Recent sales</h2><p>Your latest five transactions</p></div><Link className="text-link" to="/sales">View sales <Icon name="arrow" size={16} /></Link></div><div className="table-wrap"><table className="data-table"><thead><tr><th>Transaction</th><th>Date</th><th>Units</th><th>Amount</th></tr></thead><tbody>{data.recent_sales.map((sale) => <tr key={sale.sale_id}><td className="cell-primary">SALE-{String(sale.sale_id).padStart(4, "0")}</td><td>{new Date(sale.sale_date).toLocaleDateString("en-IN")}</td><td>{number(sale.total_quantity)}</td><td>{money(sale.total_amount)}</td></tr>)}</tbody></table></div></section>}
  </div>;
}
