"""Prepare a bounded real pilot extract from observed official catalogue links."""
import argparse,hashlib,json,sys,time,zipfile
from pathlib import Path
from urllib.parse import urljoin
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root/'backend'))
from http_range import NetworkBudget,RangeReader
from bs4 import BeautifulSoup
from shapely.geometry import box
from shapely import wkb
from app.geoanalysis import validate_geometry
import pyarrow.parquet as pq

FEEDS=['familia_ru','winelab_ru','vernyi_ru','teremok_ru','kroshka_kartoshka_ru','rostics_ru','megafon_ru']
def extract(source,bbox,budget):
 features=[];details=[];metadata=[]
 def get_json(url):
  body,_,url=budget.get(url,2_000_000);metadata.append({'url':url,'checksum':hashlib.sha256(body).hexdigest()});return json.loads(body)
 if source=='overture':
  catalogue=get_json('https://stac.overturemaps.org/catalog.json')
  release_link=next(x['href'] for x in catalogue['links'] if x.get('latest'))
  release=get_json(release_link)
  theme=get_json(next(x['href'] for x in release['links'] if x.get('title')=='places'))
  collection_url=next(x['href'] for x in theme['links'] if x['rel']=='child')
  collection=get_json(collection_url)
  for link in collection['links']:
   if link['rel']!='item':continue
   item=get_json(link['href']);b=item['bbox']
   if b[2]<bbox[0] or b[0]>bbox[2] or b[3]<bbox[1] or b[1]>bbox[3]:continue
   remote=RangeReader(item['assets']['aws']['href'],budget);parquet=pq.ParquetFile(remote)
   paths={parquet.metadata.row_group(0).column(i).path_in_schema:i for i in range(parquet.metadata.num_columns)};groups=[]
   for i in range(parquet.metadata.num_row_groups):
    row=parquet.metadata.row_group(i);stats={k:row.column(paths['bbox.'+k]).statistics for k in ('xmin','xmax','ymin','ymax')}
    if any(s is None or not s.has_min_max for s in stats.values()):raise ValueError('Нет bbox статистики; глобальное чтение запрещено')
    if stats['xmin'].min<=bbox[2] and stats['xmax'].max>=bbox[0] and stats['ymin'].min<=bbox[3] and stats['ymax'].max>=bbox[1]:groups.append(i)
   if len(groups)>4:raise ValueError('Вырез затрагивает >4 row groups; уменьшите область')
   for group in groups:
    table=parquet.read_row_group(group,columns=['id','geometry','bbox','names','taxonomy','basic_category','addresses','sources','phones','websites','confidence','operating_status'],use_threads=False)
    for row in table.to_pylist():
     b=row['bbox']
     if b['xmin']>bbox[2] or b['xmax']<bbox[0] or b['ymin']>bbox[3] or b['ymax']<bbox[1]:continue
     point=wkb.loads(row.pop('geometry'));row.pop('bbox')
     if not bbox[0]<=point.x<=bbox[2] or not bbox[1]<=point.y<=bbox[3]:continue
     features.append({'type':'Feature','geometry':{'type':'Point','coordinates':[point.x,point.y]},'properties':row})
     if len(features)>10000:raise ValueError('Лимит 10000 точек; уменьшите область')
   details.append({'item':item['id'],'asset':remote.url,'row_groups':groups})
  manifest={'release':catalogue['latest'],'catalogue_url':collection_url,'assets':details}
 else:
  body,_,home=budget.get('https://www.alltheplaces.xyz/',2_000_000)
  soup=BeautifulSoup(body,'html.parser');iframe=soup.select_one('.download-section iframe[src]')
  if not iframe:raise ValueError('Изменена структура ссылки на опубликованные результаты ATP')
  embed=urljoin(home,iframe['src']);body,_,embed=budget.get(embed,100_000)
  soup=BeautifulSoup(body,'html.parser');link=next((a for a in soup.select('a[href]') if a['href'].endswith('.zip')),None)
  if not link:raise ValueError('Нет опубликованной ZIP ссылки')
  remote=RangeReader(urljoin(embed,link['href']),budget)
  with zipfile.ZipFile(remote) as archive:
   for feed in FEEDS:
    info=archive.getinfo('output/'+feed+'.geojson')
    if info.file_size>8_000_000:raise ValueError('Файл сети превышает предел распаковки')
    if info.file_size==0:
     details.append({'feed':feed,'status':'empty_feed; not evidence of absence'});continue
    body=archive.read(info);data=json.loads(body);points=data.get('features')
    if not isinstance(points,list):raise ValueError('Изменена схема ATP')
    inside=[];missing_geometry=0
    for f in points:
     geometry=f.get('geometry')
     if geometry is None:missing_geometry+=1;continue
     if geometry.get('type')!='Point':raise ValueError('Неподдерживаемая ATP геометрия')
     lon,lat=geometry['coordinates'][:2]
     if bbox[0]<=lon<=bbox[2] and bbox[1]<=lat<=bbox[3]:
      f['properties']['atp_feed']=feed;inside.append(f)
    features.extend(inside)
    details.append({'feed':feed,'global_records':len(points),'pilot_records':len(inside),'missing_geometry':missing_geometry,'checksum':hashlib.sha256(body).hexdigest()})
    if len(features)>10000:raise ValueError('Лимит 10000 точек')
  manifest={'run':remote.url.split('/runs/')[1].split('/')[0],'archive_url':remote.url,'feeds':details,'selected_feed_coverage_only':True}
 body=json.dumps({'type':'FeatureCollection','features':features},ensure_ascii=False).encode()
 if len(body)>16_000_000:raise ValueError('Вырез превышает 16 MB')
 manifest.update(source_id=source,bbox=bbox,observed_at=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),records=len(features),checksum=hashlib.sha256(body).hexdigest(),metadata=metadata,requests=budget.requests,bytes=budget.bytes,seconds=round(time.monotonic()-budget.start,3),world_completeness='unknown')
 raw=root/'data/raw';raw.mkdir(parents=True,exist_ok=True)
 # Replace only after the entire bounded extract succeeds; previous working fixture stays available on error.
 for name,value in [(f'{source}-pilot.geojson',body),(f'{source}-pilot.manifest.json',json.dumps(manifest,indent=2).encode())]:
  temp=raw/(name+'.tmp');temp.write_bytes(value);temp.replace(raw/name)
 return manifest

if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('source',choices=['overture','alltheplaces']);parser.add_argument('--bbox',default='37.60,55.76,37.625,55.78');args=parser.parse_args()
 bbox=list(map(float,args.bbox.split(',')))
 if len(bbox)!=4 or bbox[0]>=bbox[2] or bbox[1]>=bbox[3]:raise ValueError('Некорректный bbox')
 validate_geometry(__import__('shapely.geometry',fromlist=['mapping']).mapping(box(*bbox)))
 from pyproj import Geod
 if abs(Geod(ellps='WGS84').geometry_area_perimeter(box(*bbox))[0])>100_000_000:raise ValueError('Вырез больше 100 км²')
 print(json.dumps(extract(args.source,bbox,NetworkBudget()),ensure_ascii=True,indent=2))
