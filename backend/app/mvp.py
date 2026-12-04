"""Pure, dependency-light helpers for the first scenario MVP.

These functions intentionally accept dictionaries so prepared feeds and old
database payloads can use the same rules.
"""
from collections import defaultdict
from datetime import datetime, timezone
import math, re, statistics

BRANDS = {"ozon": ("ozon", "ozon.ru", "озон"), "wildberries": ("wildberries", "wildberries.ru", "вайлдберриз", "wb"), "yandex": ("yandex", "яндекс")}

def classify_poi(name: str = "", tags: dict | None = None) -> dict:
    tags=tags if isinstance(tags,dict) else {}
    shop=str(tags.get('shop','')).casefold();amenity=str(tags.get('amenity','')).casefold()
    taxonomy=tags.get('taxonomy') if isinstance(tags.get('taxonomy'),dict) else {}
    primary=str(taxonomy.get('primary') or tags.get('basic_category') or '').casefold()
    typed={'cafe':'coffee','coffee_shop':'coffee','coffeehouse':'coffee','pharmacy':'pharmacy',
           'grocery_store':'grocery','supermarket':'grocery','convenience_store':'grocery',
           'beauty_salon':'beauty','hair_salon':'beauty','barber_shop':'beauty',
           'restaurant':'food','fast_food_restaurant':'food','food_court':'food'}.get(primary)
    explicit=("coffee" if shop in ('coffee','cafe') or amenity=='cafe' else
              "pharmacy" if amenity=='pharmacy' or tags.get('healthcare')=='pharmacy' else
              "grocery" if shop in ('supermarket','convenience','grocery') or tags.get('network')=='ВкусВилл' else
              "beauty" if shop in ('hairdresser','beauty') else
              "food" if amenity in ('restaurant','fast_food','food_court') else typed)
    text=' '.join(str(tags.get(k,'')) for k in ('name','brand','operator','amenity','shop','office'))+' '+str(name or '')
    low=text.casefold()
    locker=amenity=='parcel_locker' or primary=='parcel_locker' or 'постамат' in low or 'parcel locker' in low
    direct_pickup=shop in ('outpost','parcel_pickup') or str(tags.get('delivery','')).casefold() in ('pickup','parcel_pickup') or primary in ('parcel_pickup','pickup_point')
    conflict=bool(explicit or tags.get('office') or shop=='chemist')
    words=('пункт выдачи','пвз','pickup','parcel','выдача заказ')
    is_pickup=not locker and (direct_pickup or not conflict and any(w in low for w in words))
    normalized=re.sub(r'[^a-zа-яё0-9]+',' ',low)
    brand=next((key for key,aliases in BRANDS.items() if any(re.search(r'(?<![a-zа-яё0-9])'+re.escape(a)+r'(?![a-zа-яё0-9])',normalized) for a in aliases)),None) if is_pickup else None
    category='pickup_point' if is_pickup else 'parcel_locker' if locker else explicit
    # Names are a fallback, and cannot override an explicit source type or office.
    if category is None and not tags.get('office') and shop!='chemist':
        for needle,value in (('кофе','coffee'),('кафе','coffee'),('cafe','coffee'),('аптек','pharmacy'),('pharmacy','pharmacy'),('продукт','grocery'),('супермаркет','grocery'),('grocery','grocery')):
            if needle in low:category=value;break
    return {'category':category,'brand':brand,'is_pickup':is_pickup,'categories':[category] if category else []}

