"""Bounded serial refresh of fixed public property sources."""
import json,os
from uuid import uuid4
from datetime import datetime,timezone
from fastapi import APIRouter,HTTPException
from pydantic import BaseModel,Field,ConfigDict
from typing import Literal
from .config import settings
from .db import transaction
from . import models as m
from .jobs import enqueue
router=APIRouter(prefix='/api/mvp',tags=['Property collections'])
def candidate_sources(city:str,source:str|None=None)->list[str]:
 return [source] if source else (['rbn-rostov','centrkom-rostov','donmt-rostov','yandex-realty-rostov'] if city=='rostov' else ['gde-moskovsky','icx-moskovsky'])

def usable_addresses(payload,city=None):
 from .automatic_sources import fresh
 if city:
  from .property_collectors import ADDRESS_CITY_BBOX
  from shapely.geometry import box
  from shapely.geometry import shape
  manifest=payload.get('manifest',{});bounds=manifest.get('coverage_bbox_wsen')
  coverage=shape(manifest['coverage']) if manifest.get('coverage') else box(*bounds) if bounds else None
  if coverage is None or not coverage.covers(box(*ADDRESS_CITY_BBOX[city])):return False
 return bool(payload.get('records')) and fresh(payload,7) and fresh(payload,2,epoch=True)
class CollectIn(BaseModel):
 model_config=ConfigDict(extra='forbid')
 project_id:str;source:Literal['rbn-rostov','gde-moskovsky','centrkom-rostov','icx-moskovsky','donmt-rostov','yandex-realty-rostov']|None=None;request_key:str=Field(min_length=1,max_length=200);max_cards:int=Field(default=500,ge=1,le=3000);refresh_addresses:bool=False
@router.post('/offers/collect')
def collect(values:CollectIn):
 with transaction() as session:
  p=session.get(m.Project,values.project_id)
  if not p:raise HTTPException(404,'Проект не найден')
  city='rostov' if values.source in ('rbn-rostov','centrkom-rostov','donmt-rostov','yandex-realty-rostov') else 'moskovsky' if values.source else ('rostov' if 'ростов' in p.city.casefold() else 'moskovsky' if 'моск' in p.city.casefold() else None)
  if city is None:raise HTTPException(422,'Для этой территории пока нет проверенного публичного поставщика помещений')
  if (city=='rostov' and 'ростов' not in p.city.casefold()) or (city=='moskovsky' and 'моск' not in p.city.casefold()):raise ValueError('Источник относится к другому городу')
 job=enqueue('property_collect',{**values.model_dump(),'city':city,'budget':batch_budget(values.source,values.max_cards)},values.project_id)
 return {'id':job.id,'state':job.state,'kind':job.kind,'budget':job.config['budget'],'address_request_limit':2,'address_refresh_policy':'automatic when cache epoch or observation is stale'}

def write_version(path,payload):
 path.parent.mkdir(parents=True,exist_ok=True);body=json.dumps(payload,ensure_ascii=False,allow_nan=False)
 with transaction() as session:
  session.execute(__import__('sqlalchemy').text('SELECT pg_advisory_xact_lock(1001)'))
  history=settings.data_dir/'raw'/'real-estate'/'feeds';history.mkdir(parents=True,exist_ok=True)
  (history/(path.stem+'-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')).write_text(body,encoding='utf-8')
  temp=path.with_suffix('.'+uuid4().hex+'.pending');temp.write_text(body,encoding='utf-8');os.replace(temp,path)

