"""The single category registry. Raw observations are never rewritten."""
import hashlib
import json
import re
from enum import StrEnum
from pathlib import Path

REGISTRY = json.loads(Path(__file__).with_name('category_registry.json').read_text(encoding='utf-8'))
ROWS = REGISTRY['categories']
BY_ID = {r['id']: r for r in ROWS}
Category = StrEnum('Category', {r['id'].upper(): r['id'] for r in ROWS})
LABELS = {r['id']: r['label'] for r in ROWS}
SIGNATURE = hashlib.sha256(json.dumps(REGISTRY, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def ancestors(ids):
    found = set()
    for identity in ids:
        while identity in BY_ID and identity not in found:
            found.add(identity)
            identity = BY_ID[identity].get('parent')
    return found


def selection(value):
    if value is None: return []
    values = value.split(',') if isinstance(value, str) else value
    if not isinstance(values, (list, tuple, set)): raise ValueError('Категории должны быть списком')
    ids = list(dict.fromkeys(str(v).strip() for v in values if str(v).strip()))
    if len(ids) > len(BY_ID) or any(v not in BY_ID for v in ids):
        raise ValueError('Неизвестная категория. Выберите категорию из общего справочника.')
    return ids


def record_categories(row):
    from .mvp import classify_poi
    tags = row.get('categories_raw') or row.get('rawtags') or row.get('tags') or {}
    tags = tags if isinstance(tags, dict) else {}
    taxonomy = tags.get('taxonomy') if isinstance(tags.get('taxonomy'), dict) else {}
    primary = str(taxonomy.get('primary') or tags.get('basic_category') or '').casefold()
    detailed = set()
    # Explicit type beats an ambiguous name. Cuisine is meaningful only for food venues.
    food_venue = tags.get('amenity') in ('restaurant','cafe','fast_food','food_court') or primary in ('restaurant','cafe','fast_food_restaurant')
    for r in ROWS:
        rules = r.get('osm', {})
        if any(str(tags.get(k, '')).casefold() in values and (k != 'cuisine' or food_venue) for k, values in rules.items()) or primary and primary in r.get('taxonomy', []):
            detailed.add(r['id'])
    # Provider categories describe the actual object; a collector's search query does not.
    provider = str(row.get('provider_category') or '').casefold()
    if provider:
        for r in ROWS:
            if any(re.search(r'(?<![\w])' + re.escape(term) + r'(?![\w])', provider) for term in [*r.get('terms', []),r['label'].casefold()]):
                detailed.add(r['id'])
    native = classify_poi(row.get('name', ''), tags)
    if native['category'] in BY_ID and (not detailed or native['category'] in ancestors(detailed)):
        detailed.add(native['category'])
    # Only use descriptive names when there is no explicit source type.
    if not detailed and not any(tags.get(k) for k in ('shop','amenity','office','healthcare','taxonomy')):
        text = str(row.get('name') or '').casefold()
        for r in ROWS:
            if any(re.search(r'(?<![\w])' + re.escape(term) + r'(?![\w])', text) for term in [*r.get('terms', []),r['label'].casefold()]):
                detailed.add(r['id'])
    if 'parcel_locker' in detailed: detailed.discard('pickup_point')
    if not detailed:
        detailed.update(v for v in row.get('categories', []) if v in BY_ID)
    # Generic source groups must not contradict a known explicit business type.
    return sorted(ancestors(detailed))


def enrich(row):
    return {**row, 'categories': record_categories(row), 'category_registry_version': REGISTRY['version']}


def matches(row, selected):
    selected = selection(selected)
    return not selected or bool(set(selected).intersection(row.get('categories', [])))


def source_scope(ids):
    """Translate source-level groups into the categories that source attempted to collect."""
    selected = set(v for v in ids if v in BY_ID)
    return {r['id'] for r in ROWS if ancestors([r['id']]) & selected}
