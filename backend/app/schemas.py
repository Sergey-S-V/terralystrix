from .categories import Category, BY_ID
from typing import Literal, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pydantic import BaseModel, ConfigDict, Field, model_validator, field_validator

class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')

class ProjectIn(Strict):
    name: str = Field(min_length=1,max_length=200)
    city: str = Field(min_length=1,max_length=200)
    territory: dict
    analysis_crs: int = 32637
    categories: list[Category] = Field(default_factory=list,max_length=len(BY_ID))

class ProjectOut(ProjectIn):
    id: str
    revision: int
    view: dict
    created_at: str

class TerritoryDraftIn(Strict):
    mode: Literal['circle','polygons']
    center: dict|None = None
    radius_m: float = Field(default=1000,ge=10,le=20000,allow_inf_nan=False)
    polygons: list[dict] = Field(default_factory=list,max_length=20)

class TerritoryDraftOut(Strict):
    territory: dict
    analysis_crs: int
    area_km2: float
    method: str

class RouteMatrixIn(Strict):
    project_id: str
    source_ids: list[str] = Field(min_length=1,max_length=25)
    target_ids: list[str] = Field(min_length=1,max_length=25)
    mode: Literal['pedestrian','auto'] = 'pedestrian'
    walking_speed_kmh: float = Field(default=5,ge=2,le=8,allow_inf_nan=False)
    max_distance_m: float|None = Field(default=None,ge=10,le=100000,allow_inf_nan=False)
    request_key: str = Field(min_length=1,max_length=200)
    @model_validator(mode='after')
    def distinct_points(self):
        if len(set(self.source_ids))!=len(self.source_ids) or len(set(self.target_ids))!=len(self.target_ids):raise ValueError('В списке точек повторяется ID')
        if self.mode=='auto' and self.max_distance_m is not None:raise ValueError('Лимит длины пути поддерживается только для пешей матрицы')
        return self

class RouteMatrixOut(Strict):
    id: str
    project_id: str
    manifest: dict
    result: dict
    stale: bool
    created_at: str

class PremisesIn(Strict):
    area_m2: float|None = Field(default=None,gt=0,le=1000000)
    rent_rub: float|None = Field(default=None,ge=0,le=1e12)
    rent_unit: Literal['total','per_m2'] = 'total'
    rent_period: Literal['month','year']|None = None
    available_on: str|None = None
    source_url: str|None = Field(default=None,max_length=2000)
    notes: str = Field(default='',max_length=5000)

    @field_validator('available_on')
    @classmethod
    def check_date(cls,value):
        if value:
            from datetime import date
            date.fromisoformat(value)
        return value

class CandidateIn(Strict):
    external_id: str|None = Field(default=None,max_length=250)
    name: str = Field(min_length=1,max_length=250)
    address: str|None = Field(default=None,max_length=500)
    lon: float = Field(ge=-180,le=180,allow_inf_nan=False)
    lat: float = Field(ge=-90,le=90,allow_inf_nan=False)
    entrance: dict|None = None
    kind: Literal['candidate','own'] = 'candidate'
    premises: PremisesIn|None = None
    notes: str = Field(default='',max_length=5000)
    coordinate_source: str = 'manual'
    valid_from: str|None = None
    valid_to: str|None = None
    own_state: Literal['active','planned','closed'] = 'active'
    linked_place_id: str|None = None

class CandidateOut(CandidateIn):
    id: str
    project_id: str
    revision: int
    status: str
    created_at: str
    observed_at: str
    units: dict

class JobOut(BaseModel):
    id: str
    kind: str
    state: str
    progress: int
    counts: dict
    result: dict
    last_error: dict|None
    config: dict
    cancel_requested: bool
    queue_id: int|None
    created_at: str
    updated_at: str
    queue_state: str|None = None
    diagnostic: str|None = None

class Budget(Strict):
    max_requests: int = Field(default=3,ge=1,le=10)
    max_bytes: int = Field(default=4*1024*1024,ge=1024,le=16*1024*1024)
    max_seconds: int = Field(default=120,ge=5,le=600)
    max_records: int = Field(default=10000,ge=1,le=10000)
    pause_seconds: float = Field(default=1,ge=1,le=30)

class CollectionIn(Strict):
    project_id: str
    source: Literal['osm','vkusvill','overture','alltheplaces']
    mode: Literal['saved','live'] = 'saved'
    request_key: str = Field(min_length=1,max_length=200)
    budget: Budget = Field(default_factory=Budget)
    categories: list[Category] = Field(default_factory=list,max_length=len(BY_ID))

