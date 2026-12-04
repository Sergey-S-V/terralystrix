"""Conservative reversible POI identity and active-observation field enrichment."""
import copy
import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher
from urllib.parse import urlsplit

from fastapi import APIRouter,HTTPException
from geoalchemy2.shape import from_shape
from pyproj import Transformer
from shapely.geometry import Point
from shapely.strtree import STRtree
from sqlalchemy import select,text,update

from . import models as m
from .db import Session,transaction
from .mvp import classify_poi
from .yandex_browser import canonical_business_id

VERSION='conservative-identity-enrichment/1'
MAX_RECORDS=50000
router=APIRouter(prefix='/api/catalogue',tags=['Canonical object identity'])
IDENTITY_EDITS={'name','address','lon','lat'}
EXTRA_FIELDS=('address','phone','website','opening_hours','description','wheelchair','operator','brand')
GENERIC={'магазин','продукты','кафе','ресторан','аптека','pharmacy','cafe','shop','пунктвыдачи','пунктвыдачизаказов','пвз'}

def normalized(value):
    return re.sub(r'[^a-zа-я0-9]+','',unicodedata.normalize('NFKC',str(value or '')).casefold().replace('ё','е'))

def tags(row):return row.get('categories_raw') or row.get('rawtags') or {}

def identity_name(row):
    value=str(row.get('name') or '').casefold().replace('ё','е')
    value=re.sub(r'пункт\s+выдачи(?:\s+заказов)?|\bпвз\b','',value)
    value=re.sub(r'вайлдберриз|wildberries(?:\.ru)?','wildberries',value)
    value=re.sub(r'озон|ozon(?:\.ru)?','ozon',value)
    value=re.sub(r'yandex|яндекс','yandex',value)
    value=re.sub(r'маркет|market','market',value)
    if normalized(value) in GENERIC or not normalized(value):
        value=tags(row).get('brand') or tags(row).get('operator') or value
    return normalized(value)

def kind(row):
    native=classify_poi(row.get('name',''),tags(row))['category']
    if native:return native
    t=tags(row)
    for key in ('amenity','shop','office'):
        if t.get(key):return key+':'+str(t[key]).casefold()
    return None

def address_key(value):
    """Compare street/house/corpus, not different administrative locality labels."""
    if not value:return None
    value=str(value).casefold().replace('ё','е')
    value=re.split(r',?\s*(?:этаж|остановка|вход расположен|ориентир|подъезд)',value)[0]
    corpus=re.search(r'(?:корп(?:ус)?\.?|\bк\.)\s*(\d+[а-я]?)',value)
    value=re.sub(r'(?:корп(?:ус)?\.?|\bк\.)\s*\d+[а-я]?','',value)
    segments=[s.strip() for s in value.split(',') if s.strip()]
    house=None;street=None
    for index,segment in enumerate(segments):
        match=re.fullmatch(r'(?:д(?:ом)?\.?\s*)?(\d+[а-я]?(?:/\d+[а-я]?)?)',segment)
        if match and index:
            house=match.group(1);street=segments[index-1];break
    if house is None:
        match=re.search(r'\s+(?:д(?:ом)?\.?\s*)?(\d+[а-я]?(?:/\d+[а-я]?)?)\s*$',value)
        if not match:return None
        house=match.group(1);street=value[:match.start()].split(',')[-1].strip()
    types={'ул':'улица','улица':'улица','проспект':'проспект','пр-т':'проспект','ш':'шоссе','шоссе':'шоссе','пер':'переулок','переулок':'переулок','б-р':'бульвар','бульвар':'бульвар'}
    token=re.search(r'(?<!\w)(улица|ул\.?|проспект|пр-т|шоссе|ш\.|переулок|пер\.?|б-р|бульвар)(?!\w)',street)
    street_type=types.get(token.group().rstrip('.')) if token else None
    if token:street=street[token.end():].strip() or street[:token.start()].strip()
    if not normalized(street):return None
    return normalized(street),house,corpus.group(1) if corpus else '',street_type

