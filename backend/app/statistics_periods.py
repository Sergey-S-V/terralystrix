"""Comparable statistical periods; retrieval date never advances data period."""
import calendar
import re
from datetime import date


def period_order(value):
    match=re.fullmatch(r'(20\d{2})(?:-Q([1-4])|-H([12])|-(0[1-9]|1[0-2]))?',str(value))
    if not match:return (date.min,0)
    year=int(match[1]);month=int(match[2])*3 if match[2] else int(match[3])*6 if match[3] else int(match[4]) if match[4] else 12
    return (date(year,month,calendar.monthrange(year,month)[1]),-1 if match[4] else 0 if match[2] else 1 if match[3] else 2)


def completed_period(value,today):
    end,_=period_order(value)
    return date.min<end<today
