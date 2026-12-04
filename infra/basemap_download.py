"""Bounded official BBBike Shortbread PMTiles download; no public raster tile scraping."""
import gzip,hashlib,io,json,re,struct,time,zipfile
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urljoin
import httpx
root=Path(__file__).resolve().parents[1];folder=root/'data/raw/basemaps';folder.mkdir(parents=True,exist_ok=True)
published=root/'data/published/basemaps';published.mkdir(parents=True,exist_ok=True)
base='https://download.bbbike.org/osm/bbbike/Moscow/';started=time.monotonic();requests=0;total_bytes=0
client=httpx.Client(timeout=30,follow_redirects=False)
def read(url,limit):
 global requests,total_bytes
 requests+=1
 if requests>3:raise ValueError('Request budget exceeded')
 chunks=[];size=0
 with client.stream('GET',url) as r:
  r.raise_for_status()
  for chunk in r.iter_bytes(65536):
   size+=len(chunk);total_bytes+=len(chunk)
   if size>limit or time.monotonic()-started>180:raise ValueError('Basemap byte/time budget exceeded')
   chunks.append(chunk)
 return b''.join(chunks)
index=read(base,100000).decode();links=re.findall(r'href=["\']([^"\']+)',index)
link=next(u for u in links if u.endswith('.pmtiles-shortbread.zip'));url=urljoin(base,link)
assert url.startswith(base)
checksum_text=read(urljoin(base,'CHECKSUM.txt'),100000).decode()
expected=next(line.split()[0] for line in checksum_text.splitlines() if line.split()[-1].lstrip('*')==url.rsplit('/',1)[1])
archive=read(url,50*1024*1024);assert hashlib.md5(archive).hexdigest()==expected
zip_path=folder/'moscow-shortbread.zip';zip_path.write_bytes(archive)
with zipfile.ZipFile(io.BytesIO(archive)) as z:
 files=[i for i in z.infolist() if i.filename.endswith('.pmtiles')]
 if len(files)!=1 or files[0].file_size>120*1024*1024:raise ValueError('Unexpected PMTiles archive')
 data=z.read(files[0]);inner=files[0].filename
header=data[:127]
assert header[:7]==b'PMTiles' and header[7]==3 and header[99]==1
offset,length=struct.unpack_from('<QQ',header,24)
if length>1024*1024 or offset+length>len(data):raise ValueError('Invalid metadata bounds')
metadata=data[offset:offset+length]
if header[97]==2:
 with gzip.GzipFile(fileobj=io.BytesIO(metadata)) as compressed:metadata=compressed.read(1024*1024+1)
elif header[97]!=1:raise ValueError('Unsupported internal compression')
if len(metadata)>1024*1024:raise ValueError('Large metadata')
metadata=json.loads(metadata)
bounds=[v/1e7 for v in struct.unpack_from('<iiii',header,102)]
import sys
sys.path.insert(0,str(root/'backend'))
from app.geoanalysis import validate_geometry
from shapely.geometry import box,mapping
validate_geometry(mapping(box(*bounds)))
path=published/'moscow-shortbread.pmtiles';path.write_bytes(data)
manifest={'id':'moscow-shortbread-'+hashlib.sha256(data).hexdigest()[:12],'name':'Москва · локальная подложка Shortbread','file':path.name,'source_url':url,'source_index':base,'observed_at':datetime.now(timezone.utc).isoformat(),'source_epoch':None,'source_epoch_note':'No independently verified OSM source epoch in tile metadata; observation time is download time only','archive_md5_verified':expected,'archive_sha256':hashlib.sha256(archive).hexdigest(),'checksum':hashlib.sha256(data).hexdigest(),'bytes':len(data),'archive_bytes':len(archive),'archive_member':inner,'bounds':bounds,'minzoom':header[100],'maxzoom':header[101],'tile_type':'MVT','schema':'Shortbread, actual vector_layers from metadata','vector_layers':metadata.get('vector_layers',[]),'metadata':metadata,'license':'ODbL-1.0 for OpenStreetMap data','attribution':'© OpenStreetMap contributors · BBBike.org','terms_url':'https://www.openstreetmap.org/copyright','requests':requests,'downloaded_bytes':total_bytes,'elapsed_seconds':round(time.monotonic()-started,3),'budget':{'max_requests':3,'max_zip_bytes':50*1024*1024,'max_seconds':180,'max_pmtiles_bytes':120*1024*1024},'usage':'Local visual basemap; Web Mercator display only, not analytics distance/area'}
(published/'moscow-shortbread.manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
(root/'data/checks/basemap-source.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'id':manifest['id'],'bytes':len(data),'bounds':bounds,'zoom':[header[100],header[101]],'layers':[l['id'] for l in manifest['vector_layers']],'requests':requests,'seconds':manifest['elapsed_seconds']}))
