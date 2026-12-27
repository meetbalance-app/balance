"""`scripts/check_fleet_secret_keys.py` — a shared or placeholder SECRET_KEY across instances is red (#1121).

Three fixture instances, two of which carry the same key: the check must exit non-zero, name the
two, and print neither a key nor a digest of one. The placeholder family is read out of the
backend's own `config.py`, so a marker added there is refused here without a second list.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "check_fleet_secret_keys",
    Path(__file__).resolve().parents[2] / "scripts" / "check_fleet_secret_keys.py",
)
assert _SPEC and _SPEC.loader
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)

KEY_A = "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0c1d2e3f4"
KEY_B = "f9e8d7c6b5a4f3e2d1c0b9a8f7e6d5c4b3a2f1e0d9c8b7a6"
PROXY_VALUE = "tok-0011223344556677889900aabbccddeeff"  # a fixture, not a credential


def _instance(root: Path, name: str, secret: str, token: str, *, nested: bool = True) -> Path:
    env = root / name / ("backend/.env" if nested else ".env")
    env.parent.mkdir(parents=True)
    env.write_text(f"# {name}\nSECRET_KEY={secret}\nAPI_TOKEN={token}\nDEBUG=false\n", encoding="utf-8")
    return env


def test_two_instances_on_one_key_are_named_and_the_key_is_not(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    envs = [
        _instance(tmp_path, "alpha", KEY_A, PROXY_VALUE + "1"),
        _instance(tmp_path, "bravo", KEY_A, PROXY_VALUE + "2"),
        _instance(tmp_path, "charlie", KEY_B, PROXY_VALUE + "3", nested=False),
    ]
    assert _MODULE.main([str(p) for p in envs]) == 1
    out = capsys.readouterr().out
    assert "SECRET_KEY shared by: alpha, bravo" in out
    assert "charlie" not in out.split("shared by:")[1].splitlines()[0]
    assert KEY_A not in out and KEY_B not in out
    assert _MODULE.hashlib.sha256(KEY_A.encode()).hexdigest()[:12] not in out


def test_three_distinct_keys_pass(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    envs = [
        _instance(tmp_path, "alpha", KEY_A, PROXY_VALUE + "1"),
        _instance(tmp_path, "bravo", KEY_B, PROXY_VALUE + "2"),
        _instance(tmp_path, "charlie", KEY_A[::-1], PROXY_VALUE + "3"),
    ]
    assert _MODULE.main([str(p) for p in envs]) == 0
    assert "OK — 3 instances" in capsys.readouterr().out


def test_a_shared_api_token_is_red_on_its_own(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    envs = [
        _instance(tmp_path, "alpha", KEY_A, PROXY_VALUE),
        _instance(tmp_path, "bravo", KEY_B, PROXY_VALUE),
    ]
    assert _MODULE.main([str(p) for p in envs]) == 1
    out = capsys.readouterr().out
    assert "API_TOKEN shared by: alpha, bravo" in out
    assert "SECRET_KEY shared" not in out
    assert PROXY_VALUE not in out


def test_the_placeholder_family_comes_from_config_py(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    markers = _MODULE.placeholder_markers()
    assert "change-this" in markers and "placeholder" in markers
    envs = [
        _instance(tmp_path, "alpha", "change-this-to-a-long-random-value-please-now", PROXY_VALUE + "1"),
        _instance(tmp_path, "bravo", "short", PROXY_VALUE + "2"),
        _instance(tmp_path, "charlie", KEY_B, PROXY_VALUE + "3"),
    ]
    assert _MODULE.main([str(p) for p in envs]) == 1
    out = capsys.readouterr().out
    assert "alpha: SECRET_KEY is from the placeholder family" in out
    assert "bravo: SECRET_KEY is shorter than 32 characters" in out
    assert "charlie" not in out
    assert "change-this-to-a-long" not in out


def test_scan_finds_both_env_shapes_one_level_down(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _instance(tmp_path, "alpha", KEY_A, PROXY_VALUE + "1")
    _instance(tmp_path, "bravo", KEY_A, PROXY_VALUE + "2", nested=False)
    (tmp_path / "not-an-instance").mkdir()
    assert _MODULE.main(["--scan", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "2 instances read" in out and "alpha, bravo" in out


def test_nothing_to_measure_is_its_own_exit_code(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _MODULE.main(["--scan", str(tmp_path)]) == 2
    assert "nothing to measure" in capsys.readouterr().out


# #1734: a trailing `# comment` hid a shared key. dotenv strips it, so the app reads the same key in
# both instances while this check read two different values. Measured against dotenv itself.
@pytest.mark.parametrize(
    "line",
    [
        f"SECRET_KEY={KEY_A} # rotated in September",
        f"SECRET_KEY={KEY_A}\t# rotated",
        f'SECRET_KEY="{KEY_A}" # rotated',
        f"SECRET_KEY='{KEY_A}'   # rotated",
        f"export SECRET_KEY={KEY_A}  # rotated",
    ],
)
def test_a_trailing_comment_does_not_hide_a_shared_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], line: str
) -> None:
    from dotenv import dotenv_values

    plain = _instance(tmp_path, "alpha", KEY_A, PROXY_VALUE + "1")
    commented = tmp_path / "bravo" / "backend" / ".env"
    commented.parent.mkdir(parents=True)
    commented.write_text(f"{line}\nAPI_TOKEN={PROXY_VALUE}2\n", encoding="utf-8")
    assert dotenv_values(commented)["SECRET_KEY"] == KEY_A  # what the app reads
    assert _MODULE.read_values(commented)["SECRET_KEY"] == KEY_A
    assert _MODULE.main([str(plain), str(commented)]) == 1
    assert "SECRET_KEY shared by: alpha, bravo" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("line", "value"),
    [
        (f"SECRET_KEY={KEY_A}#no-space-is-part-of-the-value", f"{KEY_A}#no-space-is-part-of-the-value"),
        (f'SECRET_KEY="{KEY_A} # inside the quotes"', f"{KEY_A} # inside the quotes"),
        (f"SECRET_KEY=#{KEY_A}", f"#{KEY_A}"),
        (f"SECRET_KEY= #{KEY_A}", ""),
        (f"SECRET_KEY = #{KEY_A}", ""),
        (f"SECRET_KEY=\t# {KEY_A}", ""),
    ],
)
def test_a_hash_reads_as_dotenv_reads_it(tmp_path: Path, line: str, value: str) -> None:
    from dotenv import dotenv_values

    env = tmp_path / ".env"
    env.write_text(line + "\n", encoding="utf-8")
    assert dotenv_values(env)["SECRET_KEY"] == value
    assert _MODULE.read_values(env)["SECRET_KEY"] == value
