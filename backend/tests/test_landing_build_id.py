"""The served landing names the commit it was built from, and the public smoke reads it (#1282).

An audit found the live landing behind HEAD with nothing to notice it: every check of the served
page passes an old build as long as it still has its copy. The build now stamps
`<meta name="balance-build" content="<commit>">` into each page (`landing/scripts/build-id.mjs`,
wired into `landing/vite.config.ts`), and `scripts/smoke_public.sh` reads it from each page it
already fetches and is red when `landing/` differs between that commit and HEAD of its checkout.

The installer builds the landing as the service user in a repository root owns, where that user's
git refuses ("dubious ownership"), so every page came out without a stamp and the smoke went red on
all of them (#2284). The installer (the commit of root's anchor) and the updater (its HEAD) now hand
it to the build in BALANCE_LANDING_COMMIT; the stamp takes it only as a full commit id, and asks git
as before for anything else.

Both halves run here without the network and without a build. The stamp runs through node in a
throwaway repository, the way `test_check_landing_claims.py` drives its gate. The smoke runs as a
copy of the real script inside a throwaway repository, with a stand-in `curl` first on PATH that
answers every request from a table (the stand-in of `test_audit_dependencies_npm_error.py`), so no
request leaves the machine.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SMOKE = REPO_ROOT / "scripts" / "smoke_public.sh"
BUILD_ID = REPO_ROOT / "landing" / "scripts" / "build-id.mjs"
VITE_CONFIG = REPO_ROOT / "landing" / "vite.config.ts"

ORIGIN = "https://origin.test"
DEMO = "https://demo.origin.test"
MARKER = "Probe copy in view-source"
ROUTES = ("/", "/nl/", "/de/")
# The founding page left the site; its addresses forward to the home page of their language.
FORWARDS = {"/founding/": "/", "/founding/nl/": "/nl/", "/founding/de/": "/de/"}

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.com",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_SYSTEM": "/dev/null",
}

# The smoke has one curl shape: `-X METHOD -o BODYFILE -w '%{http_code} %{content_type}' … URL`.
# This answers it from a table of "METHOD URL" -> [code, content type, body]; the rest is a 404.
FAKE_CURL = """
import json
import os
import sys

args = sys.argv[1:]
method, out, fmt = (args[args.index(flag) + 1] for flag in ("-X", "-o", "-w"))
with open(os.environ["FAKE_SITE"], encoding="utf-8") as fh:
    code, ctype, body = json.load(fh).get(f"{method} {args[-1]}", [404, "text/html", "not here"])
with open(out, "w", encoding="utf-8") as fh:
    fh.write(body)
sys.stdout.write(fmt.replace("%{http_code}", str(code)).replace("%{content_type}", ctype))
"""

# The module is imported, its plugin built, and the plugin asked for its tags the way vite asks it
# for each page. Nothing else of vite is needed, so the landing's node_modules are not either.
PROBE = """
const { buildIdPlugin } = await import(process.env.MODULE_URL);
const plugin = buildIdPlugin(process.env.BUILD_CWD);
console.log(JSON.stringify({ apply: plugin.apply, tags: plugin.transformIndexHtml() }));
"""


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, check=True, env={**os.environ, **GIT_ENV},
    )
    return done.stdout.strip()


def _commit(repo: Path, path: str, text: str) -> str:
    """Write one file, commit it, and return the commit."""
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    _git(repo, "add", path)
    _git(repo, "commit", "--quiet", "--no-gpg-sign", "-m", f"change {path}")
    return _git(repo, "rev-parse", "HEAD")


def _repo_with_the_smoke(tmp_path: Path) -> tuple[Path, str]:
    """A repository holding a copy of the smoke and a landing, and the commit that landing is at."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    _git(repo, "init", "--quiet", "-b", "main")
    shutil.copy(SMOKE, repo / "scripts" / "smoke_public.sh")
    _git(repo, "add", "scripts/smoke_public.sh")
    return repo, _commit(repo, "landing/index.html", "<!doctype html>\n")


def _page(canonical: str, served: str | None) -> str:
    stamp = f'<meta name="balance-build" content="{served}">' if served else ""
    return (
        f"<!doctype html><html><head>{stamp}"
        f'<link rel="canonical" href="https://meetbalance.app{canonical}"></head>'
        f'<body><div id="root"><h1>{MARKER}</h1></div></body></html>'
    )


