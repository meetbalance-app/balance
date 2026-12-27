import { getBaseCurrency } from "@/lib/installation-region";
import type { Investment, InvestmentSummary, ManualAsset, ManualAssetSummary } from "@/lib/types";

/**
 * What the server answers for a test's assets and holdings (#1850): `value_base` per item and the
 * two summaries, each currency's total converted once into the base at `rates` (units of the base
 * per unit, as `/system/fx/rates` serves them). A currency without a rate withholds every total and
 * is named; an item without a figure withholds them unnamed. Cents throughout, as the twins hold.
 */
type Held = { current_value: number | null; currency: string };

function inBase(amount: number, code: string, base: string, rates: Record<string, number>) {
  if (code === base) return amount;
  const rate = rates[code];
  return typeof rate === "number" && rate > 0 ? Math.round(amount * rate * 100) / 100 : null;
}

function total(items: readonly Held[], base: string, rates: Record<string, number>) {
  const cents = new Map<string, number>();
  for (const item of items) {
    if (item.current_value === null) return null;
    cents.set(
      item.currency,
      (cents.get(item.currency) ?? 0) + Math.round(item.current_value * 100),
    );
  }
  let sum = 0;
  for (const [code, minor] of cents) {
    const converted = inBase(minor / 100, code, base, rates);
    if (converted === null) return null;
    sum += Math.round(converted * 100);
  }
  return sum / 100;
}

function missing(items: readonly Held[], base: string, rates: Record<string, number>): string[] {
  const codes = items.map((i) => i.currency).filter((c) => inBase(1, c, base, rates) === null);
  return [...new Set(codes)].sort();
}

export function withValueBase<T extends Held & { value_base?: number | null }>(
  items: readonly T[],
  rates: Record<string, number>,
  base = getBaseCurrency(),
): T[] {
  return items.map((item) => ({
    ...item,
    value_base:
      item.current_value === null ? null : inBase(item.current_value, item.currency, base, rates),
  }));
}

export function assetSummary(
  assets: readonly ManualAsset[],
  rates: Record<string, number>,
  base = getBaseCurrency(),
): ManualAssetSummary {
  const active = assets.filter((a) => a.is_active);
  const owned = active.filter((a) => !a.is_liability);
  const owed = active.filter((a) => a.is_liability);
  const unconvertible = missing(active, base, rates);
  const [held, debt] = [total(owned, base, rates), total(owed, base, rates)];
  const known = unconvertible.length === 0 && held !== null && debt !== null;
  // Each kind's own total, where the server spreads each side's over them (#1919).
  const kinds = [...new Set(active.map((a) => a.kind))].map((kind) => {
    const rows = active.filter((a) => a.kind === kind);
    return { kind, count: rows.length, value: known ? total(rows, base, rates) : null };
  });
  return {
    base_currency: base,
    total_assets: known ? held : null,
    total_liabilities: known ? debt : null,
    net: known ? Math.round((held - debt) * 100) / 100 : null,
    asset_count: owned.length,
    liability_count: owed.length,
    kinds,
    unconvertible_currencies: unconvertible,
  };
}

export function investmentSummary(
  holdings: readonly Investment[],
  rates: Record<string, number>,
  base = getBaseCurrency(),
): InvestmentSummary {
  const active = holdings.filter((h) => h.is_active);
  const unconvertible = missing(active, base, rates);
  const withheld = unconvertible.length > 0 || active.some((h) => h.current_value === null);
  const figure = (items: readonly Held[]) => (withheld ? null : total(items, base, rates));
  const priced = (items: readonly Investment[]) => items.filter((h) => h.cost_basis !== null);
  const costs = (items: readonly Investment[]) =>
    priced(items).map((h) => ({ current_value: h.cost_basis, currency: h.currency }));
  const kinds = [...new Set(active.map((h) => h.kind))].map((kind) => {
    const rows = active.filter((h) => h.kind === kind);
    return {
      kind,
      holding_count: rows.length,
      value: figure(rows),
      priced_value: figure(priced(rows)),
      cost: figure(costs(rows)),
    };
  });
  kinds.sort((a, b) => (b.value ?? -1) - (a.value ?? -1));
  return {
    base_currency: base,
    holding_count: active.length,
    value: figure(active),
    priced_value: figure(priced(active)),
    cost: figure(costs(active)),
    kinds,
    unconvertible_currencies: unconvertible,
  };
}
