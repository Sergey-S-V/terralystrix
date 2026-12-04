"""Local bounded extracts retain provider IDs and licenses; matching never auto-merges."""
import hashlib,json
from shapely.geometry import box
from .adapters import AdapterError
from .config import settings

PASSPORTS={
 'overture':{'name':'Overture Places','terms_url':'https://docs.overturemaps.org/attribution/','license':'Per provider: CDLA-Permissive-2.0 / Apache-2.0 / CC0-1.0','attribution':'Overture Maps Foundation and per-record providers','method':'STAC → HTTP Range GeoParquet row-group bbox → local GeoJSON','storage':'local extracts; retain source licenses and attribution','cost':'free','categories':['retail','food','services','education','health','office','transport']},
 'alltheplaces':{'name':'AllThePlaces · выбранные сети','terms_url':'https://alltheplaces.xyz/','license':'CC0-1.0 (data), MIT (spider code)','attribution':'AllThePlaces and named first-party spiders','method':'Published weekly ZIP → bounded HTTP Range selected feeds → local GeoJSON','storage':'local extracts; selected feeds only','cost':'free','categories':['retail','food']},
}

def saved_extract(source,territory,budget,config):
 if config['mode']=='live':
  from .catalogue_range import NetworkBudget
  from .catalogue_discovery import extract
  from .automatic_sources import fresh
  from .evidence_storage import write_json
  scope=hashlib.sha256(json.dumps(list(territory.bounds)).encode()).hexdigest()[:16]
  raw=settings.data_dir/'raw'/'catalogue-extracts'/f'{source}-{scope}.geojson'
  meta=raw.with_suffix('.manifest.json')
  try:manifest=json.loads(meta.read_text(encoding='utf-8'))
  except (OSError,ValueError):manifest={}
  if manifest.get('raw_file'):
   name=manifest['raw_file']
   if not isinstance(name,str) or __import__('pathlib').Path(name).name!=name:raise AdapterError('invalid_input','Повреждён индекс выреза')
   raw=raw.parent/name
  if not (raw.is_file() and fresh(manifest,7) and hashlib.sha256(raw.read_bytes()).hexdigest()==manifest.get('checksum')):
   network=NetworkBudget(max_bytes=budget['max_bytes'],max_requests=budget['max_requests'],max_seconds=budget['max_seconds'],pause_seconds=budget['pause_seconds'])
   try:body,manifest=extract(source,list(territory.bounds),network)
   finally:network.client.close()
   # Immutable content path prevents a reader seeing mismatched data/manifest pairs.
   raw=settings.data_dir/'raw'/'catalogue-extracts'/f'{source}-{scope}-{manifest["checksum"]}.geojson'
   raw.parent.mkdir(parents=True,exist_ok=True)
   pending=raw.with_suffix('.'+__import__('uuid').uuid4().hex+'.pending');pending.write_bytes(body);pending.replace(raw)
   write_json(raw.with_suffix('.manifest.json'),manifest)
   write_json(meta,{**manifest,'raw_file':raw.name})
  else:body=raw.read_bytes()
  # Index references the last immutable snapshot, usable by another project.
  passport=PASSPORTS[source]
  manifest={**manifest,'source_url':manifest.get('catalogue_url',manifest.get('archive_url')),'crs':'EPSG:4326','units':'longitude,latitude','license':passport['license'],'attribution':passport['attribution'],'real_world_completeness':'unknown','coverage':__import__('shapely.geometry',fromlist=['mapping']).mapping(territory),'categories':passport['categories'],'raw_ref':str(raw.relative_to(settings.data_dir)),'adapter_version':source+'/auto-2','data_epoch':manifest.get('release',manifest.get('run'))}
  return body,manifest,raw
 if config['mode']!='saved':raise AdapterError('invalid_input','Неизвестный режим каталога')
 raw=settings.data_dir/'raw'/f'{source}-pilot.geojson'
 passport=PASSPORTS[source]
 if not raw.exists():raise AdapterError('invalid_input','Вырез отсутствует. Выполните infra/catalogue_extract.py для этого каталога')
 if raw.stat().st_size>budget['max_bytes']:raise AdapterError('resource_limit','Размер сохранённого выреза превышает бюджет')
 manifest=json.loads(raw.with_suffix('.manifest.json').read_text(encoding='utf-8'))
 if not box(*manifest['bbox']).covers(territory):raise AdapterError('invalid_input','Вырез не покрывает проект; подготовьте новый вырез')
 body=raw.read_bytes()
 if hashlib.sha256(body).hexdigest()!=manifest['checksum']:raise AdapterError('invalid_input','Checksum выреза не совпал; действующий каталог сохранён')
 manifest.update(source_url=manifest.get('catalogue_url',manifest.get('archive_url')),crs='EPSG:4326',units='longitude,latitude',license=passport['license'],attribution=passport['attribution'],real_world_completeness='unknown',coverage=__import__('shapely.geometry',fromlist=['mapping']).mapping(territory),categories=passport['categories'],raw_ref=str(raw.relative_to(settings.data_dir)),adapter_version=source+'/1',data_epoch=manifest.get('release',manifest.get('run')),scope_note='Only selected chain feeds; not all organizations' if source=='alltheplaces' else 'Provider catalogue; no completeness guarantee')
 return body,manifest,raw

