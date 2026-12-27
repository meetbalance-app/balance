"use client";

import { useEffect, useMemo, useState } from "react";

import { readLastLiveReadAt, subscribeLastLiveReadAt } from "@/lib/offline-data";

export interface OfflineStatus {
  online: boolean;
  lastLiveReadAt: number | null;
  staleMinutes: number | null;
}

export function useOfflineStatus(): OfflineStatus {
  const [online, setOnline] = useState(true);
  const [lastLiveReadAt, setLastLiveReadAt] = useState<number | null>(null);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (typeof window === "undefined") {
      return;
    }

    setOnline(window.navigator.onLine);
    setLastLiveReadAt(readLastLiveReadAt());

    const onOnline = () => setOnline(true);
    const onOffline = () => setOnline(false);

    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);

    const unsubscribe = subscribeLastLiveReadAt((value) => {
      setLastLiveReadAt(value);
    });

    const timerId = window.setInterval(() => {
      setNow(Date.now());
    }, 60_000);

    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
      unsubscribe();
      window.clearInterval(timerId);
    };
  }, []);

  const staleMinutes = useMemo(() => {
    if (online || lastLiveReadAt == null) {
      return null;
    }

    const elapsed = Math.max(0, now - lastLiveReadAt);
    if (elapsed === 0) {
      return 0;
    }
    return Math.max(1, Math.floor(elapsed / 60_000));
  }, [lastLiveReadAt, now, online]);

  return {
    online,
    lastLiveReadAt,
    staleMinutes,
  };
}