def _smoke(checkout: Path, tmp_path: Path, served: str | None) -> subprocess.CompletedProcess[str]:
    """Run the copy of the smoke in `checkout` against an origin whose three pages say `served`."""
    site: dict[str, list[object]] = {
        f"GET {ORIGIN}{route}": [200, "text/html", _page(route, served)] for route in ROUTES
    }
    for route, home in FORWARDS.items():
        site[f"GET {ORIGIN}{route}"] = [200, "text/html", f'<meta http-equiv="refresh" content="0; url={home}" />']
    site[f"POST {ORIGIN}/api/v1/founding/survey"] = [422, "application/json", '{"detail": []}']
    site[f"POST {ORIGIN}/api/v1/waitlist/signups"] = [422, "application/json", '{"detail": []}']
    site[f"GET {ORIGIN}/api/v1/accounts"] = [200, "text/html", _page("/", served)]
    site[f"GET {ORIGIN}/health"] = [200, "text/html", _page("/", served)]
    site[f"GET {DEMO}/"] = [200, "text/html", "<!doctype html><title>demo</title>"]
    (tmp_path / "site.json").write_text(json.dumps(site), encoding="utf-8")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    stub = bin_dir / "fake_curl.py"
    stub.write_text(FAKE_CURL, encoding="utf-8")
    curl = bin_dir / "curl"
    curl.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{stub}" "$@"\n', encoding="utf-8")
    curl.chmod(0o755)

    env = {
        **os.environ,
        **GIT_ENV,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "FAKE_SITE": str(tmp_path / "site.json"),
        "BALANCE_PUBLIC_SMOKE_URL": ORIGIN,
        "BALANCE_DEMO_URL": DEMO,
        # The hero copy the smoke otherwise reads from landing/src/copy.ts.
        **{f"MARKER_HOME_{loc}": MARKER for loc in ("EN", "NL", "DE")},
        # No checkout above tmp_path may be found: a copy outside a repository must find none,
        # wherever the temporary directory sits.
        "GIT_CEILING_DIRECTORIES": str(tmp_path),
        # The script re-runs itself under `timeout 120`; the timeout below bounds it here.
        "_SMOKE_TIMEOUT_WRAPPED": "1",
    }
    return subprocess.run(
        ["bash", str(checkout / "scripts" / "smoke_public.sh")],
        capture_output=True, text=True, env=env, timeout=120, check=False,
    )


def _stamp(cwd: Path, tmp_path: Path, given: str | None = None) -> tuple[dict[str, object], str]:
    node = shutil.which("node")
    assert node, "node builds the landing in CI and in the preflight; it must be on PATH here too"
    env = {
        **{k: v for k, v in os.environ.items() if k != "BALANCE_LANDING_COMMIT"},
        **({} if given is None else {"BALANCE_LANDING_COMMIT": given}),
        **GIT_ENV,
        "MODULE_URL": BUILD_ID.as_uri(),
        "BUILD_CWD": str(cwd),
        "GIT_CEILING_DIRECTORIES": str(tmp_path),
    }
    done = subprocess.run(
        [node, "--input-type=module", "-e", PROBE],
        env=env, capture_output=True, text=True, check=True, timeout=60,
    )
    return json.loads(done.stdout), done.stderr


def test_the_build_stamps_the_commit_it_was_built_from(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "--quiet", "-b", "main")
    head = _commit(repo, "landing/index.html", "<!doctype html>\n")
    stamped, _ = _stamp(repo / "landing", tmp_path)
    assert stamped == {
        "apply": "build",
        "tags": [
            {"tag": "meta", "attrs": {"name": "balance-build", "content": head}, "injectTo": "head"}
        ],
    }


def test_where_git_cannot_name_the_commit_the_build_stamps_nothing_and_says_so(
    tmp_path: Path,
) -> None:
    loose = tmp_path / "loose"
    loose.mkdir()
    stamped, warning = _stamp(loose, tmp_path)
    assert stamped["tags"] == []
    assert "no build id" in warning


def _tags(commit: str) -> list[dict[str, object]]:
    return [{"tag": "meta", "attrs": {"name": "balance-build", "content": commit}, "injectTo": "head"}]


def test_the_commit_the_installer_read_is_stamped_where_git_cannot_read_one(tmp_path: Path) -> None:
    # The installer's case: no git this build's user may run names the commit; its own git did.
    loose = tmp_path / "loose"
    loose.mkdir()
    commit = "0123456789abcdef0123456789abcdef01234567"
    stamped, warning = _stamp(loose, tmp_path, commit)
    assert stamped["tags"] == _tags(commit)
    assert "no build id" not in warning


