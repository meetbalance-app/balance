"""The two bank-import routes name the file formats their readers know (#1835).

The `file` field of the preflight still read `.txt/.csv/.log/.pdf` after readers for CAMT.053,
MT940 and OFX/QFX had joined, and the commit route, which takes the same file again, read
`.txt/.csv/.pdf`. The API docs therefore described half of what the import reads.
"""

from __future__ import annotations

import pytest

from app.main import app

READERS = ("CSV", "PDF", "CAMT.053", "MT940", "OFX", "QFX")


@pytest.mark.parametrize(
    "path",
    ["/api/v1/transactions/import/bank/preflight", "/api/v1/transactions/import/bank/commit"],
    ids=["preflight", "commit"],
)
def test_the_file_field_names_every_format_a_reader_knows(path: str) -> None:
    schema = app.openapi()
    ref = schema["paths"][path]["post"]["requestBody"]["content"]["multipart/form-data"]["schema"]["$ref"]
    description = schema["components"]["schemas"][ref.rsplit("/", 1)[1]]["properties"]["file"]["description"]
    missing = [name for name in READERS if name not in description]
    assert missing == [], f"{path}: {description!r} does not name {missing}"