def normalize_offer(raw: dict) -> dict:
    out = dict(raw)
    premises=out.get('premises')
    if premises is None:premises={}
    if not isinstance(premises,dict):raise ValueError('premises must be an object or null')
    out["deal_type"] = out.get("deal_type", premises.get("deal_type", "rent"))
    if out["deal_type"] not in ("rent", "sale"): raise ValueError("deal_type must be rent or sale")
    try:
        legacy_price=premises.get('sale_price_rub') if out['deal_type']=='sale' else premises.get('rent_rub')
        raw_price=out.get("price_rub",premises.get("price_rub",legacy_price));raw_area=out.get("area_m2",premises.get("area_m2",0))
        if isinstance(raw_price,bool) or isinstance(raw_area,bool):raise ValueError('Boolean is not a numeric quote')
        price = float(raw_price)
        area = float(raw_area)
    except (TypeError,ValueError) as error:
        raise ValueError("price_rub and area_m2 must be numeric") from error
    if not math.isfinite(price) or not math.isfinite(area) or price < 0 or area <= 0: raise ValueError("price_rub must be finite and non-negative; area_m2 must be finite and positive")
    unit = out.get("price_unit", premises.get("price_unit", premises.get("rent_unit", "total")))
    total = price * area if unit == "per_m2" else price
    if not math.isfinite(total):raise ValueError('Total price exceeds the supported numeric range')
    if unit not in ("total", "per_m2"): raise ValueError("price_unit must be total or per_m2")
    out['area_m2']=area;out['price_rub']=price;out['price_unit']=unit
    if out.get('lon') is not None and out.get('lat') is not None:
        if isinstance(out['lon'],bool) or isinstance(out['lat'],bool):raise ValueError('Boolean is not a coordinate')
        try: out['lon']=float(out['lon']);out['lat']=float(out['lat'])
        except (TypeError,ValueError) as error: raise ValueError('lon and lat must be numeric') from error
        if not math.isfinite(out['lon']) or not math.isfinite(out['lat']) or not -180<=out['lon']<=180 or not -90<=out['lat']<=90: raise ValueError('lon/lat are outside valid coordinate bounds')
    if out["deal_type"] == "rent":
        out.pop('sale_total_rub',None);out.pop('price_m2',None)
        period = out.get("rent_period", premises.get("rent_period"))
        if period not in ("month", "year", None, "unknown"): raise ValueError("rent_period must be month, year or unknown")
        out['rent_period']=period
        if period in (None, 'unknown'):
            out['price_status']='unknown_period';out.pop('monthly_total_rub',None);out.pop('price_m2_month',None)
        else:
            monthly = total / 12 if period == "year" else total
            out["monthly_total_rub"] = monthly; out["price_m2_month"] = monthly / area
    else:
        out.pop('monthly_total_rub',None);out.pop('price_m2_month',None)
        out["sale_total_rub"] = total; out["price_m2"] = total / area
    if not all(math.isfinite(out[k]) for k in ('monthly_total_rub','price_m2_month','sale_total_rub','price_m2') if k in out):
        raise ValueError('Price per square metre exceeds the supported numeric range')
    if out.get('source_url'):
        from urllib.parse import urlparse
        url=urlparse(str(out['source_url']))
        if url.scheme not in ('http','https') or not url.hostname or url.username or url.password or len(str(out['source_url']))>2000:
            raise ValueError('Source link must be an HTTP(S) URL without credentials')
    observed=out.get('observed_at')
    if observed:
        try: datetime.fromisoformat(str(observed).replace('Z','+00:00'))
        except ValueError as error: raise ValueError('observed_at must be an ISO date or datetime') from error
    return out

def _observed_order(value):
    if not value: return datetime.min.replace(tzinfo=timezone.utc)
    try: parsed=datetime.fromisoformat(str(value).replace('Z','+00:00'))
    except (TypeError,ValueError): return datetime.min.replace(tzinfo=timezone.utc)
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)

def offer_freshness(row:dict,max_age_days=30)->str:
    from .automatic_sources import observation_age
    age=observation_age(row.get('observed_at'))
    return 'unknown_date' if age is None or age<0 else 'stale' if age>max_age_days else 'recent_observation'

def _offer_merge_key(row:dict):
    """Return a conservative cross-source identity for an offer."""
    address=' '.join(str(row.get('address') or '').casefold().split())
    lon,lat=row.get('lon'),row.get('lat')
    point=(round(float(lon),5),round(float(lat),5)) if lon is not None and lat is not None else None
    if point is None and not address:return None
    # The same building pin can represent separate rooms/floors or conflicting addresses.
    units=tuple(' '.join(str(row.get(k) if row.get(k) is not None else '').casefold().split()) for k in ('floor','room','premise_number','office_number','section'))
    return (row.get('deal_type'),row.get('property_type','unknown'),round(float(row['area_m2']),2),round(float(row['price_rub']),2),row.get('price_unit'),row.get('rent_period'),point,address,units)

