"""Small, explainable demand model. Stock/reorder decisions are separate from ML."""

from datetime import date, timedelta
from math import ceil

import pandas as pd
from sklearn.ensemble import RandomForestRegressor


HORIZON_DAYS = 7
HISTORY_DAYS = 365
FEATURES = ["lag_1", "lag_7", "average_7", "average_28", "weekday", "month"]


def daily_sales_series(records: list[dict], forecast_start: date) -> pd.Series:
    """Keep completed days only and include zero-sale days in the averages."""
    if not records:
        return pd.Series(dtype=float)
    frame = pd.DataFrame(records)
    frame["sale_date"] = pd.to_datetime(frame["sale_date"]).dt.normalize()
    start = pd.Timestamp(forecast_start)
    frame = frame[(frame["sale_date"] < start)
                  & (frame["sale_date"] >= start - pd.Timedelta(days=HISTORY_DAYS))]
    if frame.empty:
        return pd.Series(dtype=float)
    totals = frame.groupby("sale_date")["quantity"].sum().astype(float)
    index = pd.date_range(totals.index.min(), start - pd.Timedelta(days=1), freq="D")
    return totals.reindex(index, fill_value=0.0)


def training_features(series: pd.Series) -> pd.DataFrame:
    # Shift BEFORE rolling: the target day's sales must not leak into its inputs.
    previous = series.shift(1)
    return pd.DataFrame({
        "lag_1": previous,
        "lag_7": series.shift(7),
        "average_7": previous.rolling(7).mean(),
        "average_28": previous.rolling(28).mean(),
        "weekday": series.index.dayofweek,
        "month": series.index.month,
    })


def predict_demand(records: list[dict], forecast_start: date) -> dict:
    """Predict today and the following six days from completed daily sales.

    A separate model per medicine keeps this understandable in a college viva.
    With fewer than 56 observed calendar days, use the recent average instead.
    Sales are a proxy for demand; stockouts and unrecorded sales limit accuracy.
    """
    series = daily_sales_series(records, forecast_start)
    history_days = len(series)
    if series.empty or series.sum() == 0:
        predictions = [0.0] * HORIZON_DAYS
        method = "no_sales_history" if series.empty else "recent_average"
    elif history_days < 56:
        predictions = [float(series.tail(14).mean())] * HORIZON_DAYS
        method = "recent_average"
    else:
        features = training_features(series).dropna()
        model = RandomForestRegressor(
            n_estimators=80, max_depth=8, min_samples_leaf=3,
            random_state=42, n_jobs=1,
        )
        model.fit(features[FEATURES], series.loc[features.index])
        history = series.tolist()
        predictions = []
        for offset in range(HORIZON_DAYS):
            day = forecast_start + timedelta(days=offset)
            inputs = pd.DataFrame([{
                "lag_1": history[-1],
                "lag_7": history[-7],
                "average_7": sum(history[-7:]) / 7,
                "average_28": sum(history[-28:]) / 28,
                "weekday": day.weekday(),
                "month": day.month,
            }], columns=FEATURES)
            prediction = max(0.0, float(model.predict(inputs)[0]))
            predictions.append(prediction)
            history.append(prediction)
        method = "random_forest"

    # Round only after summing all days so tiny daily fractions are not inflated.
    total = max(0, ceil(round(sum(predictions), 6)))
    return {
        "predicted_demand": total,
        "daily_predictions": [
            {"date": (forecast_start + timedelta(days=i)).isoformat(),
             "predicted_units": round(value, 2)}
            for i, value in enumerate(predictions)
        ],
        "method": method,
        "history_days": history_days,
    }


def calculate_reorder(predicted_demand: int, usable_stock: int,
                      reorder_level: int, weather_multiplier: float = 1.0) -> dict:
    """Minimum target = larger of forecast demand and owner's reorder level.

    Expired stock is excluded by the database query before this function runs.
    Weather applies once; neither the model nor GenAI chooses order quantities.
    """
    adjusted = max(0, ceil(round(predicted_demand * weather_multiplier, 6)))
    target = max(adjusted, reorder_level)
    return {
        "weather_adjusted_demand": adjusted,
        "target_stock": target,
        "recommended_reorder_quantity": max(0, target - usable_stock),
    }
