Beancount Tithing
=================

A `Beancount <https://beancount.github.io/>`_ plugin and `Fava
<https://beancount.github.io/fava/>`_ page that track the tithing you owe and
the tithing you've paid.

- Works out tithing from your income (gross or net), or from the yearly increase
  in your net worth.
- Writes the accruals to their own file, ``tithing.bean``, each linked to the
  income it came from. Your own transactions are never changed.
- Shows a one-page statement of account in Fava: income and deductions, with
  tithing credits, debits and the balance beside them.

What counts as income is between you and the Lord. This package only does the
arithmetic.

Setting Up
----------

.. code-block:: sh

   pip install "minchin.beancount.tithing[fava]"

or, from a copy of this repository, ``pip install ".[fava]"``. Leave out
``[fava]`` if you only want the command line.

Add this to your main ledger file:

.. code-block:: beancount

   plugin "minchin.beancount.tithing"
   include "tithing.bean"

   2026-01-01 custom "fava-extension" "minchin.beancount.tithing.fava_ext"

   2026-01-01 custom "tithing" "start"
     basis: "gross"
     income: "Income:Salary, Income:Interest"
     exclude: "Income:Gifts"

If you use other plugins that change transactions, put this one after them.

Then create ``tithing.bean``, either with the button on Fava's *Tithing* page or
with:

.. code-block:: sh

   bean-tithing main.beancount

Until you do, Beancount reports that the file is missing.

There is a complete ledger to try in ``examples/example.beancount``.

Keeping It Up to Date
---------------------

``tithing.bean`` is never updated by itself. After you add, change or remove
income, press the button or run ``bean-tithing`` again. Until then, Fava and
``bean-check`` report that entries are missing or out of date, and the balance of
your tithing account is off. (The *Tithing* page itself is always worked out
afresh.)

The whole file is rewritten each time, so don't edit it. A file that this package
didn't write is never overwritten.

Each accrual looks like this:

.. code-block:: beancount

   2026-01-31 * "Tithing on: Acme | January pay" #tithing ^tithing-2026-01-31-72cb2970
     tithing-generated: TRUE
     tithing-base: 4000.00 CAD
     tithing-rate: 0.10
     Expenses:Tithing      400.00 CAD
     Liabilities:Tithing  -400.00 CAD

The plugin gives the income transaction the same ``^tithing-...`` link when the
ledger is loaded, without writing it to your file. In Fava, click the link to see
the two together. The ``#tithing`` tag finds all the accruals.

The command has two options, and neither writes anything:

- ``bean-tithing main.beancount --check`` fails if anything is out of date.
- ``bean-tithing main.beancount --print`` prints the accruals.

Recording Payments
------------------

Pay tithing to the **liability** account:

.. code-block:: beancount

   2026-02-01 * "Ward" "Tithing for January"
     Liabilities:Tithing   400.00 CAD
     Assets:Chequing

The expense was already recorded when the tithing accrued, so paying to
``Expenses:Tithing`` would count it twice. You get an error if you do. For the
same reason, take donation totals for a tax return from the payments, not from
the expense account.

If you've been paying to ``Expenses:Tithing``, change the payments dated on or
after your ``"start"``. Earlier ones can stay as they are.

The Tithing Page
----------------

