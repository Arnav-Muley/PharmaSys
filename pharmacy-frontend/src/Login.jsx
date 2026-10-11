import { useState } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { api } from "./api";
import RequestState from "./RequestState";
import Icon from "./Icon";

export default function Login() {
  const [form, setForm] = useState({ full_name: "", email: "", password: "" });
  const [error, setError] = useState(null);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");
  const navigate = useNavigate();
  const location = useLocation();
  const registering = location.pathname === "/register";
  if (localStorage.getItem("access_token")) return <Navigate to="/dashboard" replace />;
  const submit = async (event) => {
    event.preventDefault();
    setSaving(true);
    setError(null);
    setMessage("");
    try {
      if (registering) {
        await api("/register", { method: "POST", publicRequest: true, body: { ...form, email: form.email.trim(), full_name: form.full_name.trim() } });
        setForm({ ...form, password: "" });
        setMessage("Account created. Sign in to set up your pharmacy.");
        navigate("/", { replace: true });
      } else {
        const data = await api("/login", { method: "POST", publicRequest: true, body: { email: form.email.trim(), password: form.password } });
        localStorage.setItem("access_token", data.access_token);
        localStorage.setItem("user_id", data.user_id);
        localStorage.setItem("full_name", data.full_name);
        navigate("/dashboard", { replace: true });
      }
    } catch (failure) { setError(failure); }
    finally { setSaving(false); }
  };
  return (
    <main className="login-page"><aside className="login-story"><Link to="/" className="brand"><span className="brand-mark">✚</span><span>pharma<span className="brand-light">sys</span><small>INVENTORY & INSIGHTS</small></span></Link><div><p className="eyebrow">A HEALTHIER WAY TO MANAGE</p><h2>Your pharmacy.<br />A little more <em>in focus.</em></h2><p>Less time keeping track. More time taking care. Bring your inventory, sales, and stock planning together.</p><div className="login-illustration"><div><Icon name="batch" /><span>Know what’s on your shelves</span></div><div><Icon name="expiry" /><span>Keep expiry dates in sight</span></div><div><Icon name="forecast" /><span>Plan ahead with demand forecasts</span></div></div></div><span className="login-story-footer">PHARMASYS · BUILT AROUND YOUR PHARMACY</span></aside><div className="login-form-wrap"><section className="login-card">
      <p className="eyebrow">YOUR PHARMACY WORKSPACE</p><h1>{registering ? "Start a new chapter." : "Welcome back."}</h1>
      <p className="subtitle">{registering ? "Create your pharmacy owner account" : "Sign in to your pharmacy account"}</p>
      <form onSubmit={submit}>
        {registering && <><label htmlFor="full-name">Full name</label><input id="full-name" autoComplete="name" value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} required maxLength={150} /></>}
        <label htmlFor="email">Email</label><input id="email" type="email" autoComplete="username" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} required />
        <label htmlFor="password">Password</label><input id="password" type="password" autoComplete={registering ? "new-password" : "current-password"} minLength={registering ? 8 : undefined} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required />
        {registering && <p className="muted">Use at least 8 characters.</p>}
        <button className="primary-button" disabled={saving}>{saving ? "Please wait…" : registering ? "Create account" : "Sign in"}<Icon name="arrow" size={17} /></button>
      </form>
      <RequestState error={error} />
      {(message || location.state?.message) && <p className="message" role="status">{message || location.state.message}</p>}
      <p className="auth-switch"><Link onClick={() => { setError(null); setMessage(""); }} to={registering ? "/" : "/register"}>{registering ? "Already registered? Sign in" : "New owner? Create an account"}</Link></p>
    </section></div></main>
  );
}
