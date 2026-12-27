"""The re-sort benchmark copies the files the engine reads beside a database of any name (#2152).

`config.beside_database` names the reader's model and its signature after the database unless that is
`balance.db` (#2100), and the benchmark copied the bare names alone: for any other database the model
stayed behind and the run reported it absent. The places model's state and the external model's
answers go through `beside_database` too (`places_model.state_path`, `model_answers.cache_path`), so
for a source of another name they are its own, not the bare-named files of a `balance.db` beside it
(#2175, item 10).
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from app.core.config import beside_database
from scripts import benchmark_recategorize


def test_a_database_not_named_balance_brings_its_model_to_the_copy(tmp_path: Path) -> None:
    source_dir, work = tmp_path / "ledger", tmp_path / "work"
    source_dir.mkdir()
    work.mkdir()
    source = source_dir / "other.db"
    with sqlite3.connect(source) as conn:
        conn.execute("CREATE TABLE marker (n INTEGER)")
    beside = {
        "other.categorization_model.pkl": b"model",
        "other.categorization_model.pkl.hmac": b"signature",
        "other.places_model.state.json": b'{"threshold": 0.9}',
        "other.model_proposals.json": b"{}",
        # A `balance.db` beside it keeps its own under the bare names; they are not this ledger's.
        "places_model.state.json": b'{"threshold": 0.1}',
        "model_proposals.json": b'{"stale": true}',
    }
    for name, body in beside.items():
        (source_dir / name).write_bytes(body)

    copy = benchmark_recategorize.fresh_copy(source, work)

    assert {
        "model": beside_database(copy, "categorization_model.pkl").read_bytes(),
        "signature": beside_database(copy, "categorization_model.pkl.hmac").read_bytes(),
        "places state": beside_database(copy, "places_model.state.json").read_bytes(),
        "answers": beside_database(copy, "model_proposals.json").read_bytes(),
    } == {"model": b"model", "signature": b"signature", "places state": b'{"threshold": 0.9}', "answers": b"{}"}
