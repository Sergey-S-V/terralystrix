"""Bounded road extraction and a file queue for the isolated Valhalla builder."""
import hashlib
import json
import math
from xml.etree import ElementTree as ET
from shapely.geometry import shape, box, mapping
from .config import settings
from .models import now
from .geoanalysis import projected
from .automatic_sources import fresh, overpass
from .evidence_storage import write_json

VERSION = 'automatic-routing/1'


def scope(project):
    territory = shape(project.territory_geojson)
    metric = projected(territory, project.analysis_crs)
    if metric.area > 100_000_000:
        raise ValueError('Автоматический граф ограничен рабочими зонами до 100 км²')
    from pyproj import Transformer
    from shapely import transform
    buffered = transform(metric.buffer(4000), Transformer.from_crs(project.analysis_crs, 4326, always_xy=True).transform, interleaved=False)
    coverage = box(*buffered.bounds)
    if projected(coverage, project.analysis_crs).area > 400_000_000:
        raise ValueError('Слишком протяжённая зона для ограниченного выреза дорог')
    return coverage


def osm_xml(body):
    """Keep node references and restriction relations, not disconnected way geometry."""
    payload = json.loads(body)
    elements = payload.get('elements')
    if not isinstance(elements, list) or payload.get('remark'):
        raise ValueError('Неполный ответ дорожной базы OSM')
    nodes = {r['id']: r for r in elements if r.get('type') == 'node'}
    ways = [r for r in elements if r.get('type') == 'way']
    if not nodes or not ways:
        raise ValueError('Нет связного исходного дорожного выреза')
    known_ways = {r['id'] for r in ways}
    root = ET.Element('osm', version='0.6', generator=VERSION)
    counts = dict(nodes=0, ways=0, relations=0)
    for r in elements:
        kind = r.get('type')
        if kind not in ('node', 'way', 'relation'):
            continue
        attrs = dict(id=str(r['id']), version=str(r.get('version', 1)))
        if r.get('timestamp'):
            attrs['timestamp'] = r['timestamp']
        if kind == 'node':
            lat, lon = float(r['lat']), float(r['lon'])
            if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError('Некорректный дорожный узел')
            attrs.update(lat=str(lat), lon=str(lon))
        elif kind == 'way':
            if len(r.get('nodes', [])) < 2 or any(n not in nodes for n in r['nodes']):
                raise ValueError('Не получены все узлы дороги')
        elif any(m['ref'] not in (nodes if m['type'] == 'node' else known_ways) for m in r.get('members', []) if m['type'] in ('node', 'way')):
            raise ValueError('Не получены участники дорожного ограничения')
        element = ET.SubElement(root, kind, attrs)
        for n in r.get('nodes', []):
            ET.SubElement(element, 'nd', ref=str(n))
        for member in r.get('members', []):
            ET.SubElement(element, 'member', type=member['type'], ref=str(member['ref']), role=member.get('role', ''))
        for key, value in r.get('tags', {}).items():
            ET.SubElement(element, 'tag', k=str(key), v=str(value))
        counts[kind + 's'] += 1
    return ET.tostring(root, encoding='utf-8', xml_declaration=True), counts


def preparation(project_id):
    path = settings.data_dir / 'prepared/routing' / f'{project_id}.json'
    try:
        result = json.loads(path.read_text(encoding='utf-8'))
        receipt = settings.data_dir / 'prepared/routing-results' / f"{result['key']}.json"
        if receipt.is_file():
            return {**result, **json.loads(receipt.read_text(encoding='utf-8'))}
        return result
    except (OSError, ValueError, KeyError):
        return {}


def refresh(project):
    path = settings.data_dir / 'prepared/routing' / f'{project.id}.json'
    previous = preparation(project.id)
    from .routing_registry import entries, coverage
    territory = shape(project.territory_geojson)
    available = [r for r in entries() if coverage(r).covers(territory) and fresh(r.get('source', {}), 30, epoch=True)]
    if available:
        return dict(status='available', graph_id=available[0]['id'], note='Дорожный граф получен; доступность движка проверяется перед каждым расчётом.')
    same = previous.get('revision') == project.revision and previous.get('version') == VERSION
    if same and fresh(previous, 1/24 if previous.get('status') != 'available' else 7):
        return {**previous, 'reused': True}
    result = dict(version=VERSION, revision=project.revision, observed_at=now().isoformat())
    try:
        area = scope(project)
        w, s, e, n = area.bounds
        query = f'[out:json][timeout:35][maxsize:33554432];(way[highway]({s},{w},{n},{e});relation[type=restriction]({s},{w},{n},{e}););(._;>>;);out meta;'
        body, meta = overpass(query, max_bytes=32*1024*1024, max_seconds=85)
        xml, counts = osm_xml(body)
        key = 'auto-' + hashlib.sha256(xml).hexdigest()[:24]
        folder = settings.data_dir / 'raw/routing-auto' / key
        folder.mkdir(parents=True, exist_ok=True)
        xml_path = folder / 'roads.osm'
        xml_path.write_bytes(xml)
        import osmium
        pbf = folder / 'roads.osm.pbf'
        if not pbf.exists():
            temporary = folder / 'roads.new.osm.pbf'
            if temporary.exists():
                temporary.unlink()
            writer = osmium.SimpleWriter(str(temporary))
            class Convert(osmium.SimpleHandler):
                def node(self, row): writer.add_node(row)
                def way(self, row): writer.add_way(row)
                def relation(self, row): writer.add_relation(row)
            try:
                Convert().apply_file(str(xml_path))
            finally:
                writer.close()
            temporary.replace(pbf)
        source = {**meta, 'source': 'OpenStreetMap via Overpass', 'license': 'ODbL-1.0', 'attribution': '© OpenStreetMap contributors', 'counts': counts,
                  'pbf_file': pbf.relative_to(settings.data_dir).as_posix(), 'pbf_checksum': hashlib.sha256(pbf.read_bytes()).hexdigest()}
        request = dict(key=key, source=source, bbox=list(area.bounds), coverage=mapping(area), metric_crs=project.analysis_crs)
        write_json(settings.data_dir / 'prepared/routing-queue' / f'{key}.json', request)
        result.update(status='queued', key=key, counts=counts, data_epoch=meta['data_epoch'],
                      note='Дороги получены. Фоновый движок строит граф; пешие зоны станут доступны после проверки. Буфер 4 км, пограничные зоны отмечаются как неполные.')
    except Exception as error:
        result.update(status='unavailable', reason=str(error)[:300], note='Граф не подменяется радиусом; остальные источники продолжают собираться.')
    write_json(path, result)
    return result
