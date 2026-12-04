"""Automatic scenario profiles for every registry category.

Numeric defaults are model assumptions, never claimed to be observed market facts.
Public price evidence can replace only the price proxy; it cannot establish demand,
margin, capital or actual average transaction value.
"""
from copy import deepcopy
import math
from .categories import ROWS, BY_ID, ancestors

VERSION='economic-models/2'
FAMILIES={
 'retail':dict(model='transactions',radius=700,area=70,area_range=[25,200],check=1500,visits=.3,margin=.35,staff=2,fixed=30000,capital=1800000,capacity_day=120,budget_share=.04,salary_category='retail_staff',audience='all'),
 'food':dict(model='transactions',radius=700,area=80,area_range=[30,250],check=700,visits=1.5,margin=.55,staff=4,fixed=45000,capital=2200000,capacity_day=160,budget_share=.06,salary_category='food',audience='adult'),
 'services':dict(model='appointments',radius=900,area=45,area_range=[15,150],check=1800,visits=.15,margin=.65,staff=2,fixed=20000,capital=800000,capacity_day=16,budget_share=.025,salary_category='service_staff',audience='adult'),
 'health':dict(model='appointments',radius=1500,area=120,area_range=[50,350],check=2800,visits=.15,margin=.60,staff=5,fixed=100000,capital=6000000,capacity_day=30,budget_share=.045,salary_category='medical',audience='all'),
 'education':dict(model='subscription',radius=1500,area=110,area_range=[40,350],check=6000,visits=.025,margin=.75,staff=4,fixed=50000,capital=2000000,capacity_month=100,budget_share=.035,salary_category='education_staff',audience='children'),
 'sport':dict(model='subscription',radius=1500,area=180,area_range=[60,700],check=3500,visits=.035,margin=.80,staff=4,fixed=70000,capital=4500000,capacity_month=250,budget_share=.025,salary_category='sport_staff',audience='adult'),
 'auto':dict(model='appointments',radius=2000,area=160,area_range=[50,700],check=4500,visits=.07,margin=.45,staff=4,fixed=70000,capital=3500000,capacity_day=25,budget_share=.07,salary_category='auto_staff',audience='adult'),
 'entertainment':dict(model='transactions',radius=1800,area=200,area_range=[80,1000],check=900,visits=.2,margin=.70,staff=5,fixed=100000,capital=6000000,capacity_day=150,budget_share=.025,salary_category='service_staff',audience='all'),
 'accommodation':dict(model='occupancy',radius=1800,area=350,area_range=[100,1800],check=3500,visits=0,margin=.75,staff=5,fixed=120000,capital=10000000,capacity_month=450,occupancy=.5,budget_share=None,salary_category='hotel_staff',audience='visitors'),
 'office':dict(model='business_clients',radius=1800,area=65,area_range=[20,250],check=12000,visits=.08,margin=.80,staff=3,fixed=45000,capital=1200000,capacity_month=60,budget_share=None,salary_category='office_staff',audience='businesses'),
 'transport':dict(model='throughput',radius=2000,area=250,area_range=[60,1200],check=120,visits=0,margin=.12,staff=6,fixed=160000,capital=15000000,capacity_day=1500,occupancy=.5,budget_share=None,salary_category='transport_staff',audience='passengers'),
}
# Category-specific format assumptions: not measurements, franchise promises or tariffs.
OVERRIDES={
 'pickup_point':dict(model='commission',radius=900,area=60,area_range=[40,150],check=2000,visits=2,margin=.04,staff=2,fixed=20000,capital=500000,capacity_day=220,budget_share=.12,salary_category='pickup_point',audience='adult'),
 'coffee':dict(radius=500,area=45,area_range=[15,100],check=250,visits=3,margin=.65,staff=2,fixed=25000,capital=900000,capacity_day=180,budget_share=.03,salary_category='coffee'),
 'pharmacy':dict(model='transactions',radius=700,area=70,area_range=[40,200],check=600,visits=.7,margin=.25,staff=2,fixed=30000,capital=2000000,capacity_day=160,budget_share=.035,salary_category='pharmacy',audience='older'),
 'grocery':dict(radius=500,area=150,area_range=[80,500],check=500,visits=20,margin=.22,staff=3,fixed=60000,capital=3000000,capacity_day=600,budget_share=.30,salary_category='grocery'),
 'beauty':dict(radius=700,area=55,area_range=[20,180],check=1200,visits=.6,margin=.75,staff=2,fixed=25000,capital=1200000,capacity_day=20,salary_category='beauty'),
 'bakery':dict(check=350,visits=5,margin=.55,staff=4,area=70,fixed=60000,capital=2500000,capacity_day=300,budget_share=.04,salary_category='bakery_staff'),
 'butcher':dict(check=1000,visits=2,margin=.28,staff=3,capital=2200000,budget_share=.06),
 'fish':dict(check=1200,visits=.8,margin=.30,staff=2,capital=2000000,budget_share=.025),
 'confectionery':dict(check=600,visits=1,margin=.5,staff=3,capital=1800000),
 'alcohol':dict(check=900,visits=2,margin=.28,capital=3000000,budget_share=.04),
 'flowers':dict(check=2000,visits=.12,margin=.55,capital=1200000,capacity_day=60),
 'pet_shop':dict(check=1400,visits=.6,margin=.35,capital=2000000),
 'clothes':dict(check=3500,visits=.12,margin=.45,area=110,capital=3500000),
 'shoes':dict(check=4500,visits=.06,margin=.40,area=90,capital=3000000),
 'children_goods':dict(check=2000,visits=.2,margin=.35,area=100,audience='children'),
 'cosmetics':dict(check=1100,visits=.4,margin=.40),
 'electronics':dict(check=20000,visits=.02,margin=.18,area=130,capital=8000000),
 'mobile_phone':dict(check=6000,visits=.035,margin=.25,capital=3000000),
 'furniture':dict(radius=1800,check=30000,visits=.012,margin=.35,area=250,area_range=[120,800],capital=7000000),
 'hardware':dict(radius=1200,check=2500,visits=.25,margin=.30,area=180,area_range=[70,600],capital=4500000),
 'books':dict(check=900,visits=.3,margin=.35),
 'jewelry':dict(check=14000,visits=.015,margin=.40,capital=10000000),
 'sport_goods':dict(check=4000,visits=.08,margin=.35,area=110,capital=3500000),
 'restaurant':dict(check=1500,visits=.7,area=160,area_range=[80,400],staff=8,capital=7000000,fixed=120000,capacity_day=150),
 'fast_food':dict(check=450,visits=3,area=70,staff=5,capital=2500000,capacity_day=250),
 'pizza':dict(check=1000,visits=1.3,area=100,staff=5,capital=3500000,capacity_day=160),
 'sushi':dict(check=1300,visits=.8,area=80,staff=5,capital=2800000,capacity_day=130),
 'canteen':dict(check=350,visits=6,area=130,staff=6,capital=3500000,capacity_day=350),
 'bar':dict(check=1300,visits=.7,area=100,staff=4,capital=4500000,capacity_day=120),
 'parcel_locker':dict(model='commission',radius=500,check=1800,visits=.7,margin=.035,area=8,area_range=[3,20],staff=.2,fixed=12000,capital=800000,capacity_day=70,budget_share=.05),
 'hairdresser':dict(check=1100,visits=.4,staff=3,capital=1200000,capacity_day=24,salary_category='beauty'),
 'barbershop':dict(check=1800,visits=.25,staff=3,capital=1800000,capacity_day=24,salary_category='beauty'),
 'nails':dict(check=1800,visits=.3,staff=3,capital=1000000,capacity_day=12,salary_category='nails_staff'),
 'dry_cleaning':dict(check=1200,visits=.15,margin=.55,area=70,staff=3,capital=2500000,capacity_day=70),
 'repair':dict(check=3000,visits=.06,margin=.55,staff=2,capital=1000000,capacity_day=10),
 'tailor':dict(check=1500,visits=.08,staff=2,capital=700000,capacity_day=12),
 'shoe_repair':dict(check=800,visits=.07,staff=1,area=20,capital=350000,capacity_day=15),
 'photo':dict(model='transactions',check=600,visits=.12,staff=1.5,capital=650000,capacity_day=60),
 'post':dict(model='commission',check=600,visits=.4,margin=.25,staff=3,capital=1800000,capacity_day=180),
 'clinic':dict(check=2800,staff=6,capacity_day=35),
 'dentist':dict(check=6500,visits=.06,staff=5,margin=.55,capital=10000000,capacity_day=18,salary_category='dentist_staff'),
 'laboratory':dict(check=1800,visits=.12,staff=3,margin=.45,area=60,capital=2500000,capacity_day=70),
 'optics':dict(model='transactions',check=6000,visits=.025,staff=2,margin=.5,area=55,capital=2000000,capacity_day=30),
 'veterinary':dict(check=2200,visits=.055,staff=4,capital=4500000,capacity_day=25,salary_category='vet_staff'),
 'hospital':dict(radius=5000,area=2500,area_range=[1000,10000],check=6000,visits=.025,staff=45,fixed=1500000,capital=250000000,capacity_day=80,comparison_eligible=False,format_note='Операционный сценарий платного медицинского учреждения; разрешения и стационарная инфраструктура не подтверждены'),
 'kindergarten':dict(check=25000,visits=.015,staff=8,area=220,area_range=[100,600],capital=5000000,capacity_month=50,format_note='Сценарий частного детского сада с платными местами'),
 'school':dict(check=30000,visits=.008,staff=16,area=700,area_range=[350,2500],capital=30000000,capacity_month=150,format_note='Сценарий частной платной школы; образовательные разрешения и программа не подтверждены'),
 'university':dict(radius=5000,check=18000,visits=.01,staff=30,area=2000,area_range=[800,12000],capital=150000000,capacity_month=500,audience='young',comparison_eligible=False,format_note='Сценарий платного образовательного учреждения; региональный набор и программа не подтверждены'),
 'tutoring':dict(check=5500,visits=.03,staff=3,capital=1500000,capacity_month=120),
 'language_school':dict(check=6500,visits=.025,staff=4,capital=1800000,capacity_month=140,audience='all'),
 'children_center':dict(check=7000,visits=.04,staff=4,capital=2200000,capacity_month=120),
 'driving_school':dict(check=12000,visits=.008,staff=5,capital=5000000,capacity_month=100,audience='young'),
 'fitness':dict(area=600,area_range=[200,1800],staff=7,capital=15000000,capacity_month=800),
 'yoga':dict(check=4500,area=100,staff=3,capital=1500000,capacity_month=150),
 'dance':dict(check=4500,area=130,staff=3,capital=2000000,capacity_month=160),
 'swimming':dict(check=6000,area=900,area_range=[400,5000],staff=12,capital=80000000,fixed=500000,capacity_month=700),
 'car_service':dict(check=6500,staff=5,capital=6000000,capacity_day=20),
 'car_wash':dict(check=900,visits=.35,margin=.70,area=130,staff=4,capital=5000000,capacity_day=100),
 'tyres':dict(check=2200,visits=.065,margin=.65,staff=3,capital=2200000,capacity_day=45),
 'car_parts':dict(model='transactions',check=3500,visits=.07,margin=.30,staff=3,area=100,capital=4000000,capacity_day=100,salary_category='retail_staff'),
 'car_dealer':dict(model='transactions',radius=3500,check=2000000,visits=.0015,margin=.10,staff=8,area=700,area_range=[250,5000],capital=80000000,capacity_day=6,salary_category='retail_staff'),
 'fuel':dict(model='transactions',radius=2500,check=2200,visits=.6,margin=.12,staff=6,area=1500,area_range=[600,10000],capital=90000000,capacity_day=700,comparison_eligible=False,format_note='Сценарий АЗС; земля, инженерные сети и требования к размещению не подтверждены'),
 'cinema':dict(check=600,visits=.15,area=500,area_range=[200,3000],staff=8,capital=35000000,capacity_day=400),
 'bowling':dict(check=1800,visits=.05,area=350,area_range=[150,2000],staff=6,capital=18000000,capacity_day=120),
 'children_play':dict(check=700,visits=.15,area=200,staff=4,capital=5000000,capacity_day=150,audience='children'),
 'hotel':dict(area=500,capacity_month=600,staff=6,capital=18000000),
 'hostel':dict(check=1000,area=220,staff=4,capital=5000000,capacity_month=900),
 'business_center':dict(model='occupancy',check=12000,area=800,area_range=[250,8000],staff=5,fixed=200000,capital=35000000,capacity_month=100,occupancy=.55,format_note='Сценарий коворкинга/арендных рабочих мест; стоимость приобретения здания не включена'),
 'bank':dict(model='subscription',audience='adult',check=700,visits=.05,margin=.8,staff=6,area=140,capital=15000000,capacity_month=1500,comparison_eligible=False,format_note='Только операционный сценарий обслуживания клиентов; кредитный портфель, риски и банковский капитал не моделируются'),
 'real_estate':dict(model='appointments',audience='adult',check=70000,visits=.007,margin=.6,staff=4,capital=1500000,capacity_month=12),
 'legal':dict(check=14000,visits=.05,staff=3,capital=1000000,capacity_month=65),
 'accounting':dict(check=9000,visits=.1,staff=3,capital=800000,capacity_month=70),
 'bus_station':dict(check=500,margin=.08,area=600,staff=10,capital=40000000,capacity_day=1800,comparison_eligible=False,format_note='Операционный сценарий комиссии с билетов; пассажиропоток и сеть перевозчиков не подтверждены'),
 'railway_station':dict(check=1500,margin=.06,radius=5000,area=2000,area_range=[800,20000],staff=30,capital=250000000,capacity_day=5000,comparison_eligible=False,format_note='Операционный сценарий пассажирского терминала; спрос определяется сетью и не подтверждён локальным населением'),
 'taxi':dict(model='commission',audience='adult',check=500,visits=1.2,margin=.15,area=30,staff=3,capital=900000,capacity_day=500,format_note='Сценарий диспетчерской/партнёра; стоимость собственного автопарка не включена'),
}


