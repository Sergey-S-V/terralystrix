from datetime import datetime
from typing import Literal
from pydantic import Field,field_validator
from .schemas import Strict,PremisesIn

class ScenarioIn(Strict):
    analysis_id: str
    name: str = Field(min_length=1,max_length=200)
    conclusion: str = Field(min_length=1,max_length=5000)

class OfferIn(Strict):
    project_id: str
    offer_key: str = Field(min_length=1,max_length=250)
    source: str = Field(min_length=1,max_length=200)
    source_url: str|None = Field(default=None,max_length=2000)
    observed_at: datetime
    address: str = Field(min_length=1,max_length=500)
    lon: float = Field(ge=-180,le=180,allow_inf_nan=False)
    lat: float = Field(ge=-90,le=90,allow_inf_nan=False)
    availability: Literal['reported_available','reported_unavailable','unknown'] = 'unknown'
    premises: PremisesIn
    notes: str = Field(default='',max_length=5000)
    @field_validator('observed_at')
    @classmethod
    def timezone_required(cls,value):
        if value.tzinfo is None:raise ValueError('Укажите дату наблюдения с часовым поясом')
        return value

class WorkflowOut(Strict):
    id: str
    project_id: str
    payload: dict
    created_at: str

class NotificationOut(Strict):
    id: str
    project_id: str|None
    payload: dict
    read_at: str|None
    created_at: str
