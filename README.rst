Beancount Tithing
=================

A `Beancount <https://beancount.github.io/>`_ plugin and `Fava
<https://beancount.github.io/fava/>`_ page that track the tithing you owe and
the tithing you've paid.

- Works out tithing from your income (gross or net), or from the yearly increase
  in your net worth.
- Writes the accruals to their own file, each linked to the income it came from.
  Your own transactions are never changed.
- Turns on or off with a single ``include``.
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

Tithing takes three files. You write the first two:

.. code-block:: text

   main.beancount          your ledger
   └── tithing.bean        the settings
       └── tithing-2026.bean   the accruals, generated; one file per year

Add this to ``main.beancount``:

.. code-block:: beancount

   plugin "minchin.beancount.tithing"
   include "tithing.bean"

and put this in ``tithing.bean``, in the same folder:

.. code-block:: beancount

   include "tithing-*.bean"

   2026-01-01 custom "fava-extension" "minchin.beancount.tithing.fava_ext"

   2026-01-01 custom "tithing" "start"
     basis: "gross"
     income: "Income:Salary, Income:Interest"
     exclude: "Income:Gifts"

The ``plugin`` line has to be in the main file, because Beancount ignores plugins
in included files. If you use other plugins that change transactions, put this one
after them.

Then create the accruals, either with the button on Fava's *Tithing* page or
with:

.. code-block:: sh

   bean-tithing main.beancount

Until you do, Beancount reports that ``tithing-*.bean`` doesn't match any files.

There is a complete ledger to try in ``examples/example.beancount``.

Turning It Off
--------------

Take ``include "tithing.bean"`` out of the main file. The settings, the accruals
and the Fava page all go with it, and the ``plugin`` line does nothing without
them. Put it back to turn tithing on again.

Your payments are still in the ledger, so for it to load without errors:

- open ``Liabilities:Tithing`` in the main file, as they are posted to it
- keep any ``balance`` checks of that account in ``tithing.bean``, as they depend
  on the accruals

Keeping It Up to Date
---------------------

The accruals are never updated by themselves. After you add, change or remove
income, press the button or run ``bean-tithing`` again. Until then, Fava and
``bean-check`` report that entries are missing or out of date, and the balance of
your tithing account is off. (The *Tithing* page itself is always worked out
afresh.)

The generated files are rewritten each time, so don't edit them. A file that this
package didn't write, or that you've added entries to, is never overwritten.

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
  worth, to compare them. Only the method in your settings is written to the
  file.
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
``output``        ``"tithing-{year}.bean"``  File for the accruals, relative to
                                             the file with the settings.
                                             ``{year}`` is replaced by each
                                             accrual's year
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

Choosing the Files
------------------

Each year's accruals get their own file, and ``include "tithing-*.bean"`` picks
them all up. To keep them somewhere else, or all in one file, change ``output``
and the ``include`` to match:

.. code-block:: beancount

   include "tithing-accruals.bean"

   2026-01-01 custom "tithing" "start"
     output: "tithing-accruals.bean"

You can also give a new ``output`` at a reset. Accruals from before the reset
stay in the old file, so keep including both.

The settings don't need a file of their own: they work in the main file too, with
the ``include`` of the accruals beside them.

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

Clearing the Balance
--------------------

To write off what you owe without paying it, such as after a hard year, add:

.. code-block:: beancount

   2026-12-31 custom "tithing" "clear"

This brings the balance to zero at the end of that day, whether it was owed or
prepaid, and carries on with the same settings. Anything that accrued that day is
cleared too, so with ``"net-worth"``, December 31 includes that year's tithing. A
date in the future does nothing until it comes.

It's a line of its own on the statement, *Cleared without payment*, and isn't
counted as tithing paid. The accrual is taken back from ``Expenses:Tithing``. To
bring back the balance, delete the line and update.

Starting Again
--------------

A reset clears the balance in the same way, and can change the settings too. It
clears whatever is owed or prepaid, as of the day before, and starts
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
- In a year of decrease, nothing is owed and nothing is refunded. Any balance
  from before carries forward; see `Clearing the Balance`_ to write it off.
- The loss doesn't carry over, either. If your net worth falls by 10,000 and
  recovers the next year, the recovery is an increase of 10,000.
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

"... entries in tithing-\*.bean are missing or out of date"
   Update the file. If that doesn't help, check that ``tithing.bean`` includes it.

"... has entries that beancount-tithing didn't generate"
   ``output`` names a file with entries of your own, such as the settings. Move
   them, or change ``output``. If it's an old generated file that you've reused for
   your settings, delete the generated entries from it.

Income has no ``^tithing-...`` link, and nothing is reported as out of date
   The ``plugin`` line is missing from the main file.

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
