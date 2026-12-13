import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "./api";
import useApi from "./useApi";
import RequestState from "./RequestState";
import ForecastEvaluation from "./ForecastEvaluation";

const methods = {
  random_forest: { label: "Random Forest", tone: "success", note: "Uses historical sales patterns to estimate daily demand." },
  recent_average: { label: "Recent average", tone: "neutral", note: "Uses the recent daily sales average when history is limited or sales are zero." },
  no_sales_history: { label: "No sales history", tone: "warning", note: "No completed sales history yet. Your reorder level supplies the minimum target." },
};
const aiStatuses = {
  not_requested: "Local explanations are ready. AI summaries are optional.",
  available: "OpenAI summaries are ready, grounded in your stock and forecast details.",
  not_configured: "AI summaries are not configured. Local explanations are available below.",
  no_medicines: "Add medicines to generate explanations.",
  too_many_medicines: "AI summaries support up to 50 medicines. Local explanations are available for every medicine.",
  invalid_response: "The AI response could not be validated. Local explanations are shown instead.",
  unavailable: "The AI service is unavailable. Local explanations are shown instead.",
};

function dateLabel(value, options = { day: "numeric", month: "short" }) {
  return new Date(`${value}T12:00:00`).toLocaleDateString("en-IN", options);
}

function DemandChart({ days, name }) {
  const maximum = Math.max(1, ...days.map((day) => Number(day.predicted_units)));
  const description = days.map((day) => `${dateLabel(day.date)}: ${day.predicted_units} units`).join("; ");
  return <svg className="forecast-bars" viewBox="0 0 350 134" role="img" aria-label={`${name}, daily sales-based demand. ${description}`}>
    <line x1="5" y1="103" x2="345" y2="103" stroke="currentColor" opacity="0.12" />
    {days.map((day, index) => {
      const height = Math.max(0, Number(day.predicted_units)) / maximum * 64;
      const x = index * 50 + 11;
      return <g key={day.date}>
        <rect className="forecast-bar" x={x} y={103 - height} width="28" height={height} rx="4" fill="currentColor" opacity="0.8" />
        <text x={x + 14} y={Math.max(18, 94 - height)} textAnchor="middle" fill="currentColor" fontSize="10">{Number(day.predicted_units).toLocaleString("en-IN", { maximumFractionDigits: 1 })}</text>
        <text x={x + 14} y="125" textAnchor="middle" fill="currentColor" fontSize="10">{dateLabel(day.date, { weekday: "short" })}</text>
      </g>;
    })}
  </svg>;
}

