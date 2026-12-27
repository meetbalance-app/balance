"""Root's anchor names the release and the refusal from what root read itself (#2261 items 2, 3).

Item 3: release_at_head took the release step 5 deploys from the installation's local tags, which
are the service user's: a tag moved to HEAD named another release. Where root took an anchor, the
name is now the first release of root's own `ls-remote` read whose commit is HEAD.

Item 2: anchor_read refused a HEAD older than the release root reads blaming the service user's git
configuration, also where that release was tagged while the run was fetching. Root keeps its first
read, made before the fetch, and names that case as what it measured.

These cut the functions from install.sh; git and the reads root made are the test's own.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from tests.test_install_remote_url import NO_SERVICE_USER, _block, _git

UPSTREAM = "https://github.com/example-owner/balance"


def _bash(script: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", "-c", "set -euo pipefail\nSUDO=''\n" + script], cwd=cwd, capture_output=True, text=True,
                          env={"PATH": "/usr/local/bin:/usr/bin:/bin", "GIT_CONFIG_GLOBAL": "/dev/null", "HOME": str(cwd)})


# ── Item 3: the release at HEAD ─────────────────────────────────────────────────────────────────


def _installation(tmp_path: Path) -> tuple[Path, str, str]:
    """A clone on v0.3.0 whose origin/main is v0.3.1; returns (clone, v0.3.0's commit, v0.3.1's)."""
    seed = tmp_path / "seed"
    _git("init", "-q", "-b", "main", str(seed), cwd=tmp_path)
    commits = []
    for version in ("0.3.0", "0.3.1"):
        _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", version, cwd=seed)
        _git("tag", f"v{version}", cwd=seed)
        commits.append(_git("rev-parse", "HEAD", cwd=seed))
    clone = tmp_path / "opt-balance"
    _git("clone", "-q", str(seed), str(clone), cwd=tmp_path)
    _git("reset", "-q", "--hard", "v0.3.0", cwd=clone)
    return clone, commits[0], commits[1]


def test_a_local_tag_at_head_does_not_change_the_release_installed(tmp_path: Path) -> None:
    """The issue's proof: the service user moves v0.3.1 to HEAD in its clone; root read v0.3.1 on
    another commit, so HEAD is v0.3.0."""
    clone, v030, v031 = _installation(tmp_path)
    _git("tag", "-f", "v0.3.1", "HEAD", cwd=clone)
    anchor = tmp_path / "anchor"
    anchor.mkdir()
    (anchor / "tags").write_text(f"v0.3.1 {v031}\nv0.3.0 {v030}\n", encoding="utf-8")
    (anchor / "releases").write_text("v0.3.1 0\nv0.3.0 1\nmain 0\n", encoding="utf-8")

    script = (
        f'INSTALL_DIR="{clone}"\nANCHOR_DIR="{anchor}"\nANCHOR_HEAD="{v030}"\n' + NO_SERVICE_USER
        + "".join(_block(f"{name}() {{", "}") for name in ("env_value", "follows_main", "repo_git", "release_at_head"))
        + f'release_at_head "{clone}"\n'
    )
    proc = _bash(script, tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "v0.3.0"


# ── Item 2: the refusal of a HEAD older than the release root reads ─────────────────────────────

HEAD_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def _anchor_read(tmp_path: Path, first_read: str) -> subprocess.CompletedProcess[str]:
    """anchor_read with root's reads standing in: main is v0.3.1, released and published, and HEAD,
    on v0.3.0, does not hold it; `first_read` is what root's read before the fetch held."""
    anchor = tmp_path / "anchor"
    anchor.mkdir(parents=True)
    (anchor / "releases").write_text("v0.3.1 0\nv0.3.0 1\nmain 0\n", encoding="utf-8")
    (anchor / "tags.first").write_text(first_read, encoding="utf-8")
    script = (
        f'INSTALL_DIR="{tmp_path / "opt-balance"}"\nREPO_URL_PERSISTED="{UPSTREAM}"\nANCHOR_DIR="{anchor}"\n'
        "ANCHOR_TIPS=tip ANCHOR_TREE='' ANCHOR_HEAD=''\n"
        f"anchor_remote_tip() {{ :; }}\nanchor_tree_of_head() {{ echo {HEAD_TREE}; }}\n"
        "release_published() { return 0; }\nrepo_git() { :; }\n"
        + _block("anchor_read() {", "}") + "anchor_read\n"
    )
    return _bash(script, tmp_path)


def test_a_release_tagged_during_the_run_is_named_and_not_blamed_on_the_configuration(tmp_path: Path) -> None:
    """The issue's proof, with its counterpart: where root's read before the fetch already held
    v0.3.1, the fetch could have brought it and did not, and the configuration is still named."""
    during = _anchor_read(tmp_path / "during", f"v0.3.0 {'0' * 40}\n")
    before = _anchor_read(tmp_path / "before", f"v0.3.0 {'0' * 40}\nv0.3.1 {'1' * 40}\n")

    assert during.returncode == 1
    assert "v0.3.1 was released at" in during.stderr and "while this run was fetching" in during.stderr
    assert "git configuration" not in during.stderr
    assert before.returncode == 1
    assert "older than v0.3.1" in before.stderr and "git configuration took it there" in before.stderr


def test_root_keeps_its_first_read_of_the_tags(tmp_path: Path) -> None:
    """anchor_remote_tip reads the tags twice, before the fetch and in anchor_read: the first stays."""
    anchor = tmp_path / "anchor"
    anchor.mkdir()
    refs = tmp_path / "refs"
    script = (
        f'ANCHOR_DIR="{anchor}"\nANCHOR_TIPS=""\nREPO_URL="{UPSTREAM}"\nREPO_URL_PERSISTED="{UPSTREAM}"\n'
        "REPO_URL_FROM_ORIGIN='' GIT_CRED=()\n"
        f'anchor_git() {{ cat "{refs}"; }}\n'
        + _block("anchor_remote_tip() {", "}")
        + f'printf "%s\\trefs/heads/main\\n%s\\trefs/tags/v0.3.0\\n" {"a" * 40} {"b" * 40} >"{refs}"\nanchor_remote_tip\n'
        + f'printf "%s\\trefs/heads/main\\n%s\\trefs/tags/v0.3.0\\n%s\\trefs/tags/v0.3.1\\n" {"c" * 40} {"b" * 40} {"c" * 40} >"{refs}"\n'
        + "anchor_remote_tip\n"
    )
    proc = _bash(script, tmp_path)

    assert proc.returncode == 0, proc.stderr
    assert (anchor / "tags.first").read_text(encoding="utf-8") == f"v0.3.0 {'b' * 40}\n"
    assert "v0.3.1" in (anchor / "tags").read_text(encoding="utf-8")
