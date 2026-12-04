from typing import Annotated
from fastapi import APIRouter,Depends,HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from .db import get_session
from . import models as m,schemas as s
from .jobs import enqueue

router=APIRouter(prefix='/api/source-comparisons')
SessionDep=Annotated[Session,Depends(get_session)]

@router.post('',response_model=s.JobOut,status_code=202)
def start(values:s.SourceComparisonIn,session:SessionDep):
 datasets=[session.get(m.DatasetVersion,x) for x in (values.left_dataset_id,values.right_dataset_id)]
 if any(d is None or d.project_id!=values.project_id or d.status!='published' for d in datasets):raise ValueError('Нужны опубликованные версии одного проекта')
 if datasets[0].id==datasets[1].id:raise ValueError('Выберите две разные версии')
 from .main import job_dict
 return job_dict(enqueue('source_compare',values.model_dump(),values.project_id))

@router.get('',response_model=list[s.SourceComparisonOut])
def history(project_id:str,session:SessionDep):
 rows=session.scalars(select(m.SourceComparison).where(m.SourceComparison.project_id==project_id,m.SourceComparison.manifest['comparison_kind'].astext.is_(None)).order_by(m.SourceComparison.created_at.desc()).limit(50))
 return [{'id':r.id,'manifest':r.manifest,'summary':r.result['summary'],'created_at':r.created_at.isoformat()} for r in rows]

@router.get('/{comparison_id}')
def detail(comparison_id:str,session:SessionDep,offset:int=0,limit:int=50,kind:str|None=None):
 if offset<0 or not 1<=limit<=100:raise ValueError('Некорректная страница')
 row=session.get(m.SourceComparison,comparison_id)
 if not row or row.manifest.get('comparison_kind'):raise HTTPException(404,'Сравнение не найдено')
 rows=row.result['rows']
 if kind:rows=[r for r in rows if r['kind']==kind]
 return {'id':row.id,'manifest':row.manifest,'summary':row.result['summary'],'limitations':row.result['limitations'],'total':len(rows),'offset':offset,'rows':rows[offset:offset+limit]}

@router.get('/{comparison_id}/snapshot.json')
def export(comparison_id:str,session:SessionDep):
 row=session.get(m.SourceComparison,comparison_id)
 if not row:raise HTTPException(404,'Сравнение не найдено')
 return JSONResponse({'id':row.id,'manifest':row.manifest,'result':row.result},headers={'Content-Disposition':f'attachment; filename="comparison-{row.id}.json"'})
