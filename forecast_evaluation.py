"""Chronological, non-overlapping seven-day backtests of the shipped forecaster."""
from datetime import timedelta
from math import ceil, sqrt

from forecasting import daily_sales_series, predict_demand


def metrics(actual, predicted):
    if not actual:
        return None
    errors = [p-a for a, p in zip(actual, predicted)]
    total = sum(actual)
    return {
        'mae': round(sum(abs(e) for e in errors)/len(errors), 3),
        'rmse': round(sqrt(sum(e*e for e in errors)/len(errors)), 3),
        'bias': round(sum(errors)/len(errors), 3),
        'wape_percent': round(100*sum(abs(e) for e in errors)/total, 2) if total else None,
        'actual_units': total, 'predicted_units': sum(predicted), 'windows': len(actual),
    }


def evaluate_demand(records, as_of):
    """Four completed weeks; each fit sees only records before its forecast origin.

    Metrics use rounded seven-day order-demand totals, matching predict_demand.
    Missing dates after the first sale are assumed zero, as in the live model.
    Historical weather is intentionally excluded: current weather is not a backtest.
    """
    folds = []
    for weeks_ago in range(4, 0, -1):
        origin = as_of-timedelta(days=7*weeks_ago)
        end = origin+timedelta(days=7)
        train = [r for r in records if r['sale_date'] < origin]
        history = daily_sales_series(train, origin)
        if len(history) < 28:
            continue
        prediction = predict_demand(train, origin)
        actual = int(sum(r['quantity'] for r in records if origin <= r['sale_date'] < end))
        baseline = max(0, ceil(round(float(history.tail(14).mean())*7, 6)))
        folds.append({'start': origin.isoformat(), 'end': (end-timedelta(days=1)).isoformat(),
                      'history_days': len(history), 'method': prediction['method'],
                      'actual_units': actual, 'predicted_units': prediction['predicted_demand'],
                      'baseline_units': baseline})
    actual = [f['actual_units'] for f in folds]
    model = metrics(actual, [f['predicted_units'] for f in folds])
    baseline = metrics(actual, [f['baseline_units'] for f in folds])
    improvement = None
    if baseline and baseline['mae']:
        improvement = round(100*(baseline['mae']-model['mae'])/baseline['mae'], 2)
    return {'status': 'evaluated' if folds else 'insufficient_history', 'as_of': as_of.isoformat(),
            'model': model, 'baseline': baseline, 'mae_improvement_percent': improvement,
            'folds': folds, 'horizon_days': 7,
            'note': 'Backtest of corrected recorded sales, before weather adjustments. Returns are not deducted from demand history. '
                    'Missing dates are assumed zero sales. Stockouts and incomplete imports can bias results; synthetic demo scores do not establish real-world accuracy.',
            'methodology': 'Up to four non-overlapping completed weeks, each trained only on earlier data (at least 28 days). '
                           'Baseline: the previous 14-day average multiplied by seven. MAE and RMSE are units per week; lower is better. '
                           'WAPE is absolute error divided by actual units and is unavailable when actual units total zero.'}
