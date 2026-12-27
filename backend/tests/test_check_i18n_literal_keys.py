"""The gate that reads every `t("key")` against en.json (the "common.back" button, 21 September 2026).

ACCEPTANCE. A component that asks `t("common.back")` while no locale has `common.back` makes the
gate exit non-zero and name the file, the line and the key; the same tree with the key present is
green and says how many literal keys it read. The shapes the page's siblings use are each their own
case, because a gate that reads one shape and is silent on the rest is the blindness this replaces:
a one-level ternary reads BOTH branches, a `_plural`-only key keeps its base legitimate, a literal
under a TypeScript cast is still a literal, `tr(t, "key", …)` takes its key from the second
argument, a `function tr(` definition is not a call, and an expression is COUNTED as unreadable —
never taken as clean. Test files are skipped, so this file's own fake keys cannot trip the tree.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "check_i18n_literal_keys.py"


def load():
    spec = importlib.util.spec_from_file_location("check_i18n_literal_keys", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


EN = {
    "common": {"backToDashboard": "Back to the dashboard", "cancel": "Cancel"},
    "rows": {"count": "{count} row", "count_plural": "{count} rows"},
    "sort": {"amount": "Amount", "count": "Count"},
}


def tree(tmp_path: Path, component: str, test_file: str = "") -> tuple[Path, Path]:
    src = tmp_path / "frontend" / "src"
    (src / "components").mkdir(parents=True)
    (src / "components" / "page.tsx").write_text(component, encoding="utf-8")
    if test_file:
        (src / "components" / "page.test.tsx").write_text(test_file, encoding="utf-8")
    en = src / "en.json"
    en.write_text(json.dumps(EN), encoding="utf-8")
    return src, en


def run(mod, src: Path, en: Path, capsys) -> tuple[int, str]:
    code = mod.main(["--src", str(src), "--en", str(en)])
    return code, capsys.readouterr().out


def test_a_key_no_locale_has_is_named_with_its_file_and_line(tmp_path, capsys):
    mod = load()
    src, en = tree(tmp_path, 'const a = t("common.cancel");\nconst b = t("common.back");\n')
    code, out = run(mod, src, en, capsys)
    assert code == 1
    assert "page.tsx:2" in out and "'common.back'" in out
    assert "common.cancel" not in out


def test_every_shape_the_pages_use_is_read(tmp_path, capsys):
    mod = load()
    component = "\n".join(
        [
            'const a = t("common.cancel");',
            "const b = t('common.backToDashboard');",
            "const c = t(`common.cancel`);",
            'const d = t(sortBy === "amount" ? "sort.amount" : "sort.count");',
            'const e = t("rows.count", { count });',  # only rows.count_plural's base — still a key
            'const f = t("common.cancel" as TKey);',
            'const g = tr(t, "common.cancel", "Cancel");',
            'const h = tr("common.cancel", "Cancel");',
            'const i = messageOf("common.cancel");',
            "const j = t(\n  'common.cancel',\n);",
        ]
    )
    src, en = tree(tmp_path, component)
    code, out = run(mod, src, en, capsys)
    assert code == 0, out
    assert "11 literal key(s)" in out  # the ternary counts as two


def test_a_ternary_is_read_on_both_branches(tmp_path, capsys):
    mod = load()
    src, en = tree(tmp_path, 'const d = t(byAmount ? "sort.amount" : "sort.missing");\n')
    code, out = run(mod, src, en, capsys)
    assert code == 1
    assert "'sort.missing'" in out and "sort.amount" not in out


def test_an_expression_is_counted_as_unreadable_never_as_clean(tmp_path, capsys):
    mod = load()
    component = "\n".join(
        [
            "const a = t(key);",
            "const b = t(`sort.${field}`);",
            "function tr(key: string, fallback: string) { return t(key) || fallback; }",
        ]
    )
    src, en = tree(tmp_path, component)
    code, out = run(mod, src, en, capsys)
    assert code == 0
    # `t(key)` twice and the template literal: three calls it cannot read; the definition is none.
    assert "3 call(s) could not be read" in out


def test_test_files_are_skipped(tmp_path, capsys):
    mod = load()
    src, en = tree(tmp_path, 'const a = t("common.cancel");\n', test_file='expect(t("nothing.here")).toBe("nothing.here");\n')
    code, _ = run(mod, src, en, capsys)
    assert code == 0


def test_the_tree_itself_is_green():
    """The repository as it stands: every literal key at a call site exists (the gate's own claim)."""
    mod = load()
    known = mod.flat_keys(json.loads(mod.EN.read_text(encoding="utf-8")))
    missing, seen, _ = mod.scan(mod.SRC, known)
    assert missing == [], missing
    assert seen > 3000
