from datetime import datetime, timezone
from uuid import uuid4
from geoalchemy2 import Geometry
from sqlalchemy import String, Integer, DateTime, Boolean, ForeignKey, UniqueConstraint, Float
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base

def uid(): return str(uuid4())
def now(): return datetime.now(timezone.utc)

class Identity:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class Project(Identity, Base):
    __tablename__ = 'project'
    name: Mapped[str] = mapped_column(String(200))
    city: Mapped[str] = mapped_column(String(200))
    territory: Mapped[object] = mapped_column(Geometry('MULTIPOLYGON',4326))
    territory_geojson: Mapped[dict] = mapped_column(JSONB)
    analysis_crs: Mapped[int] = mapped_column(Integer)
    categories: Mapped[list] = mapped_column(JSONB,default=list)
    view: Mapped[dict] = mapped_column(JSONB,default=dict)
    revision: Mapped[int] = mapped_column(Integer,default=1)
    archived: Mapped[bool] = mapped_column(Boolean,default=False)

class Premises(Identity, Base):
    __tablename__ = 'premises'
    project_id: Mapped[str] = mapped_column(ForeignKey('project.id'))
    fields: Mapped[dict] = mapped_column(JSONB,default=dict)

class Candidate(Identity, Base):
    __tablename__ = 'candidate'
    __table_args__ = (UniqueConstraint('project_id','external_id'),)
    project_id: Mapped[str] = mapped_column(ForeignKey('project.id'))
    external_id: Mapped[str] = mapped_column(String(250))
    kind: Mapped[str] = mapped_column(String(20),default='candidate')
    name: Mapped[str] = mapped_column(String(250))
    address: Mapped[str|None] = mapped_column(String(500),nullable=True)
    point: Mapped[object] = mapped_column(Geometry('POINT',4326))
    lon: Mapped[float] = mapped_column(Float)
    lat: Mapped[float] = mapped_column(Float)
    entrance: Mapped[dict|None] = mapped_column(JSONB,nullable=True)
    premises_id: Mapped[str|None] = mapped_column(ForeignKey('premises.id'),nullable=True)
    properties: Mapped[dict] = mapped_column(JSONB,default=dict)
    status: Mapped[str] = mapped_column(String(30),default='new')
    revision: Mapped[int] = mapped_column(Integer,default=1)

class OwnPlace(Identity, Base):
    __tablename__ = 'own_place'
    candidate_id: Mapped[str] = mapped_column(ForeignKey('candidate.id'),unique=True)
    valid_from: Mapped[str|None] = mapped_column(String(30),nullable=True)
    valid_to: Mapped[str|None] = mapped_column(String(30),nullable=True)

class Decision(Identity, Base):
    __tablename__ = 'decision'
    candidate_id: Mapped[str] = mapped_column(String(36))
    project_id: Mapped[str] = mapped_column(ForeignKey('project.id'))
    state: Mapped[str] = mapped_column(String(30))
    comment: Mapped[str] = mapped_column(String(5000),default='')
    analysis_id: Mapped[str|None] = mapped_column(String(36),nullable=True)

class FieldObservation(Identity, Base):
    __tablename__ = 'field_observation'
    candidate_id: Mapped[str] = mapped_column(ForeignKey('candidate.id'))
    fields: Mapped[dict] = mapped_column(JSONB)

class AppSetting(Base):
    __tablename__ = 'app_setting'
    key: Mapped[str] = mapped_column(String(50),primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB)

