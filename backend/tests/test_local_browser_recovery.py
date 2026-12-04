import importlib.util,json
from pathlib import Path
import httpx,pytest

worker_path=Path(__file__).resolve().parents[2]/'infra/local_browser_worker.py'
spec=importlib.util.spec_from_file_location('local_browser_worker',worker_path)
if not worker_path.is_file() or spec is None or spec.loader is None:
    pytest.skip('infra/local_browser_worker.py доступен только в полном checkout', allow_module_level=True)
worker=importlib.util.module_from_spec(spec);spec.loader.exec_module(worker)

def receipt():return {'state':'pending','api':'http://localhost:8080/api','job_id':'test-job','project_id':'p','submission':{'token':'test-only','records':[]}}

def test_removed_job_receipt_is_discarded_after_reset(tmp_path):
    row=receipt();path=tmp_path/'receipt.json';worker.store_receipt(path,row)
    with httpx.Client(transport=httpx.MockTransport(lambda _:httpx.Response(404))) as client:
        result=worker.deliver(client,row['api'],path,row)
    saved=json.loads(path.read_text(encoding='utf-8'))
    assert result['state']=='cancelled' and saved['state']=='obsolete'
    assert 'submission' not in saved
    assert worker.pending_receipts(tmp_path,row['api'],None)==[]

def test_local_delivery_survives_disconnect_and_503_without_recollecting(tmp_path):
    calls=[]
    def handler(request):
        calls.append(json.loads(request.content))
        if len(calls)==1:raise httpx.RemoteProtocolError('test disconnect')
        return httpx.Response(503) if len(calls)==2 else httpx.Response(200,json={'state':'partial'})
    row=receipt();path=tmp_path/'receipt.json';worker.store_receipt(path,row)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result=worker.deliver(client,row['api'],path,row,sleep=lambda seconds:None)
    assert result['state']=='partial' and calls==[row['submission']]*3
    saved=json.loads(path.read_text());assert saved['state']=='accepted' and saved['submission']['token'] is None

def test_invalid_local_receipt_is_not_retried_and_pending_is_retained(tmp_path):
    calls=[];row=receipt();path=tmp_path/'receipt.json';worker.store_receipt(path,row)
    with httpx.Client(transport=httpx.MockTransport(lambda request:(calls.append(request) or httpx.Response(422)))) as client:
        with pytest.raises(httpx.HTTPStatusError):worker.deliver(client,row['api'],path,row,sleep=lambda seconds:None)
    assert len(calls)==1 and json.loads(path.read_text())==row

def test_once_mode_fails_promptly_but_keeps_receipt_for_restart(tmp_path):
    row=receipt();path=tmp_path/'receipt.json';worker.store_receipt(path,row)
    with httpx.Client(transport=httpx.MockTransport(lambda request:httpx.Response(503))) as client:
        with pytest.raises(httpx.HTTPStatusError):worker.deliver(client,row['api'],path,row,once=True)
    assert worker.pending_receipts(tmp_path,row['api'],'p')[0][1]==row
    assert not worker.pending_receipts(tmp_path,'http://localhost:9999/api','p')
    assert not worker.pending_receipts(tmp_path,row['api'],'other')

def test_external_429_is_not_a_local_transport_retry():
    request=httpx.Request('POST','http://localhost/api/test')
    error=httpx.HTTPStatusError('rate limit',request=request,response=httpx.Response(429,request=request))
    assert not worker.transient(error)
