"""The cases Semgrep's test mode holds the Python rules in balance.yml to (#1995).

A line under a rule-id annotation must be found by that rule, a line under an ok annotation must
not. CI runs the test beside the scan, so a rule that stops finding its own case fails there. This
file is not part of the app: the rules' `paths` keep the scan of the tree to `backend/app` and
`frontend/src`.
"""

import datetime

from sqlalchemy import text

TABLE = "accounts"


def opened_today():
    # ruleid: balance-date-today-outside-timezone
    return datetime.date.today()


def by_id(session, account_id):
    # ruleid: balance-sql-text-interpolates-a-value
    return session.execute(text(f"SELECT * FROM accounts WHERE id = {account_id}"))


def by_id_through_a_name(session, account_id):
    query = f"SELECT * FROM accounts WHERE id = {account_id}"
    # ruleid: balance-sql-text-interpolates-a-value
    return session.execute(text(query))


def by_name_through_a_name(session, name):
    query = "SELECT * FROM accounts WHERE name = '%s'" % name
    # ruleid: balance-sql-text-interpolates-a-value
    return session.execute(text(query))


def bound(session, account_id):
    # ok: balance-sql-text-interpolates-a-value
    return session.execute(text("SELECT * FROM accounts WHERE id = :id"), {"id": account_id})


def a_module_constant(session):
    query = f"SELECT count(*) FROM {TABLE}"
    # ok: balance-sql-text-interpolates-a-value
    return session.execute(text(query))
