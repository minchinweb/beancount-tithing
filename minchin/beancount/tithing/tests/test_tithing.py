# Copyright (c) 2026 William Minchin
from __future__ import annotations

import datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from beancount import loader
from beancount.core.data import Transaction
import pytest

from minchin.beancount.tithing.cli import main
from minchin.beancount.tithing.config import matches
from minchin.beancount.tithing.engine import Result, compute
from minchin.beancount.tithing.fava_ext import Statement, TithingLedger

TODAY = datetime.date(2026, 12, 24)

ACCOUNTS = """
option "operating_currency" "CAD"
2020-01-01 open Assets:Bank
2020-01-01 open Assets:House
2020-01-01 open Assets:Shares
2020-01-01 open Equity:Opening-Balances
2020-01-01 open Income:Salary
2020-01-01 open Income:Gifts
2020-01-01 open Expenses:Taxes
2020-01-01 open Expenses:Living
2020-01-01 open Expenses:Tithing
2020-01-01 open Liabilities:Tithing
"""
START = '2026-01-01 custom "tithing" "start"\n'
PAY = """
2026-01-31 * "Acme" "Pay"
  Income:Salary   -1000.00 CAD
  Expenses:Taxes    200.00 CAD
  Assets:Bank
"""
PAYMENT = """
2026-02-01 * "Ward"
  Liabilities:Tithing  60.00 CAD
  Assets:Bank
"""


def run(text: str, today: datetime.date = TODAY, mode: str | None = None) -> Result:
    entries, errors, options = loader.load_string(ACCOUNTS + text)
    assert not errors
    return compute(entries, options, today=today, mode=mode)


def lines(result: Result) -> list[tuple[str, str | None, str]]:
    return [
        (row.kind, None if row.tithing is None else str(row.tithing), str(row.balance))
        for period in result.periods
        for row in period.rows
    ]


@pytest.mark.parametrize(
    ("account", "pattern", "expected"),
    [
        ("Income:Salary", "Income", True),
        ("Income:Salary:Acme", "Income:Salary", True),
        ("Income:SalaryBonus", "Income:Salary", False),
        ("Income:Acme:Gifts", "Income:*:Gifts", True),
        ("Income", "Income:Salary", False),
    ],
)
def test_matches(account: str, pattern: str, expected: bool) -> None:
    assert matches(account, [pattern]) is expected


def test_gross() -> None:
    result = run(START + PAY + PAYMENT)
    assert not result.errors
    assert lines(result) == [
        ("income", "100.00", "100.00"),
        ("payment", "-60.00", "40.00"),
    ]


def test_net() -> None:
    settings = '  basis: "net"\n  deductions: "Expenses:Taxes"\n'
    result = run(START + settings + PAY)
    row = result.periods[0].rows[0]
    assert (row.income, row.deductions, row.tithing) == (1000, 200, 80)


def test_net_counts_tax_refund() -> None:
    refund = """
2026-05-01 * "Tax refund"
  Expenses:Taxes  -50.00 CAD
  Assets:Bank
"""
    settings = '  basis: "net"\n  deductions: "Expenses:Taxes"\n'
    result = run(START + settings + refund)
    assert lines(result) == [("income", "5.00", "5.00")]
    assert not run(START + refund).periods[0].rows


GIFT = """
2026-02-14 * "Gift"
  Income:Gifts  -100.00 CAD
  Assets:Bank
"""


def test_exclude() -> None:
    assert run(START + GIFT).periods[0].closing == 10
    assert run(START + '  exclude: "Income:Gifts"\n' + GIFT).periods[0].closing == 0


def test_opt_out_of_one_transaction() -> None:
    gift = GIFT.replace('"Gift"\n', '"Gift"\n  tithing: FALSE\n')
    assert run(START + gift).periods[0].closing == 0


def test_rounds_half_up() -> None:
    result = run(START + PAY.replace("1000.00", "1000.05"))
    assert result.periods[0].closing == Decimal("100.01")


