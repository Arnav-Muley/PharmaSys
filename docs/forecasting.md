# Forecasting, weather and grounded explanations

The database stores facts. The ML model predicts sales demand. Python business
logic calculates the proposed order. Optional GenAI explains those calculations.
None of these endpoints writes purchases, changes stock, or places an order.

## API and tenant isolation

- `GET /forecast` returns the signed-in owner's medicines and seven-day forecast.
- `GET /forecast?use_weather=true` includes an optional location weather adjustment.
- `POST /forecast/explain?use_weather=true` adds optional OpenAI explanations.

Every endpoint requires a JWT. The owner's pharmacy is found through the JWT's
`user_id`; the request cannot select a pharmacy. Inventory and sales queries are
scoped to that pharmacy, with matching ownership in all joins. Database reads use
one repeatable-read snapshot, then the connection closes before weather or ML runs.

The response contains `pharmacy_name`, `forecast_start`, `forecast_end`, `weather`,
`genai_status`, and a `medicines` array. Each medicine includes `current_stock`,
`usable_stock`, `predicted_demand`, `weather_adjusted_demand`, `target_stock`,
`recommended_reorder_quantity`, `method`, `history_days`, `daily_predictions`,
`weather_multiplier`, `weather_reason`, `explanation`, and `explanation_source`.

## Small ML pipeline

The seven forecast days are **today through today + 6 days**, using PostgreSQL's
current date. Training excludes today's incomplete sales. It reads up to the
previous 365 completed days, aggregates all batches of a medicine, and inserts
zero-sales days between the first sale and yesterday.

For at least 56 calendar days of history, `RandomForestRegressor` predicts one day
at a time, using yesterday's sales, sales a week ago, previous 7-day and 28-day
averages, weekday, and month. Rolling inputs are shifted before training to avoid
using the target day's sales. The next predicted day is added to the input history
for subsequent predictions. A fixed random seed makes results reproducible.

For shorter histories, the mean of up to the last 14 days supplies a clear fallback.
With no completed sales, demand is zero; the owner's reorder level still sets a
minimum stock target. Daily predictions are decimal estimates; the full seven-day
total is rounded up once for purchasing whole units.

This is an educational baseline, not a validated production demand model. Recorded
sales can understate demand during stockouts. Promotions, lead times, returns,
supplier availability and batch expiry during the forecast window are not model
features. Medicines with a few early sales followed by a long inactive period
can have enough calendar history for ML despite very little signal.

## Reorder calculation

```text
usable_stock = purchased units - sold units, across batches expiring today or later
adjusted_demand = ceil(predicted_demand × weather_multiplier)
target_stock = max(adjusted_demand, medicine.reorder_level)
recommended_reorder_quantity = max(0, target_stock - usable_stock)
```

`current_stock` includes expired units for transparency; `usable_stock` excludes
them. The reorder level is a minimum target, not an additional safety stock buffer.
Example: forecast 25, hot-weather multiplier 1.25, usable stock 18, reorder level
10 → adjusted demand 32 → proposed order 14. Review suggestions before purchasing.

## Weather

The application requests daily maximum/minimum temperatures and rainfall for the
same seven dates from [Open-Meteo's forecast API](https://open-meteo.com/en/docs),
using the owner's stored latitude and longitude. The public non-commercial endpoint
needs no API key. Successful results are cached for 30 minutes. Missing coordinates,
timeouts, malformed data, and incomplete dates return an explicit status and leave
the demand estimate unchanged.

These are illustrative demand heuristics, **not medical guidance**:

| Medicine category | Condition | Multiplier |
| --- | --- | --- |
| ORS / oral rehydration salts | Average daily maximum ≥ 32°C | 1.25 |
| Cold/cough | Average daily minimum ≤ 15°C | 1.20 |
| Cold/cough | Otherwise, at least 3 days with ≥ 1 mm rain | 1.10 |
| Other categories | No rule | 1.00 |

Rules do not compound. There is deliberately no weather rule for antibiotics.

## Optional OpenAI explanation

Set `OPENAI_API_KEY` and `OPENAI_MODEL` in the backend `.env`. Choose a model
available to your account that supports Responses API Structured Outputs; there is
no default model. The frontend invokes the API only after the explanation button
is clicked. Regular forecasts need neither credentials nor an OpenAI call.

The request follows the [official Structured Outputs guide](https://developers.openai.com/api/docs/guides/structured-outputs).
The model receives only medicine identifiers and application-authored factual
sentences. It selects and orders sentence keys, including required stock, demand
and reorder facts. The server validates all IDs and keys before rendering the
original sentences. No model-produced prose or numbers are displayed. This
constrained explanation design prevents invented quantities, swapped numerical
labels, and unsupported medical claims even if the model returns invalid content.
The API request has `store=false`, a timeout, and no automatic retries.

Missing credentials (`not_configured`), an invalid response (`invalid_response`),
or provider failure (`unavailable`) preserves local explanations. A single request
is limited to 50 medicines. `explanation_source=openai_grounded` means the model
selected the sentence ordering; `business_rules` means local fallback prose.

## Validation and limitations

Run `python -m unittest discover -s tests -p "test_forecasting.py" -v`.
The offline suite checks zero-sale days, no history, exclusion of incomplete days,
lag leakage, reproducibility, a known constant-demand case, arithmetic, expired
stock, weather rules/failures, missing API credentials, provider failure, and
rejection of unknown IDs or hallucinated quantity sentences. SQL parameter tests
check tenant scoping; the full application integration suite should additionally
exercise two real owners against PostgreSQL.

There is no claimed forecast accuracy score. A constant-series test verifies code
behavior, not predictive quality. To evaluate on realistic data, select a historical
cutoff, train only on earlier days, predict the next seven recursively, compare
against those held-out daily sales with MAE, and compare to the recent-average
baseline. Repeat across several time cutoffs; never use a random train/test split
for time series. Synthetic seasonal history is useful for the college demo but
does not establish accuracy on real pharmacies.
