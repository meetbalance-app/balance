"""`scripts/check_migration_expand_only.py` reports every shrinking form, not only a plain-string DROP (#1732).

It read `op.execute(" … DROP …")` and nothing else: SQL wrapped in `sa.text(…)` — the form the
existing migrations use — a DROP at the start of the string or after a newline, a new column that
is NOT NULL with no server default, and a unique constraint all passed. A unique index, a check
constraint and a foreign key still passed after that (#1784). Each form below is a migration of
its own and each must be reported; the negatives must not be, and the real
`backend/alembic/versions/` must still pass.

The marker let a contraction through on its word alone, and the gate read `upgrade()`'s own body
and SQL written straight into the call (#1933). A marker now counts only in a revision whose
`upgrade_floor` names one of its ancestors, the helpers `upgrade()` uses are read as if they were
its body, and SQL held in a name, built with an f-string or sent through `exec_driver_sql` is read;
what cannot be read is refused unless marked. `%`, `.format` and `.replace` are read with their
arguments, SQL passed by keyword or in `DDL()` too, and a part the gate cannot follow counts as a
name only where a name or a value stands.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "check_migration_expand_only",
    Path(__file__).resolve().parents[2] / "scripts" / "check_migration_expand_only.py",
)
assert _SPEC and _SPEC.loader
CHECK = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(CHECK)

_HEAD = 'import sqlalchemy as sa\nfrom alembic import op\n\nrevision = "test_rev"\n\n\ndef upgrade() -> None:\n'

_IMPORTS = "import sqlalchemy as sa\nfrom alembic import op\n\n"
_FLOOR = 'upgrade_floor = "{floor}"\nupgrade_floor_refusal = "Update to the release that carries {floor} first."\n'


def _problems(tmp_path: Path, body: str) -> list[str]:
    path = tmp_path / "test_rev.py"
    path.write_text(_HEAD + body, encoding="utf-8")
    return CHECK.scan_file(path)[1]


def _chain(tmp_path: Path) -> None:
    """`base_rev` <- `mid_rev` <- the revision under test, and `side_rev` on a branch of its own."""
    for rev, down in (("base_rev", None), ("mid_rev", "base_rev"), ("side_rev", "base_rev")):
        (tmp_path / f"{rev}.py").write_text(
            f'revision = "{rev}"\ndown_revision = {down!r}\n\n\ndef upgrade() -> None:\n    pass\n',
            encoding="utf-8",
        )


def _module(tmp_path: Path, module: str) -> list[str]:
    """Scan a whole revision module (`revision = "test_rev"`, down from `mid_rev`) beside `_chain`."""
    _chain(tmp_path)
    path = tmp_path / "test_rev.py"
    path.write_text(_IMPORTS + 'revision = "test_rev"\ndown_revision = "mid_rev"\n' + module, encoding="utf-8")
    return CHECK.scan_file(path)[1]


_MARKED_DROP = (
    "\n\ndef upgrade() -> None:\n"
    '    op.drop_column("accounts", "legacy")  # balance:allow-contract readers gone in v0.4\n'
)


@pytest.mark.parametrize(
    "body",
    [
        pytest.param('    op.execute(sa.text("ALTER TABLE accounts DROP COLUMN legacy"))\n', id="sa.text"),
        pytest.param('    op.execute(text("ALTER TABLE accounts DROP COLUMN legacy"))\n', id="bare text"),
        pytest.param('    op.get_bind().execute(sa.text("DROP TABLE legacy"))\n', id="bind.execute"),
        pytest.param('    op.execute("DROP TABLE legacy")\n', id="DROP at the start"),
        pytest.param('    op.execute("""\nDROP TABLE legacy\n""")\n', id="DROP after a newline"),
        pytest.param('    op.execute("ALTER TABLE accounts\\nDROP COLUMN legacy")\n', id="DROP after \\n"),
        pytest.param('    op.execute(sa.text("ALTER TABLE accounts RENAME TO ledgers"))\n', id="RENAME in sa.text"),
        pytest.param(
            '    op.add_column("accounts", sa.Column("kind", sa.String(), nullable=False))\n',
            id="add_column NOT NULL, no default",
        ),
        pytest.param(
            '    with op.batch_alter_table("accounts") as batch_op:\n'
            '        batch_op.add_column(sa.Column("kind", sa.String(), nullable=False))\n',
            id="batch add_column NOT NULL, no default",
        ),
        pytest.param(
            '    op.create_unique_constraint("uq_accounts_iban", "accounts", ["iban"])\n',
            id="create_unique_constraint",
        ),
        pytest.param(
            '    with op.batch_alter_table("accounts") as batch_op:\n'
            '        batch_op.create_unique_constraint("uq_accounts_iban", ["iban"])\n',
            id="batch create_unique_constraint",
        ),
        # A unique index, a check constraint and a foreign key refuse a row the previous code may
        # still write, exactly as a unique constraint does (#1784).
        pytest.param(
            '    op.create_index("ix_accounts_iban", "accounts", ["iban"], unique=True)\n',
            id="create_index unique",
        ),
        pytest.param(
            '    with op.batch_alter_table("accounts") as batch_op:\n'
            '        batch_op.create_index("ix_accounts_iban", ["iban"], unique=True)\n',
            id="batch create_index unique",
        ),
        pytest.param(
            '    op.create_check_constraint("ck_accounts_kind", "accounts", "kind IN (\'a\', \'b\')")\n',
            id="create_check_constraint",
        ),
        pytest.param(
            '    with op.batch_alter_table("accounts") as batch_op:\n'
            '        batch_op.create_check_constraint("ck_accounts_kind", "kind IN (\'a\', \'b\')")\n',
            id="batch create_check_constraint",
        ),
        pytest.param(
            '    op.create_foreign_key("fk_accounts_owner", "accounts", "owners", ["owner_id"], ["id"])\n',
            id="create_foreign_key",
        ),
        pytest.param(
            '    with op.batch_alter_table("accounts") as batch_op:\n'
            '        batch_op.create_foreign_key("fk_accounts_owner", "owners", ["owner_id"], ["id"])\n',
            id="batch create_foreign_key",
        ),
        # The same contractions through SQLAlchemy's own objects, a view dropped, a trigger that
        # refuses a write, and a default taken away (#1995).
        pytest.param('    sa.Table("legacy", sa.MetaData()).drop(op.get_bind())\n', id="Table.drop"),
        pytest.param(
            '    legacy = sa.Table("legacy", sa.MetaData())\n    legacy.drop(op.get_bind(), checkfirst=True)\n',
            id="Table.drop through a name",
        ),
        pytest.param(
            '    accounts = sa.Table("accounts", sa.MetaData(), sa.Column("iban", sa.String()))\n'
            '    sa.Index("ix_accounts_iban", accounts.c.iban, unique=True).create(op.get_bind())\n',
            id="Index unique create",
        ),
        pytest.param(
            '    with op.batch_alter_table("accounts", recreate="always",\n'
            '                              table_args=(sa.UniqueConstraint("iban"),)) as batch_op:\n'
            '        batch_op.add_column(sa.Column("note", sa.String(), nullable=True))\n',
            id="batch table_args UniqueConstraint",
        ),
        pytest.param('    op.execute("DROP VIEW account_totals")\n', id="DROP VIEW"),
        pytest.param(
            '    op.execute("CREATE TRIGGER no_kind BEFORE INSERT ON accounts BEGIN '
            "SELECT RAISE(ABORT, 'kind required') WHERE NEW.kind IS NULL; END\")\n",
            id="a trigger that refuses a write",
        ),
        pytest.param('    op.alter_column("accounts", "kind", server_default=None)\n', id="server_default=None"),
    ],
)
def test_every_shrinking_form_is_reported(tmp_path: Path, body: str) -> None:
    assert _problems(tmp_path, body), f"not reported:\n{body}"


@pytest.mark.parametrize(
    "body",
    [
        pytest.param('    op.execute(sa.text("DROP TRIGGER IF EXISTS transactions_fts_ai"))\n', id="drop trigger"),
        pytest.param('    op.execute(sa.text("UPDATE accounts SET kind = \'cash\'"))\n', id="data update"),
        pytest.param(
            '    op.add_column("accounts", sa.Column("kind", sa.String(), nullable=False, server_default="cash"))\n',
            id="NOT NULL with a server default",
        ),
        pytest.param('    op.add_column("accounts", sa.Column("kind", sa.String(), nullable=True))\n', id="nullable"),
        pytest.param('    op.create_index("ix_accounts_iban", "accounts", ["iban"])\n', id="plain index"),
        pytest.param(
            '    op.create_index("ix_accounts_iban", "accounts", ["iban"], unique=False)\n',
            id="index unique=False",
        ),
        pytest.param(
            '    op.execute(sa.text("SELECT id FROM accounts WHERE iban IS NOT NULL"))\n', id="IS NOT NULL in a read"
        ),
        pytest.param(
            '    op.execute("CREATE TABLE notes (id INTEGER NOT NULL PRIMARY KEY, body TEXT NOT NULL)")\n',
            id="NOT NULL in a new table",
        ),
        pytest.param(
            '    op.execute("ALTER TABLE accounts ADD COLUMN kind TEXT NOT NULL DEFAULT \'cash\'")\n',
            id="raw NOT NULL with a default",
        ),
        pytest.param('    op.execute("CREATE INDEX ix_accounts_iban ON accounts (iban)")\n', id="raw plain index"),
        pytest.param(
            '    accounts = sa.table("accounts", sa.column("kind", sa.String()))\n'
            '    op.execute(accounts.update().where(accounts.c.kind.is_(None)).values(kind="cash"))\n',
            id="a SQLAlchemy statement, not SQL text",
        ),
        pytest.param(
            '    for trigger in ("transactions_fts_ai", "transactions_fts_ad"):\n'
            '        op.execute(sa.text(f"DROP TRIGGER IF EXISTS {trigger}"))\n',
            id="an f-string around a loop name",
        ),
        pytest.param(
            '    op.execute(f"UPDATE {settings.table} SET {settings.column} = NULL WHERE id IN ({settings.ids})")\n',
            id="unreadable names where names go",
        ),
        pytest.param(
            '    op.execute(f"UPDATE accounts SET note = \'moved to {settings.place}\' WHERE id = 1")\n',
            id="an unreadable value inside a quoted literal",
        ),
        pytest.param(
            '    op.execute("INSERT INTO policies (body) VALUES (\'{body}\')".format(\n'
            '        body=json.dumps(DEFAULTS).replace("\'", "\'\'"),\n    ))\n',
            id="an unreadable value through .format into a quoted literal",
        ),
        pytest.param(
            '    op.execute("DELETE FROM %s WHERE id = %d" % ("legacy_rows", 1))\n',
            id="a name and a number through %",
        ),
        pytest.param(
            '    op.execute(f"ALTER TABLE {settings.table} ADD COLUMN {settings.column} TEXT")\n',
            id="unreadable names in a new nullable column",
        ),
        pytest.param(
            '    notes = sa.Table("notes", sa.MetaData(), sa.Column("id", sa.Integer(), primary_key=True))\n'
            '    notes.create(op.get_bind())\n',
            id="Table.create, a new table",
        ),
        pytest.param(
            '    accounts = sa.Table("accounts", sa.MetaData(), sa.Column("iban", sa.String()))\n'
            '    sa.Index("ix_accounts_iban", accounts.c.iban).create(op.get_bind())\n',
            id="Index create, not unique",
        ),
        pytest.param(
            '    op.execute("CREATE TRIGGER keep_twin AFTER INSERT ON accounts BEGIN '
            'UPDATE accounts SET balance_minor = 0 WHERE id = NEW.id; END")\n',
            id="a trigger that keeps a twin in step",
        ),
        pytest.param('    op.alter_column("accounts", "kind", server_default="cash")\n', id="a default given"),
    ],
)
def test_an_expanding_form_is_not_reported(tmp_path: Path, body: str) -> None:
    assert _problems(tmp_path, body) == []


def test_a_marked_contraction_passes_with_a_floor_among_its_ancestors(tmp_path: Path) -> None:
    assert _module(tmp_path, _FLOOR.format(floor="base_rev") + _MARKED_DROP) == []


def test_a_marked_contraction_without_an_upgrade_floor_is_reported(tmp_path: Path) -> None:
    problems = _module(tmp_path, _MARKED_DROP)
    assert len(problems) == 1, problems
    assert "drop_column" in problems[0] and "upgrade_floor" in problems[0], problems


@pytest.mark.parametrize("floor", ["side_rev", "test_rev", "no_such_rev"])
def test_a_marked_contraction_with_a_floor_that_is_no_ancestor_is_reported(tmp_path: Path, floor: str) -> None:
    problems = _module(tmp_path, _FLOOR.format(floor=floor) + _MARKED_DROP)
    assert len(problems) == 1, problems
    assert f"upgrade_floor {floor!r}" in problems[0] and "ancestor" in problems[0], problems


def test_a_floor_without_its_refusal_is_reported(tmp_path: Path) -> None:
    problems = _module(tmp_path, 'upgrade_floor = "base_rev"\n' + _MARKED_DROP)
    assert len(problems) == 1 and "upgrade_floor_refusal" in problems[0], problems


@pytest.mark.parametrize(
    "module",
    [
        pytest.param(
            "\n\ndef _drop() -> None:\n"
            '    op.drop_column("accounts", "legacy")\n'
            "\n\ndef upgrade() -> None:\n    _drop()\n",
            id="drop_column in a helper",
        ),
        pytest.param(
            "\n\ndef _inner() -> None:\n"
            '    with op.batch_alter_table("accounts") as batch_op:\n'
            '        batch_op.drop_column("legacy")\n'
            "\n\ndef _outer() -> None:\n    _inner()\n"
            "\n\ndef upgrade() -> None:\n    _outer()\n",
            id="drop_column two helpers down",
        ),
        pytest.param(
            "\n\ndef _drop(table: str) -> None:\n"
            '    op.drop_table(table)\n'
            "\n\ndef upgrade() -> None:\n    for step in (_drop,):\n        step(\"legacy\")\n",
            id="a helper used as a value",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n    sql = "ALTER TABLE accounts DROP COLUMN legacy"\n    op.execute(sql)\n',
            id="DROP COLUMN in a local variable",
        ),
        pytest.param(
            '_SQL = "ALTER TABLE accounts DROP COLUMN legacy"\n\n\ndef upgrade() -> None:\n'
            "    op.execute(sa.text(_SQL))\n",
            id="DROP COLUMN in a module constant",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n    table, column = "accounts", "legacy"\n'
            '    op.execute(f"ALTER TABLE {table} DROP COLUMN {column}")\n',
            id="DROP COLUMN in an f-string",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n    verb = "DROP"\n'
            '    op.execute(f"ALTER TABLE accounts {verb} COLUMN legacy")\n',
            id="DROP from a name inside an f-string",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n    sql = "ALTER TABLE accounts "\n    sql += "DROP COLUMN legacy"\n'
            "    op.execute(sql)\n",
            id="DROP COLUMN appended",
        ),
        pytest.param(
            '_STEPS = (\n    "UPDATE accounts SET kind = \'cash\'",\n    "ALTER TABLE accounts DROP COLUMN legacy",\n)'
            "\n\n\ndef upgrade() -> None:\n    for statement in _STEPS:\n        op.execute(sa.text(statement))\n",
            id="DROP COLUMN in a loop over a module tuple",
        ),
        pytest.param(
            '\n\ndef _run(sql: str) -> None:\n    op.get_bind().execute(sa.text(sql))\n'
            '\n\ndef upgrade() -> None:\n    _run("ALTER TABLE accounts DROP COLUMN legacy")\n',
            id="DROP COLUMN through a helper's parameter",
        ),
        pytest.param(
            '\n\ndef _ddl(table: str) -> str:\n    return f"DROP TABLE {table}"\n'
            "\n\ndef upgrade() -> None:\n    op.execute(_ddl(\"legacy\"))\n",
            id="DROP TABLE returned by a helper",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n'
            '    op.get_bind().exec_driver_sql("ALTER TABLE accounts DROP COLUMN legacy")\n',
            id="exec_driver_sql",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n'
            '    op.execute(sa.text("DROP TABLE legacy WHERE 1 = :one").bindparams(one=1))\n',
            id="sa.text with bindparams",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n    op.execute("CREATE UNIQUE INDEX ux_accounts_iban ON accounts (iban)")\n',
            id="raw CREATE UNIQUE INDEX",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n    op.execute("ALTER TABLE accounts ADD COLUMN kind TEXT NOT NULL")\n',
            id="raw NOT NULL without a default",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n    op.execute("ALTER TABLE accounts {} COLUMN legacy".format("DROP"))\n',
            id="DROP passed in through .format",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n'
            '    op.execute("ALTER TABLE accounts {verb} COLUMN legacy".format(verb="DROP"))\n',
            id="DROP passed in through a .format keyword",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n    op.execute("ALTER TABLE accounts %s" % "DROP COLUMN legacy")\n',
            id="DROP COLUMN passed in through %",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n'
            '    op.execute("ALTER TABLE %s %s COLUMN legacy" % ("accounts", "DROP"))\n',
            id="DROP passed in through a % tuple",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n    op.execute("KEEP TABLE legacy".replace("KEEP", "DROP"))\n',
            id="DROP put in by .replace",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n    op.execute(sqltext="ALTER TABLE accounts DROP COLUMN legacy")\n',
            id="op.execute(sqltext=...)",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n    op.execute(sa.text(text="DROP TABLE legacy"))\n',
            id="sa.text(text=...)",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n'
            '    op.get_bind().exec_driver_sql(statement="ALTER TABLE accounts DROP COLUMN legacy")\n',
            id="exec_driver_sql(statement=...)",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n    op.execute(sa.DDL("ALTER TABLE accounts DROP COLUMN legacy"))\n',
            id="sa.DDL",
        ),
    ],
)
def test_a_contraction_out_of_upgrades_own_lines_is_reported(tmp_path: Path, module: str) -> None:
    assert _module(tmp_path, module), f"not reported:\n{module}"


def test_a_helper_only_downgrade_uses_is_not_read(tmp_path: Path) -> None:
    module = (
        "\n\ndef _drop() -> None:\n"
        '    op.drop_column("accounts", "legacy")\n'
        "\n\ndef upgrade() -> None:\n    pass\n"
        "\n\ndef downgrade() -> None:\n    _drop()\n"
    )
    assert _module(tmp_path, module) == []


@pytest.mark.parametrize(
    "module",
    [
        pytest.param("\n\ndef upgrade() -> None:\n    op.execute(settings.statement)\n", id="an attribute"),
        pytest.param(
            "from somewhere import STATEMENT\n\n\ndef upgrade() -> None:\n    op.execute(sa.text(STATEMENT))\n",
            id="an imported name",
        ),
        pytest.param(
            "from somewhere import make_sql\n\n\ndef upgrade() -> None:\n    op.execute(make_sql())\n",
            id="a call from elsewhere",
        ),
        pytest.param(
            "\n\ndef upgrade() -> None:\n    for statement in settings.STATEMENTS:\n        op.execute(statement)\n",
            id="a loop over an attribute",
        ),
        pytest.param(
            'from somewhere import STATEMENT\n\n\ndef upgrade() -> None:\n    op.execute(sa.text(f"{STATEMENT}"))\n',
            id="an imported name as a whole f-string",
        ),
        pytest.param(
            'from somewhere import STATEMENT\n\n\ndef upgrade() -> None:\n    op.execute("{}".format(STATEMENT))\n',
            id="an imported name through .format",
        ),
        pytest.param(
            'from somewhere import STATEMENT\n\n\ndef upgrade() -> None:\n    op.execute("%s" % STATEMENT)\n',
            id="an imported name through %",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n    op.execute(f"ALTER TABLE accounts {settings.verb} COLUMN legacy")\n',
            id="an attribute where the verb goes",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n    op.execute(f"ALTER TABLE accounts {settings.clause}")\n',
            id="an attribute where a clause goes",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n    op.execute("ALTER TABLE accounts {}".format(settings.clause))\n',
            id="an attribute where a clause goes, through .format",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n    op.execute("ALTER TABLE accounts KEEP".replace("KEEP", settings.clause))\n',
            id="an attribute put in by .replace",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n    op.execute(f"ALTER TABLE {settings.rest}")\n',
            id="an attribute that ends an ALTER TABLE",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n    op.execute(f"ALTER TABLE accounts ADD COLUMN {settings.column}")\n',
            id="an attribute as a whole new column",
        ),
        pytest.param(
            '\n\ndef upgrade() -> None:\n    op.execute(f"ALTER TABLE accounts ADD COLUMN kind TEXT NOT {settings.word}")\n',
            id="an attribute after NOT",
        ),
    ],
)
def test_sql_the_gate_cannot_read_is_refused_unless_marked(tmp_path: Path, module: str) -> None:
    problems = _module(tmp_path, module)
    assert len(problems) == 1 and "cannot read" in problems[0], problems
    marked = "\n".join(
        line + "  # balance:allow-contract readers gone in v0.4" if "execute(" in line else line
        for line in module.splitlines()
    )
    assert _module(tmp_path, _FLOOR.format(floor="base_rev") + marked + "\n") == []


def test_the_real_migrations_still_pass(capsys: pytest.CaptureFixture[str]) -> None:
    assert CHECK.main([]) == 0, capsys.readouterr().out