class Source(Base):
    __tablename__ = 'source'
    id: Mapped[str] = mapped_column(String(40),primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    passport: Mapped[dict] = mapped_column(JSONB)

class AdapterConfig(Identity, Base):
    __tablename__ = 'adapter_config'
    source_id: Mapped[str] = mapped_column(ForeignKey('source.id'))
    version: Mapped[int] = mapped_column(Integer,default=1)
    fields: Mapped[dict] = mapped_column(JSONB)
    enabled: Mapped[bool] = mapped_column(Boolean,default=True)

class DatasetVersion(Identity, Base):
    __tablename__ = 'dataset_version'
    project_id: Mapped[str] = mapped_column(ForeignKey('project.id'))
    source_id: Mapped[str] = mapped_column(ForeignKey('source.id'))
    status: Mapped[str] = mapped_column(String(30),default='staging')
    active: Mapped[bool] = mapped_column(Boolean,default=False)
    manifest: Mapped[dict] = mapped_column(JSONB,default=dict)
    coverage: Mapped[object] = mapped_column(Geometry('MULTIPOLYGON',4326))

class SourceObservation(Identity, Base):
    __tablename__ = 'source_observation'
    __table_args__ = (UniqueConstraint('dataset_id','external_id'),)
    dataset_id: Mapped[str] = mapped_column(ForeignKey('dataset_version.id'))
    source_id: Mapped[str] = mapped_column(ForeignKey('source.id'))
    external_id: Mapped[str] = mapped_column(String(250))
    fields: Mapped[dict] = mapped_column(JSONB)
    payload_hash: Mapped[str] = mapped_column(String(64))
    point: Mapped[object] = mapped_column(Geometry('POINT',4326))

class CanonicalPlace(Identity, Base):
    __tablename__ = 'canonical_place'
    project_id: Mapped[str] = mapped_column(ForeignKey('project.id'),index=True)
    source_key: Mapped[str] = mapped_column(String(300),unique=True)
    name: Mapped[str] = mapped_column(String(300))
    categories: Mapped[list] = mapped_column(JSONB)
    fields: Mapped[dict] = mapped_column(JSONB)
    point: Mapped[object] = mapped_column(Geometry('POINT',4326))
    overrides: Mapped[dict] = mapped_column(JSONB,default=dict)
    revision: Mapped[int] = mapped_column(Integer,default=1)

class PlaceLink(Identity, Base):
    __tablename__ = 'place_link'
    __table_args__ = (UniqueConstraint('observation_id'),)
    place_id: Mapped[str] = mapped_column(ForeignKey('canonical_place.id'))
    observation_id: Mapped[str] = mapped_column(ForeignKey('source_observation.id'))
    dataset_id: Mapped[str] = mapped_column(ForeignKey('dataset_version.id'))

class FieldChoice(Identity, Base):
    __tablename__ = 'field_choice'
    place_id: Mapped[str] = mapped_column(ForeignKey('canonical_place.id'))
    observation_id: Mapped[str|None] = mapped_column(ForeignKey('source_observation.id'),nullable=True)
    fields: Mapped[dict] = mapped_column(JSONB)
    rule: Mapped[str] = mapped_column(String(50),default='source')

class PlaceMerge(Identity,Base):
    __tablename__ = 'place_merge'
    primary_id: Mapped[str] = mapped_column(ForeignKey('canonical_place.id'))
    secondary_id: Mapped[str] = mapped_column(ForeignKey('canonical_place.id'),unique=True)
    active: Mapped[bool] = mapped_column(Boolean,default=True)
    audit: Mapped[list] = mapped_column(JSONB,default=list)

class AnalysisRun(Identity, Base):
    __tablename__ = 'analysis_run'
    project_id: Mapped[str] = mapped_column(ForeignKey('project.id'))
    manifest: Mapped[dict] = mapped_column(JSONB)
    result: Mapped[dict] = mapped_column(JSONB)

class Zone(Identity, Base):
    __tablename__ = 'zone'
    analysis_id: Mapped[str] = mapped_column(ForeignKey('analysis_run.id'))
    candidate_id: Mapped[str|None] = mapped_column(String(36),nullable=True)
    kind: Mapped[str] = mapped_column(String(30))
    geometry: Mapped[object] = mapped_column(Geometry('MULTIPOLYGON',4326))
    parameters: Mapped[dict] = mapped_column(JSONB)

class ReportSnapshot(Identity, Base):
    __tablename__ = 'report_snapshot'
    analysis_id: Mapped[str] = mapped_column(ForeignKey('analysis_run.id'))
    files: Mapped[dict] = mapped_column(JSONB)

class JobRun(Identity, Base):
    __tablename__ = 'job_run'
    request_key: Mapped[str] = mapped_column(String(200),unique=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(30))
    project_id: Mapped[str|None] = mapped_column(ForeignKey('project.id'),nullable=True)
    config: Mapped[dict] = mapped_column(JSONB)
    queue_id: Mapped[int|None] = mapped_column(Integer,nullable=True)
    state: Mapped[str] = mapped_column(String(30),default='queued')
    progress: Mapped[int] = mapped_column(Integer,default=0)
    counts: Mapped[dict] = mapped_column(JSONB,default=dict)
    cancel_requested: Mapped[bool] = mapped_column(Boolean,default=False)
    last_error: Mapped[dict|None] = mapped_column(JSONB,nullable=True)
    result: Mapped[dict] = mapped_column(JSONB,default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)

class JobCheckpoint(Base):
    __tablename__ = 'job_checkpoint'
    job_id: Mapped[str] = mapped_column(ForeignKey('job_run.id'),primary_key=True)
    step: Mapped[str] = mapped_column(String(50),primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB)

class SourceComparison(Identity,Base):
    __tablename__ = 'source_comparison'
    project_id: Mapped[str] = mapped_column(ForeignKey('project.id'),index=True)
    manifest: Mapped[dict] = mapped_column(JSONB)
    result: Mapped[dict] = mapped_column(JSONB)

class RouteMatrix(Identity,Base):
    __tablename__ = 'route_matrix'
    project_id: Mapped[str] = mapped_column(ForeignKey('project.id'),index=True)
    manifest: Mapped[dict] = mapped_column(JSONB)
    result: Mapped[dict] = mapped_column(JSONB)

class ProfileVersion(Identity,Base):
    __tablename__ = 'profile_version'
    __table_args__ = (UniqueConstraint('profile_id','version'),)
    profile_id: Mapped[str] = mapped_column(String(36),index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey('project.id'),index=True)
    version: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(200))
    configuration: Mapped[dict] = mapped_column(JSONB)

