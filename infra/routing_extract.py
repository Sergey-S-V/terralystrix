"""Bounded OSM highway/restriction extract with buffer around the Moscow pilot."""
import hashlib,json,sys,time
from pathlib import Path
from xml.etree import ElementTree
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root/'backend'))
from app.adapters import fetch
import osmium

bbox=[37.56,55.72,37.69,55.82]
w,s,e,n=bbox
query=f'[out:xml][timeout:60][maxsize:50331648];(way["highway"]({s},{w},{n},{e});relation["type"="restriction"]({s},{w},{n},{e}););(._;>>;);out body;'
folder=root/'data/raw/routing';folder.mkdir(parents=True,exist_ok=True)
start=time.monotonic()
try:
 body,manifest=fetch('https://overpass-api.de/api/interpreter',['overpass-api.de'],48*1024*1024,{'data':query},max_seconds=90,pause_seconds=1)
except Exception as error:
 (folder/'failed-probe.json').write_text(json.dumps({'bbox':bbox,'query':query,'error_type':type(error).__name__,'error_kind':getattr(error,'kind',None),'message':str(error),'max_bytes':48*1024*1024,'max_seconds':90},ensure_ascii=False,indent=2),encoding='utf-8')
 raise
if b'<remark>' in body:
 remark=body.split(b'<remark>',1)[1].split(b'</remark>',1)[0].decode('utf-8',errors='replace')
 (folder/'failed-probe.json').write_text(json.dumps({'manifest':manifest,'bbox':bbox,'query':query,'bytes':len(body),'remark':remark,'checksum':hashlib.sha256(body).hexdigest()},indent=2),encoding='utf-8')
 raise ValueError('Overpass returned incomplete graph: '+remark[:300])
# Only the root/header is needed to record data epoch; do not build a whole XML tree.
metadata={}
for event,element in ElementTree.iterparse(__import__('io').BytesIO(body),events=('start',)):
 if element.tag=='meta':metadata=dict(element.attrib);break
 if element.tag=='node':break
xml=folder/'moscow-buffer.osm';temp=xml.with_suffix('.tmp');temp.write_bytes(body);temp.replace(xml)
pbf=folder/'moscow-buffer.osm.pbf';temp=folder/'new-moscow-buffer.osm.pbf'
if temp.exists():temp.unlink() # exact generated file, no recursive removal
writer=osmium.SimpleWriter(str(temp));counts={'nodes':0,'ways':0,'relations':0}
class Convert(osmium.SimpleHandler):
 def node(self,node):writer.add_node(node);counts['nodes']+=1
 def way(self,way):writer.add_way(way);counts['ways']+=1
 def relation(self,relation):writer.add_relation(relation);counts['relations']+=1
try:Convert().apply_file(str(xml))
finally:writer.close()
if not counts['nodes'] or not counts['ways']:raise ValueError('Empty graph input')
temp.replace(pbf)
manifest.update(bbox=bbox,pilot_bbox=[37.60,55.76,37.625,55.78],purpose='buffered road graph; not POI catalogue',query=query,data_epoch=metadata.get('osm_base'),xml_bytes=len(body),pbf_bytes=pbf.stat().st_size,xml_checksum=hashlib.sha256(body).hexdigest(),pbf_checksum=hashlib.sha256(pbf.read_bytes()).hexdigest(),counts=counts,seconds=round(time.monotonic()-start,3),license='ODbL-1.0',attribution='© OpenStreetMap contributors',graph_completeness='Roads intersecting bbox plus complete referenced nodes/ways; routes/isochrones near boundary require larger buffer')
(folder/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
print(json.dumps(manifest,ensure_ascii=True,indent=2))