def test_foreign_income_uses_booked_rate_then_price() -> None:
    text = """
2026-01-30 price USD 1.40 CAD
2026-01-31 * "At a known rate"
  Income:Salary  -100.00 USD @ 1.30 CAD
  Assets:Bank     130.00 CAD
2026-02-28 * "At the market price"
  Income:Salary  -100.00 USD
  Assets:Bank     100.00 USD
"""
    result = run(START + text)
    assert [row.tithing for row in result.periods[0].rows] == [13, 14]


def test_missing_price_is_reported() -> None:
    result = run(START + PAY.replace("CAD", "EUR"))
    assert "no price to convert EUR to CAD" in result.errors[0].message


def test_start_brings_balance_forward() -> None:
    earlier = PAYMENT.replace("2026-02-01", "2025-12-01")
    result = run(earlier + START + PAY)
    assert result.periods[0].opening == -60
    assert result.periods[0].closing == 40


def test_reset_clears_balance_and_changes_account() -> None:
    reset = """
2026-06-01 custom "tithing" "reset"
  liability: Liabilities:Owed
2026-06-01 open Liabilities:Owed
"""
    second = PAY.replace("2026-01-31", "2026-06-30")
    result = run(START + PAY + PAYMENT + reset + second)
    assert lines(result) == [
        ("income", "100.00", "100.00"),
        ("payment", "-60.00", "40.00"),
        ("cleared", "-40.00", "0.00"),
        ("income", "100.00", "100.00"),
    ]
    clearing = result.directives[1]
    assert clearing.date == datetime.date(2026, 5, 31)
    assert str(clearing.postings[1].units) == "40.00 CAD"
    assert result.directives[2].postings[1].account == "Liabilities:Owed"


def test_first_directive_can_be_a_reset() -> None:
    earlier = PAYMENT.replace("2026-02-01", "2025-12-01")
    result = run(earlier + START.replace("start", "reset") + PAY)
    assert result.periods[0].closing == 100


def test_future_reset_waits() -> None:
    result = run(START + PAY + '2027-01-01 custom "tithing" "reset"\n')
    assert len(result.periods) == 1
    assert result.periods[0].closing == 100


WORTH = '2025-01-01 custom "tithing" "start"\n  mode: "net-worth"\n'
OPENING = """
2025-01-01 * "Opening balance"
  Assets:Bank  5000.00 CAD
  Equity:Opening-Balances
"""


def earn(date: str, amount: str) -> str:
    return f"""
{date} * "Pay"
  Income:Salary  -{amount} CAD
  Assets:Bank
"""


def test_net_worth() -> None:
    spend = """
2025-03-01 * "Rent"
  Expenses:Living  400.00 CAD
  Assets:Bank
"""
    text = WORTH + '  exclude: "Income:Gifts"\n' + OPENING + earn("2025-02-01", "1000")
    text += spend + GIFT.replace("2026", "2025") + PAYMENT.replace("2026", "2025")
    text += earn("2026-02-01", "500")
    result = run(text)
    assert not result.errors
    # 2025: 1000 - 400; not the opening balance, the gift or the payment.
    assert lines(result) == [
        ("payment", "-60.00", "-60.00"),
        ("increase", "60.00", "0.00"),
        ("estimate", None, "0.00"),
    ]
    assert result.periods[0].rows[1].income == 600
    assert result.periods[0].rows[2].estimate == 50
    # the estimate isn't owed yet, but is shown
    period = result.periods[0]
    statement = Statement(period, period.opening, period.rows)
    assert statement.closing == 0
    assert statement.projected == 50
    accruals = [e for e in result.directives if isinstance(e, Transaction)]
    assert [entry.date for entry in accruals] == [datetime.date(2025, 12, 31)]