class WeightScenario(Identity,Base):
    __tablename__ = 'weight_scenario'
    analysis_id: Mapped[str] = mapped_column(ForeignKey('analysis_run.id'),index=True)
    manifest: Mapped[dict] = mapped_column(JSONB)
    result: Mapped[dict] = mapped_column(JSONB)

class EconomyScenario(Identity,Base):
    __tablename__ = 'economy_scenario'
    analysis_id: Mapped[str] = mapped_column(ForeignKey('analysis_run.id'),index=True)
    manifest: Mapped[dict] = mapped_column(JSONB)
    result: Mapped[dict] = mapped_column(JSONB)

class DecisionScenario(Identity,Base):
    __tablename__ = 'decision_scenario'
    project_id: Mapped[str] = mapped_column(ForeignKey('project.id'),index=True)
    payload: Mapped[dict] = mapped_column(JSONB)

class PremisesObservation(Identity,Base):
    __tablename__ = 'premises_observation'
    project_id: Mapped[str] = mapped_column(ForeignKey('project.id'),index=True)
    payload: Mapped[dict] = mapped_column(JSONB)

class LocalNotification(Identity,Base):
    __tablename__ = 'local_notification'
    project_id: Mapped[str|None] = mapped_column(ForeignKey('project.id'),nullable=True,index=True)
    event_key: Mapped[str] = mapped_column(String(200),unique=True)
    payload: Mapped[dict] = mapped_column(JSONB)
    read_at: Mapped[datetime|None] = mapped_column(DateTime(timezone=True),nullable=True)
