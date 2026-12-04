import pytest
from app.mvp import classify_poi, normalize_offer, latest_offers, price_grid, scope_offers, offer_candidate_external_id
from shapely.geometry import box

def test_offer_rejects_overflow_and_executable_source_links():
    with pytest.raises(ValueError):
        normalize_offer({'offer_key':'overflow','price_rub':1e308,'area_m2':1e308,'price_unit':'per_m2'})
    with pytest.raises(ValueError):
        normalize_offer({'offer_key':'link','price_rub':1000,'area_m2':50,'source_url':'javascript:alert(1)'})

def test_sale_uses_sale_price_and_cannot_keep_rental_metrics():
    result=normalize_offer({'offer_key':'sale','deal_type':'sale','premises':{'area_m2':50,'rent_rub':1000,'sale_price_rub':5_000_000},'monthly_total_rub':1000})
    assert result['sale_total_rub']==5_000_000 and result['price_m2']==100_000
    assert 'monthly_total_rub' not in result

def test_native_outpost_and_brand_names_classify_as_pickup_points():
    assert classify_poi('Parcel desk', {'shop':'outpost','brand':'Ozon'}) == {
        'category':'pickup_point','brand':'ozon','is_pickup':True,'categories':['pickup_point']}
    assert classify_poi('Яндекс офис продаж', {'office':'company','brand':'Яндекс'})['brand'] is None
    assert classify_poi('WB Logistics office', {'office':'logistics'})['is_pickup'] is False
    assert classify_poi('Пункт выдачи Озон', {})['brand']=='ozon'
    assert classify_poi('ПВЗ Вайлдберриз', {})['brand']=='wildberries'
    assert classify_poi('Пункт выдачи WB', {})['brand']=='wildberries'
    locker=classify_poi('Постамат Ozon',{'amenity':'parcel_locker','brand':'Ozon'})
    assert locker['category']=='parcel_locker' and locker['brand'] is None and not locker['is_pickup']

def test_offer_normalization_rejects_non_finite_and_separates_rent_from_sale():
    with pytest.raises(ValueError): normalize_offer({'offer_key':'bad','deal_type':'rent','price_rub':float('nan'),'area_m2':40})
    rent=normalize_offer({'offer_key':'r','source':'x','deal_type':'rent','price_rub':120000,'price_unit':'total','rent_period':'year','area_m2':60})
    sale=normalize_offer({'offer_key':'s','source':'x','deal_type':'sale','price_rub':60000,'price_unit':'per_m2','area_m2':60})
    assert rent['price_m2_month']==pytest.approx(166.6667)
    assert 'price_m2_month' not in sale and sale['price_m2']==60000

def test_legacy_offer_scope_and_candidate_key():
    legacy={'offer_key':'old','source':'archive','premises':{'deal_type':'rent','rent_rub':50000,'rent_period':'month','area_m2':50},'lon':1,'lat':1}
    rows,skipped=scope_offers([legacy,{'offer_key':'unmapped','deal_type':'rent','price_rub':1,'area_m2':2}],box(0,0,2,2))
    assert len(rows)==1 and skipped==1 and rows[0]['price_m2_month']==1000
    assert scope_offers([legacy],box(2,2,3,3))[0]==[]
    assert offer_candidate_external_id('centrkom-rostov','186')=='offer:centrkom-rostov:186'
    per_m2=normalize_offer({'offer_key':'legacy-unit','premises':{'rent_rub':1200,'rent_unit':'per_m2','rent_period':'year','area_m2':50}})
    assert per_m2['area_m2']==50 and per_m2['price_rub']==1200 and per_m2['price_unit']=='per_m2'
    assert per_m2['rent_period']=='year' and per_m2['price_m2_month']==pytest.approx(100)

def test_latest_offer_uses_real_utc_order_and_missing_dates_lose():
    rows=[
        {'offer_key':'same','source':'s','observed_at':'2026-04-02T12:00:00+03:00','deal_type':'rent','price_rub':1000,'area_m2':10},
        {'offer_key':'same','source':'s','observed_at':'2026-04-02T10:30:00Z','deal_type':'rent','price_rub':2000,'area_m2':10},
        {'offer_key':'same','source':'s','deal_type':'rent','price_rub':3000,'area_m2':10},
    ]
    latest=latest_offers(rows)
    assert len(latest)==1 and latest[0]['price_rub']==2000

def test_mvp_route_session_factory_is_defined():
    from app.db import Session
    from app.mvp_routes import _session
    session=_session()
    try: assert isinstance(session,Session.class_)
    finally: session.close()

