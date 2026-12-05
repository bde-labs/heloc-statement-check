from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, List, Optional

from .model import Plan, Statement

P2 = Decimal("0.01")
P3 = Decimal("0.001")
ZERO = Decimal(0)
HUNDRED = Decimal(100)


def q2(value: Decimal) -> Decimal:
    return value.quantize(P2, rounding=ROUND_HALF_UP)


def q3(value: Decimal) -> Decimal:
    return value.quantize(P3, rounding=ROUND_HALF_UP)


def fmt(value: Decimal, places: int = 2) -> str:
    return format(value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP), "f")


def year_days(year: int) -> int:
    return 366 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 365


def denominator(plan: Plan, st: Statement, index: int) -> int:
    """Days in the year used for the daily periodic rate of one day."""
    if plan.day_basis == "365":
        return 365
    if plan.day_basis == "360":
        return 360
    if plan.day_basis == "366_in_leap":
        return year_days(st.end.year)
    return year_days((st.start + timedelta(days=index)).year)


def daily_balances(st: Statement) -> List[Decimal]:
    out: List[Decimal] = []
    days = (st.end - st.start).days + 1
    for i in range(days):
        d = st.start + timedelta(days=i)
        bal = st.previous
        for t in st.txns:
            if t.day <= d:
                bal += t.amount if t.kind == "advance" else -t.amount
        out.append(bal)
    return out


def average_daily(balances: List[Decimal]) -> Decimal:
    return q2(sum(balances, ZERO) / len(balances))


def finance_charge(plan: Plan, st: Statement) -> Decimal:
    bal = daily_balances(st)
    if plan.method == "average_daily":
        groups: Dict[int, List[Decimal]] = {}
        for i, b in enumerate(bal):
            groups.setdefault(denominator(plan, st, i), []).append(b)
        return q2(sum((average_daily(part) * len(part) * (plan.apr / denom) for denom, part in groups.items()), ZERO))
    total = ZERO
    carry = ZERO
    for i, b in enumerate(bal):
        rate = plan.apr / denominator(plan, st, i)
        if plan.method == "daily_compound":
            interest = (b + carry) * rate
            carry += interest
            total += interest
        else:
            total += b * rate
    return q2(total)


def periods(plan: Plan, st: Statement) -> int:
    if plan.day_basis == "360":
        return 360
    return denominator(plan, st, len(daily_balances(st)) - 1)


def payment(balance: Decimal, apr: Decimal, months: int) -> Optional[Decimal]:
    if months <= 0:
        return None
    r = apr / 12
    return q2(balance * r / (1 - (1 + r) ** -months))
