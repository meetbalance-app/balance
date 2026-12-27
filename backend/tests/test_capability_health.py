"""Does this install let Balance write the things it is expected to write?

The four defects behind this all had the same shape: a write the sandbox forbids, discovered only
when a reader pressed a button, and reported to them as "Internal server error." A probe answers the
question BEFORE the button — and, unlike the four repairs, it keeps answering it for whatever is
added next.
"""
from __future__ import annotations

import errno
import os
from pathlib import Path

from app.services import capability_health


def test_a_writable_target_is_reported_as_writable(tmp_path: Path, monkeypatch) -> None:
    env = tmp_path / ".env"
    env.write_text("SECRET_KEY=x\n", encoding="utf-8")
    monkeypatch.setattr(capability_health, "ENV_FILE", env)
    monkeypatch.setattr(capability_health, "DATA_DIR", tmp_path)

    health = capability_health.collect()

    assert health.all_writable is True
    assert [t.name for t in health.targets if not t.writable] == []
    # The file is not changed by asking the question.
    assert env.read_text(encoding="utf-8") == "SECRET_KEY=x\n"


def test_a_refused_target_is_named_with_its_reason(tmp_path: Path, monkeypatch) -> None:
    """Both branches, because "reports no problem" also passes on a probe that does nothing."""
    env = tmp_path / ".env"
    env.write_text("SECRET_KEY=x\n", encoding="utf-8")
    monkeypatch.setattr(capability_health, "ENV_FILE", env)
    monkeypatch.setattr(capability_health, "DATA_DIR", tmp_path)

    real_open = os.open

    def refuse(path, flags, mode=0o777):  # noqa: ANN001, ANN202 - a stand-in for the kernel
        if str(path) == str(env):
            raise OSError(errno.EROFS, "Read-only file system", str(path))
        return real_open(path, flags, mode)

    monkeypatch.setattr(os, "open", refuse)

    health = capability_health.collect()

    assert health.all_writable is False
    refused = [t for t in health.targets if not t.writable]
    assert [t.name for t in refused] == ["config"]
    assert "Read-only file system" in (refused[0].reason or "")
    assert str(env) in refused[0].path


def test_a_missing_target_is_a_problem_and_not_a_crash(tmp_path: Path, monkeypatch) -> None:
    """A health check must not break the page it is drawn on."""
    monkeypatch.setattr(capability_health, "ENV_FILE", tmp_path / "nope" / ".env")
    monkeypatch.setattr(capability_health, "DATA_DIR", tmp_path / "nope" / "data")

    health = capability_health.collect()

    assert health.all_writable is False
    assert len(health.targets) == 2


def test_the_probe_never_raises(monkeypatch) -> None:
    """Same contract as backup_health.collect and history_health.collect."""

    def explode(*_args, **_kwargs):  # noqa: ANN002, ANN003, ANN202
        raise RuntimeError("something nobody predicted")

    monkeypatch.setattr(capability_health, "_probe", explode)

    health = capability_health.collect()

    assert health.all_writable is False
    assert health.targets == ()
