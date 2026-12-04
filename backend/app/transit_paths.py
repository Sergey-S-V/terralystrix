"""Bounded timetable options with explicit access costs; no realtime prediction."""
import bisect,math
from collections import defaultdict
from .research import _near_stops,_service_day,_service_active,_hhmm_seconds

def allowed(row,key):return row.get(key) in (None,'','0',0)

def walking_access(feed,point,radius,graph,*,reverse=False,request=None):
    near=_near_stops(feed,*point,radius);selected=near[:25]
    if not selected:return {},{'method':'road_graph','truncated':False,'considered_stops':0}
    if request is None:
        from .routing import graph_request
        request=graph_request
    location={'lon':point[0],'lat':point[1]};stops=[{'lon':feed['stops'][sid]['lon_num'],'lat':feed['stops'][sid]['lat_num']} for sid,_ in selected]
    matrix=request(graph,'sources_to_targets',{'sources':stops if reverse else [location],'targets':[location] if reverse else stops,'costing':'pedestrian','units':'kilometers','costing_options':{'pedestrian':{'walking_speed':5}}})['sources_to_targets']
    result={}
    for i,(sid,straight) in enumerate(selected):
        cell=matrix[i][0] if reverse else matrix[0][i]
        seconds,distance=cell.get('time'),cell.get('distance')
        if not isinstance(seconds,(int,float)) or not isinstance(distance,(int,float)) or not math.isfinite(seconds) or not math.isfinite(distance) or seconds<0 or distance<0 or distance*1000>radius:continue
        result[sid]={'seconds':seconds,'distance_m':distance*1000,'straight_distance_m':straight}
    return result,{'method':'road_graph','graph_id':graph.get('id',graph.get('graph_id')),'truncated':len(near)>25,'considered_stops':len(selected),'reachable_stops':len(result),'walking_speed_kmh':5}

def straight_access(feed,point,radius):
    return {sid:{'seconds':distance/(5/3.6),'distance_m':distance,'straight_distance_m':distance} for sid,distance in _near_stops(feed,*point,radius)}

def transfer_seconds(feed,stop,first,second,default):
    matches=[]
    for rule in feed.get('transfers',[]):
        if rule.get('from_stop_id')!=stop or rule.get('to_stop_id')!=stop:continue
        checks={'from_trip_id':first['trip_id'],'to_trip_id':second['trip_id'],'from_route_id':first['route_id'],'to_route_id':second['route_id']}
        if any(rule.get(key) and rule[key]!=value for key,value in checks.items()):continue
        score=sum((4 if 'trip' in key else 1) for key in checks if rule.get(key));matches.append((score,rule))
    if not matches:return default
    best=max(score for score,_ in matches);rules=[r for score,r in matches if score==best]
    if any(str(r.get('transfer_type')) in ('3','4','5') for r in rules):return None
    return max(default,*(int(r.get('min_transfer_time') or 0) for r in rules))

