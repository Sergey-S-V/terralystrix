"""Isolated, bounded Valhalla builder/proxy. No Docker socket or external commands."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path('/data')
KEY = re.compile(r'auto-[a-f0-9]{24}')
IMAGE = 'ghcr.io/valhalla/valhalla:3.9.1@sha256:4fd114eb1d26b8fc2f43bcb3df234c1b63a0bf13c277405e5943d5361dc575de'
LOCK = threading.RLock()
ENGINES = {}
os.umask(0o002)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    temporary.replace(path)


def checked(key):
    if not isinstance(key, str) or not KEY.fullmatch(key):
        raise ValueError('Invalid graph key')
    return key


def folder(key):
    return ROOT / 'published/routing-auto' / checked(key)


def source_path(value):
    path = (ROOT / value).resolve()
    if not path.is_relative_to((ROOT / 'raw/routing-auto').resolve()) or path.suffix != '.pbf':
        raise ValueError('Invalid source path')
    if not path.is_file() or path.stat().st_size > 32*1024*1024:
        raise ValueError('Source missing or exceeds budget')
    return path


def forward(port, action, body=None):
    request = urllib.request.Request(f'http://127.0.0.1:{port}/{action}',
        data=json.dumps(body).encode() if body is not None else None,
        headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=15) as response:
        content = response.read(4*1024*1024+1)
        if len(content) > 4*1024*1024:
            raise ValueError('Routing response exceeds budget')
        return json.loads(content)


def stop(engine):
    engine['process'].terminate()
    try:
        engine['process'].wait(timeout=10)
    except subprocess.TimeoutExpired:
        engine['process'].kill()
        engine['process'].wait(timeout=5)
    engine['log'].close()


def start(key):
    """Called under lock. Evict only idle processes; files remain reusable."""
    existing = ENGINES.get(key)
    if existing and existing['process'].poll() is None:
        return existing
    if existing:
        stop(existing)
        del ENGINES[key]
    if len(ENGINES) >= 2:
        idle = [(k, r) for k, r in ENGINES.items() if r['active'] == 0]
        if not idle:
            raise ValueError('Routing engines busy; retry later')
        old_key, old = min(idle, key=lambda item: item[1]['used'])
        stop(old)
        del ENGINES[old_key]
    port = next(p for p in (8101, 8102) if all(e['port'] != p for e in ENGINES.values()))
    target = folder(key)
    config = json.loads((target / 'valhalla.json').read_text())
    config['httpd']['service']['listen'] = f'tcp://127.0.0.1:{port}'
    for endpoint in ('loopback', 'interrupt'):
        config['httpd']['service'][endpoint] = f'ipc:///tmp/{key}-{endpoint}'
    # Each process needs its own IPC endpoint as well as its own HTTP port.
    for name in ('loki', 'thor', 'odin', 'meili'):
        if isinstance(config.get(name), dict) and isinstance(config[name].get('service'), dict):
            config[name]['service']['proxy'] = f'ipc:///tmp/{key}-{name}'
    runtime = target / 'runtime.json'
    write(runtime, config)
    log = (target / 'service.log').open('ab')
    process = subprocess.Popen(['valhalla_service', str(runtime), '1'], stdout=log, stderr=subprocess.STDOUT)
    engine = dict(process=process, log=log, port=port, active=0, used=time.monotonic())
    ENGINES[key] = engine
    for _ in range(80):
        if process.poll() is not None:
            raise ValueError('Valhalla process failed to start')
        try:
            forward(port, 'status')
            return engine
        except (OSError, ValueError):
            time.sleep(.25)
    raise ValueError('Valhalla startup deadline')


def call(key, action, body=None):
    with LOCK:
        engine = start(checked(key))
        engine['active'] += 1
    try:
        return forward(engine['port'], action, body)
    finally:
        with LOCK:
            engine['active'] -= 1
            engine['used'] = time.monotonic()


def build(request):
    key = checked(request['key'])
    pbf = source_path(request['source']['pbf_file'])
    if hashlib.sha256(pbf.read_bytes()).hexdigest() != request['source']['pbf_checksum']:
        raise ValueError('OSM checksum mismatch')
    if folder(key).joinpath('manifest.json').is_file():
        call(key, 'status')
        return dict(status='available', graph_id=key, reused=True)
    if shutil.disk_usage(ROOT).free < 2*1024**3:
        raise ValueError('Граф не построен: требуется 2 ГБ свободного места')
    target = folder(key)
    if target.exists():
        with LOCK:
            old = ENGINES.get(key)
            if old and old['active']:
                raise ValueError('Graph still serving a request; retry later')
            if old:
                stop(old)
                del ENGINES[key]
            retained = ROOT/'staging'/f'routing-retained-{key}-{time.time_ns()}'
            retained.parent.mkdir(parents=True, exist_ok=True)
            target.rename(retained)
    target.mkdir(parents=True, exist_ok=True)
    # A failed build is never entered in the registry. Retry uses a fresh stage.
    stage = ROOT / 'staging' / f'routing-{key}-{time.time_ns()}'
    stage.mkdir(parents=True)
    config = json.loads(subprocess.run(['valhalla_build_config', '--mjolnir-tile-dir', str(stage/'tiles'),
        '--mjolnir-tile-extract', str(stage/'tiles.tar'), '--mjolnir-concurrency', '2',
        '--mjolnir-timezone', str(stage/'timezones.sqlite'), '--mjolnir-admin', str(stage/'admins.sqlite')],
        check=True, capture_output=True, timeout=30).stdout)
    write(stage/'valhalla.json', config)
    started = time.monotonic()
    with (stage/'build.log').open('wb') as log:
        process = subprocess.Popen(['valhalla_build_tiles', '-c', str(stage/'valhalla.json'), '-j', '2', str(pbf)],
            stdout=log, stderr=subprocess.STDOUT)
        try:
            while process.poll() is None:
                if (ROOT/'.routing-maintenance').exists() or time.monotonic()-started > 600:
                    raise ValueError('Построение остановлено для обслуживания или по лимиту времени')
                time.sleep(.5)
            if process.returncode:
                raise ValueError(f'Valhalla build failed: exit {process.returncode}')
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)
    tiles = list((stage/'tiles').rglob('*.gph'))
    if not tiles:
        raise ValueError('Valhalla returned no road tiles')
    for path in stage.iterdir():
        # A key has one builder and cannot have a successful manifest yet.
        if (target/path.name).exists():
            raise ValueError('Conflicting graph stage; retry later')
        path.rename(target/path.name)
    # Paths are changed to the published directory before validating the engine.
    config['mjolnir']['tile_dir'] = str(target/'tiles')
    config['mjolnir']['tile_extract'] = str(target/'tiles.tar')
    write(target/'valhalla.json', config)
    status = call(key, 'status')
    if status.get('version') != '3.9.1' or not status.get('tileset_last_modified'):
        raise ValueError('Unexpected engine version or empty graph')
    manifest = dict(id=key, engine='Valhalla', engine_version='3.9.1', image=IMAGE,
        source=request['source'], bbox=request['bbox'], coverage=request['coverage'], metric_crs=request['metric_crs'],
        tileset_last_modified=status['tileset_last_modified'], storage_bytes=sum(p.stat().st_size for p in (target/'tiles').rglob('*.gph')),
        build_seconds=round(time.monotonic()-started, 2), build_limits=dict(cpus=2, memory_gib=3, max_seconds=600),
        coverage_note='Limited OSM road extract with 4 km buffer. Boundary contours are partial. Static modes, no live traffic or transit schedules.')
    write(target/'manifest.json', manifest)
    return dict(status='available', graph_id=key, note='Граф построен и проверен. Пешие зоны доступны; покрытия OSM и границы графа проверяются при расчёте.')


def builder():
    while True:
        barrier = ROOT/'.routing-maintenance'
        if barrier.exists():
            with LOCK:
                if any(e['active'] for e in ENGINES.values()):
                    time.sleep(.5)
                    continue
                for engine in ENGINES.values():
                    stop(engine)
                ENGINES.clear()
            (ROOT/'.routing-idle').write_text(barrier.read_text())
            time.sleep(.5)
            continue
        write(ROOT/'.routing-heartbeat', dict(last_seen=time.time()))
        for path in sorted((ROOT/'prepared/routing-queue').glob('auto-*.json')):
            if barrier.exists():break
            result_path = ROOT/'prepared/routing-results'/path.name
            try:
                request = json.loads(path.read_text(encoding='utf-8'))
                checked(request['key'])
                if result_path.exists():
                    old = json.loads(result_path.read_text())
                    if old.get('status') == 'available' and folder(request['key']).joinpath('manifest.json').is_file():
                        continue
                    if time.time() - result_path.stat().st_mtime < 3600:
                        continue
                write(result_path, dict(status='building', started_at=time.time(), note='Построение дорожного графа, лимит 10 минут.'))
                result = build(request)
            except Exception as error:
                result = dict(status='unavailable', reason=str(error)[:300], note='Сохранённые графы не изменены. Повтор через час.')
            if not barrier.exists():write(result_path, {**result, 'checked_at':time.time()})
        time.sleep(5)


class Handler(BaseHTTPRequestHandler):
    def handle_request(self):
        try:
            url = urlparse(self.path)
            if url.path == '/health':
                result, code = dict(status='ready', builder='automatic'), 200
            else:
                if (ROOT/'.routing-maintenance').exists():raise ValueError('Routing paused for full reset')
                action = url.path.lstrip('/')
                if action not in ('status', 'isochrone', 'sources_to_targets', 'route'):
                    raise ValueError('Invalid routing action')
                key = checked(parse_qs(url.query).get('graph', [''])[0])
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 <= length <= 1024*1024:
                    raise ValueError('Request exceeds budget')
                body = json.loads(self.rfile.read(length)) if length else None
                result, code = call(key, action, body), 200
        except Exception as error:
            result, code = dict(error=str(error)[:250]), 503
        content = json.dumps(result).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    do_GET = handle_request
    do_POST = handle_request


if __name__ == '__main__':
    threading.Thread(target=builder, daemon=True).start()
    ThreadingHTTPServer(('0.0.0.0', 8002), Handler).serve_forever()