def run(job_id):
 from .property_collectors import collect as collect_source,collect_addresses
 from .datasets import checkpoint
 with transaction() as session:config=dict(session.get(m.JobRun,job_id).config)
 def cancelled():
  with transaction() as session:return session.get(m.JobRun,job_id).cancel_requested
 def progress(value):
  with transaction() as session:
   job=session.get(m.JobRun,job_id)
   if value.get('stage')=='addresses':job.counts={**job.counts,'address_records':value.get('processed',0)};job.progress=5
   else:job.counts={**job.counts,**{k:v for k,v in value.items() if k in ('processed','pages','requests')}};job.progress=min(90,10+int(value.get('processed',0)*80/max(1,config['max_cards'])))
   job.updated_at=m.now();checkpoint(session,job_id,'property_progress',value)
 city=config['city'];path=settings.data_dir/'prepared'/f'{city}-addresses.json';budget=dict(config['budget'])
 address_cache={}
 if path.is_file() and path.stat().st_size<40*1024*1024:
  try:address_cache=json.loads(path.read_text(encoding='utf-8'))
  except (ValueError,OSError):pass
 address_status={'status':'fresh_cached' if usable_addresses(address_cache,city) else 'checking'}
 # Public address-provider failures are shared by all city collectors.
 with transaction() as session:address_attempt=session.get(m.AppSetting,'property-address-attempt:'+city);last_attempt=(address_attempt.value if address_attempt else {})
 from .automatic_sources import observation_age
 age=observation_age(last_attempt.get('checked_at'))
 deferred=last_attempt.get('status')=='failed' and age is not None and age<15/1440
 if (config.get('refresh_addresses') or not usable_addresses(address_cache,city)) and not deferred:
  try:addresses=collect_addresses(city,checkpoint_callback=progress,cancel_callback=cancelled)
  except Exception as error:
   addresses=None
   address_status={'status':'unavailable','reason':str(error)[:250],'provider_attempts':getattr(error,'attempts',[]),'previous_version_preserved':True}
  with transaction() as session:
   row=session.get(m.AppSetting,'property-address-attempt:'+city);value={'checked_at':m.now().isoformat(),'status':'refreshed' if addresses else 'failed'}
   if row:row.value=value
   else:session.add(m.AppSetting(key='property-address-attempt:'+city,value=value))
  if cancelled():
   with transaction() as session:session.get(m.JobRun,job_id).state='cancelled'
   return
  if addresses:
   write_version(path,addresses);address_cache=addresses
   address_status={'status':'refreshed','records':len(addresses['records']),'data_epoch':addresses['data_epoch'],'provider_attempts':addresses['manifest'].get('provider_attempts',[])}
 # If a whole-city extract fails, try the smaller working zone and merge it.
 from shapely.geometry import box,shape,mapping
 from .property_collectors import ADDRESS_CITY_BBOX
 with transaction() as session:project=session.get(m.Project,session.get(m.JobRun,job_id).project_id);territory=shape(project.territory_geojson)
 old_manifest=address_cache.get('manifest',{});old_bounds=old_manifest.get('coverage_bbox_wsen')
 old_cover=shape(old_manifest['coverage']) if old_manifest.get('coverage') else box(*old_bounds) if old_bounds else None
 if not cancelled() and (old_cover is None or not old_cover.covers(territory)) and box(*ADDRESS_CITY_BBOX[city]).covers(territory) and territory.envelope.area<0.05:
  try:
   local=collect_addresses(city,budget={'bbox':territory.bounds,'seconds':45},checkpoint_callback=progress,cancel_callback=cancelled)
   prior=address_cache if usable_addresses(address_cache) else {}
   records={(r.get('osm_type'),r.get('osm_id')):r for r in [*prior.get('records',[]),*local['records']]}
   cover=box(*territory.bounds).union(old_cover) if prior and old_cover is not None else box(*territory.bounds)
   address_cache={**local,'records':list(records.values()),'data_epoch':min(prior.get('data_epoch',local['data_epoch']),local['data_epoch']),
                  'manifest':{**local['manifest'],'coverage':mapping(cover),'records':len(records),'coverage_note':'Union of observed address extracts; no claim outside this geometry'}}
   write_version(path,address_cache);address_status={**address_status,'working_zone_status':'refreshed','records':len(records)}
  except Exception as error:address_status={**address_status,'working_zone_status':'unavailable','working_zone_reason':str(error)[:250]}
 # A failed expansion must not discard exact addresses from a fresh partial cache.
 if usable_addresses(address_cache):
  budget['address_records']=address_cache['records']
  if not usable_addresses(address_cache,city):address_status={**address_status,'coverage':'partial','usable_cached_records':len(address_cache['records'])}
  # Improved address coverage repairs all shared city feeds without refetching cards.
  from .property_collectors import match_address_records
  for cached_path in (settings.data_dir/'prepared'/'offers').glob(city+'-*-offers.json'):
   try:cached=json.loads(cached_path.read_text(encoding='utf-8'))
   except (OSError,ValueError):continue
   if cached.get('source')=='yandex-realty-rostov':continue
   rows=cached.get('offers',[]);before=[(r.get('lon'),r.get('lat'),r.get('coordinate_status')) for r in rows]
   match_address_records(rows,budget['address_records'])
   if before!=[(r.get('lon'),r.get('lat'),r.get('coordinate_status')) for r in rows]:
    cached['manifest']={**cached.get('manifest',{}),'mapped_offers':sum(r.get('lon') is not None for r in rows),'address_rematched_at':m.now().isoformat()}
    write_version(cached_path,cached)
 sources=candidate_sources(city,config.get('source'))
 published=[]
 attempts=[]
 for source in sources:
  target=settings.data_dir/'prepared'/'offers'/f'{city}-{source}-offers.json'
  previous={}
  if target.is_file():
   try:previous=json.loads(target.read_text(encoding='utf-8'))
   except (ValueError,OSError):pass
  source_budget={**budget,'cursor':previous.get('manifest',{}).get('next_cursor')}
  if source=='yandex-realty-rostov' and previous.get('manifest',{}).get('adapter_version',0)<4:
   from .automatic_sources import fresh
   source_budget['cursor']=None
   source_budget['roots_already_collected']=previous.get('manifest',{}).get('adapter_version',0)>=3 and bool(previous.get('manifest',{}).get('catalogue_complete')) and fresh(previous,1)
  try:
   candidate=collect_source(source,city,budget=source_budget,checkpoint_callback=progress,cancel_callback=cancelled)
  except Exception as exc:
   candidate={'offers':[],'status':'failed','error':str(exc)}
  if not candidate.get('offers') and source=='donmt-rostov':
   try:
    from .property_browser import collect_donmt
    candidate=collect_donmt(city,budget,cancel_callback=cancelled)
    candidate['manifest']={**candidate.get('manifest',{}),'http_fallback_status':'empty_or_blocked'}
   except Exception as exc:
    attempts.append({'source':'donmt-rostov-browser','status':'failed','offers':0,'error':str(exc)[:250]})
  attempts.append({'source':source,'status':candidate.get('status'),'offers':len(candidate.get('offers',[])),'error':candidate.get('error')})
  if cancelled():
   with transaction() as session:session.get(m.JobRun,job_id).state='cancelled'
   return
  if not candidate.get('offers') and not previous.get('offers'):continue
  if candidate.get('status')=='failed' and previous.get('offers'):
   candidate={**previous,'offers':[],'status':'partial','manifest':{**previous.get('manifest',{}),'errors':[{'message':candidate.get('error','Источник недоступен')}]}}
  payload=retain_previous(candidate,target,source)
  from .property_collectors import match_address_records
  if source!='yandex-realty-rostov' and budget.get('address_records'):match_address_records(payload['offers'],budget['address_records'])
  payload['manifest']={**payload.get('manifest',{}),'last_checked_at':datetime.now(timezone.utc).isoformat(),'total_retained_offers':len(payload['offers']),'mapped_offers':sum(r.get('lon') is not None for r in payload['offers'])}
  payload['manifest']={**payload.get('manifest',{}),'address_check':address_status}
  write_version(target,payload)
  published.append({'source':source,'offers':len(payload['offers']),'mapped':sum(r.get('lon') is not None for r in payload['offers']),'file':str(target.relative_to(settings.data_dir)),'manifest':payload.get('manifest',{})})
 if not published:
  with transaction() as session:
   job=session.get(m.JobRun,job_id);job.result={'source_attempts':attempts,'previous_feeds_preserved':True};job.updated_at=m.now()
  raise ValueError(f'Нет корректных объявлений после автоматической проверки источников: {attempts}')
 with transaction() as session:
  job=session.get(m.JobRun,job_id);job.state='partial' if any(a['status'] not in ('complete','completed') for a in attempts) else 'completed';job.progress=100;job.result={'offers':sum(p['offers'] for p in published),'mapped':sum(p['mapped'] for p in published),'feeds':published,'manifest':{'source_attempts':attempts,'selected_sources':[p['source'] for p in published]},'previous_feeds_preserved':True};job.updated_at=m.now()

