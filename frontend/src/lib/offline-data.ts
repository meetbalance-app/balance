const LAST_LIVE_READ_AT_KEY = "balance.offline.last-live-read-at";
const LIVE_READ_EVENT = "balance:offline-live-read";

function hasBrowserStorage(): boolean {
  return typeof window !== "undefined" && typeof window.localStorage !== "undefined";
}

export function readLastLiveReadAt(): number | null {
  if (!hasBrowserStorage()) {
    return null;
  }

  try {
    const raw = window.localStorage.getItem(LAST_LIVE_READ_AT_KEY);
    if (!raw) {
      return null;
    }
    const parsed = Number(raw);
    return Number.isFinite(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

export function markLastLiveReadAt(timestamp = Date.now()): void {
  if (!hasBrowserStorage()) {
    return;
  }

  try {
    window.localStorage.setItem(LAST_LIVE_READ_AT_KEY, String(timestamp));
  } catch {
    return;
  }

  window.dispatchEvent(new CustomEvent<number>(LIVE_READ_EVENT, { detail: timestamp }));
}

export function subscribeLastLiveReadAt(listener: (timestamp: number | null) => void): () => void {
  if (typeof window === "undefined") {
    return () => {
      // no-op
    };
  }

  const onCustom = (event: Event) => {
    const detail = (event as CustomEvent<number>).detail;
    if (typeof detail === "number" && Number.isFinite(detail)) {
      listener(detail);
      return;
    }
    listener(readLastLiveReadAt());
  };

  const onStorage = (event: StorageEvent) => {
    if (event.key === LAST_LIVE_READ_AT_KEY) {
      listener(readLastLiveReadAt());
    }
  };

  window.addEventListener(LIVE_READ_EVENT, onCustom as EventListener);
  window.addEventListener("storage", onStorage);

  return () => {
    window.removeEventListener(LIVE_READ_EVENT, onCustom as EventListener);
    window.removeEventListener("storage", onStorage);
  };
}
