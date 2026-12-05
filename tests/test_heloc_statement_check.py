import contextlib
import copy
import io
import json
import os
import unittest
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from heloc_statement_check import calc, cli
from heloc_statement_check.checks import audit_case
from heloc_statement_check.load import load_cases
from heloc_statement_check.model import Finding

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES = os.path.join(os.path.dirname(HERE), "samples")
NL = chr(10)

PLAN: Dict[str, Any] = {
    "credit_limit": "100000.00",
    "apr": "0.0825",
    "day_basis": "366_in_leap",
    "balance_method": "daily_simple",
    "statement_format": "7a",
    "draw_end": "2028-02-29",
    "repayment_months": 240,
    "payment_convention": "apr_over_12",
    "balloon_flag": False,
    "term_months": 360,
}
FEB_TXNS = [
    {"date": "2028-02-11", "type": "advance", "amount": "10000.00"},
    {"date": "2028-02-16", "type": "payment", "amount": "300.00"},
]
FEE = [{"date": "2028-02-20", "label": "annual fee", "kind": "other", "amount": "50.00", "listed_under": "other_charges"}]


def money(value: Decimal) -> str:
    return format(calc.q2(value), "f")


def stmt(start: str, end: str, prev: str, txns: List[Dict[str, Any]], charges: List[Dict[str, Any]]) -> Dict[str, Any]:
    zero = {"balance_subject": {"form": "sum", "value": "0"}, "periodic_finance_charge": "0", "total_finance_charge": "0", "other_charges_total": "0", "corresponding_apr": "0", "new_balance": "0"}
    return {"cycle_start": start, "cycle_end": end, "previous_balance": prev, "transactions": txns, "charges": charges, "stated": zero}


