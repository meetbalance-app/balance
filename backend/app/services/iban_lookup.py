"""
Local IBAN → bank-name lookup. No external API calls.

Key format: "{COUNTRYCODE}_{iban[4:8].upper()}"
For NL IBANs this yields the 4-letter BIC bank code (e.g. "NL_ABNA" = ABN AMRO).
For other countries the same pattern works when the bank code is alphabetic
(LT, GB); numeric codes (BE, DE) are included selectively.
"""

from __future__ import annotations

# fmt: off
_BANK_NAMES: dict[str, str] = {
    "NL_ABNA": "ABN AMRO",
    "NL_INGB": "ING",
    "NL_RABO": "Rabobank",
    "NL_SNSB": "SNS Bank",
    "NL_TRIO": "Triodos Bank",
    "NL_KNAB": "Knab",
    "NL_BUNQ": "bunq",
    "NL_ASNB": "ASN Bank",
    "NL_RBRB": "RegioBank",
    "NL_FVLB": "Van Lanschot Kempen",
    "NL_NWAB": "de Volksbank",
    "NL_NNBA": "Nationale-Nederlanden",
    "NL_BNGH": "BNG Bank",
    "NL_HAND": "Handelsbanken",
    "NL_DEUT": "Deutsche Bank NL",
    "NL_MONY": "Moneyou",
    "NL_REVO": "Revolut",
    "NL_TRWI": "Wise",
    "NL_KASA": "Kas Bank",
    "NL_CITI": "Citibank NL",
    "NL_FBHL": "Florius",
    "NL_LOYD": "Lloyds Bank NL",
    "NL_BKCH": "Bank of China NL",
    "NL_ICBK": "ICBC NL",
    "NL_MOBI": "ASN Mobiel",
    "NL_NTSB": "N26",
    "NL_PBNL": "Postbank NL",
    "NL_FRGH": "Friesland Bank",
    "NL_DHBN": "Demir-Halk Bank",
    "NL_HHBA": "Hollandsche Bank-Unie",
    # BE IBAN: BE + 2 check + 3 digit bankcode + 7 account + 2 check = 16 chars
    # iban[4:8] yields the first 4 digits of the BBAN
    "BE_0000": "BNP Paribas Fortis",
    "BE_0010": "BNP Paribas Fortis",
    "BE_0630": "Argenta",
    "BE_0680": "Belfius",
    "BE_0690": "Belfius",
    "BE_0734": "KBC Bank",
    "BE_0780": "KBC Bank",
    "BE_0851": "Crelan",
    "BE_0967": "Wise",        # Wise EUR accounts
    # DE IBAN: DE + 2 + 8-digit BLZ + 10 account = 22 chars
    # iban[4:8] = first 4 digits of the Bankleitzahl
    "DE_1001": "Deutsche Bank",
    "DE_2001": "Deutsche Bank Hamburg",
    "DE_3704": "Commerzbank Köln",
    "DE_5004": "Commerzbank",
    "DE_7002": "UniCredit / HypoVereinsbank",
    "LT_3250": "Revolut",
    "LT_1214": "Paysera",
    "LT_6000": "N26",
    "IE_AIBK": "AIB",
    "IE_BOFI": "Bank of Ireland",
    "IE_REVO": "Revolut",
    "IE_ULSB": "Ulster Bank",
    "GB_REVO": "Revolut",
    "GB_MONZ": "Monzo",
    "GB_NWBK": "NatWest",
    "GB_HBUK": "HSBC UK",
    "GB_LOYD": "Lloyds Bank",
    "GB_BARC": "Barclays",
    "GB_TRWI": "Wise",
    "FR_BNPA": "BNP Paribas",
    "FR_SOGE": "Société Générale",
    "FR_CMCI": "Crédit Mutuel",
    "ES_CAHA": "CaixaBank",
    "ES_BBVA": "BBVA",
    "ES_SABR": "Banco Sabadell",
    "PL_BREX": "mBank",
    "PL_INGB": "ING Bank Śląski",
}
# fmt: on


def bank_name_from_iban(iban: str | None) -> str | None:
    """
    Return the bank name based on the IBAN, or None if unknown.

    Works from a local lookup table; makes no external calls.
    """
    if not iban or len(iban) < 8:
        return None
    clean = iban.upper().replace(" ", "")
    country = clean[:2]
    bank_code = clean[4:8]
    return _BANK_NAMES.get(f"{country}_{bank_code}")
