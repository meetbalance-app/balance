"""Ask the external model again about the counterparties a category delete released (#2173).

WHAT THIS IS. A hard delete of a category releases every answer of the external model that named it
(`model_answers.forget_category`, #1587): no category, "doubt", and the counterparty is not asked
again. Until #2143 the public demo kept its answers in the operator's file, so a demo visitor's
delete released the operator's answers for a category the operator still has.

WHAT IT DOES. It counts the answers of that shape and, with --apply, takes them out of the file, so
the next night's run asks those counterparties again. A released answer cannot be told from the
model's own "cannot place it", which has the same shape, so both are asked again: one request for
about a hundred of them, on the reader's own key.

NO BACKUP: the file is a cache the run derives again by asking (`model_answers`), and nothing of the
reader's own work is in it. It prints counts only, never a counterparty's name.

Run:  cd backend && uv run python -m scripts.fix_released_model_answers          # counts what it would do
      cd backend && uv run python -m scripts.fix_released_model_answers --apply  # takes them out
"""
from __future__ import annotations

import sys

from app.services import model_answers


def main(argv: list[str]) -> int:
    """The number of released answers; with ``--apply`` they are taken out of the file."""
    answers = model_answers.load_answers()
    released = [key for key, answer in answers.items()
                if answer.get("category_id") is None and answer.get("certainty") == "doubt"]
    print(f"{len(released)} of {len(answers)} answers name no category (released, or not placed by the model).")
    if "--apply" in argv and released:
        model_answers.save_answers({k: a for k, a in answers.items() if k not in set(released)},
                                   model_answers.load_failure())
        print(f"Taken out: the next run asks those {len(released)} counterparties again.")
    elif released:
        print("Dry run: nothing changed. Run again with --apply to have them asked again.")
    return len(released)


if __name__ == "__main__":
    main(sys.argv[1:])
