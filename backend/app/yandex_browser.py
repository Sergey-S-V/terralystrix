"""Bounded public-page collector for ordinary Yandex Maps search results.

Only visible page DOM and public schema.org JSON-LD are read. This is not a
private Maps API client. Local mode uses its own persistent browser profile,
separate from the user's personal profile; no credentials are imported.
"""
from __future__ import annotations

import asyncio
import json
import math
import re
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode, urljoin, urlsplit, parse_qs

from bs4 import BeautifulSoup

from .adapters import AdapterError, validate_url

SOURCE_URL = "https://yandex.ru/maps/"
MAP_HOSTS = {"yandex.ru", "www.yandex.ru", "maps.yandex.ru", "yandex.com", "www.yandex.com", "maps.yandex.com"}
ASSET_HOSTS = {"yastatic.net", "maps.yastatic.net", "maps-yandex-ru.naydex.net"}
ALLOWED_DOMAINS = MAP_HOSTS | ASSET_HOSTS | {"avatars.mds.yandex.net"}
MAX_CARDS = 50
DEFAULT_CARDS = 20
MAX_PAGES = 2
MAX_SECONDS = 180
MAX_REQUESTS = 200
MAX_PAGE_BYTES = 1_500_000
_BUSINESS_ID = re.compile(r"^/maps/org/[^/?#]+/(\d+)/?$")
_AUXILIARY_PATH = re.compile(r"/(?:reviews|gallery)(?:/|$)", re.IGNORECASE)

def retry_after_seconds(value, now=None):
    if not value:return None
    try:
        if value.strip().isdigit():return max(0,int(value.strip()))
        date=parsedate_to_datetime(value)
        if date.tzinfo is None:date=date.replace(tzinfo=UTC)
        return max(0,math.ceil((date-(now or datetime.now(UTC))).total_seconds()))
    except (ValueError,TypeError,OverflowError):return None


def _bounded_int(value, default, ceiling, minimum=1):
    try:
        return min(ceiling, max(minimum, int(value)))
    except (TypeError, ValueError, OverflowError):
        return default


def _bbox_values(bbox):
    if isinstance(bbox, dict):
        values = (bbox.get("west"), bbox.get("south"), bbox.get("east"), bbox.get("north"))
    else:
        try:
            values = tuple(bbox)
        except TypeError as exc:
            raise AdapterError("invalid_input", "BBox должен содержать west, south, east, north") from exc
    if len(values) != 4:
        raise AdapterError("invalid_input", "BBox должен содержать west, south, east, north")
    try:
        west, south, east, north = map(float, values)
    except (TypeError, ValueError, OverflowError) as exc:
        raise AdapterError("invalid_input", "Некорректные координаты bbox") from exc
    if not all(math.isfinite(v) for v in (west, south, east, north)) or not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise AdapterError("invalid_input", "Некорректные границы bbox")
    return west, south, east, north


def build_search_url(city: str, bbox, category: str) -> str:
    """Build a search URL on the fixed public Maps origin from bounded inputs."""
    if not isinstance(city, str) or not city.strip() or len(city) > 100:
        raise AdapterError("invalid_input", "Укажите город")
    if not isinstance(category, str) or not category.strip() or len(category) > 100:
        raise AdapterError("invalid_input", "Укажите категорию")
    west, south, east, north = _bbox_values(bbox)
    lon, lat = (west + east) / 2, (south + north) / 2
    # A bounded rectangular bbox is represented by Yandex's public viewport
    # center and span query parameters; search text carries the user query.
    query = urlencode({"text": f"{category.strip()} {city.strip()}", "ll": f"{lon:.6f},{lat:.6f}",
                       "spn": f"{east-west:.6f},{north-south:.6f}"})
    return f"{SOURCE_URL}?{query}"


def _text(value):
    if isinstance(value, str):
        value = " ".join(value.split())
        return value[:500] or None
    return None

