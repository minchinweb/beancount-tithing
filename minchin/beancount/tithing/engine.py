# Copyright (c) 2026 William Minchin
"""
Works out what tithing is owed, and the statement of account.

Nothing here writes files or knows about Fava. ``compute`` takes the ledger's
directives and returns both the statement (for the Fava page) and the directives
that belong in the generated files.

In this module an amount of tithing is positive when it is owed. That is the
opposite of Beancount's sign for a liability account.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
import datetime
from decimal import ROUND_HALF_UP, Decimal
import hashlib
from typing import Any

from beancount.core import convert, prices
from beancount.core.amount import Amount
from beancount.core.data import (
    EMPTY_SET,
    Custom,
    Directive,
    Open,
    Posting,
    Transaction,
    new_metadata,
)
from beancount.core.inventory import Inventory

from .config import Change, Settings, TithingError, matches, read_changes

ZERO = Decimal()
CENT = Decimal("0.01")
ONE_DAY = datetime.timedelta(days=1)

GENERATED = "tithing-generated"  # marks the directives this package wrote
OPT_OUT = "tithing"  # `tithing: FALSE` leaves a transaction's income out
TAG = "tithing"


@dataclass
class Row:
    """One line of the statement."""

    date: datetime.date
    #: income, increase, estimate, payment, adjustment or cleared
    kind: str
    description: str
    #: Change in tithing owed; ``None`` if this line doesn't affect it.
    tithing: Decimal | None = None
    #: What an unfinished year would add if it ended today. Not in ``balance``.
    estimate: Decimal | None = None
    income: Decimal = ZERO
    deductions: Decimal = ZERO
    balance: Decimal = ZERO
    entry: Transaction | None = None
    #: How the amount was reached, as (label, amount).
    details: list[tuple[str, Decimal]] = field(default_factory=list)


@dataclass
class Period:
    """The statement from one start or reset up to the next."""

    start: datetime.date
    end: datetime.date | None  # exclusive
    settings: Settings
    entry: Custom  # the start or reset
    opening: Decimal = ZERO
    rows: list[Row] = field(default_factory=list)

    @property
    def closing(self) -> Decimal:
        """What is owed at the end; negative if prepaid."""
        return self.rows[-1].balance if self.rows else self.opening


@dataclass
class Result:
    """Everything ``compute`` works out."""

    periods: list[Period] = field(default_factory=list)
    #: What the generated files should hold.
    directives: list[Directive] = field(default_factory=list)
    #: The link shared with each accrual, by ``id()`` of the income transaction.
    links: dict[int, str] = field(default_factory=dict)
    #: The file each directive belongs in, by its ``id()``.
    outputs: dict[int, str] = field(default_factory=dict)
    #: The file in use now, which may have nothing in it yet.
    current_output: str = ""
    errors: list[TithingError] = field(default_factory=list)


def is_generated(entry: Directive) -> bool:
    """Whether a directive came from a generated file."""
    return bool(entry.meta and entry.meta.get(GENERATED))


def output_name(settings: Settings, date: datetime.date) -> str:
    """The file for a date's accruals."""
    return settings.output.replace("{year}", str(date.year))


def describe(entry: Transaction) -> str:
    """Payee and narration, on one line."""
    return " | ".join(part for part in (entry.payee, entry.narration) if part)


def round_money(number: Decimal) -> Decimal:
    """Round to the cent, with halves going away from zero."""
    return number.quantize(CENT, rounding=ROUND_HALF_UP)


