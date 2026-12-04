from .categories import Category, BY_ID
from typing import Literal
from pydantic import Field,model_validator
from .schemas import Strict
class FactorConfig(Strict):
    factor_id: Literal['population','poi_count','monthly_rent','area_m2','nearest_m']
    weight: float = Field(ge=0,le=1,allow_inf_nan=False)
    direction: Literal['higher','lower']
    min_value: float = Field(ge=0,allow_inf_nan=False)
    max_value: float = Field(gt=0,allow_inf_nan=False)
    critical: bool = False
    @model_validator(mode='after')
    def limits(self):
        if self.max_value<=self.min_value:raise ValueError('Верхний порог фактора должен быть больше нижнего')
        if self.critical and self.weight==0:raise ValueError('Критический фактор не может иметь нулевой вес')
        return self
class ProfileZone(Strict):
    mode: Literal['radius','pedestrian','auto'] = 'radius'
    radius_m: float = Field(default=500,ge=10,le=20000)
    minutes: int = Field(default=10,ge=1,le=30)
    walking_speed_kmh: float = Field(default=5,ge=2,le=8,allow_inf_nan=False)
class ProfileConfiguration(Strict):
    categories: list[Category] = Field(default_factory=lambda:['retail'],max_length=len(BY_ID))
    zone: ProfileZone = Field(default_factory=ProfileZone)
    factors: list[FactorConfig] = Field(min_length=1,max_length=5)
    min_data_coverage: float = Field(default=.8,ge=0,le=1,allow_inf_nan=False)
    min_weight_coverage: float = Field(default=.8,gt=0,le=1,allow_inf_nan=False)
    missing_rule: Literal['common_factors_preliminary'] = 'common_factors_preliminary'
    @model_validator(mode='after')
    def weights(self):
        import math
        if len({f.factor_id for f in self.factors})!=len(self.factors):raise ValueError('Факторы профиля не должны повторяться')
        if not math.isclose(math.fsum(f.weight for f in self.factors),1,abs_tol=1e-6):raise ValueError('Веса профиля должны суммироваться до единицы')
        if len(set(self.categories))!=len(self.categories):raise ValueError('Категории профиля повторяются')
        return self
class ProfileCreateIn(Strict):
    project_id: str
    name: str = Field(min_length=1,max_length=200)
    configuration: ProfileConfiguration
class ProfileVersionIn(Strict):
    name: str = Field(min_length=1,max_length=200)
    configuration: ProfileConfiguration
class WeightScenarioIn(Strict):
    analysis_id: str
    name: str = Field(min_length=1,max_length=200)
    weights: dict[str,float] = Field(min_length=1,max_length=5)
class ProfileVersionOut(Strict):
    id: str
    profile_id: str
    project_id: str
    version: int
    name: str
    configuration: dict
    factor_definitions: dict
    created_at: str
