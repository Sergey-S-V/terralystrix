import re,unicodedata
from difflib import SequenceMatcher
from collections import Counter
from pyproj import Transformer
from shapely.geometry import Point
from shapely.strtree import STRtree
from sqlalchemy import select
from .db import read_snapshot,transaction
from .models import JobRun,DatasetVersion,SourceObservation,SourceComparison,Project,now
from .analyses import advance

VERSION='name-distance-suggestions/1'
def normalized_name(value):
 return re.sub(r'[^\w]+','',unicodedata.normalize('NFKC',value).casefold().replace('ё','е'))

def upstream(fields,source):
 result=set()
 for value in fields.get('upstream_sources',[]):
  dataset=str(value.get('dataset','')).casefold();provider=str(value.get('provider','')).casefold();identity=value.get('record_id')
  if not identity:continue
  if 'foursquare' in dataset or dataset=='fsq':result.add(('foursquare',str(identity)))
  elif dataset=='alltheplaces':result.add(('alltheplaces',str(identity)))
 if source=='vkusvill':result.add(('first-party-vkusvill',str(fields['external_id'])))
 return result

def compare_records(left,right,left_source,right_source,crs,radius,progress=None):
 transformer=Transformer.from_crs(4326,crs,always_xy=True)
 points=[Point(*transformer.transform(r['lon'],r['lat'])) for r in right]
 tree=STRtree(points);rows=[];matched_right=set();shared=0
 for index,a in enumerate(left):
  if progress and index%100==0 and not progress(index):return None
  point=Point(*transformer.transform(a['lon'],a['lat']));aname=normalized_name(a['name']);matches=[]
  for position in tree.query(point.buffer(radius)):
   b=right[int(position)];distance=point.distance(points[int(position)])
   if distance>radius:continue
   common=upstream(a,left_source)&upstream(b,right_source)
   similarity=SequenceMatcher(None,aname,normalized_name(b['name'])).ratio()
   if not common and (similarity<.85 or not set(a['categories'])&set(b['categories'])):continue
   matches.append((not bool(common),-similarity,distance,b,common))
  if not matches:
   rows.append({'kind':'left_unmatched','left':{'external_id':a['external_id'],'name':a['name'],'lon':a['lon'],'lat':a['lat']}});continue
  matches.sort(key=lambda x:x[:3]);_,negative_similarity,distance,b,common=matches[0];matched_right.add(b['external_id']);shared+=bool(common)
  conflicts={field:{'left':a[field],'right':b[field]} for field in ('address','phone','opening_hours','status') if a.get(field) is not None and b.get(field) is not None and a[field]!=b[field]}
  extra={field:b[field] for field in ('address','phone','website','opening_hours') if a.get(field) is None and b.get(field) is not None}
  rows.append({'kind':'shared_feed' if common else 'possible_match','left':{'external_id':a['external_id'],'name':a['name'],'lon':a['lon'],'lat':a['lat']},'right':{'external_id':b['external_id'],'name':b['name'],'lon':b['lon'],'lat':b['lat']},'distance_m':round(distance,2),'name_similarity':round(-negative_similarity,4),'shared_upstream':sorted(common),'independent_evidence':False if common else 'unknown','conflicts':conflicts,'additional_fields':extra,'ambiguity':len(matches)>1})
 for b in right:
  if b['external_id'] not in matched_right:rows.append({'kind':'right_unmatched','right':{'external_id':b['external_id'],'name':b['name'],'lon':b['lon'],'lat':b['lat']}})
 counts=Counter(row['kind'] for row in rows)
 return {'summary':{'left_records':len(left),'right_records':len(right),'matched_left':counts['possible_match']+counts['shared_feed'],'matched_unique_right':len(matched_right),'left_unmatched':counts['left_unmatched'],'right_unmatched':counts['right_unmatched'],'shared_feed_matches':shared,'ambiguous_matches':sum(bool(r.get('ambiguity')) for r in rows),'conflicting_matches':sum(bool(r.get('conflicts')) for r in rows),'matches_with_additional_fields':sum(bool(r.get('additional_fields')) for r in rows)},'rows':rows,'limitations':['Совпадения по имени и расстоянию требуют подтверждения; каталог автоматически не объединяется.','Несопоставленные точки — дополнительные находки каталога, не доказательство открытия или отсутствия бизнеса.','Общий первичный feed не является двумя независимыми свидетельствами.','Несколько левых записей могут соответствовать одной правой: показаны оба числа.']}

def compare_sources(job_id):
 with transaction() as session:
  job=session.get(JobRun,job_id);job.state='running';config=dict(job.config);project_id=job.project_id
 with read_snapshot() as session:
  project=session.get(Project,project_id);datasets=[session.get(DatasetVersion,config[k]) for k in ('left_dataset_id','right_dataset_id')]
  if any(d is None or d.project_id!=project_id or d.status!='published' for d in datasets):raise ValueError('Нужны опубликованные версии того же проекта')
  if datasets[0].id==datasets[1].id:raise ValueError('Выберите две разные версии')
  records=[]
  for dataset in datasets:
   rows=session.scalars(select(SourceObservation).where(SourceObservation.dataset_id==dataset.id).order_by(SourceObservation.external_id).limit(10001)).all()
   if len(rows)>10000:raise ValueError('Предел сравнения: 10000 записей каждого источника')
   records.append([row.fields for row in rows])
  result=compare_records(*records,*[d.source_id for d in datasets],project.analysis_crs,config['distance_m'],lambda i:advance(job_id,min(90,int(90*i/max(1,len(records[0])))),i))
  if result is None:return
  manifest={'algorithm_version':VERSION,'distance_m':config['distance_m'],'name_similarity_threshold':.85,'analysis_crs':project.analysis_crs,'project_revision':project.revision,'datasets':[{'id':d.id,'source_id':d.source_id,'manifest':d.manifest} for d in datasets],'input_consistency':'read-only REPEATABLE READ; immutable source observations','created_at':now().isoformat()}
 with transaction() as session:
  job=session.scalar(select(JobRun).where(JobRun.id==job_id).with_for_update())
  if job.cancel_requested:job.state='cancelled';return
  comparison=SourceComparison(project_id=project_id,manifest=manifest,result=result);session.add(comparison);session.flush()
  job.result={'comparison_id':comparison.id};job.state='completed';job.progress=100;job.updated_at=now()
