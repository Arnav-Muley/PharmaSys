import { useState } from "react";
import useApi from "./useApi";
import RequestState from "./RequestState";

function Results({ medicineId }) {
  const { data, loading, error, reload } = useApi(`/forecast/evaluation?medicine_id=${medicineId}`);
  return <><RequestState loading={loading} error={error} onRetry={reload} />{!loading && !error && data && <>
    {data.status === "insufficient_history" ? <p className="notice">Not enough history yet. Evaluation needs at least 28 training days followed by a completed seven-day test window.</p> : <>
      <p><strong>{data.folds.length} completed weeks tested</strong> · {data.medicine_name} · As of {data.as_of}</p>
      <div className="table-wrap"><table className="data-table"><thead><tr><th>Measure</th><th>Forecast</th><th>14-day average baseline</th></tr></thead><tbody>
        <tr><td>Mean absolute error (units/week)</td><td>{data.model.mae}</td><td>{data.baseline.mae}</td></tr>
        <tr><td>Root mean square error (units/week)</td><td>{data.model.rmse}</td><td>{data.baseline.rmse}</td></tr>
        <tr><td>Weighted absolute percentage error</td><td>{data.model.wape_percent == null ? "N/A · no observed sales" : `${data.model.wape_percent}%`}</td><td>{data.baseline.wape_percent == null ? "N/A" : `${data.baseline.wape_percent}%`}</td></tr>
        <tr><td>Bias (positive means overprediction)</td><td>{data.model.bias}</td><td>{data.baseline.bias}</td></tr>
      </tbody></table></div>
      <p className="notice">{data.mae_improvement_percent == null ? "The baseline has zero error, so a percentage improvement is not defined." : data.mae_improvement_percent > 0 ? `Forecast MAE is ${data.mae_improvement_percent}% lower than the baseline on these windows.` : data.mae_improvement_percent < 0 ? `Forecast MAE is ${Math.abs(data.mae_improvement_percent)}% higher than the baseline on these windows.` : "Forecast and baseline have the same MAE on these windows."}</p>
      <div className="table-wrap"><table className="data-table"><thead><tr><th>Test week</th><th>Training days</th><th>Method</th><th>Actual</th><th>Forecast</th><th>Baseline</th></tr></thead><tbody>{data.folds.map(fold => <tr key={fold.start}><td>{fold.start} – {fold.end}</td><td>{fold.history_days}</td><td>{fold.method === "random_forest" ? "Random Forest" : "Recent average"}</td><td>{fold.actual_units}</td><td>{fold.predicted_units}</td><td>{fold.baseline_units}</td></tr>)}</tbody></table></div>
    </>}
    <p className="muted">{data.methodology}</p><p className="muted">{data.note}</p><button className="secondary-button" onClick={reload}>Re-evaluate</button>
  </>}</>;
}

export default function ForecastEvaluation() {
  const medicines = useApi("/medicines", []);
  const [selection, setSelection] = useState("");
  const [evaluated, setEvaluated] = useState("");
  return <section className="section"><div className="section-header"><div><h2>Evaluate forecast accuracy</h2><p className="muted">Compare predictions against later recorded sales. Lower errors are better.</p></div></div>
    <RequestState loading={medicines.loading} error={medicines.error} onRetry={medicines.reload} />
    <div className="toolbar"><label className="field"><span>Medicine to evaluate</span><select value={selection} onChange={event => { setSelection(event.target.value); setEvaluated(""); }}><option value="">Choose a medicine</option>{medicines.data.map(item => <option key={item.medicine_id} value={item.medicine_id}>{item.medicine_name}</option>)}</select></label><button className="primary-button" disabled={!selection || evaluated === selection} onClick={() => setEvaluated(selection)}>Run evaluation</button></div>
    {evaluated && <Results key={evaluated} medicineId={evaluated} />}
  </section>;
}
