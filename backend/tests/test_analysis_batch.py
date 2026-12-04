from app.analysis_batch import fingerprint

def test_completed_candidate_reuse_requires_same_input_versions():
    manifest={'created_at':'first','parameters':{'request_key':'one','radius_m':500},'project_revision':1,'dataset_versions':['one'],'manual_revision':'a','own_network_date':'2026-10-10'}
    candidate={'id':'control','geometry_revision':1,'premises':{'rent_rub':1}}
    value=fingerprint(manifest,candidate)
    assert fingerprint({**manifest,'created_at':'later','parameters':{**manifest['parameters'],'request_key':'two'}},candidate)==value
    assert fingerprint({**manifest,'dataset_versions':['two']},candidate)!=value
    assert fingerprint(manifest,{**candidate,'geometry_revision':2})!=value
    assert fingerprint({**manifest,'manual_revision':'b'},candidate)!=value
