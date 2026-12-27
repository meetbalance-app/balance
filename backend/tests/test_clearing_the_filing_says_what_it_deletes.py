""""Clear all filing" says what it deletes (#1356).

The line under the button said "Your categories and rules stay." The button runs
`categorization_reset.run(level="all")`, whose `clear_everything` deletes every rule — and then files
every row again, where the line said it "lands back in Uncategorised". The confirm dialog did not
mention the rules at all; only the result line afterwards did. This lays the sentence next to what
the code deletes, so the two cannot part again silently.
"""
from __future__ import annotations

import inspect
import json
import pathlib

from app.services import categorization_reset

MESSAGES = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "i18n" / "messages" / "en.json"


def _copy() -> dict[str, str]:
    return json.loads(MESSAGES.read_text(encoding="utf-8"))["settingsGovernance"]


def test_the_code_still_deletes_the_rules() -> None:
    assert "delete(Rule)" in inspect.getsource(categorization_reset.clear_everything)


def test_the_line_and_the_dialog_say_the_rules_go() -> None:
    copy = _copy()
    for key in ("resetLine", "resetDialogBody"):
        text = copy[key].lower()
        assert "rule" in text and ("deleted" in text or "deletes" in text), key
        assert "rules stay" not in text, key
        assert "uncategorised" not in text, f"{key}: the rows are filed again, they do not stay Uncategorised"
