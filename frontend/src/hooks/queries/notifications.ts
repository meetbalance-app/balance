import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type { NotificationChannelCreate, NotificationChannelUpdate } from "@/lib/types";
import { api } from "@/lib/api";

const CHANNELS_KEY = ["notifications", "channels"] as const;
const PRESETS_KEY = ["notifications", "presets"] as const;

export function useNotificationPresets() {
  return useQuery({
    queryKey: PRESETS_KEY,
    queryFn: () => api.notifications.listPresets(),
    staleTime: 60_000,
  });
}

export function useNotificationChannels() {
  return useQuery({
    queryKey: CHANNELS_KEY,
    queryFn: () => api.notifications.listChannels(),
    staleTime: 10_000,
  });
}

export function useCreateNotificationChannel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: NotificationChannelCreate) => api.notifications.createChannel(payload),
    onSuccess: () => qc.invalidateQueries({ queryKey: CHANNELS_KEY }),
  });
}

export function useUpdateNotificationChannel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, payload }: { id: number; payload: NotificationChannelUpdate }) =>
      api.notifications.updateChannel(id, payload),
    onSuccess: () => qc.invalidateQueries({ queryKey: CHANNELS_KEY }),
  });
}

export function useDeleteNotificationChannel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => api.notifications.deleteChannel(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: CHANNELS_KEY }),
  });
}

export function useTestNotificationChannel() {
  return useMutation({
    mutationFn: (id: number) => api.notifications.testChannel(id),
  });
}

export function useApplyNotificationChannelPreset() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, presetId }: { id: number; presetId: string }) =>
      api.notifications.applyChannelPreset(id, presetId),
    onSuccess: () => qc.invalidateQueries({ queryKey: CHANNELS_KEY }),
  });
}
