from datetime import datetime,timezone,date
from shapely.geometry import Point
from app.labour_market import role_match,salary_for
from app.geoanalysis import projected
from app.business_evidence import business_today,source_day,rental_inputs

def row(ident,employer,value):
    return dict(key=ident,employer_id=employer,category='coffee',comparable=True,value=value,
                salary_min=value, salary_max=value,lon=39.65,lat=47.2,modified_at='2026-10-13')

def salary(rows):return salary_for(rows,'coffee',projected(Point(39.65,47.2),32637),32637,date(2026,10,14))

def test_combined_title_does_not_override_declared_waiter_position():
    assert role_match('Бармен / Официант / Бариста','Официант','coffee')=='conflicting_position'
    assert role_match('Бармен / Официант / Бариста',None,'coffee')=='mixed_roles'
    assert role_match('Бариста','Бариста','coffee')=='matched'

def test_many_ads_from_one_employer_do_not_create_diverse_sample():
    r=salary([row(str(i),'one',40000) for i in range(20)])
    assert r['sample_count']==20 and r['employer_count']==1 and r['value'] is None

def test_weight_is_balanced_by_employer_not_repeated_ads():
    rows=[row(str(i),'one',40000) for i in range(20)]+[row('b','two',80000),row('c','three',120000)]
    assert salary(rows)['value']==80000

def test_bounds_are_preserved_in_salary_scenarios():
    rows=[{**row(str(i),str(i),50000),'salary_min':40000,'salary_max':60000} for i in range(3)]
    assert salary(rows)['scenario_values']=={'low':60000,'base':50000,'high':40000}

def test_conflicting_roles_and_one_sided_amounts_are_not_used():
    rows=[{**row(str(i),str(i),50000),'comparable':False} for i in range(3)]
    r=salary(rows)
    assert r['value'] is None and r['excluded']['role_or_bounds']==3

def test_business_calendar_is_consistent_at_moscow_midnight(monkeypatch):
    from app import models
    monkeypatch.setattr(models,'now',lambda:datetime(2026,10,13,22,tzinfo=timezone.utc))
    assert business_today()==date(2026,10,14)
    assert source_day('2026-10-13T22:00:00Z')==date(2026,10,14)
    rows=[dict(deal_type='rent',monthly_total_rub=50000,price_m2_month=1000,area_m2=50,observed_at='2026-10-14T00:30:00+03:00')]
    assert len(rental_inputs(rows,business_today())[0])==1