def public_website(value):
    if not isinstance(value,str) or len(value)>2000:return None
    try:
        parsed=urlsplit(value)
        if parsed.scheme in ('http','https') and parsed.hostname and not parsed.username and not parsed.password and parsed.hostname not in MAP_HOSTS:return value
    except ValueError:pass
    return None


def _looks_like_challenge(text):
    normalized = (text or "").casefold()
    return any(term in normalized for term in ("captcha", "капча", "подтвердите, что вы не робот", "verify you are human"))


def canonical_business_id(url):
    """Return a numeric ID only for an HTTPS public Yandex Maps org URL."""
    try:
        parsed = urlsplit(url)
        if parsed.username or parsed.password or parsed.port not in (None,443):
            return None
    except (TypeError, ValueError):
        return None
    if parsed.scheme != "https" or parsed.hostname not in MAP_HOSTS:
        return None
    if _AUXILIARY_PATH.search(parsed.path):
        return None
    match = _BUSINESS_ID.fullmatch(parsed.path)
    return match.group(1) if match else None


def route_destination(url, business_id):
    """Accept only a public UI route endpoint explicitly tied to this org ID."""
    try:
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or parsed.hostname not in MAP_HOSTS or parsed.username or parsed.password or parsed.port not in (None,443) or not parsed.path.startswith('/maps/'):
            return None
        query = parse_qs(parsed.query)
        if query.get('mode') != ['routes']:
            return None
        coordinates = query.get('rtext', [''])[0].split('~')
        identities = query.get('ruri', [''])[0].split('~')
        if len(coordinates) != 2 or len(identities) != 2 or coordinates[0] or identities[0]:
            return None
        destination = urlsplit(identities[1])
        if destination.scheme != 'ymapsbm1' or destination.netloc != 'org' or destination.path:
            return None
        if parse_qs(destination.query).get('oid') != [str(business_id)]:
            return None
        lat, lon = map(float, coordinates[1].split(','))
        if not math.isfinite(lat) or not math.isfinite(lon) or not -90 <= lat <= 90 or not -180 <= lon <= 180:
            return None
        return lon, lat
    except (ValueError, TypeError, AttributeError):
        return None


async def _visible_org_links(page):
    """Read only rendered, visible anchors that identify public org pages."""
    return await page.locator('a[href*="/maps/org/"]').evaluate_all("""nodes => nodes.flatMap(a => {
      const style = getComputedStyle(a), r = a.getBoundingClientRect();
      if (!a.getClientRects().length || r.width <= 0 || r.height <= 0 || style.visibility === 'hidden' || style.display === 'none' || a.closest('[aria-hidden="true"]')) return [];
      let card = a;
      for (let i = 0; i < 5 && card.parentElement; i++) {
        card = card.parentElement;
        if (card.querySelector('[itemprop="address"], [data-testid*="address"], [class*="address"]')) break;
      }
      const pick = selector => {
        const el = card.querySelector(selector);
        if (!el) return null;
        const box = el.getBoundingClientRect(), s = getComputedStyle(el);
        if (!el.getClientRects().length || box.width <= 0 || box.height <= 0 || s.visibility === 'hidden' || s.display === 'none') return null;
        return (el.innerText || el.textContent || '').trim().slice(0, 500) || null;
      };
      const name = (a.innerText || a.getAttribute('aria-label') || '').trim();
      if (!name || /^(фото|отзывы|галерея|foto|reviews|gallery)$/i.test(name)) return [];
      return [{name, href: a.href, address: pick('[itemprop="address"], [data-testid*="address"], [class*="address"]'),
               category: pick('[itemprop="category"], [data-testid*="category"], [class*="category"]')}];
    })""")


