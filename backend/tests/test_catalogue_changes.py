from app.catalogue_changes import differences

def test_observation_changes_ignore_collection_time_and_flag_id_duplicate():
    row={'external_id':'old','name':'Учебный магазин','lon':37.61,'lat':55.77,'categories':['retail'],'observed_at':'first','raw_ref':'first'}
    left=[row,{**row,'external_id':'missing','lon':37.62}]
    right=[{**row,'observed_at':'later','raw_ref':'later'},{**row,'external_id':'new-id','lon':37.61001}]
    result=differences(left,right,32637,False)
    assert result['summary']['unchanged_observations']==1 and result['summary']['changed_observations']==0
    assert result['added'][0]['status']=='possible_duplicate_or_id_change' and result['added'][0]['possible_previous_ids']==['old']
    assert result['possibly_missing'][0]['status']=='not_observed_in_incomplete_collection' and not result['possibly_missing'][0]['closed']
    changed=differences(left,[{**row,'phone':'new number'}],32637,True)
    assert changed['changed'][0]['changes']==[{'field':'phone','before':None,'after':'new number'}]
    assert changed['possibly_missing'][0]['status']=='possibly_missing' and not changed['possibly_missing'][0]['closed']
    assert differences(left,right,32637,False,lambda _:False) is None
