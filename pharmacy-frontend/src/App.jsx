import {
  BrowserRouter,
  Routes,
  Route,
  Navigate
} from "react-router-dom";
import { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import PharmacyGuard from "./PharmacyGuard";
import PharmacySetup from "./PharmacySetup";

import Login from "./Login";
import Layout from "./Layout";

import Dashboard from "./Dashboard";
import Medicines from "./Medicines";
import Suppliers from "./Suppliers";
import Batches from "./Batches";
import Purchases from "./Purchases";
import Sales from "./Sales";
import Expiry from "./Expiry";
import LowStock from "./LowStock";
import Forecast from "./Forecast";
import ImportHistory from "./ImportHistory";
import PharmacySettings from "./PharmacySettings";
import TransactionDetail from "./TransactionDetail";

import "./App.css";

function SessionEvents() {
  const navigate = useNavigate();
  useEffect(() => {
    const expired = () => navigate("/", { replace: true, state: { message: "Your session expired. Please sign in again." } });
    window.addEventListener("session-expired", expired);
    return () => window.removeEventListener("session-expired", expired);
  }, [navigate]);
  return null;
}

function App() {
  return (
    <BrowserRouter>
      <SessionEvents />

      <Routes>

        <Route
          path="/"
          element={<Login />}
        />
        <Route path="/register" element={<Login />} />
        <Route element={<PharmacyGuard />}>
        <Route path="/setup-pharmacy" element={<PharmacySetup />} />

        <Route
          element={<Layout />}
        >

          <Route
            path="/dashboard"
            element={<Dashboard />}
          />

          <Route
            path="/medicines"
            element={<Medicines />}
          />

          <Route
            path="/suppliers"
            element={<Suppliers />}
          />

          <Route
            path="/batches"
            element={<Batches />}
          />

          <Route
            path="/purchases"
            element={<Purchases />}
          />

          <Route
            path="/sales"
            element={<Sales />}
          />

          <Route
            path="/expiry"
            element={<Expiry />}
          />

          <Route
            path="/low-stock"
            element={<LowStock />}
          />
          <Route path="/forecast" element={<Forecast />} />
          <Route path="/imports" element={<ImportHistory />} />
          <Route path="/settings" element={<PharmacySettings />} />
          <Route path="/transactions/:kind/:id" element={<TransactionDetail />} />

        </Route>
        </Route>

        <Route
          path="*"
          element={<Navigate to="/" replace />}
        />

      </Routes>

    </BrowserRouter>
  );
}

export default App;
