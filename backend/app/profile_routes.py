import json,uuid
from typing import Annotated
from fastapi import APIRouter,Depends,HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import select,func,text
from sqlalchemy.orm import Session
from .db import get_session,transaction
from .models import ProfileVersion,WeightScenario,AnalysisRun,Project,now
from .profile_schemas import ProfileCreateIn,ProfileVersionIn,ProfileVersionOut,WeightScenarioIn,ProfileConfiguration
from .scoring import FACTORS,score,ALGORITHM
router=APIRouter(prefix='/api/profiles')
SessionDep=Annotated[Session,Depends(get_session)]
def profile_dict(row):
    return {'id':row.id,'profile_id':row.profile_id,'project_id':row.project_id,'version':row.version,'name':row.name,'configuration':row.configuration,'factor_definitions':{f['factor_id']:FACTORS[f['factor_id']] for f in row.configuration['factors']},'created_at':row.created_at.isoformat()}
@router.get('/factors')
def factors():return FACTORS
@router.post('/validate',response_model=ProfileVersionIn)
def validate(values:ProfileVersionIn):return values
@router.get('',response_model=list[ProfileVersionOut])
def history(project_id:str,session:SessionDep):
    return [profile_dict(row) for row in session.scalars(select(ProfileVersion).where(ProfileVersion.project_id==project_id).order_by(ProfileVersion.created_at.desc()).limit(100))]
@router.post('',response_model=ProfileVersionOut,status_code=201)
def create(values:ProfileCreateIn):
    with transaction() as session:
        if not session.get(Project,values.project_id):raise ValueError('Проект не найден')
        row=ProfileVersion(profile_id=str(uuid.uuid4()),project_id=values.project_id,version=1,name=values.name,configuration=values.configuration.model_dump())
        session.add(row);session.flush();return profile_dict(row)
@router.post('/{profile_id}/versions',response_model=ProfileVersionOut,status_code=201)
def add_version(profile_id:str,values:ProfileVersionIn):
    with transaction() as session:
        session.execute(text('SELECT pg_advisory_xact_lock(hashtext(:key))'),{'key':'profile:'+profile_id})
        previous=session.scalar(select(ProfileVersion).where(ProfileVersion.profile_id==profile_id).order_by(ProfileVersion.version.desc()).limit(1))
        if not previous:raise HTTPException(404,'Профиль не найден')
        row=ProfileVersion(profile_id=profile_id,project_id=previous.project_id,version=previous.version+1,name=values.name,configuration=values.configuration.model_dump())
        session.add(row);session.flush();return profile_dict(row)
@router.get('/versions/{version_id}/export')
def export(version_id:str,session:SessionDep):
    row=session.get(ProfileVersion,version_id)
    if not row:raise HTTPException(404,'Версия профиля не найдена')
    return JSONResponse({'name':row.name,'configuration':row.configuration},headers={'Content-Disposition':f'attachment; filename="profile-{row.id}.json"'})
@router.post('/weight-scenarios',status_code=201)
def weights(values:WeightScenarioIn):
    with transaction() as session:
        analysis=session.get(AnalysisRun,values.analysis_id)
        if not analysis or not analysis.manifest.get('profile'):raise ValueError('Выберите сохранённый анализ с профилем')
        if analysis.result.get('failed_candidates'):raise ValueError('В пакете есть ошибки локаций; завершите весь список перед сравнением весов')
        original=analysis.manifest['profile'];configuration=json.loads(json.dumps(original['configuration']))
        if set(values.weights)!={f['factor_id'] for f in configuration['factors']}:raise ValueError('В сценарии нужны веса ровно тех же факторов')
        for factor in configuration['factors']:factor['weight']=values.weights[factor['factor_id']]
        configuration=ProfileConfiguration.model_validate(configuration).model_dump()
        scores=score(analysis.result['candidates'],configuration)
        previous={r['candidate']['id']:r['scoring'] for r in analysis.result['candidates']}
        for current in scores:
            old=previous[current['candidate_id']]
            current['previous_rank']=old['rank'];current['previous_preliminary_rank']=old['preliminary_rank']
            current['previous_score']=old['score']
            current['contribution_changes']=[{'factor_id':f['id'],'previous':next(x['contribution'] for x in old['factors'] if x['id']==f['id']),'current':f['contribution']} for f in current['factors']]
        manifest={'name':values.name,'analysis_id':analysis.id,'project_id':analysis.project_id,'base_profile':original,'scenario_configuration':configuration,'algorithm_version':ALGORITHM,'created_at':now().isoformat(),'source_manifest':analysis.manifest,'note':'Only weights changed; inputs and fixed normalization thresholds taken from immutable analysis'}
        row=WeightScenario(analysis_id=analysis.id,manifest=manifest,result={'scores':scores})
        session.add(row);session.flush();return {'id':row.id,'manifest':row.manifest,'result':row.result,'created_at':row.created_at.isoformat()}
@router.get('/weight-scenarios')
def scenarios(analysis_id:str,session:SessionDep):
    return [{'id':r.id,'manifest':r.manifest,'result':r.result,'created_at':r.created_at.isoformat()} for r in session.scalars(select(WeightScenario).where(WeightScenario.analysis_id==analysis_id).order_by(WeightScenario.created_at.desc()).limit(50))]
@router.get('/weight-scenarios/{scenario_id}/export')
def export_scenario(scenario_id:str,session:SessionDep):
    row=session.get(WeightScenario,scenario_id)
    if not row:raise HTTPException(404,'Сценарий не найден')
    return JSONResponse({'id':row.id,'manifest':row.manifest,'result':row.result},headers={'Content-Disposition':f'attachment; filename="weight-scenario-{row.id}.json"'})
