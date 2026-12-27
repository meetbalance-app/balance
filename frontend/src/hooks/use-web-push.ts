"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";

type PushPermission = "default" | "granted" | "denied" | "unsupported";

export interface WebPushState {
  supported: boolean;
  permission: PushPermission;
  subscribed: boolean;
  subscriptionId: number | null;
  triggers: string;
  vapidKey: string;
  enabled: boolean; // PUSH_NOTIFICATIONS_ENABLED on backend
  loading: boolean;
}

const DEFAULT_TRIGGERS = "budget,sync_error,token_expiry,large_debit,daily_alerts";

export function useWebPush() {
  const [state, setState] = useState<WebPushState>({
    supported: false,
    permission: "default",
    subscribed: false,
    subscriptionId: null,
    triggers: DEFAULT_TRIGGERS,
    vapidKey: "",
    enabled: false,
    loading: true,
  });

  const checkState = useCallback(async () => {
    if (
      typeof window === "undefined" ||
      !("serviceWorker" in navigator) ||
      !("PushManager" in window)
    ) {
      setState((s) => ({ ...s, supported: false, loading: false }));
      return;
    }

    try {
      const { key, enabled } = await api.notifications.getVapidKey();
      const isEnabled = enabled === "true" && !!key;

      const permission = Notification.permission as PushPermission;
      let subscribed = false;
      let subscriptionId: number | null = null;
      let triggers = DEFAULT_TRIGGERS;

      if (permission === "granted" && isEnabled) {
        const reg = await navigator.serviceWorker.ready;
        const existing = await reg.pushManager.getSubscription();
        if (existing) {
          // Check if it's still registered on the backend
          try {
            const subs = await api.notifications.listSubscriptions();
            const match = subs.find((s) => s.endpoint === existing.endpoint);
            if (match) {
              subscribed = true;
              subscriptionId = match.id;
              triggers = match.triggers;
            }
          } catch {
            // backend unavailable, treat as subscribed locally
            subscribed = true;
          }
        }
      }

      setState({
        supported: true,
        permission,
        subscribed,
        subscriptionId,
        triggers,
        vapidKey: key,
        enabled: isEnabled,
        loading: false,
      });
    } catch {
      setState((s) => ({ ...s, loading: false }));
    }
  }, []);

  useEffect(() => {
    void checkState();
  }, [checkState]);

  const subscribe = useCallback(
    async (triggers: string = DEFAULT_TRIGGERS): Promise<boolean> => {
      if (!state.vapidKey) return false;
      try {
        const perm = await Notification.requestPermission();
        if (perm !== "granted") {
          setState((s) => ({ ...s, permission: perm as PushPermission }));
          return false;
        }

        const reg = await navigator.serviceWorker.ready;
        const existing = await reg.pushManager.getSubscription();
        if (existing) await existing.unsubscribe();

        const sub = await reg.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: _urlBase64ToUint8Array(state.vapidKey) as unknown as ArrayBuffer,
        });

        const json = sub.toJSON() as { endpoint: string; keys: Record<string, string> };
        const result = await api.notifications.subscribe({
          endpoint: json.endpoint,
          keys: json.keys,
          user_agent: navigator.userAgent.slice(0, 200),
          triggers,
        });

        setState((s) => ({
          ...s,
          permission: "granted",
          subscribed: true,
          subscriptionId: result.id,
          triggers,
        }));
        return true;
      } catch (err) {
        console.error("Push subscribe failed:", err);
        return false;
      }
    },
    [state.vapidKey],
  );

  const unsubscribe = useCallback(async (): Promise<void> => {
    try {
      const reg = await navigator.serviceWorker.ready;
      const existing = await reg.pushManager.getSubscription();
      if (existing) {
        await api.notifications.unsubscribe(existing.endpoint);
        await existing.unsubscribe();
      }
      setState((s) => ({ ...s, subscribed: false, subscriptionId: null }));
    } catch (err) {
      console.error("Push unsubscribe failed:", err);
    }
  }, []);

  const updateTriggers = useCallback(
    async (triggers: string): Promise<void> => {
      if (!state.subscriptionId) return;
      await api.notifications.updateTriggers(state.subscriptionId, triggers);
      setState((s) => ({ ...s, triggers }));
    },
    [state.subscriptionId],
  );

  return { state, subscribe, unsubscribe, updateTriggers, refresh: checkState };
}

function _urlBase64ToUint8Array(base64String: string): Uint8Array {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const rawData = window.atob(base64);
  const outputArray = new Uint8Array(rawData.length);
  for (let i = 0; i < rawData.length; ++i) {
    outputArray[i] = rawData.charCodeAt(i);
  }
  return outputArray;
}