async def _visible_details(page):
    """Return visible title and explicit address/category DOM text only."""
    return await page.evaluate("""() => {
      const visible = el => { if (!el) return false; const r = el.getBoundingClientRect(), s = getComputedStyle(el); return !!el.getClientRects().length && r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && !el.closest('[aria-hidden="true"]'); };
      const text = selector => { const el = [...document.querySelectorAll(selector)].find(visible); return el ? (el.innerText || el.textContent || '').trim().slice(0, 500) || null : null; };
      const name = text('h1');
      const address = text('[itemprop="address"], [data-testid*="address"], [class*="address"]');
      const category = text('[itemprop="category"], [data-testid*="category"], [class*="category"]');
      const telephone = [...document.querySelectorAll('a[href^="tel:"]')].find(visible);
      const website = [...document.querySelectorAll('a[href]')].find(el => visible(el) && /^(сайт|website)$/i.test((el.innerText || el.getAttribute('aria-label') || '').trim()));
      return {name, address, category, phone: telephone ? telephone.getAttribute('href').slice(4,204) : null,
              website: website ? website.href : null};
    }""")


def _request_is_public_asset(request):
    """Bound normal page traffic; collector never calls/reads internal APIs itself."""
    parsed = urlsplit(request.url)
    host = parsed.hostname
    if host in MAP_HOSTS:
        if request.resource_type == "document":
            # The normal search UI can redirect to a city/search route.
            return parsed.path == '/maps' or parsed.path.startswith('/maps/')
        # Let ordinary page JavaScript render its UI. We only read rendered DOM,
        # never invoke these endpoints directly or parse their response bodies.
        if request.resource_type in {"xhr", "fetch"}:
            return parsed.path.startswith('/maps/')
        return request.resource_type in {"script", "stylesheet", "image", "font"}
    if host in ASSET_HOSTS:
        # The public page sometimes serves versioned/opaque asset URLs without
        # file extensions. Resource type is provided by the browser.
        return request.resource_type in {"script", "stylesheet", "image", "font", "xhr", "fetch"}
    if host == "avatars.mds.yandex.net":
        return request.resource_type == "image"
    return False


def _schema_records(data):
    if isinstance(data, list):
        for item in data:
            yield from _schema_records(item)
    elif isinstance(data, dict):
        types = data.get("@type", [])
        types = types if isinstance(types, list) else [types]
        if any(str(t).casefold() in {"organization", "localbusiness", "store", "restaurant"} for t in types):
            yield data
        for key in ("@graph", "itemListElement", "mainEntity", "item"):
            if key in data:
                yield from _schema_records(data[key])


