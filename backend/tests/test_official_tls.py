import asyncio,ssl
import httpx
import pytest
from app import official_tls,adapters

def test_scoped_chain_keeps_hostname_full_chain_and_certificate_checks_enabled():
    context=official_tls.context_for('77.rosstat.gov.ru')
    assert context.verify_mode==ssl.CERT_REQUIRED and context.check_hostname
    assert not context.verify_flags & ssl.VERIFY_X509_PARTIAL_CHAIN
    assert official_tls.context_for('overpass-api.de') is True
    assert official_tls.context_for('rosstat.gov.ru.attacker.example') is True

def test_pinned_certificate_drift_fails_closed(monkeypatch):
    official_tls.official_context.cache_clear()
    monkeypatch.setattr(official_tls,'PINS',{**official_tls.PINS,'russian_trusted_root_ca.pem':'0'*64})
    with pytest.raises(ValueError,match='Изменена'):official_tls.official_context()
    official_tls.official_context.cache_clear()

def test_redirect_to_other_provider_does_not_inherit_rosstat_ca(monkeypatch):
    verify=[];real=httpx.AsyncClient
    def handler(request):
        return httpx.Response(302,headers={'location':'https://example.com/data'}) if request.url.host=='rosstat.gov.ru' else httpx.Response(200,content=b'validated transport fixture')
    def client(**kwargs):
        verify.append(kwargs['verify']);return real(**kwargs,transport=httpx.MockTransport(handler))
    monkeypatch.setattr(adapters.httpx,'AsyncClient',client)
    monkeypatch.setattr(adapters,'validate_url',lambda *args:None)
    body,_=asyncio.run(adapters._fetch('https://rosstat.gov.ru/data',{'rosstat.gov.ru','example.com'},1024,None,2,None,0))
    assert body==b'validated transport fixture'
    assert isinstance(verify[0],ssl.SSLContext) and verify[1] is True