def latest_offers(rows: list[dict]) -> list[dict]:
    import json
    # First resolve each source's own history; obsolete identities cannot merge
    # an old price/address into an unrelated current observation from another source.
    def rank(row):
        return (_observed_order(row.get('observed_at')),str(row.get('source','')),str(row['offer_key']),json.dumps(row,sort_keys=True,default=str,ensure_ascii=False))
    latest={}
    for raw in rows:
        row=normalize_offer(raw);key=(row.get('source',''),row['offer_key'])
        if key not in latest or rank(row)>rank(latest[key]):latest[key]=row
    groups={}
    for key,row in latest.items():
        identity=_offer_merge_key(row)
        groups.setdefault(('identity',identity) if identity is not None else ('source',key),[]).append(row)
    result=[]
    for group in groups.values():
        ordered=sorted(group,key=rank,reverse=True)
        merged=dict(ordered[0]);field_sources=dict(merged.get('field_sources') or {})
        # Availability, dates, price and source link belong to the newest record.
        # Enrichment from older records is limited to descriptive missing fields.
        for older in ordered[1:]:
            for field in ('address','phone','description','floor','entrance'):
                if merged.get(field) in (None,'') and older.get(field) not in (None,''):
                    merged[field]=older[field]
                    field_sources[field]=(older.get('field_sources') or {}).get(field,older.get('source'))
        if len(group)>1 or merged.get('merged_sources'):
            merged['merged_sources']=sorted({str(source) for row in group for source in (row.get('merged_sources') or [row.get('source')]) if source})
        if field_sources:merged['field_sources']=field_sources
        result.append(merged)
    return sorted(result,key=lambda r:(str(r.get('source','')),str(r['offer_key'])))

def scope_offers(rows: list[dict], territory) -> tuple[list[dict], int]:
    """Normalize and keep only located offers covered by the project polygon."""
    from shapely.geometry import Point
    prepared=[];skipped=0
    for raw in rows:
        try:
            prepared.append(normalize_offer(raw))
        except (KeyError,TypeError,ValueError):
            skipped+=1
    scoped=[]
    for row in latest_offers(prepared):
        if row.get('lon') is None or row.get('lat') is None:
            skipped+=1;continue
        lon,lat=float(row['lon']),float(row['lat'])
        if not math.isfinite(lon) or not math.isfinite(lat) or not(-180<=lon<=180 and -90<=lat<=90):
            skipped+=1;continue
        if territory.covers(Point(lon,lat)): scoped.append(row)
    return scoped, skipped

def offer_candidate_external_id(source: str, offer_key: str) -> str:
    return f"offer:{source}:{offer_key}"

def price_grid(rows: list[dict], min_samples: int = 3) -> list[dict]:
    groups = defaultdict(list)
    for row in latest_offers(rows):
        if row['deal_type']=='rent' and row.get('price_m2_month') is None:continue
        groups[(row.get("deal_type"), row.get("property_type", "unknown"), row.get("grid_id", "unknown"))].append(normalize_offer(row))
    result = []
    for (deal, typ, grid), values in groups.items():
        prices = [v["price_m2_month"] if deal == "rent" else v["price_m2"] for v in values]
        result.append({"grid_id": grid, "deal_type": deal, "property_type": typ, "sample_count": len(prices), "median_rub_m2": statistics.median(prices) if len(prices) >= min_samples else None, "available": len(prices) >= min_samples})
    return result

def modeled_potential(points: list[dict], cell_size: float = .005) -> list[dict]:
    cells = defaultdict(list)
    for p in points:
        try: key = (math.floor(float(p["lat"])/cell_size), math.floor(float(p["lon"])/cell_size))
        except (KeyError, TypeError, ValueError): continue
        cells[key].append(p)
    if not cells: return []
    max_score = max(len(v) for v in cells.values())
    return [{"cell": [k[1]*cell_size, k[0]*cell_size, (k[1]+1)*cell_size, (k[0]+1)*cell_size], "index": round(100*len(v)/max_score), "poi_count": len(v), "formula": "100 × cell POI count / maximum observed cell count", "provenance": "modeled potential from available POI; not measured people/hour"} for k,v in cells.items()]
