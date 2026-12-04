"""Bounded unattended retries based on actual recoverable layer failures."""
from datetime import timedelta


def needs_retry(job):
    if job.state=='failed':return True
    def failed(value):
        if not isinstance(value,dict):return False
        if value.get('state') in ('failed','waiting_retry') or value.get('status') in ('unavailable','source_unavailable','stale','rejected'):return True
        return any(failed(item) for key in ('attempts','automatic_table_refresh') for item in value.get(key,[]) if isinstance(item,dict))
    return any(failed(value) for name,value in (job.result or {}).get('layers',{}).items()
               if name not in ('measured_footfall','browser'))


def retry_interval(job):
    if not needs_retry(job):return timedelta(hours=6)
    # Back off consecutive failures; do not hammer unavailable providers.
    streak=max(0,min(4,int((job.config or {}).get('automatic_retry_streak',0))))
    return timedelta(minutes=min(360,30*2**streak))


def reusable(job,project_revision,candidate_id,candidate_revision,at):
    config=job.config or {}
    same=(config.get('project_revision')==project_revision
          and config.get('candidate_id')==candidate_id
          and config.get('candidate_revision')==candidate_revision)
    return same and at-(job.updated_at or job.created_at)<retry_interval(job)


def business_retry(job,jobs,signature,at):
    """Input changes release a failure; unchanged failures back off, cancellation holds."""
    if not job or (job.config or {}).get('signature')!=signature:return True,None
    if job.state=='cancelled':return False,None
    if job.state!='failed':return True,None
    failures=sum(j.state=='failed' and (j.config or {}).get('signature')==signature
                 and (j.config or {}).get('horizon_years')==(job.config or {}).get('horizon_years') for j in jobs)
    delay=timedelta(minutes=min(60,5*2**max(0,min(4,failures-1))))
    retry_at=(job.updated_at or job.created_at)+delay
    return at>=retry_at,retry_at