def parse_public_page(content: str | bytes, page_url: str, *, observed_at: str | None = None,
                      visible_org_links=None, visible_details=None) -> list[dict]:
    """Parse visible organization links and public schema.org fields only."""
    raw = content.encode("utf-8") if isinstance(content, str) else content
    if not isinstance(raw, bytes) or len(raw) > MAX_PAGE_BYTES:
        raise AdapterError("resource_limit", "Страница превысила лимит размера")
    observed_at = observed_at or datetime.now(UTC).isoformat()
    soup = BeautifulSoup(raw, "html.parser")
    records, seen, positions = [], set(), {}

    def add(name=None, address=None, category=None, url=None, business_id=None, lon=None, lat=None, coord_source=None,
            phone=None,website=None,opening_hours=None,description=None):
        name, address, category = _text(name), _text(address), _text(category)
        business_id = canonical_business_id(urljoin(page_url, url)) if url else str(business_id or "")
        if not name or name.casefold() in {"foto", "фото", "reviews", "отзывы", "gallery", "галерея"} or not business_id.isdigit():
            return
        record = {"name": name, "address": address, "category": category,
                  "source_url": urljoin(page_url, url) if url else page_url,
                  "business_id": str(business_id) if business_id is not None else None,
                  "observed_at": observed_at, "lon": lon, "lat": lat,
                  "coordinate_source": coord_source}
        for field,value in {'phone':_text(phone),'website':public_website(website),'opening_hours':_text(opening_hours),'description':_text(description)}.items():
            if value:record[field]=value[:200] if field=='phone' else value
        key = record["business_id"] or record["source_url"]
        if key not in seen:
            seen.add(key)
            positions[key] = len(records)
            records.append(record)
        else:
            previous = records[positions[key]]
            for field, value in record.items():
                if previous.get(field) in (None, "") and value not in (None, ""):
                    previous[field] = value

    for script in soup.select('script[type="application/ld+json"]'):
        text = script.string or script.get_text()
        if len(text.encode("utf-8", errors="replace")) > MAX_PAGE_BYTES:
            continue
        try:
            data = json.loads(text)
        except (ValueError, TypeError):
            continue
        for item in _schema_records(data):
            address = item.get("address")
            if isinstance(address, dict):
                address = ", ".join(str(address[k]) for k in ("addressLocality", "streetAddress") if address.get(k)) or None
            geo = item.get("geo")
            lat = lon = None
            if isinstance(geo, dict):
                try:
                    lat, lon = float(geo["latitude"]), float(geo["longitude"])
                except (KeyError, TypeError, ValueError, OverflowError):
                    lat = lon = None
                if lat is not None and (not math.isfinite(lat) or not math.isfinite(lon) or not -90 <= lat <= 90 or not -180 <= lon <= 180):
                    lat = lon = None
            org_url = next((candidate for candidate in (item.get("url"), item.get("@id"), page_url)
                            if isinstance(candidate, str) and canonical_business_id(urljoin(page_url, candidate))), None)
            org_id = canonical_business_id(urljoin(page_url, org_url)) if org_url else None
            if org_id:
                add(item.get("name"), address, item.get("category"), org_url,
                    org_id, lon, lat, "schema.org Organization.geo" if lat is not None else None,
                    phone=item.get('telephone'),website=public_website(item.get('url')),
                    opening_hours='; '.join(item['openingHours']) if isinstance(item.get('openingHours'),list) and all(isinstance(v,str) for v in item['openingHours']) else item.get('openingHours'),description=item.get('description'))

    # Search-page records are supplied only from DOM nodes that runtime
    # visibility checks found; tests can provide equivalent visible fixtures.
    for link in visible_org_links or []:
        if not isinstance(link, dict):
            continue
        href = link.get("href")
        business_id = canonical_business_id(urljoin(page_url, href or ""))
        if business_id:
            add(link.get("name"), link.get("address"), link.get("category"), href, business_id)

    # A details page can fall back to visible h1/address/category text when
    # public JSON-LD is absent. Its URL must itself be a canonical org page.
    current_id = canonical_business_id(page_url)
    if current_id and isinstance(visible_details, dict):
        add(visible_details.get("name"), visible_details.get("address"), visible_details.get("category"),
            page_url, current_id,phone=visible_details.get('phone'),website=visible_details.get('website'))
    return records


