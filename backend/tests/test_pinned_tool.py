"""A pinned tool comes from the cache or the release host, and only ever with its sha256 (#2707).

On 8 November 2026 GitHub's release host answered 503/504 for over an hour, and every pull request
went red on the required secret scan, which downloaded gitleaks on every run. `scripts/pinned_tool.sh`
keeps the file in a cache under the checkout's .git that the workflows restore and save by sha256.
These run it with a stand-in curl: a hit, a miss, a wrong entry, a bad download, and the release
host unreachable with a warm and with a cold cache. The last tests read the workflows: every pinned
download goes through the script, beside a bounded restore that never fails the job and a bounded
save that runs only on a miss.

The stand-in tool's bytes are `fixture-canary`; nothing here executes them.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "pinned_tool.sh"
WORKFLOWS = ROOT / ".github" / "workflows"

URL = "https://example.invalid/releases/download/v1/tool.tar.gz"
GOOD = b"fixture-canary\n"
PIN = hashlib.sha256(GOOD).hexdigest()

# The stand-in curl: `serve` copies $STUB_CURL_FILE to the -o target, `down` fails as curl does when
# it cannot connect (exit 7). Every call is logged, so a test can say the host was never asked.
STUB_CURL = """#!/usr/bin/env bash
echo "$*" >> "$STUB_CURL_LOG"
out=
while [ "$#" -gt 0 ]; do
  if [ "$1" = "-o" ]; then out=$2; shift; fi
  shift
done
case "$STUB_CURL" in
  serve) cp "$STUB_CURL_FILE" "$out" ;;
  *) echo "curl: (7) Failed to connect" >&2; exit 7 ;;
esac
"""


# The stand-in date: `date +%s` answers the next line of $STUB_DATE_FILE, so a test sets the clock
# the script reads at its start and after the fetch; without the file it is the real date.
STUB_DATE = """#!/usr/bin/env bash
if [ -n "${STUB_DATE_FILE:-}" ] && [ "$*" = "+%s" ]; then
  head -n 1 "$STUB_DATE_FILE"
  sed -i 1d "$STUB_DATE_FILE"
  exit 0
