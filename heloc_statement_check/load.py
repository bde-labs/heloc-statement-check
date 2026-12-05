import json
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional

from .model import (
    CHARGE_KINDS,
    DAY_BASES,
    FORMS,
    LISTED,
    METHODS,
    TXN_TYPES,
    Case,
    Charge,
    InputError,
    Plan,
    Stated,
    Statement,
    Txn,
)


def obj(value: Any, what: str) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise InputError(what + " must be an object")
    return value


def need(data: Dict[str, Any], key: str, what: str) -> Any:
    if data.get(key) is None:
        raise InputError(what + " is missing " + key)
    return data[key]


def dec(value: Any, what: str) -> Decimal:
    if isinstance(value, str):
        if value == "" or value.strip() != value or "_" in value or not value.isascii():
            raise InputError(what + " is not a number")
        try:
            value = Decimal(value)
        except InvalidOperation:
            raise InputError(what + " is not a number")
    if isinstance(value, bool) or not isinstance(value, Decimal):
        raise InputError(what + " must be a number")
    if not value.is_finite():
        raise InputError(what + " must be finite")
    if value != 0 and (value.adjusted() > 12 or value.adjusted() < -9):
        raise InputError(what + " is out of range")
    return value


def money(data: Dict[str, Any], key: str, what: str) -> Decimal:
    d = dec(need(data, key, what), what + "." + key)
    if d < 0:
        raise InputError(what + "." + key + " must not be negative")
    return d


def opt_money(data: Dict[str, Any], key: str, what: str) -> Optional[Decimal]:
    return None if data.get(key) is None else money(data, key, what)

def enum(data: Dict[str, Any], key: str, allowed: Any, what: str) -> str:
    v = need(data, key, what)
    if v not in allowed:
        raise InputError(what + "." + key + " has an unknown value")
    return str(v)


def day(value: Any, what: str) -> date:
    ok = isinstance(value, str) and len(value) == 10 and value[4] == "-" and value[7] == "-" and value.isascii()
    if ok and value.replace("-", "").isdigit():
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise InputError(what + " is not a date (YYYY-MM-DD)")


def whole(value: Any, what: str, minimum: int) -> int:
    d = dec(value, what)
    if d != d.to_integral_value() or d < minimum or d > 1200:
        raise InputError(what + " must be a whole number from " + str(minimum) + " to 1200")
    return int(d)


def parse_plan(raw: Any) -> Plan:
    p = obj(raw, "plan")
    basis = enum(p, "day_basis", DAY_BASES, "plan")
    applied = 360
    if p.get("basis_applied_days") is not None:
        applied = whole(p["basis_applied_days"], "plan.basis_applied_days", 360)
        if applied not in (360, 365):
            raise InputError("plan.basis_applied_days must be 360 or 365")
    enum(p, "payment_convention", ("apr_over_12",), "plan")
    flag = need(p, "balloon_flag", "plan")
    if not isinstance(flag, bool):
        raise InputError("plan.balloon_flag must be true or false")
    apr = dec(need(p, "apr", "plan"), "plan.apr")
    if apr <= 0 or apr >= 1:
        raise InputError("plan.apr must be a fraction above 0 and below 1")
    term = None if p.get("term_months") is None else whole(p["term_months"], "plan.term_months", 1)
    return Plan(
        money(p, "credit_limit", "plan"),
        apr,
        basis,
        applied,
        enum(p, "balance_method", METHODS, "plan"),
        enum(p, "statement_format", ("7a", "7b"), "plan"),
        day(need(p, "draw_end", "plan"), "plan.draw_end"),
        whole(need(p, "repayment_months", "plan"), "plan.repayment_months", 0),
        flag,
        term,
    )


