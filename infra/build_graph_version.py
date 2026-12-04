"""Build a separate graph version; never replace or stop the active routing graph."""
import argparse,hashlib,json,re,shutil,subprocess,time
from pathlib import Path
root=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser();parser.add_argument('--manifest',required=True);parser.add_argument('--max-seconds',type=int,default=900)
args=parser.parse_args();source_path=Path(args.manifest).resolve()
if not source_path.is_relative_to(root/'data/raw'):raise ValueError('Source manifest must be in data/raw')
source=json.loads(source_path.read_text(encoding='utf-8'));pbf=source_path.parent/source['pbf_file']
if not pbf.resolve().is_relative_to(source_path.parent):raise ValueError('Unsafe PBF path')
if hashlib.sha256(pbf.read_bytes()).hexdigest()!=source['pbf_checksum']:raise ValueError('PBF checksum mismatch')
prefix=source.get('graph_key_prefix','moscow-bbbike')
if not re.fullmatch(r'[a-z][a-z0-9-]{1,60}',prefix):raise ValueError('Unsafe graph key prefix')
key=prefix+'-'+source['pbf_checksum'][:12]
stage=(root/'data/staging'/('routing-'+key)).resolve();target=(root/'data/published/routing_versions'/key).resolve()
for path in (stage,target):
 if not path.is_relative_to(root/'data'):raise ValueError('Unsafe graph directory')
if (target/'manifest.json').exists():print('Saved graph version:',target);raise SystemExit(0)
if stage.exists():raise ValueError('Previous partial build retained; inspect before a new build')
if shutil.disk_usage(root/'data').free<3*1024**3:raise ValueError('Need3GiB disk margin; active graph unchanged')
stage.mkdir(parents=True)
image='ghcr.io/valhalla/valhalla:3.9.1@sha256:4fd114eb1d26b8fc2f43bcb3df234c1b63a0bf13c277405e5943d5361dc575de'
config=subprocess.run(['docker','run','--rm',image,'valhalla_build_config','--mjolnir-tile-dir','/graph/tiles','--mjolnir-tile-extract','/graph/tiles.tar','--mjolnir-concurrency','2','--mjolnir-timezone','/graph/timezones.sqlite','--mjolnir-admin','/graph/admins.sqlite'],capture_output=True,check=True,timeout=60).stdout
json.loads(config);(stage/'valhalla.json').write_bytes(config)
command=['docker','run','--rm','--name','bestplaces-graph-version-build','--cpus=2','--memory=3g','--mount','type=bind,source='+str(stage)+',target=/graph','--mount','type=bind,source='+str(source_path.parent)+',target=/input,readonly',image,'valhalla_build_tiles','-c','/graph/valhalla.json','-j','2','/input/'+pbf.name]
started=time.monotonic();print('Building separate city graph,2CPU/3GiB/'+str(args.max_seconds)+'s; active graph unchanged',flush=True)
with (stage/'build.log').open('wb') as log:
 try:subprocess.run(command,cwd=root,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=args.max_seconds)
 except subprocess.TimeoutExpired:
  subprocess.run(['docker','stop','bestplaces-graph-version-build'],capture_output=True)
  raise ValueError('Build deadline; stage retained, active graph unchanged')
files=[]
for f in sorted((stage/'tiles').rglob('*.gph')):
 files.append({'path':f.relative_to(stage).as_posix(),'bytes':f.stat().st_size,'checksum':hashlib.sha256(f.read_bytes()).hexdigest()})
if not files:raise ValueError('No graph tiles; stage retained')
fingerprint=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
manifest={'id':key+'-'+fingerprint[:12],'engine':'Valhalla','engine_version':'3.9.1','image':image,'source':source,'bbox':source['bbox'],'coverage':source['coverage'],'metric_crs':source.get('metric_crs',32637),'graph_checksum':fingerprint,'tiles':files,'tileset_last_modified':int(max((stage/f['path']).stat().st_mtime for f in files)),'storage_bytes':sum(f['bytes'] for f in files),'build_seconds':round(time.monotonic()-started,2),'build_limits':{'cpus':2,'memory_gib':3,'max_seconds':args.max_seconds},'coverage_note':source.get('coverage_note','BBBike published city polygon; contours touching its boundary are partial.')+' Static modes, no current/predicted traffic; no transit/admin/timezone databases added.'}
(stage/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
target.parent.mkdir(parents=True,exist_ok=True)
# Both absolute targets are verified inside the workspace above, and target is new.
if target.exists():raise ValueError('Version already exists; stage retained')
shutil.move(str(stage),str(target))
print(json.dumps({'id':manifest['id'],'directory':target.relative_to(root/'data').as_posix(),'bytes':manifest['storage_bytes'],'seconds':manifest['build_seconds'],'active_changed':False}))
