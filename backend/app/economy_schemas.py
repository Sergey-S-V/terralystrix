from typing import Literal
from pydantic import Field
from .schemas import Strict

class EconomyAssumptions(Strict):
    use_candidate_rent: bool = True
    rent_rub_total: float|None = Field(default=None,ge=0,le=1e12,allow_inf_nan=False)
    rent_period: Literal['month','year'] = 'month'
    other_fixed_rub: float|None = Field(default=None,ge=0,le=1e12,allow_inf_nan=False)
    other_fixed_period: Literal['month','year'] = 'month'
    average_check_rub: float|None = Field(default=None,gt=0,le=1e9,allow_inf_nan=False)
    contribution_margin: float|None = Field(default=None,ge=0,le=1,allow_inf_nan=False)
    working_days_month: int = Field(default=30,ge=1,le=31)
    planned_transactions_day: float|None = Field(default=None,ge=0,le=1e9,allow_inf_nan=False)

class EconomyIn(Strict):
    analysis_id: str
    candidate_id: str
    name: str = Field(min_length=1,max_length=200)
    assumptions: EconomyAssumptions

class EconomyOut(Strict):
    id: str
    manifest: dict
    result: dict
    created_at: str
