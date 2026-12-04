from typing import Annotated
from fastapi import APIRouter,Depends,HTTPException,Query
from fastapi.responses import JSONResponse
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from .schemas import Strict,JobOut
from .models import SourceComparison,DatasetVersion
from .db import get_session
from .jobs import enqueue
router=APIRouter(prefix='/api/catalogue-changes')
SessionDep=Annotated[Session,Depends(get_session)]
class ChangesIn(Strict):
    project_id: str
    left_dataset_id: str
    right_dataset_id: str
    request_key: str = Field(min_length=1,max_length=200)
def summary(row):return {'id':row.id,'manifest':row.manifest,'summary':row.result['summary'],'created_at':row.created_at.isoformat()}
def find(session,identity):
    row=session.get(SourceComparison,identity)
    if not row or row.manifest.get('comparison_kind')!='catalogue_changes':raise HTTPException(404,'Сравнение версий не найдено')
    return row
@router.post('',response_model=JobOut,status_code=202)
def start(values:ChangesIn,session:SessionDep):
    left=session.get(DatasetVersion,values.left_dataset_id);right=session.get(DatasetVersion,values.right_dataset_id)
    if not left or not right or left.id==right.id or left.project_id!=values.project_id or right.project_id!=values.project_id or left.source_id!=right.source_id:raise ValueError('Нужны две разные версии одного источника в этом проекте')
    from .main import job_dict
    return job_dict(enqueue('catalogue_changes',values.model_dump(),values.project_id))
@router.get('')
def history(project_id:str,session:SessionDep):
    return [summary(r) for r in session.scalars(select(SourceComparison).where(SourceComparison.project_id==project_id,SourceComparison.manifest['comparison_kind'].astext=='catalogue_changes').order_by(SourceComparison.created_at.desc()).limit(50))]
@router.get('/{identity}')
def detail(identity:str,session:SessionDep,kind:str=Query(default='added',pattern='^(added|changed|possibly_missing)$'),offset:int=Query(default=0,ge=0),limit:int=Query(default=50,ge=1,le=100)):
    row=find(session,identity);records=row.result[kind]
    return {**summary(row),'kind':kind,'records':records[offset:offset+limit],'offset':offset,'total':len(records),'next_offset':offset+limit if offset+limit<len(records) else None}
@router.get('/{identity}/export')
def export(identity:str,session:SessionDep):
    row=find(session,identity)
    return JSONResponse({**summary(row),'result':row.result},headers={'Content-Disposition':f'attachment; filename="catalogue-changes-{identity}.json"'})