def test_net_worth_counts_market_gains_and_ignores_losses() -> None:
    text = WORTH + OPENING
    text += """
2025-02-01 * "Buy"
  Assets:Shares  10 ABC {100.00 CAD}
  Assets:Bank
2025-12-31 price ABC 130.00 CAD
2026-12-31 price ABC 90.00 CAD
"""
    result = run(text, today=datetime.date(2027, 1, 1))
    assert [row.kind for row in result.periods[0].rows][:2] == ["increase"] * 2
    assert [row.tithing for row in result.periods[0].rows][:2] == [30, 0]
    assert result.periods[0].rows[1].deductions == 400


LOSS = """
2025-06-01 * "Bad year"
  Expenses:Living  3000.00 CAD
  Assets:Bank
"""


def test_year_of_loss_keeps_the_balance() -> None:
    text = WORTH.replace("2025", "2024") + earn("2024-02-01", "1000") + LOSS
    result = run(text)
    assert lines(result) == [
        ("increase", "100.00", "100.00"),
        ("increase", "0.00", "100.00"),  # nothing due, and nothing refunded
        ("estimate", None, "100.00"),
    ]
    loss = result.periods[0].rows[1]
    assert loss.deductions == 3000
    assert loss.description.startswith("Decrease")


def test_clear_includes_that_years_accrual() -> None:
    text = WORTH + earn("2025-02-01", "1000")
    text += '2025-12-31 custom "tithing" "clear"\n' + earn("2026-02-01", "500")
    result = run(text, today=datetime.date(2027, 1, 1))
    assert lines(result)[:3] == [
        ("increase", "100.00", "100.00"),
        ("cleared", "-100.00", "0.00"),
        ("increase", "50.00", "50.00"),  # writing it off isn't an increase
    ]


def test_clear_changes_nothing_else() -> None:
    clear = '2026-02-15 custom "tithing" "clear"\n'
    result = run(START + PAY + PAYMENT + clear + PAY.replace("01-31", "02-28"))
    assert lines(result) == [
        ("income", "100.00", "100.00"),
        ("payment", "-60.00", "40.00"),
        ("cleared", "-40.00", "0.00"),
        ("income", "100.00", "100.00"),
    ]
    clearing = result.directives[1]
    assert clearing.date == datetime.date(2026, 2, 15)
    assert [str(posting.units) for posting in clearing.postings] == [
        "-40.00 CAD",
        "40.00 CAD",
    ]


def test_clear_is_last_that_day_and_before_a_reset() -> None:
    same_day = '2026-02-01 custom "tithing" "clear"\n'
    reset = '2026-03-01 custom "tithing" "reset"\n'
    result = run(START + PAY + same_day + PAYMENT + reset)
    # the reset has nothing left to clear
    assert [kind for kind, *_ in lines(result)] == ["income", "payment", "cleared"]


def test_future_clear_waits() -> None:
    result = run(START + PAY + '2026-12-31 custom "tithing" "clear"\n')
    assert result.periods[0].closing == 100


def test_net_worth_ignores_generated_accruals() -> None:
    accrual = """
2025-02-01 * "Accrual"
  tithing-generated: TRUE
  Expenses:Tithing      100.00 CAD
  Liabilities:Tithing  -100.00 CAD
"""
    text = WORTH + OPENING + earn("2025-02-01", "1000")
    assert lines(run(text)) == lines(run(text + accrual))


def test_mode_can_be_compared() -> None:
    assert lines(run(START + PAY, mode="net-worth")) == [("estimate", None, "0")]


def test_direct_expense_is_reported() -> None:
    direct = PAYMENT.replace("Liabilities:Tithing", "Expenses:Tithing")
    assert "counted as an expense twice" in run(START + direct).errors[0].message


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ('  basis: "nett"\n', "'basis' must be one of"),
        ('  basis: "net"\n', "needs 'deductions'"),
        ("  rate: 10\n", "'rate' must be"),
        ('  incme: "Income"\n', "unknown setting 'incme'"),
        ('  income: "Income:Sallary"\n', "no account matches"),
        ('  liability: "nonsense"\n', "must be an account name"),
        ('2026-01-02 custom "tithing" "restart"\n', "expected custom"),
        ('2026-01-02 custom "tithing" "start"\n', "already started"),
        ('2026-02-01 custom "tithing" "clear"\n  rate: 0.05\n', "no settings"),
        ('2025-02-01 custom "tithing" "clear"\n', "after a"),
        ('2026-01-01 custom "tithing" "clear"\n', "only one start, reset"),
        ('2026-01-01 custom "tithing" "reset"\n', "only one start, reset"),
    ],
)
def test_bad_settings_give_no_figures(settings: str, message: str) -> None:
    result = run(START + settings + PAY)
    assert any(message in error.message for error in result.errors)
    assert not result.periods


