"""An unknown name still costs one verification, and the start no Argon2 hash (#2291, #2015).

A name that is not the account's is verified against a hash no password matches, so the refusal
takes as long as a wrong password's. That hash was made by hashing a random password at import:
64 MiB of peak memory at every start, for every awake tenant. It is now encoded from the hasher's
own parameters with a random salt and digest, so:

* importing the module runs no Argon2 hash, and the first unknown name pays exactly one
  verification and no hash, as every later one and as a known name with a wrong password;
* the hash carries the parameters `hash_password` writes, which alone set Argon2's work;
* verifying against it does the whole work: Argon2 runs and the digests differ
  (`VerifyMismatchError`), it is not refused unread as a malformed hash (`InvalidHashError`).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import argon2
import pytest
from argon2.exceptions import VerifyMismatchError

from app.core import security

pytestmark = pytest.mark.real_argon2

_BACKEND = Path(__file__).resolve().parents[1]

# Counts every Argon2 hash and verification from the moment the module is imported, in a process
# of its own so no earlier test has imported it (or warmed a cache) first.
_PROBE = """
import json, argon2, argon2._password_hasher as ph, argon2.low_level as low
calls = {"hash": 0, "verify": 0}
def counted(kind, real):
    def call(*a, **k):
        calls[kind] += 1
        return real(*a, **k)
    return call
# Every way into Argon2: the low-level calls, under the names PasswordHasher reads them by too.
for name, kind in (("hash_secret", "hash"), ("hash_secret_raw", "hash"), ("verify_secret", "verify")):
    wrapped = counted(kind, getattr(low, name))
    for module in (low, ph):
        if hasattr(module, name):
            setattr(module, name, wrapped)
from app.core import security
at_import = dict(calls)
security.verify_password_of_no_one("a-guess-000")
print(json.dumps({"at_import": at_import, "first_unknown_name": {
    "hash": calls["hash"] - at_import["hash"], "verify": calls["verify"] - at_import["verify"]}}))
"""


def test_the_start_hashes_nothing_and_the_first_unknown_name_verifies_once() -> None:
    out = subprocess.run(  # noqa: S603 — subprocess: list-form, no shell, this interpreter
        [sys.executable, "-c", _PROBE],
        cwd=_BACKEND, env=dict(os.environ), capture_output=True, text=True, timeout=60, check=True,
    )
    seen = json.loads(out.stdout.strip().splitlines()[-1])
    assert seen["at_import"] == {"hash": 0, "verify": 0}, "the start makes no Argon2 hash"
    assert seen["first_unknown_name"] == {"hash": 0, "verify": 1}, (
        "the first unknown name costs one verification, as a wrong password does"
    )


def test_the_hash_of_no_one_carries_the_parameters_a_password_is_hashed_with() -> None:
    assert argon2.extract_parameters(security._HASH_OF_NO_PASSWORD) == argon2.extract_parameters(
        security.hash_password("the-owners-password")
    )


@pytest.mark.parametrize("guess", ["a-guess-000", "", "the-owners-password"])
def test_verifying_against_it_runs_argon2_to_the_end(guess: str) -> None:
    with pytest.raises(VerifyMismatchError):
        security._password_hasher.verify(security._HASH_OF_NO_PASSWORD, guess)


def test_each_process_draws_its_own_hash_of_no_one() -> None:
    probe = "from app.core import security; print(security._HASH_OF_NO_PASSWORD)"
    hashes = {
        subprocess.run(  # noqa: S603 — subprocess: list-form, no shell, this interpreter
            [sys.executable, "-c", probe],
            cwd=_BACKEND, env=dict(os.environ), capture_output=True, text=True, timeout=60, check=True,
        ).stdout.strip()
        for _ in range(2)
    }
    assert len(hashes) == 2
