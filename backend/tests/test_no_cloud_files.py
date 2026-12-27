"""`scripts/check_no_cloud_files.py` keeps the hosting side of Balance Cloud out of this tree.

The cluster that hosts paying customers moved to a private repository on 10 October 2026, because
this one becomes public. The guard refuses a hosting path and a line naming something that only
exists on the cluster; the second rule is what catches a copy that was renamed. This file is
skipped by the guard itself, since every case below has to spell a forbidden name out.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load():
    path = REPO_ROOT / "scripts" / "check_no_cloud_files.py"
    spec = importlib.util.spec_from_file_location("check_no_cloud_files", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


GATE = _load()


@pytest.mark.parametrize(
    "path",
    [
        "deploy/cloud/docker-stack-core.yml",
        "deploy/cloud/entrypoint.sh",
        "cloud-dashboard/src/app/api/provision/route.ts",
        "stacks/docker-stack-customer.yml",
        "cloud-image/supervisord.conf",
        "docs/ops/cloud.md",
    ],
)
def test_hosting_paths_are_refused(path: str) -> None:
    assert GATE._denied_path(path) is not None


@pytest.mark.parametrize(
    "path",
    [
        "deploy/systemd/balance.service",
        "frontend/src/components/dashboard/kpi-hero.tsx",
        "docs/ops/incidents.md",
        "backend/app/api/v1/endpoints/dashboard.py",
    ],
)
def test_app_paths_are_left_alone(path: str) -> None:
    assert GATE._denied_path(path) is None


@pytest.mark.parametrize(
    "line",
    [
        "    - traefik.http.middlewares.sablier-x.plugin.sablier.sessionDuration=30m",
        "constraints: [node.hostname == balance-swarm-1]",
        "volumes: /mnt/san/balance-data/acme:/data",
        "image: 127.0.0.1:5000/meetbalance/app:cloud-master",
        "docker stack deploy -c docker-stack-customer.yml balance-acme",
    ],
)
def test_cluster_names_are_refused_under_any_filename(tmp_path: Path, line: str) -> None:
    (tmp_path / "innocent.yml").write_text(line + "\n", encoding="utf-8")
    findings = GATE._marker_findings(tmp_path, "innocent.yml")
    assert [f.rule_id for f in findings] == ["R2"]


def test_the_allow_marker_silences_one_line(tmp_path: Path) -> None:
    (tmp_path / "doc.md").write_text(
        "The hosting side runs sablier for scale-to-zero. balance:allow-cloud\n",
        encoding="utf-8",
    )
    assert GATE._marker_findings(tmp_path, "doc.md") == []


def test_a_refusal_names_where_but_not_what(tmp_path: Path) -> None:
    """CI output is published with this repository; a refusal must not carry the line it refuses."""
    secret_line = "image: 127.0.0.1:5000/meetbalance/app@sha256:deadbeef"
    (tmp_path / "copied.yml").write_text(secret_line + "\n", encoding="utf-8")
    findings = GATE._marker_findings(tmp_path, "copied.yml")
    assert len(findings) == 1
    rendered = f"{findings[0].path}:{findings[0].line_no} {findings[0].message}"
    assert "127.0.0.1:5000" not in rendered
    assert not hasattr(findings[0], "line")


def test_a_lockfile_is_not_read_for_markers(tmp_path: Path) -> None:
    (tmp_path / "package-lock.json").write_text('{"sablier": "1.8.0"}\n', encoding="utf-8")
    assert GATE._marker_findings(tmp_path, "package-lock.json") == []


def test_this_tree_holds_no_hosting_file() -> None:
    findings = GATE.run_scan(REPO_ROOT)
    assert findings == [], "\n".join(f"{f.path}:{f.line_no} {f.message}" for f in findings)