class AnalysisIn(Strict):
    project_id: str
    candidate_ids: list[str] = Field(min_length=1,max_length=10)
    radius_m: float = Field(default=500,ge=10,le=20000)
    mode: Literal['radius','pedestrian','auto'] = 'radius'
    minutes: int = Field(default=10,ge=1,le=30)
    walking_speed_kmh: float = Field(default=5,ge=2,le=8,allow_inf_nan=False)
    population_dataset_id: str|None = Field(default=None,max_length=160)
    profile_version_id: str|None = None
    graph_id: str|None = Field(default=None,max_length=200)
    include_intersections: bool = False
    polygon: dict|None = None
    categories: list[Category] = Field(default_factory=list,max_length=len(BY_ID))
    business_category: Category|None = None
    brands: list[str] = Field(default_factory=list,max_length=10)
    source_ids: list[str] = Field(default_factory=list,max_length=30)
    exclude_own: bool = True
    as_of: str|None = None
    request_key: str = Field(min_length=1,max_length=200)

class ConfirmedCoordinate(Strict):
    lon: float = Field(ge=-180,le=180,allow_inf_nan=False)
    lat: float = Field(ge=-90,le=90,allow_inf_nan=False)

class ImportConfirm(Strict):
    file_id: str
    project_id: str
    mapping: dict[str,str]
    kind: Literal['candidate','own'] = 'candidate'
    input_crs: int = 4326
    coordinate_overrides: dict[int,ConfirmedCoordinate] = Field(default_factory=dict,max_length=10000)
    request_key: str = Field(min_length=1,max_length=200)

class DecisionIn(Strict):
    state: Literal['new','review','selected','deferred','rejected']
    comment: str = Field(default='',max_length=5000)
    analysis_id: str|None = None

class FieldIn(Strict):
    observed_at: str
    interval_minutes: int|None = Field(default=None,ge=1,le=1440)
    people_count: int|None = Field(default=None,ge=0)
    method: str = Field(min_length=1,max_length=1000)
    notes: str = Field(default='',max_length=5000)
    visibility: str|None = None
    parking: str|None = None
    facade: str|None = None
    attachments: list[str] = Field(default_factory=list,max_length=10)

class SourceConfigIn(Strict):
    project_id: str
    budget: Budget = Field(default_factory=Budget)
    enabled: bool = True
    mode: Literal['saved','live'] = 'saved'
    categories: list[Category] = Field(default_factory=list,max_length=len(BY_ID))
    refresh_hours: int|None = Field(default=None,ge=24,le=8760)

class SourceComparisonIn(Strict):
    project_id: str
    left_dataset_id: str
    right_dataset_id: str
    distance_m: float = Field(default=75,ge=1,le=200,allow_inf_nan=False)
    request_key: str = Field(min_length=1,max_length=200)

class SourceComparisonOut(BaseModel):
    id: str
    manifest: dict
    summary: dict
    created_at: str

class PlaceOut(BaseModel):
    model_config = ConfigDict(extra='allow')
    id: str
    external_id: str = Field(min_length=1,max_length=250)
    source_id: str
    name: str = Field(min_length=1,max_length=300)
    lon: float = Field(ge=-180,le=180,allow_inf_nan=False)
    lat: float = Field(ge=-90,le=90,allow_inf_nan=False)
    categories: list[str] = Field(max_length=50)
    categories_raw: dict
    address: str|None = None
    phone: str|None = None
    website: str|None = None
    opening_hours: str|None = None
    observed_at: str|None = None
    source_updated_at: str|None = None
    source_url: str
    coordinate_precision: str
    manual_fields: list[str]
    mark: str|None = None

class PlacePage(BaseModel):
    records: list[PlaceOut]
    next_cursor: str|None
    limited: bool
    geojson: dict

class DatasetOut(BaseModel):
    id: str
    source_id: str
    active: bool
    status: str
    manifest: dict
    created_at: str
    raw_available: bool
    replay_note: str

class AnalysisOut(BaseModel):
    id: str
    manifest: dict
    result: dict
    stale: bool
    created_at: str

class ReportOut(BaseModel):
    id: str
    analysis_id: str
    files: dict[str,str]

class PreviewOut(BaseModel):
    file_id: str
    columns: list[str]
    row_count: int
    preview: list[dict]

class AppSettingsIn(Strict):
    timezone: str = 'Europe/Moscow'
    export_directory: str = Field(default='reports',max_length=200)
    heavy_concurrency: Literal[1] = 1
    retention_days: int = Field(default=90,ge=7,le=3650)
    @field_validator('export_directory')
    @classmethod
    def valid_export_path(cls,v):
        from pathlib import PurePosixPath
        path=PurePosixPath(v.replace('\\','/'))
        if path.is_absolute() or not path.parts or path.parts[0]!='reports' or '..' in path.parts or ':' in v:
            raise ValueError('Каталог экспорта должен быть внутри reports, например reports/Мои отчёты')
        return str(path)
    @field_validator('timezone')
    @classmethod
    def valid_timezone(cls,v):
        try: ZoneInfo(v)
        except ZoneInfoNotFoundError: raise ValueError('Неизвестный часовой пояс')
        return v
