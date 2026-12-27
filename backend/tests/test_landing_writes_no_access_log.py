"""The landing site's server writes no line per request (#487, the owner's answer of 2 October 2026).

`main.start_landing` spawns uvicorn over the built landing with uvicorn's defaults, and uvicorn's
default is an access log: one line per request, naming the address it came from and the page,
written to the output the backend's journal captures. That address is the visitor's only with
nothing or a same-host proxy in front (uvicorn believes forwarded headers from loopback alone);
behind an off-box proxy it is the proxy's. The line passed no redaction filter, and the privacy
page named it as one of two things that skip it. The owner chose to switch it off rather than
keep it: the landing server is started without an access log,
and the dashboard backend keeps its own logging (its unit runs with `--no-access-log`, and its
middleware writes only failed or slow requests, through the redaction filter).

This reads the command `start_landing` hands to the process it spawns, and lets uvicorn's own
command line read it, so no server is started and no port is bound.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from uvicorn.main import main as uvicorn_cli

from app import main
from app.core.config import get_settings


class _Spawned:
    """What `subprocess.Popen` hands back, as far as `start_landing` reads it."""

    pid = 4_000_000


def _landing_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[list[str]] = []

    def spawn(args: list[str], **_kwargs: Any) -> _Spawned:
        seen.append(list(args))
        return _Spawned()

    monkeypatch.setattr(main.subprocess, "Popen", spawn)
    main.start_landing(get_settings(), pid_file=tmp_path / "landing.pid")
    assert len(seen) == 1, f"start_landing spawned {len(seen)} processes"
    return seen[0]


def test_the_landing_server_is_started_without_an_access_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    command = _landing_command(tmp_path, monkeypatch)
    assert command[1:4] == ["-m", "uvicorn", "app.landing_static:app"], command
    # uvicorn parses the arguments the way the spawned server will; nothing runs.
    params = uvicorn_cli.make_context("uvicorn", command[3:]).params
    assert params["access_log"] is False, f"the landing server writes a line per request: {command}"


PRIVACY_SOURCE = Path(__file__).resolve().parents[2] / "landing" / "src" / "legal.ts"


def test_the_legal_text_names_no_line_per_request_as_unfiltered() -> None:
    """With that line gone, no sentence of the legal text may name a line per request among what
    skips the redaction filter. Since the owner's decision of 6 October 2026 the privacy page covers
    only the website and the waitlist, so the sentence about Balance Cloud's own log is out until
    Cloud brings it back; when it does, it names the error output and no request. Read from the
    source, because the legal pages are built only while their switches are on, and a page published
    later would otherwise name a log the server does not keep with every other gate green."""
    text = PRIVACY_SOURCE.read_text(encoding="utf-8")
    sentences = re.findall(r"[^.?!\"]*\bnot pass that filter\b[^.?!\"]*[.?!]", text)
    assert len(sentences) <= 1, f"the legal text names what skips the filter {len(sentences)} times"
    for sentence in sentences:
        assert "error output" in sentence, sentence
        assert "request" not in sentence, f"the legal text still names a line per request: {sentence}"
