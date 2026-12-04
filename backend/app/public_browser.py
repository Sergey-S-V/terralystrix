"""Bounded ordinary-browser fallback for explicitly registered public listing pages.

This module deliberately has no arbitrary URL interface. It reads only public
JSON-LD Offer/Product fields and reports access blocks without attempting to
work around them. Callers may use it after their ordinary HTTP collector fails.
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from .adapters import AdapterError, validate_url

SOURCES = {
    "moskovsky-project": {
        "url": "https://client.absgroup.ru/project/pervyi-moskovskii",
        "domains": {"client.absgroup.ru"},
    },
    "cian-rostov-commercial": {
        "url": "https://rostov.cian.ru/commercial/",
        "domains": {"rostov.cian.ru"},
    },
}
MAX_SECONDS = 45
MAX_REQUESTS = 40
MAX_PAGE_BYTES = 300_000
ALLOWED_FIELDS = ("name", "url", "price", "priceCurrency", "availability", "category", "address", "floorSize", "numberOfRooms")


def _offers(value):
    """Yield schema.org offer objects from common JSON-LD wrappers."""
    if isinstance(value, list):
        for item in value:
            yield from _offers(item)
    elif isinstance(value, dict):
        typ = value.get("@type")
        types = typ if isinstance(typ, list) else [typ]
        if "product" in {str(x).casefold() for x in types} and "offers" in value:
            nested = value["offers"] if isinstance(value["offers"], list) else [value["offers"]]
            for item in nested:
                if isinstance(item, dict):
                    yield {**value, **item, "itemOffered": value}
        elif any(str(x).casefold() in {"offer", "product", "realestateagent", "realestatelisting"} for x in types):
            yield value
        for key in ("@graph", "offers", "itemListElement", "item"):
            if key in value and not (key == "offers" and "product" in {str(x).casefold() for x in types}):
                yield from _offers(value[key])


def parse_public_page(content: str | bytes, source_id: str, page_url: str) -> list[dict]:
    """Parse public JSON-LD only; drop scripts that are not valid bounded JSON."""
    if source_id not in SOURCES:
        raise AdapterError("invalid_input", "Источник не зарегистрирован")
    raw = content.encode("utf-8") if isinstance(content, str) else content
    if len(raw) > MAX_PAGE_BYTES:
        raise AdapterError("resource_limit", "Страница превысила лимит размера")
    soup = BeautifulSoup(raw, "html.parser")
    rows, seen = [], set()
    for node in soup.select('script[type="application/ld+json"]'):
        text = node.string or node.get_text()
        if len(text.encode("utf-8", errors="replace")) > MAX_PAGE_BYTES:
            continue
        try:
            data = json.loads(text)
        except (ValueError, TypeError):
            continue
        for offer in _offers(data):
            record = {field: offer[field] for field in ALLOWED_FIELDS if field in offer and isinstance(offer[field], (str, int, float, dict))}
            product = offer.get("itemOffered")
            if isinstance(product, dict):
                for field in ("name", "category", "address", "floorSize"):
                    if field not in record and field in product:
                        record[field] = product[field]
            if not any(k in record for k in ("name", "price", "floorSize", "address")):
                continue
            key = json.dumps(record, ensure_ascii=False, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            record["source_url"] = page_url
            rows.append(record)
    return rows


async def _collect(source_id: str, *, max_seconds: int = MAX_SECONDS, max_requests: int = MAX_REQUESTS,
                   max_page_bytes: int = MAX_PAGE_BYTES, browser_type=None) -> dict:
    if source_id not in SOURCES:
        raise AdapterError("invalid_input", "Источник не зарегистрирован")
    spec = SOURCES[source_id]
    max_seconds = min(MAX_SECONDS, max(1, int(max_seconds)))
    max_requests = min(MAX_REQUESTS, max(1, int(max_requests)))
    max_page_bytes = min(MAX_PAGE_BYTES, max(1, int(max_page_bytes)))
    started, requests, blocked, status, access = time.monotonic(), 0, 0, None, "unknown"
    page_url = spec["url"]
    await asyncio.to_thread(validate_url, page_url, spec["domains"])
    from playwright.async_api import async_playwright
    playwright_context = async_playwright() if browser_type is None else None
    if playwright_context:
        playwright = await playwright_context.__aenter__()
        browser_type = playwright.chromium
    browser = await browser_type.launch(headless=True)
    context = await browser.new_context(locale="ru-RU")
    page = await context.new_page()
    async def route(route):
        nonlocal requests, blocked
        url = urlsplit(route.request.url)
        try:
            if url.scheme != "https" or url.hostname not in spec["domains"] or requests >= max_requests or time.monotonic() - started >= max_seconds:
                blocked += 1
                await route.abort()
                return
            await asyncio.to_thread(validate_url, route.request.url, spec["domains"])
            requests += 1
            await route.continue_()
        except Exception:
            blocked += 1
            await route.abort()
    await context.route("**/*", route)
    try:
        response = await page.goto(page_url, wait_until="domcontentloaded", timeout=min(max_seconds * 1000, 25000))
        status = response.status if response else None
        if status in (401, 403, 429):
            access = "access_required"
        elif status is not None and status >= 400:
            access = "unavailable"
        else:
            access = "public"
            try:
                await page.locator('script[type="application/ld+json"]').first.wait_for(timeout=3000)
            except Exception:
                pass
        html = (await page.content()).encode("utf-8")
        if len(html) > max_page_bytes:
            html = html[:max_page_bytes]
            access = "resource_limit"
        offers = parse_public_page(html, source_id, page_url) if access == "public" else []
        return {"source": source_id, "source_url": page_url, "observed_at": datetime.now(timezone.utc).isoformat(),
                "status": access, "http_status": status, "offers": offers,
                "network": {"requests": requests, "blocked_requests": blocked, "seconds": round(time.monotonic()-started, 3),
                            "page_bytes": len(html)}, "limits": {"requests": max_requests, "seconds": max_seconds,
                            "page_bytes": max_page_bytes}, "extraction": "public JSON-LD only"}
    except Exception as error:
        return {"source": source_id, "source_url": page_url, "observed_at": datetime.now(timezone.utc).isoformat(),
                "status": "transient_network" if "Timeout" in type(error).__name__ else "unavailable",
                "http_status": status, "offers": [], "error_type": type(error).__name__,
                "network": {"requests": requests, "blocked_requests": blocked, "seconds": round(time.monotonic()-started, 3)},
                "limits": {"requests": max_requests, "seconds": max_seconds, "page_bytes": max_page_bytes}}
    finally:
        await context.close()
        await browser.close()
        if playwright_context:
            await playwright_context.__aexit__(None, None, None)


def collect(source_id: str, **limits) -> dict:
    """Synchronous entry point; only registered source IDs are accepted."""
    return asyncio.run(asyncio.wait_for(_collect(source_id, **limits), timeout=min(MAX_SECONDS, limits.get("max_seconds", MAX_SECONDS)) + 1))
