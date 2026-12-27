"""The Dutch demo household's bank writes its descriptions in Dutch (#2169, item 5).

A Dutch bank does not write "Salary", "Groceries" or "Savings deposit" under a booking, yet the Dutch
household booked those five English texts every month, beside its own Dutch ones ("Aanvulling
noodbuffer", "Storting noodbuffer"). They are what a reader of the Dutch demo sees in the list and
in a row's detail, whatever the language of the screens around them. Each now has the household's
own Dutch text, and the rows that carried them are still there under it.
"""

from __future__ import annotations

import time_machine
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.transaction import Transaction
from app.services import demo_data
from tests.schema_template import create_schema

#: The English texts the Dutch household wrote, and the Dutch one each became.
_DUTCH_FOR = {
    "Salary": "Salaris",  # allow-dutch: the demo bank's own words
    "Incoming transfer": "Overboeking ontvangen",  # allow-dutch: as above
    "Groceries": "Boodschappen",  # allow-dutch: as above
    "Savings deposit": "Inleg vakantiesparen",  # allow-dutch: as above
    "Month-end sweep": "Maandoverschot",  # allow-dutch: as above
}


def _descriptions() -> list[str | None]:
    """Every description the Dutch household books, built on a fixed day."""
    engine = create_engine("sqlite://")
    with time_machine.travel("2026-10-01 12:00:00", tick=False), Session(engine) as session:
        create_schema(engine)
        demo_data.build_household(session, "nl")
        session.commit()
        found = list(session.execute(select(Transaction.description)).scalars())
    engine.dispose()
    return found


def test_the_dutch_household_writes_none_of_the_english_texts() -> None:
    descriptions = _descriptions()
    assert descriptions, "the household booked nothing, so nothing was measured"
    english = sorted({text for text in descriptions if text in _DUTCH_FOR})
    assert english == [], f"the Dutch demo still writes {english}"


def test_each_english_text_became_its_dutch_one() -> None:
    written = set(_descriptions())
    missing = sorted(dutch for dutch in _DUTCH_FOR.values() if dutch not in written)
    assert missing == [], f"no row of the Dutch demo carries {missing}"
