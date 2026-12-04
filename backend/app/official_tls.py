"""Rosstat-specific verified CA chain. No changes to OS or other HTTP sources."""
import hashlib,ssl
from functools import lru_cache
from pathlib import Path
import certifi

PINS={'russian_trusted_root_ca.pem':'d26d2d0231b7c39f92cc738512ba54103519e4405d68b5bd703e9788ca8ecf31',
      'russian_trusted_sub_ca_2024.pem':'2155785036c900dbb5f1bb2a1569c80c55595bd6bf94867a29bbddbc7d88a3f2'}

def rosstat_host(host):return host=='rosstat.gov.ru' or bool(host and host.endswith('.rosstat.gov.ru'))

@lru_cache(maxsize=1)
def official_context():
    context=ssl.create_default_context(cafile=certifi.where())
    for name,pin in PINS.items():
        pem=(Path(__file__).parent/'certificates'/name).read_text(encoding='ascii')
        if hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()!=pin:raise ValueError('Изменена проверенная цепочка сертификатов Росстата')
        context.load_verify_locations(cadata=pem)
    # Keep full chain, validity period and hostname verification mandatory.
    context.verify_flags &= ~ssl.VERIFY_X509_PARTIAL_CHAIN
    return context

def context_for(host):return official_context() if rosstat_host(host) else True
