"""Bounded automatic GHSL point-area acquisition from the official tile index."""
import hashlib,io,json,re,zipfile
from pathlib import Path
from pyproj import Transformer
from shapely.geometry import box,mapping
from .config import settings
from .models import now

def prepare(point,crs,territory=None):
    import rasterio
    from rasterio.windows import from_bounds,Window
    from .adapters import fetch
    from .geoanalysis import radius_zone
    url='https://human-settlement.emergency.copernicus.eu/data/tilesDLD/tilesDLD_POP_2020_100m_54009.json'
    index=settings.data_dir/'probes'/'ghsl-grid.json'
    if not index.is_file():
        body,_=fetch(url,{'human-settlement.emergency.copernicus.eu'},max_bytes=500000,max_seconds=45);index.parent.mkdir(parents=True,exist_ok=True);index.write_bytes(body)
    if territory:
        from shapely.geometry import shape
        bbox=shape(territory).bounds
    else:bbox=radius_zone(point.lon,point.lat,2500,crs).bounds
    metric=Transformer.from_crs(4326,'ESRI:54009',always_xy=True).transform_bounds(*bbox,densify_pts=21)
    matches=[]
    for cell in json.loads(index.read_bytes())['grid']:
        if not isinstance(cell,dict):continue
        w,n,e,s=[float(str(v).replace(' ','')) for v in cell['BBox']]
        if box(w,s,e,n).covers(box(*metric)):matches.append(cell)
    if len(matches)!=1:raise ValueError('Локация на границе плит GHSL: для автоматического отчёта нужна мозаика нескольких плит')
    tile=matches[0]['tileID']
    if not re.fullmatch(r'R\d+_C\d+',tile):raise ValueError('Неожиданный ID официальной плиты GHSL')
    prefix='GHS_POP_E2020_GLOBE_R2023A_54009_100_V1_0';url='https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/GHS_POP_GLOBE_R2023A/GHS_POP_E2020_GLOBE_R2023A_54009_100/V1-0/tiles/'+prefix+'_'+tile+'.zip'
    rawdir=settings.data_dir/'raw'/'population';rawdir.mkdir(parents=True,exist_ok=True);archive=rawdir/(prefix+'_'+tile+'.zip')
    if __import__('shutil').disk_usage(settings.data_dir).free<800000000:raise ValueError('Недостаточно свободного места для автоматической загрузки GHSL; нужен запас 800 МБ')
    if not archive.is_file():
        body,meta=fetch(url,{'jeodpp.jrc.ec.europa.eu'},max_bytes=180000000,max_seconds=360)
        temp=archive.with_suffix('.pending');temp.write_bytes(body);temp.replace(archive)
    if archive.stat().st_size>180000000:raise ValueError('Плита GHSL превышает бюджет 180 МБ')
    with zipfile.ZipFile(archive) as z:
        files=[v for v in z.infolist() if v.filename.endswith('.tif')]
        if len(files)!=1 or files[0].file_size>500000000:raise ValueError('Некорректный или слишком большой TIFF GHSL')
        tif=rawdir/Path(files[0].filename).name
        if not tif.is_file():
            temp=tif.with_suffix('.pending')
            with z.open(files[0]) as source,temp.open('wb') as target:__import__('shutil').copyfileobj(source,target,length=1024*1024)
            temp.replace(tif)
    area_key=hashlib.sha256(json.dumps(bbox).encode()).hexdigest()[:12]
    output=settings.data_dir/'published'/'population'/('ghsl-auto-'+point.id+'-'+area_key+'.tif');output.parent.mkdir(parents=True,exist_ok=True)
    if output.with_suffix('.manifest.json').is_file():
        from .population import load_dataset
        previous=json.loads(output.with_suffix('.manifest.json').read_text(encoding='utf-8'))
        return load_dataset(previous['id'])[0]
    temp=output.with_suffix('.pending.tif')
    with rasterio.open(tif) as raster:
        from pyproj import CRS
        if CRS.from_user_input(raster.crs)!=CRS.from_user_input('ESRI:54009'):raise ValueError('Неожиданный CRS плиты GHSL')
        if raster.count!=1 or raster.nodata!=-200 or tuple(abs(v) for v in raster.res)!=(100,100):raise ValueError('GHSL: неизвестные единицы или разрешение')
        win=from_bounds(*metric,raster.transform).round_offsets().round_lengths();win=Window(win.col_off-1,win.row_off-1,win.width+3,win.height+3).intersection(Window(0,0,raster.width,raster.height))
        if win.width*win.height>500000:raise ValueError('Слишком большой вырез GHSL')
        values=raster.read(1,window=win);profile=raster.profile.copy();profile.update(width=int(win.width),height=int(win.height),transform=raster.window_transform(win),compress='deflate',tiled=True,blockxsize=256,blockysize=256)
        with rasterio.open(temp,'w',**profile) as target:target.write(values,1)
    temp.replace(output)
    with rasterio.open(output) as raster:
        coverage=Transformer.from_crs(raster.crs,4326,always_xy=True).transform_bounds(*raster.bounds,densify_pts=21)
        checksum=hashlib.sha256(output.read_bytes()).hexdigest()
        manifest={'id':'ghsl-auto-'+point.id+'-'+checksum[:12],'source':'GHS-POP R2023A','year':2020,'units':'people_per_cell','nodata':-200,'raster_file':output.name,'raster_checksum':checksum,'bbox':list(coverage),'coverage':mapping(box(*coverage)),'source_url':url,'observed_at':now().isoformat(),'citation':'European Commission JRC, GHS-POP R2023A; DOI 10.2905/2FF68A52-5B5B-4A22-8F40-C41DA8332CFE','data_epoch_note':'Модель населения 2020 года; дата загрузки не обновляет год модели.'}
    path=output.with_suffix('.manifest.json');pending=path.with_suffix('.pending');pending.write_text(json.dumps(manifest,ensure_ascii=False),encoding='utf-8');pending.replace(path);return manifest
