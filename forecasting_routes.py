"""Authenticated forecasting endpoints. Pharmacy identity comes only from JWT."""

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query

from auth import get_current_user
from database import get_connection
from forecasting import HISTORY_DAYS, calculate_reorder, predict_demand
from restocking_explanations import add_default_explanations, add_genai_explanations
from weather import get_weather, weather_adjustment


router = APIRouter(tags=["Forecasting"])


def load_forecast_data(user_id: int, history_days=HISTORY_DAYS) -> tuple[dict, list[dict], list[dict]]:
    """Use a consistent read snapshot and scope every inventory/history join."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            cur.execute("""
                SELECT pharmacy_id, pharmacy_name, latitude, longitude, CURRENT_DATE
                FROM pharmacies WHERE user_id = %s
            """, (user_id,))
            row = cur.fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="No pharmacy found for this user")
            pharmacy = dict(zip(
                ["pharmacy_id", "pharmacy_name", "latitude", "longitude", "today"], row))
            pharmacy_id = pharmacy["pharmacy_id"]
            cur.execute("""
                WITH stock AS (
                    SELECT batch_id, current_stock, pharmacy_id
                    FROM current_inventory_view WHERE pharmacy_id = %s
                ), owned_batches AS (
                    SELECT * FROM batches WHERE pharmacy_id = %s
                )
                SELECT m.medicine_id, m.medicine_name, m.category, m.reorder_level,
                    COALESCE(SUM(i.current_stock), 0) AS current_stock,
                    COALESCE(SUM(CASE WHEN b.expiry_date >= CURRENT_DATE
                        THEN i.current_stock ELSE 0 END), 0) AS usable_stock
                FROM medicines m
                LEFT JOIN owned_batches b ON b.medicine_id = m.medicine_id AND b.pharmacy_id = m.pharmacy_id
                LEFT JOIN stock i ON i.batch_id = b.batch_id AND i.pharmacy_id = m.pharmacy_id
                WHERE m.pharmacy_id = %s
                GROUP BY m.medicine_id, m.medicine_name, m.category, m.reorder_level
                ORDER BY m.medicine_name, m.medicine_id
            """, (pharmacy_id, pharmacy_id, pharmacy_id))
            medicines = [dict(zip(
                ["medicine_id", "medicine_name", "category", "reorder_level", "current_stock", "usable_stock"],
                row)) for row in cur.fetchall()]
            cur.execute("""
                SELECT m.medicine_id, s.sale_date::date, SUM(si.quantity)
                FROM sale_items si
                JOIN sales s ON s.sale_id = si.sale_id
                JOIN batches b ON b.batch_id = si.batch_id AND b.pharmacy_id = s.pharmacy_id
                JOIN medicines m ON m.medicine_id = b.medicine_id AND m.pharmacy_id = b.pharmacy_id
                WHERE s.pharmacy_id = %s AND s.sale_date >= CURRENT_DATE - %s
                    AND s.sale_date < CURRENT_DATE
                GROUP BY m.medicine_id, s.sale_date::date
                ORDER BY m.medicine_id, s.sale_date::date
            """, (pharmacy_id, history_days))
            history = [dict(zip(["medicine_id", "sale_date", "quantity"], row))
                       for row in cur.fetchall()]
    return pharmacy, medicines, history


@router.get('/forecast/evaluation')
def evaluate_forecast(medicine_id: int = Query(gt=0), current_user=Depends(get_current_user)):
    from forecast_evaluation import evaluate_demand
    pharmacy, medicines, history = load_forecast_data(current_user['user_id'], HISTORY_DAYS+28)
    medicine = next((m for m in medicines if m['medicine_id'] == medicine_id), None)
    if medicine is None:
        raise HTTPException(404, 'Medicine not found')
    result = evaluate_demand([r for r in history if r['medicine_id'] == medicine_id], pharmacy['today'])
    return {**result, 'medicine_id': medicine_id, 'medicine_name': medicine['medicine_name']}


def build_forecast(user_id: int, use_weather: bool = False) -> dict:
    pharmacy, medicines, history = load_forecast_data(user_id)
    today = pharmacy["today"]
    weather = (get_weather(pharmacy["latitude"], pharmacy["longitude"], today)
               if use_weather else {"status": "disabled", "message": "Weather adjustments are disabled."})
    by_medicine: dict[int, list] = {}
    for record in history:
        by_medicine.setdefault(record["medicine_id"], []).append(record)
    for item in medicines:
        for key in ("medicine_id", "reorder_level", "current_stock", "usable_stock"):
            item[key] = int(item[key] or 0)
        item.update(predict_demand(by_medicine.get(item["medicine_id"], []), today))
        multiplier, reason = weather_adjustment(item["category"], weather)
        item.update(calculate_reorder(item["predicted_demand"], item["usable_stock"],
                                      item["reorder_level"], multiplier))
        item["weather_multiplier"] = multiplier
        item["weather_reason"] = reason
    add_default_explanations(medicines)
    return {
        "horizon_days": 7,
        "generated_on": today.isoformat(),
        "forecast_start": today.isoformat(),
        "forecast_end": (today + timedelta(days=6)).isoformat(),
        "pharmacy_name": pharmacy["pharmacy_name"],
        "weather": weather,
        "medicines": medicines,
        "genai_status": "not_requested",
        "reorder_formula": "max(0, max(weather_adjusted_demand, reorder_level) - usable_stock)",
        "forecast_note": "Forecast uses completed sales days. Stockouts can make observed sales lower than actual demand.",
    }


@router.get("/forecast")
def get_forecast(use_weather: bool = False, current_user=Depends(get_current_user)):
    return build_forecast(current_user["user_id"], use_weather)


@router.post("/forecast/explain")
def explain_forecast(use_weather: bool = False, current_user=Depends(get_current_user)):
    result = build_forecast(current_user["user_id"], use_weather)
    result["genai_status"] = add_genai_explanations(result["medicines"])
    return result
