"""The install test's systemd image comes from a cache only under a key of its own Dockerfile (#2255).

The image's apt step took 15 s of each of the install test's two jobs, so the built image is
cached a week (`docker save`). What must hold: a job loads an image built from the Dockerfile it
writes, never another — the key carries a hash of that very file — and both jobs write the same
Dockerfile, so they share one entry rather than racing two images under one name.
"""
from __future__ import annotations

import re
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "install-test.yml"
KEY_LINE = (
    'echo "key=ci-systemd-$(date -u +%G-W%V)-$(sha256sum Dockerfile.ci-systemd | cut -c1-16)"'
    ' >> "$GITHUB_OUTPUT"'
)


def _image_jobs() -> dict[str, str]:
    body = WORKFLOW.read_text(encoding="utf-8").split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([a-z0-9-]+):\n", body, flags=re.M)
    jobs = dict(zip(parts[1::2], parts[2::2], strict=True))
    return {name: text for name, text in jobs.items() if "Dockerfile.ci-systemd" in text}


def _dockerfile(job: str) -> str:
    return job.split("<<'DOCKERFILE'\n", 1)[1].split("          DOCKERFILE\n", 1)[0]


def test_both_jobs_build_one_image() -> None:
    jobs = _image_jobs()
    assert set(jobs) == {"fresh-install", "proxy-and-passkeys"}
    assert len({_dockerfile(job) for job in jobs.values()}) == 1


def test_a_job_loads_only_an_image_of_its_own_dockerfile() -> None:
    for name, job in _image_jobs().items():
        write = job.index("      - name: Write the minimal systemd image's Dockerfile")
        cache = job.index("      - name: Cache the systemd image")
        load = job.index("      - name: Build the systemd image, or load this week's")
        assert write < cache < load, f"job `{name}`: the steps are out of order"
        assert KEY_LINE in job[write:cache], f"job `{name}`: the key does not hash the Dockerfile"
        assert "          key: ${{ steps.dockerfile.outputs.key }}\n" in job[cache:load]
        step = job[load:]
        assert "HIT: ${{ steps.image-cache.outputs.cache-hit }}" in step
        assert 'docker load -i "$RUNNER_TEMP/balance-ci-systemd.tar"' in step
        assert "docker build -t balance-ci-systemd -f Dockerfile.ci-systemd ." in step
