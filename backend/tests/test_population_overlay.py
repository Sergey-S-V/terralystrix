from types import SimpleNamespace
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from pyproj import Transformer
from shapely import transform
from shapely.geometry import box,mapping
from app import mvp_routes,population


@pytest.mark.parametrize('units',['people_per_cell','people_per_km2'])
@pytest.mark.parametrize('case',['three_quarters','centre_outside','grid_boundary','nodata_zero','different_projection'])
def test_map_and_analysis_share_fractional_pixels(tmp_path,monkeypatch,units,case):
    crs='ESRI:54009' if case=='different_projection' else 'EPSG:32637'
    if case=='different_projection':
        x,y=Transformer.from_crs(4326,crs,always_xy=True).transform(39.63,47.2)
        pixel=1000
    else:
        x,y,pixel=500450 if case=='grid_boundary' else 500000,5200500,100
    values=np.array([[1000]],dtype='float32')
    width=.75 if case=='three_quarters' else .25 if case=='centre_outside' else 1
    if case=='nodata_zero':values=np.array([[10,20],[0,-200]],dtype='float32');width=1.5
    if units=='people_per_km2':values=np.where(values==-200,-200,values/(pixel*pixel/1e6))
    path=tmp_path/'population.tif'
    with rasterio.open(path,'w',driver='GTiff',width=values.shape[1],height=values.shape[0],count=1,dtype='float32',crs=crs,transform=from_origin(x,y,pixel,pixel),nodata=-200) as ds:ds.write(values,1)
    inverse=Transformer.from_crs(crs,4326,always_xy=True)
    zone=transform(box(x,y-values.shape[0]*pixel,x+width*pixel,y),inverse.transform,interleaved=False)
    project=SimpleNamespace(id='control',analysis_crs=32637,territory_geojson=mapping(zone))
    manifest={'id':'fixture','source':'explicit fixture','year':2020,'units':units,'nodata':-200,'raster_checksum':'fixture'}
    class Session:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def get(self,*args):return project
    monkeypatch.setattr(mvp_routes,'_session',lambda:Session())
    monkeypatch.setattr(mvp_routes,'_project_places',lambda *a:([],False))
    monkeypatch.setattr(population,'load_dataset',lambda *a:(manifest,path))
    layer=mvp_routes.overlays('control','fixture')['population']
    exact=population.estimate(manifest,path,zone)
    total=sum(f['properties']['people'] for f in layer['features'])
    assert total==pytest.approx(exact['people'],abs=len(layer['features'])*.001+.001)
    assert layer['summary']['people']==exact['people']
    assert sum(f['properties']['valid_area_m2'] for f in layer['features'])==pytest.approx(exact['valid_area_m2'],rel=1e-6,abs=.01)
    if case=='three_quarters':assert total==pytest.approx(750,abs=.01)
    if case=='centre_outside':assert total==pytest.approx(250,abs=.01)
    if case=='grid_boundary':assert len(layer['features'])==2
    if case=='nodata_zero':assert total==pytest.approx(20,abs=.01) and layer['status']=='partial'
