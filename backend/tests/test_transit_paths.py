from app.transit_paths import timetable_options,walking_access

def feed():
    def event(trip,stop,time,index,**extra):return {'trip_id':trip,'stop_id':stop,'arrival_seconds':time,'departure_seconds':time,'sequence_num':index,**extra}
    return {'timezone':'Europe/Moscow','stops':{s:{'lon_num':37.36+i*.001,'lat_num':55.60,'stop_name':s} for i,s in enumerate(['A','B','C'])},
            'routes':{'r1':{'route_short_name':'1'},'r2':{'route_short_name':'2'}},'trips':{'t1':{'trip_id':'t1','route_id':'r1','service_id':'s'},'t2':{'trip_id':'t2','route_id':'r2','service_id':'s'}},
            'calendar':{'s':{'start_date':'20260101','end_date':'20261231',**{d:'1' for d in ['monday','tuesday','wednesday','thursday','friday','saturday','sunday']}}},'calendar_dates':{},
            'stop_times':[event('t1','A',32460,1),event('t1','B',33000,2),event('t2','B',33180,1),event('t2','C',33600,2)]}

def access(seconds=30):return {'seconds':seconds,'distance_m':50,'straight_distance_m':40}

def test_walking_time_prevents_boarding_an_unreachable_departure():
    result=timetable_options(feed(),'2026-10-12','09:00',{'A':access(120)},{'C':access()})
    assert result['departures']==[] and result['journeys']==[]

def test_transfer_includes_access_egress_waiting_and_minimum_connection():
    result=timetable_options(feed(),'2026-10-12','09:00',{'A':access()},{'C':access(60)})
    journey=result['journeys'][0]
    assert journey['transfers']==1 and len(journey['legs'])==2
    assert journey['arrival_at_location_seconds']==33660 and journey['total_seconds']==1260
    assert journey['access_seconds']==30 and journey['egress_seconds']==60
    assert not timetable_options(feed(),'2026-10-12','09:00',{'A':access()},{'C':access()},transfer_buffer=240)['journeys']

def test_no_pickup_no_alighting_and_calendar_exceptions_are_respected():
    f=feed();f['stop_times'][0]['pickup_type']='1'
    assert not timetable_options(f,'2026-10-12','09:00',{'A':access()},{'C':access()})['departures']
    f=feed();f['stop_times'][-1]['drop_off_type']='1'
    assert not timetable_options(f,'2026-10-12','09:00',{'A':access()},{'C':access()})['journeys']
    f=feed();f['calendar_dates']={'s':{'2026-10-12':'2'}}
    assert not timetable_options(f,'2026-10-12','09:00',{'A':access()})['departures']

def test_explicit_transfer_prohibition_and_trip_specific_rule_win():
    f=feed();f['transfers']=[{'from_stop_id':'B','to_stop_id':'B','transfer_type':'3'}]
    assert not timetable_options(f,'2026-10-12','09:00',{'A':access()},{'C':access()})['journeys']
    f['transfers'].append({'from_stop_id':'B','to_stop_id':'B','from_trip_id':'t1','to_trip_id':'t2','transfer_type':'2','min_transfer_time':'120'})
    assert timetable_options(f,'2026-10-12','09:00',{'A':access()},{'C':access()})['journeys']

def test_direct_path_and_times_after_midnight_remain_service_day_times():
    f=feed()
    for row in f['stop_times']:row['arrival_seconds']+=54000;row['departure_seconds']+=54000
    result=timetable_options(f,'2026-10-12','23:50',{'A':access()},{'B':access()})
    assert result['journeys'][0]['transfers']==0 and result['journeys'][0]['arrival_seconds']>86400

def test_walking_matrix_rejects_unreachable_and_paths_beyond_radius():
    f=feed();calls=[]
    def request(graph,action,body):
        calls.append(body)
        return {'sources_to_targets':[[{'time':40,'distance':.05},{'time':None,'distance':None},{'time':700,'distance':.8}]]}
    result,quality=walking_access(f,(37.36,55.60),500,{'id':'synthetic-graph'},request=request)
    assert list(result)==['A'] and quality['graph_id']=='synthetic-graph'
    assert calls[0]['costing']=='pedestrian' and calls[0]['units']=='kilometers'
