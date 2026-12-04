import json
from datetime import date
from types import SimpleNamespace
from app import economic_parameters as ep
from app.business_models import PROFILES


def source(provider,value=400,**kwargs):
    return {'provider_id':provider,'value':value,'period':'transaction','observed_at':'2026-10-14','currency':'RUB','source_url':f'https://{provider}.example/prices',**kwargs}


def test_price_proxy_requires_two_independent_fresh_rub_providers():
    today=date(2026,10,14);p=PROFILES['bakery'];a=source('one');b=source('two',600)
    assert ep.usable_proxy([a,a],p,today) is None
    assert ep.usable_proxy([a,{**b,'source_url':a['source_url']}],p,today) is None
    for invalid in ({'currency':'USD'},{'observed_at':'2020-01-01'},{'observed_at':'2026-10-15'},{'period':'month'},{'value':float('nan')}):
        assert ep.usable_proxy([a,{**b,**invalid}],p,today) is None
    assert ep.usable_proxy([a,b],p,today)['value']==500


def test_monthly_prices_and_financial_product_prices_do_not_mix():
    rows=[source('one',6000),source('two',8000)]
    assert ep.usable_proxy(rows,PROFILES['language_school'],date(2026,10,14)) is None
    for r in rows:r['period']='month'
    assert ep.usable_proxy(rows,PROFILES['language_school'],date(2026,10,14))['value']==7000
    assert ep.usable_proxy(rows,PROFILES['bank'],date(2026,10,14)) is None
    assert ep.usable_proxy(rows,PROFILES['real_estate'],date(2026,10,14)) is None


def test_structured_offers_validate_units_currency_and_expiration(monkeypatch):
    monkeypatch.setattr(ep,'business_today',lambda:date(2026,10,14))
    offers=[{'@type':'Offer','name':name,'price':400,'priceCurrency':currency,**other} for name,currency,other in (
        ('Хлеб','RUB',{}),('Товар','USD',{}),('От 400','RUB',{}),('Просроченная цена','RUB',{'priceValidUntil':'2026-10-13'}),('Вклад','RUB',{}))]
    body='<script type="application/ld+json">'+json.dumps(offers)+'</script><a href="/price">Цены</a><a href="https://outsider.example">Прайс</a>'
    prices,links=ep.prices(body,'https://shop.example/','2026-10-14')
    assert len(prices)==1 and prices[0]['name']=='Хлеб'
    assert links==['https://shop.example/price']


def test_automatic_refresh_is_bounded_cached_and_falls_back_without_manual_input(tmp_path,monkeypatch):
    from app import research_routes,adapters
    monkeypatch.setattr(ep,'settings',SimpleNamespace(data_dir=tmp_path))
    saved=[];monkeypatch.setattr(research_routes,'save',lambda *args:saved.append(args))
    calls=[]
    def fetch(url,hosts,**kwargs):
        kwargs['on_request']();calls.append(url)
        raise ValueError('Synthetic unavailable provider')
    monkeypatch.setattr(adapters,'fetch',fetch)
    places=[{'categories':['bakery'],'website':f'http://shop{i}.example/','name':'Пекарня'} for i in range(3)]
    places.append({'categories':['bakery'],'website':'http://[','name':'Invalid URL'})
    events=[];p=SimpleNamespace(id='synthetic')
    r=ep.refresh(p,places,lambda *a:events.append(a),max_requests=1)
    assert len(calls)==1 and r['requests']==1 and r['partial']
    assert calls[0].startswith('https://')
    assert set(r['categories'])==set(PROFILES)
    assert r['categories']['bakery']['state']=='reference_assumptions'
    assert not r['manual_input_required'] and saved
    assert len([e for e in events if e[3]=='parameters_ready'])==len(PROFILES)
    assert not ep.stale(p.id)
    ep.refresh(p,places,max_requests=1)
    assert len(calls)==1
    from app import automatic_sources
    monkeypatch.setattr(automatic_sources,'fresh',lambda *args:False)
    assert ep.stale(p.id)
