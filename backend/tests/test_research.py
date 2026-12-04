"""Synthetic labelled controls for deterministic research algorithms."""
import io
import json
import zipfile
from datetime import date

import pytest

from app.research import (
    forecast_revenue,
    gtfs_departures,
    gtfs_direct_journeys,
    huff_shares,
    normalize_footfall,
    parse_gtfs_zip,
)


def test_measured_footfall_rate_deduplicates_latest_and_never_fills_missing():
    rows = [
        {"observation_id": "count-1", "source": "field-team", "start": "2026-01-01T10:00:00+03:00",
         "end": "2026-01-01T10:30:00+03:00", "lon": 37.6, "lat": 55.7, "count": 45, "method": "manual",
         "updated_at": "2026-01-01T11:00:00+03:00"},
        {"observation_id": "count-1", "source": "field-team", "start": "2026-01-01T10:00:00+03:00",
         "end": "2026-01-01T10:30:00+03:00", "lon": 37.6, "lat": 55.7, "count": 60, "method": "corrected manual",
         "updated_at": "2026-01-01T12:00:00+03:00"},
    ]
    result = normalize_footfall(rows)
    assert len(result) == 1
    assert result[0]["count"] == 60 and result[0]["rate_per_minute"] == pytest.approx(2)
    assert normalize_footfall([]) == []
    with pytest.raises(ValueError):
        normalize_footfall([{**rows[0], "end": "2026-01-01T10:00:00+03:00"}])


def _make_gtfs(*, traversal=False, timezone="Europe/Moscow"):
    files = {
        "agency.txt": f"agency_id,agency_name,agency_timezone\na,Тест,{timezone}\n",
        "stops.txt": "stop_id,stop_name,stop_lat,stop_lon\ns1,Центр,55.75,37.61\ns2,Парк,55.751,37.612\ns3,Далеко,56,38\n",
        "routes.txt": "route_id,route_short_name,route_type\nr1,1,3\n",
        "trips.txt": "route_id,service_id,trip_id\nr1,wk,t1\nr1,wk,t2\n",
        "stop_times.txt": "trip_id,arrival_time,departure_time,stop_id,stop_sequence\nt1,23:55:00,23:56:00,s1,1\nt1,24:20:00,24:21:00,s2,2\nt2,10:00:00,10:00:00,s2,1\nt2,10:10:00,10:10:00,s1,2\n",
        "calendar.txt": "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\nwk,1,1,1,1,1,0,0,20261001,20261031\n",
        "calendar_dates.txt": "service_id,date,exception_type\nwk,20261010,1\nwk,20261012,2\n",
    }
    if traversal:
        files["../escape.txt"] = "x"
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return stream.getvalue()


def test_gtfs_dates_exceptions_timezone_after_midnight_and_direct_only():
    feed = parse_gtfs_zip(_make_gtfs())
    assert feed["timezone"] == "Europe/Moscow"
    assert feed["feed_start"] == "2026-10-01" and feed["feed_end"] == "2026-10-31"
    feed = json.loads(json.dumps(feed))
    assert gtfs_departures(feed, "2026-10-09", "00:00", 37.61, 55.75, 500)
    assert feed["calendar_dates"]["wk"] == {"2026-10-10": "1", "2026-10-12": "2"}
    # Monday is removed by calendar_dates; Saturday is explicitly added.
    assert gtfs_departures(feed, "2026-10-12", "00:00", 37.61, 55.75, 500) == []
    departures = gtfs_departures(feed, "2026-10-10", "24:00", 37.61, 55.75, 500)
    assert len(departures) == 1 and departures[0]["departure_time"] == "24:21:00"
    direct = gtfs_direct_journeys(feed, "2026-10-10", (37.61, 55.75), (37.612, 55.751), 50)
    assert len(direct) == 1 and direct[0]["trip_id"] == "t1" and direct[0]["transfers"] == 0
    assert direct[0]["direct_only"] is True


def test_gtfs_rejects_path_traversal_and_non_moscow_agency():
    with pytest.raises(ValueError, match="unsafe path"):
        parse_gtfs_zip(_make_gtfs(traversal=True))
    data = _make_gtfs(timezone="Europe/Paris")
    with pytest.raises(ValueError, match="Europe/Moscow"):
        parse_gtfs_zip(data)


def test_huff_shares_include_outside_and_are_not_money_without_budget():
    candidates = [{"id": "a", "attractiveness": 100, "distance": 2, "cost_unit": "km"},
                  {"id": "b", "attractiveness": 50, "distance": 5, "cost_unit": "km"}]
    result = huff_shares(candidates, beta=1)
    assert result["share_sum_including_outside"] == pytest.approx(1)
    assert result["monetary"] is False and "candidate_allocations" not in result
    funded = huff_shares(candidates, beta=1, budget=1000)
    assert funded["monetary"] is True
    assert sum(row["amount"] for row in funded["candidate_allocations"]) + funded["outside_allocation"] == pytest.approx(1000)
    with pytest.raises(ValueError):
        huff_shares([{"id": "bad", "attractiveness": 0, "distance": 1, "cost_unit": "m"}])
    with pytest.raises(ValueError, match="same cost_type"):
        huff_shares([{"id": "a", "attractiveness": 1, "distance": 1, "cost_unit": "m"},
                     {"id": "b", "attractiveness": 1, "time": 1, "cost_unit": "minutes"}])


def test_revenue_temporal_holdout_beats_baseline_on_linear_synthetic_sales():
    rows = []
    for location_index in range(3):
        for month_index in range(15):
            month = date(2025 + (month_index + 1) // 12, (month_index + 1) % 12 + 1, 1).isoformat()[:7]
            rows.append({"location_id": f"store-{location_index}", "month": month,
                         "sales": 1000 + 100 * location_index + 25 * month_index})
    result = forecast_revenue(rows, holdout_months=3)
    assert result["status"] == "available"
    assert result["training_months"] == 12 and len(result["holdout_months"]) == 3
    assert result["mae"] < result["baseline_mae"]
    assert len(result["future"])==3
    assert result["future"][0]["prediction"]==pytest.approx(1375)
    sparse = forecast_revenue(rows[:8])
    assert sparse["status"] == "insufficient_data"
    with pytest.raises(ValueError, match="duplicate aggregate row"):
        forecast_revenue(rows + [rows[0]])
    missing_period = [row for row in rows if not (row["location_id"] == "store-0" and row["month"] == "2025-06")]
    assert forecast_revenue(missing_period)["status"] == "insufficient_data"


def test_revenue_model_is_blocked_when_trend_loses_to_training_mean():
    rows = []
    for location in ("a", "b", "c"):
        for i in range(15):
            value = 100 + i if i < 12 else 100
            month = date(2025 + (i + 1) // 12, (i + 1) % 12 + 1, 1).isoformat()[:7]
            rows.append({"location_id": location, "month": month, "sales": value})
    result = forecast_revenue(rows)
    assert result["status"] == "blocked_model_worse_than_baseline"
