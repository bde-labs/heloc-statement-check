
from decimal import Decimal
from typing import List

from .calc import HUNDRED, P2, ZERO, average_daily, daily_balances, denominator, finance_charge, fmt, payment, periods, q2, q3
from .model import Case, Finding, Plan, Statement


def check_finance_charge(plan: Plan, st: Statement) -> List[Finding]:
    out: List[Finding] = []
    expected = finance_charge(plan, st)
    if abs(st.stated.periodic - expected) > P2:
        out.append(Finding(st.end, "finance-charge", "error", "stated periodic finance charge " + fmt(st.stated.periodic) + " differs from recomputed " + fmt(expected) + " (" + plan.method + ", day basis " + plan.day_basis + ")"))
    bal = daily_balances(st)
    s = st.stated
    if s.form == "sum":
        total = sum(bal, ZERO)
        assert isinstance(s.value, Decimal)
        if abs(s.value - total) > P2:
            out.append(Finding(st.end, "finance-charge", "error", "stated sum of daily balances " + fmt(s.value) + " differs from recomputed " + fmt(total)))
    elif s.form == "average":
        assert isinstance(s.value, Decimal)
        adb = average_daily(bal)
        if abs(s.value - adb) > P2:
            out.append(Finding(st.end, "finance-charge", "error", "stated average daily balance " + fmt(s.value) + " differs from recomputed " + fmt(adb)))
    else:
        assert isinstance(s.value, list)
        for i, (stated, real) in enumerate(zip(s.value, bal)):
            if abs(stated - real) > P2:
                out.append(Finding(st.end, "finance-charge", "error", "stated balance for day " + str(i + 1) + " is " + fmt(stated) + ", recomputed " + fmt(real)))
                break
    return out


def check_apr(plan: Plan, st: Statement) -> List[Finding]:
    out: List[Finding] = []
    s = st.stated
    last = len(daily_balances(st)) - 1
    dpr = plan.apr / denominator(plan, st, last)
    expected = q3(dpr * periods(plan, st) * HUNDRED)
    if abs(s.corresponding_apr - expected) > Decimal("0.0005"):
        out.append(Finding(st.end, "apr", "error", "stated corresponding APR " + fmt(s.corresponding_apr, 3) + " differs from daily rate times periods in the year " + fmt(expected, 3)))
    true_periods = periods(plan, st)
    if plan.day_basis == "360" and plan.applied_days == 365:
        true_periods = 365
        out.append(Finding(st.end, "apr", "warning", "1/360 rate applied 365 days: true APR higher, " + fmt(q3(dpr * 365 * HUNDRED), 3) + " against stated " + fmt(s.corresponding_apr, 3)))
    if s.effective_apr is not None:
        f1 = q3(dpr * true_periods * HUNDRED)
        opening = sum((c.amount for c in st.charges if c.kind == "finance_charge_opening" and c.listed == "finance_charge"), ZERO)
        numerator = s.total_fc - opening
        adb = average_daily(daily_balances(st))
        f2 = q3(numerator / adb * 12 * HUNDRED) if adb > 0 else None
        tol = Decimal("0.125")
        if abs(s.effective_apr - f1) <= tol:
            out.append(Finding(st.end, "apr", "info", "effective APR " + fmt(s.effective_apr, 3) + " matches formula (i) " + fmt(f1, 3)))
        elif f2 is not None and abs(s.effective_apr - f2) <= tol:
            out.append(Finding(st.end, "apr", "info", "effective APR " + fmt(s.effective_apr, 3) + " matches formula (ii) " + fmt(f2, 3)))
        else:
            other = "" if f2 is None else " or formula (ii) " + fmt(f2, 3)
            out.append(Finding(st.end, "apr", "error", "stated effective APR " + fmt(s.effective_apr, 3) + " is not within 0.125 of formula (i) " + fmt(f1, 3) + other))
    return out


