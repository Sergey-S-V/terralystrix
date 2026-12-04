"""Probe a prepared graph internally before switching its relative directory in .env."""
import argparse,hashlib,json,subprocess,time
from pathlib import Path
root=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser();parser.add_argument('directory');parser.add_argument('--probe-only',action='store_true');args=parser.parse_args()
folder=(root/'data'/args.directory).resolve()
if not folder.is_relative_to(root/'data/published/routing_versions'):raise ValueError('Version must be inside published/routing_versions')
manifest=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
for item in manifest['tiles']:
 path=(folder/item['path']).resolve()
 if not path.is_relative_to(folder) or hashlib.sha256(path.read_bytes()).hexdigest()!=item['checksum']:raise ValueError('Graph tile checksum mismatch')
name='bestplaces-graph-probe'
command=['docker','run','-d','--rm','--name',name,'--network','bestplaces_default','--cpus=2','--memory=2g','--mount','type=bind,source='+str(folder)+',target=/graph,readonly',manifest['image'],'valhalla_service','/graph/valhalla.json','1']
subprocess.run(command,cwd=root,check=True,capture_output=True)
script="""import json,time,httpx
from shapely.geometry import shape,box,Point
from app.geoanalysis import projected
base='http://bestplaces-graph-probe:8002'
client=httpx.Client(timeout=20,trust_env=False)
for i in range(30):
 try:
  r=client.get(base+'/status');r.raise_for_status();status=r.json();break
 except httpx.HTTPError:time.sleep(1)
else:raise ValueError('Probe graph unavailable')
result={'status':status,'contours':[]}
for minutes in (5,10,15):
 r=client.post(base+'/isochrone',json={'locations':[{'lon':37.607,'lat':55.767,'radius':50,'search_cutoff':100}],'costing':'auto','costing_options':{'auto':{'speed_types':['freeflow','constrained']}},'contours':[{'time':minutes}],'polygons':True,'denoise':0,'generalize':0});r.raise_for_status();data=r.json();polygon=shape(data['features'][0]['geometry'])
 result['contours'].append({'minutes':minutes,'valid':polygon.is_valid,'area_m2':projected(polygon,32637).area,'geometry':data['features'][0]['geometry']})
print(json.dumps(result))
"""
try:
 response=subprocess.run(['docker','compose','exec','-T','api','python','-'],input=script.encode(),capture_output=True,check=True,cwd=root,timeout=120)
 result=json.loads(response.stdout)
 if result['status']['version']!=manifest['engine_version'] or result['status']['tileset_last_modified']!=manifest['tileset_last_modified']:raise ValueError('Loaded graph differs from manifest')
 from shapely.geometry import shape
 from pyproj import Transformer
 from shapely.ops import transform
 transform_metric=Transformer.from_crs(4326,32637,always_xy=True).transform
 coverage=transform(transform_metric,shape(manifest['coverage'])).buffer(-200)
 for contour in result['contours']:
  contour['graph_boundary_partial']=not coverage.covers(transform(transform_metric,shape(contour['geometry'])))
  if not contour['valid']:raise ValueError('Invalid probe contour')
 if result['contours'][0]['graph_boundary_partial']:raise ValueError('Even5min auto contour still partial; active graph unchanged')
 result.update({'graph_id':manifest['id'],'directory':args.directory,'active_changed':not args.probe_only})
 if not args.probe_only:
  env=root/'.env';text=env.read_text(encoding='utf-8');lines=[line for line in text.splitlines() if not line.startswith('ROUTING_GRAPH_DIR=')];env.write_text('\n'.join(lines+['ROUTING_GRAPH_DIR='+args.directory])+'\n',encoding='utf-8')
 (root/'data/checks/city-graph-probe.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
 print(json.dumps({'graph_id':manifest['id'],'directory':args.directory,'partial_by_minutes':{c['minutes']:c['graph_boundary_partial'] for c in result['contours']},'active_env_updated':not args.probe_only,'note':'Recreate api/worker/routing with Compose to load selected version; previous graph retained'}))
finally:
 subprocess.run(['docker','stop',name],capture_output=True,cwd=root)