function ForecastResults({ useWeather }) {
  const { data, loading, error, reload } = useApi(`/forecast?use_weather=${useWeather}`);
  const [explained, setExplained] = useState(null);
  const [explaining, setExplaining] = useState(false);
  const [explanationError, setExplanationError] = useState(null);
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("all");
  const explanationRequest = useRef(null);
  useEffect(() => () => explanationRequest.current?.abort(), []);

  async function explain() {
    explanationRequest.current?.abort();
    const controller = new AbortController();
    explanationRequest.current = controller;
    setExplaining(true);
    setExplanationError(null);
    try {
      const result = await api(`/forecast/explain?use_weather=${useWeather}`, { method: "POST", signal: controller.signal });
      if (controller.signal.aborted) return;
      if (!Array.isArray(result?.medicines)) throw new Error("The API returned an unexpected forecast response.");
      setExplained(result);
    } catch (failure) {
      if (!controller.signal.aborted && failure.name !== "AbortError") setExplanationError(failure);
    } finally {
      if (!controller.signal.aborted) setExplaining(false);
    }
  }

  const forecast = explained || data;
  const responseError = !loading && !error && !Array.isArray(forecast?.medicines)
    ? new Error("The API returned an unexpected forecast response.") : error;
  if (loading || responseError) return <RequestState loading={loading} error={responseError} onRetry={reload} />;

  const medicines = forecast.medicines;
  const restock = medicines.filter((item) => item.recommended_reorder_quantity > 0);
  const query = search.trim().toLowerCase();
  const visible = medicines.filter((item) => `${item.medicine_name} ${item.category || ""}`.toLowerCase().includes(query)
    && (filter === "all" || (filter === "restock" ? item.recommended_reorder_quantity > 0 : item.recommended_reorder_quantity === 0)))
    .sort((a, b) => b.recommended_reorder_quantity - a.recommended_reorder_quantity || a.medicine_name.localeCompare(b.medicine_name));
  const weather = forecast.weather || {};
  const refresh = () => { setExplained(null); setExplanationError(null); reload(); };

  return <>
    <div className="stat-grid">
      <div className="stat-card"><span>Seven-day demand</span><strong>{medicines.reduce((sum, item) => sum + item.weather_adjusted_demand, 0).toLocaleString()}</strong><small>Forecast units{weather.status === "available" ? ", including weather adjustments" : " from sales history"}</small></div>
      <div className="stat-card"><span>Medicines to restock</span><strong>{restock.length}<small> / {medicines.length}</small></strong><small>Below the recommended stock target</small></div>
      <div className="stat-card"><span>Suggested order</span><strong>{restock.reduce((sum, item) => sum + item.recommended_reorder_quantity, 0).toLocaleString()}</strong><small>Total units across the restock list</small></div>
    </div>
    <section className="section">
      <div className="section-header"><div><h2>Your planning outlook</h2><p className="muted">{dateLabel(forecast.forecast_start)} – {dateLabel(forecast.forecast_end, { day: "numeric", month: "short", year: "numeric" })} · {forecast.pharmacy_name}</p></div><span className="badge neutral">7-day horizon</span></div>
      <p>Each recommendation fills the gap between usable stock and the larger of forecast demand or your reorder level. Expired units are excluded from usable stock.</p>
      <div className="notice">
        <strong>{weather.status === "available" ? "Weather from Open-Meteo" : weather.status === "disabled" ? "Weather adjustments off" : weather.status === "missing_location" ? "Pharmacy location needed" : "Weather unavailable"}</strong>
        <p>{weather.status === "missing_location" ? "No coordinates were saved during pharmacy setup. This forecast uses sales history without weather adjustments." : weather.message || "Sales-based demand is being used."}</p>
        {weather.status === "available" && <p>Average high {weather.average_max_temperature_c}°C · Average low {weather.average_min_temperature_c}°C · {weather.rainy_days} rainy days. <a href="https://open-meteo.com/" target="_blank" rel="noreferrer">Weather source ↗</a></p>}
      </div>
      <p className="muted">{forecast.forecast_note} Estimates are planning guidance; review them before recording a purchase.</p>
      <div className="toolbar">
        <button className="primary-button" type="button" disabled={explaining || medicines.length === 0} onClick={explain}>{explaining ? "Preparing explanations…" : "Generate AI explanations"}</button>
        <button className="secondary-button" type="button" disabled={explaining} onClick={refresh}>Refresh forecast</button>
      </div>
      <p className="muted" role="status">{explaining ? "Preparing optional AI explanations. Your current recommendations remain available." : aiStatuses[forecast.genai_status] || "Local explanations are available below."}</p>
      <p className="muted">Optional AI explanations use your medicine names and forecast details. Order quantities come from the same stock rules.</p>
      <RequestState error={explanationError} onRetry={explain} />
    </section>
    <section className="section">
      <div className="section-header"><div><h2>Medicine recommendations</h2><p className="muted">Largest suggested orders first. Daily charts show the sales-based forecast before weather adjustments.</p></div><span className="badge neutral">{visible.length} medicines</span></div>
      <div className="toolbar">
        <input type="search" className="search-input" aria-label="Search forecast medicines" placeholder="Search medicine or category…" value={search} onChange={(event) => setSearch(event.target.value)} />
        <select aria-label="Filter restock recommendations" value={filter} onChange={(event) => setFilter(event.target.value)}><option value="all">All medicines</option><option value="restock">Restock recommended</option><option value="covered">Stock covered</option></select>
      </div>
      {visible.length > 0 ? <div className="forecast-grid">{visible.map((item) => {
        const method = methods[item.method] || { label: item.method, tone: "neutral" };
        return <article className="forecast-card" key={item.medicine_id}>
          <div className="section-header"><div><p className="eyebrow">{item.category || "Uncategorized"}</p><h3>{item.medicine_name}</h3></div><span className={`badge ${item.recommended_reorder_quantity > 0 ? "warning" : "success"}`}>{item.recommended_reorder_quantity > 0 ? `Order ${item.recommended_reorder_quantity} units` : "Stock covered"}</span></div>
          <dl className="forecast-metrics">
            <div><dt>Usable stock</dt><dd>{item.usable_stock.toLocaleString()}</dd></div>
            <div><dt>Seven-day demand</dt><dd>{item.weather_adjusted_demand.toLocaleString()}</dd></div>
            <div><dt>Target stock</dt><dd>{item.target_stock.toLocaleString()}</dd></div>
          </dl>
          <DemandChart days={item.daily_predictions || []} name={item.medicine_name} />
          <div className="button-row"><span className={`badge ${method.tone}`}>{method.label}</span><span className="muted">{item.history_days} days of history</span></div>
          <p className="muted">{method.note}</p>
          {item.weather_multiplier !== 1 && <p className="notice">{item.weather_reason}</p>}
          <details><summary>Why this recommendation?</summary><p>{item.explanation}</p><p className="muted">{item.explanation_source === "openai_grounded" ? "OpenAI · grounded in inventory facts" : "Local inventory rules"} · Reorder level: {item.reorder_level} units</p></details>
        </article>;
      })}</div> : <div className="empty-state"><h3>{medicines.length ? "No medicines match this view" : "Your forecast starts with your catalogue"}</h3><p>{medicines.length ? "Try another search or switch the recommendation filter." : "Add medicines and their reorder levels. Recorded sales will build the history used to forecast demand."}</p>{!medicines.length && <Link className="primary-button" to="/medicines">Add medicines</Link>}</div>}
    </section>
  </>;
}

export default function Forecast() {
  const [useWeather, setUseWeather] = useState(false);
  return <div>
    <header className="page-header"><div><p className="eyebrow">Plan ahead</p><h1>Demand & restocking</h1><p>Turn your sales history into a clear plan for the week ahead.</p></div><label className="toggle-label"><input type="checkbox" checked={useWeather} onChange={(event) => setUseWeather(event.target.checked)} /> Include weather adjustments</label></header>
    <ForecastResults key={String(useWeather)} useWeather={useWeather} />
    <ForecastEvaluation />
  </div>;
}
