"use client";

import { useMemo } from "react";

// Through the barrel, not `queries/system`: a test that mocks the barrel sees no other door.
import { useFxRates } from "@/hooks/use-api";
import { getBaseCurrency } from "@/lib/installation-region";
import { missingRateCodes } from "@/lib/utils";

/**
 * Are the exchange rates in hand for the currencies this card actually holds?
 *
 * HER RULING OF 13 AUGUST, and the point of it is that "rates not loaded yet" is NOT a new card
 * state. It is the same card, not finished. So it goes into the gate every card already has:
 *
 *     const { data } = useSomething();
 *     const { rates, pending, missing } = useFxReady(rows.map((r) => r.currency));
 *     const { skeleton, dimmed } = useSkeletonGate(isLoading || pending, hasData);
 *
 * And then the threshold does the work. Measured on the review instance the rates arrive in
 * 83 ms, comfortably inside the gate's 200 ms, so in the ordinary case NOTHING appears — no
 * dash, no skeleton, no dim. The card waits those 83 ms, which is exactly what that threshold
 * was written for. On a slow link it crosses 200 ms and there is a skeleton, which is then the
 * right answer too.
 *
 * A CARD THAT HOLDS ONLY EUROS WAITS FOR NOTHING. `pending` is false the moment every currency
 * handed in is EUR (or absent), whatever the query is doing — there is no conversion to wait
 * for. That is the one thing a call site has to know, and it knows it from its own rows.
 *
 * `missing` is the other case and it is permanent: the rates ARE here and this currency is not
 * among them, or came typed without an ECB quote (#1849). Nothing to wait for, the amount is not
 * calculable, and the card says which currency it could not convert instead of a bare dash.
 */
export function useFxReady(currencies: readonly (string | null | undefined)[]) {
  const { data, isLoading } = useFxRates();
  const rates = data?.rates;
  const withoutAQuote = data?.without_a_quote;
  // The base needs no rate (#1851): its own amounts are already in it.
  const base = getBaseCurrency();

  const needsRates = useMemo(
    () => currencies.some((c) => c != null && c !== "" && c.toUpperCase() !== base),
    [currencies, base],
  );

  const missing = useMemo(
    () => (needsRates ? missingRateCodes(currencies, rates, withoutAQuote) : []),
    [needsRates, currencies, rates, withoutAQuote],
  );

  return {
    rates,
    /** Currencies whose rate was typed without an ECB quote: no figure converts at them. */
    withoutAQuote,
    /** The card is not finished: it holds a foreign amount and the rates are still on their way. */
    pending: needsRates && isLoading,
    /** Currencies the rates cannot convert — permanent, and the reason to print beside a dash. */
    missing,
  };
}
