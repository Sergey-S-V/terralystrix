"""Bounded Russian road buffer for a second city; immutable saved input."""
import argparse,hashlib,io,json,sys,time
from pathlib import Path
from xml.etree import ElementTree
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root/'backend'))
from app.adapters import fetch
from app.geoanalysis import validate_geometry,validate_crs,projected
from shapely.geometry import box,mapping
import osmium
parser=argparse.ArgumentParser();parser.add_argument('--name',required=True);parser.add_argument('--bbox',required=True);parser.add_argument('--crs',type=int,required=True)
args=parser.parse_args()
import re
if not re.fullmatch(r'[a-z][a-z0-9-]{1,50}',args.name):raise ValueError('Safe lowercase city slug required')
bbox=[float(x) for x in args.bbox.split(',')]
if len(bbox)!=4 or not bbox[0]<bbox[2] or not bbox[1]<bbox[3]:raise ValueError('west,south,east,north bounds required')
geometry=validate_geometry(mapping(box(*bbox)));validate_crs(args.crs,geometry)
if projected(geometry,args.crs).area>100_000_000:raise ValueError('Road probe maximum100km²; use prepared regional PBF for more')
folder=root/'data/raw/routing'/args.name;folder.mkdir(parents=True,exist_ok=True)
if (folder/'manifest.json').exists():
 old=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
 if old['bbox']!=bbox or old['metric_crs']!=args.crs:raise ValueError('Different input already retained in folder')
 if hashlib.sha256((folder/old['pbf_file']).read_bytes()).hexdigest()!=old['pbf_checksum']:raise ValueError('Saved PBF changed')
 print(json.dumps({'reuse':True,'manifest':str(folder/'manifest.json')}));sys.exit(0)
w,s,e,n=bbox;query=f'[out:xml][timeout:60][maxsize:50331648];(way["highway"]({s},{w},{n},{e});relation["type"="restriction"]({s},{w},{n},{e}););(._;>>;);out body;'
requests=0
def charge():
 global requests
 requests+=1
 if requests>3:raise ValueError('Road request budget3 exhausted')
start=time.monotonic()
body,manifest=fetch('https://overpass-api.de/api/interpreter',['overpass-api.de'],48*1024*1024,{'data':query},max_seconds=90,pause_seconds=1,on_request=charge)
if b'<remark>' in body:raise ValueError('Incomplete Overpass response; graph not built')
metadata={}
for event,element in ElementTree.iterparse(io.BytesIO(body),events=('start',)):
 if element.tag=='meta':metadata=dict(element.attrib);break
 if element.tag=='node':break
xml=folder/'roads.osm';xml.write_bytes(body);pbf=folder/'roads.osm.pbf'
if pbf.exists():raise ValueError('Previous partial PBF retained')
writer=osmium.SimpleWriter(str(pbf));counts={'nodes':0,'ways':0,'relations':0}
class Convert(osmium.SimpleHandler):
 def node(self,obj):writer.add_node(obj);counts['nodes']+=1
 def way(self,obj):writer.add_way(obj);counts['ways']+=1
 def relation(self,obj):writer.add_relation(obj);counts['relations']+=1
try:Convert().apply_file(str(xml))
finally:writer.close()
if not counts['nodes'] or not counts['ways']:raise ValueError('Road graph input empty')
manifest.update(city_slug=args.name,graph_key_prefix=args.name+'-roads',metric_crs=args.crs,source='OSM bounded road/restriction buffer through Overpass',bbox=bbox,coverage=mapping(geometry),pbf_file=pbf.name,pbf_checksum=hashlib.sha256(pbf.read_bytes()).hexdigest(),data_epoch=metadata.get('osm_base'),xml_checksum=hashlib.sha256(body).hexdigest(),xml_bytes=len(body),pbf_bytes=pbf.stat().st_size,counts=counts,license='ODbL-1.0',attribution='© OpenStreetMap contributors',query=query,requests=requests,elapsed_seconds=time.monotonic()-start,limits={'max_requests':3,'max_bytes':48*1024*1024,'max_seconds':90,'max_area_km2':100},coverage_note='Buffered pilot district, not full city; connected referenced roads/nodes retained; boundary proximity marks partial zones')
(folder/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'manifest':str(folder/'manifest.json'),'pbf_bytes':pbf.stat().st_size,'counts':counts,'requests':requests,'seconds':round(time.monotonic()-start,2)}))
