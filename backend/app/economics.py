"""Explicit scenario arithmetic; never estimates demand from the map."""
import math
from .reports import monthly_rent

ALGORITHM='monthly-break-even-arithmetic/1'

def calculate(candidate,assumptions):
    rent=monthly_rent(candidate) if assumptions['use_candidate_rent'] else assumptions.get('rent_rub_total')
    if not assumptions['use_candidate_rent'] and rent is not None and assumptions['rent_period']=='year':rent/=12
    other=assumptions.get('other_fixed_rub')
    if other is not None and assumptions['other_fixed_period']=='year':other/=12
    margin=assumptions.get('contribution_margin');check=assumptions.get('average_check_rub')
    missing=[name for name,value in [('rent',rent),('other_fixed_expenses',other),('contribution_margin',margin),('average_check',check)] if value is None]
    fixed=None if rent is None or other is None else rent+other
    revenue=None if fixed is None or margin is None or margin<=0 else fixed/margin
    transactions=None if revenue is None or check is None else revenue/check
    days=assumptions['working_days_month']
    planned=assumptions.get('planned_transactions_day')
    planned_revenue=None if planned is None or check is None else planned*days*check
    profit=None if planned_revenue is None or margin is None or fixed is None else planned_revenue*margin-fixed
    if any(value is not None and not math.isfinite(value) for value in (rent,other,fixed,revenue,transactions,planned_revenue,profit)):
        raise ValueError('Предположения приводят к неограниченному числу; проверьте величины')
    result={'status':'missing_inputs' if missing else 'zero_margin' if margin==0 else 'calculated','missing_inputs':missing,
        'monthly_rent_rub':rent,'monthly_other_fixed_rub':other,'monthly_fixed_cost_rub':fixed,
        'break_even_revenue_month_rub':revenue,'break_even_transactions_month':transactions,
        'break_even_transactions_day':None if transactions is None else transactions/days,
        'minimum_whole_transactions_month':None if transactions is None else math.ceil(transactions),
        'planned_revenue_month_rub':planned_revenue,'planned_contribution_month_rub':None if planned_revenue is None or margin is None else planned_revenue*margin,
        'planned_operating_result_month_rub':profit,
        'formula':'Fixed costs = monthly rent + monthly other fixed expenses; break-even revenue = fixed costs / contribution margin; transactions = revenue / average check; planned result = transactions/day × working days × average check × margin − fixed costs',
        'units':{'money':'RUB/month','average_check':'RUB/transaction','margin':'fraction0–1','transactions_day':'transactions/working day'},
        'limitations':['Арифметика ваших предположений; не прогноз спроса или выручки','Маржа после всех переменных расходов, не наценка','Прочие постоянные расходы включают явно введённые зарплату/коммунальные/налоги и другие расходы; автоматически они не добавляются','При нулевой марже конечная точка безубыточности не определена']}
    if any(isinstance(v,float) and not math.isfinite(v) for v in result.values()):raise ValueError('Предположения приводят к неограниченному числу; проверьте величины')
    return result
