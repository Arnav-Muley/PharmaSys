"""Read-only rolling forecast evaluation; optionally use the dedicated demo."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo', action='store_true')
    parser.add_argument('--email', help='Owner email when evaluating the normal database')
    parser.add_argument('--output', type=Path, help='Write the full JSON report')
    args = parser.parse_args()
    if args.demo:
        from scripts.arnav_demo import load_demo
        email = load_demo()['DEMO_EMAIL']
    elif args.email:
        email = args.email
    else:
        parser.error('Choose --demo or supply --email')
    from database import get_connection
    from forecasting_routes import load_forecast_data
    from forecast_evaluation import evaluate_demand, metrics
    with get_connection() as conn:
        row = conn.execute('SELECT user_id FROM users WHERE lower(email)=lower(%s)', (email,)).fetchone()
        if not row:
            parser.error('Owner not found')
    pharmacy, medicines, history = load_forecast_data(row[0], 393)
    results = []
    for medicine in medicines:
        records = [r for r in history if r['medicine_id'] == medicine['medicine_id']]
        results.append({'medicine_name': medicine['medicine_name'], **evaluate_demand(records, pharmacy['today'])})
    folds = [fold for item in results for fold in item['folds']]
    actual = [f['actual_units'] for f in folds]
    report = {'pharmacy': pharmacy['pharmacy_name'], 'as_of': pharmacy['today'].isoformat(),
              'synthetic_demo': args.demo, 'medicines_evaluated': sum(bool(r['folds']) for r in results),
              'model': metrics(actual, [f['predicted_units'] for f in folds]),
              'baseline': metrics(actual, [f['baseline_units'] for f in folds]), 'medicines': results}
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({key: value for key, value in report.items() if key != 'medicines'}, indent=2))


if __name__ == '__main__':
    main()
