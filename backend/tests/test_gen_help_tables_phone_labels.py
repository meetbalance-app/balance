"""`scripts/gen_help_tables.py`: the phone's settings tree is written in words, every one (#1315).

The generated block in `what-balance-does.md` printed `applock` — the screen's id in
`mobile-settings.tsx` — in the middle of a sentence, because the label map had no entry for it and
fell back to the id. It also called the phone's "AI memory" what the categorisation engine has
learned, which is a different thing. The generator's own renderer runs here against the real tree,
never a copy of its map, and a destination the map has no words for must stop it the way every
other source it no longer understands does.

ONE NAME PER PAGE (#1905): a phone row that opens a topic of the settings register carries that
topic's title, so the block's words for a screen may describe it but may not be the name of a
DIFFERENT page. They said "notifications" for the row titled Notification channels, while on a
larger screen Notifications is the event grid, which the phone does not have.

COUNTED WHERE IT IS SHOWN (#2075): the hub leaves out a row whose topic this installation is not
offered (#1932), SimpleFIN Bridge outside the US and Canada, and the block counted it everywhere.
The generator reads the same two things the hub does, `VIEW_TOPIC` and the register's
`offeredOnly`, and says the smaller count beside the larger one.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _generator():
    spec = importlib.util.spec_from_file_location(
        "gen_help_tables", REPO / "scripts" / "gen_help_tables.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _citations():
    """The citation gate, for the one reading of the register and the phone's topic map."""
    spec = importlib.util.spec_from_file_location(
        "check_help_citations_phone_words", REPO / "scripts" / "check_help_citations.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _phone_words() -> dict[str, str]:
    """The generator's own label map, read out of its source rather than copied here."""
    source = (REPO / "scripts" / "gen_help_tables.py").read_text(encoding="utf-8")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef) and node.name == "render_phone_settings":
            for statement in node.body:
                if isinstance(statement, ast.Assign) and any(
                    isinstance(target, ast.Name) and target.id == "labels"
                    for target in statement.targets
                ):
                    return ast.literal_eval(statement.value)
    raise AssertionError("render_phone_settings no longer holds a `labels` map to read")


def test_no_phone_screen_is_worded_as_the_name_of_another_page() -> None:
    gate = _citations()
    english = json.loads(gate.EN_JSON.read_text(encoding="utf-8"))
    title = {
        topic: gate._label(key, english, english).casefold()
        for topic, _group, key in gate._topics()
    }
    block = re.search(
        r"const VIEW_TOPIC\b[^=]*=\s*\{(.*?)\};",
        gate.PHONE_SETTINGS.read_text(encoding="utf-8"),
        re.DOTALL,
    )
    assert block, "VIEW_TOPIC in mobile-settings.tsx no longer reads"
    own = dict(re.findall(r'(\w+): "([\w-]+)"', block.group(1)))
    words = _phone_words()
    # THE INSTRUMENT FIRST: an empty register, map or label map would make the clash list empty.
    assert title and own and words
    clashes = sorted(
        f"{view}: {phrase!r} is the name of the {topic!r} page"
        for view, phrase in words.items()
        for topic, name in title.items()
        if phrase.casefold().removeprefix("the ") == name and own.get(view) != topic
    )
    assert clashes == []


def test_the_phone_block_names_app_lock_and_the_assistants_memory_in_words() -> None:
    block = _generator().render_phone_settings()
    assert "app lock" in block
    assert "applock" not in block
    assert "what the assistant remembers" in block


def test_a_screen_the_map_has_no_words_for_stops_the_generator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gen = _generator()
    real_read = gen._read

    def with_an_unnamed_screen(path: Path) -> str:
        text = real_read(path)
        if path.name == "mobile-settings.tsx":
            # One more destination in the `View` union; the switch sends it to <Generic>.
            return text.replace('| "applock"', '| "applock"\n  | "newscreen"', 1)
        return text

    monkeypatch.setattr(gen, "_read", with_an_unnamed_screen)
    with pytest.raises(gen.SourceDrift, match="newscreen"):
        gen.render_phone_settings()


def _stub_sentence(block: str) -> tuple[int, list[str], str]:
    """The stub paragraph's count, the screens it names and what follows the list."""
    found = re.search(
        r"\*\*(\d+) are a title and a sentence only\*\* — (.*?)\. (They name.*)", block, re.DOTALL
    )
    assert found, f"the stub paragraph no longer reads:\n{block}"
    names = re.split(r", | and ", found.group(2))
    return int(found.group(1)), names, found.group(3)


def test_simplefin_bridge_is_counted_only_where_its_route_is_offered() -> None:
    count, names, tail = _stub_sentence(_generator().render_phone_settings())
    # The instrument first: the count is the list it heads (7 on 5 October 2026).
    assert count == len(names)
    assert "SimpleFIN Bridge" in names
    # One fewer outside the US and Canada (6 on 5 October 2026), and the clause names the row.
    assert f"Outside the US and Canada, {count - 1}: SimpleFIN Bridge is offered only there." in tail


def test_a_tree_with_no_stub_filtered_by_route_says_no_smaller_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gen = _generator()
    real_read = gen._read

    def offered_everywhere(path: Path) -> str:
        text = real_read(path)
        if path.name == "registry.ts":
            assert 'offeredOnly: "simplefin",' in text, "the register no longer reads as expected"
            return text.replace('offeredOnly: "simplefin",', "", 1)
        return text

    monkeypatch.setattr(gen, "_read", offered_everywhere)
    count, names, tail = _stub_sentence(gen.render_phone_settings())
    assert "SimpleFIN Bridge" in names and count == len(names)
    assert "Outside" not in tail
    assert "offered only" not in tail


def test_an_unreadable_view_topic_stops_the_generator(monkeypatch: pytest.MonkeyPatch) -> None:
    gen = _generator()
    real_read = gen._read

    def renamed(path: Path) -> str:
        text = real_read(path)
        if path.name == "mobile-settings.tsx":
            assert "const VIEW_TOPIC:" in text, "mobile-settings.tsx no longer reads as expected"
            return text.replace("const VIEW_TOPIC:", "const VIEW_TOPICS:", 1)
        return text

    monkeypatch.setattr(gen, "_read", renamed)
    with pytest.raises(gen.SourceDrift, match="VIEW_TOPIC"):
        gen.render_phone_settings()


def test_a_working_screen_offered_on_one_route_only_stops_the_generator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gen = _generator()
    real_read = gen._read

    def sessions_on_one_route(path: Path) -> str:
        text = real_read(path)
        if path.name == "registry.ts":
            # The sessions topic opens a working phone screen; its count would then differ per route.
            return text.replace('id: "sessions",', 'id: "sessions",\n    offeredOnly: "simplefin",', 1)
        return text

    monkeypatch.setattr(gen, "_read", sessions_on_one_route)
    with pytest.raises(gen.SourceDrift, match="sessions"):
        gen.render_phone_settings()
