import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { setInstallationRegion } from "@/lib/installation-region";
import type { InstallationRegion, RegionWrite } from "@/lib/types";

/** Hand the backend's answer to the formatters (`lib/installation-region.ts`). */
export function adoptInstallationRegion(region: InstallationRegion): void {
  setInstallationRegion({
    country: region.country,
    timeZone: region.timezone,
    firstWeekday: region.first_weekday,
    chosen: region.chosen,
    baseCurrency: region.base_currency,
  });
}

/** The installation's country and timezone (#1799), and its base currency (#1851). */
export function useInstallationRegion(enabled = true) {
  return useQuery({
    queryKey: ["region"],
    queryFn: () => api.region.read(),
    staleTime: 5 * 60_000,
    enabled,
  });
}

export function useRegionOptions() {
  return useQuery({
    queryKey: ["region", "options"],
    queryFn: () => api.region.options(),
    staleTime: 60 * 60_000,
  });
}

/** Change the country, the zone, or both. Every screen redraws in the new notation and day: the
 *  answer is adopted at once, and everything that counts days is fetched again. */
export function useUpdateInstallationRegion() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: RegionWrite) => api.region.write(body),
    onSuccess: (region) => {
      qc.setQueryData(["region"], region);
      adoptInstallationRegion(region);
      return qc.invalidateQueries();
    },
  });
}
