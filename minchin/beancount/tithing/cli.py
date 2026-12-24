# Copyright (c) 2026 William Minchin
"""The ``bean-tithing`` command, which writes `tithing.bean`."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path
import sys

from beancount import loader
from beancount.parser import printer

from .engine import compute
from .output import NotGeneratedError, count_stale, render, write


def main(argv: Sequence[str] | None = None) -> int:
    """
    Run the command.

    Returns:
        The exit code: 0 if all is well, 1 if not.
    """
    parser = argparse.ArgumentParser(
        prog="bean-tithing",
        description="Write tithing accruals for a Beancount ledger to their own file.",
    )
    parser.add_argument("ledger", type=Path, help="the main Beancount file")
    parser.add_argument(
        "--print",
        action="store_true",
        help="write nothing; print the accruals instead",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="write nothing; fail if the included file is out of date",
    )
    args = parser.parse_args(argv)

    entries, errors, options = loader.load_file(str(args.ledger.resolve()))
    result = compute(entries, options)
    if not result.periods:
        printer.print_errors(result.errors, file=sys.stderr)
        if not result.errors:
            print('No custom "tithing" "start" directive found.', file=sys.stderr)
        return 1

    if args.check:
        printer.print_errors(errors, file=sys.stderr)
        stale = count_stale(entries, result, options)
        print(f"{stale} entries out of date." if stale else "Up to date.")
        return 1 if stale or result.errors else 0
    if args.print:
        print(render(result.directives))
        return 0

    try:
        written = write(entries, result, options)
    except NotGeneratedError as error:
        print(error, file=sys.stderr)
        return 1
    for path, count in written.items():
        print(f"Wrote {count} entries to {path}")

    # Only what is still wrong with the new file in place is worth reporting.
    _, errors, _ = loader.load_file(str(args.ledger.resolve()))
    printer.print_errors(errors, file=sys.stderr)
    return 0
