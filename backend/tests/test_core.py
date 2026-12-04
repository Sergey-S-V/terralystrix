import io,json
from pathlib import Path
import pytest
from shapely.geometry import Point,shape
from pyproj import Geod,Transformer
from app.geoanalysis import radius_zone,projected,check_point,validate_geometry
from app.imports import read_table,validate_rows,safe_csv
from app.adapters import parse_vkusvill,normalize_osm,AdapterError,validate_url
from app.schemas import AppSettingsIn

TERRITORY={'type':'Polygon','coordinates':[[[37.6,55.76],[37.625,55.76],[37.625,55.78],[37.6,55.78],[37.6,55.76]]]}

def test_meters_coordinates_and_boundary():
    zone=radius_zone(37.6125,55.77,500,32637)
    area=projected(zone,32637).area
    assert area==pytest.approx(3.1415926535*500**2,rel=.001)
    boundary=zone.exterior.coords[0]
    assert shape(zone.__geo_interface__).covers(Point(boundary))
    _,_,meters=Geod(ellps='WGS84').inv(37.6125,55.77,*boundary)
    assert meters==pytest.approx(500,rel=.001)
    with pytest.raises(ValueError,match='переставлены'): check_point(55.77,37.6125,TERRITORY)
    with pytest.raises(ValueError): validate_geometry({'type':'Polygon','coordinates':[[[2.3,48.8],[2.31,48.8],[2.31,48.81],[2.3,48.8]]]})

def test_import_validation_rent_and_repeat_key():
    columns,rows=read_table('name,lon,lat,rent_rub,rent_unit,rent_period\nA,37.6125,55.77,1200,per_m2,month\nB,55.77,37.61,100,total,year\nC,0,0,0,total,month'.encode(),'.csv')
    valid,errors,warnings=validate_rows(rows,{c:c for c in columns},TERRITORY)
    assert len(valid)==1 and [e['row'] for e in errors]==[3,4]
    assert valid[0]['values']['premises']['rent_unit']=='per_m2'
    assert valid[0]['values']['premises']['rent_period']=='month'
    again,_,_=validate_rows(rows,{c:c for c in columns},TERRITORY)
    assert valid[0]['values']['external_id']==again[0]['values']['external_id']
    assert safe_csv('  =1+1').startswith("'")
    assert safe_csv(None)==''

def test_xlsx_formulas_are_rejected():
    from openpyxl import Workbook
    workbook=Workbook();workbook.active.append(['name','lon','lat']);workbook.active.append(['=HYPERLINK("https://example.org")',37.61,55.77])
    stream=io.BytesIO();workbook.save(stream)
    with pytest.raises(ValueError,match='Формула'): read_table(stream.getvalue(),'.xlsx')

def test_public_parser_missing_and_unknown_fields():
    data={'a':{'ID':'a','LAT':'55.77','LON':'37.61','ADDRESS':'Street','unknown':42},'b':{'ID':'b','ADDRESS':'No coordinates'}}
    records=parse_vkusvill(('<script>shopListItems='+json.dumps(data)+';</script>').encode())
    assert len(records)==1 and records[0]['external_id']=='a'
    assert records[0]['source_updated_at'] is None
    with pytest.raises(AdapterError,match='shopListItems'): parse_vkusvill(b'<html>schema changed</html>')
    with pytest.raises(AdapterError): normalize_osm({'remark':'timeout','elements':[]})
    assert normalize_osm({'elements':[]})==[]

def test_urls_and_settings():
    for url in ('file:///etc/passwd','http://vkusvill.ru/','https://127.0.0.1/','https://vkusvill.ru.evil.test/','https://user:pass@vkusvill.ru/'):
        with pytest.raises(AdapterError): validate_url(url,['vkusvill.ru'])
    with pytest.raises(ValueError): AppSettingsIn(timezone='Not/AZone')

def test_known_input_crs_self_intersection_and_csv_numbers():
    x,y=Transformer.from_crs(4326,32637,always_xy=True).transform(37.6125,55.77)
    valid,errors,_=validate_rows([{'name':'Эталон UTM','x':str(x),'y':str(y)}],{'name':'name','lon':'x','lat':'y'},TERRITORY,input_crs=32637)
    assert not errors and valid[0]['values']['lon']==pytest.approx(37.6125,abs=1e-8)
    assert valid[0]['values']['lat']==pytest.approx(55.77,abs=1e-8)
    with pytest.raises(ValueError,match='самопересечения'):
        validate_geometry({'type':'Polygon','coordinates':[[[37.61,55.765],[37.62,55.775],[37.61,55.775],[37.62,55.765],[37.61,55.765]]]})
    assert safe_csv(-12)==-12
    assert safe_csv('-12').startswith("'")

def test_address_only_and_explicit_coordinate_confirmation():
    rows=[{'id':'address-only','address':'Москва, контрольная улица','notes':'проверить вход'}]
    mapping={'external_id':'id','address':'address','notes':'notes'}
    valid,errors,_=validate_rows(rows,mapping,TERRITORY)
    assert not valid and errors[0]['row']==2 and 'Подтвердите' in errors[0]['message']
    valid,errors,_=validate_rows(rows,mapping,TERRITORY,coordinate_overrides={'2':{'lon':37.6125,'lat':55.77}})
    assert not errors and valid[0]['coordinate_confirmed']
    assert valid[0]['values']['name']=='address-only' and valid[0]['values']['notes']=='проверить вход'
    assert valid[0]['original_coordinate']['lon'] is None

def test_invalid_crs_and_availability_date():
    from app.geoanalysis import validate_crs
    from app.schemas import PremisesIn
    with pytest.raises(ValueError,match='Неизвестный'):validate_crs(9999999,shape(TERRITORY))
    with pytest.raises(ValueError,match='Неизвестный'):validate_rows([],{'name':'name','lon':'lon','lat':'lat'},TERRITORY,input_crs=9999999)
    with pytest.raises(ValueError):PremisesIn(available_on='2026-02-30')

def test_source_schema_checked_before_publication():
    from app.adapters import validate_records
    record={'external_id':'1','name':'Known fixture','lon':37.61,'lat':55.77,'categories':['retail'],'categories_raw':{'shop':'convenience'},'source_url':'https://example.org/','coordinate_precision':'fixture','unknown':'preserve'}
    assert validate_records([record],'fixture')[0]['unknown']=='preserve'
    for bad in ({**record,'phone':{'unexpected':'object'}},{**record,'name':'x'*301},{**record,'lon':float('nan')}):
        with pytest.raises(AdapterError) as error:validate_records([bad],'fixture')
        assert error.value.kind=='schema_changed'