@pytest.fixture
def ledger(tmp_path: Path) -> Path:
    path = tmp_path / "main.beancount"
    path.write_text(
        ACCOUNTS
        + 'plugin "minchin.beancount.tithing"\ninclude "tithing-*.bean"\n'
        + '2020-01-01 custom "fava-extension" "minchin.beancount.tithing.fava_ext"\n'
        + START
        + "  liability: Liabilities:Unopened\n"
        + PAY
        + PAY
        + "2026-02-01 balance Liabilities:Unopened  -200.00 CAD\n",
        encoding="utf-8",
    )
    return path


def test_first_run_reports_no_errors(
    ledger: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(ledger)]) == 0
    assert capsys.readouterr().err == ""


def test_example_is_up_to_date() -> None:
    example = Path(__file__).parents[4] / "examples" / "example.beancount"
    if not example.exists():
        pytest.skip("the examples aren't installed with the package")
    _, errors, _ = loader.load_file(str(example))
    assert not errors


def test_round_trip(ledger: Path) -> None:
    before = ledger.read_text(encoding="utf-8")
    assert main([str(ledger), "--check"]) == 1
    assert main([str(ledger)]) == 0
    assert main([str(ledger), "--check"]) == 0

    # the balance assertion passes, and the plugin has no complaints
    entries, errors, _ = loader.load_file(str(ledger))
    assert not errors
    # each pay shares its own link with its own accrual
    links = [e.links for e in entries if isinstance(e, Transaction)]
    assert len(links) == 4
    assert len(set(links)) == 2
    assert all(len(link) == 1 for link in links)

    # writing again changes nothing, and your own file is untouched
    output = ledger.with_name("tithing-2026.bean")
    text = output.read_text(encoding="utf-8")
    assert main([str(ledger)]) == 0
    assert output.read_text(encoding="utf-8") == text
    assert ledger.read_text(encoding="utf-8") == before


def test_plugin_reports_out_of_date(ledger: Path) -> None:
    main([str(ledger)])
    text = ledger.read_text(encoding="utf-8").replace("-1000.00", "-2000.00")
    ledger.write_text(text, encoding="utf-8")
    _, errors, _ = loader.load_file(str(ledger))
    assert any("out of date" in error.message for error in errors)


def test_removed_income_removes_its_accrual(ledger: Path) -> None:
    other = PAY.replace('"Pay"', '"Bonus"')
    text = ledger.read_text(encoding="utf-8").replace("-200.00 CAD", "-300.00 CAD")
    ledger.write_text(text + other, encoding="utf-8")
    output = ledger.with_name("tithing-2026.bean")
    assert main([str(ledger)]) == 0
    assert "Bonus" in output.read_text(encoding="utf-8")

    # taking the income out doesn't touch the file, but is reported
    text = text.replace("-300.00 CAD", "-200.00 CAD")
    ledger.write_text(text, encoding="utf-8")
    entries, errors, options = loader.load_file(str(ledger))
    assert "Bonus" in output.read_text(encoding="utf-8")
    assert any("1 entries in tithing-*.bean" in error.message for error in errors)
    # the statement is already right
    assert compute(entries, options, today=TODAY).periods[0].closing == 200

    # updating removes that accrual, and only that one
    assert main([str(ledger)]) == 0
    assert "Bonus" not in output.read_text(encoding="utf-8")
    entries, errors, _ = loader.load_file(str(ledger))
    assert not errors
    assert sum(isinstance(entry, Transaction) for entry in entries) == 4


