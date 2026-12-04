import csv,io,json
from typing import Annotated
from fastapi import APIRouter,Depends,HTTPException
from fastapi.responses import Response,JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from .db import get_session
from .models import RouteMatrix,Candidate,JobRun
from .schemas import RouteMatrixIn,RouteMatrixOut,JobOut
from .jobs import enqueue
from .route_matrices import matrix_dict
router=APIRouter(prefix='/api/routing/matrices')
SessionDep=Annotated[Session,Depends(get_session)]
@router.post('',response_model=JobOut,status_code=202)
def start(values:RouteMatrixIn,session:SessionDep):
    ids=set(values.source_ids+values.target_ids)
    if len(session.scalars(select(Candidate.id).where(Candidate.project_id==values.project_id,Candidate.id.in_(ids))).all())!=len(ids):raise ValueError('Все точки матрицы должны принадлежать выбранному проекту')
    from .main import job_dict
    requested=values.model_dump()
    previous=session.scalar(select(JobRun).where(JobRun.request_key==values.request_key))
    if previous:
        original=previous.config.get('requested_config',{k:v for k,v in previous.config.items() if k in RouteMatrixIn.model_fields})
        if previous.kind!='route_matrix' or original!=requested:raise ValueError('Ключ уже использован с другими параметрами')
        return job_dict(previous)
    from .routing_registry import configured
    config={**requested,'graph_id':configured(values.project_id,session=session)['id'],'requested_config':requested}
    return job_dict(enqueue('route_matrix',config,values.project_id))
@router.get('',response_model=list[RouteMatrixOut])
def history(project_id:str,session:SessionDep):
    return [matrix_dict(session,r) for r in session.scalars(select(RouteMatrix).where(RouteMatrix.project_id==project_id).order_by(RouteMatrix.created_at.desc()).limit(20))]
@router.get('/{matrix_id}',response_model=RouteMatrixOut)
def detail(matrix_id:str,session:SessionDep):
    row=session.get(RouteMatrix,matrix_id)
    if not row:raise HTTPException(404,'Матрица не найдена')
    return matrix_dict(session,row)
@router.get('/{matrix_id}/export')
def export(matrix_id:str,session:SessionDep,format:str='json'):
    row=session.get(RouteMatrix,matrix_id)
    if not row:raise HTTPException(404,'Матрица не найдена')
    if format=='json':return JSONResponse({'id':row.id,'manifest':row.manifest,'result':row.result},headers={'Content-Disposition':f'attachment; filename="matrix-{row.id}.json"'})
    if format!='csv':raise ValueError('Формат: json или csv')
    from .imports import safe_csv
    stream=io.StringIO();writer=csv.writer(stream)
    writer.writerow(['source_id','source_name','target_id','target_name','seconds','meters','reachable','mode','graph_id','data_epoch','distance_limit_m'])
    for i,source in enumerate(row.manifest['sources']):
        for j,target in enumerate(row.manifest['targets']):
            cell=row.result['cells'][i][j]
            writer.writerow([safe_csv(v) for v in [source['id'],source['name'],target['id'],target['name'],cell['seconds'],cell['meters'],cell['reachable'],row.manifest['mode'],row.manifest['graph_version'],row.manifest['graph_manifest']['source'].get('data_epoch'),row.manifest['parameters'].get('max_distance_m')]])
    return Response('\ufeff'+stream.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="matrix-{row.id}.csv"'})
