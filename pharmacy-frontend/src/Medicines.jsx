import CatalogPage from "./CatalogPage";

const currency = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
const initialForm = { medicine_name: "", generic_name: "", category: "", manufacturer: "", mrp: "", reorder_level: 10 };
const fields = [
  { name: "medicine_name", label: "Medicine name", required: true, maxLength: 150, placeholder: "e.g. Paracetamol 500 mg" },
  { name: "generic_name", label: "Generic name", maxLength: 150, placeholder: "e.g. Paracetamol" },
  { name: "category", label: "Category", maxLength: 100, placeholder: "e.g. Pain relief" },
  { name: "manufacturer", label: "Manufacturer", maxLength: 150, placeholder: "Manufacturer name" },
  { name: "mrp", label: "MRP (₹)", type: "number", min: 0, max: 99999999.99, step: "0.01", placeholder: "0.00" },
  { name: "reorder_level", label: "Reorder level", type: "number", required: true, min: 0, max: 1000000, step: 1, hint: "Alert when usable stock falls below this quantity." },
];
const columns = [
  { label: "Medicine", render: (row) => <><span className="cell-primary">{row.medicine_name}</span><span className="cell-secondary">{row.generic_name || "Generic name not added"}</span></> },
  { label: "Category", render: (row) => <span className="badge neutral">{row.category || "Uncategorized"}</span> },
  { label: "Manufacturer", render: (row) => row.manufacturer || "—" },
  { label: "MRP", render: (row) => row.mrp == null ? "—" : currency.format(Number(row.mrp)) },
  { label: "Reorder at", render: (row) => `${row.reorder_level.toLocaleString("en-IN")} units` },
];

export default function Medicines() {
  return <CatalogPage
    endpoint="/medicines" idKey="medicine_id" nameKey="medicine_name"
    title="Medicines" singular="medicine" eyebrow="YOUR CATALOG"
    description="A well-organized catalog is the start of better stock management."
    emptyDescription="Add your first medicine, then create a batch to start tracking stock."
    searchPlaceholder="Search medicines, generics or manufacturers…"
    searchFields={["medicine_name", "generic_name", "category", "manufacturer"]}
    initialForm={initialForm} fields={fields} columns={columns}
    filter={{
      label: "Category", allLabel: "All categories",
      options: (rows) => [...new Set(rows.map((row) => row.category).filter(Boolean))].sort().map((value) => ({ value, label: value })),
      matches: (row, value) => row.category === value,
    }}
    toPayload={(form) => ({
      medicine_name: form.medicine_name.trim(), generic_name: form.generic_name.trim() || null,
      category: form.category.trim() || null, manufacturer: form.manufacturer.trim() || null,
      mrp: form.mrp === "" ? null : Number(form.mrp), reorder_level: Number(form.reorder_level),
    })}
    deleteDescription="Medicines linked to existing batches cannot be deleted."
  />;
}