TWO_YEARS = (
    START.replace("2026", "2025")
    + PAY.replace("2026", "2025")
    + PAY
    + 'plugin "minchin.beancount.tithing"\n'
)


def test_one_file_per_year(tmp_path: Path) -> None:
    ledger = tmp_path / "main.beancount"
    text = ACCOUNTS + TWO_YEARS.replace(
        '"start"\n', '"start"\n  output: "accruals/{year}.bean"\n'
    )
    ledger.write_text(text + 'include "accruals/*.bean"\n', encoding="utf-8")
    assert main([str(ledger)]) == 0
    for year in ("2025", "2026"):
        written = (tmp_path / "accruals" / f"{year}.bean").read_text(encoding="utf-8")
        assert f"{year}-01-31" in written
        assert written.count("Tithing on") == 1
    assert not loader.load_file(str(ledger))[1]


def test_reset_can_change_the_file(tmp_path: Path) -> None:
    ledger = tmp_path / "main.beancount"
    reset = '2026-01-01 custom "tithing" "reset"\n  output: "second.bean"\n'
    includes = 'include "tithing.bean"\ninclude "second.bean"\n'
    first = TWO_YEARS.replace('"start"\n', '"start"\n  output: "tithing.bean"\n')
    ledger.write_text(ACCOUNTS + first + reset + includes, encoding="utf-8")
    assert main([str(ledger)]) == 0
    first = (tmp_path / "tithing.bean").read_text(encoding="utf-8")
    second = (tmp_path / "second.bean").read_text(encoding="utf-8")
    # clearing the old balance belongs with the old accruals
    assert "2025-01-31" in first
    assert "2025-12-31" in first
    assert "2026-01-31" not in first
    assert "2026-01-31" in second
    assert "2025" not in second
    assert not loader.load_file(str(ledger))[1]


def test_renaming_the_file_does_not_count_twice(tmp_path: Path) -> None:
    ledger = tmp_path / "main.beancount"
    old = TWO_YEARS.replace('"start"\n', '"start"\n  output: "tithing.bean"\n')
    text = ACCOUNTS + old + 'include "tithing.bean"\n'
    ledger.write_text(text, encoding="utf-8")
    assert main([str(ledger)]) == 0

    text = text.replace('output: "tithing.bean"', 'output: "new.bean"')
    ledger.write_text(text + 'include "new.bean"\n', encoding="utf-8")
    assert main([str(ledger), "--check"]) == 1
    assert main([str(ledger)]) == 0
    assert "Tithing on" not in (tmp_path / "tithing.bean").read_text(encoding="utf-8")
    entries, errors, _ = loader.load_file(str(ledger))
    assert not errors
    assert sum(isinstance(entry, Transaction) for entry in entries) == 4


@pytest.fixture
def nested(tmp_path: Path) -> Path:
    """A ledger that includes the settings, which include the accruals."""
    main_file = tmp_path / "main.beancount"
    main_file.write_text(
        ACCOUNTS
        + 'plugin "minchin.beancount.tithing"\ninclude "church/tithing.bean"\n'
        + PAY,
        encoding="utf-8",
    )
    settings = tmp_path / "church" / "tithing.bean"
    settings.parent.mkdir()
    settings.write_text(
        'include "tithing-*.bean"\n'
        '2020-01-01 custom "fava-extension" "minchin.beancount.tithing.fava_ext"\n'
        + START,
        encoding="utf-8",
    )
    return main_file


