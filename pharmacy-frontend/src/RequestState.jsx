export default function RequestState({ loading, error, onRetry }) {
  if (loading) return <p className="loading-message" role="status">Loading your pharmacy data…</p>;
  if (error) return <div className="error-message" role="alert"><p>{error.message || error}</p>{onRetry && <button type="button" className="secondary-button" onClick={onRetry}>Try again</button>}</div>;
  return null;
}
