"""Local Chrome companion for user-requested Bestplaces browser jobs.

No personal profile, browser fingerprint patches, proxies, or automatic CAPTCHA
solutions. Only localhost API transport and the existing bounded public collector.
"""
import argparse,json,sys,time,os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
import httpx
ROOT=Path(__file__).resolve().parents[1]
os.environ.setdefault('DATA_DIR',str(ROOT/'data'))
sys.path.insert(0,str(ROOT/'backend'))
from app.yandex_browser import collect
from app.browser_jobs import CATEGORIES

def transient(error):
    return isinstance(error,httpx.TransportError) or (isinstance(error,httpx.HTTPStatusError) and error.response.status_code in (502,503,504))

def post_json(client,base,path,data):
    response=client.post(base+path,json=data);response.raise_for_status();return response.json()

def store_receipt(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.pending')
    with temp.open('w',encoding='utf-8') as file:
        json.dump(value,file,ensure_ascii=False,allow_nan=False);file.flush();os.fsync(file.fileno())
    if os.name!='nt':os.chmod(temp,0o600)
    os.replace(temp,path)

def deliver(client,base,path,receipt,*,once=False,sleep=time.sleep):
    """Retry local delivery only. Never re-open the external source here."""
    announced=False
    while True:
        try:
            published=post_json(client,base,'/browser/local/'+receipt['job_id']+'/result',receipt['submission'])
            safe={**receipt,'state':'accepted','submission':{**receipt['submission'],'token':None}}
            store_receipt(path,safe)
            return published
        except (httpx.TransportError,httpx.HTTPStatusError) as error:
            if isinstance(error,httpx.HTTPStatusError) and error.response.status_code==404:
                store_receipt(path,{'state':'obsolete','api':base,'job_id':receipt['job_id'],'reason':'Задание удалено или база сброшена'})
                return {'id':receipt['job_id'],'state':'cancelled','result':{'found':0,'mapped':0}}
            if not transient(error) or once:raise
            if not announced:
                print('Связь с приложением прервана. Результат сохранён; ждём восстановления для доставки без повторного сбора.',flush=True);announced=True
            sleep(5)

def pending_receipts(folder,base,project_id):
    if not folder.is_dir():return []
    found=[]
    for path in sorted(folder.glob('*.json')):
        if path.stat().st_size>2_000_000:continue
        row=json.loads(path.read_text(encoding='utf-8'))
        if row.get('state')=='pending' and row.get('api')==base and (not project_id or row.get('project_id')==project_id):found.append((path,row))
    return found

def main():
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser(description='Локальный Chrome для заданий вкладки Данные')
    parser.add_argument('--api',default='http://127.0.0.1:8080/api')
    parser.add_argument('--project-id')
    parser.add_argument('--once',action='store_true')
    args=parser.parse_args()
    origin=urlsplit(args.api)
    if origin.scheme!='http' or origin.hostname not in ('127.0.0.1','localhost') or origin.username or origin.password or origin.path.rstrip('/')!='/api' or origin.query or origin.fragment:
        parser.error('API must be a local http://localhost:PORT/api URL')
    base=args.api.rstrip('/');profile=ROOT/('.tools/browser-profiles/yandex-local-'+str(origin.port or 80));worker_id=str(uuid4())
    data_root=Path(os.environ['DATA_DIR'])
    receipts=data_root/'raw/browser-receipts'
    # An exclusive OS file lock prevents two companions using the same profile.
    lock_path=ROOT/('.tools/local-browser-worker-'+str(origin.port or 80)+'.lock');lock_path.parent.mkdir(parents=True,exist_ok=True)
    with lock_path.open('a+b') as lock:
        if sys.platform=='win32':
            import msvcrt
            lock.seek(0);lock.write(b'1');lock.flush();lock.seek(0)
            try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            except OSError:raise SystemExit('Другой локальный сборщик уже запущен')
        else:
            import fcntl
            fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        with httpx.Client(trust_env=False,timeout=60) as client:
            def post(path,data):return post_json(client,base,path,data)
            while True:
                try:health=client.get(base+'/health');health.raise_for_status();break
                except (httpx.TransportError,httpx.HTTPStatusError) as error:
                    if args.once or not transient(error):raise
                    print('Приложение ещё недоступно; ожидание запуска Bestplaces.',flush=True);time.sleep(10)
            print('Приложение доступно: '+base,flush=True)
            print('Локальный сборщик готов. Во вкладке Данные выберите Локальный Chrome.',flush=True)
            for receipt_path,receipt in pending_receipts(receipts,base,args.project_id):
                deliver(client,base,receipt_path,receipt,once=args.once)
                print('Сохранённый результат доставлен без нового обращения к источнику: '+receipt['job_id'],flush=True)
            while True:
                try:claimed=post('/browser/local/claim',{'project_id':args.project_id,'worker_id':worker_id})
                except (httpx.TransportError,httpx.HTTPStatusError) as error:
                    if args.once or not transient(error):raise
                    print('Связь с приложением прервана; очередь остаётся сохранённой. Повтор соединения через 10 секунд.',flush=True);time.sleep(10);continue
                if claimed.get('cooldown_until'):
                    if args.once:
                        print('Источник попросил паузу до '+claimed['cooldown_until'],flush=True);return
                    time.sleep(5);continue
                if not claimed['job']:
                    if args.once:return
                    time.sleep(5);continue
                job=claimed['job'];config=job['config'];jid=job['id']
                last_heartbeat=0
                def cancelled():
                    nonlocal last_heartbeat
                    try:
                        if time.monotonic()-last_heartbeat>20:
                            last_heartbeat=time.monotonic()
                            return post('/browser/local/heartbeat',{'project_id':args.project_id,'worker_id':worker_id,'job_id':jid,'token':claimed['token']})['cancel_requested']
                        r=client.get(base+'/jobs/'+jid,timeout=3);r.raise_for_status();return r.json()['cancel_requested']
                    except (httpx.TransportError,httpx.HTTPStatusError) as error:
                        if isinstance(error,httpx.HTTPStatusError) and error.response.status_code==404:return True
                        if transient(error):return False  # Source collection remains bounded; receipt will be delivered later.
                        raise
                print('Сбор',jid,config['city'],config['category'],flush=True)
                result=collect(config.get('query_location') or config['city'],config['bbox'],CATEGORIES[config['category']],
                    max_cards=config['max_cards'],max_seconds=180,headed=True,channel='chrome',
                    profile_dir=profile,pause_seconds=7,cancel_callback=cancelled,
                    org_record=config.get('org_record'),skip_detail_ids=config.get('skip_detail_ids'),
                    minimize_window=config.get('minimize_window',False))
                # Save before publication; files contain public fields, no HTML/cookies.
                try:
                    current=client.get(base+'/jobs/'+jid);current.raise_for_status()
                    if current.json().get('cancel_requested'):
                        post('/browser/local/'+jid+'/result',{'token':claimed['token'],'status':'cancelled','records':[],'http_status':None,'observed_at':result['manifest']['observed_at'],'requests':0,'seconds':0})
                        continue
                except httpx.HTTPStatusError as error:
                    if error.response.status_code==404:continue
                    raise
                target=data_root/'prepared/browser-local'/config['project_id']/(jid+'.json')
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
                manifest=result['manifest']
                submission={'token':claimed['token'],'status':result['status'],'records':result['records'],
                    'http_status':manifest['http_status'],'observed_at':manifest['observed_at'],
                    'requests':manifest['network']['requests'],'seconds':min(185,manifest['network']['seconds']),
                    'retry_after_seconds':min(31536000,manifest['retry_after_seconds']) if manifest.get('retry_after_seconds') is not None else None}
                receipt_path=receipts/(jid+'.json')
                receipt={'state':'pending','api':base,'job_id':jid,'project_id':config['project_id'],'submission':submission}
                store_receipt(receipt_path,receipt)
                published=deliver(client,base,receipt_path,receipt,once=args.once)
                print(json.dumps({'id':jid,'state':published['state'],'found':published['result'].get('found'),'mapped':published['result'].get('mapped')},ensure_ascii=False),flush=True)
                if result['status']=='access_required' and not config.get('sweep_id'):
                    print('Источник ограничил доступ. Сборщик завершён; повторный запуск только вручную после паузы.',flush=True)
                    return
                if args.once:return
                time.sleep(10)

if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:print('Локальный сборщик остановлен')
    except httpx.ConnectError:raise SystemExit('Нет соединения с приложением на localhost:8080. Запустите Bestplaces и повторите запуск.')
    except httpx.TransportError:raise SystemExit('Связь с приложением прервана. Сохранённая квитанция будет доставлена при следующем запуске.')
    except httpx.HTTPStatusError as error:raise SystemExit('API приложения ответил ошибкой '+str(error.response.status_code)+'. Сохранённый результат не удалён; проверьте диагностику задания.')
