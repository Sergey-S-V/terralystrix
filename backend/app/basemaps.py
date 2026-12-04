"""Registered local PMTiles only; source bounds and visual coverage are explicit."""
import hashlib,json,re
from functools import lru_cache
from pathlib import Path
from shapely.geometry import box,shape
from .config import settings
from .geoanalysis import projected

@lru_cache(maxsize=30)
def verified(path,mtime,size,checksum):
    if size>512*1024*1024:raise ValueError('Подготовленная подложка превышает512MB; уменьшите вырез')
    with Path(path).open('rb') as source:actual=hashlib.file_digest(source,'sha256').hexdigest()
    if actual!=checksum:raise ValueError('Checksum локальной подложки не совпал')
    with Path(path).open('rb') as f:header=f.read(127)
    if header[:7]!=b'PMTiles' or header[7]!=3 or header[99]!=1:raise ValueError('Нужен PMTilesv3 с векторными MVT')
    return True

def registered():
    result=[];folder=settings.data_dir/'published/basemaps'
    for file in sorted(folder.glob('*.manifest.json')):
        row=json.loads(file.read_text(encoding='utf-8'))
        if not re.fullmatch(r'[a-z0-9-]{1,160}',row['id']):raise ValueError('Неверный ID подложки')
        path=(folder/row['file']).resolve()
        if path.parent!=folder.resolve() or path.suffix!='.pmtiles':raise ValueError('Неверный путь подложки')
        stat=path.stat();verified(str(path),stat.st_mtime_ns,stat.st_size,row['checksum'])
        result.append((row,path))
    return result

def available(project=None):
    rows=[]
    for row,path in registered():
        output={k:row[k] for k in ('id','name','bounds','minzoom','maxzoom','checksum','bytes','license','attribution','source_url','observed_at','source_epoch','source_epoch_note')}
        if project:
            if not shape(project.territory_geojson).intersects(box(*row['bounds'])):continue
            area=projected(shape(project.territory_geojson),project.analysis_crs)
            coverage=area.intersection(projected(box(*row['bounds']),project.analysis_crs)).area/area.area
            if coverage<=0:continue
            output['project_bounds_coverage_fraction']=min(1,coverage)
        output['tiles_url']='/api/basemaps/'+row['id']+'/tiles.pmtiles'
        rows.append(output)
    return rows
