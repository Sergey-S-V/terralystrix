# Public Rosstat TLS chain

The root was retrieved over verified HTTPS from the official public Госуслуги CDN:
https://gu-st.ru/content/lending/russian_trusted_root_ca_pem.crt

The missing intermediate was retrieved from the AIA URL in the Rosstat leaf
certificate: http://nuc-cdp.digital.gov.ru/cdp/subca_ssl_rsa2024.crt. Its signature
chain was verified with `openssl verify -CAfile russian_trusted_root_ca.pem
russian_trusted_sub_ca_2024.pem`; result `OK`. The root is the trust anchor, not
the intermediate. Both DER SHA-256 fingerprints are pinned in `official_tls.py`.

Source guidance: https://www.gosuslugi.ru/crt and
https://developers.sber.ru/docs/ru/salutespeech/quick-start/certificates

Verification and acquisition: 2026-10-12. Applied only to Rosstat hostnames inside
this application. Certificate dates, full chain and hostname checks stay enabled.
No operating-system trust stores or shared certifi files are modified. These files
contain public certificates only. A certificate rollover must be revalidated;
unknown new chains fail verification and leave the previous dataset intact.
