"""Streaming regional GTFS trim reused by automatic public-feed refresh."""
import csv,io,time,zipfile
from pathlib import Path
SCAN_SECONDS=100
MAX_MEMBER=550*1024*1024
MAX_ARCHIVE_UNPACKED=600*1024*1024
OUTPUT_LIMIT=30*1024*1024
BUFFER_LON=.032
BUFFER_LAT=.018
class BudgetError(ValueError):pass

def _rows(zf: zipfile.ZipFile, name: str, started: float, scan_deadline: float):
    with zf.open(name) as member:
        text = io.TextIOWrapper(member, encoding="utf-8-sig", newline="")
        reader = csv.DictReader(text)
        if not reader.fieldnames:
            raise ValueError(f"missing header in {name}")
        for row in reader:
            if time.monotonic() - started > scan_deadline:
                raise BudgetError("archive scan exceeded 100-second budget")
            yield {str(k): str(v or "").strip() for k, v in row.items() if k is not None}


def _entry(infos: dict[str, zipfile.ZipInfo], name: str) -> str:
    found = [candidate for candidate in infos if candidate.rsplit("/", 1)[-1] == name]
    if len(found) != 1:
        raise ValueError(f"expected exactly one archive member named {name}")
    return found[0]


def _write_csv(zf: zipfile.ZipFile, name: str, rows: list[dict], headers: list[str]):
    with zf.open(name, "w") as raw:
        text = io.TextIOWrapper(raw, encoding="utf-8", newline="")
        writer = csv.DictWriter(text, fieldnames=headers, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        text.flush()


def trim(source_zip: Path, output_zip: Path, bounds) -> dict:
    BBOX_W,BBOX_S,BBOX_E,BBOX_N=bounds
    started = time.monotonic()
    scan_deadline = SCAN_SECONDS
    with zipfile.ZipFile(source_zip) as source:
        listing = source.infolist()
        if len(listing) > 2048:
            raise ValueError("source archive contains too many members")
        members = {}
        unpacked = 0
        for info in listing:
            if info.is_dir():
                continue
            path = info.filename.replace("\\", "/")
            parts = path.split("/")
            if path.startswith("/") or ".." in parts or ":" in parts[0]:
                raise ValueError("unsafe path in source archive")
            if info.flag_bits & 1:
                raise ValueError("encrypted source member")
            if info.file_size > MAX_MEMBER:
                raise ValueError(f"source member exceeds 550 MiB: {parts[-1]}")
            unpacked += info.file_size
            if unpacked > MAX_ARCHIVE_UNPACKED:
                raise ValueError("source archive exceeds 600 MiB uncompressed")
            members[path] = info

        names = {base: _entry(members, base) for base in
                 ("agency.txt", "stops.txt", "routes.txt", "trips.txt", "stop_times.txt")}
        for optional in ("calendar.txt", "calendar_dates.txt", "transfers.txt"):
            try:
                names[optional] = _entry(members, optional)
            except ValueError:
                pass

        stops_all, region_ids, core_region_ids = [], set(), set()
        west, south, east, north = BBOX_W - BUFFER_LON, BBOX_S - BUFFER_LAT, BBOX_E + BUFFER_LON, BBOX_N + BUFFER_LAT
        for row in _rows(source, names["stops.txt"], started, scan_deadline):
            try:
                lon, lat = float(row["stop_lon"]), float(row["stop_lat"])
            except (KeyError, ValueError):
                continue
            if west <= lon <= east and south <= lat <= north:
                stops_all.append(row)
                region_ids.add(row["stop_id"])
                if BBOX_W <= lon <= BBOX_E and BBOX_S <= lat <= BBOX_N:
                    core_region_ids.add(row["stop_id"])
        if not region_ids:
            raise ValueError("no source stops inside Moskovsky bbox plus 2 km buffer")

        agency_rows = list(_rows(source, names["agency.txt"], started, scan_deadline))
        if not agency_rows or any(row.get("agency_timezone") != "Europe/Moscow" for row in agency_rows):
            raise ValueError("feed agency timezone is not Europe/Moscow")
        route_rows = list(_rows(source, names["routes.txt"], started, scan_deadline))
        routes = {row.get("route_id"): row for row in route_rows}
        trip_rows, trip_ids_by_service = {}, {}
        for row in _rows(source, names["trips.txt"], started, scan_deadline):
            if row.get("route_id") in routes and row.get("trip_id"):
                trip_rows[row["trip_id"]] = row

        times_by_trip, seen_stops_by_trip = {}, {}
        for row in _rows(source, names["stop_times.txt"], started, scan_deadline):
            trip_id, stop_id = row.get("trip_id"), row.get("stop_id")
            if trip_id not in trip_rows or stop_id not in region_ids:
                continue
            times_by_trip.setdefault(trip_id, []).append(row)
            seen_stops_by_trip.setdefault(trip_id, set()).add(stop_id)
        retained_trip_ids = {tid for tid, ids in seen_stops_by_trip.items() if len(ids) >= 2}
        if not retained_trip_ids:
            raise ValueError("no trips serve at least two regional stops")
        selected_times = []
        for trip_id in retained_trip_ids:
            rows = times_by_trip[trip_id]
            rows.sort(key=lambda r: int(r["stop_sequence"]))
            prev_arrival = prev_departure = -1
            for row in rows:
                arrival = _time_seconds(row["arrival_time"])
                departure = _time_seconds(row["departure_time"])
                if arrival < prev_arrival or departure < prev_departure or departure < arrival:
                    raise ValueError(f"non-chronological regional schedule for trip {trip_id}")
                prev_arrival, prev_departure = arrival, departure
                selected_times.append(row)
        selected_trips = [trip_rows[tid] for tid in sorted(retained_trip_ids)]
        route_ids = {row["route_id"] for row in selected_trips}
        selected_routes = [row for row in route_rows if row.get("route_id") in route_ids]
        service_ids = {row["service_id"] for row in selected_trips}
        calendar_rows, calendar_dates_rows = [], []
        if "calendar.txt" in names:
            calendar_rows = [r for r in _rows(source, names["calendar.txt"], started, scan_deadline)
                             if r.get("service_id") in service_ids]
        if "calendar_dates.txt" in names:
            calendar_dates_rows = [r for r in _rows(source, names["calendar_dates.txt"], started, scan_deadline)
                                   if r.get("service_id") in service_ids]

        headers = {}
        for key, path in names.items():
            with source.open(path) as member:
                reader = csv.reader(io.TextIOWrapper(member, encoding="utf-8-sig", newline=""))
                headers[key] = next(reader)
        # Keep the useful GTFS semantics while dropping source extensions that
        # inflate stop_times beyond the existing parser's per-member limit.
        compact_headers = {
            "agency.txt": [c for c in ("agency_id", "agency_name", "agency_url", "agency_timezone", "agency_lang") if c in headers["agency.txt"]],
            "stops.txt": [c for c in ("stop_id", "stop_name", "stop_lat", "stop_lon", "location_type", "parent_station", "wheelchair_boarding") if c in headers["stops.txt"]],
            "routes.txt": [c for c in ("route_id", "agency_id", "route_short_name", "route_long_name", "route_type", "route_color", "route_text_color") if c in headers["routes.txt"]],
            "trips.txt": [c for c in ("route_id", "service_id", "trip_id", "trip_headsign", "direction_id", "block_id", "shape_id") if c in headers["trips.txt"]],
            "stop_times.txt": [c for c in ("trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence", "pickup_type", "drop_off_type") if c in headers["stop_times.txt"]],
        }
        for optional in ("calendar.txt", "calendar_dates.txt"):
            if optional in headers:
                compact_headers[optional] = (["service_id", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "start_date", "end_date"]
                                             if optional == "calendar.txt" else [c for c in ("service_id", "date", "exception_type") if c in headers[optional]])
        output_rows = {"agency.txt": agency_rows, "stops.txt": stops_all, "routes.txt": selected_routes,
                       "trips.txt": selected_trips, "stop_times.txt": selected_times,
                       "calendar.txt": calendar_rows, "calendar_dates.txt": calendar_dates_rows}
        if 'transfers.txt' in names:
            transfers=[]
            for row in _rows(source,names['transfers.txt'],started,scan_deadline):
                if row.get('from_stop_id') not in region_ids or row.get('to_stop_id') not in region_ids:continue
                if any(row.get(k) and row[k] not in retained_trip_ids for k in ('from_trip_id','to_trip_id')):continue
                if any(row.get(k) and row[k] not in route_ids for k in ('from_route_id','to_route_id')):continue
                transfers.append(row)
            output_rows['transfers.txt']=transfers
            compact_headers['transfers.txt']=[k for k in ('from_stop_id','to_stop_id','transfer_type','min_transfer_time','from_route_id','to_route_id','from_trip_id','to_trip_id') if k in headers['transfers.txt']]
        with zipfile.ZipFile(output_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as out:
            for name, rows in output_rows.items():
                if name in compact_headers:
                    _write_csv(out, name, rows, compact_headers[name])
    size = output_zip.stat().st_size
    if size > OUTPUT_LIMIT:
        output_zip.unlink(missing_ok=True)
        raise ValueError("compact GTFS exceeds parser's 30 MiB limit")
    return {"stops": len(stops_all), "stops_inside_study_bbox": len(core_region_ids),
            "stops_in_2km_buffer_only": len(region_ids - core_region_ids),
            "trips": len(selected_trips), "routes": len(selected_routes),
            "stop_times": len(selected_times), "service_ids": len(service_ids),
            "zip_bytes": size, "scan_seconds": round(time.monotonic() - started, 3),
            "bbox_wsen_with_buffer": [west, south, east, north], "bbox_wsen_study": [BBOX_W, BBOX_S, BBOX_E, BBOX_N]}


def _time_seconds(value: str) -> int:
    parts = value.split(":")
    if len(parts) != 3:
        raise ValueError("invalid GTFS time")
    h, m, s = map(int, parts)
    if h > 99 or m > 59 or s > 59:
        raise ValueError("invalid GTFS time")
    return h * 3600 + m * 60 + s


