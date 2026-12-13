# Forecast evaluation

Measured on 24 October 2026 against the persistent, **synthetic** Arnav's Healthcare demo. This is a reproducible software backtest, not evidence of real pharmacy demand accuracy.

Four recent non-overlapping completed weeks were attempted per medicine. Each prediction used only preceding history, at least 28 days and at most 365 days. The same seven-day totals and rounding as the live forecaster were used. The baseline was the preceding 14-day mean times seven. Weather was excluded.

14 of 20 medicines had at least one eligible test window: 44 medicine-week predictions in total. The remaining medicines lacked enough history. Across these windows, observed sales totalled 409 units.

| Metric | Shipped forecast (Random Forest / fallback) | Recent-average baseline |
| --- | ---: | ---: |
| MAE, units per medicine-week | 12.636 | 11.909 |
| RMSE, units per medicine-week | 16.238 | 15.791 |
| Bias, units per medicine-week | +11.591 | +11.500 |
| WAPE | 135.94% | 128.12% |
| Predicted units | 919 | 915 |

The shipped forecast had approximately **6.1% higher MAE** than the baseline on this sample. Both overpredicted. These results do not justify claiming the Random Forest is more accurate than a recent average.

The seed contains synthetic history, and later days without transactions are interpreted as zero sales. Incomplete imports, inactivity and stockouts can all reduce observed sales. This test measures the recorded-sales proxy, not unmet customer demand. A WAPE greater than 100% is valid when absolute errors exceed the observed total; it is not converted into an “accuracy percentage.”

The Forecast screen shows individual medicines, test dates, actual/predicted/baseline totals, metrics and history coverage. Results change as new days and transactions are recorded. Use `scripts/evaluate_forecasts.py --demo --output .local-runtime/forecast-evaluation.json` to regenerate the complete report without writing to the database.

Validation includes no future-data leakage, zero-sales denominators, sparse and insufficient history, deterministic baseline comparison, owner isolation, and browser interaction with the evaluation controls.
