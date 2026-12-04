"""Versioned local population rasters, fractional cells and explicit NoData/coverage."""
import hashlib,json,math,re,time
from functools import lru_cache
from pathlib import Path
import numpy as np
import rasterio
from rasterio.windows import from_bounds,Window
from pyproj import CRS,Transformer
from shapely import box as boxes,intersection,area as areas,prepare,covers,intersects
from shapely.geometry import shape,box
from shapely import transform
from .config import settings

MAX_PIXELS=500000
def datasets():
    result=[]
    for path in sorted((settings.data_dir/'published/population').glob('*.manifest.json')):
        try:
            if path.stat().st_size>1_000_000:continue
            manifest=json.loads(path.read_text(encoding='utf-8'))
            if isinstance(manifest,dict) and isinstance(manifest.get('id'),str):result.append(manifest)
        except (OSError,ValueError):continue
    return result

def load_dataset(identity):
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,160}',identity):raise ValueError('Некорректный ID растра')
    matches=[m for m in datasets() if m['id']==identity]
    if len(matches)!=1:raise ValueError('Растр населения не найден; загрузите подготовленный вырез')
    manifest=matches[0]
    if manifest.get('units') not in ('people_per_cell','people_per_km2') or type(manifest.get('year'))!=int:raise ValueError('В паспорте растра нужны год и единицы people_per_cell/people_per_km2')
    if not isinstance(manifest.get('raster_file'),str) or not isinstance(manifest.get('raster_checksum'),str):raise ValueError('Неполный паспорт растра населения')
    path=(settings.data_dir/'published/population'/manifest['raster_file']).resolve()
    if not path.is_relative_to((settings.data_dir/'published/population').resolve()) or not path.is_file():raise ValueError('Файл растра отсутствует или путь некорректен')
    if hashlib.sha256(path.read_bytes()).hexdigest()!=manifest['raster_checksum']:raise ValueError('Checksum растра изменился; нужна новая версия')
    return manifest,path

@lru_cache(maxsize=32)
def _validate_metric_crs(wkt):
    spec=CRS.from_user_input(wkt)
    if not spec.is_projected or any(a.unit_name!='metre' for a in spec.axis_info) or spec.to_epsg()==3857:raise ValueError('Для населения нужен метрический растр с подходящей проекцией площади, не Web Mercator')

def statistics(raster,zone,units,check_cancel=None):
    geometry=transform(zone, Transformer.from_crs(4326,raster.crs,always_xy=True).transform, interleaved=False)
    return projected_statistics(raster,geometry,units,check_cancel)

def projected_statistics(raster,geometry,units,check_cancel=None):
    """Same fractional model for an already clipped geometry in the raster CRS."""
    _validate_metric_crs(raster.crs.to_wkt())
    if units not in ('people_per_cell','people_per_km2'):raise ValueError('Неизвестные единицы населения')
    affine=raster.transform
    if affine.b or affine.d or affine.a<=0 or affine.e>=0 or raster.count!=1:raise ValueError('Нужна одна полоса североориентированного растра')
    prepare(geometry);started=time.monotonic()
    zone_area=geometry.area
    if zone_area<=0:raise ValueError('Пустая зона населения')
    extent=box(*raster.bounds);inside=geometry.intersection(extent)
    known_people=covered_area=nodata_area=valid_area=0.0;intersected_pixels=0;window_pixels=0
    if not inside.is_empty and inside.area>0:
        raw=from_bounds(*inside.bounds,affine)
        c0=max(0,math.floor(raw.col_off));r0=max(0,math.floor(raw.row_off))
        c1=min(raster.width,math.ceil(raw.col_off+raw.width));r1=min(raster.height,math.ceil(raw.row_off+raw.height))
        width=c1-c0;height=r1-r0;window_pixels=width*height
        if window_pixels>MAX_PIXELS:raise ValueError('Расчёт населения превышает500000 пикселей; уменьшите зону')
        values=raster.read(1,window=Window(c0,r0,width,height),masked=True)
        data=values.data.ravel().astype(float);mask=np.ma.getmaskarray(values).ravel()
        pixel_area=abs(affine.a*affine.e)
        for offset in range(0,window_pixels,4096):
            if time.monotonic()-started>60:raise ValueError('Расчёт населения превысил60s; уменьшите зону')
            if check_cancel and not check_cancel():return None
            indices=np.arange(offset,min(offset+4096,window_pixels))
            columns=c0+indices%width;rows=r0+indices//width
            west=affine.c+columns*affine.a;north=affine.f+rows*affine.e
            pixels=boxes(west,north+affine.e,west+affine.a,north)
            full=covers(geometry,pixels);boundary=~full&intersects(geometry,pixels)
            weights=np.zeros(len(indices));weights[full]=pixel_area
            weights[boundary]=areas(intersection(pixels[boundary],geometry))
            touched=weights>1e-6;bad=mask[indices]|~np.isfinite(data[indices]);valid=touched&~bad
            if np.any((data[indices]<0)&valid):raise ValueError('Отрицательное население вне NoData')
            covered_area+=float(weights[touched].sum());nodata_area+=float(weights[touched&bad].sum());valid_area+=float(weights[valid].sum());intersected_pixels+=int(touched.sum())
            factors=weights[valid]/pixel_area if units=='people_per_cell' else weights[valid]/1e6
            known_people+=float(np.sum(data[indices][valid]*factors))
    coverage=min(1,covered_area/zone_area);valid_coverage=min(1,valid_area/zone_area)
    status='no_data' if valid_area<=0 else 'partial' if valid_coverage<.999999 else 'available'
    return {'people':round(known_people,3) if valid_area>0 else None,'density_people_km2_valid_area':round(known_people/(valid_area/1e6),3) if valid_area>0 else None,'area_m2':zone_area,'covered_area_m2':covered_area,'valid_area_m2':valid_area,'coverage_fraction':round(coverage,6),'valid_coverage_fraction':round(valid_coverage,6),'nodata_fraction_of_covered':round(nodata_area/covered_area,6) if covered_area>0 else None,'outside_fraction':round(max(0,1-coverage),6),'intersected_pixels':intersected_pixels,'window_pixels':window_pixels,'status':status,'method':'Exact polygon/pixel intersections in raster metric projection; uniform allocation within each pixel; only valid covered pixels contribute','input_units':units,'output_units':{'people':'persons','density':'persons/km² of valid covered area','area':'m²'}}

def estimate(manifest,path,zone,check_cancel=None):
    with rasterio.open(path) as raster:
        if raster.nodata!=manifest.get('nodata'):raise ValueError('NoData растра отличается от паспорта')
        result=statistics(raster,zone,manifest['units'],check_cancel)
    if result is None:return None
    return {**result,'dataset_id':manifest['id'],'source':manifest['source'],'year':manifest['year'],'raster_checksum':manifest['raster_checksum'],'limitations':['Модель распределения постоянного населения, не измеренный поток','Число относится к году модели; не считается автоматически актуальным населением','Население частично пересечённого пикселя распределено равномерно','За пределами растра и в NoData население неизвестно; экстраполяции нет'],'citation':manifest.get('citation')}
