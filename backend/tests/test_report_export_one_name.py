"""One export, one name — on disk, in the header and on the shelf.

WHAT WENT WRONG. The same exported report carried three different names. The browser saved
``Balance — Household cashflow — 2026-08-01–2026-08-28.pdf``; the server's ``Content-Disposition``
said ``household-cashflow.pdf``; and the copy filed in the vault was ``Balance_Report_2026-08-28``
under a row labelled only ``Household cashflow``. Seven exports of one template on one day were
seven identical rows, and the only thing telling them apart was a timestamp the reader has to
translate into "which period was that one about".

The period is what distinguishes two runs of one report, so it belongs in the name. The client now
sends ONE canonical string as ``file_name``; the server slugs it for the header and stores it
verbatim as the archive's title, and the archive download derives from that title rather than from
the creation date.

THE HEADER IS LATIN-1 AND THE TITLE IS NOT. The canonical name carries an em dash and may carry any
letter a report name can, so the archive filename is slugged rather than passed through — a raw
title in a ``Content-Disposition`` is a header a client may refuse outright.
"""

from datetime import UTC, datetime

from app.models.report_template import ReportArchive
from app.services.report_archives import build_archive_download_filename


def _archive(**kwargs) -> ReportArchive:
    defaults = {
        "id": "rpt_arc_test",
        "user_id": 1,
        "filename": "stored-file.pdf",
        "title": None,
        "storage_path": "/tmp/stored-file.pdf",
        "created_at": datetime(2026, 8, 28, 18, 2, tzinfo=UTC),
    }
    defaults.update(kwargs)
    return ReportArchive(**defaults)


def test_the_download_carries_the_name_the_export_was_given():
    """The title the client sent is what comes back off the shelf."""
    name = build_archive_download_filename(
        archive=_archive(title="Balance — Huishoudelijke cashflow — 2026-08-01–2026-08-28")
    )

    assert name.endswith(".pdf")
    # The separator is the archive's own (`_`, matching the `Balance_Report_` it replaces); what is
    # asserted is that the report's NAME survives into the file, not which glyph joins the words.
    assert "huishoudelijke" in name.lower() and "cashflow" in name.lower(), name
    # The period is the whole point: two runs of one report differ by nothing else.
    assert "2026-08-01" in name and "2026-08-28" in name, name
    # A header value is latin-1: nothing above ASCII may survive into it.
    assert name.isascii(), name


def test_two_runs_of_one_report_on_one_day_are_different_files():
    """The defect, stated as the thing it broke."""
    august = build_archive_download_filename(
        archive=_archive(title="Balance — Huishoudelijke cashflow — 2026-08-01–2026-08-28")
    )
    july = build_archive_download_filename(
        archive=_archive(title="Balance — Huishoudelijke cashflow — 2026-07-01–2026-07-31")
    )

    assert august != july


def test_an_archive_with_no_title_still_gets_a_name():
    """Rows written before the client sent one, and any row whose title is empty."""
    name = build_archive_download_filename(archive=_archive(title=None))

    assert name == "Balance_Report_2026-08-28.pdf"
