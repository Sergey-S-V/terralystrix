import json
from copy import deepcopy
from app.business_payload import compact,expand


def test_compaction_preserves_zero_null_and_different_values_without_mutation():
    row={'score':0,'assumptions':{'check':200},'gaps':['Unknown'],'salary':{'value':None},'offers':[],'scenarios':{'base':{'profit_rub':0}}}
    result={'version':'synthetic','cells':[{'id':str(i),'categories':{'a':deepcopy(row),'b':{**deepcopy(row),'salary':{'value':10}}}} for i in range(40)]}
    original=deepcopy(result);packed=compact(result)
    assert result==original and expand(json.loads(json.dumps(packed)))==original
    assert len(json.dumps(packed))<len(json.dumps(result))
    assert compact(packed) is packed and expand(result) is result


def test_real_economic_result_round_trips_and_reduces_payload():
    from test_business_opportunities import fixture
    from app.business_opportunities import calculate
    result=calculate(fixture());packed=compact(result)
    assert expand(packed)==result
    assert len(json.dumps(packed))<len(json.dumps(result))*.6
