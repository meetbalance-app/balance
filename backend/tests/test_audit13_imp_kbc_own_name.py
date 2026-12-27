"""Audit 13, IMP: a CSV with the account holder's `Naam` before `Naam tegenpartij` (KBC's export).

KBC Belgium's CSV export heads its columns `Rekeningnummer;Rubrieknaam;Naam;Munt;...;Naam
tegenpartij;...`: `Naam` is the holder of the exported account, the same on every row, and the
counterparty is `Naam tegenpartij`. The generic CSV reader takes the FIRST column whose header is
any counterparty alias, so every row is booked as a payment to (or from) the reader themself.
"""

from __future__ import annotations

from app.services.bank_importers import BankImporterFactory, GenericCsvParser

KBC_CSV = (
    "Rekeningnummer;Rubrieknaam;Naam;Munt;Afschriftnummer;Datum;Omschrijving;Valuta;Bedrag;Saldo;"
    "credit;debet;rekeningnummer tegenpartij;BIC tegenpartij;Naam tegenpartij;Adres tegenpartij;"
    "gestructureerde mededeling;Vrije mededeling\n"
    "BE68 5390 0754 7034;;JAN JANSSENS;EUR;00001;15/01/2026;BETALING VIA BANCONTACT;15/01/2026;"
    "-12,50;987,50;;12,50;BE00 0000 0000 0001;GKCCBEBB;DELHAIZE BRUSSEL;;;\n"
    "BE68 5390 0754 7034;;JAN JANSSENS;EUR;00001;16/01/2026;OVERSCHRIJVING;16/01/2026;"
    "100,00;1087,50;100,00;;BE00 0000 0000 0002;GKCCBEBB;PIET PEETERS;;;huur\n"
)


def test_the_counterparty_is_naam_tegenpartij_not_the_account_holder() -> None:
    parser = BankImporterFactory().detect_parser(KBC_CSV)
    assert isinstance(parser, GenericCsvParser)
    rows = parser.parse(KBC_CSV).transactions
    names = [row.counterparty_name for row in rows]
    assert names == ["DELHAIZE BRUSSEL", "PIET PEETERS"], (
        f"the review shows the account holder as every row's counterparty ({names}); "
        "right is the column 'Naam tegenpartij': ['DELHAIZE BRUSSEL', 'PIET PEETERS']"
    )
