import json
from app.property_realty import parse_page,collect,ROOTS
from app import adapters
from app.property_jobs import usable_addresses,needs_collection
from app.models import now

def page(index=0,deal='SELL',geo=39,precision='EXACT',price_unit='WHOLE_OFFER',period='WHOLE_LIFE'):
    offer={'offerId':str(index+10),'offerCategory':'COMMERCIAL','offerType':deal,'url':'//realty.yandex.ru/offer/'+str(index+10),
           'area':{'value':50,'unit':'SQUARE_METER'},'price':{'currency':'RUR','value':100000,'unit':price_unit,'period':period},
           'active':True,'location':{'settlementGeoId':geo,'streetAddress':'Ленина, 1','point':{'longitude':39.62,'latitude':47.20,'precision':precision}}}
    state={'search':{'offers':{'entities':[offer],'pager':{'page':index,'totalPages':3,'totalItems':60}}}}
    return ('<script id="initial_state_script">window.INITIAL_STATE = '+json.dumps(state)+';</script>').encode()

def test_explicit_month_price_and_exact_pin_are_preserved():
    r,_=parse_page(page(deal='RENT',period='PER_MONTH'),'2026-10-13')
    assert r[0]['rent_period']=='month' and r[0]['lon']==39.62
    assert r[0]['coordinate_status']=='source_pin'

def test_foreign_city_unknown_unit_and_coarse_pin_do_not_enter_local_map():
    assert parse_page(page(geo=213),'2026-10-13')[0]==[]
    assert parse_page(page(price_unit='UNKNOWN'),'2026-10-13')[0]==[]
    r,_=parse_page(page(precision='STREET'),'2026-10-13')
    assert r[0]['coordinate_status']=='unresolved' and r[0].get('lon') is None

def test_resume_advances_without_reloading_first_page(monkeypatch):
    urls=[]
    def fetch(url,*args,**kwargs):
        urls.append(url);return page(2),{'observed_at':'2026-10-13'}
    monkeypatch.setattr(adapters,'fetch',fetch)
    result=collect('rostov',{'cursor':{'deal':0,'page':2},'pages':1})
    assert urls[0].endswith('?page=3')
    assert result['manifest']['next_cursor']['current']=={'url':ROOTS[1],'page':0}

def test_access_failure_keeps_cursor_and_does_not_claim_completion(monkeypatch):
    def fail(*args,**kwargs):raise ValueError('HTTP 429')
    monkeypatch.setattr(adapters,'fetch',fail)
    result=collect('rostov',{'cursor':{'deal':1,'page':4}})
    assert result['manifest']['next_cursor']['current']=={'url':ROOTS[1],'page':4}
    assert result['manifest']['errors'] and not result['manifest']['catalogue_complete']

def test_fresh_small_address_cache_is_not_accepted_for_whole_city():
    p={'records':[{}],'observed_at':now().isoformat(),'data_epoch':now().isoformat(),'manifest':{'coverage_bbox_wsen':[39.615,47.189,39.745,47.270]}}
    assert usable_addresses(p) and not usable_addresses(p,'rostov')

def test_fresh_partial_catalogue_still_needs_automatic_continuation():
    p={'source':'yandex-realty-rostov','offers':[{}],'observed_at':now().isoformat(),'manifest':{'adapter_version':4,'next_cursor':{'current':{'url':ROOTS[0],'page':8},'pending':[]}}}
    assert needs_collection(p)
    p['manifest']['next_cursor']=None
    assert not needs_collection(p)

def test_address_coverage_union_is_checked_without_inventing_bbox_coverage():
    from shapely.geometry import box,mapping
    p={'records':[{}],'observed_at':now().isoformat(),'data_epoch':now().isoformat(),'manifest':{'coverage':mapping(box(39.45,47.10,39.7,47.45).union(box(39.7,47.10,40,47.45)))}}
    assert usable_addresses(p,'rostov')
    p['manifest']['coverage']=mapping(box(39.6,47.18,39.65,47.22))
    assert usable_addresses(p) and not usable_addresses(p,'rostov')

def test_failed_geocoding_preserves_previous_exact_location_only_for_same_address(tmp_path):
    from app.property_jobs import retain_previous
    path=tmp_path/'offers.json';old={'source':'rbn-rostov','offer_key':'1','street_address':'Ленина, 1','lon':39.62,'lat':47.20,'coordinate_status':'matched','observed_at':'2026-10-12'}
    path.write_text(json.dumps({'offers':[old]}))
    fresh={'source':'rbn-rostov','offer_key':'1','street_address':'Ленина, 1','lon':None,'lat':None,'coordinate_status':'unresolved'}
    result=retain_previous({'offers':[fresh]},path,'rbn-rostov')
    assert result['offers'][0]['lon']==39.62 and result['offers'][0]['coordinate_observed_at']=='2026-10-12'
    fresh={**fresh,'street_address':'Ленина, 2','lon':None,'lat':None}
    assert retain_previous({'offers':[fresh]},path,'rbn-rostov')['offers'][0]['lon'] is None

