import { Navigate, Outlet, useLocation, useNavigate } from "react-router-dom";
import { clearSession } from "./api";
import useApi from "./useApi";
import RequestState from "./RequestState";

function PharmacyCheck() {
  const { data: pharmacy, loading, error, reload } = useApi("/pharmacy");
  const location = useLocation();
  const navigate = useNavigate();
  const isSetup = location.pathname === "/setup-pharmacy";
  if (loading && !pharmacy) return <main className="gate-page"><RequestState loading /></main>;
  if (error?.status === 401) return <Navigate to="/" replace />;
  if (error && error.status !== 404) return <main className="gate-page section"><h1>Unable to load your pharmacy</h1><RequestState error={error} onRetry={reload} /><button className="secondary-button" onClick={() => { clearSession(); navigate("/", { replace: true }); }}>Back to login</button></main>;
  if (error?.status === 404 && !isSetup) return <Navigate to="/setup-pharmacy" replace />;
  if (pharmacy && isSetup) return <Navigate to="/dashboard" replace />;
  return <Outlet context={{ pharmacy, refreshPharmacy: reload }} />;
}

export default function PharmacyGuard() {
  return localStorage.getItem("access_token") ? <PharmacyCheck /> : <Navigate to="/" replace />;
}
