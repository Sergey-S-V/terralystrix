import hashlib,json
from typing import Annotated
from fastapi import APIRouter,Depends,HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from .db import get_session,transaction
from .models import DecisionScenario,PremisesObservation,LocalNotification,AnalysisRun,Project,now
from .workflow_schemas import ScenarioIn,OfferIn,WorkflowOut,NotificationOut
from .geoanalysis import check_point
router=APIRouter(prefix='/api')
SessionDep=Annotated[Session,Depends(get_session)]
def as_dict(row):return {'id':row.id,'project_id':row.project_id,'payload':row.payload,'created_at':row.created_at.isoformat()}
def find(session,model,identity):
    row=session.get(model,identity)
    if row is None:raise HTTPException(404,'Запись не найдена')
    return row

@router.post('/decision-scenarios',response_model=WorkflowOut,status_code=201)
def create_scenario(values:ScenarioIn):
    with transaction() as session:
        analysis=find(session,AnalysisRun,values.analysis_id)
        snapshot={'manifest':analysis.manifest,'result':analysis.result}
        checksum=hashlib.sha256(json.dumps(snapshot,sort_keys=True).encode()).hexdigest()
        row=DecisionScenario(project_id=analysis.project_id,payload={'name':values.name,'conclusion':values.conclusion,'analysis_id':analysis.id,'snapshot':snapshot,'snapshot_sha256':checksum,'note':'User conclusion; immutable inputs, candidate set and source versions from saved analysis'})
        session.add(row);session.flush();return as_dict(row)

@router.get('/decision-scenarios',response_model=list[WorkflowOut])
def scenarios(project_id:str,session:SessionDep):
    return [{**as_dict(r),'payload':{k:v for k,v in r.payload.items() if k!='snapshot'}} for r in session.scalars(select(DecisionScenario).where(DecisionScenario.project_id==project_id).order_by(DecisionScenario.created_at.desc()).limit(100))]

@router.get('/decision-scenarios/{identity}',response_model=WorkflowOut)
def scenario(identity:str,session:SessionDep):return as_dict(find(session,DecisionScenario,identity))

@router.get('/decision-scenarios/{identity}/export')
def scenario_export(identity:str,session:SessionDep):return JSONResponse(as_dict(find(session,DecisionScenario,identity)),headers={'Content-Disposition':f'attachment; filename="decision-scenario-{identity}.json"'})

@router.post('/premises-observations',response_model=WorkflowOut,status_code=201)
def add_offer(values:OfferIn):
    with transaction() as session:
        project=find(session,Project,values.project_id);check_point(values.lon,values.lat,project.territory_geojson)
        row=PremisesObservation(project_id=project.id,payload={**values.model_dump(mode='json'),'record_type':'real_estate_offer_observation','availability_note':'Unavailable card is unknown; only explicit source/user availability is recorded'})
        session.add(row);session.flush();return as_dict(row)

@router.get('/premises-observations',response_model=list[WorkflowOut])
def offers(project_id:str,session:SessionDep):
    return [as_dict(r) for r in session.scalars(select(PremisesObservation).where(PremisesObservation.project_id==project_id).order_by(PremisesObservation.created_at.desc()).limit(500))]

@router.get('/premises-observations/{identity}/export')
def offer_export(identity:str,session:SessionDep):return JSONResponse(as_dict(find(session,PremisesObservation,identity)),headers={'Content-Disposition':f'attachment; filename="offer-observation-{identity}.json"'})

@router.get('/notifications',response_model=list[NotificationOut])
def notifications(project_id:str,unread_only:bool=False):
    with transaction() as session:
        # Only the latest working result is actionable; historical snapshots remain readable.
        latest=session.scalar(select(AnalysisRun).where(AnalysisRun.project_id==project_id).order_by(AnalysisRun.created_at.desc()).limit(1))
        if latest:
            from .main import analysis_dict
            if analysis_dict(session,latest,summary=True)['stale']:
                from .notifications import emit
                emit(session,project_id,'stale:'+latest.id,{'kind':'stale_analysis','analysis_id':latest.id,'title':'Последний расчёт устарел','message':'Исходные данные, параметры или версия алгоритма изменились. Снимок сохранён; новый расчёт создаст отдельный результат.'})
        query=select(LocalNotification).where(LocalNotification.project_id==project_id).order_by(LocalNotification.created_at.desc()).limit(200)
        if unread_only:query=query.where(LocalNotification.read_at.is_(None))
        return [{**as_dict(r),'read_at':r.read_at.isoformat() if r.read_at else None} for r in session.scalars(query)]

@router.post('/notifications/{identity}/read',response_model=NotificationOut)
def read_notification(identity:str):
    with transaction() as session:
        row=find(session,LocalNotification,identity)
        if row.read_at is None:row.read_at=now()
        session.flush();return {**as_dict(row),'read_at':row.read_at.isoformat()}
