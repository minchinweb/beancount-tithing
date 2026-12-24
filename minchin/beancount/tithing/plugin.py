# Copyright (c) 2026 William Minchin
"""
The Beancount plugin: links income to its accruals, and reports problems.

It never writes files. The links exist only in memory, so your own transactions
stay as you wrote them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from beancount.core.data import Directive

from .config import TithingError
from .engine import compute
from .output import count_stale


def tithing(
    entries: list[Directive], options_map: dict[str, Any]
) -> tuple[list[Directive], list[TithingError]]:
    """Beancount's entry point for the plugin."""
    result = compute(entries, options_map)
    errors = list(result.errors)
    if result.periods:
        stale = count_stale(entries, result)
        if stale:
            name = Path(result.periods[-1].settings.output).name.replace("{year}", "*")
            errors.append(
                TithingError(
                    {"filename": options_map["filename"], "lineno": 0},
                    f"Tithing: {stale} entries in {name} are missing or out of "
                    "date. Run `bean-tithing`, and check that the file is included.",
                    None,
                )
            )

    linked = []
    for entry in entries:
        link = result.links.get(id(entry))
        if link:
            entry = entry._replace(links=(entry.links or frozenset()) | {link})
        linked.append(entry)
    return linked, errors
