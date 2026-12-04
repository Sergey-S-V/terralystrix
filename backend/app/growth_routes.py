from fastapi import APIRouter,HTTPException
from pydantic import BaseModel,ConfigDict
from shapely.geometry import Point,shape
from .research_routes import project,latest,prepared_context
from .db import Session
from . import models as m
from .geoanalysis import radius_zone
from .growth_forecast import calculate

router=APIRouter(prefix='/api/growth-forecast',tags=['Construction growth scenarios'])

class Prepare(BaseModel):
    model_config=ConfigDict(extra='forbid')
    project_id:str
    candidate_id:str|None=None

@router.post('/prepare',status_code=202)
def prepare(values:Prepare):
    from .auto_data import request
    return request(values.project_id,values.candidate_id)

@router.get('')
def forecast(project_id:str,candidate_id:str|None=None):
    p=project(project_id);zone=shape(p.territory_geojson);point=None
    if candidate_id:
        with Session() as session:
            point=session.get(m.Candidate,candidate_id)
            if not point or point.project_id!=project_id:raise HTTPException(404,'Локация не найдена')
        zone=radius_zone(point.lon,point.lat,500,p.analysis_crs)
    rows=[];versions=[];input_checks=[]
    for kind in ('construction_public','construction'):
        try:
            record=latest(project_id,kind)
            data=(record or {}).get('data',[])
            if not isinstance(data,list):raise ValueError('Неверный формат строительного каталога')
            if record:versions.append({'kind':kind,'id':record['id'],'created_at':record['created_at']})
            rows.extend(row for row in data if isinstance(row,dict))
        except (OSError,ValueError,TypeError,KeyError) as error:input_checks.append({'kind':kind,'status':'rejected','reason':str(error)[:200]})
    try:rows.extend(r for context in prepared_context(project_id) if context.get('kind')=='construction' for r in context.get('rows',[]) if isinstance(r,dict))
    except (OSError,ValueError,TypeError,KeyError) as error:input_checks.append({'kind':'prepared_context','status':'rejected','reason':str(error)[:200]})
    scoped=[];unlocated=0
    for row in rows:
        try:
            if row.get('lon') is None or row.get('lat') is None:unlocated+=1;continue
            if zone.covers(Point(float(row['lon']),float(row['lat']))):scoped.append(row)
        except (ValueError,TypeError):unlocated+=1
    from .population import datasets,load_dataset,estimate
    from .auto_data import population_choice
    manifests=datasets();population=None;checks=[]
    while manifests:
        choice=population_choice(manifests,zone,(point.lon,point.lat) if point else None)
        if not choice:break
        try:
            manifest,path=load_dataset(choice['id']);population=estimate(manifest,path,zone)
            checks.append({'id':choice['id'],'status':population.get('status') if population else 'unavailable'})
            if population and population.get('status')=='available':break
        except (ValueError,OSError,KeyError) as error:checks.append({'id':choice['id'],'status':'rejected','reason':str(error)[:200]})
        manifests=[r for r in manifests if r['id']!=choice['id']]
    result=calculate(scoped,population,today=m.now().date())
    from .config import settings
    import json
    sourcecheck=settings.data_dir/'prepared'/'research'/project_id/'construction-source-check.json'
    try:source_checks=json.loads(sourcecheck.read_text(encoding='utf-8'))
    except (OSError,ValueError):source_checks={'status':'preparing'}
    return {**result,'project_id':project_id,'candidate_id':candidate_id,'location_name':point.name if point else p.name,
       'scope':'Радиус 500 м от выбранной точки' if point else 'Вся рабочая зона',
       'source_checks':source_checks,'population_checks':checks,'construction_versions':versions,'input_checks':input_checks,
       'candidate_revision':point.revision if point else None,'project_revision':p.revision,'computed_at':m.now().isoformat(),
       'unlocated_homes':unlocated,'manual_input_required':False}
