import { useState } from "react";
import { useNavigate, useOutletContext } from "react-router-dom";
import { api, clearSession } from "./api";
import RequestState from "./RequestState";

export default function PharmacySetup() {
  const [form, setForm] = useState({ pharmacy_name: "", address: "", city: "", state: "", latitude: "", longitude: "" });
  const [error, setError] = useState(null);
  const [saving, setSaving] = useState(false);
  const { refreshPharmacy } = useOutletContext();
  const navigate = useNavigate();
  const change = (event) => setForm({ ...form, [event.target.name]: event.target.value });
  const submit = async (event) => {
    event.preventDefault(); setSaving(true); setError(null);
    try {
      await api("/pharmacy", { method: "POST", body: {
        ...form, pharmacy_name: form.pharmacy_name.trim(),
        latitude: form.latitude === "" ? null : Number(form.latitude),
        longitude: form.longitude === "" ? null : Number(form.longitude),
      } });
      refreshPharmacy(); navigate("/dashboard", { replace: true });
    } catch (failure) { setError(failure); }
    finally { setSaving(false); }
  };
  return <main className="setup-page">
    <div className="page-header"><h1>Set up your pharmacy</h1><p>Add your pharmacy details to start managing inventory.</p></div>
    <section className="section"><form className="data-form" onSubmit={submit}>
      <div className="form-grid">
        {[["pharmacy_name", "Pharmacy name"], ["address", "Address (optional)"], ["city", "City (optional)"], ["state", "State (optional)"]].map(([name, label]) => <div key={name}><label htmlFor={name}>{label}</label><input id={name} name={name} value={form[name]} onChange={change} required={name === "pharmacy_name"} maxLength={name === "address" ? 1000 : name === "pharmacy_name" ? 150 : 100} /></div>)}
        <div><label htmlFor="latitude">Latitude (optional)</label><input id="latitude" name="latitude" type="number" min="-90" max="90" step="any" value={form.latitude} onChange={change} required={form.longitude !== ""} /></div>
        <div><label htmlFor="longitude">Longitude (optional)</label><input id="longitude" name="longitude" type="number" min="-180" max="180" step="any" value={form.longitude} onChange={change} required={form.latitude !== ""} /></div>
      </div>
      <p className="muted">Enter both coordinates to enable optional weather-aware demand estimates.</p>
      <RequestState error={error} />
      <div className="button-row"><button className="primary-button" disabled={saving}>{saving ? "Creating pharmacy…" : "Create pharmacy"}</button><button type="button" className="secondary-button" onClick={() => { clearSession(); navigate("/", { replace: true }); }}>Logout</button></div>
    </form></section>
  </main>;
}
