# PharmaSys frontend

React and Vite interface for pharmacy inventory, purchases, sales, expiry reports, demand forecasts, and reviewed Excel/CSV/PDF history imports.

Follow the [project setup guide](../README.md) first to configure PostgreSQL and start the FastAPI backend. The [Arnav's Healthcare demo guide](../docs/arnav-demo.md) provides a synthetic dataset and presentation walkthrough.

## Development

Requires Node.js 22.12 or newer and npm. From this directory:

```powershell
npm ci
npm run dev
```

Open the address printed by Vite, normally [http://localhost:5173](http://localhost:5173).

The API defaults to `http://127.0.0.1:8000`. To use another address, copy `.env.example` to `.env` if no frontend `.env` exists, set `VITE_API_URL`, and restart Vite. The backend's `CORS_ORIGINS` must include the frontend's exact origin. Frontend `VITE_` variables are public build configuration; backend credentials belong only in the root backend configuration.

## Validation and build

```powershell
npm run lint
npm run build
```

The compiled frontend is written to `dist/`. `npm run preview` serves that build for local inspection; a running backend is still required. Building does not deploy the application.

## Main components

- `App.jsx`, `Layout.jsx`, and `App.css`: routing, navigation, and shared interface styles.
- `CatalogPage.jsx`: shared medicine, supplier, and batch management.
- `TransactionPage.jsx`: purchase and sale entry and history.
- `Dashboard.jsx`, `LowStock.jsx`, `Expiry.jsx`, and `Forecast.jsx`: inventory and planning reports.
- `ImportHistory.jsx` and `imports.css`: upload, column matching, preview, and confirmation.
- `api.js` and `useApi.js`: authenticated API requests and request state.
