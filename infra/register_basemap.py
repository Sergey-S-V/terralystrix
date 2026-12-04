"""Register a prepared Russian Shortbread PMTiles without downloading raster tiles."""
import argparse,gzip,hashlib,io,json,shutil,struct,sys
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlparse
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root/'backend'))
from app.geoanalysis import validate_geometry
from shapely.geometry import box,mapping
parser=argparse.ArgumentParser()
parser.add_argument('file',type=Path);parser.add_argument('--name',required=True);parser.add_argument('--source-url',required=True);parser.add_argument('--license',required=True);parser.add_argument('--attribution',required=True);parser.add_argument('--source-epoch');parser.add_argument('--data-dir',type=Path,default=root/'data')
args=parser.parse_args();source=args.file.resolve();size=source.stat().st_size
if size>512*1024*1024:raise ValueError('Maximum512MB; prepare a smaller city extract')
url=urlparse(args.source_url)
if url.scheme!='https' or not url.hostname or url.username or url.password:raise ValueError('Public HTTPS source URL required without credentials')
with source.open('rb') as f:
 header=f.read(127)
 if header[:7]!=b'PMTiles' or header[7]!=3 or header[99]!=1:raise ValueError('PMTilesv3 vector MVT required')
 offset,length=struct.unpack_from('<QQ',header,24)
 if length>1024*1024 or offset+length>size:raise ValueError('Invalid metadata bounds')
 f.seek(offset);metadata=f.read(length)
 if header[97]==2:
  with gzip.GzipFile(fileobj=io.BytesIO(metadata)) as compressed:metadata=compressed.read(1024*1024+1)
 elif header[97]!=1:raise ValueError('Only uncompressed/gzip metadata supported')
 if len(metadata)>1024*1024:raise ValueError('Metadata exceeds1MB')
 metadata=json.loads(metadata)
 layers={l['id'] for l in metadata.get('vector_layers',[])}
 if not {'streets','buildings','water_polygons','land'}<=layers:raise ValueError('Prepared Shortbread schema required; different schemas need their own style')
 bounds=[v/1e7 for v in struct.unpack_from('<iiii',header,102)];validate_geometry(mapping(box(*bounds)))
 f.seek(0);checksum=hashlib.file_digest(f,'sha256').hexdigest()
folder=args.data_dir.resolve()/'published/basemaps';folder.mkdir(parents=True,exist_ok=True)
for manifest in folder.glob('*.manifest.json'):
 old=json.loads(manifest.read_text(encoding='utf-8'))
 if old.get('checksum')==checksum:
  print(json.dumps({'reused':True,'id':old['id'],'note':'Identical prepared bytes already registered; existing passport retained'}));sys.exit(0)
identity='basemap-'+checksum[:16];target=folder/(identity+'.pmtiles');temporary=target.with_suffix('.tmp')
if target.exists() or temporary.exists():raise ValueError('Target already exists; existing files preserved')
shutil.copyfile(source,temporary);temporary.replace(target)
manifest={'id':identity,'name':args.name[:200],'file':target.name,'source_url':args.source_url,'observed_at':datetime.now(timezone.utc).isoformat(),'source_epoch':args.source_epoch,'source_epoch_note':'Explicit supplied source epoch' if args.source_epoch else 'Source epoch not provided; observation time is registration time only','checksum':checksum,'bytes':size,'bounds':bounds,'minzoom':header[100],'maxzoom':header[101],'tile_type':'MVT','schema':'Prepared Shortbread vector layer names validated','license':args.license[:500],'attribution':args.attribution[:1000],'vector_layers':metadata['vector_layers'],'usage':'Local visual basemap; never used for metric analytics'}
(folder/(identity+'.manifest.json')).write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'registered':True,'id':identity,'bytes':size,'bounds':bounds}))