async def _collect(city, bbox, category, *, max_cards=DEFAULT_CARDS, max_seconds=MAX_SECONDS,
                   max_pages=MAX_PAGES, checkpoint_callback=None, cancel_callback=None, browser_type=None,
                   headed=False, profile_dir=None, channel=None, pause_seconds=5,
                   org_record=None,skip_detail_ids=None,minimize_window=False):
    max_cards = _bounded_int(max_cards, DEFAULT_CARDS, MAX_CARDS)
    max_seconds = _bounded_int(max_seconds, MAX_SECONDS, MAX_SECONDS)
    max_pages = _bounded_int(max_pages, MAX_PAGES, MAX_PAGES)
    search_url = build_search_url(city, bbox, category)
    if org_record:
        if canonical_business_id(org_record.get('source_url'))!=org_record.get('business_id'):
            raise AdapterError('invalid_input','Некорректная публичная карточка организации')
        search_url=org_record['source_url']
    await asyncio.to_thread(validate_url, search_url, ALLOWED_DOMAINS)
    started = time.monotonic()
    request_count = blocked_count = None
    status, http_status, records, failure = "unavailable", None, [], None
    retry_after = None
    detail_diagnostics = []
    blocked_hosts = {}
    blocked_types = {}
    page_errors = []
    document_scripts = []
    failed_requests = {}
    pw_context = None
    browser = context = None
    try:
        if browser_type is None:
            from playwright.async_api import async_playwright
            pw_context = async_playwright()
            playwright = await pw_context.__aenter__()
            browser_type = playwright.chromium
        launch_options = {"headless": not headed}
        if minimize_window and headed:launch_options['args']=['--start-minimized']
        if channel:
            if channel not in ("chrome", "msedge"):
                raise ValueError("Unsupported ordinary browser channel")
            launch_options["channel"] = channel
        if profile_dir:
            context = await browser_type.launch_persistent_context(str(profile_dir), locale="ru-RU", **launch_options)
        else:
            browser = await browser_type.launch(**launch_options)
            context = await browser.new_context(locale="ru-RU")
        page = await context.new_page()
        page.on('pageerror', lambda error: page_errors.append(str(error).split('\n')[0][:200]) if len(page_errors)<10 else None)
        def failed_request(request):
            key=(urlsplit(request.url).hostname or 'unknown')+':'+str(request.failure)[:80]
            failed_requests[key]=failed_requests.get(key,0)+1
        page.on('requestfailed',failed_request)
        request_count, blocked_count = 0, 0

        async def route_handler(route):
            nonlocal request_count, blocked_count
            if cancel_callback and cancel_callback():
                blocked_count += 1
                await route.abort()
                return
            if request_count >= MAX_REQUESTS or time.monotonic() - started >= max_seconds:
                blocked_count += 1
                await route.abort()
                return
            try:
                # Cards and route controls are text UI. Avoid downloading
                # photographs, tiles and fonts that are unnecessary to read it.
                if route.request.resource_type in {'image', 'font', 'media'}:
                    blocked_count += 1
                    await route.abort()
                    return
                if not _request_is_public_asset(route.request):
                    host=urlsplit(route.request.url).hostname or 'unknown'
                    blocked_hosts[host]=blocked_hosts.get(host,0)+1
                    kind=host+':'+route.request.resource_type
                    blocked_types[kind]=blocked_types.get(kind,0)+1
                    blocked_count += 1
                    await route.abort()
                    return
                await asyncio.to_thread(validate_url, route.request.url, ALLOWED_DOMAINS)
                if request_count >= MAX_REQUESTS:
                    blocked_count += 1
                    await route.abort()
                    return
                request_count += 1
                await route.continue_()
            except Exception:  # noqa: BLE001 - an invalid URL or routing failure must be aborted.
                blocked_count += 1
                await route.abort()

        await context.route("**/*", route_handler)
        for page_number in range(max_pages):
            if cancel_callback and cancel_callback():
                status = "cancelled"
                break
            if time.monotonic() - started >= max_seconds:
                status = "partial" if records else "resource_limit"
                break
            if page_number == 0:
                response = await page.goto(search_url, wait_until="domcontentloaded",
                                           timeout=min(25_000, max(1000, (max_seconds - (time.monotonic()-started))*1000)))
                http_status = response.status if response else None
                if http_status in (401, 403, 429):
                    retry_after = retry_after_seconds(response.headers.get('retry-after'))
                    status = "access_required"
                    break
                if http_status is not None and http_status >= 400:
                    status = "unavailable"
                    break
                status = "public"
            from playwright.async_api import TimeoutError as PlaywrightTimeoutError
            try:
                await page.wait_for_load_state('load',timeout=10000)
                await page.wait_for_load_state('networkidle',timeout=5000)
            except PlaywrightTimeoutError:
                pass
            try:
                await page.locator('a[href*="/org/"]').first.wait_for(state='visible',timeout=7000)
            except PlaywrightTimeoutError:
                pass
            html = (await page.content()).encode("utf-8")
            if len(html) > MAX_PAGE_BYTES:
                status = "resource_limit"
                break
            visible_links = await _visible_org_links(page)
            if _looks_like_challenge(await page.locator("body").inner_text()):
                status = "access_required"
                break
            parsed=parse_public_page(html,page.url,visible_org_links=visible_links if not org_record else [],visible_details=await _visible_details(page) if org_record else None)
            if org_record:
                parsed=[r for r in parsed if r['business_id']==org_record['business_id']]
                # Preserve previously observed provider fields when a card's
                # current DOM omits them; never derive its category from query.
                for row in parsed:
                    for field in ('category','address'):
                        if not row.get(field):row[field]=org_record.get(field)
                if not parsed and canonical_business_id(page.url)==org_record['business_id']:
                    parsed=[{**org_record,'lon':None,'lat':None,'coordinate_source':None,'coordinate_evidence_url':None}]
            for record in parsed:
                if len(records) >= max_cards:
                    break
                if record.get("business_id") not in {r.get("business_id") for r in records}:
                    records.append(record)
            if checkpoint_callback:
                checkpoint_callback({"pages": page_number + 1, "records": len(records)})
            if org_record or len(records) >= max_cards or page_number + 1 >= max_pages:
                break
            # Advance only via a visible ordinary UI control, if present.
            more = page.get_by_text(re.compile(r"^(Показать ещё|Показать еще|Show more)$", re.IGNORECASE)).first
            if await more.count() == 0 or not await more.is_visible():
                break
            await asyncio.sleep(min(30, max(0, pause_seconds)))
            await more.click(timeout=2000)
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=3000)
            except PlaywrightTimeoutError:
                pass
        if status == "public" and records:
            detail_urls = []
            for record in records:
                url = record.get("source_url")
                if canonical_business_id(url) and url not in detail_urls and (org_record or record['business_id'] not in (skip_detail_ids or [])):
                    detail_urls.append(url)
            for detail_url in detail_urls[:max_cards]:
                if cancel_callback and cancel_callback():
                    status = "cancelled"
                    break
                if request_count >= MAX_REQUESTS:
                    status = 'partial'
                    break
                if time.monotonic() - started + min(30, max(0,pause_seconds)) + 2 >= max_seconds:
                    status = "partial"
                    break
                await asyncio.sleep(min(30, max(0, pause_seconds)))
                # Open the observed visible link inside the loaded Maps UI.
                # SPA navigation reuses its already loaded scripts and avoids
                # reloading all static resources for every organization.
                org_id=canonical_business_id(detail_url)
                links=page.locator(f'a[href*="/maps/org/"][href*="/{org_id}/"]:not([href*="/reviews"]):not([href*="/gallery"])')
                visible_link=None
                for link in await links.all():
                    href=await link.get_attribute('href')
                    if href and canonical_business_id(urljoin(page.url,href))==org_id and await link.is_visible():
                        visible_link=link;break
                if canonical_business_id(page.url)==org_id:
                    pass  # Direct continuation: the observed card is open.
                elif visible_link:
                    try:
                        await visible_link.click(timeout=3000)
                        await page.wait_for_url(lambda url: canonical_business_id(str(url))==org_id,timeout=5000)
                    except PlaywrightTimeoutError:
                        # A search link can open an intermediate UI state.
                        # Its already observed canonical public URL is safe
                        # to navigate directly if the card did not open.
                        if canonical_business_id(page.url)!=org_id:
                            response=await page.goto(detail_url,wait_until='domcontentloaded',timeout=20000)
                            http_status=response.status if response else None
                else:
                    response = await page.goto(detail_url, wait_until="domcontentloaded",
                                               timeout=min(20_000, max(1000, (max_seconds - (time.monotonic()-started))*1000)))
                    http_status = response.status if response else None
                if http_status in (401, 403, 429):
                    retry_after = retry_after_seconds(response.headers.get('retry-after'))
                    status = "access_required"
                    break
                if http_status is not None and http_status >= 400:
                    continue
                if canonical_business_id(page.url) != canonical_business_id(detail_url):
                    continue
                try:
                    await page.wait_for_load_state('load',timeout=10000)
                    try:
                        await page.wait_for_load_state('networkidle',timeout=5000)
                    except PlaywrightTimeoutError:
                        pass
                    await page.locator("h1").filter(has_text=re.compile(r'\S')).first.wait_for(state='visible',timeout=5000)
                except PlaywrightTimeoutError:
                    pass
                if _looks_like_challenge(await page.locator("body").inner_text()):
                    status = "access_required"
                    break
                detail_html = (await page.content()).encode("utf-8")
                if not document_scripts:
                    document_scripts = await page.locator('script[src]').evaluate_all('nodes => [...new Set(nodes.slice(0,15).map(n=>new URL(n.src).hostname))]')
                if len(detail_html) > MAX_PAGE_BYTES:
                    status = "resource_limit"
                    break
                detail_records = parse_public_page(detail_html, page.url, visible_details=await _visible_details(page))
                # The public UI route has a destination coordinate paired with
                # the org ID. Its viewport ll is deliberately never used.
                if not detail_records:
                    existing_record = next((r for r in records if r['business_id']==canonical_business_id(detail_url)),None)
                    if existing_record:detail_records=[dict(existing_record)]
                diagnostic={'business_id':canonical_business_id(detail_url),'public_details_found':bool(detail_records),'route_destination_accepted':False}
                if detail_records and all(r.get('lon') is None for r in detail_records):
                    route_button = page.get_by_text('Маршрут', exact=True).first
                    try:
                        await route_button.wait_for(state='visible',timeout=5000)
                    except PlaywrightTimeoutError:
                        pass
                    diagnostic['route_button_visible']=bool(await route_button.count() and await route_button.is_visible())
                    if diagnostic['route_button_visible']:
                        await route_button.click(timeout=2500)
                        try:
                            await page.wait_for_url('**/*mode=routes*', timeout=2500)
                        except PlaywrightTimeoutError:
                            pass
                        destination = route_destination(page.url, canonical_business_id(detail_url))
                        diagnostic['public_route_url']=page.url
                        if destination:
                            diagnostic['route_destination_accepted']=True
                            for detail_record in detail_records:
                                if detail_record['business_id'] == canonical_business_id(detail_url):
                                    detail_record.update(lon=destination[0], lat=destination[1], coordinate_source='public UI route destination', coordinate_evidence_url=page.url)
                detail_diagnostics.append(diagnostic)
                for detail_record in detail_records:
                    existing = next((row for row in records if row.get("business_id") == detail_record.get("business_id")), None)
                    if existing is None:
                        if len(records) < max_cards:
                            records.append(detail_record)
                    else:
                        for key, value in detail_record.items():
                            if existing.get(key) in (None, "") and value not in (None, ""):
                                existing[key] = value
                if checkpoint_callback:
                    checkpoint_callback({"pages": max_pages, "records": len(records)})
                # Card and route clicks add local history entries. Returning
                # through those entries preserves the original results UI.
                if org_record:break
                if route_destination(page.url,org_id):
                    await page.go_back(wait_until='domcontentloaded',timeout=5000)
                if canonical_business_id(page.url)==org_id:
                    await page.go_back(wait_until='domcontentloaded',timeout=5000)
        if status == "public" and not records:
            status = "empty"
        elif status == "public" and records:
            # The bounded search is not a complete enumeration of city listings.
            status = "partial"
    except Exception as error:  # noqa: BLE001 - browser/network failures become explicit source status.
        failure = type(error).__name__
        if request_count is not None and request_count >= MAX_REQUESTS:
            status = 'partial' if records else 'resource_limit'
        elif "Timeout" in failure:
            status = "partial" if records else "transient_network"
        else:
            status = "unavailable"
    finally:
        if context:
            await context.close()
        if browser:
            await browser.close()
        if pw_context:
            await pw_context.__aexit__(None, None, None)
    observed_at = datetime.now(UTC).isoformat()
    network = {"requests": request_count, "blocked_requests": blocked_count,
               "seconds": round(time.monotonic()-started, 3)}
    limits = {"cards": max_cards, "pages": max_pages, "seconds": max_seconds,
              "requests": MAX_REQUESTS, "page_bytes": MAX_PAGE_BYTES}
    extraction = "visible organization DOM/schema.org and public UI route tied to org ID"
    manifest = {"source": "yandex_maps_public_browser", "source_url": search_url, "status": status,
                "http_status": http_status, "observed_at": observed_at, "network": network,
                "limits": limits, "extraction": extraction, "world_complete": False,
                "coverage": "bounded search; citywide coverage unknown"}
    manifest["browser_mode"] = {"headed": headed, "persistent_profile": bool(profile_dir), "channel": channel or "chromium", "pause_seconds": pause_seconds}
    manifest['retry_after_seconds'] = retry_after
    manifest['detail_diagnostics'] = detail_diagnostics
    manifest['blocked_hosts'] = blocked_hosts
    manifest['blocked_resource_types'] = blocked_types
    manifest['page_errors'] = page_errors
    manifest['document_scripts'] = document_scripts
    manifest['failed_requests'] = failed_requests
    return {**manifest, "records": records, "error_type": failure, "manifest": manifest}