def test_one_include_turns_it_off(nested: Path) -> None:
    assert main([str(nested)]) == 0
    # the accruals go beside the settings, not beside the main file
    assert (nested.parent / "church" / "tithing-2026.bean").exists()
    assert not list(nested.parent.glob("tithing*"))
    entries, errors, _ = loader.load_file(str(nested))
    assert not errors
    assert sum(isinstance(entry, Transaction) for entry in entries) == 2

    text = nested.read_text(encoding="utf-8")
    text = text.replace('include "church/tithing.bean"\n', "")
    nested.write_text(text, encoding="utf-8")
    entries, errors, _ = loader.load_file(str(nested))
    assert not errors
    (pay,) = [entry for entry in entries if isinstance(entry, Transaction)]
    assert not pay.links


def test_keeps_settings_written_into_a_generated_file(nested: Path) -> None:
    assert main([str(nested)]) == 0
    settings = nested.parent / "church" / "tithing.bean"
    generated = settings.with_name("tithing-2026.bean").read_text(encoding="utf-8")
    text = generated + START + '  output: "new.bean"\n'
    settings.write_text(text, encoding="utf-8")
    assert main([str(nested)]) == 1
    assert settings.read_text(encoding="utf-8") == text


def test_fava_page_with_nested_files(nested: Path) -> None:
    from fava.application import create_app

    settings = nested.parent / "church" / "tithing.bean"
    text = settings.read_text(encoding="utf-8")
    text = text.replace('include "tithing-*.bean"\n', "")
    settings.write_text(text, encoding="utf-8")
    text = nested.read_text(encoding="utf-8")
    nested.write_text(text.replace("plugin", ";plugin"), encoding="utf-8")

    client = create_app([nested], load=True).test_client()
    slug = client.get("/").headers["Location"].strip("/").split("/")[0]
    url = f"/{slug}/extension/TithingLedger/"
    assert client.post(url + "update", json={}).status_code == 200
    page = client.get(url).text
    assert "<code>tithing.bean</code> also needs this line" in page
    assert 'include "tithing-2026.bean"' in page
    assert "Your main ledger file needs this line" in page


def test_leaves_other_files_alone(ledger: Path) -> None:
    output = ledger.with_name("tithing-2026.bean")
    output.write_text("; my own notes\n", encoding="utf-8")
    assert main([str(ledger)]) == 1
    assert output.read_text(encoding="utf-8") == "; my own notes\n"


def test_fava_page(ledger: Path) -> None:
    from fava.application import create_app

    client = create_app([ledger], load=True).test_client()
    slug = client.get("/").headers["Location"].strip("/").split("/")[0]
    url = f"/{slug}/extension/TithingLedger/"
    page = client.get(url)
    assert page.status_code == 200
    assert "Balance Forward" in page.text
    assert "tithing-update" in page.text

    assert client.post(url + "update").status_code == 415
    assert not ledger.with_name("tithing-2026.bean").exists()
    assert client.post(url + "update", json={}).status_code == 200
    assert ledger.with_name("tithing-2026.bean").exists()
    page = client.get(url)
    assert "up to date (written" in page.text
    assert "tithing-update" in page.text

    # the button uses what is on disk now, even if Fava hasn't noticed it yet
    text = ledger.read_text(encoding="utf-8").replace('"Pay"', '"Wages"')
    ledger.write_text(text, encoding="utf-8")
    assert client.post(url + "update", json={}).status_code == 200
    assert "Wages" in ledger.with_name("tithing-2026.bean").read_text(encoding="utf-8")
    assert "up to date (written" in client.get(url).text

    assert "comparison only" in client.get(url + "?mode=net-worth").text
    assert client.get(url + "?mode=nonsense").status_code == 200


def test_time_filter_rolls_into_balance_forward(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = run(START + PAY + PAYMENT)
    dates = SimpleNamespace(
        begin=datetime.date(2026, 2, 1), end=datetime.date(2026, 3, 1)
    )
    monkeypatch.setattr(
        "minchin.beancount.tithing.fava_ext.g",
        SimpleNamespace(filtered=SimpleNamespace(date_range=dates)),
    )
    (statement,) = TithingLedger.statements(None, result)
    assert statement.opening == 100
    assert [row.kind for row in statement.rows] == ["payment"]
    assert statement.closing == 40
