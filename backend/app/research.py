"""Bounded, deterministic research calculations with no network or application state.

Contracts:
* ``normalize_footfall(rows)`` validates measured count intervals and returns the
  latest row for each (observation_id, source), with a measured count/minute rate.
  It never generates rows or zero rates for missing observations.
* ``parse_gtfs_zip(data)`` parses a bounded GTFS ZIP byte string into indexed,
  plain dictionaries. ``gtfs_departures`` returns active departures at nearby
  stops for one local service date; ``gtfs_direct_journeys`` returns same-trip,
  chronological rides between nearby stop sets and explicitly makes no transfer
  inference. GTFS service dates use the feed's agency timezone (Europe/Moscow).
* ``huff_shares(candidates, beta=1)`` returns dimensionless attraction shares,
  including an outside alternative. Monetary outputs are only added when a
  positive explicit budget is supplied.
* ``forecast_revenue(rows)`` fits per-location linear trends on earlier monthly
  periods and evaluates a shared temporal holdout, comparing against per-location
  training means. It blocks sparse data and models that lose to that baseline.
"""
from __future__ import annotations

import csv
import io
import itertools
import math
import re
import zipfile
from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime
from typing import Any

MAX_GTFS_COMPRESSED = 30 * 1024 * 1024
MAX_GTFS_UNCOMPRESSED = 100 * 1024 * 1024
MAX_GTFS_FILE = 20 * 1024 * 1024
MAX_GTFS_FILES = 64
MAX_GTFS_ROWS = 1_000_000


def _finite(value: Any, name: str, *, minimum: float | None = None) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be numeric") from exc
    if not math.isfinite(result) or (minimum is not None and result < minimum):
        raise ValueError(f"{name} is outside its valid range")
    return result


def _iso_datetime(value: Any, name: str) -> datetime:
    try:
        result = datetime.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an ISO datetime") from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError(f"{name} must include a timezone")
    return result


def normalize_footfall(rows: Iterable[dict[str, Any]], *, max_rows: int = 100_000) -> list[dict[str, Any]]:
    """Validate measured footfall intervals and deduplicate by observation/source.

    Required keys: observation_id, source, start, end, lon, lat, count, method.
    Optional ``updated_at`` selects the newest correction; ties keep the first.
    Rate is count divided by elapsed minutes, never an inferred proxy.
    """
    latest: dict[tuple[str, str], tuple[datetime, int, dict[str, Any]]] = {}
    for index, raw in enumerate(rows):
        if index >= max_rows:
            raise ValueError("footfall row limit exceeded")
        if not isinstance(raw, dict):
            raise TypeError("each footfall observation must be an object")
        identity, source, method = (str(raw.get(key, "")).strip() for key in ("observation_id", "source", "method"))
        if not identity or not source or not method:
            raise ValueError("observation_id, source and method are required")
        start, end = _iso_datetime(raw.get("start"), "start"), _iso_datetime(raw.get("end"), "end")
        minutes = (end - start).total_seconds() / 60
        if not math.isfinite(minutes) or minutes <= 0:
            raise ValueError("end must be later than start")
        lon, lat = _finite(raw.get("lon"), "lon"), _finite(raw.get("lat"), "lat")
        if not -180 <= lon <= 180 or not -90 <= lat <= 90:
            raise ValueError("coordinates outside valid bounds")
        count_value = _finite(raw.get("count"), "count", minimum=0)
        if not count_value.is_integer() or count_value > 100_000_000:
            raise ValueError("count must be a bounded whole number")
        updated = _iso_datetime(raw.get("updated_at", raw.get("end")), "updated_at")
        key = (identity, source)
        normalized = {"observation_id": identity, "source": source, "start": start.isoformat(), "end": end.isoformat(),
                      "lon": lon, "lat": lat, "count": int(count_value), "method": method,
                      "minutes": minutes, "rate_per_minute": count_value / minutes, "updated_at": updated.isoformat()}
        old = latest.get(key)
        if old is None or updated > old[0]:
            latest[key] = (updated, index, normalized)
    return [item[2] for item in sorted(latest.values(), key=lambda item: item[1])]