def check_rollforward(plan: Plan, st: Statement) -> List[Finding]:
    out: List[Finding] = []
    s = st.stated
    adv = sum((t.amount for t in st.txns if t.kind == "advance"), ZERO)
    pay = sum((t.amount for t in st.txns if t.kind == "payment"), ZERO)
    cred = sum((t.amount for t in st.txns if t.kind == "credit"), ZERO)
    expected = st.previous + adv - pay - cred + s.total_fc + s.other_total
    if expected != s.new_balance:
        out.append(Finding(st.end, "rollforward", "error", "stated new balance " + fmt(s.new_balance) + " differs from the roll-forward " + fmt(expected) + " (previous " + fmt(st.previous) + ", advances " + fmt(adv) + ", payments " + fmt(pay) + ", credits " + fmt(cred) + ")"))
    if s.available is not None and plan.credit_limit - s.new_balance != s.available:
        out.append(Finding(st.end, "rollforward", "error", "stated available credit " + fmt(s.available) + " differs from limit minus new balance " + fmt(plan.credit_limit - s.new_balance)))
    if plan.fmt == "7a":
        for c in st.charges:
            if c.kind != "other" and c.listed == "other_charges":
                out.append(Finding(st.end, "rollforward", "error", "finance charge item " + c.label + " (" + fmt(c.amount) + ") is listed under other charges"))
    listed_fc = sum((c.amount for c in st.charges if c.listed == "finance_charge"), ZERO)
    if s.periodic + listed_fc != s.total_fc:
        out.append(Finding(st.end, "rollforward", "error", "stated total finance charge " + fmt(s.total_fc) + " differs from periodic " + fmt(s.periodic) + " plus listed items " + fmt(listed_fc)))
    listed_other = sum((c.amount for c in st.charges if c.listed == "other_charges"), ZERO)
    if listed_other != s.other_total:
        out.append(Finding(st.end, "rollforward", "error", "stated other charges " + fmt(s.other_total) + " differ from the listed items " + fmt(listed_other)))
    return out


def check_recast(case: Case) -> List[Finding]:
    plan = case.plan
    out: List[Finding] = []
    sts = sorted(case.statements, key=lambda x: x.start)
    for st in sts:
        for t in st.txns:
            if t.kind == "advance" and t.day > plan.draw_end:
                out.append(Finding(st.end, "recast", "error", "advance of " + fmt(t.amount) + " dated " + t.day.isoformat() + " is after draw_end " + plan.draw_end.isoformat()))
    if plan.repayment_months == 0 and not plan.balloon:
        out.append(Finding(sts[-1].end, "recast", "error", "repayment_months is 0 but balloon_flag is false"))
    index = next((i for i, st in enumerate(sts) if st.start > plan.draw_end), None)
    if index is None:
        return out
    st = sts[index]
    bal = st.previous
    expected = payment(bal, plan.apr, plan.repayment_months)
    if expected is None:
        out.append(Finding(st.end, "recast", "info", "balloon plan: no recast payment to check"))
        return out
    stated = st.stated.minimum_payment
    if stated is None:
        out.append(Finding(st.end, "recast", "error", "first statement after draw_end must state minimum_payment; expected " + fmt(expected)))
    elif abs(stated - expected) > P2:
        out.append(Finding(st.end, "recast", "error", "stated minimum payment " + fmt(stated) + " differs from " + fmt(expected) + " (balance " + fmt(bal) + " over " + str(plan.repayment_months) + " remaining months)"))
        limit_pay = payment(plan.credit_limit, plan.apr, plan.repayment_months)
        if limit_pay is not None and abs(stated - limit_pay) <= P2:
            out.append(Finding(st.end, "recast", "info", "stated payment matches the credit limit " + fmt(plan.credit_limit) + " used as the balance"))
        if plan.term_months is not None:
            full = payment(bal, plan.apr, plan.term_months)
            if full is not None and abs(stated - full) <= P2:
                out.append(Finding(st.end, "recast", "info", "stated payment matches the full term of " + str(plan.term_months) + " months instead of the remaining months"))
    prior = sts[index - 1].stated.minimum_payment if index > 0 else None
    interest_only = prior if prior is not None else q2(bal * plan.apr / 12)
    if interest_only > 0:
        ratio = (expected / interest_only).quantize(Decimal("0.0001"))
        out.append(Finding(st.end, "recast", "info", "shock_ratio " + format(ratio, "f") + ": recast payment " + fmt(expected) + " against interest-only " + fmt(interest_only)))
    return out


def audit_case(case: Case) -> List[Finding]:
    out: List[Finding] = []
    for st in sorted(case.statements, key=lambda x: x.start):
        out += check_finance_charge(case.plan, st)
        out += check_apr(case.plan, st)
        out += check_rollforward(case.plan, st)
    out += check_recast(case)
    return out
