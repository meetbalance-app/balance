"""
Categorisation based on ``bank_transaction_code`` from the raw payload.

Banks (and Enable Banking) provide an ISO20022 / proprietary booking code
per transaction. Only one of them names a category on its own: the ISO
subfamily ``SALA`` (salary). Every other code — a direct debit, a standing
order, POS, iDEAL — says how the money moved, not what for, and is left to
the earlier layers or to the fallback (the owner's rule 2, 22 September 2026).

Called as layer 6 in :func:`app.services.categorization.apply_categorization`,
**after** the merchant dictionary, **before** the uncategorized fallback.
"""
from __future__ import annotations

from typing import Any

# Mapping from the (plain uppercase) ``description`` field of ``bank_transaction_code`` to
# category_id. We match on description because ABN AMRO does not fill the ISO20022 code fields
# (domain/family/subfamily); only description + proprietary code.
# A DIRECT DEBIT OR A STANDING ORDER IS NOT A CATEGORY (the owner's rule 2): a direct debit whose
# counterparty says nothing is "don't know", never the parent Fixed costs, because a broad parent
# fills nothing: the reader chooses the leaf — telecom, insurance, a loan, a subscription — or
# nothing. The shape of the payment says how it was paid, not what for. Empty on purpose; the kind
# of transaction stays available in the trace and as a model feature.
_CODE_TO_CATEGORY: dict[str, str] = {}


def lookup_by_transaction_code(raw_payload: dict[str, Any] | None) -> str | None:
    """
    Try to find a category based on ``bank_transaction_code``.

    Returns ``None`` if the payload has no code or the code is not in
    :data:`_CODE_TO_CATEGORY`.
    """
    if not raw_payload:
        return None
    btc = raw_payload.get("bank_transaction_code")
    if not isinstance(btc, dict):
        return None

    description = btc.get("description")
    if isinstance(description, str):
        hit = _CODE_TO_CATEGORY.get(description.strip().upper())
        if hit is not None:
            return hit

    # Some providers fill subfamily or family (ISO20022). Example:
    # family="RCDT" (received credit transfer), subfamily="SALA" (salary).
    subfamily = btc.get("subfamily")
    if isinstance(subfamily, str):
        sub = subfamily.strip().upper()
        if sub == "SALA":
            return "cat_salary"

    return None
