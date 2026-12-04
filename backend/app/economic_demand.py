"""Capacity-bounded scenario demand; units are explicit for every model family."""
import numpy as np


def captured_demand(local,comp,center,access,radius,outside):
    if not local:return 0.0
    points=np.array([(pt.x,pt.y) for pt,_ in local]);people=np.array([people for _,people in local],dtype=float)
    attraction=access*(100/np.maximum(100,np.linalg.norm(points-np.array([center.x,center.y]),axis=1)))**1.6
    others=np.zeros(len(points))
    if comp:
        competitors=np.array([(pt.x,pt.y) for pt in comp])
        # Bounded matrices for city-scale data; no unbounded origin×competitor allocation.
        for first in range(0,len(points),128):
            part=points[first:first+128];total=np.zeros(len(part))
            for start in range(0,len(competitors),512):
                distances=np.linalg.norm(part[:,None,:]-competitors[None,start:start+512,:],axis=2)
                total+=np.sum(np.where(distances<=radius*2,(100/np.maximum(100,distances))**1.6,0),axis=1)
            others[first:first+len(part)]=total
    return float(np.sum(people*attraction/(attraction+others+outside)))


def audience_share(profile,ages):
    target=profile['audience']
    if target in ('all','visitors','businesses','passengers'):return 1.0
    defaults={'adult':.8,'children':.2,'young':.15,'older':.25}
    if not ages:return defaults.get(target,1)
    labels={'adult':['От 18 до 25','От 25 до 35','От 35 до 45','От 45 до 55','От 55 до 65','От 65'],
            'young':['От 18 до 25','От 25 до 35'],'older':['От 55 до 65','От 65']}
    if target=='children':return max(0,min(1,1-sum(ages.get(k,0) for k in labels['adult'])/100))
    return max(0,min(1,sum(ages.get(k,0) for k in labels.get(target,[]))/100))


def monthly_volume(profile,demand,scenario,access,competitors):
    capacity=profile['capacity_month']
    if profile['model'] in ('occupancy','throughput'):
        # Occupancy/flow is an explicit scenario assumption, never a population-derived visitor count.
        utilisation=min(.95,max(.05,profile.get('occupancy',.5)*scenario['demand']*min(1.2,access)/(1+.08*competitors)))
        volume=capacity*utilisation
    else:volume=demand*profile['visits']*scenario['demand']
    return max(0,min(capacity,volume))
