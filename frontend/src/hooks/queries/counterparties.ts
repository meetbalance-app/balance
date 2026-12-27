import { useQuery } from "@tanstack/react-query";

import { ApiError, api } from "@/lib/api";

/**
 * One counterparty's figures (#1082). Off until a name is given.
 *
 * A 404 IS AN ANSWER, NOT AN ERROR: "no row names this counterparty" is a state the page draws
 * (a typed URL, a renamed counterparty), so it arrives as `null` rather than as a failed query
 * that would retry, log and read like the server broke.
 */
export function useCounterpartyOverview(name: string) {
  return useQuery({
    queryKey: ["counterparties", "overview", name],
    queryFn: async () => {
      try {
        return await api.counterparties.overview(name);
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }
    },
    enabled: name.trim().length > 0,
    staleTime: 30_000,
  });
}
