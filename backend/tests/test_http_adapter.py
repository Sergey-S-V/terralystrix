"""Bounded HTTP behavior without network requests to a public website."""
import asyncio
import httpx
import pytest
from app import adapters
CLIENT=httpx.AsyncClient

def setup_client(monkeypatch,handler):
    monkeypatch.setattr(adapters,'validate_url',lambda url,domains: None if url.startswith('https://vkusvill.ru/') else (_ for _ in ()).throw(adapters.AdapterError('invalid_input','Домен не разрешён')))
    monkeypatch.setattr(adapters.httpx,'AsyncClient',lambda **kwargs:CLIENT(transport=httpx.MockTransport(handler),**kwargs))

@pytest.mark.parametrize('status,kind',[(403,'access_required'),(404,'permanent_unavailable'),(503,'transient_network'),(429,'rate_limited')])
def test_http_errors_are_not_empty_results(monkeypatch,status,kind):
    setup_client(monkeypatch,lambda request:httpx.Response(status,headers={'Retry-After':'7'}))
    with pytest.raises(adapters.AdapterError) as caught:adapters.fetch('https://vkusvill.ru/shops/',['vkusvill.ru'])
    assert caught.value.kind==kind
    if status==429: assert caught.value.retry_after==7

def test_limits_and_redirect_validation(monkeypatch):
    setup_client(monkeypatch,lambda request:httpx.Response(200,content=b'x'*1025))
    with pytest.raises(adapters.AdapterError) as caught:adapters.fetch('https://vkusvill.ru/shops/',['vkusvill.ru'],max_bytes=1024)
    assert caught.value.kind=='resource_limit'
    setup_client(monkeypatch,lambda request:httpx.Response(302,headers={'Location':'http://127.0.0.1/secrets'}))
    with pytest.raises(adapters.AdapterError) as caught:adapters.fetch('https://vkusvill.ru/shops/',['vkusvill.ru'],pause_seconds=0)
    assert caught.value.kind=='invalid_input'

def test_overall_deadline_includes_slow_response(monkeypatch):
    async def slow(request):
        await asyncio.sleep(.2)
        return httpx.Response(200,content=b'late')
    setup_client(monkeypatch,slow)
    with pytest.raises(adapters.AdapterError) as caught:adapters.fetch('https://vkusvill.ru/shops/',['vkusvill.ru'],max_seconds=.05)
    assert caught.value.kind=='resource_limit'