def _csv_rows(zf: zipfile.ZipFile, names: set[str], filename: str, *, required: bool = False) -> list[dict[str, str]]:
    if filename not in names:
        if required:
            raise ValueError(f"GTFS is missing {filename}")
        return []
    with zf.open(filename) as member:
        text = io.TextIOWrapper(member, encoding="utf-8-sig", newline="")
        reader = csv.DictReader(text)
        if not reader.fieldnames:
            raise ValueError(f"GTFS {filename} has no header")
        result = []
        for row in reader:
            if len(result) >= MAX_GTFS_ROWS:
                raise ValueError(f"GTFS {filename} row limit exceeded")
            result.append({str(k): str(v or "").strip() for k, v in row.items() if k is not None})
        return result


def _gtfs_date(value: str, field: str) -> date:
    try:
        return datetime.strptime(value, "%Y%m%d").date()
    except (TypeError, ValueError) as exc:
        raise ValueError(f"invalid GTFS {field} date") from exc


def _gtfs_time(value: str) -> int:
    match = re.fullmatch(r"(\d{1,3}):(\d{2}):(\d{2})", value)
    if not match:
        raise ValueError("GTFS time must use HH:MM:SS with hours up to 99")
    hours, minutes, seconds = map(int, match.groups())
    if hours > 99 or minutes > 59 or seconds > 59:
        raise ValueError("invalid GTFS time")
    return hours * 3600 + minutes * 60 + seconds


