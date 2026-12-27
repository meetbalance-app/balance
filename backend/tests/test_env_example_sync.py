"""Guards that backend/.env.example and docs/self-hosting/configuration.md stay in
sync with app/core/config.py, and that the env-docs direction checks hold.

If a sync test fails: run `cd backend && python -m scripts.gen_env_example`.
If the token test fails: the named doc mentions an env var that does not exist
(fix the doc), or a legitimate non-setting token needs a justified entry in
KNOWN_NON_SETTING_TOKENS in backend/scripts/gen_env_example.py.
"""

from __future__ import annotations

from scripts.gen_env_example import (
    CONFIG_MD_PATH,
    ENV_EXAMPLE_PATH,
    build_config_markdown,
    build_env_example,
    check_doc_env_tokens,
    check_docs_cover_config,
)


def test_env_example_in_sync_with_config() -> None:
    expected = build_env_example()
    current = ENV_EXAMPLE_PATH.read_text(encoding="utf-8")
    assert current == expected, (
        "backend/.env.example is out of date with respect to app/core/config.py. "
        "Run: cd backend && python -m scripts.gen_env_example"
    )


def test_configuration_md_in_sync_with_config() -> None:
    expected = build_config_markdown()
    current = CONFIG_MD_PATH.read_text(encoding="utf-8")
    assert current == expected, (
        "docs/self-hosting/configuration.md is out of date with respect to "
        "app/core/config.py. Run: cd backend && python -m scripts.gen_env_example"
    )


def test_configuration_md_covers_every_setting() -> None:
    # Direction 1: every Settings field and EXTRA_VARS entry appears in the emitted page.
    assert check_docs_cover_config() == []


def test_doc_env_tokens_all_exist() -> None:
    # Direction 2: no doc mentions an env-var-shaped token that isn't a real setting,
    # an EXTRA_VARS entry, or an allowlisted non-setting (the DEMO_MODE drift class).
    errors = check_doc_env_tokens()
    assert errors == [], "\n".join(errors)


def test_inline_field_comments_not_leaked_into_docs() -> None:
    # Fields with trailing inline comments in config.py (e.g. WEBAUTHN_RP_ID) must
    # render a clean type and default — never the comment text — in the doc table.
    rendered = build_config_markdown()
    for line in rendered.splitlines():
        if line.startswith("| `WEBAUTHN_RP_ID`"):
            assert "| `str` |" in line
            assert "#" not in line
            break
    else:  # pragma: no cover - the coverage test above would fail first
        raise AssertionError("WEBAUTHN_RP_ID row missing from configuration.md")