fi
PATH=/usr/bin:/bin exec date "$@"
"""


class Box:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.bin = tmp / "bin"
        self.bin.mkdir()
        for name, text in (("curl", STUB_CURL), ("date", STUB_DATE)):
            stub = self.bin / name
            stub.write_text(text, encoding="utf-8")
            stub.chmod(0o755)
        self.cache = tmp / "cache"
        self.entry = self.cache / PIN
        self.log = tmp / "curl.log"
        self.served = tmp / "served"
        self.out = tmp / "out" / "tool.tar.gz"
        self.out.parent.mkdir()

    def run(self, *args: str, host: str = "serve", served: bytes = GOOD, cache: bool = True,
            cwd: Path | None = None, extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        self.served.write_bytes(served)
        outer = ("GITHUB_ACTIONS", "GITHUB_OUTPUT", "PINNED_TOOL_CACHE", "PINNED_RESTORE_START")
        env = {k: v for k, v in os.environ.items() if k not in outer}
        env.update(PATH=f"{self.bin}:{env['PATH']}", STUB_CURL=host, STUB_CURL_FILE=str(self.served),
                   STUB_CURL_LOG=str(self.log), GIT_CEILING_DIRECTORIES=str(self.tmp.parent))
        if cache:
            env["PINNED_TOOL_CACHE"] = str(self.cache)
        env.update(extra or {})
        argv = args or (URL, PIN, str(self.out))
        return subprocess.run(["bash", str(SCRIPT), *argv], capture_output=True, text=True,
                              timeout=60, check=False, env=env, cwd=cwd or self.tmp)

    def asked(self) -> int:
        return len(self.log.read_text().splitlines()) if self.log.exists() else 0

    def warm(self, content: bytes = GOOD) -> None:
        self.cache.mkdir(exist_ok=True)
        self.entry.write_bytes(content)


@pytest.fixture
def box(tmp_path: Path) -> Box:
    return Box(tmp_path)


def test_a_miss_fetches_verifies_and_caches(box: Box) -> None:
    done = box.run()
    assert done.returncode == 0, done.stderr
    assert box.out.read_bytes() == GOOD
    assert box.entry.read_bytes() == GOOD
    assert box.asked() == 1
    assert "--proto =https" in box.log.read_text()
    assert [p.name for p in box.cache.iterdir()] == [PIN]  # no temporary file left beside it
    assert [p.name for p in box.out.parent.iterdir()] == [box.out.name]


def test_a_hit_asks_no_host(box: Box) -> None:
    box.warm()
    done = box.run()
    assert done.returncode == 0, done.stderr
    assert "cache hit" in done.stdout
    assert box.out.read_bytes() == GOOD
    assert box.asked() == 0


@pytest.mark.parametrize("bad", [b"", b"fixture-canary\n\n", b"another-file\n"])
def test_a_wrong_entry_is_refused_and_fetched_again(box: Box, bad: bytes) -> None:
    box.warm(bad)
    done = box.run()
    assert done.returncode == 0, done.stderr
    assert "refused" in done.stderr
    assert box.out.read_bytes() == GOOD
    assert box.entry.read_bytes() == GOOD
    assert box.asked() == 1


def test_an_entry_that_is_not_a_file_is_refused(box: Box) -> None:
    box.entry.mkdir(parents=True)
    (box.entry / "x").write_bytes(GOOD)
    done = box.run()
    assert done.returncode == 0, done.stderr
    assert box.entry.read_bytes() == GOOD
    assert box.out.read_bytes() == GOOD


def test_the_host_down_with_a_warm_cache_passes(box: Box) -> None:
    box.warm()
    done = box.run(host="down")
    assert done.returncode == 0, done.stderr
    assert box.out.read_bytes() == GOOD
    assert box.asked() == 0


def test_the_host_down_with_a_cold_cache_fails_closed(box: Box) -> None:
    done = box.run(host="down")
    assert done.returncode == 1
    assert "failing closed" in done.stderr
    assert not box.out.exists()
    assert not box.entry.exists()
    assert box.asked() == 1


def test_a_wrong_entry_with_the_host_down_fails_closed(box: Box) -> None:
    box.warm(b"another-file\n")
    done = box.run(host="down")
    assert done.returncode == 1
    assert not box.out.exists()
    assert not box.entry.exists()


def test_a_bad_download_fails_closed_and_is_not_cached(box: Box) -> None:
    done = box.run(served=b"another-file\n")
    assert done.returncode == 1
    assert "does not match its pinned sha256" in done.stderr
    assert not box.out.exists()
    assert not box.entry.exists()
    assert [p.name for p in box.out.parent.iterdir()] == []


def test_a_failed_run_leaves_no_earlier_file_at_dest(box: Box) -> None:
    box.out.write_bytes(GOOD)
    done = box.run(host="down")
    assert done.returncode == 1
    assert not box.out.exists()


def test_a_cache_that_cannot_be_written_costs_only_the_next_download(box: Box) -> None:
    box.cache.write_bytes(b"")  # a file where the directory should be
    done = box.run()
    assert done.returncode == 0, done.stderr
    assert "could not write the cache entry" in done.stderr
    assert box.out.read_bytes() == GOOD


@pytest.mark.parametrize("argv", [
    ("http://example.invalid/tool", PIN, "OUT"),
    ("https://example.invalid/a b", PIN, "OUT"),
    (URL, PIN.upper(), "OUT"),
    (URL, PIN[:-1], "OUT"),
    (URL, PIN, ""),
    (URL, PIN),
])
def test_a_wrong_argument_never_reaches_curl(box: Box, argv: tuple[str, ...]) -> None:
    argv = tuple(str(box.out) if a == "OUT" else a for a in argv)
    done = box.run(*argv)
    assert done.returncode == 2, done.stderr
    assert box.asked() == 0
    assert not box.out.exists()


def test_the_default_cache_is_under_the_checkouts_git_dir(box: Box) -> None:
    repo = box.tmp / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    done = box.run(cache=False, cwd=repo)
    assert done.returncode == 0, done.stderr
    assert (repo / ".git" / "pinned-cache" / PIN).read_bytes() == GOOD


def test_outside_a_checkout_without_a_cache_it_refuses(box: Box) -> None:
    done = box.run(cache=False)
    assert done.returncode == 2
    assert box.asked() == 0


# -- the save is offered only after a quick, healthy restore (#2711) ----------------------------

T0 = 1_800_000_000


def _offered(box: Box, clock: tuple[int, ...] | None, start: str | None = str(T0),
             host: str = "serve") -> tuple[subprocess.CompletedProcess[str], str]:
    """Run as a workflow step would: $GITHUB_OUTPUT, and the clock at the script's start and end."""
    output = box.tmp / "github_output"
    output.write_text("")
    extra = {"GITHUB_OUTPUT": str(output)}
    if start is not None:
        extra["PINNED_RESTORE_START"] = start
    if clock is not None:
        (box.tmp / "clock").write_text("".join(f"{T0 + t}\n" for t in clock))
        extra["STUB_DATE_FILE"] = str(box.tmp / "clock")
    done = box.run(host=host, extra=extra)
    return done, output.read_text()


def test_a_miss_after_a_quick_restore_offers_the_save(box: Box) -> None:
    done, output = _offered(box, (1, 5))
    assert done.returncode == 0, done.stderr
    assert output == "save=true\n"


