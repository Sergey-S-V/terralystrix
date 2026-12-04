from types import SimpleNamespace
from shapely.geometry import box,mapping
from app.business_routes import population_snapshot


def project():return SimpleNamespace(id='test',territory_geojson=mapping(box(39.6,47.2,39.7,47.3)))
def manifest(ident,year):return dict(id=ident,year=year,units='people_per_cell',coverage=mapping(box(39.5,47.1,39.8,47.4)))
def population(status='available',people=0,area=250000):
    return {'population':dict(status=status,features=[dict(properties=dict(people=people,valid_area_m2=area))])}


def test_nodata_primary_uses_valid_backup_and_preserves_rejection_reason():
    calls=[]
    def load(pid,ident):
        calls.append(ident);return population('no_data',None,0) if ident=='new' else population()
    value,chosen,checks=population_snapshot(project(),[manifest('new',2020),manifest('backup',2019)],load)
    assert chosen['id']=='backup' and calls==['new','backup']
    assert checks[0]['status']=='rejected' and value['features'][0]['properties']['people']==0


def test_missing_files_do_not_prevent_other_local_sources():
    def load(pid,ident):
        if ident.startswith('bad'):raise OSError('missing raster')
        return population('partial',100,500)
    manifests=[manifest('bad'+str(i),2020) for i in range(5)]+[manifest('valid',2019)]
    value,chosen,checks=population_snapshot(project(),manifests,load)
    assert chosen['id']=='valid' and len(checks)==6 and value['status']=='partial'


def test_all_nodata_remains_unavailable_with_no_fabricated_population():
    value,chosen,checks=population_snapshot(project(),[manifest('a',2020)],lambda *args:population('available',None,0))
    assert chosen is None and value=={'features':[],'status':'unavailable'} and checks[0]['status']=='rejected'


def test_malformed_feature_properties_do_not_stop_valid_backup():
    def load(pid,ident):return {'population':{'status':'available','features':[{'properties':None}]}} if ident=='bad' else population()
    value,chosen,checks=population_snapshot(project(),[manifest('bad',2020),manifest('good',2019)],load)
    assert chosen['id']=='good' and checks[0]['status']=='rejected'


def test_geometric_coverage_with_most_pixels_missing_uses_valid_backup():
    def load(pid,ident):
        value=population('partial' if ident=='new' else 'available',100,500)
        value['population']['summary']={'valid_coverage_fraction':.05 if ident=='new' else 1}
        return value
    value,chosen,checks=population_snapshot(project(),[manifest('new',2020),manifest('backup',2019)],load)
    assert chosen['id']=='backup' and checks[0]['status']=='rejected'
    assert value['summary']['valid_coverage_fraction']==1
