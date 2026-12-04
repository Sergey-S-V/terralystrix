"""Collect published Rostov commercial listings from the public RBN catalogue.

The catalogue pages are publicly linked HTML, not a private API. Each offer is
accepted only when its own card publishes type, deal, area, total price and a
Rostov address. Exact OSM street+house matches add coordinates; unresolved cards
remain in the feed. No availability or address is inferred.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlencode, urljoin

HOST = "https://rnd.rbnpro.ru"
MOSKOVSKY_HOST = "https://moskovskiy.gde.ru"
MAX_BYTES = 8 * 1024 * 1024
ADDRESS_CITY_BBOX = {
    # Prepared navigation extents, stored as west,south,east,north.
    "rostov": (39.45, 47.10, 40.0, 47.45),
    "moskovsky": (37.30, 55.56, 37.46, 55.645),
}


class Cards(HTMLParser):
    """Capture only listing anchors, retaining explicit labeled card text."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self.current, self.field = [], None, None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a" and "item-one2" in attrs.get("class", ""):
            self.current = {"href": attrs.get("href", ""), "parts": [], "fields": {}}
        elif self.current is not None:
            classes = attrs.get("class", "").split()
            self.field = next((key for key in ("sale", "address", "title", "s") if key in classes), self.field)

    def handle_data(self, data):
        if self.current is not None:
            text = " ".join(data.split())
            if text:
                self.current["parts"].append(text)
                if self.field:
                    key = "area" if self.field == "s" else self.field
                    self.current["fields"].setdefault(key, []).append(text)

    def handle_endtag(self, tag):
        if self.current is not None and tag == "a":
            self.rows.append(self.current)
            self.current = None
            self.field = None


def parse_catalog(body: bytes, observed: str):
    parser = Cards()
    parser.feed(body.decode("utf-8-sig", errors="replace"))
    rows = []
    for card in parser.rows:
        fields = card["fields"]
        sale_text = " ".join(fields.get("sale", []))
        address_text = " ".join(fields.get("address", []))
        title_text = " ".join(fields.get("title", []))
        area_text = " ".join(fields.get("area", []))
        # Card sequence is explicit in the published page structure:
        # deal/type, address, total price, unit price, area.
        deal_match = re.search(r"\b(Аренда|Продажа)\b", sale_text, re.I)
        typ_match = re.search(r"\b(Помещение свободного назначения|Торговая площадь|Офис|Склад|Производство)\b", sale_text, re.I)
        address_match = re.search(r"(Ростов-на-Дону,\s*.+)", address_text, re.I)
        price_match = re.search(r"([\d\s\u00a0]+)\s*руб\.", title_text)
        area_match = re.search(r"([\d\s\u00a0]+(?:[.,]\d+)?)\s*кв\.\s*м", area_text)
        if not all((deal_match, typ_match, address_match, price_match, area_match)):
            continue
        price = int(re.sub(r"\D", "", price_match.group(1)))
        area = float(area_match.group(1).replace("\u00a0", "").replace(" ", "").replace(",", "."))
        if price <= 0 or area <= 0:
            continue
        street_address = address_match.group(1).split(",", 1)[1].strip()
        href = urljoin(HOST, card["href"])
        kind = typ_match.group(1).casefold()
        prop_type = ("office" if kind == "офис" else "warehouse" if kind == "склад" else
                     "retail" if kind == "торговая площадь" else "production" if kind == "производство" else "free_use")
        rows.append({
            "offer_key": href.rstrip("/").rsplit("/", 1)[-1], "source": "rbn-rostov",
            "name": f"{deal_match.group(1)} {typ_match.group(1)} — {street_address}",
            "address": "Ростов-на-Дону, " + street_address, "street_address": street_address,
            "deal_type": "rent" if deal_match.group(1).casefold() == "аренда" else "sale",
            "property_type": prop_type, "area_m2": area, "price_rub": price,
            "price_unit": "total", "rent_period": None,
            "source_url": href, "availability": "unknown", "coordinate_source": "unresolved",
            "extraction": "public catalogue card; displayed total price and area",
            "availability_note": "Published offer; current availability requires confirmation; not a transaction price",
            "observed_at": observed, "source_sha256": hashlib.sha256(body).hexdigest(),
        })
    return rows