class _Calculator:
    """Holds what the steps of ``compute`` share."""

    def __init__(
        self,
        entries: Sequence[Directive],
        options: dict[str, Any],
        changes: Sequence[Change],
        today: datetime.date,
    ) -> None:
        self.options = options
        self.changes = changes
        self.today = today
        self.prices = prices.build_price_map(entries)
        self.transactions = [
            entry
            for entry in entries
            if isinstance(entry, Transaction) and not is_generated(entry)
        ]
        self.opened = {
            entry.account
            for entry in entries
            if isinstance(entry, Open) and not is_generated(entry)
        }
        self.liabilities = {change.settings.liability for change in changes}
        self.expenses = {change.settings.expense for change in changes}
        self.result = Result()
        self.unpriced: set[tuple[str, str]] = set()
        self.seen_links: Counter[str] = Counter()

    # Values

    def error(self, entry: Directive, message: str) -> None:
        self.result.errors.append(
            TithingError(entry.meta, f"Tithing: {message}", entry)
        )

    def no_price(self, entry: Directive, currency: str, target: str) -> None:
        """Report a missing price, once per currency."""
        if (currency, target) not in self.unpriced:
            self.unpriced.add((currency, target))
            self.error(
                entry,
                f"no price to convert {currency} to {target}; it was left out",
            )

    def value(self, entry: Transaction, posting: Posting, currency: str) -> Decimal:
        """A posting's value on the day, preferring the rate it was booked at."""
        weight = convert.get_weight(posting)
        for amount in (posting.units, weight):
            if amount.currency == currency:
                return amount.number
        for amount in (posting.units, weight):
            converted = convert.convert_amount(
                amount, currency, self.prices, entry.date
            )
            if converted.currency == currency:
                return converted.number
        self.no_price(entry, posting.units.currency, currency)
        return ZERO

    def worth(
        self, held: Inventory, currency: str, date: datetime.date, change: Change
    ) -> Decimal:
        """Market value on a date, or cost where there is no price."""
        total = ZERO
        for position in held:
            amount = convert.convert_position(position, currency, self.prices, date)
            if amount.currency != currency:
                amount = convert.convert_amount(
                    convert.get_cost(position), currency, self.prices, date
                )
            if amount.currency == currency:
                total += amount.number
            else:
                self.no_price(change.entry, position.units.currency, currency)
        return total

    # Tithing already in the ledger

    def recorded(self, entry: Transaction, account: str, currency: str) -> Decimal:
        """How much a transaction changes what is owed in ``account``."""
        owed = ZERO
        for posting in entry.postings:
            if posting.account != account:
                continue
            if posting.units.currency != currency:
                self.error(
                    entry, f"{account} is kept in {currency}; this line was ignored"
                )
                continue
            owed -= posting.units.number
        return owed

    def owed_before(self, account: str, currency: str, date: datetime.date) -> Decimal:
        """The balance of a tithing account at the start of a day."""
        owed = ZERO
        for entry in [*self.transactions, *self.result.directives]:
            if not isinstance(entry, Transaction) or entry.date >= date:
                continue
            for posting in entry.postings:
                if posting.account == account and posting.units.currency == currency:
                    owed -= posting.units.number
        return owed

    # Generated directives

    def link(self, entry: Transaction) -> str:
        """
        Name the link between an income transaction and its accrual.

        It depends only on the transaction's contents, so it stays the same when
        the file around it changes.
        """
        content = repr(
            (
                entry.payee,
                entry.narration,
                [(posting.account, str(posting.units)) for posting in entry.postings],
            )
        )
        digest = hashlib.sha256(content.encode()).hexdigest()[:8]
        name = f"tithing-{entry.date}-{digest}"
        self.seen_links[name] += 1
        if self.seen_links[name] > 1:  # two identical transactions in a day
            name += f"-{self.seen_links[name]}"
        self.result.links[id(entry)] = name
        return name

    def generate(
        self,
        date: datetime.date,
        narration: str,
        owed: Decimal,
        settings: Settings,
        base: Decimal | None = None,
        links: Iterable[str] = EMPTY_SET,
    ) -> Transaction:
        """Add the transaction that raises (or lowers) what is owed."""
        meta = {GENERATED: True}
        if base is not None:
            meta["tithing-base"] = Amount(round_money(base), settings.currency)
            meta["tithing-rate"] = settings.rate
        entry = Transaction(
            new_metadata("<tithing>", 0, meta),
            date,
            "*",
            None,
            narration,
            frozenset([TAG]),
            frozenset(links),
            [
                Posting(account, Amount(number, settings.currency), *[None] * 4)
                for account, number in (
                    (settings.expense, owed),
                    (settings.liability, -owed),
                )
            ],
        )
        self.result.directives.append(entry)
        self.result.outputs[id(entry)] = output_name(settings, date)
        return entry

    # Statement rows

    def income_row(self, entry: Transaction, settings: Settings) -> Row | None:
        """The tithing on one transaction's income, if it has any."""
        income = deductions = ZERO
        for posting in entry.postings:
            if matches(posting.account, settings.exclude):
                continue
            if matches(posting.account, settings.income):
                income -= self.value(entry, posting, settings.currency)
            elif matches(posting.account, settings.deductions):
                deductions += self.value(entry, posting, settings.currency)
        is_net = settings.basis == "net"
        if not income and not (is_net and deductions):
            return None

        base = income - deductions if is_net else income
        owed = round_money(base * settings.rate)
        description = describe(entry)
        if owed:
            self.generate(
                entry.date,
                f"Tithing on: {description}",
                owed,
                settings,
                base,
                [self.link(entry)],
            )
        return Row(
            entry.date,
            "income",
            description,
            owed,
            income=income,
            deductions=deductions,
            entry=entry,
        )

    def income_rows(self, period: Period) -> list[Row]:
        """Rows for the "income" mode: one per transaction."""
        rows = []
        for entry in self.within(period.start, period.end):
            if entry.meta.get(OPT_OUT) is not False:
                rows.append(self.income_row(entry, period.settings))
        return [row for row in rows if row]

    def within(
        self, start: datetime.date, end: datetime.date | None
    ) -> list[Transaction]:
        return [
            entry
            for entry in self.transactions
            if start <= entry.date and (end is None or entry.date < end)
        ]

    def segments(self, period: Period) -> list[tuple[datetime.date, datetime.date]]:
        """Split a period into calendar years; the last may be unfinished."""
        segments = []
        start = period.start
        while start <= self.today and start != period.end:
            end = datetime.date(start.year + 1, 1, 1)
            if period.end:
                end = min(end, period.end)
            segments.append((start, end))
            start = end
        return segments

    def increase_rows(self, period: Period, change: Change) -> list[Row]:
        """Rows for the "net-worth" mode: one per calendar year."""
        settings = period.settings
        currency = settings.currency
        roots = {self.options["name_assets"], self.options["name_liabilities"]}

        def is_counted(account: str) -> bool:
            return (
                account.split(":")[0] in roots
                and account not in self.liabilities
                and not matches(account, settings.exclude)
            )

        rows = []
        held = Inventory()
        remaining = iter(self.transactions)
        pending = next(remaining, None)

        def hold_until(date: datetime.date) -> None:
            """Add everything dated before ``date`` to ``held``."""
            nonlocal pending
            while pending and pending.date < date:
                for posting in pending.postings:
                    if is_counted(posting.account):
                        held.add_position(posting)
                pending = next(remaining, None)

        hold_until(period.start)
        for start, end in self.segments(period):
            is_finished = end <= self.today
            end = min(end, self.today + ONE_DAY)
            last_day = end - ONE_DAY
            before = self.worth(held, currency, start - ONE_DAY, change)
            hold_until(end)
            after = self.worth(held, currency, last_day, change)
            paid, excluded, equity = self.not_increase(start, end, settings)

            increase = after - before + paid - excluded - equity
            details = [
                (f"Net worth, {start - ONE_DAY}", before),
                (f"Net worth, {last_day}", after),
                ("Add back tithing paid", paid),
                ("Less income that isn't counted", -excluded),
                ("Less opening balances and other equity", -equity),
            ]
            row = Row(
                last_day,
                "increase" if is_finished else "estimate",
                f"{'Decrease' if increase < 0 else 'Increase'} in net worth, "
                f"{start} to {last_day}",
                income=max(increase, ZERO),
                deductions=max(-increase, ZERO),
                details=details[:2] + [line for line in details[2:] if line[1]],
            )
            owed = round_money(max(increase, ZERO) * settings.rate)
            if is_finished:
                row.tithing = owed
                if owed:
                    self.generate(
                        last_day,
                        f"Tithing on: {row.description}",
                        owed,
                        settings,
                        increase,
                    )
            else:
                row.estimate = owed
            rows.append(row)
        return rows

    def not_increase(
        self, start: datetime.date, end: datetime.date, settings: Settings
    ) -> tuple[Decimal, Decimal, Decimal]:
        """
        Find changes in net worth that shouldn't change the tithing.

        Returns:
            Tithing paid, income that isn't counted, and equity put in (such as
            opening balances).
        """
        paid = excluded = equity = ZERO
        tithing_accounts = self.liabilities | self.expenses
        for entry in self.within(start, end):
            opted_out = entry.meta.get(OPT_OUT) is False
            for posting in entry.postings:
                account = posting.account
                root = account.split(":")[0]
                if account in tithing_accounts:
                    # a hand-written accrual touches both, and nets to nothing
                    paid += self.value(entry, posting, settings.currency)
                elif root == self.options["name_income"]:
                    if opted_out or matches(account, settings.exclude):
                        excluded -= self.value(entry, posting, settings.currency)
                elif root == self.options["name_equity"]:
                    equity -= self.value(entry, posting, settings.currency)
        return paid, excluded, equity

    def payment_rows(self, period: Period) -> list[Row]:
        """Rows for what was posted to the tithing account by hand."""
        settings = period.settings
        rows = []
        for entry in self.within(period.start, period.end):
            accounts = {posting.account for posting in entry.postings}
            if settings.liability not in accounts:
                if settings.expense in accounts and not self.liabilities & accounts:
                    self.error(
                        entry,
                        f"pay tithing to {settings.liability}, not "
                        f"{settings.expense}, or it is counted as an expense twice",
                    )
                continue
            owed = self.recorded(entry, settings.liability, settings.currency)
            if owed:
                kind = "payment" if owed < 0 else "adjustment"
                rows.append(Row(entry.date, kind, describe(entry), owed, entry=entry))
        return rows

    def clear(
        self, settings: Settings, account: str, day: datetime.date, text: str
    ) -> list[Row]:
        """
        Bring an account to zero at the end of a day, without a payment.

        Returns:
            The row for it, or nothing if the account is at zero already.
        """
        settings = replace(settings, liability=account)
        owed = self.owed_before(account, settings.currency, day + ONE_DAY)
        if not owed:
            return []
        self.generate(day, text, -owed, settings)
        return [Row(day, "cleared", text, -owed)]

    def run(self) -> Result:
        """Work through the periods in order."""
        for index, change in enumerate(self.changes):
            is_last = index + 1 == len(self.changes)
            settings = change.settings
            period = Period(
                change.date,
                None if is_last else self.changes[index + 1].date,
                settings,
                change.entry,
            )
            previous = self.result.periods[-1] if self.result.periods else None
            day_before = change.date - ONE_DAY
            reset_text = f"Tithing balance cleared by reset on {change.date}"
            if change.is_reset and previous:
                previous.rows += self.clear(
                    previous.settings,
                    previous.settings.liability,
                    day_before,
                    reset_text,
                )
                self.balance(previous)
            period.opening = self.owed_before(
                settings.liability, settings.currency, change.date
            )
            if change.is_reset:
                period.rows += self.clear(
                    settings, settings.liability, day_before, reset_text
                )

            if settings.mode == "income":
                rows = self.income_rows(period)
            else:
                rows = self.increase_rows(period, change)
            rows = self.payment_rows(period) + rows
            for day in change.clears:
                if day <= self.today:
                    text = "Tithing balance cleared"
                    rows += self.clear(settings, settings.liability, day, text)
            if settings.mode == "income":
                # within a day, income comes before the payment it leads to, and
                # clearing the balance stays last
                rows.sort(key=lambda row: (row.date, row.kind != "income"))
            else:
                rows.sort(key=lambda row: row.date)
            period.rows += rows
            self.balance(period)
            self.result.periods.append(period)

        if self.changes:
            settings = self.changes[-1].settings
            self.result.current_output = output_name(settings, self.today)
        self.result.directives.sort(key=lambda entry: entry.date)
        self.result.directives[:0] = self.opens()
        return self.result

    @staticmethod
    def balance(period: Period) -> None:
        """Fill in the running balance."""
        balance = period.opening
        for row in period.rows:
            balance += row.tithing or ZERO
            row.balance = balance

    def opens(self) -> list[Open]:
        """Open the tithing accounts, unless the ledger already does."""
        first: dict[str, Period] = {}
        for period in self.result.periods:
            for account in (period.settings.expense, period.settings.liability):
                if account not in self.opened:
                    first.setdefault(account, period)
        opens = []
        for account, period in first.items():
            meta = new_metadata("<tithing>", 0, {GENERATED: True})
            entry = Open(meta, period.start, account, None, None)
            opens.append(entry)
            self.result.outputs[id(entry)] = output_name(period.settings, period.start)
        return opens


def compute(
    entries: Sequence[Directive],
    options: dict[str, Any],
    *,
    today: datetime.date | None = None,
    mode: str | None = None,
) -> Result:
    """
    Work out the statement of account and the accruals.

    Args:
        entries: The ledger's directives, in date order. Any already generated
            by this package are ignored.
        options: Beancount's options map.
        today: Decides which years are finished, for the "net-worth" mode.
        mode: Use this mode throughout, whatever the settings say, to compare.

    Returns:
        The statement, the directives to write, and any errors.
    """
    today = today or datetime.date.today()
    changes, errors = read_changes(entries, options)
    # one set up ahead of time does nothing until its day comes
    changes = [change for change in changes if change.date <= today]
    if mode:
        changes = [
            replace(change, settings=replace(change.settings, mode=mode))
            for change in changes
        ]
    result = _Calculator(entries, options, changes, today).run()
    result.errors[:0] = errors
    return result
