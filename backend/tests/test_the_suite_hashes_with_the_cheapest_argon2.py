"""The suite hashes with Argon2id at its smallest parameters and batched jobs do not pause; the
markers `real_argon2` and `real_give_way` keep the app's own (#2309).

`tests/conftest.py` swaps both for every test that does not carry the marker. These hold the
swaps to what they claim: the same Argon2 variant, the code paths intact, and each opt-out real.
"""

from __future__ import annotations

import argon2
import pytest

from app.core import security

_APP_DEFAULT = argon2.PasswordHasher()


def test_a_password_is_hashed_with_the_cheapest_argon2id_and_still_checked() -> None:
    stored = security.hash_password("the-owners-password")

    used = argon2.extract_parameters(stored)
    assert (used.type, used.time_cost, used.memory_cost, used.parallelism) == (
        argon2.Type.ID, 1, 8, 1,
    )
    assert security.verify_password(stored, "the-owners-password")
    assert not security.verify_password(stored, "a-wrong-password")
    assert not security.password_needs_rehash(stored)
    assert argon2.extract_parameters(security._HASH_OF_NO_PASSWORD) == used


def test_a_hash_from_the_apps_own_parameters_still_verifies_and_asks_for_a_rehash() -> None:
    """A stored hash carries its own parameters, so one made at the app's still opens."""
    stored = _APP_DEFAULT.hash("the-owners-password")

    assert security.verify_password(stored, "the-owners-password")
    assert security.password_needs_rehash(stored)


@pytest.mark.real_argon2
def test_real_argon2_keeps_the_apps_own_hasher() -> None:
    used = argon2.extract_parameters(security.hash_password("the-owners-password"))
    assert used == argon2.extract_parameters(_APP_DEFAULT.hash("x"))
    assert argon2.extract_parameters(security._HASH_OF_NO_PASSWORD) == used


def test_a_batched_job_does_not_pause_where_no_second_writer_runs() -> None:
    from app.core import write_turn

    assert write_turn.GIVE_WAY_SECONDS == 0


@pytest.mark.real_give_way
def test_real_give_way_keeps_the_apps_pause() -> None:
    from app.core import write_turn

    assert write_turn.GIVE_WAY_SECONDS == 0.15
