import sys,types
from app import property_browser


def test_browser_fallback_marks_rendered_public_html(monkeypatch):
    class Page:
        def goto(self,*args,**kwargs):pass
        def wait_for_timeout(self,*args):pass
        def content(self):
            return '''<div class="object-card"><a class="title" href="https://donmt.ru/kommerciya/pokupka/123">коммерческая Ленина проспект, 46</a><span class="price">25 000 000 ₽</span><span><i class="char-district"></i>Район Октябрьский</span><span><i class="char-space"></i>Площадь: 140 м²</span></div>'''
    class Browser:
        def new_page(self):return Page()
        def close(self):pass
    class Chromium:
        def launch(self,**kwargs):return Browser()
    class Playwright:
        chromium=Chromium()
        def __enter__(self):return self
        def __exit__(self,*args):pass
    sync=types.ModuleType('playwright.sync_api');sync.sync_playwright=lambda:Playwright()
    root=types.ModuleType('playwright');root.sync_api=sync
    monkeypatch.setitem(sys.modules,'playwright',root);monkeypatch.setitem(sys.modules,'playwright.sync_api',sync)
    result=property_browser.collect_donmt('rostov',{'cards':10,'seconds':1})
    assert result['manifest']['browser_fallback'] and result['offers'][0]['extraction'].startswith('ordinary Playwright')