def timetable_options(feed,service_date,start_hhmm,origins,destinations=None,*,transfer_buffer=120,limit=20):
    day=_service_day(service_date);start=_hhmm_seconds(start_hhmm);end=start+3*3600
    schedule=defaultdict(list);active={}
    for row in feed['stop_times']:
        trip=feed['trips'][row['trip_id']]
        service=trip['service_id']
        if service not in active:active[service]=_service_active(feed,service,day)
        if active[service]:schedule[row['trip_id']].append(row)
    events=defaultdict(list)
    for tid,rows in schedule.items():
        rows.sort(key=lambda r:(r['sequence_num'],r['arrival_seconds']))
        for index,row in enumerate(rows):
            if allowed(row,'pickup_type') and start<=row['departure_seconds']<=end:events[row['stop_id']].append((row['departure_seconds'],tid,index))
    for rows in events.values():rows.sort()
    departures=[]
    for stop,access in origins.items():
        for departure,tid,index in events.get(stop,[]):
            if departure<start+access['seconds']:continue
            trip=feed['trips'][tid];route=feed['routes'][trip['route_id']]
            departures.append({'trip_id':tid,'route_id':trip['route_id'],'route_name':route.get('route_short_name') or route.get('route_long_name') or trip['route_id'],'direction':trip.get('trip_headsign',''),'stop_id':stop,'stop_name':feed['stops'][stop].get('stop_name',stop),'departure_seconds':departure,'departure_time':f'{departure//3600:02d}:{departure%3600//60:02d}',**access,'distance_m':access['distance_m'],'timezone':feed['timezone'],'index':index})
    departures.sort(key=lambda r:(r['departure_seconds'],r['seconds'],r['trip_id']))
    boarding=departures[:100];journeys=[];examined=0;truncated=len(departures)>100
    def leg(tid,first,last):
        trip=feed['trips'][tid];route=feed['routes'][trip['route_id']]
        return {'trip_id':tid,'route_id':trip['route_id'],'route_name':route.get('route_short_name') or trip['route_id'],'origin_stop_id':first['stop_id'],'destination_stop_id':last['stop_id'],'departure_seconds':first['departure_seconds'],'arrival_seconds':last['arrival_seconds']}
    def finish(board,legs,last):
        access=origins[board['stop_id']];egress=destinations[last['stop_id']]
        arrival=last['arrival_seconds']+egress['seconds']
        journeys.append({**legs[0],'destination_stop_id':last['stop_id'],'arrival_seconds':last['arrival_seconds'],'arrival_at_location_seconds':arrival,'total_seconds':arrival-start,'access_seconds':access['seconds'],'egress_seconds':egress['seconds'],'transfers':len(legs)-1,'direct_only':len(legs)==1,'legs':legs,'timezone':feed['timezone']})
    if destinations:
        for board in boarding:
            rows=schedule[board['trip_id']];first=rows[board['index']]
            for last in rows[board['index']+1:]:
                if last['sequence_num']<=first['sequence_num'] or last['arrival_seconds']<board['departure_seconds'] or last['arrival_seconds']>end or not allowed(last,'drop_off_type'):continue
                if last['stop_id'] in destinations:finish(board,[leg(board['trip_id'],first,last)],last)
                stop=last['stop_id'];connections=events.get(stop,[])
                at=bisect.bisect_left(connections,(last['arrival_seconds'],))
                if len(connections)-at>30:truncated=True
                for departure,tid,index in connections[at:at+30]:
                    if tid==board['trip_id'] or departure-last['arrival_seconds']>3600:continue
                    examined+=1
                    if examined>10000:truncated=True;break
                    buffer=transfer_seconds(feed,stop,feed['trips'][board['trip_id']],feed['trips'][tid],transfer_buffer)
                    if buffer is None or departure<last['arrival_seconds']+buffer:continue
                    for arrival in schedule[tid][index+1:]:
                        if arrival['sequence_num']<=schedule[tid][index]['sequence_num'] or arrival['arrival_seconds']<departure or arrival['arrival_seconds']>end or not allowed(arrival,'drop_off_type'):continue
                        if arrival['stop_id'] in destinations:
                            finish(board,[leg(board['trip_id'],first,last),leg(tid,schedule[tid][index],arrival)],arrival)
                            break
                if examined>10000:break
            if examined>10000:break
    unique={}
    for journey in journeys:
        key=tuple((r['trip_id'],r['origin_stop_id'],r['destination_stop_id'],r['departure_seconds']) for r in journey['legs'])
        unique[key]=journey
    journeys=sorted(unique.values(),key=lambda r:(r['arrival_at_location_seconds'],r['transfers'],r['departure_seconds']))[:limit]
    for row in boarding:row.pop('index',None)
    return {'departures':boarding,'journeys':journeys if destinations is not None else None,'search_truncated':truncated,'search_window_hours':3,'transfer_buffer_seconds':transfer_buffer,'transfer_scope':'same GTFS stop only; maximum one transfer'}
