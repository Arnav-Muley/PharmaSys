import { useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate, useOutletContext } from "react-router-dom";
import { clearSession } from "./api";
import Icon from "./Icon";
const groups = [
  ["WORKSPACE", [["/dashboard", "Overview", "dashboard"], ["/medicines", "Medicines", "medicine"], ["/batches", "Batches & stock", "batch"], ["/suppliers", "Suppliers", "supplier"]]],
  ["TRANSACTIONS", [["/purchases", "Purchases", "purchase"], ["/sales", "Sales", "sale"], ["/imports", "Import history", "purchase"]]],
  ["INSIGHTS", [["/forecast", "Demand forecast", "forecast"], ["/low-stock", "Low stock", "stock"], ["/expiry", "Expiry analysis", "expiry"]]],
  ["PHARMACY", [["/settings", "Settings", "settings"]]],
];
export default function Layout() {
  const navigate = useNavigate();
  const location = useLocation();
  const context = useOutletContext();
  const [menuOpen, setMenuOpen] = useState(false);
  const name = localStorage.getItem("full_name") || "Pharmacy owner";
  const current = groups.flatMap(([, links]) => links).find(([path]) => path === location.pathname)?.[1] || (location.pathname.startsWith("/transactions/") ? "Transaction details" : "Workspace");
  const logout = () => { clearSession(); navigate("/", { replace: true }); };
  return <div className="app-layout">
    <a className="skip-link" href="#main-content">Skip to content</a>
    {menuOpen && <button className="nav-backdrop" aria-label="Close navigation" onClick={() => setMenuOpen(false)} />}
    <aside className={`sidebar ${menuOpen ? "is-open" : ""}`}>
      <NavLink to="/dashboard" className="brand"><span className="brand-mark">✚</span><span>pharma<span className="brand-light">sys</span><small>INVENTORY & INSIGHTS</small></span></NavLink>
      <button className="mobile-close icon-button" aria-label="Close navigation" onClick={() => setMenuOpen(false)}><Icon name="close" /></button>
      <div className="workspace-label"><span className="workspace-avatar">{(context?.pharmacy?.pharmacy_name || "P").slice(0, 1)}</span><div><strong>{context?.pharmacy?.pharmacy_name || "My pharmacy"}</strong><small>Owner workspace</small></div><span className="status-dot" /></div>
      <nav aria-label="Main navigation">{groups.map(([label, links]) => <div className="nav-group" key={label}><p className="nav-label">{label}</p>{links.map(([path, text, icon]) => <NavLink key={path} to={path} onClick={() => setMenuOpen(false)}><Icon name={icon} /><span>{text}</span>{path === "/forecast" && <span className="nav-tag">NEW</span>}</NavLink>)}</div>)}</nav>
      <div className="sidebar-footer"><div className="avatar">{name.slice(0, 1).toUpperCase()}</div><div className="user-details"><strong>{name}</strong><small>Pharmacy owner</small></div><button className="logout-button" onClick={logout} title="Sign out" aria-label="Sign out"><Icon name="logout" size={18} /></button></div>
    </aside>
    <div className="workspace-main"><header className="topbar"><div className="breadcrumb"><button className="mobile-menu icon-button" aria-label="Open navigation" aria-expanded={menuOpen} onClick={() => setMenuOpen(true)}><Icon name="menu" /></button><span>Workspace</span><span className="breadcrumb-slash">/</span><strong>{current}</strong></div><div className="topbar-right"><span className="today-label">{new Date().toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}</span><span className="avatar avatar-small">{name.slice(0, 1).toUpperCase()}</span></div></header><main className="main-content" id="main-content"><Outlet context={context} /></main><footer className="workspace-footer"><span>PharmaSys · Pharmacy management</span><span>A clearer view of your inventory.</span></footer></div>
  </div>;
}