def collect(city: str, bbox, category: str, *, max_cards=DEFAULT_CARDS, max_seconds=MAX_SECONDS,
            checkpoint_callback=None, cancel_callback=None, browser_type=None,
            headed=False, profile_dir=None, channel=None, pause_seconds=5,
            org_record=None,skip_detail_ids=None,minimize_window=False) -> dict:
    """Collect public cards in an ordinary fresh or dedicated local browser."""
    seconds = _bounded_int(max_seconds, MAX_SECONDS, MAX_SECONDS)
    try:
        return asyncio.run(asyncio.wait_for(_collect(city, bbox, category, max_cards=max_cards,
                                max_seconds=seconds, checkpoint_callback=checkpoint_callback,
                                cancel_callback=cancel_callback, browser_type=browser_type, headed=headed,
                                profile_dir=profile_dir, channel=channel, pause_seconds=pause_seconds,org_record=org_record,
                                skip_detail_ids=skip_detail_ids,minimize_window=minimize_window), timeout=seconds + 2))
    except AdapterError:
        raise
    except PermissionError as error:
        observed_at = datetime.now(UTC).isoformat()
        manifest = {"source": "yandex_maps_public_browser", "source_url": None, "status": "unavailable",
                    "http_status": None, "observed_at": observed_at,
                    "network": {"requests": None, "blocked_requests": None, "seconds": seconds+2},
                    "limits": {"cards": _bounded_int(max_cards, DEFAULT_CARDS, MAX_CARDS), "pages": MAX_PAGES,
                               "seconds": seconds, "requests": MAX_REQUESTS, "page_bytes": MAX_PAGE_BYTES},
                    "extraction": "visible organization DOM/schema.org and public UI route tied to org ID",
                    "world_complete": False, "coverage": "browser could not access its runtime/profile", "error": str(error)[:300]}
        return {**manifest, "records": [], "error_type": "PermissionError", "manifest": manifest}
    except TimeoutError:
        observed_at = datetime.now(UTC).isoformat()
        manifest = {"source": "yandex_maps_public_browser", "source_url": None, "status": "resource_limit",
                    "http_status": None, "observed_at": observed_at,
                    "network": {"requests": None, "blocked_requests": None, "seconds": seconds+2},
                    "limits": {"cards": _bounded_int(max_cards, DEFAULT_CARDS, MAX_CARDS), "pages": MAX_PAGES,
                               "seconds": seconds, "requests": MAX_REQUESTS, "page_bytes": MAX_PAGE_BYTES},
                    "extraction": "visible organization links and public schema.org JSON-LD",
                    "world_complete": False, "coverage": "bounded search; citywide coverage unknown"}
        return {**manifest, "records": [], "error_type": "TimeoutError", "manifest": manifest}
