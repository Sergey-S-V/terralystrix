"""Prepare a bounded city GHSL count raster from the published wizard's tile schema."""
import argparse,hashlib,io,json,re,sys,time,zipfile
from datetime import datetime,timezone
from pathlib import Path
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root/'backend'))
parser=argparse.ArgumentParser()
parser.add_argument('--slug',default='moscow')
parser.add_argument('--name',default='Москвы')
parser.add_argument('--bbox',nargs=4,type=float,default=[37.32,55.57,37.88,55.92])
args=parser.parse_args()
if not re.fullmatch(r'[a-z][a-z0-9-]{0,63}',args.slug):raise ValueError('Invalid city slug')
bbox=args.bbox
if not (20<=bbox[0]<bbox[2]<=180 and 41<=bbox[1]<bbox[3]<=82):raise ValueError('Invalid Russian pilot bounds')
from http_range import NetworkBudget,DOMAINS
from pyproj import Transformer
from shapely.geometry import box,mapping
import rasterio
from rasterio.windows import from_bounds,Window
DOMAINS.append('jeodpp.jrc.ec.europa.eu')
DOMAINS.append('human-settlement.emergency.copernicus.eu')
metadata_budget=NetworkBudget(max_bytes=1_000_000,max_requests=3,max_seconds=60,pause_seconds=1)
for name,uri in [('ghsl-dataset.json','https://human-settlement.emergency.copernicus.eu/data/ghs_pop2023.json?t=1683297040'),('ghsl-grid.json','https://human-settlement.emergency.copernicus.eu/data/tilesDLD/tilesDLD_POP_2020_100m_54009.json')]:
    destination=root/'data/probes'/name
    if not destination.exists():
        body,_,_=metadata_budget.get(uri,500_000);json.loads(body)
        destination.parent.mkdir(parents=True,exist_ok=True);destination.write_bytes(body)
source=root/'data/raw/population';target=root/'data/published/population';source.mkdir(parents=True,exist_ok=True);target.mkdir(parents=True,exist_ok=True)
output=target/f'ghsl-2020-{args.slug}.tif';manifest_path=target/f'ghsl-2020-{args.slug}.manifest.json'
if manifest_path.exists():
 manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
 if hashlib.sha256(output.read_bytes()).hexdigest()!=manifest['raster_checksum']:raise ValueError('Saved raster checksum differs')
 print(json.dumps({'reuse':True,'id':manifest['id']}));sys.exit(0)
metadata=json.loads((root/'data/probes/ghsl-dataset.json').read_text(encoding='utf-8'))
grid=json.loads((root/'data/probes/ghsl-grid.json').read_text(encoding='utf-8'))
transformer=Transformer.from_crs(4326,'ESRI:54009',always_xy=True)
metric_bbox=transformer.transform_bounds(*bbox,densify_pts=21)
def number(value):return float(str(value).replace(' ',''))
matches=[]
for cell in grid['grid']:
 if not isinstance(cell,dict):continue
 west,north,east,south=map(number,cell['BBox'])
 if box(west,south,east,north).covers(box(*metric_bbox)):matches.append(cell)
if len(matches)!=1:raise ValueError('City cut is not covered by exactly one published tile')
tile=matches[0]['tileID'];prefix='GHS_POP_E2020_GLOBE_R2023A_54009_100_V1_0'
# Naming/URI assembly comes from the saved official dldReady.js, not an enumerated URL guess.
url='https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/GHS_POP_GLOBE_R2023A/GHS_POP_E2020_GLOBE_R2023A_54009_100/V1-0/tiles/'+prefix+'_'+tile+'.zip'
archive_path=source/(prefix+'_'+tile+'.zip')
budget=NetworkBudget(max_bytes=180_000_000,max_requests=3,max_seconds=360,pause_seconds=1)
if archive_path.exists():body=archive_path.read_bytes()
else:
 print('Download one published GHSL tile '+tile+', limit180MB/360s',flush=True)
 body,_,_=budget.get(url,180_000_000);archive_path.write_bytes(body)