def test_latest_offer_by_source_and_key_and_sparse_price_grid():
    rows=[
        {'offer_key':'a','source':'one','observed_at':'2026-01-01','deal_type':'rent','price_rub':100000,'area_m2':50,'grid_id':'1:2'},
        {'offer_key':'a','source':'one','observed_at':'2026-02-01','deal_type':'rent','price_rub':150000,'area_m2':50,'grid_id':'1:2'},
        {'offer_key':'a','source':'two','observed_at':'2026-02-01','deal_type':'rent','price_rub':200000,'area_m2':50,'grid_id':'1:2'},
    ]
    latest=latest_offers(rows)
    assert len(latest)==2
    grid=price_grid([normalize_offer({**r,'rent_period':'month'}) for r in latest],min_samples=3)
    assert len(grid)==1 and grid[0]['grid_id']=='1:2' and grid[0]['sample_count']==2 and grid[0]['median_rub_m2'] is None

def test_latest_offers_merges_confident_cross_source_duplicate_and_keeps_provenance():
    rows=[
        {'offer_key':'a','source':'one','deal_type':'rent','price_rub':100000,'area_m2':50,'lon':37.61,'lat':55.77,'address':'ул. Тестовая, 1'},
        {'offer_key':'different-id','source':'two','deal_type':'rent','price_rub':100000,'area_m2':50,'lon':37.610001,'lat':55.770001,'address':'ул. Тестовая, 1','phone':'+70000000000'},
    ]
    latest=latest_offers(rows)
    assert len(latest)==1
    assert latest[0]['merged_sources']==['one','two']
    assert latest[0]['phone']=='+70000000000'


def test_unknown_rental_period_preserves_quote_without_price_grid():
    from app.mvp import price_grid
    row=normalize_offer({'offer_key':'unclear','source':'public fixture','deal_type':'rent','rent_period':None,'area_m2':100,'price_rub':50000})
    assert row['price_rub']==50000 and row['price_status']=='unknown_period'
    assert 'monthly_total_rub' not in row and 'price_m2_month' not in row
    assert price_grid([row])==[]

@pytest.mark.parametrize('legacy',[False,True])
def test_missing_rental_period_cannot_create_monthly_price_or_heat_cell(legacy):
    quote={'rent_rub':50000,'area_m2':100} if legacy else {'price_rub':50000,'area_m2':100}
    raw={'offer_key':'period-missing','deal_type':'rent','lon':37.6,'lat':55.7,
         'monthly_total_rub':999,'price_m2_month':999,**({'premises':quote} if legacy else quote)}
    row=normalize_offer(raw)
    assert row['price_rub']==50000 and row['price_status']=='unknown_period'
    assert row['rent_period'] is None
    assert 'monthly_total_rub' not in row and 'price_m2_month' not in row
    assert price_grid([row],min_samples=1)==[]

def test_duplicate_enrichment_preserves_newest_availability_for_every_input_order():
    from itertools import permutations
    base={'deal_type':'rent','rent_period':'month','price_rub':50000,'area_m2':50,'lon':37.6,'lat':55.7}
    rows=[{**base,'source':'older','offer_key':'a','observed_at':'2026-10-01T00:00:00Z','availability':'reported_available','phone':'+70000000000'},
          {**base,'source':'latest','offer_key':'b','observed_at':'2026-10-12T00:00:00Z','availability':'reported_unavailable'},
          {**base,'source':'middle','offer_key':'c','observed_at':'2026-10-07T00:00:00Z','availability':'unknown'}]
    expected=latest_offers(rows)
    for order in permutations(rows):assert latest_offers(list(order))==expected
    assert len(expected)==1
    row=expected[0]
    assert row['source']=='latest' and row['availability']=='reported_unavailable'
    assert row['observed_at']=='2026-10-12T00:00:00Z'
    assert row['phone']=='+70000000000' and row['field_sources']['phone']=='older'
    assert row['merged_sources']==['latest','middle','older']

def test_obsolete_source_price_does_not_join_another_sources_current_offer():
    from itertools import permutations
    base={'deal_type':'rent','rent_period':'month','area_m2':50,'lon':37.6,'lat':55.7}
    rows=[{**base,'source':'a','offer_key':'one','observed_at':'2026-10-01','price_rub':50000},
          {**base,'source':'a','offer_key':'one','observed_at':'2026-10-12','price_rub':60000},
          {**base,'source':'b','offer_key':'two','observed_at':'2026-10-10','price_rub':50000}]
    expected=latest_offers(rows)
    for order in permutations(rows):assert latest_offers(list(order))==expected
    assert [(r['source'],r['price_rub']) for r in expected]==[('a',60000),('b',50000)]

def test_older_availability_is_not_invented_if_new_source_does_not_report_it():
    base={'deal_type':'rent','rent_period':'month','area_m2':50,'price_rub':50000,'address':'Тестовая, 1'}
    rows=[{**base,'source':'old','offer_key':'a','observed_at':'2026-10-01','availability':'reported_available'},
          {**base,'source':'new','offer_key':'b','observed_at':'2026-10-12'}]
    assert latest_offers(rows)[0].get('availability') is None
