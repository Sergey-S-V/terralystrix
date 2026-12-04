import pytest
from app.route_matrices import normalize_matrix
from app.adapters import AdapterError
from app.schemas import RouteMatrixIn

def test_units_direction_zero_and_unreachable_remain_distinct():
    response={'units':'kilometers','sources_to_targets':[
        [{'from_index':0,'to_index':0,'time':0,'distance':0},{'from_index':0,'to_index':1,'time':10,'distance':.1}],
        [{'from_index':1,'to_index':0,'time':None,'distance':None},{'from_index':1,'to_index':1,'time':0,'distance':0}]]}
    cells=normalize_matrix(response,2,2)
    assert cells[0][0]['reachable'] and cells[0][0]['seconds']==0
    assert cells[0][1]['seconds']==10 and cells[0][1]['meters']==100
    assert not cells[1][0]['reachable'] and cells[1][0]['seconds'] is None
    with pytest.raises(AdapterError):normalize_matrix({**response,'units':'miles'},2,2)

def test_incomplete_duplicate_or_nonfinite_engine_cells_are_rejected():
    cell={'from_index':0,'to_index':0,'time':10,'distance':.1}
    for cells,n in (([cell,cell],1),([cell],2),([{**cell,'time':float('nan')}],1),([{**cell,'time':None}],1)):
        with pytest.raises(AdapterError):normalize_matrix({'units':'kilometers','sources_to_targets':cells},n,1)
    with pytest.raises(ValueError):RouteMatrixIn(project_id='a',source_ids=['a','a'],target_ids=['b'],request_key='k')
