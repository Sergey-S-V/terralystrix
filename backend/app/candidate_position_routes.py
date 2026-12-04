"""Map-only position edits preserve candidate fields and geometry history."""
from fastapi import APIRouter,HTTPException
from . import models as m
from .db import transaction
from .schemas import ConfirmedCoordinate,CandidateIn,Strict
from .projects import candidate_dict,save_candidate
router=APIRouter(prefix='/api/candidates',tags=['Map positions'])
class Position(ConfirmedCoordinate):
    project_id:str
    revision:int
    entrance:bool=False
class Undo(Strict):
    project_id:str
    revision:int

def current(session,identity,values):
    row=session.get(m.Candidate,identity)
    if row is None or row.project_id!=values.project_id or (row.properties or {}).get('deleted_at'):raise HTTPException(404,'Локация этого проекта не найдена')
    if row.revision!=values.revision:raise HTTPException(409,'Локация изменилась. Обновите карточку перед перемещением.')
    return row

def fields(session,row):
    return {k:v for k,v in candidate_dict(session,row).items() if k in CandidateIn.model_fields}

@router.patch('/{identity}/position')
def move(identity:str,values:Position):
    with transaction() as session:
        row=current(session,identity,values);payload=fields(session,row)
        if values.entrance:payload['entrance']={'lon':values.lon,'lat':values.lat}
        else:payload.update(lon=values.lon,lat=values.lat)
        row,_=save_candidate(session,session.get(m.Project,row.project_id),payload,row)
        result=candidate_dict(session,row)
    from .preparation import ensure
    ensure(row.project_id,row.id)
    return result

@router.post('/{identity}/undo-position')
def undo(identity:str,values:Undo):
    with transaction() as session:
        row=current(session,identity,values)
        previous=next((r for r in reversed(row.properties.get('geometry_history',[])) if (r['lon'],r['lat'],r.get('entrance'))!=(row.lon,row.lat,row.entrance)),None)
        if not previous:raise ValueError('Предыдущее положение локации не сохранено')
        payload=fields(session,row);payload.update(lon=previous['lon'],lat=previous['lat'],entrance=previous.get('entrance'))
        row,_=save_candidate(session,session.get(m.Project,row.project_id),payload,row)
        result=candidate_dict(session,row)
    from .preparation import ensure
    ensure(row.project_id,row.id)
    return result
