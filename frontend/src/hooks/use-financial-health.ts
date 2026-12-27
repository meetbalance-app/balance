/**
 * useFinancialHealth — X6
 *
 * Reads the server-computed financial-health score (0–100) and its 4 components (goals · budget ·
 * net-worth growth · fixed-cost ratio, up to 25 points each). The scoring definition now lives in the
 * backend (`services/financial_health.py`) and the score carries a composite derivation trace, so this
 * hook is a thin fetch — the number can't drift from what the trace records. `ratio` is derived for the
 * component bars.
 */
import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { DashboardPeriodFilter, DerivationTrace } from "@/lib/types";

interface HealthComponent {
  key: "goals" | "budget" | "networth" | "fixed_costs";
  score: number; // 0–25
  max: number; // always 25
  ratio: number; // 0–1 (for display)
  available: boolean; // false if no data to compute this component
  /** The quantity this component was scored from — 0.71 for a 71% fixed-cost ratio. */
  measured?: number | null;
  /** How to read `measured`: a 0–1 share, a count, or a percentage-point delta. */
  measured_kind?: "ratio" | "count" | "delta_pct" | null;
  /** The value of `measured` at which this component scores its full 25. */
  full_at?: number | null;
  /** Which direction improves it. Fixed costs are the only "lower". */
  better_is?: "lower" | "higher" | null;
}

export interface FinancialHealth {
  /** `null` when nothing was measured — NOT zero. Zero is a score; nothing is an absence. */
  total: number | null;
  grade: "A" | "B" | "C" | "D" | "F" | null;
  components: HealthComponent[];
  /** The composite's derivation, for the panel the score's `/100` opens (#893). */
  trace: DerivationTrace | null;
  loading: boolean;
  /** The fetch failed. Distinct from `loading` and distinct from a genuine score of zero. */
  errored: boolean;
  /** Try again — her error state has an action, and without this it could only state a fact. */
  refetch: () => void;
}

export function useFinancialHealth(period: DashboardPeriodFilter = {}): FinancialHealth {
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ["dashboard", "financial-health", period],
    queryFn: () => api.dashboard.financialHealth(period),
    staleTime: 30_000,
  });

  return useMemo<FinancialHealth>(() => {
    if (!data) {
      /**
       * NOT `{ total: 0, grade: "F" }`.
       *
       * That is what this returned, and the drawer printed it: a failed fetch put a score of
       * ZERO and a grade of F on screen — the worst possible reading of someone's finances,
       * produced by a network error. Her `lade.fout.nooit` names this case in as many words:
       * "een score van 0/100, een lege meter of € 0 — dat zijn metingen, en er is niet gemeten."
       *
       * `null` cannot be mistaken for a measurement, and it forces every consumer to say what it
       * does when there is no number. `isError` is carried out separately from `loading` because
       * "not yet" and "not at all" are different sentences on screen.
       */
      return {
        total: null,
        grade: null,
        components: [],
        trace: null,
        loading: isLoading,
        errored: isError,
        refetch,
      };
    }
    return {
      total: data.total,
      grade: data.grade,
      trace: data.financial_health_trace ?? null,
      components: data.components.map((c) => ({
        key: c.key,
        score: c.score,
        max: c.max,
        ratio: c.max ? c.score / c.max : 0,
        available: c.available,
        // THE LEVER, carried through. These four were declared on HealthComponent, sent by the
        // API and dropped right here, so the drawer's closing sentence — the one line that says
        // WHICH part to pull and at what value it scores full marks — matched nothing and never
        // rendered. It was written, translated, reviewed and invisible.
        measured: c.measured,
        measured_kind: c.measured_kind,
        full_at: c.full_at,
        better_is: c.better_is,
      })),
      loading: isLoading,
      errored: false,
      refetch,
    };
  }, [data, isLoading, isError, refetch]);
}