def fill(plan: Dict[str, Any], raw: Dict[str, Any], over: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    out = copy.deepcopy(raw)
    case = load_cases(json.dumps({"plan": plan, "statements": [out]}))[0]
    st = case.statements[0]
    periodic = calc.finance_charge(case.plan, st)
    fc = periodic + sum((c.amount for c in st.charges if c.listed == "finance_charge"), Decimal(0))
    other = sum((c.amount for c in st.charges if c.listed == "other_charges"), Decimal(0))
    adv = sum((t.amount for t in st.txns if t.kind == "advance"), Decimal(0))
    sub = sum((t.amount for t in st.txns if t.kind != "advance"), Decimal(0))
    new = st.previous + adv - sub + fc + other
    stated: Dict[str, Any] = {
        "balance_subject": {"form": "sum", "value": money(sum(calc.daily_balances(st), Decimal(0)))},
        "periodic_finance_charge": money(periodic),
        "total_finance_charge": money(fc),
        "other_charges_total": money(other),
        "corresponding_apr": format(calc.q3(case.plan.apr * 100), "f"),
        "new_balance": money(new),
        "available_credit": money(case.plan.credit_limit - new),
    }
    stated.update(over or {})
    out["stated"] = stated
    return out


def feb(plan_over: Optional[Dict[str, Any]] = None, over: Optional[Dict[str, Any]] = None, charges: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    plan = dict(PLAN)
    plan.update(plan_over or {})
    raw = stmt("2028-02-01", "2028-02-29", "40000.00", FEB_TXNS, FEE if charges is None else charges)
    return {"plan": plan, "statements": [fill(plan, raw, over)]}


def mar(pay: Optional[str], plan_over: Optional[Dict[str, Any]] = None, txns: Optional[List[Dict[str, Any]]] = None, prev: str = "50000.00") -> Dict[str, Any]:
    plan = dict(PLAN)
    plan.update(plan_over or {})
    raw = stmt("2028-03-01", "2028-03-31", prev, txns or [], [])
    over: Dict[str, Any] = {} if pay is None else {"minimum_payment": pay}
    return {"plan": plan, "statements": [fill(plan, raw, over)]}


def load(data: Any) -> Any:
    return load_cases(json.dumps(data))


def audit(data: Any) -> List[Finding]:
    return [f for c in load(data) for f in audit_case(c)]


def msgs(data: Any, severity: str, check: Optional[str] = None) -> List[str]:
    return [f.message for f in audit(data) if f.severity == severity and (check is None or f.check == check)]


def run(args: List[str], files: Dict[str, bytes]) -> Tuple[int, str, str]:
    def reader(path: str) -> bytes:
        if path in files:
            return files[path]
        raise OSError("missing")

    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(args, reader)
    return code, out.getvalue(), err.getvalue()


def sample(name: str) -> bytes:
    with open(os.path.join(SAMPLES, name), "rb") as fh:
        return fh.read()


class FinanceChargeTests(unittest.TestCase):
    def charge(self, **plan_over: Any) -> str:
        case = load(feb(plan_over))[0]
        return str(calc.finance_charge(case.plan, case.statements[0]))

    def test_daily_balances_sum_and_average(self) -> None:
        st = load(feb())[0].statements[0]
        bal = calc.daily_balances(st)
        self.assertEqual((len(bal), sum(bal, Decimal(0))), (29, Decimal(1345800)))
        self.assertEqual(str(calc.average_daily(bal)), "46406.90")

    def test_charge_by_day_basis(self) -> None:
        self.assertEqual(self.charge(day_basis="366_in_leap"), "303.36")
        self.assertEqual(self.charge(day_basis="365"), "304.19")
        self.assertEqual(self.charge(day_basis="360"), "308.41")
        self.assertEqual(self.charge(day_basis="actual"), "303.36")
        self.assertEqual(self.charge(balance_method="average_daily"), "303.36")

    def test_daily_compound_adds_interest_to_the_next_balance(self) -> None:
        self.assertEqual(self.charge(day_basis="365", balance_method="daily_compound"), "305.11")

    def test_average_daily_actual_cross_year_uses_year_specific_denominators(self) -> None:
        plan = dict(PLAN)
        plan.update({"credit_limit": "150000.00", "day_basis": "actual", "balance_method": "average_daily"})
        raw = stmt("2027-12-31", "2028-01-01", "100000.00", [], [])
        ok_data = {"plan": plan, "statements": [fill(plan, raw)]}
        case = load(ok_data)[0]
        self.assertEqual(str(calc.finance_charge(case.plan, case.statements[0])), "45.14")
        self.assertEqual(msgs(ok_data, "error"), [])
        bad_data = {
            "plan": plan,
            "statements": [fill(plan, raw, {"periodic_finance_charge": "45.08", "total_finance_charge": "45.08", "new_balance": "100045.08", "available_credit": "49954.92"})],
        }
        found = msgs(bad_data, "error", "finance-charge")
        self.assertEqual(len(found), 1)
        self.assertIn("45.08 differs from recomputed 45.14", found[0])

    def test_average_daily_actual_cross_year_pairs_each_year_with_its_balances(self) -> None:
        plan = dict(PLAN)
        plan.update({"credit_limit": "150000.00", "apr": "0.99", "day_basis": "actual", "balance_method": "average_daily"})
        txns = [{"date": "2028-01-01", "type": "advance", "amount": "100000.00"}]
        raw = stmt("2027-12-31", "2028-01-01", "0.00", txns, [])
        ok_data = {"plan": plan, "statements": [fill(plan, raw)]}
        case = load(ok_data)[0]
        self.assertEqual(str(calc.finance_charge(case.plan, case.statements[0])), "270.49")
        self.assertEqual(msgs(ok_data, "error"), [])
        bad_data = {
            "plan": plan,
            "statements": [fill(plan, raw, {"periodic_finance_charge": "270.86", "total_finance_charge": "270.86", "new_balance": "100270.86", "available_credit": "49729.14"})],
        }
        found = msgs(bad_data, "error", "finance-charge")
        self.assertEqual(len(found), 1)
        self.assertIn("270.86 differs from recomputed 270.49", found[0])

    def test_366_statement_stating_the_365_charge_is_an_error(self) -> None:
        data = feb(None, {"periodic_finance_charge": "304.19", "total_finance_charge": "304.19", "new_balance": "50054.19", "available_credit": "49945.81"})
        found = msgs(data, "error")
        self.assertEqual(len(found), 1)
        self.assertIn("304.19 differs from recomputed 303.36", found[0])

    def test_wrong_balance_subject_is_an_error(self) -> None:
        for form, value in (("sum", "1345000.00"), ("average", "46000.00")):
            data = feb(None, {"balance_subject": {"form": form, "value": value}})
            found = msgs(data, "error", "finance-charge")
            self.assertEqual(len(found), 1, form)
        good = feb(None, {"balance_subject": {"form": "average", "value": "46406.90"}})
        self.assertEqual(msgs(good, "error"), [])


class AprTests(unittest.TestCase):
    def test_corresponding_apr_must_match(self) -> None:
        self.assertEqual(msgs(feb(), "error", "apr"), [])
        found = msgs(feb(None, {"corresponding_apr": "8.500"}), "error", "apr")
        self.assertEqual(len(found), 1)
        self.assertIn("8.500 differs from daily rate times periods in the year 8.250", found[0])

    def test_360_rate_applied_365_days_warns_with_the_true_apr(self) -> None:
        found = msgs(feb({"day_basis": "360", "basis_applied_days": 365}), "warning", "apr")
        self.assertEqual(len(found), 1)
        self.assertIn("1/360 rate applied 365 days: true APR higher, 8.365", found[0])
        self.assertEqual(msgs(feb({"day_basis": "360", "basis_applied_days": 360}), "warning"), [])
        self.assertEqual(msgs(feb({"day_basis": "360"}), "warning"), [])

    def effective(self, value: str, charges: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        return feb(None, {"effective_apr": value}, charges)

    def test_effective_apr_matching_formula_one(self) -> None:
        data = self.effective("8.25")
        self.assertEqual(msgs(data, "error"), [])
        self.assertTrue(any("formula (i) 8.250" in m for m in msgs(data, "info", "apr")))

    def test_effective_apr_matching_formula_two(self) -> None:
        data = self.effective("7.844")
        self.assertEqual(msgs(data, "error"), [])
        self.assertTrue(any("formula (ii)" in m and "7.844" in m for m in msgs(data, "info", "apr")))

    def test_effective_apr_far_from_both_formulas_is_an_error(self) -> None:
        found = msgs(self.effective("8.50"), "error", "apr")
        self.assertEqual(len(found), 1)
        self.assertIn("formula (i) 8.250 or formula (ii) 7.844", found[0])


class RollforwardTests(unittest.TestCase):
    def test_goal_statement_rolls_forward(self) -> None:
        data = feb()
        stated = data["statements"][0]["stated"]
        self.assertEqual((stated["new_balance"], stated["available_credit"]), ("50053.36", "49946.64"))
        self.assertEqual(msgs(data, "error"), [])

    def test_wrong_new_balance_is_an_error(self) -> None:
        found = msgs(feb(None, {"new_balance": "50003.36", "available_credit": "49996.64"}), "error", "rollforward")
        self.assertEqual(len(found), 1)
        self.assertIn("50003.36 differs from the roll-forward 50053.36 (previous 40000.00", found[0])

    def test_wrong_available_credit_is_an_error(self) -> None:
        found = msgs(feb(None, {"available_credit": "50000.00"}), "error", "rollforward")
        self.assertEqual(len(found), 1)
        self.assertIn("minus new balance 49946.64", found[0])

    def hidden_fee(self, fmt: str) -> Dict[str, Any]:
        hidden = [{"date": "2028-02-20", "label": "late fee", "kind": "finance_charge", "amount": "50.00", "listed_under": "other_charges"}]
        return feb({"statement_format": fmt}, None, hidden)

    def test_finance_charge_fee_under_other_charges_on_a_7a_statement(self) -> None:
        found = msgs(self.hidden_fee("7a"), "error")
        self.assertEqual(len(found), 1)
        self.assertIn("late fee (50.00) is listed under other charges", found[0])
        self.assertEqual(msgs(self.hidden_fee("7b"), "error"), [])

    def test_total_finance_charge_must_equal_periodic_plus_listed_items(self) -> None:
        listed = [{"date": "2028-02-01", "label": "opening fee", "kind": "finance_charge_opening", "amount": "250.00", "listed_under": "finance_charge"}]
        data = feb(None, None, listed)
        self.assertEqual(data["statements"][0]["stated"]["total_finance_charge"], "553.36")
        self.assertEqual(msgs(data, "error"), [])
        data["statements"][0]["stated"]["effective_apr"] = "7.844"
        self.assertEqual(msgs(data, "error"), [])
        self.assertTrue(any("formula (ii) 7.844" in m for m in msgs(data, "info", "apr")))
        data["statements"][0]["stated"]["total_finance_charge"] = "303.36"
        found = msgs(data, "error", "rollforward")
        found = [m for m in found if "total finance charge" in m]
        self.assertEqual(len(found), 1)
        self.assertIn("differs from periodic 303.36 plus listed items 250.00", found[0])


class RecastTests(unittest.TestCase):
    def test_recast_payment_and_shock_ratio(self) -> None:
        data = mar("426.03")
        self.assertEqual(msgs(data, "error"), [])
        self.assertTrue(any("shock_ratio 1.2394" in m and "against interest-only 343.75" in m for m in msgs(data, "info", "recast")))

    def test_full_term_payment_is_an_error_with_a_hint(self) -> None:
        data = mar("375.63")
        self.assertEqual(len(msgs(data, "error", "recast")), 1)
        self.assertTrue(any("full term of 360 months" in m for m in msgs(data, "info", "recast")))

    def test_credit_limit_payment_is_an_error_with_a_hint(self) -> None:
        data = mar("852.07")
        self.assertEqual(len(msgs(data, "error", "recast")), 1)
        self.assertTrue(any("credit limit 100000.00" in m for m in msgs(data, "info", "recast")))

    def test_recast_payment_off_by_more_than_a_cent(self) -> None:
        self.assertEqual(msgs(mar("426.04"), "error"), [])
        found = msgs(mar("430.00"), "error", "recast")
        self.assertEqual(len(found), 1)
        self.assertIn("differs from 426.03 (balance 50000.00 over 240 remaining months)", found[0])

    def test_missing_minimum_payment_is_an_error(self) -> None:
        found = msgs(mar(None), "error", "recast")
        self.assertEqual(len(found), 1)
        self.assertIn("must state minimum_payment; expected 426.03", found[0])

    def test_advance_after_draw_end_is_an_error(self) -> None:
        txns = [{"date": "2028-03-05", "type": "advance", "amount": "1000.00"}]
        found = msgs(mar("426.03", None, txns), "error", "recast")
        self.assertEqual(len(found), 1)
        self.assertIn("dated 2028-03-05 is after draw_end 2028-02-29", found[0])

    def test_zero_repayment_months_needs_a_balloon_flag(self) -> None:
        found = msgs(mar("100.00", {"repayment_months": 0}), "error", "recast")
        self.assertEqual(len(found), 1)
        self.assertIn("balloon_flag is false", found[0])
        data = mar(None, {"repayment_months": 0, "balloon_flag": True})
        self.assertEqual(msgs(data, "error"), [])
        self.assertTrue(any("balloon plan" in m for m in msgs(data, "info", "recast")))

    def test_shock_ratio_uses_the_previous_stated_payment(self) -> None:
        data = mar("426.03")
        prior = feb()["statements"][0]
        prior["stated"]["minimum_payment"] = "300.00"
        data["statements"].insert(0, prior)
        self.assertTrue(any("shock_ratio 1.4201" in m and "interest-only 300.00" in m for m in msgs(data, "info", "recast")))


class InputTests(unittest.TestCase):
    def code(self, text: str) -> Tuple[int, str]:
        code, out, err = run(["a.json"], {"a.json": text.encode()})
        return code, err

    def test_invalid_json_exits_2(self) -> None:
        self.assertEqual(run(["a.json"], {"a.json": b"{nope"}), (2, "", "error: a.json: invalid JSON" + NL))

    def test_missing_required_key_exits_2(self) -> None:
        data = feb()
        del data["statements"][0]["stated"]["new_balance"]
        self.assertEqual(self.code(json.dumps(data)), (2, "error: a.json: stated is missing new_balance" + NL))
        del data["plan"]
        self.assertEqual(self.code(json.dumps(data)), (2, "error: a.json: case is missing plan" + NL))

    def test_unknown_enum_exits_2(self) -> None:
        for key, value in (("day_basis", "364"), ("balance_method", "x"), ("statement_format", "7c"), ("payment_convention", "apr_over_13")):
            data = feb()
            data["plan"][key] = value
            self.assertEqual(self.code(json.dumps(data))[0], 2, key)
        data = feb()
        data["statements"][0]["transactions"][0]["type"] = "refund"
        self.assertEqual(self.code(json.dumps(data))[0], 2)

    def test_bad_dates_exit_2(self) -> None:
        for text in ("2028-02-30", "20280201", "2028-2-1", "tomorrow"):
            data = feb()
            data["statements"][0]["cycle_start"] = text
            self.assertEqual(self.code(json.dumps(data))[0], 2, text)

    def test_transaction_outside_its_cycle_exits_2(self) -> None:
        data = feb()
        data["statements"][0]["transactions"][0]["date"] = "2028-03-01"
        self.assertEqual(self.code(json.dumps(data)), (2, "error: a.json: statements[0].transactions[0] is dated outside its cycle" + NL))

    def test_negative_and_non_finite_amounts_exit_2(self) -> None:
        data = feb()
        data["statements"][0]["transactions"][0]["amount"] = "-5"
        self.assertEqual(self.code(json.dumps(data))[0], 2)
        text = json.dumps(feb())
        self.assertEqual(self.code(text.replace('"40000.00"', "NaN", 1))[0], 2)
        self.assertEqual(self.code(text.replace('"40000.00"', '"4_0"', 1))[0], 2)
        self.assertEqual(self.code(text.replace('"40000.00"', "true", 1))[0], 2)
        self.assertEqual(self.code("[" * 5000)[0], 2)

    def test_unreadable_files_exit_2(self) -> None:
        self.assertEqual(run(["a.json"], {"a.json": b"{" + bytes([233]) + b"}"})[2], "error: a.json: not valid UTF-8" + NL)
        self.assertEqual(run(["a.json"], {"a.json": b" " * 1000001})[2], "error: a.json: larger than 1000000 bytes" + NL)
        self.assertEqual(run(["gone.json"], {})[2], "error: gone.json: cannot read file" + NL)

    def test_unknown_option_and_no_files_exit_2(self) -> None:
        usage = "error: expected [--json] FILE..." + NL
        self.assertEqual(run(["--bogus"], {}), (2, "", usage))
        self.assertEqual(run([], {}), (2, "", usage))
        self.assertEqual(run(["--json", "--json", "a.json"], {})[0], 2)

    def test_plain_and_json_output(self) -> None:
        data = feb(None, {"new_balance": "50003.36", "available_credit": "49996.64"})
        code, out, err = run(["a.json"], {"a.json": json.dumps(data).encode()})
        lines = out.split(NL)
        self.assertEqual(code, 1)
        self.assertTrue(lines[0].startswith("a.json:2028-02-29 rollforward error: stated new balance 50003.36"))
        self.assertEqual(lines[1], "files: 1, statements: 1, errors: 1, warnings: 0")
        code, out, err = run(["--json", "a.json"], {"a.json": json.dumps(data).encode()})
        parsed = json.loads(out)
        self.assertEqual((parsed["errors"], parsed["statements"], parsed["findings"][0]["where"]), (1, 1, "2028-02-29"))


class SampleTests(unittest.TestCase):
    def test_valid_sample_exits_0(self) -> None:
        code, out, err = run(["valid.json"], {"valid.json": sample("valid.json")})
        self.assertEqual((code, err), (0, ""))
        self.assertIn("statements: 3, errors: 0", out)
        self.assertIn("shock_ratio", out)

    def test_fail_sample_exits_1_with_one_error_per_case(self) -> None:
        code, out, err = run(["--json", "fail.json"], {"fail.json": sample("fail.json")})
        self.assertEqual(code, 1)
        counts: Dict[str, int] = {}
        for r in json.loads(out)["findings"]:
            if r["severity"] == "error":
                name = r["where"].split("/")[0]
                counts[name] = counts.get(name, 0) + 1
        self.assertEqual(len(counts), 12)
        self.assertEqual(set(counts.values()), {1})


if __name__ == "__main__":
    unittest.main()