with zipfile.ZipFile(io.BytesIO(body)) as archive:
 files=[x for x in archive.infolist() if x.filename.endswith('.tif')]
 if len(files)!=1 or files[0].file_size>500_000_000:raise ValueError('Unexpected/unbounded GHSL TIFF')
 info=files[0];raw=source/Path(info.filename).name
 if not raw.exists():
  # Do not extract paths supplied by ZIP; stream a single known TIFF basename.
  with archive.open(info) as stream,raw.open('wb') as dest:
   while chunk:=stream.read(1024*1024):dest.write(chunk)
 with rasterio.open(raw) as raster:
  if raster.count!=1 or raster.nodata!=-200 or tuple(abs(x) for x in raster.res)!=(100,100):raise ValueError('Unexpected GHSL units/resolution/NoData')
  requested=from_bounds(*metric_bbox,raster.transform).round_offsets().round_lengths()
  # Keep an extra pixel around the requested bounds, then crop to actual file bounds.
  window=Window(requested.col_off-1,requested.row_off-1,requested.width+3,requested.height+3).intersection(Window(0,0,raster.width,raster.height))
  if window.width*window.height>500_000:raise ValueError('City extract exceeds500k pixels')
  values=raster.read(1,window=window);profile=raster.profile.copy();profile.update(width=int(window.width),height=int(window.height),transform=raster.window_transform(window),compress='deflate',tiled=True,blockxsize=256,blockysize=256)
  with rasterio.open(output,'w',**profile) as out:out.write(values,1)
with rasterio.open(output) as raster:
 coverage_bounds=Transformer.from_crs(raster.crs,4326,always_xy=True).transform_bounds(*raster.bounds,densify_pts=21)
 content={'id':'ghsl-2020-'+args.slug+'-'+hashlib.sha256(output.read_bytes()).hexdigest()[:12],'source':'GHS-POP R2023A','name':f'Население {args.name} · GHSL 2020, 100 м','source_url':url,'metadata_url':'https://human-settlement.emergency.copernicus.eu/data/ghs_pop2023.json?t=1683297040','wizard_url':'https://human-settlement.emergency.copernicus.eu/download.php?ds=pop','grid_url':'https://human-settlement.emergency.copernicus.eu/data/tilesDLD/tilesDLD_POP_2020_100m_54009.json','tile_id':tile,'year':2020,'release':'R2023A','units':'people_per_cell','nodata':raster.nodata,'resolution_m':list(raster.res),'crs':raster.crs.to_string(),'raster_file':output.name,'raster_checksum':hashlib.sha256(output.read_bytes()).hexdigest(),'raster_bytes':output.stat().st_size,'shape':[raster.height,raster.width],'bbox':list(coverage_bounds),'coverage':mapping(box(*coverage_bounds)),'requested_bbox':bbox,'license':'European Commission reuse notice; source acknowledgement required','license_url':'https://data.jrc.ec.europa.eu/dataset/2ff68a52-5b5b-4a22-8f40-c41da8332cfe','citation':'Schiavina M., Freire S., Carioli A., MacManus K.; GHS-POP R2023A; European Commission JRC; DOI10.2905/2FF68A52-5B5B-4A22-8F40-C41DA8332CFE','source_zip_sha256':hashlib.sha256(body).hexdigest(),'source_zip_bytes':len(body),'observed_at':datetime.now(timezone.utc).isoformat(),'data_epoch_note':'Modelled residential population2020; acquisition date is not census year.2025/2030 in this release are projections.','method_note':'People per cell; fractional pixel overlap assumes uniform distribution within each100m cell. Zero is different from NoData-200.','network':{'requests':budget.requests,'bytes':budget.bytes,'seconds':round(time.monotonic()-budget.start,3),'limits':{'max_bytes':180_000_000,'max_requests':3,'max_seconds':360}},'source_metadata_sha256':hashlib.sha256((root/'data/probes/ghsl-dataset.json').read_bytes()).hexdigest()}
 manifest_path.write_text(json.dumps(content,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:content[k] for k in ('id','tile_id','year','units','nodata','shape','raster_bytes','source_zip_bytes','network')},ensure_ascii=True))
