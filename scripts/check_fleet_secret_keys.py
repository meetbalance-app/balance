#!/usr/bin/env python3
"""No two instances on one host may share a SECRET_KEY, and none may run on a placeholder (#1121).

One SECRET_KEY signs the login challenge — `f"{user_id}:{expiry}:{nonce}"` under HMAC — and encrypts
everything at rest (TOTP secrets, notification channels, the `.bkp` backup). `user_id` is `1` in
every instance, so a challenge minted by instance A verifies at instance B the moment both carry
the same key: two customers with one cryptographic identity. Minting a fresh key per `.env` is a
provisioning step (`install.sh`, `rotate_secret --auto`), and nothing checked afterwards that it
happened. One copied `.env` — a template that kept a real key, a restore from the wrong backup —
and the fleet is joined at the hip without a word said.

This reads the fleet's `.env` files and says so. It hashes the VALUE of `SECRET_KEY=` (and of
`API_TOKEN=`, which is the same trust boundary for the frontend proxy) per instance, reports a
duplicate by the names of the instances that share it — never the value, never the hash — and
refuses a SECRET_KEY the backend's own validator would refuse: the placeholder family
`_SECRET_KEY_PLACEHOLDER_MARKERS` read from `backend/app/core/config.py` (parsed, not imported:
importing the settings module validates the host's own `.env`, which is not this script's
subject), a key under 32 characters, or a missing one.

An instance is named by the directory that holds its `.env` — `/srv/customers/<name>/backend/.env`
and `/srv/customers/<name>/.env` both read as `<name>`. Pass the files, or `--scan <dir>` to find
every `*/.env` and `*/backend/.env` one level down.

Read-only, stdlib only:
    python3 scripts/check_fleet_secret_keys.py --scan /srv/customers
    python3 scripts/check_fleet_secret_keys.py /srv/a/backend/.env /srv/b/backend/.env
Exit 1 on a shared or weak key, 2 when nothing could be measured.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "backend" / "app" / "core" / "config.py"
KEYS = ("SECRET_KEY", "API_TOKEN")
# Named without "secret" in it: CodeQL reads a SECRET_KEY-named constant as the key itself and
# flags the "shorter than 32 characters" line as logging a secret (PR #1265).
MIN_KEY_LENGTH = 32


def placeholder_markers(config: Path = CONFIG) -> tuple[str, ...]:
    """The placeholder family the backend refuses, read out of its source so the two cannot drift."""
    tree = ast.parse(config.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        if any(isinstance(t, ast.Name) and t.id == "_SECRET_KEY_PLACEHOLDER_MARKERS" for t in node.targets):
            value = ast.literal_eval(node.value)
            return tuple(str(v) for v in value)
    raise RuntimeError(f"_SECRET_KEY_PLACEHOLDER_MARKERS not found in {config}")


def instance_name(env: Path) -> str:
    parent = env.resolve().parent
    if parent.name == "backend":
        parent = parent.parent
    return parent.name or str(parent)


# A quoted value the way dotenv reads one: up to the matching quote, a backslash escaping the next
# character. What follows the closing quote — spaces and a `# comment` — is not part of it.
_QUOTED = re.compile(r"""(['"])((?:\\.|(?!\1)[^\\])*)\1""")


def read_values(env: Path) -> dict[str, str]:
    """The last assignment of each key, quotes and a trailing `# comment` stripped — the way dotenv
    reads it. An unquoted value ends at whitespace followed by `#`; a quoted one at its closing quote.
    A trailing comment used to stay in the value, so two instances on one key read as two (#1734).
    A blank and then `#` right after the `=` is an empty value and a comment (python-dotenv 1.2.4,
    as the shell readers read it since #2365); `KEY=#text`, with no blank, keeps the text."""
    found: dict[str, str] = {}
    for raw in env.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, _, value = line.partition("=")
        key = key.strip()
        if key not in KEYS:
            continue
        value = "" if re.match(r"\s+#", value) else value.strip()
        quoted = _QUOTED.match(value)
        value = quoted.group(2) if quoted else re.sub(r"\s+#.*", "", value).rstrip()
        found[key] = value
    return found


def key_weakness(value: str | None, markers: tuple[str, ...]) -> str | None:
    if not value:
        return "SECRET_KEY is missing or empty"
    if len(value) < MIN_KEY_LENGTH:
        return f"SECRET_KEY is shorter than {MIN_KEY_LENGTH} characters"
    lowered = value.lower()
    if any(marker in lowered for marker in markers):
        return "SECRET_KEY is from the placeholder family"
    return None


def findings(envs: list[Path], markers: tuple[str, ...]) -> tuple[list[str], list[str]]:
    """(shared-key lines, weak-key lines) — names only, never a value or a digest."""
    by_digest: dict[str, dict[str, list[str]]] = {key: defaultdict(list) for key in KEYS}
    weak: list[str] = []
    for env in envs:
        name = instance_name(env)
        values = read_values(env)
        reason = key_weakness(values.get("SECRET_KEY"), markers)
        if reason:
            weak.append(f"{name}: {reason}")
        for key in KEYS:
            value = values.get(key)
            if not value:
                continue
            digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
            by_digest[key][digest].append(name)
    shared: list[str] = []
    for key in KEYS:
        for names in by_digest[key].values():
            if len(names) > 1:
                shared.append(f"{key} shared by: {', '.join(sorted(names))}")
    return shared, weak


def scan(root: Path) -> list[Path]:
    envs: list[Path] = []
    for child in sorted(root.iterdir()):
        if not child.is_dir():
            continue
        for candidate in (child / ".env", child / "backend" / ".env"):
            if candidate.is_file():
                envs.append(candidate)
    return envs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("env", nargs="*", type=Path, help=".env files, one per instance")
    parser.add_argument("--scan", type=Path, help="directory whose children are instances")
    args = parser.parse_args(argv)

    envs = [p for p in args.env if p.is_file()]
    missing = [p for p in args.env if not p.is_file()]
    if args.scan is not None:
        if not args.scan.is_dir():
            print(f"[fleet-keys] {args.scan} is not a directory")
            return 2
        envs.extend(scan(args.scan))
    for path in missing:
        print(f"[fleet-keys] not a file, skipped: {path}")
    if not envs:
        print("[fleet-keys] nothing to measure — no .env files given or found")
        return 2

    shared, weak = findings(envs, placeholder_markers())
    if shared or weak:
        print(f"[fleet-keys] FAIL — {len(envs)} instances read, {len(shared)} shared key(s), {len(weak)} weak key(s):")
        for line in shared:
            print(f"  - {line}")
        for line in weak:
            print(f"  - {line}")
        print(
            "Fix: on each named instance run `python -m scripts.rotate_secret --auto` in its backend/ "
            "(it mints a fresh key and re-encrypts what the old one protected); a shared API_TOKEN is "
            "regenerated the same way the installer minted it. Never copy a .env between instances."
        )
        return 1
    print(f"[fleet-keys] OK — {len(envs)} instances, every SECRET_KEY and API_TOKEN distinct and none a placeholder")
    print("[fleet-keys] NOT measured: keys inside a running process or a backup — only the .env files named here.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