def same_address(a,b):
    return bool(a and b and a[:3]==b[:3] and (not a[3] or not b[3] or a[3]==b[3]))

def phones(row):
    result=set()
    for part in re.split(r'[;,]',str(row.get('phone') or '')):
        digits=re.sub(r'\D','',part)
        if len(digits)==11 and digits.startswith('8'):digits='7'+digits[1:]
        if 10<=len(digits)<=15:result.add(digits)
    return result

def references(row):
    result=set()
    for key in ('source_url','website'):
        value=row.get(key)
        if isinstance(value,str):
            ident=canonical_business_id(re.sub(r'^http:','https:',value))
            if ident:result.add(ident)
    return result

def unit(value):
    return normalized(re.search(r'(?:офис|помещение|подъезд|секция)\s*[.№]?\s*([\w/-]+)',str(value or '').casefold()).group(1)) if re.search(r'(?:офис|помещение|подъезд|секция)\s*[.№]?\s*([\w/-]+)',str(value or '').casefold()) else None

def assess(a,b,distance_m):
    """A high-confidence rule needs independent signals and no contradictions."""
    ka,kb=kind(a),kind(b);na,nb=identity_name(a),identity_name(b)
    similarity=SequenceMatcher(None,na,nb).ratio() if na and nb else 0
    shared=references(a)&references(b)
    possible=distance_m<=40 and (similarity>=.85 or bool(shared))
    result={'possible':possible,'confident':False,'distance_m':round(distance_m,2),'rule':None}
    if not possible:return result
    if ka and kb and ka!=kb:return {**result,'reason':'different_business_types'}
    ba=classify_poi(a.get('name',''),tags(a))['brand'];bb=classify_poi(b.get('name',''),tags(b))['brand']
    if ba and bb and ba!=bb:return {**result,'possible':False,'reason':'different_brands'}
    aa,ab=address_key(a.get('address')),address_key(b.get('address'))
    if aa and ab and not same_address(aa,ab):return {**result,'reason':'different_addresses'}
    ua,ub=unit(a.get('address')),unit(b.get('address'))
    if ua and ub and ua!=ub:return {**result,'reason':'different_units'}
    pa,pb=phones(a),phones(b)
    if pa and pb and not pa&pb:return {**result,'reason':'different_phones'}
    if shared and distance_m<=30:
        return {**result,'confident':True,'rule':'shared_yandex_card_reference','reference':sorted(shared)[0]}
    if a.get('address') and b.get('address') and (not aa or not ab):return {**result,'reason':'uncomparable_addresses'}
    if not ka or not kb or ka!=kb or na!=nb:return {**result,'reason':'insufficient_identity'}
    if na in GENERIC or not na:
        if pa&pb and same_address(aa,ab) and distance_m<=25:
            return {**result,'confident':True,'rule':'same_type_address_phone'}
        return {**result,'reason':'generic_name'}
    if distance_m<=10:return {**result,'confident':True,'rule':'exact_name_type_within_10m'}
    if distance_m<=25 and same_address(aa,ab):return {**result,'confident':True,'rule':'exact_name_type_address_within_25m'}
    return {**result,'reason':'insufficient_identity'}

def lock_project(session,pid):
    session.execute(text('SELECT pg_advisory_xact_lock(hashtext(:key))'),{'key':'catalogue_identity:'+pid})

def lock_place(session,place_id):
    pid=session.scalar(select(m.CanonicalPlace.project_id).where(m.CanonicalPlace.id==place_id))
    if pid:lock_project(session,pid)

def merge_mode(entry):
    for action in reversed(entry.audit or []):
        if action['action'] in ('auto_merge','merge'):return 'auto' if action['action']=='auto_merge' else 'manual'
    return 'manual'

def split_links(session,entry,secondary):
    source,_,external=secondary.source_key.split(':',2)
    ids=select(m.SourceObservation.id).join(m.DatasetVersion,m.DatasetVersion.id==m.SourceObservation.dataset_id).where(m.DatasetVersion.project_id==secondary.project_id,m.SourceObservation.source_id==source,m.SourceObservation.external_id==external)
    session.execute(update(m.PlaceLink).where(m.PlaceLink.observation_id.in_(ids)).values(place_id=secondary.id))