def root(key):
    while BY_ID[key].get('parent'):key=BY_ID[key]['parent']
    return key


def build_profiles():
    profiles={}
    for row in ROWS:
        key=row['id'];family=root(key);p=deepcopy(FAMILIES[family]);p.update(OVERRIDES.get(key,{}))
        p.update(category_id=key,label=row['label'],family=family,model_version=VERSION,model_available=True,
                 comparison_eligible=p.get('comparison_eligible',p['model'] not in ('occupancy','throughput')),aggregate=row['parent'] is None,
                 billing_period='month' if p['model'] in ('subscription','business_clients') else 'transaction',
                 evidence_basis='reference_scenario',format_note=p.get('format_note','Параметры формата — сценарные допущения, не замеры действующего бизнеса'))
        p['capacity_month']=p.get('capacity_month',p.get('capacity_day',100)*30)
        p['price_proxy_enabled']=not p['aggregate'] and key not in ('bank','real_estate') and p['model'] not in ('commission','throughput','occupancy')
        p['default_parameters']={k:p[k] for k in ('radius','area','check','visits','margin','staff','fixed','capital','capacity_month')}
        profiles[key]=p
    return profiles


PROFILES=build_profiles()


def profiles_for(inputs):
    from .economic_parameters import usable_proxy
    from .business_evidence import business_today,source_day
    profiles=deepcopy(PROFILES);evidence=inputs.get('economic_parameters') or {}
    rows=evidence.get('categories',{})
    today=source_day(inputs['today']) if inputs.get('today') else business_today()
    for key,p in profiles.items():
        source=rows.get(key,{})
        advertised=source.get('price_proxy')
        proxy=usable_proxy(advertised.get('sources',[]),p,today) if isinstance(advertised,dict) else None
        # Two independent providers, exact RUB prices and fresh dated pages are required upstream.
        if p['price_proxy_enabled'] and isinstance(proxy,dict) and type(proxy.get('value')) in (int,float) and math.isfinite(proxy['value']) and proxy['value']>0 and proxy.get('provider_count',0)>=2:
            p['check']=proxy['value'];p['price_evidence']=proxy;p['evidence_basis']='public_price_proxy_with_assumptions'
        p['parameter_evidence']=source or {'state':'reference_assumptions','sources':[],'missing':['Нет сопоставимых публичных цен; используется сценарный ориентир']}
        if advertised and not proxy:
            p['parameter_evidence']={'state':'reference_assumptions','sources':[],'missing':['Публичные цены не прошли повторную проверку свежести, независимости источников или единиц; используется сценарный ориентир']}
    return profiles