def test_the_commit_the_installer_read_is_stamped_over_what_git_names(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "--quiet", "-b", "main")
    _commit(repo, "landing/index.html", "<!doctype html>\n")
    commit = "89abcdef0123456789abcdef0123456789abcdef"
    stamped, _ = _stamp(repo / "landing", tmp_path, commit)
    assert stamped["tags"] == _tags(commit)


SHAPES_NOT_A_COMMIT = (
    "",
    "preflight-gate",  # what the gate's dashboard build sets for its own build id
    "0123456789ABCDEF0123456789ABCDEF01234567",  # upper case
    "0123456789abcdef0123456789abcdef0123456",  # 39
    "0123456789abcdef0123456789abcdef012345678",  # 41
    "0123456789abcdef0123456789abcdef01234567\n",
    " 0123456789abcdef0123456789abcdef01234567",
    "0123456789abcdef0123456789abcdef01234567\"><script>",
    "0123456789abcdef0123456789abcdef0123456g",
)


def test_any_other_shape_is_passed_over_and_git_is_asked_as_before(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "--quiet", "-b", "main")
    head = _commit(repo, "landing/index.html", "<!doctype html>\n")
    loose = tmp_path / "loose"
    loose.mkdir()
    for given in SHAPES_NOT_A_COMMIT:
        stamped, _ = _stamp(repo / "landing", tmp_path, given)
        assert stamped["tags"] == _tags(head), repr(given)
        stamped, warning = _stamp(loose, tmp_path, given)
        assert stamped["tags"] == [], repr(given)
        assert "no build id" in warning, repr(given)


def test_the_landing_build_uses_the_stamp() -> None:
    # vite.config.ts needs the landing's node_modules and is not loaded here; the CI landing job
    # holds every built page to the stamp. This catches the wiring being dropped from the file.
    assert "buildIdPlugin(root)" in VITE_CONFIG.read_text(encoding="utf-8")


def test_a_page_built_from_head_is_the_current_landing(tmp_path: Path) -> None:
    repo, built = _repo_with_the_smoke(tmp_path)
    result = _smoke(repo, tmp_path, built)
    assert result.returncode == 0, result.stdout
    assert result.stdout.count(f"built from {built[:12]}, landing/ unchanged at HEAD") == len(ROUTES)


def test_a_merge_that_leaves_the_landing_alone_does_not_make_the_box_stale(tmp_path: Path) -> None:
    repo, built = _repo_with_the_smoke(tmp_path)
    _commit(repo, "backend/app/notes.py", "CHANGED = True\n")
    result = _smoke(repo, tmp_path, built)
    assert result.returncode == 0, result.stdout
    assert result.stdout.count(f"built from {built[:12]}, landing/ unchanged at HEAD") == len(ROUTES)


def test_a_landing_change_since_the_served_build_is_red(tmp_path: Path) -> None:
    repo, built = _repo_with_the_smoke(tmp_path)
    _commit(repo, "landing/src/copy.ts", "export const hero = 'new';\n")
    result = _smoke(repo, tmp_path, built)
    assert result.returncode == 1, result.stdout
    assert result.stdout.count(f"built from {built[:12]}, and landing/ differs at HEAD") == len(ROUTES)


def test_a_page_without_a_build_id_is_red(tmp_path: Path) -> None:
    # What every page the origin serves looks like until the first build with the stamp.
    repo, _ = _repo_with_the_smoke(tmp_path)
    result = _smoke(repo, tmp_path, None)
    assert result.returncode == 1, result.stdout
    assert result.stdout.count("the page carries no build id") == len(ROUTES)


def test_a_commit_the_checkout_does_not_hold_is_red(tmp_path: Path) -> None:
    repo, _ = _repo_with_the_smoke(tmp_path)
    result = _smoke(repo, tmp_path, "f" * 40)
    assert result.returncode == 1, result.stdout
    assert result.stdout.count("which this checkout does not hold") == len(ROUTES)


def test_without_a_checkout_the_build_check_says_it_measured_nothing(tmp_path: Path) -> None:
    loose = tmp_path / "loose"
    (loose / "scripts").mkdir(parents=True)
    shutil.copy(SMOKE, loose / "scripts" / "smoke_public.sh")
    result = _smoke(loose, tmp_path, "f" * 40)
    assert result.returncode == 0, result.stdout
    assert "NOT MEASURED" in result.stdout
    assert "built from" not in result.stdout
