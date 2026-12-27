"""The legal pages follow their two switches in the built site (#487).

`scripts/check_legal_pages.mjs` reads `PRIVACY_ENABLED` and `CLOUD_LEGAL_ENABLED` from the landing's
config and holds the built dist to them. The first publishes the privacy page, the second the terms
and the imprint, which wait for Balance Cloud (the owner's decision of 6 October 2026). A page whose
switch is off is not built in any locale, nothing links to it and none of its text ships; a page
whose switch is on is prerendered in all three locales, its placeholders shown marked, and every
page's foot names it. These tests build a small dist for each state and run the gate on it, the way
CI and the preflight run it on the real one.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

GATE = Path(__file__).resolve().parents[2] / "scripts" / "check_legal_pages.mjs"
LOCALES = {"en": "", "nl": "nl/", "de": "de/"}
PAGES = ("privacy", "terms", "impressum")


def _node() -> str:
    node = shutil.which("node")
    assert node, "node runs this gate in CI and in the preflight; it must be on PATH here too"
    return node


def _config(tmp: Path, *, privacy: bool, cloud: bool) -> Path:
    path = tmp / "config.ts"
    path.write_text(
        f"export const PRIVACY_ENABLED: boolean = {str(privacy).lower()};\n"
        f"export const CLOUD_LEGAL_ENABLED: boolean = {str(cloud).lower()};\n",
        encoding="utf-8",
    )
    return path


def _write(dist: Path, rel: str, html: str) -> None:
    path = dist / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")


def _page(locale: str, body: str) -> str:
    return f'<!doctype html><html lang="{locale}"><head><title>x</title></head><body>{body}</body></html>'


def _foot(locale: str, pages: tuple[str, ...] = PAGES) -> str:
    return "".join(f'<a href="/{LOCALES[locale]}{page}/">{page}</a>' for page in pages)


def _site(tmp: Path, *, legal: bool, foot: bool, pages: tuple[str, ...] = PAGES) -> Path:
    """Home and founding in three locales, their foot with or without the links to `pages`, and
    those pages in three locales when `legal` is set, each with one marked placeholder and the foot."""
    dist = tmp / "dist"
    for locale, prefix in LOCALES.items():
        for rel in (f"{prefix}index.html", f"founding/{prefix}index.html"):
            _write(dist, rel, _page(locale, f'<a href="/{prefix}">home</a>{_foot(locale, pages) if foot else ""}'))
        if legal:
            for page in pages:
                body = (
                    f'<div class="lp" data-legal-page="{page}"><p>Run by '
                    f'<mark data-placeholder="">[FULL NAME]</mark>.</p>{_foot(locale, pages)}</div>'
                )
                _write(dist, f"{prefix}{page}/index.html", _page(locale, body))
    _write(dist, "assets/index-abc.js", 'console.log("home");')
    return dist


def _run(
    dist: Path, config: Path, legal: Path | None = None, *, draft: bool = True
) -> subprocess.CompletedProcess[str]:
    """`draft` is CI's draft build (LEGAL_DRAFT=1), in which a page may show its placeholders marked;
    the tests below that build pages with placeholders run as one unless they say otherwise."""
    extra = [f"--legal={legal}"] if legal else []
    env = {k: v for k, v in os.environ.items() if k != "LEGAL_DRAFT"} | ({"LEGAL_DRAFT": "1"} if draft else {})
    return subprocess.run(
        [_node(), str(GATE), f"--dist={dist}", f"--config={config}", *extra],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )


def test_switched_off_with_nothing_built_passes(tmp_path: Path) -> None:
    out = _run(_site(tmp_path, legal=False, foot=False), _config(tmp_path, privacy=False, cloud=False))
    assert out.returncode == 0, out.stderr
    assert "switches off" in out.stdout


def test_switched_off_a_built_page_is_refused(tmp_path: Path) -> None:
    dist = _site(tmp_path, legal=False, foot=False)
    _write(dist, "nl/terms/index.html", _page("nl", "<p>terms</p>"))
    out = _run(dist, _config(tmp_path, privacy=False, cloud=False))
    assert out.returncode == 1
    assert "/nl/terms/ is built while its switch is off" in out.stderr


def test_switched_off_a_link_to_a_legal_page_is_refused(tmp_path: Path) -> None:
    out = _run(_site(tmp_path, legal=False, foot=True), _config(tmp_path, privacy=False, cloud=False))
    assert out.returncode == 1
    assert "links to /privacy/ while its switch is off" in out.stderr


def test_switched_off_their_text_in_a_bundle_is_refused(tmp_path: Path) -> None:
    # Unlinked and unbuilt is still shipped when the text rides along in a chunk.
    dist = _site(tmp_path, legal=False, foot=False)
    _write(dist, "assets/legal-xyz.js", 'e("div",{"data-legal-page":t})')
    out = _run(dist, _config(tmp_path, privacy=False, cloud=False))
    assert out.returncode == 1
    assert "legal-xyz.js" in out.stderr


def test_switched_on_nine_pages_marked_placeholders_and_the_foot_pass(tmp_path: Path) -> None:
    out = _run(_site(tmp_path, legal=True, foot=True), _config(tmp_path, privacy=True, cloud=True))
    assert out.returncode == 0, out.stderr
    assert "9 placeholder(s) shown marked" in out.stdout


def test_switched_on_a_missing_page_is_refused(tmp_path: Path) -> None:
    dist = _site(tmp_path, legal=True, foot=True)
    (dist / "de" / "impressum" / "index.html").unlink()
    out = _run(dist, _config(tmp_path, privacy=True, cloud=True))
    assert out.returncode == 1
    assert "/de/impressum/ is missing while its switch is on" in out.stderr


def test_switched_on_a_bare_placeholder_is_refused(tmp_path: Path) -> None:
    # A detail the owner has not supplied, shown as plain text, reads like a real one.
    dist = _site(tmp_path, legal=True, foot=True)
    body = f'<div data-legal-page="privacy"><p>Registered under [KVK NUMBER].</p>{_foot("en")}</div>'
    _write(dist, "privacy/index.html", _page("en", body))
    out = _run(dist, _config(tmp_path, privacy=True, cloud=True))
    assert out.returncode == 1
    assert "shows [KVK NUMBER] as bare text" in out.stderr


def test_switched_on_a_foot_without_the_links_is_refused(tmp_path: Path) -> None:
    out = _run(_site(tmp_path, legal=True, foot=False), _config(tmp_path, privacy=True, cloud=True))
    assert out.returncode == 1
    assert "does not link to /nl/impressum/" in out.stderr


def test_a_switch_it_cannot_read_is_a_finding_not_a_pass(tmp_path: Path) -> None:
    config = tmp_path / "config.ts"
    config.write_text("export const PRIVACY_ENABLED = import.meta.env.X === '1';\n", encoding="utf-8")
    out = _run(_site(tmp_path, legal=False, foot=False), config)
    assert out.returncode == 1
    assert "cannot read" in out.stderr


def test_the_one_switch_of_before_the_split_is_not_read_as_either(tmp_path: Path) -> None:
    config = tmp_path / "config.ts"
    config.write_text("export const LEGAL_ENABLED: boolean = false;\n", encoding="utf-8")
    out = _run(_site(tmp_path, legal=False, foot=False), config)
    assert out.returncode == 1
    assert "PRIVACY_ENABLED" in out.stderr


ONLY_PRIVACY = ("privacy",)


def test_privacy_alone_built_and_named_passes(tmp_path: Path) -> None:
    dist = _site(tmp_path, legal=True, foot=True, pages=ONLY_PRIVACY)
    out = _run(dist, _config(tmp_path, privacy=True, cloud=False))
    assert out.returncode == 0, out.stderr
    assert "3 placeholder(s) shown marked" in out.stdout


def test_privacy_alone_a_built_terms_page_is_refused(tmp_path: Path) -> None:
    dist = _site(tmp_path, legal=True, foot=True, pages=ONLY_PRIVACY)
    _write(dist, "de/terms/index.html", _page("de", '<div data-legal-page="terms"><p>terms</p></div>'))
    out = _run(dist, _config(tmp_path, privacy=True, cloud=False))
    assert out.returncode == 1
    assert "/de/terms/ is built while its switch is off" in out.stderr


def test_privacy_alone_a_link_to_the_imprint_is_refused(tmp_path: Path) -> None:
    dist = _site(tmp_path, legal=True, foot=True, pages=ONLY_PRIVACY)
    _write(dist, "nl/index.html", _page("nl", f'{_foot("nl", ONLY_PRIVACY)}<a href="/nl/impressum/">colofon</a>'))
    out = _run(dist, _config(tmp_path, privacy=True, cloud=False))
    assert out.returncode == 1
    assert "links to /nl/impressum/ while its switch is off" in out.stderr


def test_privacy_alone_the_terms_text_in_a_bundle_is_refused(tmp_path: Path) -> None:
    # The privacy page's script is built, and the terms must not ride along in it.
    dist = _site(tmp_path, legal=True, foot=True, pages=ONLY_PRIVACY)
    legal = tmp_path / "legal.ts"
    legal.write_text(
        "const PRIVACY: LegalDoc = {\n  title: 'Privacy',\n  intro: 'What happens on this site.',\n"
        "const TERMS: LegalDoc = {\n  title: 'Terms',\n  intro: 'The agreement for the Cloud.',\n"
        "const IMPRESSUM: LegalDoc = {\n  title: 'Imprint',\n  intro: 'Who runs it.',\n",
        encoding="utf-8",
    )
    _write(dist, "assets/legal-main-abc.js", 'const t={intro:"The agreement for the Cloud."}')
    out = _run(dist, _config(tmp_path, privacy=True, cloud=False), legal)
    assert out.returncode == 1
    assert "carries the terms text while its switch is off" in out.stderr


def _form(locale: str, *, link: bool) -> str:
    """The waitlist form as WaitlistForm.tsx renders it: an e-mail field, and the line under it."""
    privacy = f' · <a href="/{LOCALES[locale]}privacy/">privacy</a>' if link else ""
    return f'<form><input type="email" required><button>Join</button><p>Your email.{privacy}</p></form>'


def test_a_waitlist_form_linking_to_its_privacy_page_passes(tmp_path: Path) -> None:
    dist = _site(tmp_path, legal=True, foot=True, pages=ONLY_PRIVACY)
    _write(dist, "nl/index.html", _page("nl", _form("nl", link=True) + _foot("nl", ONLY_PRIVACY)))
    out = _run(dist, _config(tmp_path, privacy=True, cloud=False))
    assert out.returncode == 0, out.stderr


def test_a_waitlist_form_without_the_privacy_link_is_refused(tmp_path: Path) -> None:
    # Acceptance 4: every waitlist form links to the privacy page, not only the foot below it.
    dist = _site(tmp_path, legal=True, foot=True, pages=ONLY_PRIVACY)
    _write(dist, "de/index.html", _page("de", _form("de", link=False) + _foot("de", ONLY_PRIVACY)))
    out = _run(dist, _config(tmp_path, privacy=True, cloud=False))
    assert out.returncode == 1
    assert "a waitlist form that does not link to /de/privacy/" in out.stderr


def test_a_waitlist_form_while_the_privacy_page_is_off_is_refused(tmp_path: Path) -> None:
    dist = _site(tmp_path, legal=False, foot=False)
    _write(dist, "index.html", _page("en", _form("en", link=False)))
    out = _run(dist, _config(tmp_path, privacy=False, cloud=False))
    assert out.returncode == 1
    assert "a waitlist form while the privacy page is off" in out.stderr


def _privacy_only(tmp: Path, body: str) -> Path:
    """The privacy page alone published, its English page holding `body`."""
    dist = _site(tmp, legal=True, foot=True, pages=ONLY_PRIVACY)
    _write(dist, "privacy/index.html", _page("en", f'<div data-legal-page="privacy"><article>{body}</article>{_foot("en", ONLY_PRIVACY)}</div>'))
    for locale in ("nl", "de"):
        _write(dist, f"{locale}/privacy/index.html", _page(locale, f'<div data-legal-page="privacy"><article><p>Run by Jan.</p></article>{_foot(locale, ONLY_PRIVACY)}</div>'))
    return dist


def test_a_published_privacy_page_with_its_text_complete_passes(tmp_path: Path) -> None:
    dist = _privacy_only(tmp_path, "<p>This website is run by Jan.</p>")
    out = _run(dist, _config(tmp_path, privacy=True, cloud=False), draft=False)
    assert out.returncode == 0, out.stderr


def test_a_published_privacy_page_with_a_marked_placeholder_is_refused(tmp_path: Path) -> None:
    # Acceptance 1: the page that goes live shows the lawyer's text, with no placeholder open.
    dist = _privacy_only(tmp_path, '<p>Run by <mark data-placeholder="">[FULL NAME]</mark>.</p>')
    out = _run(dist, _config(tmp_path, privacy=True, cloud=False), draft=False)
    assert out.returncode == 1
    assert "/privacy/ still shows [FULL NAME]" in out.stderr


def test_the_draft_build_may_show_a_marked_placeholder(tmp_path: Path) -> None:
    dist = _privacy_only(tmp_path, '<p>Run by <mark data-placeholder="">[FULL NAME]</mark>.</p>')
    out = _run(dist, _config(tmp_path, privacy=True, cloud=False), draft=True)
    assert out.returncode == 0, out.stderr


def test_a_privacy_page_naming_what_comes_with_cloud_is_refused(tmp_path: Path) -> None:
    # Acceptance 3: no Balance Cloud processing, no Mollie, no KvK number.
    body = "<p>Mollie handles a payment.</p><p>Registered with the Chamber of Commerce (KvK).</p><span>In Balance Cloud</span>"
    out = _run(_privacy_only(tmp_path, body), _config(tmp_path, privacy=True, cloud=False), draft=False)
    assert out.returncode == 1
    for word in ("Mollie", "KvK", "Chamber of Commerce", "In Balance Cloud"):
        assert f"/privacy/ names {word}" in out.stderr, out.stderr
