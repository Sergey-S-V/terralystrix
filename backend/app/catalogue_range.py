"""Seekable HTTPS reader with strict Range verification and shared resource budget."""
import io,re,time
import httpx
from urllib.parse import urljoin
from .adapters import AdapterError,validate_url

DOMAINS=['stac.overturemaps.org','overturemaps-us-west-2.s3.us-west-2.amazonaws.com','overturemapswestus2.blob.core.windows.net','alltheplaces.xyz','www.alltheplaces.xyz','data.alltheplaces.xyz','alltheplaces-data.openaddresses.io']

class NetworkBudget:
 def __init__(self,max_bytes=50_000_000,max_requests=200,max_seconds=300,pause_seconds=1):
  self.max_bytes=max_bytes;self.max_requests=max_requests;self.max_seconds=max_seconds;self.pause_seconds=pause_seconds
  self.bytes=0;self.requests=0;self.start=time.monotonic();self.last_request=0
  self.client=httpx.Client(timeout=25,trust_env=False,follow_redirects=False)
 def check(self):
  if self.bytes>self.max_bytes or self.requests>=self.max_requests or time.monotonic()-self.start>=self.max_seconds:raise AdapterError('resource_limit','Исчерпан бюджет выреза')
 def get(self,url,limit,byte_range=None):
  self.check()
  for redirect in range(4):
   pause=max(0,self.pause_seconds-(time.monotonic()-self.last_request))
   if pause:time.sleep(pause)
   self.check();validate_url(url,DOMAINS);self.requests+=1;self.last_request=time.monotonic()
   remaining=self.max_seconds-(time.monotonic()-self.start)
   with self.client.stream('GET',url,headers={'Range':f'bytes={byte_range[0]}-{byte_range[1]}'} if byte_range else {},timeout=min(25,remaining)) as response:
    if response.status_code in (301,302,303,307,308):url=urljoin(url,response.headers.get('location',''));continue
    if response.status_code in (401,403):raise AdapterError('access_required','Публичный каталог недоступен без авторизации; сохранённая версия остаётся')
    if response.status_code==429:raise AdapterError('rate_limited','Каталог вернул 429; автоматический повтор будет выполнен позднее')
    response.raise_for_status()
    size=None
    if byte_range:
     match=re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',response.headers.get('content-range',''))
     if response.status_code!=206 or not match or tuple(map(int,match.groups()[:2]))!=byte_range:raise AdapterError('schema_changed','Нет корректного HTTP Range')
     size=int(match[3])
    body=bytearray()
    for chunk in response.iter_bytes(chunk_size=16384):
     body.extend(chunk);self.bytes+=len(chunk)
     if len(body)>limit or self.bytes>self.max_bytes or time.monotonic()-self.start>self.max_seconds:raise AdapterError('resource_limit','Исчерпан бюджет выреза')
    if byte_range and len(body)!=byte_range[1]-byte_range[0]+1:raise AdapterError('schema_changed','Неполный Range ответ')
    return bytes(body),size,url
  raise AdapterError('resource_limit','Лимит редиректов')

class RangeReader(io.RawIOBase):
 def __init__(self,url,budget):
  self.url=url;self.budget=budget;self.pos=0
  _,self.size,self.url=budget.get(url,1,(0,0))
 def readable(self):return True
 def seekable(self):return True
 def tell(self):return self.pos
 def seek(self,offset,whence=0):
  self.pos=offset if whence==0 else self.pos+offset if whence==1 else self.size+offset
  if self.pos<0:raise ValueError('negative seek')
  return self.pos
 def read(self,n=-1):
  n=min(self.size-self.pos,n if n>=0 else self.size-self.pos)
  if n<=0:return b''
  if n>self.budget.max_bytes-self.budget.bytes:raise AdapterError('resource_limit','Range превышает остаток бюджета')
  body,_,_=self.budget.get(self.url,n,(self.pos,self.pos+n-1));self.pos+=len(body);return body
 def readinto(self,b):
  body=self.read(len(b));b[:len(body)]=body;return len(body)
