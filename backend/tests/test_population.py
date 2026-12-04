import numpy as np
import pytest
from affine import Affine
from rasterio.io import MemoryFile
from pyproj import Transformer
from shapely.geometry import box
from shapely import transform
from app.population import statistics

@pytest.mark.parametrize('units',['people_per_cell','people_per_km2'])
def test_fractional_count_density_nodata_and_valid_zero(units):
    x,y=Transformer.from_crs(4326,'ESRI:54009',always_xy=True).transform(37.61,55.77)
    affine=Affine(100,0,x,0,-100,y)
    values=np.array([[10,20],[0,-200]],dtype='float32')
    if units=='people_per_km2':values=np.where(values==-200,-200,values*100)
    to_geo=Transformer.from_crs('ESRI:54009',4326,always_xy=True).transform
    with MemoryFile() as memory:
        with memory.open(driver='GTiff',width=2,height=2,count=1,dtype='float32',crs='ESRI:54009',transform=affine,nodata=-200) as raster:
            raster.write(values,1)
            result=statistics(raster,transform(box(x,y-200,x+150,y),to_geo,interleaved=False),units)
            assert result['people']==pytest.approx(20,abs=1e-4)
            assert result['valid_area_m2']==pytest.approx(25000,abs=.01)
            assert result['nodata_fraction_of_covered']==pytest.approx(1/6,abs=1e-6)
            assert result['density_people_km2_valid_area']==pytest.approx(800,abs=.01)
            zero=statistics(raster,transform(box(x,y-200,x+100,y-100),to_geo,interleaved=False),units)
            assert zero['people']==0 and zero['status']=='available'
            missing=statistics(raster,transform(box(x+100,y-200,x+200,y-100),to_geo,interleaved=False),units)
            assert missing['people'] is None and missing['nodata_fraction_of_covered']==1
            outside=statistics(raster,transform(box(x+300,y-200,x+400,y-100),to_geo,interleaved=False),units)
            assert outside['people'] is None and outside['outside_fraction']==1