def test_agency_link_does_not_discard_public_aggregator_offer():
    body=page().decode()
    body=body.replace('"url": "//realty.yandex.ru/offer/10"','"url": "https://agency.example/objects/100", "unsignedInternalUrl": "//realty.yandex.ru/offer/10"')
    r,_=parse_page(body.encode(),'2026-10-13')
    assert len(r)==1 and r[0]['source_url']=='https://realty.yandex.ru/offer/10'

def with_sections(body,urls):
    text=body.decode();state=json.loads(text.split(' = ',1)[1].split(';</script>')[0])
    state['search']['searchPresets']=[{'links':[{'alias':u.rstrip('/').rsplit('/',1)[-1],'url':u,'offersCount':50} for u in urls]}]
    return ('<script id="initial_state_script">window.INITIAL_STATE = '+json.dumps(state)+';</script>').encode()

def test_only_published_supported_local_sections_can_expand_crawl():
    rows,pager=parse_page(with_sections(page(),[ROOTS[0]+'ofis/','https://foreign.example/ofis/',ROOTS[0]+'zhiloy-dom/']),'2026-10-13')
    assert [s['url'] for s in pager['published_sections']]==[ROOTS[0]+'ofis/']

def test_completed_roots_discover_sections_without_repeating_all_pages(monkeypatch):
    urls=[]
    def fetch(url,*args,**kwargs):
        urls.append(url);root=ROOTS[0] if '/kupit/' in url else ROOTS[1]
        return with_sections(page(),[root+'ofis/']),{'observed_at':'2026-10-13'}
    monkeypatch.setattr(adapters,'fetch',fetch)
    monkeypatch.setattr('app.property_realty.time.sleep',lambda seconds:None)
    result=collect('rostov',{'roots_already_collected':True,'pages':2})
    assert urls==ROOTS
    cursor=result['manifest']['next_cursor']
    assert cursor['current']['url']==ROOTS[0]+'ofis/' and cursor['pending'][0]['url']==ROOTS[1]+'ofis/'
    assert result['manifest']['completed_sections']==2

def test_section_resume_uses_saved_next_page_and_does_not_reopen_roots(monkeypatch):
    urls=[]
    def fetch(url,*args,**kwargs):urls.append(url);return page(1),{'observed_at':'2026-10-13'}
    monkeypatch.setattr(adapters,'fetch',fetch)
    result=collect('rostov',{'pages':1,'cursor':{'current':{'url':ROOTS[0]+'ofis/','page':1},'pending':[],'visited':ROOTS}})
    assert urls==[ROOTS[0]+'ofis/?page=2']
    assert result['manifest']['next_cursor']['current']['page']==2
    assert result['manifest']['next_cursor']['pending']==[]

def test_rejected_rows_do_not_skip_remaining_catalogue_pages(monkeypatch):
    monkeypatch.setattr(adapters,'fetch',lambda *args,**kwargs:(page(geo=213),{'observed_at':'2026-10-13'}))
    result=collect('rostov',{'pages':1})
    assert not result['offers'] and result['manifest']['next_cursor']['current']=={'url':ROOTS[0],'page':1}

def test_unpublished_cursor_url_is_rejected_before_network(monkeypatch):
    import pytest
    monkeypatch.setattr(adapters,'fetch',lambda *args,**kwargs:(_ for _ in ()).throw(AssertionError('must not fetch')))
    with pytest.raises(ValueError,match='ссылка'):
        collect('rostov',{'cursor':{'current':{'url':'https://private.example/','page':0}}})

def test_missing_exact_pin_retains_valid_offer_without_inventing_position():
    body=page().decode().replace('"longitude": 39.62, ', '')
    rows,_=parse_page(body.encode(),'2026-10-13')
    assert len(rows)==1 and rows[0]['coordinate_status']=='unresolved' and 'lon' not in rows[0]

def test_land_keeps_its_explicit_type_instead_of_becoming_unknown_premises():
    body=page().decode().replace('"active": true','"commercial": {"commercialTypes": ["LAND"]}, "active": true')
    rows,_=parse_page(body.encode(),'2026-10-13')
    assert rows[0]['property_type']=='land'

def test_land_is_excluded_from_current_premises_map_and_prices(monkeypatch):
    from types import SimpleNamespace
    from shapely.geometry import box,mapping
    from app import mvp_routes
    project=SimpleNamespace(city='Ростов-на-Дону',territory_geojson=mapping(box(39.60,47.19,39.64,47.21)),analysis_crs=32637)
    class Session:
        def get(self,*args):return project
        def scalars(self,*args):return []
    basic={'source':'fixture','deal_type':'sale','area_m2':50,'price_rub':100000,'price_unit':'total','lon':39.62,'lat':47.20,'observed_at':now().isoformat()}
    payload={'offers':[{**basic,'offer_key':'land','property_type':'land'},{**basic,'offer_key':'office','property_type':'office'}],'feeds':[]}
    monkeypatch.setattr(mvp_routes,'_offers_payload',lambda p:payload)
    _,meta,rows=mvp_routes._project_offers('fixture',Session())
    assert [r['offer_key'] for r in rows]==['office'] and meta['excluded_non_premises_count']==1
