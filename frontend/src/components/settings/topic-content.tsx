"use client";

import dynamic from "next/dynamic";
import type { ComponentType } from "react";
import type { SettingsTopicId } from "./registry";

/**
 * THE GATE. This map is typed `Record<SettingsTopicId, ...>`, and `SettingsTopicId` is derived
 * from the register itself — so a topic with no component here, or a component here with no
 * topic in the register, is a TYPE ERROR. `npm run type-check` runs in the push gate and the
 * build, which makes "a section without a register entry fails the build" mechanical rather
 * than a convention. That is the drift that put `trusted-proxies` on screen with no menu entry.
 *
 * Every section is loaded lazily. The point of giving each topic its own route is that opening
 * one topic does not pay for the other nineteen; a static import list here would put all twenty
 * back into every route's bundle and undo it.
 */
function TopicSkeleton() {
  return (
    <div className="card">
      <div className="h-64 animate-pulse rounded-card bg-bg-elevated/40" />
    </div>
  );
}

const lazySection = (loader: () => Promise<{ default: ComponentType }>) =>
  dynamic(loader, { ssr: false, loading: TopicSkeleton });

export const TOPIC_COMPONENTS: Record<SettingsTopicId, ComponentType> = {
  "enable-banking": lazySection(() =>
    import("./sections/enable-banking").then((m) => ({ default: m.EnableBankingSection })),
  ),
  simplefin: lazySection(() =>
    import("./sections/simplefin").then((m) => ({ default: m.SimpleFinSection })),
  ),
  sync: lazySection(() =>
    import("./sections/sync-settings").then((m) => ({ default: m.SyncSettingsSection })),
  ),
  "salary-cycle": lazySection(() =>
    import("./sections/salary-cycle").then((m) => ({ default: m.SalaryCycleSection })),
  ),
  "trusted-proxies": lazySection(() =>
    import("./sections/trusted-proxies").then((m) => ({ default: m.TrustedProxiesSection })),
  ),
  // The investments stand on this page too, in its one list with the assets and debts (#1820).
  assets: lazySection(() =>
    import("./sections/assets-and-investments").then((m) => ({ default: m.AssetsTopicSection })),
  ),
  crypto: lazySection(() =>
    import("./sections/crypto").then((m) => ({ default: m.CryptoSection })),
  ),
  merchants: lazySection(() =>
    import("./merchants-section").then((m) => ({ default: m.MerchantsSection })),
  ),
  categories: lazySection(() =>
    import("./categories-section").then((m) => ({ default: m.CategoriesSection })),
  ),
  rules: lazySection(() => import("./rules-section").then((m) => ({ default: m.RulesSection }))),
  "receipt-inbox": lazySection(() =>
    import("./sections/receipt-inbox").then((m) => ({ default: m.ReceiptInboxSection })),
  ),
  categorization: lazySection(() =>
    import("./sections/categorization-governance").then((m) => ({
      default: m.CategorizationGovernanceSection,
    })),
  ),
  notifications: lazySection(() =>
    import("./sections/notification-matrix").then((m) => ({
      default: m.NotificationMatrixSection,
    })),
  ),
  "notification-channels": lazySection(() =>
    import("./sections/notification-channels").then((m) => ({
      default: m.NotificationChannelsSection,
    })),
  ),
  "app-lock": lazySection(() =>
    import("./sections/app-lock").then((m) => ({ default: m.AppLockSection })),
  ),
  "api-keys": lazySection(() =>
    import("./sections/api-keys").then((m) => ({ default: m.ApiKeysSection })),
  ),
  sessions: lazySection(() =>
    import("./sections/sessions").then((m) => ({ default: m.SessionsSection })),
  ),
  assistant: lazySection(() =>
    import("./sections/assistant").then((m) => ({ default: m.AssistantSection })),
  ),
  region: lazySection(() =>
    import("./sections/region").then((m) => ({ default: m.RegionSection })),
  ),
  system: lazySection(() =>
    import("./sections/system").then((m) => ({ default: m.SystemSection })),
  ),
  integrations: lazySection(() =>
    import("./sections/integrations").then((m) => ({ default: m.IntegrationsSection })),
  ),
  logs: lazySection(() => import("./sections/logs").then((m) => ({ default: m.LogsSection }))),
};
