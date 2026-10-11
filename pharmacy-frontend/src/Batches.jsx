import { Link } from "react-router-dom";
import CatalogPage from "./CatalogPage";
import RequestState from "./RequestState";
import useApi from "./useApi";

const initialForm = { medicine_id: "", batch_number: "", manufacture_date: "", expiry_date: "", selling_price: "" };
const currency = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
const formatDate = (value) => value ? new Date(`${value}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—";

function expiryStatus(value) {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const expiry = new Date(`${value}T00:00:00`);
  const soon = new Date(today);
  soon.setDate(soon.getDate() + 30);
  if (expiry < today) return { value: "expired", label: "Expired", color: "danger" };
  if (expiry <= soon) return { value: "soon", label: "Expiring soon", color: "warning" };
  return { value: "active", label: "Active", color: "success" };
}

const columns = [
  { label: "Medicine / batch", render: (row) => <><span className="cell-primary">{row.medicine_name}</span><span className="cell-secondary">Batch {row.batch_number}</span></> },
  { label: "Manufactured", render: (row) => formatDate(row.manufacture_date) },
  { label: "Expires", render: (row) => formatDate(row.expiry_date) },
  { label: "Selling price", render: (row) => currency.format(Number(row.selling_price)) },
  { label: "Status", render: (row) => { const status = expiryStatus(row.expiry_date); return <span className={`badge ${status.color}`}>{status.label}</span>; } },
];

export default function Batches() {
  const medicines = useApi("/medicines", []);
  const fields = [
    { name: "medicine_id", label: "Medicine", type: "select", required: true, options: medicines.data.map((medicine) => ({ value: medicine.medicine_id, label: medicine.medicine_name })) },
    { name: "batch_number", label: "Batch number", required: true, maxLength: 50, placeholder: "e.g. PCM-2026-001" },
    { name: "manufacture_date", label: "Manufacture date", type: "date" },
    { name: "expiry_date", label: "Expiry date", type: "date", required: true },
    { name: "selling_price", label: "Selling price per unit (₹)", type: "number", required: true, min: 0, max: 99999999.99, step: "0.01", placeholder: "0.00" },
  ];
  return <CatalogPage
    endpoint="/batches" idKey="batch_id" nameKey="batch_number"
    title="Batches" singular="batch" eyebrow="TRACE & TRACK"
    description="Every batch accounted for, from arrival to expiry."
    emptyDescription="Create a batch for a medicine, then record a purchase to add its opening stock."
    searchPlaceholder="Search medicines or batch numbers…" searchFields={["medicine_name", "batch_number"]}
    initialForm={initialForm} fields={fields} columns={columns}
    editorDisabled={medicines.loading || Boolean(medicines.error) || !medicines.data.length}
    filter={{ label: "Expiry status", allLabel: "All batches", options: () => [{ value: "active", label: "Active" }, { value: "soon", label: "Expiring within 30 days" }, { value: "expired", label: "Expired" }], matches: (row, value) => expiryStatus(row.expiry_date).value === value }}
    validate={(form) => form.manufacture_date && form.manufacture_date > form.expiry_date ? "Manufacture date must be on or before the expiry date." : ""}
    toPayload={(form) => ({ medicine_id: Number(form.medicine_id), batch_number: form.batch_number.trim(), manufacture_date: form.manufacture_date || null, expiry_date: form.expiry_date, selling_price: Number(form.selling_price) })}
    formDescription="Creating a batch sets up its details. Record a purchase to add stock."
    deleteDescription="Batches with purchase or sale history cannot be deleted."
  >
    <RequestState loading={medicines.loading} error={medicines.error} onRetry={medicines.reload} />
    {!medicines.loading && !medicines.error && !medicines.data.length && <div className="notice-card">Add a medicine before creating a batch. <Link className="text-link" to="/medicines">Go to medicines →</Link></div>}
  </CatalogPage>;
}
