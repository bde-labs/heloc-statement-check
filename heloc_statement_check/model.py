from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import List, Optional, Union

NL = chr(10)
MAX_BYTES = 1000000
CHECKS = ("finance-charge", "apr", "rollforward", "recast")
DAY_BASES = ("365", "366_in_leap", "actual", "360")
METHODS = ("daily_simple", "average_daily", "daily_compound")
FORMS = ("sum", "average", "per_day")
TXN_TYPES = ("advance", "payment", "credit")
CHARGE_KINDS = ("finance_charge", "finance_charge_opening", "other")
LISTED = ("finance_charge", "other_charges")


class InputError(Exception):
    pass


@dataclass
class Plan:
    credit_limit: Decimal
    apr: Decimal
    day_basis: str
    applied_days: int
    method: str
    fmt: str
    draw_end: date
    repayment_months: int
    balloon: bool
    term_months: Optional[int]


@dataclass
class Txn:
    day: date
    kind: str
    amount: Decimal


@dataclass
class Charge:
    day: date
    label: str
    kind: str
    amount: Decimal
    listed: str


@dataclass
class Stated:
    form: str
    value: Union[Decimal, List[Decimal]]
    periodic: Decimal
    total_fc: Decimal
    other_total: Decimal
    corresponding_apr: Decimal
    effective_apr: Optional[Decimal]
    new_balance: Decimal
    available: Optional[Decimal]
    minimum_payment: Optional[Decimal]


@dataclass
class Statement:
    start: date
    end: date
    previous: Decimal
    txns: List[Txn]
    charges: List[Charge]
    stated: Stated


@dataclass
class Case:
    label: str
    plan: Plan
    statements: List[Statement]


@dataclass
class Finding:
    end: date
    check: str
    severity: str
    message: str