def norm_street(value):
    value = value.casefold().replace("ё", "е")
    value = re.sub(r"^(?:г\.?\s*)?(?:москва|ростов-на-дону|московский|поселение московский)\s*,?\s*", "", value)
    value = re.sub(r"\b(?:ул|улица|пер|переулок|пр-кт|проспект|шоссе|б-р|бульвар)\.?\b", " ", value)
    return re.sub(r"[^а-яa-z0-9]", "", value)


def addr_key(value):
    m = re.match(r"(.+?)\s*,\s*((?:д\.?\s*)?\d[\w/.-]*(?:\s*(?:корпус|корп\.?|к|строение|стр\.?|с)\s*\d*[а-яa-z0-9]*)?)$", value.strip(), re.I)
    if not m:
        return None
    house = m.group(2).casefold().replace("ё", "е")
    house = re.sub(r"^д\.?\s*", "", house)
    house = re.sub(r"\b(?:корпус|корп\.?|к)\s*", "к", house)
    house = re.sub(r"\b(?:строение|стр\.?|с)\s*", "с", house)
    return norm_street(m.group(1)), re.sub(r"[^а-яa-z0-9/]", "", house)


def collect_addresses(city, budget=None, checkpoint_callback=None, cancel_callback=None):
    """Fetch one bounded OSM address extract for exact street+house matching."""
    if city not in ADDRESS_CITY_BBOX:
        raise ValueError("Unsupported address city")
    budget = budget or {}
    max_bytes = min(40 * 1024 * 1024, max(512 * 1024, int(budget.get("bytes", 40 * 1024 * 1024))))
    max_seconds = min(90, max(15, int(budget.get("seconds", 90))))
    if cancel_callback and cancel_callback():
        raise RuntimeError("Collection cancelled")
    bounds=budget.get('bbox',ADDRESS_CITY_BBOX[city])
    from shapely.geometry import box
    if len(bounds)!=4 or not box(*ADDRESS_CITY_BBOX[city]).covers(box(*bounds)):raise ValueError('Address scope outside supported city')
    west, south, east, north = bounds
    query = f'[out:json][timeout:60];nwr["addr:housenumber"]["addr:street"]({south},{west},{north},{east});out center tags;'
    from .automatic_sources import overpass
    body, metadata = overpass(query,max_bytes=max_bytes,max_seconds=max_seconds,pause_seconds=0)
    response = json.loads(body)
    if response.get("remark"):
        raise ValueError("Incomplete OSM address response")
    records = []
    for element in response.get("elements", []):
        tags = element.get("tags", {})
        point = element.get("center", element)
        street, house = tags.get("addr:street"), tags.get("addr:housenumber")
        if not street or not house or "lat" not in point or "lon" not in point:
            continue
        records.append({"street_address": f"{street}, {house}", "address_key": addr_key(f"{street}, {house}"),
                        "lat": point["lat"], "lon": point["lon"], "osm_type": element["type"],
                        "osm_id": element["id"], "source_url": f"https://www.openstreetmap.org/{element['type']}/{element['id']}"})
    result = {"city": city, "source": "openstreetmap-addresses", "observed_at": metadata["observed_at"],
              "data_epoch":metadata['data_epoch'],
              "records": records, "manifest": {"source_url": metadata.get('url','https://overpass-api.de/api/interpreter'),
                "method": "bounded Overpass with independent provider fallback and epoch validation",
                "provider_attempts":metadata.get('provider_attempts',[]),
                "coverage_bbox_wsen": [west, south, east, north], "records": len(records),
                "network": {"requests": metadata["requests"], "bytes": len(body)},
                "limits": {"requests": 2, "bytes": max_bytes, "seconds": max_seconds},
                "license": "ODbL, OpenStreetMap contributors"}}
    if checkpoint_callback:
        checkpoint_callback({"processed": len(records), "stage":"addresses", "pages": 1, "requests": 1, "currentcursor": None})
    return result