def needs_collection(feed):
 from .automatic_sources import fresh
 expected=4 if feed.get('source')=='yandex-realty-rostov' else 2
 return not feed.get('offers') or not fresh(feed,1) or (feed.get('source') in candidate_sources('rostov') and feed.get('manifest',{}).get('adapter_version',0)<expected) or bool(feed.get('manifest',{}).get('next_cursor'))

def batch_budget(source,cards=500):
 return {'requests':8 if source=='yandex-realty-rostov' else 40,'pages':8,'bytes':(48 if source=='yandex-realty-rostov' else 8)*1024*1024,'seconds':150,'cards':cards}

def resume_pending():
 """Continue city catalogues automatically; one active batch per shared source."""
 from sqlalchemy import select
 from .auto_data import city_scope,ACTIVE
 from .database_reset import maintenance
 with transaction() as session:
  if maintenance(session):return
  enabled={r.key.removeprefix('auto-data:') for r in session.scalars(select(m.AppSetting).where(m.AppSetting.key.like('auto-data:%'))) if r.value.get('enabled')}
  projects=session.scalars(select(m.Project).where(m.Project.archived.is_(False),m.Project.id.in_(enabled))).all()
 seen=set()
 for project in projects:
  city=city_scope(project)
  if not city:continue
  for source in candidate_sources(city):
   if (city,source) in seen:continue
   seen.add((city,source));path=settings.data_dir/'prepared'/'offers'/f'{city}-{source}-offers.json'
   try:feed=json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
   except (ValueError,OSError):feed={}
   if not needs_collection(feed):continue
   with transaction() as session:
    latest=session.scalar(select(m.JobRun).where(m.JobRun.kind=='property_collect',m.JobRun.config['source'].astext==source).order_by(m.JobRun.created_at.desc()).limit(1))
    errors=feed.get('manifest',{}).get('errors',[])
    blocked=any(not any(word in str(e).casefold() for word in ('budget','limit reached','бюджет','лимит')) for e in errors)
    if latest and (latest.state in ACTIVE or (m.now()-(latest.updated_at or latest.created_at)).total_seconds()<(900 if latest.state=='failed' or blocked else 60)):continue
   enqueue('property_collect',{'city':city,'source':source,'max_cards':500,'request_key':f'property-resume:{source}:{int(m.now().timestamp()//60)}','budget':batch_budget(source)},project.id)

