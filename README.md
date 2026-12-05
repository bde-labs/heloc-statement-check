# heloc-statement-check

Recheck a made-up HELOC statement finance charge, APR, roll-forward, and recast payment.

[![Checks](https://github.com/bde-labs/heloc-statement-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/heloc-statement-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing. Pass a statement on your machine.
uvx --from git+https://github.com/bde-labs/heloc-statement-check heloc-statement-check path/to/statement.json

# Or install as a CLI command, then pass a local file
pipx install git+https://github.com/bde-labs/heloc-statement-check
heloc-statement-check path/to/statement.json

# Or clone the repository and run on a bundled sample
git clone https://github.com/bde-labs/heloc-statement-check.git && cd heloc-statement-check
python3 -B -m heloc_statement_check samples/valid.json
```

`uvx` and `pipx` do not ship the bundled samples. Pass a file that already exists on your machine. After you clone the repository, `samples/valid.json` exits 0 and ends with:

```
files: 1, statements: 3, errors: 0, warnings: 0
```

Pass `--json` before the file paths for one JSON object. A flag other than `--json`, including `--bogus`, exits 2 and writes `error: expected [--json] FILE...` on standard error. Exit 1 when any finding is an `error`. Exit 0 otherwise.

An offline checker for made-up home-equity line of credit (HELOC) monthly statements. It rebuilds each day's balance from the statement's own dated transactions and rechecks the finance charge, the APR lines, the balance roll-forward and the draw-to-repayment recast payment. It only reads files.

This is an engineering demo on made-up data. It is not legal or financial advice. Contract terms (day basis, balance method, recast timing, rate caps) are declared inputs and are not judged. Variable-rate index lookups, payment allocation and billing-error procedures are out of scope.

## Run

```
python3 -B -m heloc_statement_check [--json] FILE...
bash check
```

A file is JSON: one object `{"plan": {...}, "statements": [...]}` or a list of them, each with an optional `"case"` name (a case without `plan` reuses the previous one).

- `plan`: `credit_limit`, `apr` as a fraction (0.0825), `day_basis` (`365`, `366_in_leap`, `actual`, `360`), `basis_applied_days` (360 or 365), `balance_method` (`daily_simple`, `average_daily`, `daily_compound`), `statement_format` (`7a` or `7b`), `draw_end`, `repayment_months`, `payment_convention` (`apr_over_12`), `balloon_flag`, and an optional `term_months` (the full plan term).
- Each statement: `cycle_start`, `cycle_end` (at most 400 days), `previous_balance`, `transactions` (`date`, `type`, `amount`), `charges` (`date`, `label`, `kind`, `amount`, `listed_under`) and `stated` (`balance_subject` with `form` and `value`, `periodic_finance_charge`, `total_finance_charge`, `other_charges_total`, `corresponding_apr` in percent, `new_balance`, and optionally `effective_apr`, `available_credit`, `minimum_payment`).

Output: `<file>:<cycle_end> <check-id> <severity>: <message>` per finding, then a totals line. Exit 0: no `error`. Exit 1: an `error`. Exit 2: invalid input (one `error:` line on stderr).

## Checks

- `finance-charge`: daily balances are the previous balance plus the transactions posted on or before each day, with the daily rate by the declared day basis (`366_in_leap` uses the year of the cycle end). The stated charge must be within $0.01 and the balance subject must match its form.
- `apr`: the corresponding APR is the daily rate times the periods in the year. A 1/360 rate applied 365 days is a warning with the true APR. A stated effective APR must be within 0.125 points of formula (i) (daily rate times periods) or formula (ii) (finance charge without opening fees over the average daily balance, times 12; the tool uses the average daily balance as "the sum of the balances").
- `rollforward`: previous balance + advances - payments - credits + finance charges + other charges = new balance; available credit = limit - new balance; on `7a` no finance charge may be listed under other charges.
- `recast`: the first statement starting after `draw_end` must state a minimum payment of B r / (1 - (1 + r)^-n), with B its previous balance, r = APR / 12 and n the remaining repayment months. Credit-limit and full-term mistakes are named, and the shock ratio is printed.

## Contributing

Bug reports and sanitized fixtures are welcome. Open an [issue](https://github.com/bde-labs/heloc-statement-check/issues) or start a [discussion](https://github.com/bde-labs/heloc-statement-check/discussions). Run `bash check` from the repository root to verify all tests offline.