def parse_gtfs_zip(data: bytes) -> dict[str, Any]:
    """Parse a GTFS ZIP bytestring with compressed/uncompressed/member/row bounds."""
    if not isinstance(data, bytes) or len(data) > MAX_GTFS_COMPRESSED:
        raise ValueError("GTFS ZIP must be bytes and at most 30 MiB compressed")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as exc:
        raise ValueError("invalid GTFS ZIP") from exc
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_GTFS_FILES:
            raise ValueError("GTFS ZIP has too many files")
        total = 0
        names: set[str] = set()
        for info in infos:
            name = info.filename.replace("\\", "/")
            parts = name.split("/")
            if name.startswith("/") or ".." in parts or re.match(r"^[A-Za-z]:", name):
                raise ValueError("GTFS ZIP contains an unsafe path")
            if info.flag_bits & 1:
                raise ValueError("encrypted GTFS files are not supported")
            if info.is_dir():
                continue
            if info.file_size > MAX_GTFS_FILE:
                raise ValueError("GTFS ZIP member exceeds 20 MiB")
            total += info.file_size
            if total > MAX_GTFS_UNCOMPRESSED:
                raise ValueError("GTFS ZIP exceeds 100 MiB uncompressed")
            if name in names:
                raise ValueError("GTFS ZIP has duplicate file names")
            names.add(name)
        # Verify actual decompressed byte counts too; central-directory sizes are
        # untrusted and must not be the only defense against a ZIP bomb.
        actual_total = 0
        for info in infos:
            if info.is_dir():
                continue
            actual_file = 0
            with zf.open(info) as member:
                while chunk := member.read(64 * 1024):
                    actual_file += len(chunk)
                    actual_total += len(chunk)
                    if actual_file > MAX_GTFS_FILE or actual_total > MAX_GTFS_UNCOMPRESSED:
                        raise ValueError("GTFS ZIP exceeds actual uncompressed size limits")
            if actual_file != info.file_size:
                raise ValueError("GTFS ZIP member size does not match its metadata")
        # Accept standard root files only, avoiding ambiguous nested feeds.
        allowed = {"agency.txt", "stops.txt", "routes.txt", "trips.txt", "stop_times.txt", "calendar.txt", "calendar_dates.txt", "transfers.txt"}
        if not names <= allowed:
            raise ValueError("GTFS ZIP contains unsupported or nested files")
        agency = _csv_rows(zf, names, "agency.txt", required=True)
        if not agency or any(row.get("agency_timezone") != "Europe/Moscow" for row in agency):
            raise ValueError("all GTFS agencies must declare Europe/Moscow timezone")
        stops = _csv_rows(zf, names, "stops.txt", required=True)
        routes = _csv_rows(zf, names, "routes.txt", required=True)
        trips = _csv_rows(zf, names, "trips.txt", required=True)
        stop_times = _csv_rows(zf, names, "stop_times.txt", required=True)
        calendar = _csv_rows(zf, names, "calendar.txt")
        exceptions = _csv_rows(zf, names, "calendar_dates.txt")
        transfers = _csv_rows(zf, names, "transfers.txt")
    stop_index = {}
    for row in stops:
        sid = row.get("stop_id", "")
        lon, lat = _finite(row.get("stop_lon"), "stop_lon"), _finite(row.get("stop_lat"), "stop_lat")
        if not sid or sid in stop_index or not -180 <= lon <= 180 or not -90 <= lat <= 90:
            raise ValueError("invalid or duplicate GTFS stop")
        stop_index[sid] = {**row, "lon_num": lon, "lat_num": lat}
    route_ids = {row.get("route_id") for row in routes}
    trip_index = {}
    for row in trips:
        tid, service, route = row.get("trip_id"), row.get("service_id"), row.get("route_id")
        if not tid or tid in trip_index or not service or route not in route_ids:
            raise ValueError("invalid or duplicate GTFS trip")
        trip_index[tid] = row
    parsed_times = []
    for row in stop_times:
        tid, sid = row.get("trip_id"), row.get("stop_id")
        if tid not in trip_index or sid not in stop_index:
            raise ValueError("GTFS stop_time references an unknown trip or stop")
        arrival, departure = _gtfs_time(row.get("arrival_time", "")), _gtfs_time(row.get("departure_time", ""))
        try:
            sequence = int(row.get("stop_sequence", ""))
        except ValueError as exc:
            raise ValueError("invalid GTFS stop_sequence") from exc
        if sequence < 0 or departure < arrival:
            raise ValueError("invalid GTFS stop_time order")
        parsed_times.append({**row, "arrival_seconds": arrival, "departure_seconds": departure, "sequence_num": sequence})
    service_index = {}
    for row in calendar:
        service = row.get("service_id", "")
        if not service or service in service_index:
            raise ValueError("invalid or duplicate GTFS calendar service")
        _gtfs_date(row.get("start_date", ""), "start")
        _gtfs_date(row.get("end_date", ""), "end")
        if row['start_date']>row['end_date'] or any(row.get(day) not in ('0','1') for day in ('monday','tuesday','wednesday','thursday','friday','saturday','sunday')):raise ValueError('invalid GTFS calendar weekdays or date range')
        service_index[service] = row
    exception_index = defaultdict(dict)
    for row in exceptions:
        service, kind = row.get("service_id", ""), row.get("exception_type", "")
        if not service or kind not in ("1", "2"):
            raise ValueError("invalid GTFS calendar exception")
        exception_index[service][_gtfs_date(row.get("date", ""), "exception").isoformat()] = kind
    services = set(service_index) | set(exception_index)
    if any(row.get("service_id") not in services for row in trips):
        raise ValueError("GTFS trips reference an unknown service")
    for rule in transfers:
        if rule.get('from_stop_id') not in stop_index or rule.get('to_stop_id') not in stop_index or rule.get('transfer_type','0') not in ('0','1','2','3','4','5'):raise ValueError('invalid GTFS transfer rule')
        for field,index in (('from_trip_id',trip_index),('to_trip_id',trip_index),('from_route_id',route_ids),('to_route_id',route_ids)):
            if rule.get(field) and rule[field] not in index:raise ValueError('GTFS transfer references an unknown trip or route')
        if rule.get('min_transfer_time') and (not rule['min_transfer_time'].isdigit() or int(rule['min_transfer_time'])>86400):raise ValueError('invalid GTFS minimum transfer time')
    return {"timezone": "Europe/Moscow", "agency": agency, "stops": stop_index, "routes": {r["route_id"]: r for r in routes},
            "trips": trip_index, "stop_times": parsed_times, "calendar": service_index,
            "calendar_dates": dict(exception_index),"transfers":transfers,
            "feed_start": min([*(_gtfs_date(r["start_date"], "start") for r in calendar), *(date.fromisoformat(d) for days in exception_index.values() for d in days)], default=None).isoformat() if calendar or exception_index else None,
            "feed_end": max([*(_gtfs_date(r["end_date"], "end") for r in calendar), *(date.fromisoformat(d) for days in exception_index.values() for d in days)], default=None).isoformat() if calendar or exception_index else None}


