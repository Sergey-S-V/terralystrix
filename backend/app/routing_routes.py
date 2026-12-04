from typing import Annotated
from fastapi import APIRouter,Depends,HTTPException
from pydantic import Field
from sqlalchemy.orm import Session
from shapely.geometry import shape
from .schemas import Strict
from .db import get_session,transaction
from .models import Project,AppSetting
from .routing_registry import entries,coverage
router=APIRouter(prefix='/api/routing')
SessionDep=Annotated[Session,Depends(get_session)]
class Choice(Strict):graph_id:str|None = Field(default=None,max_length=200)

@router.get('/graphs')
def graphs(project_id:str,session:SessionDep):
    project=session.get(Project,project_id)
    if not project:raise HTTPException(404,'Проект не найден')
    territory=shape(project.territory_geojson);saved=session.get(AppSetting,'routing:'+project_id)
    return {'selected_graph_id':saved.value.get('graph_id') if saved else None,'graphs':[{'id':r['id'],'name':r['registry_name'],'metric_crs':r['metric_crs'],'data_epoch':r['source'].get('data_epoch'),'bbox':r['bbox'],'covers_project':coverage(r).covers(territory),'engine_service':r['engine_service']} for r in entries() if coverage(r).intersects(territory)]}

@router.post('/graphs/selection')
def select_graph(project_id:str,values:Choice):
    with transaction() as session:
        if not session.get(Project,project_id):raise HTTPException(404,'Проект не найден')
        if values.graph_id:
            from .routing import graph_manifest
            graph_manifest(project_id,values.graph_id)
        key='routing:'+project_id;old=session.get(AppSetting,key)
        if old:old.value={'graph_id':values.graph_id,'version':old.value.get('version',0)+1}
        else:session.add(AppSetting(key=key,value={'graph_id':values.graph_id,'version':1}))
        from .notifications import stale_event
        stale_event(session,project_id)
        return {'project_id':project_id,'graph_id':values.graph_id,'saved':True}