def match_address_records(offers, records):
    """Attach coordinates only when exact normalized street+house has one point."""
    def coordinate(row):
        try:
            lon,lat=float(row['lon']),float(row['lat'])
            return (lon,lat) if math.isfinite(lon) and math.isfinite(lat) and -180<=lon<=180 and -90<=lat<=90 else None
        except (KeyError,ValueError,TypeError):return None
    def distance(a,b):
        return math.hypot((a[0]-b[0])*math.cos(math.radians(a[1]))*111320,(a[1]-b[1])*111320)
    by_key = {}
    for record in records:
        key = record.get("address_key") or addr_key(record.get("street_address", ""))
        if key and coordinate(record):
            if isinstance(key, list): key = tuple(key)
            by_key.setdefault(tuple(key), []).append(record)
    for row in offers:
        key = addr_key(row.get("street_address", ""))
        points = by_key.get(key, [])
        unique = []
        for point in points:
            candidate = coordinate(point)
            if not any(distance(candidate,found)<=5 for found in unique):
                unique.append(candidate)
        pin=coordinate(row) if row.get('coordinate_status')=='source_pin' else None
        if pin:
            row['address_verification']='not_found' if not unique else 'ambiguous' if len(unique)>1 else 'consistent' if distance(pin,unique[0])<=100 else 'conflict'
            if row['address_verification']=='conflict':
                row['coordinate_evidence']={'listing_pin':list(pin),'osm_address':list(unique[0]),'separation_m':round(distance(pin,unique[0])), 'threshold_m':100}
                row.update(lon=None,lat=None,coordinate_status='conflict')
            # Keep the source's pin and provenance; an OSM centre is not its entrance.
            continue
        if len(unique) == 1:
            point = points[0]
            row.update({"lon": point["lon"], "lat": point["lat"],
                        "coordinate_source": "OSM exact address; geometry centre, not verified entrance",
                        "coordinate_source_url": point["source_url"], "coordinate_status": "matched"})
        else:
            row["coordinate_status"] = "ambiguous" if points else "unresolved"
            row['lon']=None;row['lat']=None
    return offers