def _service_active(feed: dict[str, Any], service_id: str, day: date) -> bool:
    exception = feed["calendar_dates"].get(service_id, {}).get(day.isoformat())
    if exception is not None:
        return exception == "1"
    row = feed["calendar"].get(service_id)
    if row is None or not _gtfs_date(row["start_date"], "start") <= day <= _gtfs_date(row["end_date"], "end"):
        return False
    weekday=('monday','tuesday','wednesday','thursday','friday','saturday','sunday')[day.weekday()]
    return row.get(weekday,row.get(weekday[:3])) == "1"


def _near_stops(feed: dict[str, Any], lon: Any, lat: Any, radius_m: Any) -> list[tuple[str, float]]:
    lon, lat, radius = _finite(lon, "lon"), _finite(lat, "lat"), _finite(radius_m, "radius_m", minimum=0)
    if not -180 <= lon <= 180 or not -90 <= lat <= 90 or radius > 100_000:
        raise ValueError("invalid coordinate or radius")
    phi1 = math.radians(lat)
    found = []
    for sid, stop in feed["stops"].items():
        phi2 = math.radians(stop["lat_num"])
        dphi, dlambda = phi2 - phi1, math.radians(stop["lon_num"] - lon)
        a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
        distance = 6_371_000 * 2 * math.asin(min(1, math.sqrt(a)))
        if distance <= radius:
            found.append((sid, distance))
    return sorted(found, key=lambda item: (item[1], item[0]))