def test_a_hit_offers_no_save(box: Box) -> None:
    box.warm()
    done, output = _offered(box, (1, 2))
    assert done.returncode == 0, done.stderr
    assert output == ""


@pytest.mark.parametrize(
    ("clock", "why"),
    [
        ((11, 15), "the cache restore took 11 s"),  # a service retried: actions/cache gave up as a miss
        ((40, 45), "the cache restore took 40 s"),
        ((5, 61), "restore and fetch took 61 s"),
    ],
)
def test_a_slow_restore_or_fetch_offers_no_save(box: Box, clock: tuple[int, int], why: str) -> None:
    done, output = _offered(box, clock)
    assert done.returncode == 0, done.stderr
    assert output == ""
    assert why in done.stderr
    assert box.out.read_bytes() == GOOD  # the tool itself is never held back


@pytest.mark.parametrize("start", [None, "", "soon", "-5", "1e9", "08", "0", "9" * 40])
def test_no_readable_restore_start_offers_no_save(box: Box, start: str | None) -> None:
    done, output = _offered(box, None, start=start)
    assert done.returncode == 0, done.stderr
    assert output == ""


def test_a_failed_fetch_offers_no_save(box: Box) -> None:
    done, output = _offered(box, (1, 2), host="down")
    assert done.returncode == 1
    assert output == ""


def test_a_cache_that_cannot_be_written_offers_no_save(box: Box) -> None:
    box.cache.write_bytes(b"")
    done, output = _offered(box, (1, 2))
    assert done.returncode == 0, done.stderr
    assert output == ""


# -- the workflows ------------------------------------------------------------------------------

def _jobs(root: Path = WORKFLOWS) -> list[tuple[str, str, dict]]:
    """Every job of every workflow; its `env` is the workflow's and the job's together, as a step reads it."""
    found = []
    for path in sorted([*root.glob("*.yml"), *root.glob("*.yaml")]):
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        for key, job in (doc.get("jobs") or {}).items():
            found.append((path.name, key, {**job, "env": {**(doc.get("env") or {}), **(job.get("env") or {})}}))
    return found


# Actions that fetch a release binary themselves, with no sha256 check: the tool goes through
# scripts/pinned_tool.sh instead (lychee-action until #2711).
SELF_FETCHING_ACTIONS = ("lycheeverse/lychee-action",)


def _reads(run: str, var: str) -> bool:
    """`run` reads the variable `var`: $VAR, ${VAR} or GitHub's ${{ env.VAR }}."""
    return bool(re.search(rf"\${var}\b|\$\{{{var}\}}|\$\{{\{{\s*env\.{var}\s*\}}\}}", run))


def _uses(step: dict, action: str) -> bool:
    return str(step.get("uses", "")).startswith(f"{action}@")


def _direct_downloads(root: Path = WORKFLOWS) -> list[str]:
    release = re.compile(r"releases/(download|latest)")
    direct = []
    for name, key, job in _jobs(root):
        for step in job.get("steps", []):
            run = str(step.get("run", ""))
            env = {**job["env"], **(step.get("env") or {})}
            urls = [var for var, value in env.items() if release.search(str(value))]
            fetch = re.search(r"\b(curl|wget)\b", run) and (
                release.search(run) or any(_reads(run, var) for var in urls))
            if fetch or re.search(r"\bgh\s+release\s+download\b", run):
                direct.append(f"{name}:{key}:{step.get('name')}")
            if any(_uses(step, action) for action in SELF_FETCHING_ACTIONS):
                direct.append(f"{name}:{key}:{step.get('name')} (an action that fetches unpinned)")
    return direct


def test_no_workflow_downloads_a_release_itself() -> None:
    """A `run:` that fetches from a release host goes around the cache and the sha256 check: the URL
    in the line itself or in an env value the step can read (the workflow's, the job's or its own,
    as `$X`, `${X}` or `${{ env.X }}`), `gh release download`, or an action that fetches its tool."""
    assert _direct_downloads() == []


@pytest.mark.parametrize(
    "line",
    [
        'curl -fsSLo t "$TOOL_URL"',
        "curl -fsSLo t ${TOOL_URL}",
        'curl -fsSLo t "${{ env.TOOL_URL }}"',
        "wget -q ${{env.TOOL_URL}}",
    ],
)
def test_the_release_check_sees_every_way_a_step_reads_a_url(line: str) -> None:
    assert _reads(line, "TOOL_URL")
    assert not _reads(line.replace("TOOL_URL", "TOOL_URLS"), "TOOL_URL")


