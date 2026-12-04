"""Source version differences; missing observations never close real organizations."""
import time
from pyproj import Transformer
from shapely.geometry import Point
from shapely.strtree import STRtree
from sqlalchemy import select
from .source_comparisons import normalized_name
from .models import DatasetVersion,SourceObservation,Project,SourceComparison,JobRun,now
from .db import read_snapshot,transaction
from .analyses import advance
ALGORITHM='source-observation-changes/1'
FIELDS=('name','address','lon','lat','categories','phone','website','opening_hours','coordinate_precision')

def differences(left,right,crs,complete,check=None):
    if len(left)>50000 or len(right)>50000:raise ValueError('Сравнение ограничено50000 наблюдений на версию')
    started=time.monotonic();old={r['external_id']:r for r in left};new={r['external_id']:r for r in right}
    projector=Transformer.from_crs(4326,crs,always_xy=True)
    points=[Point(*projector.transform(r['lon'],r['lat'])) for r in left];tree=STRtree(points)
    added=[];changed=[];missing=[];unchanged=0
    for index,(identity,row) in enumerate(sorted(new.items())):
        if index%100==0:
            if time.monotonic()-started>60:raise ValueError('Сравнение превысило60 секунд')
            if check and not check(index):return None
        previous=old.get(identity)
        if previous:
            fields=[{'field':key,'before':previous.get(key),'after':row.get(key)} for key in FIELDS if previous.get(key)!=row.get(key)]
            if fields:changed.append({'external_id':identity,'before':previous,'after':row,'changes':fields})
            else:unchanged+=1
        else:
            point=Point(*projector.transform(row['lon'],row['lat']));name=normalized_name(row['name']);matches=[]
            for position in tree.query(point.buffer(30)):
                reference=left[int(position)]
                if name and name==normalized_name(reference['name']) and point.distance(points[int(position)])<=30:
                    matches.append(reference['external_id'])
                    if len(matches)>=20:break
            added.append({'external_id':identity,'observation':row,'possible_previous_ids':sorted(matches),'suggestions_limit':20,'status':'possible_duplicate_or_id_change' if matches else 'added_observation','meaning':'New observed record, not confirmed opening'})
    for identity in sorted(set(old)-set(new)):
        missing.append({'external_id':identity,'observation':old[identity],'status':'possibly_missing' if complete else 'not_observed_in_incomplete_collection','closed':False})
    return {'summary':{'added_observations':len(added),'changed_observations':len(changed),'missing_observations':len(missing),'unchanged_observations':unchanged,'possible_duplicates_or_id_changes':sum(bool(r['possible_previous_ids']) for r in added),'new_collection_complete_response':complete},'added':added,'changed':changed,'possibly_missing':missing,'meaning':'Changes to source observations; absence or duplicate does not prove opening/closure; manual canonical marks are preserved'}

def compare(job_id):
    with transaction() as session:
        job=session.get(JobRun,job_id);config=job.config;project_id=job.project_id
    with read_snapshot() as session:
        project=session.get(Project,project_id);left=session.get(DatasetVersion,config['left_dataset_id']);right=session.get(DatasetVersion,config['right_dataset_id'])
        if not left or not right or left.project_id!=project_id or right.project_id!=project_id or left.source_id!=right.source_id:raise ValueError('Выберите две версии одного источника в одном проекте')
        if left.id==right.id:raise ValueError('Нужны две разные версии')
        records=lambda version:[o.fields for o in session.scalars(select(SourceObservation).where(SourceObservation.dataset_id==version.id).order_by(SourceObservation.external_id).limit(50001))]
        a,b=records(left),records(right)
        # Differing scope cannot establish disappearance even if HTTP response is complete.
        complete=right.manifest.get('completion')=='complete_response' and not right.manifest.get('uncompleted_categories') and left.manifest.get('coverage')==right.manifest.get('coverage') and set(left.manifest.get('categories',[]))<=set(right.manifest.get('categories',[]))
        result=differences(a,b,project.analysis_crs,complete,lambda count:advance(job_id,min(95,5+int(90*count/max(1,len(b)))),count))
        if result is None:return
        manifest={'comparison_kind':'catalogue_changes','algorithm_version':ALGORITHM,'project_id':project_id,'source_id':left.source_id,'left_dataset_id':left.id,'right_dataset_id':right.id,'left_manifest':left.manifest,'right_manifest':right.manifest,'analysis_crs':project.analysis_crs,'created_at':now().isoformat(),'duplicate_rule':'Identical normalized name within30 metric metres; suggestion only','scope_complete':complete,'input_consistency':'PostgreSQL read-only REPEATABLE READ snapshot'}
    with transaction() as session:
        job=session.get(JobRun,job_id)
        if job.cancel_requested:job.state='cancelled';return
        row=SourceComparison(project_id=project_id,manifest=manifest,result=result);session.add(row);session.flush()
        job.result={'catalogue_changes_id':row.id};job.state='completed';job.progress=100;job.updated_at=now()