def _service_day(value: Any) -> date:
    try:
        result = date.fromisoformat(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError("date must be ISO YYYY-MM-DD") from exc
    return result


def _hhmm_seconds(value: str) -> int:
    match = re.fullmatch(r"(\d{1,3}):(\d{2})", str(value))
    if not match or int(match.group(1)) > 99 or int(match.group(2)) > 59:
        raise ValueError("start time must be HH:MM with hours up to 99")
    return int(match.group(1)) * 3600 + int(match.group(2)) * 60


def gtfs_departures(feed: dict[str, Any], service_date: str, start_hhmm: str, lon: float, lat: float,
                    radius_m: float, limit: int = 100) -> list[dict[str, Any]]:
    """Return active departures from nearby stops; times may extend past midnight."""
    day, start, near = _service_day(service_date), _hhmm_seconds(start_hhmm), _near_stops(feed, lon, lat, radius_m)
    if not 1 <= int(limit) <= 100:
        raise ValueError("limit must be 1..100")
    distances = dict(near)
    if not distances:
        return []
    results = []
    for row in feed["stop_times"]:
        trip = feed["trips"][row["trip_id"]]
        departure = row["departure_seconds"]
        if row["stop_id"] in distances and departure >= start and _service_active(feed, trip["service_id"], day):
            results.append({"trip_id": row["trip_id"], "route_id": trip["route_id"], "stop_id": row["stop_id"],
                            "route_name": feed['routes'][trip['route_id']].get('route_short_name') or feed['routes'][trip['route_id']].get('route_long_name') or trip['route_id'],
                            "direction": trip.get('trip_headsign', ''),
                            "stop_name": feed["stops"][row["stop_id"]].get("stop_name", ""), "departure_seconds": departure,
                            "departure_time": f"{departure // 3600:02d}:{departure % 3600 // 60:02d}:{departure % 60:02d}",
                            "distance_m": distances[row["stop_id"]], "timezone": feed["timezone"]})
    return sorted(results, key=lambda row: (row["departure_seconds"], row["distance_m"], row["trip_id"]))[:int(limit)]


def gtfs_direct_journeys(feed: dict[str, Any], service_date: str, origin: tuple[float, float],
                         destination: tuple[float, float], radius_m: float = 500, limit: int = 100) -> list[dict[str, Any]]:
    """Find same-trip chronological journeys between nearby stops; no transfer search."""
    day = _service_day(service_date)
    if not 1 <= int(limit) <= 100:
        raise ValueError("limit must be 1..100")
    origins = dict(_near_stops(feed, origin[0], origin[1], radius_m))
    destinations = dict(_near_stops(feed, destination[0], destination[1], radius_m))
    by_trip: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in feed["stop_times"]:
        by_trip[row["trip_id"]].append(row)
    journeys = []
    for trip_id, rows in by_trip.items():
        trip = feed["trips"][trip_id]
        if not _service_active(feed, trip["service_id"], day):
            continue
        ordered = sorted(rows, key=lambda row: (row["sequence_num"], row["arrival_seconds"]))
        for i, first in enumerate(ordered):
            if first["stop_id"] not in origins:
                continue
            for last in ordered[i + 1:]:
                if last["stop_id"] in destinations and last["arrival_seconds"] >= first["departure_seconds"]:
                    journeys.append({"trip_id": trip_id, "route_id": trip["route_id"], "origin_stop_id": first["stop_id"],
                                     "destination_stop_id": last["stop_id"], "departure_seconds": first["departure_seconds"],
                                     "arrival_seconds": last["arrival_seconds"], "transfers": 0, "direct_only": True,
                                     "timezone": feed["timezone"]})
                    break
    return sorted(journeys, key=lambda row: (row["departure_seconds"], row["arrival_seconds"], row["trip_id"]))[:int(limit)]


def huff_shares(candidates: Iterable[dict[str, Any]], beta: float = 1, *, outside_attractiveness: float = 1,
                budget: float | None = None, max_candidates: int = 10_000) -> dict[str, Any]:
    """Calculate dimensionless Huff-style shares; monetary values require explicit budget.

    Each candidate has unique ``id``, positive ``attractiveness``, positive
    ``distance`` or ``time`` (the selected value is returned as its cost), and
    explicit ``cost_unit`` (m/km for distance; seconds/minutes for time).
    A call uses one common cost type and unit. Outside alternative is always included.
    """
    beta = _finite(beta, "beta", minimum=0)
    outside = _finite(outside_attractiveness, "outside_attractiveness", minimum=0)
    if beta == 0 or outside == 0:
        raise ValueError("beta and outside attractiveness must be positive")
    if budget is not None:
        budget = _finite(budget, "budget", minimum=0)
        if budget == 0:
            raise ValueError("budget must be positive")
    weights = []
    seen = set()
    model_cost_type = None
    model_cost_unit = None
    for index, raw in enumerate(candidates):
        if index >= max_candidates:
            raise ValueError("candidate limit exceeded")
        if not isinstance(raw, dict):
            raise TypeError("each candidate must be an object")
        identity = str(raw.get("id", "")).strip()
        if not identity or identity in seen:
            raise ValueError("candidate ids must be nonempty and unique")
        seen.add(identity)
        attractiveness = _finite(raw.get("attractiveness"), "attractiveness", minimum=0)
        cost_key = "time" if raw.get("time") is not None else "distance"
        cost_type = str(raw.get("cost_type", cost_key))
        if cost_type not in ("distance", "time"):
            raise ValueError("cost_type must be distance or time")
        if model_cost_type is not None and model_cost_type != cost_type:
            raise ValueError("all candidates in a Huff model must use the same cost_type")
        model_cost_type = cost_type
        cost_unit = str(raw.get("cost_unit", ""))
        allowed_units = {"distance": ("m", "km"), "time": ("seconds", "minutes")}[cost_type]
        if cost_unit not in allowed_units:
            raise ValueError(f"cost_unit for {cost_type} must be one of {', '.join(allowed_units)}")
        if model_cost_unit is not None and model_cost_unit != cost_unit:
            raise ValueError("all candidates in a Huff model must use the same cost_unit")
        model_cost_unit = cost_unit
        cost = _finite(raw.get(cost_key), cost_key, minimum=0)
        if attractiveness == 0 or cost == 0:
            raise ValueError("candidate attractiveness and distance/time must be positive")
        weight = attractiveness / (cost ** beta)
        if not math.isfinite(weight) or weight <= 0:
            raise ValueError("candidate utility is outside supported range")
        weights.append({"id": identity, "weight": weight, "cost": cost, "cost_type": cost_type, "cost_unit": cost_unit})
    outside_weight = outside
    maximum = max([outside_weight, *(row["weight"] for row in weights)])
    scaled_total = outside_weight / maximum + sum(row["weight"] / maximum for row in weights)
    outside_share = (outside_weight / maximum) / scaled_total
    rows = [{"id": row["id"], "share": (row["weight"] / maximum) / scaled_total,
             "cost": row["cost"], "cost_type": row["cost_type"], "cost_unit": row["cost_unit"]} for row in weights]
    result = {"candidates": rows, "outside_share": outside_share, "share_sum_including_outside": outside_share + sum(row["share"] for row in rows),
              "beta": beta, "method": "Huff attractiveness / generalized_cost^beta", "monetary": budget is not None,
              "budget": budget, "unit": "share"}
    if budget is not None:
        result["candidate_allocations"] = [{"id": row["id"], "amount": row["share"] * budget} for row in rows]
        result["outside_allocation"] = outside_share * budget
        result["unit"] = "budget allocation"
    return result


def _month(value: Any) -> date:
    try:
        result = date.fromisoformat(str(value) + "-01")
    except (TypeError, ValueError) as exc:
        raise ValueError("month must use YYYY-MM") from exc
    return result


def forecast_revenue(rows: Iterable[dict[str, Any]], *, holdout_months: int = 3, max_rows: int = 100_000) -> dict[str, Any]:
    """Temporal holdout for aggregated location/month sales; blocks weak/sparse models.

    Input rows require ``location_id``, ``month`` (YYYY-MM), and nonnegative
    aggregate ``sales``. Per-location least-squares linear trend trains only on
    pre-holdout months; metric comparison uses the same holdout for the simple
    training-mean baseline and trend model. At least 12 periods and 3 locations
    are required, with at least 9 training months per location.
    """
    aggregated: dict[tuple[str, date], float] = {}
    for index, raw in enumerate(rows):
        if index >= max_rows:
            raise ValueError("revenue row limit exceeded")
        if not isinstance(raw, dict):
            raise TypeError("each revenue row must be an object")
        location = str(raw.get("location_id", "")).strip()
        if not location:
            raise ValueError("location_id is required")
        month = _month(raw.get("month"))
        sales = _finite(raw.get("sales"), "sales", minimum=0)
        key = (location, month)
        if key in aggregated:
            raise ValueError(f"duplicate aggregate row for location/month: {location}/{month.isoformat()[:7]}")
        aggregated[key] = sales
    locations = sorted({location for location, _ in aggregated})
    months = sorted({month for _, month in aggregated})
    month_ordinals = [month.year * 12 + month.month for month in months]
    if len(month_ordinals) > 1 and any(right - left != 1 for left, right in itertools.pairwise(month_ordinals)):
        return {"status": "insufficient_data", "reason": "periods must be calendar-contiguous", "method": "per-location linear trend; temporal holdout"}
    if len(months) < 12 or len(locations) < 3 or not 1 <= holdout_months < len(months):
        return {"status": "insufficient_data", "minimum_periods": 12, "minimum_locations": 3, "method": "per-location linear trend; temporal holdout"}
    cutoff = months[-holdout_months]
    holdout = [month for month in months if month >= cutoff]
    if len(months) - len(holdout) < 9:
        return {"status": "insufficient_data", "minimum_training_periods": 9, "method": "per-location linear trend; temporal holdout"}
    actuals = []
    errors_model, errors_base = [], []
    predictions = []
    month_index = {month: idx for idx, month in enumerate(months)}
    for location in locations:
        training = [(month_index[m], aggregated[(location, m)]) for m in months if m < cutoff and (location, m) in aggregated]
        if len(training) < 9 or len(training) != len(months) - len(holdout):
            return {"status": "insufficient_data", "reason": f"location {location} has missing training months", "method": "per-location linear trend; temporal holdout"}
        missing_holdout = [m for m in holdout if (location, m) not in aggregated]
        if missing_holdout:
            return {"status": "insufficient_data", "reason": f"location {location} has missing holdout months", "method": "per-location linear trend; temporal holdout"}
        xs, ys = [x for x, _ in training], [y for _, y in training]
        xbar, ybar = sum(xs) / len(xs), sum(ys) / len(ys)
        denom = sum((x - xbar) ** 2 for x in xs)
        slope = sum((x - xbar) * (y - ybar) for x, y in training) / denom if denom else 0.0
        intercept = ybar - slope * xbar
        for month in holdout:
            actual = aggregated.get((location, month))
            if actual is None:
                continue
            prediction = max(0.0, intercept + slope * month_index[month])
            baseline = ybar
            if not math.isfinite(prediction) or not math.isfinite(baseline):
                raise ValueError("forecast result is not finite")
            errors_model.append(abs(actual - prediction)); errors_base.append(abs(actual - baseline))
            actuals.append(actual); predictions.append({"location_id": location, "month": month.isoformat()[:7], "actual": actual,
                                                          "prediction": prediction, "baseline": baseline})
    if not errors_model:
        return {"status": "insufficient_data", "reason": "holdout has no observations", "method": "per-location linear trend; temporal holdout"}
    mae, baseline_mae = sum(errors_model) / len(errors_model), sum(errors_base) / len(errors_base)
    if not math.isfinite(mae) or not math.isfinite(baseline_mae):
        raise ValueError("forecast error metric is not finite")
    if mae > baseline_mae:
        return {"status": "blocked_model_worse_than_baseline", "mae": mae, "baseline_mae": baseline_mae,
                "holdout_months": [m.isoformat()[:7] for m in holdout], "method": "per-location linear trend; temporal holdout",
                "domain": "aggregate sales by location/month; existing locations only; new locations unsupported; not causal or individual-level"}
    # Refit only after evaluation has succeeded; holdout metrics above remain frozen.
    last=months[-1];next_month=date(last.year + (last.month==12),1 if last.month==12 else last.month+1,1)
    future=[];xs=list(range(len(months)));xbar=sum(xs)/len(xs);denom=sum((x-xbar)**2 for x in xs)
    for location in locations:
        ys=[aggregated[(location,month)] for month in months];ybar=sum(ys)/len(ys)
        slope=sum((x-xbar)*(y-ybar) for x,y in zip(xs,ys))/denom
        predicted=max(0.0,ybar+slope*(len(months)-xbar))
        if not math.isfinite(predicted):raise ValueError('future prediction is not finite')
        future.append({'location_id':location,'month':next_month.isoformat()[:7],'prediction':predicted,'low':max(0.0,predicted-mae),'high':predicted+mae,'uncertainty':'holdout MAE band, not calibrated confidence interval'})
    return {"status": "available", "mae": mae, "baseline_mae": baseline_mae,
            "holdout_months": [m.isoformat()[:7] for m in holdout], "training_months": len(months) - len(holdout),
            "locations": len(locations), "predictions": predictions, "future":future,
            "prediction_interval_absolute_error": {"low": 0.0, "high": mae, "method": "empirical holdout MAE; not a calibrated probabilistic interval"},
            "method": "per-location linear trend; temporal holdout",
            "domain": "aggregate sales by location/month; existing locations only; new locations unsupported; not causal or individual-level"}