def test_the_release_check_reads_the_workflows_own_env(tmp_path: Path) -> None:
    """A URL in the workflow-level `env:`, read through `${{ env.X }}`, is still a download it refuses."""
    workflows = tmp_path / "workflows"
    workflows.mkdir()
    (workflows / "w.yml").write_text(
        "env:\n  TOOL_URL: https://example.invalid/releases/download/v1/t\n"
        "jobs:\n  j:\n    steps:\n      - name: fetch\n        run: curl -fsSLo t \"${{ env.TOOL_URL }}\"\n"
        "      - name: unpinned\n        uses: lycheeverse/lychee-action@0000000000000000000000000000000000000000\n",
        encoding="utf-8",
    )
    assert _direct_downloads(workflows) == ["w.yml:j:fetch", "w.yml:j:unpinned (an action that fetches unpinned)"]


def test_every_pinned_tool_is_cached_by_its_sha256_with_bounded_steps() -> None:
    users = 0
    for name, key, job in _jobs():
        steps = job.get("steps", [])
        for at, step in enumerate(steps):
            run = str(step.get("run", ""))
            if "scripts/pinned_tool.sh" not in run:
                continue
            users += 1
            where = f"{name}:{key}"
            call = re.search(r'bash scripts/pinned_tool\.sh "\$(\w+)" "\$(\w+)" ', run)
            assert call, f"{where}: call the script with the job's URL and sha256 variables"
            url_var, sha_var = call.groups()
            env = job["env"]
            assert re.fullmatch(r"https://\S+", str(env.get(url_var, ""))), where
            pin = str(env.get(sha_var, ""))
            assert re.fullmatch(r"[0-9a-f]{64}", pin), f"{where}: {sha_var} is not a sha256"

            cache_key = f"pinned-${{{{ env.{sha_var} }}}}"
            restores = [(i, s) for i, s in enumerate(steps) if _uses(s, "actions/cache/restore")
                        and s.get("with", {}).get("key") == cache_key]
            saves = [(i, s) for i, s in enumerate(steps) if _uses(s, "actions/cache/save")
                     and s.get("with", {}).get("key") == cache_key]
            assert len(restores) == 1 and len(saves) == 1, f"{where}: one restore and one save of {sha_var}"
            (r_at, restore), (s_at, save) = restores[0], saves[0]
            assert r_at < at < s_at, f"{where}: restore, then the script, then save"
            checkout = [i for i, s in enumerate(steps) if _uses(s, "actions/checkout")]
            assert checkout and checkout[0] < r_at, f"{where}: the restore comes after the checkout"
            path = f".git/pinned-cache/${{{{ env.{sha_var} }}}}"
            assert restore["with"]["path"] == path and save["with"]["path"] == path, where
            for step_ in (restore, save):
                assert step_.get("continue-on-error") is True, f"{where}: a cache step never fails the job"
                # Two cache steps plus a download fit the job: a minute each in a five-minute job.
                bound = 1 if int(job.get("timeout-minutes", 360)) <= 5 else 2
                assert 0 < int(step_.get("timeout-minutes", 0)) <= bound, f"{where}: a cache step is bounded"
            assert restore.get("id") and step.get("id"), where
            # The clock the script reads the restore by (#2711): set by the step just before it.
            note = steps[r_at - 1] if r_at else {}
            assert str(note.get("run", "")).strip() == 'echo "PINNED_RESTORE_START=$(date +%s)" >> "$GITHUB_ENV"', (
                f"{where}: the step before the restore notes when it starts")
            # A restore that timed out has no cache-hit output, and one that met a failing service
            # looks like a miss: the save runs only when the script offered it, after a new entry
            # and a restore that answered quickly, so a sick cache does not cost the job a second bound.
            assert save.get("if") == (f"steps.{step['id']}.outputs.save == 'true' && "
                                      f"steps.{restore['id']}.outcome == 'success' && "
                                      f"steps.{restore['id']}.outputs.cache-hit != 'true'"), (
                f"{where}: save only when the script offered it, after a restore that finished and missed")
            assert "continue-on-error" not in step, f"{where}: the fetch itself fails closed"
    assert users >= 6, "the secret scans, the osv-scanner install and the two link checks no longer use the script"


def test_one_tool_has_one_pin() -> None:
    """The same URL never carries two sha256s across the workflows, nor one sha256 two URLs."""
    pairs: dict[str, set[str]] = {}
    for _, _, job in _jobs():
        env = job["env"]
        for var, value in env.items():
            if var.endswith("_URL") and f"{var[:-4]}_SHA256" in env:
                pairs.setdefault(str(value), set()).add(str(env[f"{var[:-4]}_SHA256"]))
    assert pairs and all(len(pins) == 1 for pins in pairs.values()), pairs
    flat = [next(iter(p)) for p in pairs.values()]
    assert len(flat) == len(set(flat)), pairs