def compose(root,observations,members,owner_corrections=None):
    """Primary values win; missing values filled; disagreements never discarded."""
    own_source,_,own_id=root.source_key.split(':',2)
    ordered=sorted(observations,key=lambda o:(not(o.source_id==own_source and o.external_id==own_id),o.source_id,o.external_id))
    if not ordered:return None
    base=copy.deepcopy(ordered[0].fields)
    if len(ordered)==1 and not members and ordered[0].source_id==own_source and ordered[0].external_id==own_id:
        return base  # Single-provider records need no redundant derived journal.
    chosen={k:ordered[0] for k,v in base.items() if v not in (None,'',[],{})}
    manual_chosen={}
    for obs in ordered[1:]:
        for key in EXTRA_FIELDS:
            corrections=(owner_corrections or {}).get(obs.id,{})
            value=corrections.get('values',{}).get(key,obs.fields.get(key))
            if base.get(key) in (None,'',[],{}) and value not in (None,'',[],{}):
                base[key]=value;chosen[key]=obs
                if key in corrections.get('values',{}):manual_chosen[key]={'source_id':'manual','rule':'manual_secondary','place_id':corrections['place_id']}
        if isinstance(base.get('categories_raw'),dict):
            for key,value in tags(obs.fields).items():
                if key not in base['categories_raw']:base['categories_raw'][key]=value;chosen['categories_raw.'+key]=obs
    def origin(obs):return {'source_id':obs.source_id,'external_id':obs.external_id,'observation_id':obs.id,'observed_at':obs.fields.get('observed_at')}
    base['primary_source_id']=ordered[0].source_id
    base['source_ids']=sorted({o.source_id for o in ordered})
    base['sources']=[{**origin(o),'dataset_id':o.dataset_id,'source_url':o.fields.get('source_url')} for o in ordered]
    base['field_sources']={**{key:origin(obs) for key,obs in chosen.items()},**manual_chosen}
    conflicts={}
    for key in ('name','address','phone','website','opening_hours','description','lon','lat','provider_category'):
        values=[{**origin(o),'value':o.fields[key]} for o in ordered if o.fields.get(key) not in (None,'')]
        for o in ordered:
            corrections=(owner_corrections or {}).get(o.id,{})
            if key in corrections.get('values',{}):values.append({'source_id':'manual','place_id':corrections['place_id'],'value':corrections['values'][key]})
        if len({json.dumps(v['value'],sort_keys=True) for v in values})>1:conflicts[key]=values
    base['field_conflicts']=conflicts
    base['merged_members']=members
    base['identity_version']=VERSION
    return base

def selection_signature(fields):
    return {'values':{k:v for k,v in fields.items() if k not in ('sources','field_sources','field_conflicts')},
            'origins':{k:{a:b for a,b in v.items() if a!='observation_id'} for k,v in fields.get('field_sources',{}).items()}}

