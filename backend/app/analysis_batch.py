"""Per-candidate immutable checkpoints; reuse only against identical frozen inputs."""
import hashlib,json
from sqlalchemy import select
from .db import transaction
from .models import JobRun,JobCheckpoint,now

def fingerprint(manifest,candidate):
    stable={k:v for k,v in manifest.items() if k not in ('created_at','scoring_algorithm','intersection_algorithm')}
    stable['parameters']={k:v for k,v in stable['parameters'].items() if k!='request_key'}
    # Imported JSON may contain nullable/non-string property keys.  Python's
    # JSON encoder cannot sort a mapping containing both None and str keys.
    def json_safe(value):
        if isinstance(value,dict):
            return {str(key):json_safe(item) for key,item in value.items()}
        if isinstance(value,(list,tuple)):
            return [json_safe(item) for item in value]
        if isinstance(value,set):
            return [json_safe(item) for item in sorted(value,key=lambda item:str(item))]
        return value
    payload=json_safe({'manifest':stable,'candidate':candidate})
    return hashlib.sha256(json.dumps(payload,sort_keys=True,default=str).encode()).hexdigest()

def cached(job_id,candidate_id,key):
    with transaction() as session:
        row=session.get(JobCheckpoint,(job_id,'analysis:'+candidate_id))
        return row.value.get('row') if row and row.value.get('input_hash')==key else None

def update(job_id,candidate_id,name,state,*,row=None,key=None,error=None):
    with transaction() as session:
        job=session.scalar(select(JobRun).where(JobRun.id==job_id).with_for_update())
        if job.cancel_requested:job.state='cancelled';return False
        statuses=dict(job.result.get('candidate_statuses',{}))
        statuses[candidate_id]={'name':name,'state':state,'error':error}
        job.result={**job.result,'candidate_statuses':statuses};job.updated_at=now()
        if row is not None:
            checkpoint=session.get(JobCheckpoint,(job_id,'analysis:'+candidate_id))
            value={'input_hash':key,'row':row}
            if checkpoint:checkpoint.value=value
            else:session.add(JobCheckpoint(job_id=job_id,step='analysis:'+candidate_id,value=value))
        return True
