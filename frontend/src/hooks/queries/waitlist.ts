import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { WaitlistLaunchWords } from "@/lib/types";

const WAITLIST = ["waitlist"] as const;

/**
 * The owner's waitlist screen (#2080). EVERY READ IS LOGGED on the server — one activity row per
 * opening or search — so nothing here refetches on its own: no focus refetch, no retry, no poll.
 * A search is sent when the owner submits it, never per keystroke.
 */
export function useWaitlist(q: string, page: number, pageSize: number) {
  return useQuery({
    queryKey: [...WAITLIST, "list", q, page, pageSize],
    queryFn: () => api.waitlist.list(q, (page - 1) * pageSize, pageSize),
    placeholderData: keepPreviousData,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    retry: false,
  });
}

export function useWaitlistUnsubscribes() {
  return useQuery({
    queryKey: [...WAITLIST, "unsubscribes"],
    queryFn: api.waitlist.unsubscribes,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    retry: false,
  });
}

export function useEraseWaitlistSignup() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.waitlist.erase(id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: [...WAITLIST, "list"] }),
  });
}

export function useWaitlistLookup() {
  return useMutation({ mutationFn: (email: string) => api.waitlist.lookup(email) });
}

export function useSendLaunchMail() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (texts: Record<"en" | "nl" | "de", WaitlistLaunchWords>) =>
      api.waitlist.launchMail(texts),
    onSettled: () => void qc.invalidateQueries({ queryKey: [...WAITLIST, "list"] }),
  });
}