===================  =========================================================
Column               Meaning
===================  =========================================================
General, Credit      Income (or the year's increase in net worth)
General, Debit       Deductions
Tithing, Credit      Added to what you owe
Tithing, Debit       Taken off what you owe, mostly payments
Tithing, Balance     What you owe; negative if you've prepaid
===================  =========================================================

- The newest period, since the last start or reset, is at the top. Earlier ones
  are folded up below it.
- Fava's time filter works here: earlier lines are rolled into *Balance Forward*.
- Click a description to open the transaction.
- The links at the top show the same dates worked out from income or from net
  worth, to compare them. Only the method in your settings is written to
  ``tithing.bean``.
- For commas in large numbers, add ``option "render_commas" "TRUE"`` to your
  ledger.

Settings
--------

Settings go under the ``"start"`` directive, or under a ``"reset"`` to change
them later. All of them are optional.

================  =========================  ====================================
Setting           Default                    Meaning
================  =========================  ====================================
``mode``          ``"income"``               ``"income"`` or ``"net-worth"``
``basis``         ``"gross"``                ``"gross"``, or ``"net"`` of
                                             ``deductions``
``rate``          ``0.10``                   Share of the income that is tithed
``income``        ``"Income"``               Accounts that count as income
``exclude``       none                       Accounts that don't count
``deductions``    none                       Accounts taken off income for
                                             ``"net"``, e.g. ``"Expenses:Taxes"``
``expense``       ``Expenses:Tithing``       Where the accruals are expensed
``liability``     ``Liabilities:Tithing``    What you owe, and where you pay
``currency``      first operating currency   Other currencies are converted to it
``output``        ``"tithing.bean"``         File for the accruals, relative to
                                             the main ledger file. ``{year}`` is
                                             replaced by each accrual's year
================  =========================  ====================================

``income``, ``exclude`` and ``deductions`` take a list separated by commas. An
account includes everything beneath it, and ``*`` is a wildcard:
``"Income:*:Gifts"``.

The tithing accounts are opened for you if your ledger doesn't open them.

To leave out the income of a single transaction, give it ``tithing: FALSE``:

.. code-block:: beancount

   2026-03-10 * "Insurance" "Refund of last year's premium"
     tithing: FALSE
     Income:Other      -50.00 CAD
     Assets:Chequing

To tithe on the yearly increase in your net worth instead of on income:

.. code-block:: beancount

   2026-01-01 custom "tithing" "start"
     mode: "net-worth"
     exclude: "Income:Gifts, Assets:House"

A New File Each Year
--------------------

Put ``{year}`` in the file name, and include the files with a wildcard:

.. code-block:: beancount

   include "tithing-*.bean"

   2026-01-01 custom "tithing" "start"
     output: "tithing-{year}.bean"

You can also give a new ``output`` at a reset. Accruals from before the reset
stay in the old file, so keep including both.

Keep your old ``"start"`` and ``"reset"`` directives. The files are worked out
from them, so accruals for a period you remove are removed too.

If you rename the file without a reset, all the accruals move to the new one. The
old file is emptied if your ledger still includes it, so nothing is counted twice.

Gross for One, Net for Another
------------------------------

A couple can tithe on different bases and share one balance. Keep each person's
deductions in their own accounts, use ``"net"``, and list only the deductions of
the person who tithes on net:

.. code-block:: beancount

   2026-01-01 custom "tithing" "start"
     basis: "net"
     deductions: "Expenses:Taxes:Wife"

Nothing is taken off the other person's pay, so it's tithed on the gross amount.
The statement still says "net income", and doesn't show their deductions.

Deductions posted to an account that isn't listed, such as plain
``Expenses:Taxes``, aren't taken off, and there is no warning.

Starting Again
--------------

A reset clears whatever is owed or prepaid, as of the day before, and starts
from zero. Any setting can change at a reset, including the accounts. Settings
you leave out stay as they were.

.. code-block:: beancount

   2027-01-01 custom "tithing" "reset"
     basis: "net"
     deductions: "Expenses:Taxes"
     liability: Liabilities:TithingOwed

A ``"start"`` instead brings forward any balance already in the liability
account.

How It's Worked Out
-------------------

**Income, gross**: each transaction's income, times the rate, on the day.
Deductions appear on the statement but don't change the tithing.

**Income, net**: the same, less ``deductions``, wherever they appear. So a tax
bill lowers what you owe, and a tax refund raises it.

**Net worth**: worked out once per calendar year, dated December 31, as

.. code-block:: text

     net worth at the end of the year
   - net worth at the start
   + tithing paid during the year
   - income in the "exclude" accounts
   - opening balances and other equity

- Net worth is all assets and liabilities at market prices (or at cost, if there
  is no price), without the tithing account and anything in ``exclude``.
- Nothing is owed for a year of decrease, and the loss doesn't carry over to the
  next year.
- ``income`` isn't used.
- Moving money into an excluded asset looks like a decrease.
- The current year is shown as an estimate, with the balance you'd have if the
  year ended today. It isn't owed until the year ends.

**Other currencies**: income is converted at the price in the transaction, or at
the latest market price up to that day. Payments must be posted to the liability
account in the ``currency`` of the settings.

Amounts are rounded to the cent.

If Something's Wrong
--------------------

"... entries in tithing.bean are missing or out of date"
   Update the file. If that doesn't help, check that your ledger includes it.

"pay tithing to Liabilities:Tithing, not Expenses:Tithing"
   See `Recording Payments`_.

"no account matches ..."
   An account in ``income`` or ``deductions`` is misspelled, or was never opened.
   No tithing is worked out until every setting is right.

"no price to convert ..."
   Some income or assets are in another currency, with no price for it. They are
   left out until you add a ``price`` directive.

Working on This Package
-----------------------

.. code-block:: sh

   uv sync
   uv run invoke format
   uv run invoke check
   uv run fava examples/example.beancount

``config.py`` reads the settings, ``engine.py`` does the arithmetic, and
``output.py`` writes the files. ``plugin.py``, ``cli.py`` and ``fava_ext.py``
connect those to Beancount, the command line and Fava.