def _collect_gde_moskovsky(budget, checkpoint_callback, cancel_callback):
    """Collect city-filtered Gde.ru cards, validating each address on its detail page."""
    from bs4 import BeautifulSoup
    from .adapters import fetch as safe_fetch

    max_cards = min(60, max(1, int(budget.get("cards", 50))))
    max_pages = min(4, max(1, int(budget.get("pages", 3))))
    max_requests = min(40, max(2, int(budget.get("requests", 40))))
    max_bytes = min(MAX_BYTES, max(256 * 1024, int(budget.get("bytes", MAX_BYTES))))
    max_seconds = min(180, max(15, int(budget.get("seconds", 150))))
    started, observed, requests_count, total_bytes = time.monotonic(), datetime.now(timezone.utc).isoformat(), 0, 0

    def fetch(url):
        nonlocal requests_count, total_bytes
        if cancel_callback and cancel_callback():
            raise RuntimeError("Collection cancelled")
        if requests_count >= max_requests or total_bytes >= max_bytes or time.monotonic()-started > max_seconds:
            raise RuntimeError("Collection budget exhausted")
        if requests_count: time.sleep(1)
        requests_count += 1
        body, _ = safe_fetch(url, {"moskovskiy.gde.ru"}, max_bytes=min(1_500_000, max_bytes-total_bytes),
                             max_seconds=max(10, max_seconds-int(time.monotonic()-started)), pause_seconds=0)
        total_bytes += len(body)
        return body

    base = MOSKOVSKY_HOST + "/nedvizhimost/kommercheskaya"
    rows, seen, errors, pages_seen = [], set(), [], 0
    next_url = base
    for page_num in range(max_pages):
        try:
            body = fetch(next_url)
        except Exception as error:
            errors.append({"page": next_url, "error": type(error).__name__})
            break
        pages_seen += 1
        soup = BeautifulSoup(body, "html.parser")
        cards = soup.select("ul.product-list > li")
        for card in cards:
            link = card.select_one(".title a[href]")
            if not link: continue
            url = urljoin(MOSKOVSKY_HOST, link.get("href", ""))
            if not url.startswith(MOSKOVSKY_HOST + "/c/") or url in seen: continue
            seen.add(url)
            try:
                detail_body = fetch(url)
                detail_text = detail_body.decode("utf-8", errors="replace")
                detail = BeautifulSoup(detail_text, "html.parser")
                title_node = detail.select_one("h1.product-name")
                address_node = detail.select_one('[itemprop="address"]')
                price_node = detail.select_one(".price")
                area_label = next((dt for dt in detail.select(".feature-list dt") if "площадь" in dt.get_text(" ", strip=True).casefold()), None)
                area_node = area_label.find_next("dd") if area_label else None
                title = title_node.get_text(" ", strip=True) if title_node else ""
                address = address_node.get_text(" ", strip=True) if address_node else ""
                price_text = price_node.get_text(" ", strip=True) if price_node else ""
                area_text = area_node.get_text(" ", strip=True) if area_node else ""
                # Gde.ru's city-filtered host includes neighboring localities;
                # accept only detail addresses explicitly rooted in Московский.
                if not address.casefold().startswith("московский,"):
                    continue
                deal = "rent" if re.search(r"\b(сдам|сдается|аренда)\b", title, re.I) else "sale" if re.search(r"\b(продам|продается|продажа)\b", title, re.I) else None
                p = re.search(r"([\d\s\u00a0]+)\s*(?:₽|руб\.?)(?:\s|$)", price_text)
                a = re.search(r"([\d\s\u00a0]+(?:[.,]\d+)?)", area_text)
                if not (deal and p and a): continue
                price, area = int(re.sub(r"\D", "", p.group(1))), float(a.group(1).replace("\u00a0", "").replace(" ", "").replace(",", "."))
                if price <= 0 or area <= 0: continue
                normalized_title = title.casefold()
                prop = "office" if "офис" in normalized_title else "warehouse" if "склад" in normalized_title else "retail" if "торгов" in normalized_title else "free_use"
                address_parts = [part.strip() for part in address.split(",")]
                street_address = ", ".join(address_parts[-2:]) if len(address_parts) >= 3 else address_parts[-1]
                rows.append({"offer_key": url.rstrip("/").rsplit("_", 1)[-1].removesuffix(".html"), "source": "gde-moskovsky",
                    "name": title, "address": address, "street_address": street_address,
                    "deal_type": deal, "property_type": prop, "area_m2": area, "price_rub": price,
                    "price_unit": "total", "rent_period": None, "source_url": url, "availability": "unknown",
                    "coordinate_source": "unresolved", "coordinate_status": "unresolved",
                    "extraction": "public listing detail: visible price, area, address and title",
                    "availability_note": "Published user listing; availability requires confirmation; price period not stated explicitly",
                    "observed_at": observed, "source_sha256": hashlib.sha256(detail_body).hexdigest()})
                # Detail pages expose a Yandex map pin. Preserve it only when it
                # falls inside the configured Moskovsky study bbox; it is a
                # listing pin, not an entrance coordinate.
                coordinate = re.search(r"center\s*:\s*\[\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\]", detail_text)
                if coordinate:
                    lat, lon = float(coordinate.group(1)), float(coordinate.group(2))
                    west, south, east, north = ADDRESS_CITY_BBOX["moskovsky"]
                    if west <= lon <= east and south <= lat <= north:
                        rows[-1].update({"lon": lon, "lat": lat, "coordinate_source": "public listing map pin; approximate location, not verified entrance",
                                         "coordinate_source_url": url, "coordinate_status": "source_pin"})
            except Exception as error:
                errors.append({"url": url, "error": type(error).__name__})
            if len(rows) >= max_cards: break
            if checkpoint_callback:
                checkpoint_callback({"processed": len(rows), "pages": pages_seen, "requests": requests_count,
                                    "currentcursor": url, "offer_keys": [r["offer_key"] for r in rows]})
        if len(rows) >= max_cards: break
        page_link = soup.select_one('ul.pagination a[href*="page="]')
        if not page_link: break
        next_url = urljoin(MOSKOVSKY_HOST, page_link.get("href", ""))
    address_records = budget.get("address_records", [])
    if address_records:
        match_address_records(rows, address_records)
    payload = {"source": "gde-moskovsky", "city": "moskovsky", "observed_at": observed, "offers": rows,
        "manifest": {"city": "moskovsky", "source_url": base, "method": "public city-host paginated cards; details checked for Московский address; bounded source map pins retained",
            "coverage": "Public Gde.ru listings explicitly addressed to Московский; user-posted offers and asking prices, not complete market",
            "discovered_cards": len(seen), "offers": len(rows), "mapped_offers": sum("lon" in row for row in rows), "unresolved_offers": sum("lon" not in row for row in rows),
            "network": {"requests": requests_count, "bytes": total_bytes, "seconds": round(time.monotonic()-started, 2)},
            "limits": {"requests": max_requests, "bytes": max_bytes, "seconds": max_seconds, "cards": max_cards, "pages": max_pages},
            "errors": errors, "currency": "RUB", "source_license": "User-posted listing; no redistribution permission assumed; source links retained"},
        "status": "partial" if errors else "complete"}
    if checkpoint_callback:
        checkpoint_callback({"processed": len(rows), "pages": pages_seen, "requests": requests_count,
                             "currentcursor": None, "offer_keys": [r["offer_key"] for r in rows]})
    return payload


