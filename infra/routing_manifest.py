"""Record an immutable fingerprint only after graph build succeeds."""
import hashlib,json,re
from pathlib import Path
root=Path(__file__).resolve().parents[1];folder=root/'data/published/routing'
source=json.loads((root/'data/raw/routing/manifest.json').read_text(encoding='utf-8'))
files=[]
for f in sorted((folder/'tiles').rglob('*.gph')):
 digest=hashlib.sha256()
 with f.open('rb') as stream:
  while chunk:=stream.read(1024*1024):digest.update(chunk)
 files.append({'path':str(f.relative_to(folder)).replace('\\','/'),'bytes':f.stat().st_size,'checksum':digest.hexdigest()})
if not files:raise ValueError('Нет собранных graph tiles')
fingerprint=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
seconds=int(re.findall(r'util.cc::build_tile_set took (\d+)s',(root/'data/valhalla-build.log').read_text(encoding='utf-8'))[-1])
manifest={'id':'moscow-'+source['data_epoch'].replace(':','').replace('-','')+'-'+fingerprint[:12],'engine':'Valhalla','engine_version':'3.9.1','image':'ghcr.io/valhalla/valhalla:3.9.1@sha256:4fd114eb1d26b8fc2f43bcb3df234c1b63a0bf13c277405e5943d5361dc575de','source':source,'bbox':source['bbox'],'graph_checksum':fingerprint,'tiles':files,'tileset_last_modified':int(max((folder/f['path']).stat().st_mtime for f in files)),'storage_bytes':sum(f['bytes'] for f in files),'build_seconds':seconds,'build_limits':{'cpus':2,'memory_gib':3},'coverage_note':'Small buffered Moscow graph; contours touching bbox are partial. Static modes only; no traffic/transit/admin/timezone database added.'}
(folder/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in manifest.items() if k not in ('source','tiles')},ensure_ascii=True,indent=2))
