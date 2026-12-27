"""The sidecar copies beside `.env` are a ring of two per family (#1115)."""

from __future__ import annotations

from pathlib import Path

from scripts._env_sidecars import KEEP, prune_env_sidecars


def _plant(root: Path, names: list[str]) -> None:
    for name in names:
        (root / name).write_text("SECRET_KEY=old\n", encoding="utf-8")


def test_the_newest_two_per_family_survive_and_the_rest_are_returned(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("SECRET_KEY=now\n", encoding="utf-8")
    _plant(tmp_path, [
        ".env.bak-20260901120000", ".env.bak-20260902120000", ".env.bak-20260903120000",
        ".env.bak.20260602-204542", ".env.bak.20260915T100000Z", ".env.bak.20260915T110000Z",
        ".env.newkey.20260915T100000Z",
    ])

    removed = sorted(p.name for p in prune_env_sidecars(env))

    assert KEEP == 2
    assert removed == [".env.bak-20260901120000", ".env.bak.20260602-204542"]
    assert sorted(p.name for p in tmp_path.glob(".env.*")) == [
        ".env.bak-20260902120000", ".env.bak-20260903120000",
        ".env.bak.20260915T100000Z", ".env.bak.20260915T110000Z",
        ".env.newkey.20260915T100000Z",
    ]
    assert env.read_text(encoding="utf-8") == "SECRET_KEY=now\n", "the file itself is never touched"


def test_nothing_to_prune_is_nothing_removed(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("SECRET_KEY=now\n", encoding="utf-8")
    (tmp_path / ".env.example").write_text("SECRET_KEY=\n", encoding="utf-8")

    assert prune_env_sidecars(env) == []
    assert (tmp_path / ".env.example").exists(), "the example is not a sidecar"


def test_the_ring_beside_the_file_is_pruned_too(tmp_path: Path) -> None:
    """Since #1115 the copies live in `.env-backups/` beside `.env`; the ring rule reaches them."""
    env = tmp_path / ".env"
    env.write_text("SECRET_KEY=x\n")
    ring = tmp_path / ".env-backups"
    ring.mkdir()
    for name in (".env.bak-20260901120000", ".env.bak-20260902120000", ".env.bak-20260903120000"):
        (ring / name).write_text("SECRET_KEY=x\n")
    removed = sorted(p.name for p in prune_env_sidecars(env))
    assert removed == [".env.bak-20260901120000"]
    assert sorted(p.name for p in ring.iterdir()) == [".env.bak-20260902120000", ".env.bak-20260903120000"]
