import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

/* THE POLICY, THE RETRAIN AND THE FEEDBACK QUEUE LEFT THIS FILE on 21 September 2026 (#1291):
   Balance sets its own confidence threshold, retrains itself, and approves a reader's correction
   the moment it is made. What a screen still asks is how the sorting went, and why one row
   landed where it did. */

export function useCategorizationMetrics(windowDays = 30) {
  return useQuery({
    queryKey: ["categorization", "metrics", windowDays],
    queryFn: () => api.categorization.metrics(windowDays),
    staleTime: 30_000,
  });
}

export function useCategorizationExplain(transactionId: string, enabled = true) {
  return useQuery({
    queryKey: ["categorization", "explain", transactionId],
    queryFn: () => api.categorization.explainTransaction(transactionId),
    enabled: enabled && !!transactionId,
    staleTime: 60_000,
  });
}