def retain_previous(payload,target,source):
 # A bounded refresh cannot prove that unseen offers were withdrawn.
 if target.is_file() and target.stat().st_size<10_000_000:
  previous=json.loads(target.read_text(encoding='utf-8')).get('offers',[])
  by_key={str(r.get('offer_key')):r for r in previous if r.get('source')==source}
  from .property_collectors import addr_key
  for row in payload['offers']:
   old=by_key.get(str(row['offer_key']),{})
   address=addr_key(row.get('street_address',''))
   if row.get('lon') is None and row.get('coordinate_status')!='conflict' and old.get('lon') is not None and old.get('lat') is not None and address and address==addr_key(old.get('street_address','')):
    for field in ('lon','lat','coordinate_status','coordinate_source','coordinate_source_url'):row[field]=old.get(field)
    row['coordinate_observed_at']=old.get('coordinate_observed_at',old.get('observed_at'))
    row['coordinate_reuse_note']='Same source offer and unchanged exact street/house; original coordinate evidence retained'
  fresh={str(row['offer_key']) for row in payload['offers']}
  retained=[row for row in previous if row.get('source')==source and str(row.get('offer_key')) not in fresh]
  payload={**payload,'offers':[*retained,*payload['offers']],'manifest':{**payload.get('manifest',{}),'retained_previous_offers':len(retained),'retention_rule':'Unseen is not withdrawn; original dates retained'}}
 return payload
