# Copyright (c) 2026 William Minchin
"""
The Fava page: a statement of account for tithing.

Load it with ``custom "fava-extension" "minchin.beancount.tithing.fava_ext"``.
"""

from __future__ import annotations

from dataclasses import dataclass
import datetime
from decimal import Decimal
import os
from pathlib import Path

from fava.context import g
from fava.ext import FavaExtensionBase, extension_endpoint
from flask import Response, jsonify, request

from .config import MODES
from .engine import Period, Result, Row, compute
from .output import NotGeneratedError, by_file, count_stale, write


@dataclass
class Statement:
    """The part of a period that Fava's time filter lets through."""

    period: Period
    opening: Decimal
    rows: list[Row]

    @property
    def closing(self) -> Decimal:
        """What is owed at the end; negative if prepaid."""
        return self.rows[-1].balance if self.rows else self.opening

    @property
    def projected(self) -> Decimal | None:
        """What would be owed if the year ended today, in "net-worth" mode."""
        estimates = [row.estimate for row in self.rows if row.estimate is not None]
        return self.closing + sum(estimates) if estimates else None

    def total(self, *kinds: str) -> Decimal:
        """Total change in tithing owed, over these kinds of rows."""
        return sum(
            (row.tithing or Decimal() for row in self.rows if row.kind in kinds),
            Decimal(),
        )


class TithingLedger(FavaExtensionBase):
    """Adds the "Tithing" page."""

    report_title = "Tithing"
    has_js_module = True
    modes = MODES

    def result(self, mode: str | None = None) -> Result:
        """Work out the statement, optionally in the other mode."""
        return compute(
            self.ledger.all_entries,
            self.ledger.options,
            mode=mode if mode in MODES else None,
        )

    def statements(self, result: Result) -> list[Statement]:
        """
        The periods to show, newest first.

        Lines from before Fava's time filter are rolled into the balance forward.
        """
        dates = g.filtered.date_range
        statements = []
        for period in reversed(result.periods):
            if not dates:
                statements.append(Statement(period, period.opening, period.rows))
                continue
            if period.start >= dates.end or (period.end and period.end <= dates.begin):
                continue
            earlier = [row for row in period.rows if row.date < dates.begin]
            statements.append(
                Statement(
                    period,
                    earlier[-1].balance if earlier else period.opening,
                    [row for row in period.rows if dates.begin <= row.date < dates.end],
                )
            )
        return statements

    def paths(self, result: Result) -> list[Path]:
        """The files the accruals go in."""
        return list(by_file(result))

    def settings_file(self, result: Result) -> Path:
        """The file with the settings in use, which should include the others."""
        return Path(result.periods[-1].entry.meta["filename"]).resolve()

    def lacks_plugin(self) -> bool:
        """
        Whether the main ledger file doesn't load the plugin.

        Beancount ignores ``plugin`` lines in included files, and says nothing.
        """
        names = [name for name, _ in self.ledger.options["plugin"]]
        return "minchin.beancount.tithing" not in names

    def names(self, result: Result) -> list[str]:
        """The same files, as you'd include them beside the settings."""
        folder = self.settings_file(result).parent
        return [
            Path(os.path.relpath(path, folder)).as_posix()
            for path in self.paths(result)
        ]

    def needs_include(self, result: Result) -> list[str]:
        """The files that exist, but that the ledger doesn't include."""
        included = {Path(name).resolve() for name in self.ledger.options["include"]}
        return [
            name
            for name, path in zip(self.names(result), self.paths(result))
            if path.exists() and path not in included
        ]

    def updated(self, result: Result) -> str | None:
        """When the files were last written."""
        times = [path.stat().st_mtime for path in self.paths(result) if path.exists()]
        if not times:
            return None
        written = datetime.datetime.fromtimestamp(max(times))
        return written.strftime("%Y-%m-%d %H:%M:%S")

    def stale(self, result: Result) -> int:
        """How many generated entries are out of date."""
        return count_stale(self.ledger.all_entries, result)

    @extension_endpoint("update", ["POST"])
    def update(self) -> Response:
        """Recalculate and write the accruals, for the button on the page."""
        # A page on another site can't send JSON here without the browser
        # asking first, so this stops it from pressing the button for you.
        if not request.is_json:
            return self._reply("Expected JSON.", 415)
        self.ledger.load_file()  # pick up anything just saved
        result = self.result()
        if not result.periods:
            return self._reply("Tithing isn't set up.", 400)
        try:
            write(self.ledger.all_entries, result)
        except (NotGeneratedError, OSError) as error:
            return self._reply(str(error), 409)
        # Fava doesn't watch a file that was missing when it loaded the ledger
        self.ledger.load_file()
        return jsonify({"data": "ok"})

    @staticmethod
    def _reply(message: str, status: int) -> Response:
        response = jsonify({"error": message})
        response.status_code = status
        return response
