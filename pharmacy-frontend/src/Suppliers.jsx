import CatalogPage from "./CatalogPage";

const initialForm = { supplier_name: "", contact_person: "", phone: "", email: "", address: "" };
const fields = [
  { name: "supplier_name", label: "Supplier name", required: true, maxLength: 150, placeholder: "e.g. Sunrise Pharma Distributors" },
  { name: "contact_person", label: "Contact person", maxLength: 100, placeholder: "Full name" },
  { name: "phone", label: "Phone", type: "tel", maxLength: 20, placeholder: "+91 98765 43210" },
  { name: "email", label: "Email", type: "email", maxLength: 150, pattern: "[^\\s@]+@[^\\s@]+\\.[^\\s@]+", placeholder: "orders@example.com" },
  { name: "address", label: "Address", type: "textarea", maxLength: 1000, placeholder: "Street, city and postal code" },
];
const columns = [
  { label: "Supplier", render: (row) => <><span className="cell-primary">{row.supplier_name}</span><span className="cell-secondary">{row.contact_person || "No contact person added"}</span></> },
  { label: "Phone", render: (row) => row.phone || "—" },
  { label: "Email", render: (row) => row.email ? <a className="text-link" href={`mailto:${row.email}`}>{row.email}</a> : "—" },
  { label: "Address", render: (row) => row.address || "—" },
];

export default function Suppliers() {
  return <CatalogPage
    endpoint="/suppliers" idKey="supplier_id" nameKey="supplier_name"
    title="Suppliers" singular="supplier" eyebrow="YOUR NETWORK"
    description="Keep your supplier contacts close and your replenishment running smoothly."
    emptyDescription="Add a supplier so you can record purchases and replenish your pharmacy."
    searchPlaceholder="Search suppliers, contacts or phone numbers…"
    searchFields={["supplier_name", "contact_person", "phone", "email", "address"]}
    initialForm={initialForm} fields={fields} columns={columns}
    toPayload={(form) => Object.fromEntries(Object.entries(form).map(([key, value]) => [key, value.trim() || null]))}
    deleteDescription="Suppliers linked to purchase history cannot be deleted."
  />;
}
