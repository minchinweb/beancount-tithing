# Copyright (c) 2026 William Minchin
"""
Reads the settings, which live in the ledger as dated ``custom`` directives.

.. code-block:: beancount

   2026-01-01 custom "tithing" "start"
     basis: "net"
     deductions: "Expenses:Taxes"

   2027-01-01 custom "tithing" "reset"
     liability: Liabilities:TithingOwed

   2027-12-31 custom "tithing" "clear"
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
import datetime
from decimal import Decimal
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, NamedTuple

from beancount.core import account as account_lib
from beancount.core.data import Custom, Directive, Open

DIRECTIVE = "tithing"
MODES = ("income", "net-worth")
BASES = ("gross", "net")


class TithingError(NamedTuple):
    """A problem to report, in the shape Beancount and Fava expect."""

    source: dict[str, Any]
    message: str
    entry: Directive | None


@dataclass(frozen=True)
class Settings:
    """How tithing is worked out, from one start or reset to the next."""

    currency: str
    income: tuple[str, ...]
    mode: str = "income"
    basis: str = "gross"
    rate: Decimal = Decimal("0.10")
    exclude: tuple[str, ...] = ()
    deductions: tuple[str, ...] = ()
    expense: str = "Expenses:Tithing"
    liability: str = "Liabilities:Tithing"
    #: ``read_changes`` adds the folder of the file the settings are in.
    output: str = "tithing-{year}.bean"


@dataclass(frozen=True)
class Change:
    """A start or reset: the settings that apply from ``date``."""

    date: datetime.date
    is_reset: bool
    settings: Settings
    entry: Custom
    #: Days at the end of which the balance is cleared, with nothing else changed.
    clears: tuple[datetime.date, ...] = ()


def matches(account: str, patterns: Iterable[str]) -> bool:
    """
    Check an account against patterns.

    A pattern matches the account it names and everything beneath it. Each part
    may use ``*`` wildcards, e.g. ``Income:*:Gifts``.
    """
    parts = account.split(":")
    for pattern in patterns:
        wanted = pattern.split(":")
        if len(wanted) <= len(parts) and all(
            fnmatchcase(part, want) for part, want in zip(parts, wanted)
        ):
            return True
    return False


def _parse_value(key: str, value: Any) -> Any:
    """
    Check one setting and convert it to the type ``Settings`` holds.

    Raises:
        ValueError: If the value isn't usable.
    """
    if key == "rate":
        if not isinstance(value, Decimal) or not 0 < value <= 1:
            raise ValueError("'rate' must be a number between 0 and 1, e.g. 0.10")
        return value
    if not isinstance(value, str):
        raise ValueError(f"'{key}' must be text in quotes")
    if key in ("income", "exclude", "deductions"):
        return tuple(part.strip() for part in value.split(",") if part.strip())
    if key == "mode" and value not in MODES:
        raise ValueError(f"'mode' must be one of: {', '.join(MODES)}")
    if key == "basis" and value not in BASES:
        raise ValueError(f"'basis' must be one of: {', '.join(BASES)}")
    if key in ("expense", "liability") and not account_lib.is_valid(value):
        raise ValueError(f"'{key}' must be an account name, not '{value}'")
    if not value:
        raise ValueError(f"'{key}' can't be empty")
    return value


def _check_settings(settings: Settings, accounts: set[str]) -> list[str]:
    """List the problems with a complete set of settings."""
    problems = []
    if not settings.currency:
        problems.append(
            "no currency: set 'currency', or the 'operating_currency' option"
        )
    if settings.expense == settings.liability:
        problems.append("'expense' and 'liability' must be different accounts")
    if settings.mode == "income":
        if not settings.income:
            problems.append("'income' can't be empty")
        if settings.basis == "net" and not settings.deductions:
            problems.append(
                "basis 'net' needs 'deductions', e.g. deductions: \"Expenses:Taxes\""
            )
        # a typo here would silently leave income out
        for key in ("income", "deductions"):
            for pattern in getattr(settings, key):
                if not any(matches(account, [pattern]) for account in accounts):
                    problems.append(f"'{key}': no account matches '{pattern}'")
    return problems


def read_changes(
    entries: Iterable[Directive], options: dict[str, Any]
) -> tuple[list[Change], list[TithingError]]:
    """
    Read every ``custom "tithing"`` directive.

    A "clear" is kept with the start or reset it comes after. A setting left out of a reset keeps its value from before. If anything is
    wrong, no changes are returned: figures from half-read settings would
    mislead.

    Args:
        entries: The ledger's directives, in date order.
        options: Beancount's options map.

    Returns:
        The starts and resets in date order, and any errors.
    """
    entries = list(entries)
    accounts = {entry.account for entry in entries if isinstance(entry, Open)}
    currencies = options.get("operating_currency") or [""]
    settings = Settings(currency=currencies[0], income=(options["name_income"],))
    known = set(Settings.__dataclass_fields__)

    changes: list[Change] = []
    errors: list[TithingError] = []
    dates: set[datetime.date] = set()
    for entry in entries:
        if not isinstance(entry, Custom) or entry.type != DIRECTIVE:
            continue
        problems = []
        kind = entry.values[0].value if len(entry.values) == 1 else None
        if kind not in ("start", "reset", "clear"):
            problems.append('expected custom "tithing" "start", "reset" or "clear"')
        elif kind == "start" and changes:
            problems.append('already started; use "reset" to start again')
        elif kind == "clear" and not changes:
            problems.append('"clear" has to come after a "start"')
        if entry.date in dates:
            problems.append("only one start, reset or clear is allowed per day")
        dates.add(entry.date)

        values = {}
        for key, value in entry.meta.items():
            if key in ("filename", "lineno") or key.startswith("__"):
                continue
            if kind == "clear":
                problems.append(f"\"clear\" takes no settings, but has '{key}'")
                continue
            if key not in known:
                problems.append(
                    f"unknown setting '{key}' (known: {', '.join(sorted(known))})"
                )
                continue
            try:
                values[key] = _parse_value(key, value)
            except ValueError as error:
                problems.append(str(error))
        if "output" in values or not changes:
            # like an `include`, it is relative to the file it's written in
            folder = Path(entry.meta["filename"]).parent
            output = values.get("output", settings.output)
            values["output"] = str(folder / output)
        settings = replace(settings, **values)
        if not problems and kind != "clear":
            problems = _check_settings(settings, accounts)
        errors += [
            TithingError(entry.meta, f"Tithing: {problem}", entry)
            for problem in problems
        ]
        if kind != "clear":
            changes.append(Change(entry.date, kind == "reset", settings, entry))
        elif changes:
            clears = (*changes[-1].clears, entry.date)
            changes[-1] = replace(changes[-1], clears=clears)
    return ([] if errors else changes), errors
