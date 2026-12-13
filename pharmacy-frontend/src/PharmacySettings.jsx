import { useRef, useState } from "react";
import { useOutletContext } from "react-router-dom";
import { api } from "./api";
import RequestState from "./RequestState";

export default function PharmacySettings() {
  const { pharmacy, refreshPharmacy } = useOutletContext();
  const [form, setForm] = useState(() => Object.fromEntries(["pharmacy_name", "address", "city", "state", "latitude", "longitude"].map(key => [key, pharmacy[key] ?? ""])));
  const [error, setError] = useState(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const submitting = useRef(false);
  async function save(event) {
    event.preventDefault();
    if (submitting.current) return;
    submitting.current = true; setSaving(true); setError(null);
    try {
      await api("/pharmacy", { method: "PUT", body: { ...form,
        latitude: form.latitude === "" ? null : Number(form.latitude),
        longitude: form.longitude === "" ? null : Number(form.longitude),
      } });
      setSaved(true);
      refreshPharmacy();
    } catch (failure) { setError(failure); }
    finally { submitting.current = false; setSaving(false); }
  }
  function change(event) {
    setSaved(false);
    setForm({ ...form, [event.target.name]: event.target.value });
  }
  return <div>
    <header className="page-header"><div><p className="eyebrow">Your workspace</p><h1>Pharmacy settings</h1><p>Keep your pharmacy name, address and weather location up to date.</p></div></header>
    {saved && <p className="success-message" role="status">Pharmacy settings saved.</p>}
    <section className="section"><form className="data-form" onSubmit={save}>
      <fieldset disabled={saving} className="plain-fieldset"><div className="form-grid">
        {[["pharmacy_name", "Pharmacy name"], ["address", "Address"], ["city", "City"], ["state", "State"]].map(([key, label]) => <label key={key} className="field"><span>{label}</span><input name={key} value={form[key]} onChange={change} required={key === "pharmacy_name"} maxLength={key === "address" ? 1000 : key === "pharmacy_name" ? 150 : 100} /></label>)}
        <label className="field"><span>Latitude</span><input name="latitude" type="number" min="-90" max="90" step="any" value={form.latitude} onChange={change} required={form.longitude !== ""} /></label>
        <label className="field"><span>Longitude</span><input name="longitude" type="number" min="-180" max="180" step="any" value={form.longitude} onChange={change} required={form.latitude !== ""} /></label>
      </div><p className="muted">Coordinates are optional. Enter both for weather forecasts, or clear both to use sales history alone. The next forecast uses your saved location.</p>
      <button className="primary-button" disabled={saving}>{saving ? "Saving…" : "Save settings"}</button></fieldset>
      <RequestState error={error} />
    </form></section>
  </div>;
}
