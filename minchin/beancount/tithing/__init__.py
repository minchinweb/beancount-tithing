# Copyright (c) 2026 William Minchin
"""
Track tithing owed and paid in Beancount.

Load it with ``plugin "minchin.beancount.tithing"``. See ``README.rst``.
"""

from __future__ import annotations

from .plugin import tithing as tithing

__plugins__ = ("tithing",)

__title__ = "minchin.beancount.tithing"
__version__ = "0.1.0-dev"
__author__ = "William Minchin"
__license__ = "MIT"
__copyright__ = "Copyright 2026 William Minchin"
__url__ = "https://github.com/MinchinWeb/beancount-tithing"