def collect(source="rbn-rostov", city="rostov", bbox=None, budget=None,
            checkpoint_callback=None, cancel_callback=None):
    """Return public offer feed. Only the observed RBN/Rostov pair is allowed."""
    if source=='yandex-realty-rostov':
        from .property_realty import collect as collect_realty
        return collect_realty(city,budget or {},checkpoint_callback,cancel_callback)
    if source=='donmt-rostov':
        from .property_donmt import collect as collect_donmt
        return collect_donmt(city,budget or {},checkpoint_callback,cancel_callback)
    if source in ('centrkom-rostov','icx-moskovsky'):
        from .property_extra import collect_extra
        return collect_extra(source,city,budget or {},checkpoint_callback,cancel_callback)
    if source == "gde-moskovsky" and city == "moskovsky":
        return _collect_gde_moskovsky(budget or {}, checkpoint_callback, cancel_callback)
    if source != "rbn-rostov" or city != "rostov":
        raise ValueError("Unsupported public property source/city")
    budget = budget or {}
    max_cards = min(3000, max(1, int(budget.get("cards", 500))))
    max_pages = min(40, max(1, int(budget.get("pages", 8))))
    max_requests = min(40, max(2, int(budget.get("requests", 40))))
    max_bytes = min(MAX_BYTES, max(256 * 1024, int(budget.get("bytes", MAX_BYTES))))
    max_seconds = min(180, max(15, int(budget.get("seconds", 150))))
    bbox = bbox or ADDRESS_CITY_BBOX[city]
    if len(bbox) != 4 or not (bbox[0] < bbox[2] and bbox[1] < bbox[3]):
        raise ValueError("bbox must be west,south,east,north")
    started = time.monotonic()
    observed = datetime.now(timezone.utc).isoformat()
    total_bytes, requests_count = 0, 0
    from .adapters import fetch as safe_fetch

    def fetch(url):
        nonlocal total_bytes, requests_count
        if cancel_callback and cancel_callback():
            raise RuntimeError("Collection cancelled")
        if requests_count >= max_requests or total_bytes >= max_bytes or time.monotonic() - started > max_seconds:
            raise RuntimeError("Collection budget exhausted")
        if requests_count:
            time.sleep(1)
        requests_count += 1
        body, _ = safe_fetch(url, {"rnd.rbnpro.ru", "overpass-api.de"},
                             max_bytes=min(2 * 1024 * 1024, max_bytes-total_bytes),
                             max_seconds=max(10, max_seconds-int(time.monotonic()-started)),
                             pause_seconds=0)
        total_bytes += len(body)
        return body

    pages, page_errors = [], []
    first = fetch(HOST + "/catalogs/show_list")
    pages.append(first)
    first_text = first.decode("utf-8-sig", errors="replace")
    page_urls = sorted(set(re.findall(r"/catalogs/show_list(?:/\d+){5}", first_text)))
    page_urls = [p for p in page_urls if not p.endswith("/1")]
    for path in page_urls[:max_pages-1]:
        try:
            pages.append(fetch(HOST + path))
        except Exception as error:
            page_errors.append({"page": path, "error": type(error).__name__})
            break
        if checkpoint_callback:
            checkpoint_callback({"processed": min(max_cards, len(pages)*19), "pages": len(pages),
                                 "requests": requests_count, "currentcursor": path})

    all_rows, seen = [], set()
    for body in pages:
        for row in parse_catalog(body, observed):
            if row["offer_key"] not in seen:
                seen.add(row["offer_key"])
                all_rows.append(row)
    all_rows = all_rows[:max_cards]
    if not all_rows:
        raise ValueError("No valid explicit-price Rostov listings; prior feeds retained")

    address_records = budget.get("address_records", [])
    if address_records:
        match_address_records(all_rows, address_records)
    else:
        for row in all_rows: row["coordinate_status"] = "unresolved"

    payload = {"source": "rbn-rostov", "city": "rostov", "observed_at": observed, "offers": all_rows,
               "manifest": {"city": "rostov", "source_url": HOST + "/catalogs/show_list", "method": "public paginated catalogue cards; exact OSM street+house matches",
                 "coverage": "Public RBN Rostov catalogue sample; listings mentioning other localities excluded by city address prefix; not a complete market",
                 "adapter_version":2,"catalogue_complete":not page_errors and len(seen)<=max_cards and len(page_urls)<=max_pages-1,
                 "discovered_cards": len(seen), "offers": len(all_rows), "mapped_offers": sum(r.get('lon') is not None for r in all_rows),
                 "unresolved_offers": sum(r.get('lon') is None for r in all_rows),
                 "network": {"requests": requests_count, "bytes": total_bytes, "seconds": round(time.monotonic()-started, 2)},
                 "limits": {"requests": max_requests, "bytes": max_bytes, "seconds": max_seconds, "cards": max_cards, "pages": max_pages},
                 "errors": page_errors,
                 "currency": "RUB", "source_license": "Agency publication; no redistribution permission assumed; source links retained", "address_license": "ODbL, OpenStreetMap contributors"},
               "status": "partial" if page_errors or len(seen)>max_cards or len(page_urls)>max_pages-1 else "complete"}
    if checkpoint_callback:
        checkpoint_callback({"processed": len(all_rows), "pages": len(pages), "requests": requests_count,
                             "currentcursor": None, "offer_keys": [r["offer_key"] for r in all_rows]})
    return payload
