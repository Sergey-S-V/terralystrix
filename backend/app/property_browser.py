"""Ordinary Playwright fallback for public property catalogues.

This is used only after the bounded HTTP adapter returns no usable cards.
It reads rendered public HTML, uses a dedicated profile, and never imports
cookies, calls private endpoints, bypasses CAPTCHA, or changes the site.
"""
from datetime import datetime, timezone
from .property_donmt import URL, parse_cards


def collect_donmt(city, budget, *, cancel_callback=None):
    if city != 'rostov':
        raise ValueError('Браузерный источник Don-MT настроен только для Ростова')
    from playwright.sync_api import sync_playwright
    max_cards=min(100,int(budget.get('cards',100))); seconds=min(90,int(budget.get('seconds',90)))
    started=datetime.now(timezone.utc)
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(headless=True)
        page=browser.new_page()
        try:
            page.goto(URL,wait_until='domcontentloaded',timeout=seconds*1000)
            page.wait_for_timeout(1200)
            if cancel_callback and cancel_callback():raise RuntimeError('Collection cancelled')
            body=page.content().encode('utf-8')
        finally:browser.close()
    rows=parse_cards(body,started.isoformat(),max_cards)
    for row in rows:row['extraction']='ordinary Playwright rendered public HTML fallback after HTTP source failure'
    return {'source':'donmt-rostov-browser','city':city,'observed_at':started.isoformat(),'offers':rows,
      'status':'completed' if rows else 'empty','manifest':{'city':city,'source_url':URL,
       'method':'ordinary Playwright rendered public HTML','browser_fallback':True,'offers':len(rows),
       'mapped_offers':sum(r.get('lon') is not None for r in rows),'world_completeness':'unknown',
       'profile':'dedicated application profile; no user cookies','limits':{'cards':max_cards,'seconds':seconds}}}
