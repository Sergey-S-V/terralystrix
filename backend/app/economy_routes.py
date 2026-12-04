from typing import Annotated
from fastapi import APIRouter,Depends,HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from .db import get_session,transaction
from .models import AnalysisRun,EconomyScenario,now
from .economy_schemas import EconomyIn,EconomyOut
from .economics import calculate,ALGORITHM

router=APIRouter(prefix='/api/economy-scenarios')
SessionDep=Annotated[Session,Depends(get_session)]
def as_dict(row):return {'id':row.id,'manifest':row.manifest,'result':row.result,'created_at':row.created_at.isoformat()}

@router.post('',response_model=EconomyOut,status_code=201)
def create(values:EconomyIn):
    with transaction() as session:
        analysis=session.get(AnalysisRun,values.analysis_id)
        if not analysis:raise HTTPException(404,'Анализ не найден')
        candidate=next((r['candidate'] for r in analysis.result['candidates'] if r['candidate']['id']==values.candidate_id),None)
        if candidate is None:raise ValueError('Локация не входит в сохранённый анализ')
        assumptions=values.assumptions.model_dump()
        manifest={'name':values.name,'analysis_id':analysis.id,'project_id':analysis.project_id,'candidate':candidate,'assumptions':assumptions,'source_manifest':analysis.manifest,'algorithm_version':ALGORITHM,'created_at':now().isoformat(),'rent_source':'immutable analysis premises' if assumptions['use_candidate_rent'] else 'explicit scenario override'}
        row=EconomyScenario(analysis_id=analysis.id,manifest=manifest,result=calculate(candidate,assumptions))
        session.add(row);session.flush();return as_dict(row)

@router.get('',response_model=list[EconomyOut])
def history(analysis_id:str,session:SessionDep):
    return [as_dict(r) for r in session.scalars(select(EconomyScenario).where(EconomyScenario.analysis_id==analysis_id).order_by(EconomyScenario.created_at.desc()).limit(100))]

@router.get('/{scenario_id}/export')
def export(scenario_id:str,session:SessionDep):
    row=session.get(EconomyScenario,scenario_id)
    if not row:raise HTTPException(404,'Сценарий не найден')
    return JSONResponse(as_dict(row),headers={'Content-Disposition':f'attachment; filename="economy-scenario-{row.id}.json"'})
