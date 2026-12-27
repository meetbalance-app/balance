"""`scripts/check_outbound_clients.py`: every httpx client is judged at the connect or listed (#2264).

The gate's own `findings()` and `main()` run here over planted trees — a `backend/app` and the list
in `docs/rules/security.md` — never a re-implementation of its rules; and once over the real tree,
which must be clean.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

_HEAD = "### Outbound clients the connect judge does not see (#2264)\n\nText.\n\n| Client | Destination | Why |\n|---|---|---|\n"


def _gate():
    spec = importlib.util.spec_from_file_location("check_outbound_clients", REPO / "scripts" / "check_outbound_clients.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    gate = _gate()
    monkeypatch.setattr(gate, "REPO_ROOT", tmp_path)

    def put(path: str, text: str) -> None:
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def rows(*keys: str, tail: str = "\n### Next section\n") -> None:
        put("docs/rules/security.md", "# Security\n\n" + _HEAD + "".join(f"| `{k}` | a host | fixed |\n" for k in keys) + tail)

    rows()
    put("backend/app/__init__.py", "")
    return gate, put, rows


def test_the_real_tree_is_clean() -> None:
    assert _gate().main([]) == 0


def test_a_new_async_client_without_the_judge_is_refused(tree) -> None:
    gate, put, _ = tree
    put(
        "backend/app/services/sender.py",
        "import httpx\n\nasync def send(url):\n    async with httpx.AsyncClient(timeout=5) as client:\n        await client.get(url)\n",
    )
    problems = gate.findings()
    assert len(problems) == 1 and problems[0].startswith("backend/app/services/sender.py:4: ")
    assert "backend/app/services/sender.py::send" in problems[0]
    assert gate.main([]) == 1


@pytest.mark.parametrize(
    "source",
    [
        "import httpx as h\n\ndef send():\n    return h.Client()\n",
        "from httpx import AsyncClient as AC\n\ndef send():\n    return AC()\n",
        "import httpx\n\ndef send():\n    return httpx.post('https://example.org', json={})\n",
        "from httpx import stream\n\ndef send():\n    return stream('GET', 'https://example.org')\n",
        "def send():\n    import httpx\n    return httpx.Client(transport=None)\n",
        "import httpx\n\ndef send(t):\n    return httpx.AsyncClient(transport=t)\n",
        # A function of the same name that is not the judge's.
        "import httpx\n\ndef judged_transport():\n    return httpx.AsyncHTTPTransport()\n\n"
        "def send():\n    return httpx.AsyncClient(transport=judged_transport())\n",
        "import httpx\nfrom app.services import other as outbound_destination_like\n\n"
        "def send():\n    return httpx.AsyncClient(transport=outbound_destination_like.judged_transport())\n",
    ],
    ids=["module-alias", "class-alias", "one-shot", "imported-one-shot", "local-import", "variable", "own-judge", "other-module"],
)
def test_every_spelling_of_an_unjudged_client_is_refused(tree, source: str) -> None:
    gate, put, _ = tree
    put("backend/app/services/sender.py", source)
    problems = gate.findings()
    assert len(problems) == 1 and "backend/app/services/sender.py::send" in problems[0], problems
    assert gate.main([]) == 1


_JUDGED = "import httpx\nfrom app.services import outbound_destination\n\n"


@pytest.mark.parametrize(
    "call",
    [
        "httpx.AsyncClient(transport=outbound_destination.judged_transport(), proxy='http://192.0.2.1:3128')",
        "httpx.AsyncClient(transport=outbound_destination.judged_transport(), mounts={'all://': None})",
        "httpx.AsyncClient(transport=outbound_destination.judged_transport(), **options)",
    ],
    ids=["proxy", "mounts", "double-star"],
)
def test_a_judged_transport_beside_a_proxy_or_mount_is_not_judged(tree, call: str) -> None:
    """httpx sends through an explicit proxy or mount, past the transport (measured on 0.28.1)."""
    gate, put, _ = tree
    put("backend/app/services/sender.py", f"{_JUDGED}def send(options):\n    return {call}\n")
    problems = gate.findings()
    assert len(problems) == 1 and "backend/app/services/sender.py::send" in problems[0], problems
    assert gate.main([]) == 1


@pytest.mark.parametrize(
    ("source", "said"),
    [
        ("import httpx\n\nC = httpx.AsyncClient\n\ndef send():\n    return C()\n", "httpx.AsyncClient is handed on"),
        ("import functools\nimport httpx\n\nsend = functools.partial(httpx.Client, timeout=3)\n", "httpx.Client is handed on"),
        ("import httpx\n\nclass Sub(httpx.AsyncClient):\n    pass\n", "httpx.AsyncClient is handed on"),
        ("from httpx import AsyncClient\n\nMAKERS = [AsyncClient]\n", "AsyncClient (from httpx) is handed on"),
        ("import httpx\n\ndef send():\n    return getattr(httpx, 'AsyncClient')()\n", "getattr on httpx"),
        ("import httpx._client as hc\n\ndef send():\n    return hc.AsyncClient()\n", "imports httpx._client"),
        ("from httpx._client import AsyncClient\n\ndef send():\n    return AsyncClient()\n", "imports from httpx._client"),
    ],
    ids=["alias", "partial", "subclass", "in-a-list", "getattr", "submodule", "from-submodule"],
)
def test_a_spelling_the_check_cannot_follow_is_refused_and_cannot_be_listed(tree, source: str, said: str) -> None:
    gate, put, rows = tree
    put("backend/app/services/sender.py", source)
    rows("backend/app/services/sender.py::send", "backend/app/services/sender.py::<module>")
    problems = gate.findings()
    assert any(p.startswith("backend/app/services/sender.py:") and said in p for p in problems), problems
    assert gate.main([]) == 1


def test_a_judged_transport_the_file_defines_itself_is_not_the_judge(tree) -> None:
    gate, put, _ = tree
    put(
        "backend/app/services/sender.py",
        "import httpx\nfrom app.services.outbound_destination import judged_transport\n\n"
        "def judged_transport():\n    return httpx.AsyncHTTPTransport()\n\n"
        "def send():\n    return httpx.AsyncClient(transport=judged_transport())\n",
    )
    problems = gate.findings()
    assert len(problems) == 1 and "backend/app/services/sender.py::send" in problems[0], problems


@pytest.mark.parametrize(
    "source",
    [
        "import httpx\nfrom app.services import outbound_destination\n\n"
        "async def send():\n    return httpx.AsyncClient(transport=outbound_destination.judged_transport())\n",
        "import httpx\nfrom app.services.outbound_destination import judged_transport\n\n"
        "def send():\n    return httpx.AsyncClient(timeout=3, transport=judged_transport(public_only=True))\n",
        "import httpx\nfrom . import outbound_destination as od\n\n"
        "def send():\n    return httpx.AsyncClient(transport=od.judged_transport(hosting_side=True))\n",
        "import httpx\n\nasync def read(client: httpx.AsyncClient) -> httpx.Client | None:\n"
        "    held: httpx.AsyncClient | None = client\n    return await held.get('/x')\n",
    ],
    ids=["module", "function", "relative-alias", "annotation-only"],
)
def test_a_judged_client_passes_unlisted(tree, source: str) -> None:
    gate, put, _ = tree
    put("backend/app/services/sender.py", source)
    assert gate.findings() == []
    assert gate.main([]) == 0


def test_a_listed_client_passes_and_a_second_one_in_the_same_function_does_not(tree) -> None:
    gate, put, rows = tree
    one = "import httpx\n\nclass Feed:\n    async def fetch(self):\n        async with httpx.AsyncClient() as c:\n            return await c.get('https://example.org')\n"
    put("backend/app/services/feed.py", one)
    rows("backend/app/services/feed.py::Feed.fetch")
    assert gate.findings() == []
    put("backend/app/services/feed.py", one + "\n    async def more(self):\n        return httpx.Client()\n")
    assert gate.main([]) == 1
    put("backend/app/services/feed.py", one.replace("return await", "httpx.Client()\n            return await"))
    problems = gate.findings()
    assert len(problems) == 2 and all("Feed.fetch: 2 in the code, 1 listed" in p for p in problems), problems


def test_a_row_that_names_no_unjudged_client_is_refused(tree) -> None:
    gate, put, rows = tree
    put(
        "backend/app/services/sender.py",
        "import httpx\nfrom app.services import outbound_destination\n\n"
        "def send():\n    return httpx.AsyncClient(transport=outbound_destination.judged_transport())\n",
    )
    rows("backend/app/services/sender.py::send")
    assert gate.findings() == [
        "docs/rules/security.md: backend/app/services/sender.py::send is listed 1 time(s) and the code makes 0 unjudged client(s)"
    ]
    assert gate.main([]) == 1


@pytest.mark.parametrize(
    "doc",
    [
        "# Security\n\nNo list here.\n",
        "# Security\n\n### Outbound clients the connect judge does not see (#2264)\n\nNo table.\n",
        "# Security\n\n" + _HEAD + "| backend/app/services/x.py::send without backticks | a | b |\n",
    ],
    ids=["no-section", "no-table", "unreadable-row"],
)
def test_a_list_that_cannot_be_read_fails_closed(tree, doc: str) -> None:
    gate, put, _ = tree
    put("docs/rules/security.md", doc)
    assert gate.main([]) == 1


def test_a_file_that_does_not_parse_fails_closed(tree) -> None:
    gate, put, _ = tree
    put("backend/app/services/broken.py", "def (:\n")
    assert gate.main([]) == 1
