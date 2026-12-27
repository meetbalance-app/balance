"""The ZAP baseline scan reads the dashboard over HTTPS, as the LAN is served (#1995).

The dashboard's listener answers the LAN over TLS and loopback in plain HTTP
(`frontend/lib/tls-listener.mjs`); the scan ran on the runner's loopback against `http://`, so the
headers it judged were the plain-HTTP answer no reader on the LAN gets. ZAP cannot run in this suite
(a container and the network); this holds the workflow to the shape that makes it read HTTPS.
"""

from __future__ import annotations

import re
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "zap-baseline.yml"
# The frontend's port comes from the job's environment: :3000 on GitHub's runners, offset per
# self-hosted slot so two slots on one machine do not collide.
PORT = "$ZAP_FRONTEND_PORT"


def _text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def test_the_scan_targets_https() -> None:
    targets = re.findall(r'^\s*target: "([^"]+)"', _text(), re.MULTILINE)
    assert targets == ["https://127.0.0.1:${{ env.ZAP_FRONTEND_PORT }}"]
    assert "ZAP_FRONTEND_PORT=$(( 3000 + off ))" in _text()


def test_the_frontend_it_scans_is_started_with_a_certificate() -> None:
    start = re.search(r"- name: Start frontend[^\n]*\n\s*run: \|\n(.*?)\n\n", _text(), re.DOTALL)
    assert start, "no step starts the frontend"
    body = start.group(1)
    assert re.search(r"TLS_CERT_FILE=\S+", body) and re.search(r"TLS_KEY_FILE=\S+", body)
    assert f"https://127.0.0.1:{PORT}/" in body, "the frontend is waited for over plain HTTP"
    assert f"http://127.0.0.1:{PORT}" not in body


def test_the_certificate_is_made_before_the_frontend_starts() -> None:
    text = _text()
    made = text.find("openssl req -x509")
    started = text.find("- name: Start frontend")
    assert 0 < made < started
    assert 'subjectAltName=IP:127.0.0.1' in text