def parse_stated(raw: Any, days: int) -> Stated:
    s = obj(raw, "stated")
    bs = obj(need(s, "balance_subject", "stated"), "stated.balance_subject")
    form = enum(bs, "form", FORMS, "stated.balance_subject")
    value: Any
    if form == "per_day":
        items = need(bs, "value", "stated.balance_subject")
        if not isinstance(items, list) or len(items) != days:
            raise InputError("stated.balance_subject.value must list one balance per day")
        value = [dec(v, "stated.balance_subject.value") for v in items]
    else:
        value = dec(need(bs, "value", "stated.balance_subject"), "stated.balance_subject.value")
    eff = None if s.get("effective_apr") is None else dec(s["effective_apr"], "stated.effective_apr")
    return Stated(
        form,
        value,
        money(s, "periodic_finance_charge", "stated"),
        money(s, "total_finance_charge", "stated"),
        money(s, "other_charges_total", "stated"),
        dec(need(s, "corresponding_apr", "stated"), "stated.corresponding_apr"),
        eff,
        money(s, "new_balance", "stated"),
        opt_money(s, "available_credit", "stated"),
        opt_money(s, "minimum_payment", "stated"),
    )


def parse_statement(raw: Any, index: int) -> Statement:
    what = "statements[" + str(index) + "]"
    st = obj(raw, what)
    start = day(need(st, "cycle_start", what), what + ".cycle_start")
    end = day(need(st, "cycle_end", what), what + ".cycle_end")
    if end < start:
        raise InputError(what + " ends before it starts")
    if (end - start).days > 400:
        raise InputError(what + " covers more than 400 days")
    txns: List[Txn] = []
    for i, t in enumerate(need(st, "transactions", what) if isinstance(st.get("transactions"), list) else _bad(what + ".transactions must be a list")):
        w = what + ".transactions[" + str(i) + "]"
        t = obj(t, w)
        d = day(need(t, "date", w), w + ".date")
        if not start <= d <= end:
            raise InputError(w + " is dated outside its cycle")
        txns.append(Txn(d, enum(t, "type", TXN_TYPES, w), money(t, "amount", w)))
    charges: List[Charge] = []
    for i, c in enumerate(need(st, "charges", what) if isinstance(st.get("charges"), list) else _bad(what + ".charges must be a list")):
        w = what + ".charges[" + str(i) + "]"
        c = obj(c, w)
        d = day(need(c, "date", w), w + ".date")
        if not start <= d <= end:
            raise InputError(w + " is dated outside its cycle")
        label = need(c, "label", w)
        if not isinstance(label, str):
            raise InputError(w + ".label must be text")
        charges.append(Charge(d, label, enum(c, "kind", CHARGE_KINDS, w), money(c, "amount", w), enum(c, "listed_under", LISTED, w)))
    days = (end - start).days + 1
    return Statement(start, end, money(st, "previous_balance", what), txns, charges, parse_stated(need(st, "stated", what), days))


def _bad(message: str) -> Any:
    raise InputError(message)


def parse_case(raw: Any, label: str) -> Case:
    data = obj(raw, "case")
    plan = parse_plan(need(data, "plan", "case"))
    items = data.get("statements")
    if not isinstance(items, list) or not items:
        raise InputError("statements must be a non-empty list")
    return Case(label, plan, [parse_statement(s, i) for i, s in enumerate(items)])


def load_cases(raw_text: str) -> List[Case]:
    try:
        data = json.loads(raw_text, parse_float=Decimal, parse_int=Decimal)
    except json.JSONDecodeError:
        raise InputError("invalid JSON")
    except RecursionError:
        raise InputError("invalid JSON")
    if isinstance(data, dict):
        return [parse_case(data, "")]
    if isinstance(data, list) and data:
        cases: List[Case] = []
        plan: Any = None
        for i, item in enumerate(data):
            label = "case-" + str(i + 1)
            if isinstance(item, dict):
                if isinstance(item.get("case"), str) and item["case"] != "":
                    label = item["case"]
                if item.get("plan") is None and plan is not None:
                    item = dict(item, plan=plan)
                plan = item.get("plan")
            cases.append(parse_case(item, label))
        return cases
    raise InputError("top level must be an object or a non-empty list of objects")


def read_text(data: bytes, limit: int) -> str:
    if len(data) > limit:
        raise InputError("larger than " + str(limit) + " bytes")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise InputError("not valid UTF-8")
