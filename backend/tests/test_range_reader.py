import sys
from pathlib import Path
import httpx,pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'infra'))
http_range=pytest.importorskip('http_range',reason='infra/http_range.py доступен только в полном checkout')
from app.adapters import AdapterError

def test_range_seek_and_shared_transfer_cap(monkeypatch):
 data=b'0123456789abcdef'
 def response(request):
  a,b=map(int,request.headers['range'].removeprefix('bytes=').split('-'))
  return httpx.Response(206,headers={'Content-Range':f'bytes {a}-{b}/{len(data)}'},content=data[a:b+1])
 monkeypatch.setattr(http_range,'validate_url',lambda url,domains:None)
 budget=http_range.NetworkBudget(max_bytes=6,pause_seconds=0)
 budget.client=httpx.Client(transport=httpx.MockTransport(response))
 reader=http_range.RangeReader('https://stac.overturemaps.org/test',budget)
 reader.seek(-4,2);assert reader.read(4)==b'cdef'
 assert budget.bytes==5 and budget.requests==2
 reader.seek(0)
 with pytest.raises(AdapterError,match='остаток'):reader.read(2)

def test_ignored_range_is_rejected_before_global_body_read(monkeypatch):
 monkeypatch.setattr(http_range,'validate_url',lambda url,domains:None)
 budget=http_range.NetworkBudget(pause_seconds=0)
 budget.client=httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(200,content=b'global archive')))
 with pytest.raises(AdapterError,match='Range'):http_range.RangeReader('https://stac.overturemaps.org/test',budget)
 assert budget.bytes==0