def parse_extract(body,source):
 data=json.loads(body)
 if data.get('type')!='FeatureCollection' or not isinstance(data.get('features'),list):raise AdapterError('schema_changed','Ожидается FeatureCollection')
 records=[]
 for feature in data['features']:
  if feature.get('geometry',{}).get('type')!='Point':raise AdapterError('schema_changed','Ожидается точечная геометрия')
  p=feature['properties'];lon,lat=feature['geometry']['coordinates']
  if source=='overture':
   if 'taxonomy' not in p or 'sources' not in p:raise AdapterError('schema_changed','Нет taxonomy/sources актуальной схемы Overture')
   taxonomy=p['taxonomy'] or {};hierarchy=taxonomy.get('hierarchy') or []
   group={'shopping':'retail','food_and_drink':'food','education':'education','health_care':'health','travel_and_transportation':'transport','services_and_business':'office','lifestyle_services':'services'}.get(hierarchy[0] if hierarchy else '')
   categories=[group] if group else []
   addresses=p.get('addresses') or []
   address=', '.join(str(addresses[0][k]) for k in ('locality','freeform') if addresses[0].get(k)) if addresses else None
   external=p['id'];name=(p.get('names') or {}).get('primary') or taxonomy.get('primary') or external
   phone=(p.get('phones') or [None])[0];website=(p.get('websites') or [None])[0]
   provenance=p['sources'];updated=None # Provider field dates remain separate in provenance.
   raw_category={'taxonomy':taxonomy,'basic_category':p.get('basic_category')}
   status={'open':'active','closed':'closed','permanently_closed':'closed','temporarily_closed':'temporarily_closed'}.get(p.get('operating_status'),'unknown')
   source_url='https://explore.overturemaps.org/?id='+external
  else:
   external=p.get('ref') or feature.get('id')
   if not external:raise AdapterError('schema_changed','Нет стабильного AllThePlaces ref/@id')
   external=p['atp_feed']+':'+str(external)
   name=p.get('name') or p.get('brand') or p['atp_feed'];phone=p.get('phone');website=p.get('website')
   address=p.get('addr:full') or ', '.join(str(p[k]) for k in ('addr:city','addr:street','addr:housenumber') if p.get(k)) or None
   food=p['atp_feed'] in ('teremok_ru','kroshka_kartoshka_ru','rostics_ru');categories=['food' if food else 'retail']
   raw_category={k:p[k] for k in ('shop','amenity','cuisine','brand','brand:wikidata','atp_feed') if k in p}
   provenance=[{'dataset':'AllThePlaces','provider':p['atp_feed'],'record_id':str(feature.get('id') or p.get('ref')),'original_ref':p.get('ref'),'license':'CC0-1.0','source_url':p.get('@source_uri') or p.get('website')}]
   updated=None;status='unknown';source_url=p.get('@source_uri') or website or 'https://alltheplaces.xyz/'
  records.append({'external_id':external,'name':name,'lon':lon,'lat':lat,'categories':categories,'categories_raw':raw_category,'address':address,'phone':phone,'website':website,'opening_hours':p.get('opening_hours') if source=='alltheplaces' else None,'coordinate_precision':'published point; accuracy unknown','source_url':source_url,'source_updated_at':updated,'schema_version':source+'-geojson/1','adapter_version':source+'/2','upstream_sources':provenance,'status':status,'status_raw':status,'operating_status':p.get('operating_status'),'confidence':p.get('confidence')})
 return records
