import copy
import pytest
from app.scoring import score
from app.profile_schemas import ProfileConfiguration
def row(identity,people=4000,rent=100000):
    return {'candidate':{'id':identity,'premises':{'rent_rub':rent,'rent_unit':'total','rent_period':'month','area_m2':80}},'count':20,'nearest_m':100,'quality':{'catalogue_present':True,'coverage_fraction':1,'unavailable_categories':[]},'population':{'people':people,'valid_coverage_fraction':1}}
def configuration():
    return {'categories':['retail'],'factors':[{'factor_id':'population','weight':.6,'direction':'higher','min_value':0,'max_value':5000,'critical':True},{'factor_id':'monthly_rent','weight':.4,'direction':'lower','min_value':0,'max_value':200000,'critical':False}]}
def test_fixed_thresholds_order_extreme_and_contributions():
    config=configuration();rows=[row('a'),row('b',2000,50000)]
    before={r['candidate_id']:r for r in score(rows,config)}
    assert before['a']['score']==pytest.approx(68) and before['a']['rank']==1
    assert before['a']['score']==pytest.approx(sum(f['contribution'] for f in before['a']['factors']))
    after={r['candidate_id']:r for r in score(rows[::-1]+[row('extra',100000,150000)],config)}
    assert before['a']['score']==after['a']['score'] and before['b']['score']==after['b']['score']
def test_missing_negative_factor_never_creates_a_silent_comparable_final_score():
    config=configuration();values=score([row('a'),row('b',3000,None)],config)
    assert all(r['rank'] is None for r in values)
    assert all(r['common_weight_coverage']==.6 for r in values)
    assert all(not next(f for f in r['factors'] if f['id']=='monthly_rent')['included_in_comparison'] for r in values)
    assert all(r['status']=='insufficient_coverage' for r in values)
    config['min_weight_coverage']=.5
    values=score([row('a'),row('b',3000,None)],config)
    assert all(r['status']=='preliminary' for r in values)
    assert values[0]['score']==pytest.approx(80)
    missing=score([row('a'),row('b',None)],config)
    assert missing[1]['status']=='blocked' and missing[1]['score'] is None
def test_invalid_weights_unknown_factor_and_fixed_thresholds_rejected():
    config=configuration();config['factors'][0]['weight']=.9
    with pytest.raises(ValueError):ProfileConfiguration.model_validate(config)
    config=configuration();config['factors'][0]['factor_id']='predicted_revenue'
    with pytest.raises(ValueError):ProfileConfiguration.model_validate(config)
    config=configuration();config['factors'][0]['max_value']=0
    with pytest.raises(ValueError):ProfileConfiguration.model_validate(config)