def reconcile_project(session,pid,*,auto=True):
    lock_project(session,pid)
    project=session.get(m.Project,pid)
    if not project:raise HTTPException(404,'Проект не найден')
    session.flush()
    places={p.id:p for p in session.scalars(select(m.CanonicalPlace).where(m.CanonicalPlace.project_id==pid))}
    by_key={p.source_key:p for p in places.values()}
    entries=session.scalars(select(m.PlaceMerge).where(m.PlaceMerge.secondary_id.in_(list(places)))).all() if places else []
    aliases={e.secondary_id:e.primary_id for e in entries if e.active}
    rows=session.execute(select(m.SourceObservation,m.PlaceLink.place_id).join(m.PlaceLink,m.PlaceLink.observation_id==m.SourceObservation.id).join(m.DatasetVersion,m.DatasetVersion.id==m.SourceObservation.dataset_id).where(m.DatasetVersion.project_id==pid,m.DatasetVersion.active.is_(True)).limit(MAX_RECORDS+1)).all()
    if len(rows)>MAX_RECORDS:return {'status':'budget_limited','auto_merged':0,'reason':'More than 50000 observations; identities unchanged'}
    observations=defaultdict(list);records=[];owners={}
    for obs,root_id in rows:
        owner=by_key.get(f'{obs.source_id}:{pid}:{obs.external_id}')
        if not owner:continue
        owners[obs.id]=owner.id;observations[root_id].append(obs)
        if obs.source_id in ('osm','yandex_browser'):
            records.append({'owner_id':owner.id,'root_id':root_id,'source_id':obs.source_id,'fields':obs.fields})
    changed=[];suggestions=[]
    if auto and records:
        projector=Transformer.from_crs(4326,project.analysis_crs,always_xy=True)
        points=[Point(*projector.transform(r['fields']['lon'],r['fields']['lat'])) for r in records]
        tree=STRtree(points);edges={}
        member_ids=defaultdict(set)
        for owner in places.values():member_ids[aliases.get(owner.id,owner.id)].add(owner.id)
        blocked=[{e.primary_id,e.secondary_id} for e in entries if not e.active and e.audit and e.audit[-1]['action']=='unmerge']
        for i,a in enumerate(records):
            if a['source_id']!='yandex_browser' and not references(a['fields']):continue
            for position in tree.query(points[i].buffer(40)):
                j=int(position);b=records[j]
                if j==i or a['root_id']==b['root_id']:continue
                pair=tuple(sorted((a['root_id'],b['root_id'])))
                evidence=assess(a['fields'],b['fields'],points[i].distance(points[j]))
                if not evidence['possible']:continue
                if any(pair_block&member_ids[pair[0]] and pair_block&member_ids[pair[1]] for pair_block in blocked):continue
                root_a,root_b=places[a['root_id']],places[b['root_id']]
                if IDENTITY_EDITS&set(root_a.overrides or {}) or IDENTITY_EDITS&set(root_b.overrides or {}) or (root_a.overrides and root_b.overrides):
                    evidence.update(confident=False,reason='manual_identity_protected')
                children_a=any(e.active and e.primary_id==root_a.id for e in entries)
                children_b=any(e.active and e.primary_id==root_b.id for e in entries)
                if (children_a and children_b) or (children_a and root_b.overrides) or (children_b and root_a.overrides):
                    evidence.update(confident=False,reason='existing_clusters_require_review')
                sources_a={o.source_id for o in observations[a['root_id']]};sources_b={o.source_id for o in observations[b['root_id']]}
                if sources_a&sources_b and evidence.get('rule')!='shared_yandex_card_reference':
                    evidence.update(confident=False,reason='distinct_ids_same_provider')
                ya_ids={o.external_id for root in (a['root_id'],b['root_id']) for o in observations[root] if o.source_id=='yandex_browser'}
                if len(ya_ids)>1:evidence.update(confident=False,reason='distinct_yandex_ids')
                prior=edges.get(pair)
                if not prior or (evidence['confident'], -evidence['distance_m'])>(prior['confident'],-prior['distance_m']):edges[pair]=evidence
        neighbours=defaultdict(set)
        for a,b in edges:neighbours[a].add(b);neighbours[b].add(a)
        for (a,b),evidence in sorted(edges.items()):
            if len(neighbours[a])!=1 or len(neighbours[b])!=1:evidence={**evidence,'confident':False,'reason':'ambiguous_neighbours'}
            pa,pb=places[a],places[b]
            if not evidence['confident']:
                if len(suggestions)<100:suggestions.append({'left_id':a,'right_id':b,'left_name':pa.name,'right_name':pb.name,**evidence})
                continue
            primary,secondary=sorted((pa,pb),key=lambda p:(not any(e.active and e.primary_id==p.id for e in entries),not bool(p.overrides),not p.source_key.startswith('osm:'),p.id))
            entry=next((e for e in entries if e.secondary_id==secondary.id),None)
            if entry is None:entry=m.PlaceMerge(primary_id=primary.id,secondary_id=secondary.id,audit=[]);session.add(entry);entries.append(entry)
            entry.primary_id=primary.id;entry.active=True
            entry.audit=[*(entry.audit or []),{'action':'auto_merge','at':m.now().isoformat(),'algorithm':VERSION,**evidence}]
            session.execute(update(m.PlaceLink).where(m.PlaceLink.place_id==secondary.id).values(place_id=primary.id))
            observations[primary.id].extend(observations.pop(secondary.id,[]))
            primary.revision+=1;secondary.revision+=1
            changed.append({'primary_id':primary.id,'secondary_id':secondary.id,'name':primary.name,**evidence})
    enriched=0
    for root_id,group in observations.items():
        root=places[root_id]
        members=[{'id':e.secondary_id,'source_id':places[e.secondary_id].source_key.split(':',1)[0],'name':places[e.secondary_id].name,'rule':merge_mode(e)} for e in entries if e.active and e.primary_id==root_id]
        corrections={o.id:{'values':places[owners[o.id]].overrides,'place_id':owners[o.id]} for o in group if places[owners[o.id]].overrides}
        value=compose(root,group,members,corrections)
        if value is not None and value!=root.fields:
            audit_changed=selection_signature(value)!=selection_signature(root.fields)
            root.fields=value;effective={**value,**root.overrides};root.name=effective['name'];root.categories=effective['categories'];root.point=from_shape(Point(effective['lon'],effective['lat']),srid=4326);root.revision+=1
            if members:enriched+=1
            if audit_changed:session.add(m.FieldChoice(place_id=root.id,observation_id=None,fields={'field_sources':value.get('field_sources',{}),'field_conflicts':value.get('field_conflicts',{}),'members':members},rule='active_source_enrichment'))
    session.flush()
    versions=sorted(session.scalars(select(m.DatasetVersion.id).where(m.DatasetVersion.project_id==pid,m.DatasetVersion.active.is_(True))))
    signature={'versions':versions,'automatic_matching':auto,'merges':sorted((e.primary_id,e.secondary_id,e.active) for e in entries),'overrides':sorted((p.id,p.overrides) for p in places.values() if p.overrides)}
    fingerprint=hashlib.sha256(json.dumps(signature,sort_keys=True).encode()).hexdigest()
    previous=session.scalar(select(m.SourceComparison).where(m.SourceComparison.project_id==pid,m.SourceComparison.manifest['comparison_kind'].astext=='automatic_identity').order_by(m.SourceComparison.created_at.desc()))
    summary={'auto_merged':len(changed),'enriched_objects':enriched,'possible_duplicates':len(suggestions),'active_canonical_objects':len(observations),'source_observations':len(rows)}
    if not previous or previous.manifest.get('fingerprint')!=fingerprint:
        previous=m.SourceComparison(project_id=pid,manifest={'comparison_kind':'automatic_identity','algorithm_version':VERSION,'fingerprint':fingerprint,'datasets':versions,'project_revision':project.revision},result={'summary':summary,'merges':changed,'suggestions':suggestions});session.add(previous);session.flush()
    return {'id':previous.id,'status':'processed',**summary}

@router.post('/reconcile')
def reconcile(project_id:str):
    with transaction() as session:return reconcile_project(session,project_id)

@router.get('/duplicates')
def status(project_id:str):
    with Session() as session:
        if not session.get(m.Project,project_id):raise HTTPException(404,'Проект не найден')
        latest=session.scalar(select(m.SourceComparison).where(m.SourceComparison.project_id==project_id,m.SourceComparison.manifest['comparison_kind'].astext=='automatic_identity').order_by(m.SourceComparison.created_at.desc()))
        merges=session.scalars(select(m.PlaceMerge).join(m.CanonicalPlace,m.CanonicalPlace.id==m.PlaceMerge.primary_id).where(m.CanonicalPlace.project_id==project_id,m.PlaceMerge.active.is_(True))).all()
        return {'algorithm':VERSION,'active_auto_merges':sum(merge_mode(e)=='auto' for e in merges),'latest':{'id':latest.id,'summary':latest.result['summary'],'suggestions':latest.result['suggestions'],'created_at':latest.created_at.isoformat()} if latest else None}
