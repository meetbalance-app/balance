"use client";

import { useEffect, useMemo, useState } from "react";
import { cn } from "@/lib/utils";
import { BellRing, Trash2, Webhook } from "lucide-react";

import {
  useApplyNotificationChannelPreset,
  useCreateNotificationChannel,
  useDeleteNotificationChannel,
  useNotificationChannels,
  useNotificationPresets,
  useTestNotificationChannel,
  useUpdateNotificationChannel,
} from "@/hooks/use-api";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useT } from "@/lib/i18n/context";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { SectionCard, Toast } from "../section-card";
import { useSettingsTopicState } from "../settings-chrome";
import { TRIGGER_ROWS } from "./notification-triggers";
import { SettingsHelp } from "../settings-help";

// monthly_report is channels-only (not in the push matrix)
const CHANNEL_ONLY_TRIGGERS = [
  {
    key: "monthly_report",
    labelKey: "settings.notifMatrix.triggerMonthlyReport" as const,
    labelFallback: "Monthly report",
  },
] as const;

const ALL_CHANNEL_TRIGGERS = [
  ...TRIGGER_ROWS.map(({ key, labelKey, labelFallback }) => ({ key, labelKey, labelFallback })),
  ...CHANNEL_ONLY_TRIGGERS,
] as const;

// A new channel starts without the weekly copilot digest: the reader switches it on (#2070).
const NEW_CHANNEL_TRIGGERS: string[] = ALL_CHANNEL_TRIGGERS.map((t) => t.key).filter(
  (key) => key !== "copilot_digest",
);

type ChannelServiceOption = {
  type: string;
  labelKey: string;
  fallbackLabel: string;
  hintKey: string;
  fallbackHint: string;
  example: string;
};

const CHANNEL_SERVICES: readonly ChannelServiceOption[] = [
  {
    type: "discord",
    labelKey: "settings.notifications.serviceDiscord",
    fallbackLabel: "Discord",
    hintKey: "settings.notifications.serviceDiscordHint",
    fallbackHint: "Send alerts to a Discord webhook channel.",
    example: "discord://webhook_id/webhook_token",
  },
  {
    type: "telegram",
    labelKey: "settings.notifications.serviceTelegram",
    fallbackLabel: "Telegram",
    hintKey: "settings.notifications.serviceTelegramHint",
    fallbackHint: "Send direct bot messages to Telegram chats.",
    example: "tgram://bot_token/chat_id",
  },
  {
    type: "slack",
    labelKey: "settings.notifications.serviceSlack",
    fallbackLabel: "Slack",
    hintKey: "settings.notifications.serviceSlackHint",
    fallbackHint: "Deliver notifications to a Slack channel.",
    example: "slack://token_a/token_b/token_c/#alerts",
  },
  {
    type: "gotify",
    labelKey: "settings.notifications.serviceGotify",
    fallbackLabel: "Gotify",
    hintKey: "settings.notifications.serviceGotifyHint",
    fallbackHint: "Use your self-hosted Gotify endpoint.",
    example: "gotify://gotify.example.com/app_token",
  },
  {
    type: "email",
    labelKey: "settings.notifications.serviceEmail",
    fallbackLabel: "Email",
    hintKey: "settings.notifications.serviceEmailHint",
    fallbackHint: "Send alerts via SMTP email.",
    example: "mailto://smtp_user:smtp_pass@smtp.example.com?to=alerts@example.com",
  },
  {
    type: "pushover",
    labelKey: "settings.notifications.servicePushover",
    fallbackLabel: "Pushover",
    hintKey: "settings.notifications.servicePushoverHint",
    fallbackHint: "Push alerts to the Pushover app.",
    example: "pover://user_key@api_token",
  },
  {
    type: "apprise",
    labelKey: "settings.notifications.serviceCustom",
    fallbackLabel: "Custom / Apprise",
    hintKey: "settings.notifications.serviceCustomHint",
    fallbackHint: "Use any Apprise-compatible service URL.",
    example: "apprise://",
  },
] as const;

const DEFAULT_CHANNEL_SERVICE = "discord";

type ChannelServicePresetField = {
  key: string;
  labelKey: string;
  fallbackLabel: string;
  placeholder: string;
  type?: "text" | "password" | "number";
  required?: boolean;
};

type ChannelServicePreset = {
  fields: readonly ChannelServicePresetField[];
  build: (values: Record<string, string>) => string;
};

function _v(values: Record<string, string>, key: string): string {
  return (values[key] ?? "").trim();
}

function _enc(value: string): string {
  return encodeURIComponent(value.trim());
}

function _host(value: string): string {
  return value
    .trim()
    .replace(/^https?:\/\//i, "")
    .replace(/^\/+|\/+$/g, "");
}

const CHANNEL_SERVICE_PRESETS: Partial<Record<string, ChannelServicePreset>> = {
  discord: {
    fields: [
      {
        key: "webhook_id",
        labelKey: "settings.notifications.fieldDiscordWebhookId",
        fallbackLabel: "Webhook ID",
        placeholder: "123456789012345678",
      },
      {
        key: "webhook_token",
        labelKey: "settings.notifications.fieldDiscordWebhookToken",
        fallbackLabel: "Webhook token",
        placeholder: "long_discord_webhook_token",
        type: "password",
      },
    ],
    build: (values) => {
      const webhookId = _v(values, "webhook_id");
      const webhookToken = _v(values, "webhook_token");
      if (!webhookId || !webhookToken) {
        return "";
      }
      return `discord://${_enc(webhookId)}/${_enc(webhookToken)}`;
    },
  },
  telegram: {
    fields: [
      {
        key: "bot_token",
        labelKey: "settings.notifications.fieldTelegramBotToken",
        fallbackLabel: "Bot token",
        placeholder: "123456789:AA...",
        type: "password",
      },
      {
        key: "chat_id",
        labelKey: "settings.notifications.fieldTelegramChatId",
        fallbackLabel: "Chat ID",
        placeholder: "-1001234567890",
      },
    ],
    build: (values) => {
      const botToken = _v(values, "bot_token");
      const chatId = _v(values, "chat_id");
      if (!botToken || !chatId) {
        return "";
      }
      return `tgram://${_enc(botToken)}/${_enc(chatId)}`;
    },
  },
  slack: {
    fields: [
      /* ALL THREE ARE PASSWORDS — her panel 15: "Elk tokenveld is een password." Slack's webhook
        URL is one secret split over three fields, and two of them were printed in the clear while
        the third was masked: a reader shoulder-surfed on the first two has the same thing the
        third is hidden for. */
      {
        key: "token_a",
        labelKey: "settings.notifications.fieldSlackTokenA",
        fallbackLabel: "Token A",
        placeholder: "T00000000",
        type: "password",
      },
      {
        key: "token_b",
        labelKey: "settings.notifications.fieldSlackTokenB",
        fallbackLabel: "Token B",
        placeholder: "B00000000",
        type: "password",
      },
      {
        key: "token_c",
        labelKey: "settings.notifications.fieldSlackTokenC",
        fallbackLabel: "Token C",
        placeholder: "XXXXXXXXXXXXXXXX",
        type: "password",
      },
      {
        key: "channel",
        labelKey: "settings.notifications.fieldSlackChannel",
        fallbackLabel: "Channel",
        placeholder: "alerts",
      },
    ],
    build: (values) => {
      const tokenA = _v(values, "token_a");
      const tokenB = _v(values, "token_b");
      const tokenC = _v(values, "token_c");
      const channel = _v(values, "channel").replace(/^#/, "") || "alerts";
      if (!tokenA || !tokenB || !tokenC) {
        return "";
      }
      return `slack://${_enc(tokenA)}/${_enc(tokenB)}/${_enc(tokenC)}/#${_enc(channel)}`;
    },
  },
  gotify: {
    fields: [
      {
        key: "host",
        labelKey: "settings.notifications.fieldHost",
        fallbackLabel: "Server host",
        placeholder: "gotify.example.com",
      },
      {
        key: "app_token",
        labelKey: "settings.notifications.fieldAppToken",
        fallbackLabel: "App token",
        placeholder: "gotify_app_token",
        type: "password",
      },
    ],
    build: (values) => {
      const host = _host(_v(values, "host"));
      const appToken = _v(values, "app_token");
      if (!host || !appToken) {
        return "";
      }
      return `gotify://${host}/${_enc(appToken)}`;
    },
  },
  email: {
    fields: [
      {
        key: "smtp_user",
        labelKey: "settings.notifications.fieldSmtpUser",
        fallbackLabel: "SMTP user",
        placeholder: "alerts@example.com",
      },
      {
        key: "smtp_pass",
        labelKey: "settings.notifications.fieldSmtpPassword",
        fallbackLabel: "SMTP password",
        placeholder: "smtp_password",
        type: "password",
      },
      {
        key: "smtp_host",
        labelKey: "settings.notifications.fieldSmtpHost",
        fallbackLabel: "SMTP host",
        placeholder: "smtp.example.com",
      },
      {
        key: "smtp_port",
        labelKey: "settings.notifications.fieldSmtpPort",
        fallbackLabel: "SMTP port (optional)",
        placeholder: "587",
        type: "number",
        required: false,
      },
      {
        key: "recipient",
        labelKey: "settings.notifications.fieldRecipient",
        fallbackLabel: "Recipient",
        placeholder: "ops@example.com",
      },
    ],
    build: (values) => {
      const smtpUser = _v(values, "smtp_user");
      const smtpPass = _v(values, "smtp_pass");
      const smtpHost = _host(_v(values, "smtp_host"));
      const smtpPort = _v(values, "smtp_port");
      const recipient = _v(values, "recipient");
      if (!smtpUser || !smtpPass || !smtpHost || !recipient) {
        return "";
      }
      const withPort = smtpPort ? `${smtpHost}:${_enc(smtpPort)}` : smtpHost;
      return `mailto://${_enc(smtpUser)}:${_enc(smtpPass)}@${withPort}?to=${_enc(recipient)}`;
    },
  },
  pushover: {
    fields: [
      {
        key: "user_key",
        labelKey: "settings.notifications.fieldPushoverUserKey",
        fallbackLabel: "User key",
        placeholder: "uQiRzpo4DXghDmr9QzzfQu27cmVRsG",
      },
      {
        key: "api_token",
        labelKey: "settings.notifications.fieldPushoverApiToken",
        fallbackLabel: "Application token",
        placeholder: "azGDORePK8LJCdXdxFAsQ4P2nJ6kE5",
        type: "password",
      },
    ],
    build: (values) => {
      const userKey = _v(values, "user_key");
      const apiToken = _v(values, "api_token");
      if (!userKey || !apiToken) {
        return "";
      }
      return `pover://${_enc(userKey)}@${_enc(apiToken)}`;
    },
  },
};

function joinTriggers(parts: string[]): string {
  return Array.from(new Set(parts)).join(",");
}

function serviceByType(channelType: string | null | undefined): ChannelServiceOption {
  const normalized = (channelType ?? "").trim().toLowerCase();
  return (
    CHANNEL_SERVICES.find((service) => service.type === normalized) ??
    CHANNEL_SERVICES.find((service) => service.type === "apprise") ??
    // Safe: CHANNEL_SERVICES is a non-empty literal (index 0 = "discord").
    CHANNEL_SERVICES[0]!
  );
}

export function NotificationChannelsSection() {
  const t = useT();
  const tr = (key: string, fallback: string, vars?: Record<string, string | number>) => {
    const value = t(key as never, vars as never);
    if (value !== key) {
      return value;
    }
    if (!vars) {
      return fallback;
    }
    return fallback.replace(/\{(\w+)\}/g, (_match, varName: string) => {
      if (!(varName in vars)) {
        return `{${varName}}`;
      }
      return String(vars[varName]);
    });
  };

  const { data, isLoading } = useNotificationChannels();
  const presetsQuery = useNotificationPresets();
  const createChannel = useCreateNotificationChannel();
  const updateChannel = useUpdateNotificationChannel();
  const applyChannelPreset = useApplyNotificationChannelPreset();
  const deleteChannel = useDeleteNotificationChannel();
  const confirm = useConfirm();
  const testChannel = useTestNotificationChannel();

  /* HOW MANY OF THE EIGHT SERVICES THIS INSTANCE DELIVERS THROUGH — her panel 30.
     COUNTED OVER DISTINCT SERVICE TYPES, not over rows: two Discord channels are one service,
     and "2 of 8" beside a list of three Discord rows would be a claim about the catalogue that
     the list does not support. Nothing configured hands up nothing.
     The tone matters here: without it "0 active" draws in the success green. */
  const channelList = data ?? [];
  const activeServices = new Set(
    channelList.filter((c) => c.is_active).map((c) => serviceByType(c.channel_type).type),
  ).size;
  useSettingsTopicState(
    isLoading || channelList.length === 0
      ? null
      : {
          badge: tr("settings.notifications.stateActive", "{count} active", {
            count: activeServices,
          }),
          line: tr("settings.notifications.stateOfServices", "Of {total} services", {
            total: CHANNEL_SERVICES.length,
          }),
          tone: activeServices === 0 ? "error" : undefined,
        },
  );

  const [name, setName] = useState("");
  const [selectedService, setSelectedService] = useState(DEFAULT_CHANNEL_SERVICE);
  const [presetValuesByService, setPresetValuesByService] = useState<
    Record<string, Record<string, string>>
  >({});
  const [showPresetValidation, setShowPresetValidation] = useState(false);
  const [targetUrl, setTargetUrl] = useState("");
  const [selectedPresetId, setSelectedPresetId] = useState<string | null>(null);
  const [selectedTriggers, setSelectedTriggers] = useState<string[]>(NEW_CHANNEL_TRIGGERS);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  const selectedServiceMeta = useMemo(() => serviceByType(selectedService), [selectedService]);

  const selectedServicePreset = useMemo(
    () => CHANNEL_SERVICE_PRESETS[selectedService] ?? null,
    [selectedService],
  );

  const selectedPresetValues = useMemo(
    () => presetValuesByService[selectedService] ?? {},
    [presetValuesByService, selectedService],
  );

  const generatedPresetUrl = useMemo(() => {
    if (!selectedServicePreset) {
      return "";
    }
    return selectedServicePreset.build(selectedPresetValues);
  }, [selectedServicePreset, selectedPresetValues]);

  const missingPresetFields = useMemo(() => {
    if (!selectedServicePreset) {
      return [] as ChannelServicePresetField[];
    }
    return selectedServicePreset.fields.filter((field) => {
      if (field.required === false) {
        return false;
      }
      return _v(selectedPresetValues, field.key).length === 0;
    });
  }, [selectedServicePreset, selectedPresetValues]);

  const canGeneratePresetUrl =
    generatedPresetUrl.trim().length > 0 && missingPresetFields.length === 0;

  const serviceLabel = useMemo(() => {
    return new Map(
      CHANNEL_SERVICES.map((entry) => [entry.type, tr(entry.labelKey, entry.fallbackLabel)]),
    );
  }, [t]); // eslint-disable-line react-hooks/exhaustive-deps

  const presetById = useMemo(
    () => new Map((presetsQuery.data ?? []).map((preset) => [preset.id, preset])),
    [presetsQuery.data],
  );

  const selectedPreset = useMemo(() => {
    if (!selectedPresetId) return null;
    return presetById.get(selectedPresetId) ?? null;
  }, [presetById, selectedPresetId]);

  async function handleCreate() {
    setMsg(null);
    try {
      await createChannel.mutateAsync({
        name: name.trim(),
        channel_type: selectedService,
        target_url: targetUrl.trim(),
        triggers: joinTriggers(selectedTriggers),
        preset_id: selectedPresetId ?? undefined,
        is_active: true,
      });
      setName("");
      setSelectedService(DEFAULT_CHANNEL_SERVICE);
      setTargetUrl("");
      setSelectedPresetId(null);
      setSelectedTriggers(NEW_CHANNEL_TRIGGERS);
      setMsg({ kind: "ok", text: tr("settings.notificationsChannelSaved", "Channel added.") });
    } catch (error) {
      // The reader gets the translated sentence; the diagnostic stays for whoever has to fix it.
      // `error.message` is the backend's own English string (#646/#654).
      console.error("[notifications] channel save failed", error);
      setMsg({
        kind: "error",
        text: tr("settings.notificationsChannelError", "Could not save channel."),
      });
    }
  }

  const canCreate =
    name.trim().length > 0 &&
    targetUrl.trim().length > 0 &&
    selectedTriggers.length > 0 &&
    !createChannel.isPending;

  useEffect(() => {
    setShowPresetValidation(false);
  }, [selectedService]);

  function setPresetField(fieldKey: string, value: string) {
    setPresetValuesByService((prev) => ({
      ...prev,
      [selectedService]: {
        ...(prev[selectedService] ?? {}),
        [fieldKey]: value,
      },
    }));
  }

  function clearPresetFields() {
    setPresetValuesByService((prev) => ({
      ...prev,
      [selectedService]: {},
    }));
    setShowPresetValidation(false);
  }

  return (
    /* Her 63: these two fallbacks read as the `en` messages read; English is the source. */
    <SectionCard
      help={<SettingsHelp topic="notification-channels" />}
      icon={BellRing}
      title={tr("settings.notifications.title", "Notification channels")}
      description={tr(
        "settings.notifications.description",
        "Send alerts to Discord, Telegram, Slack and more through an Apprise URL.",
      )}
    >
      <div className="space-y-4">
        <div className="rounded-card border border-border bg-bg-elevated/40 p-3 space-y-3">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="text-xs font-medium text-text-secondary mb-1 block">
                {tr("settings.notifications.serviceType", "Notification service")}
              </label>
              <Select
                value={selectedService}
                onValueChange={(value) => {
                  setSelectedService(value);
                }}
              >
                <SelectTrigger
                  className="h-9 w-full bg-bg-surface text-sm"
                  aria-label={tr("settings.notifications.serviceType", "Notification service")}
                >
                  <SelectValue
                    placeholder={tr("settings.notifications.serviceType", "Notification service")}
                  />
                </SelectTrigger>
                <SelectContent>
                  {CHANNEL_SERVICES.map((service) => (
                    <SelectItem key={service.type} value={service.type}>
                      {serviceLabel.get(service.type) ?? service.fallbackLabel}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <p className="mt-1 text-[11.5px] text-text-muted">
                {tr(selectedServiceMeta.hintKey, selectedServiceMeta.fallbackHint)}
              </p>
            </div>
            <div>
              <label className="text-xs font-medium text-text-secondary mb-1 block">
                {tr("settings.notifications.channelName", "Channel name")}
              </label>
              <input
                type="text"
                value={name}
                onChange={(event) => setName(event.target.value)}
                placeholder={tr("settings.notifications.channelNamePlaceholder", "Ops alerts")}
                className="w-full rounded-input border border-border bg-bg-surface px-3 py-1.5 text-sm text-text-primary focus:border-border-strong focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="text-xs font-medium text-text-secondary mb-1 block">
              {tr("settings.notifications.preset", "Preset")}
            </label>
            <Select
              value={selectedPresetId ?? "__custom__"}
              onValueChange={(value) => {
                if (value === "__custom__") {
                  setSelectedPresetId(null);
                  return;
                }
                const preset = presetById.get(value);
                setSelectedPresetId(value);
                // The chips are what is saved, and the server reads a preset only without them (#2120).
                if (preset) {
                  setSelectedTriggers(preset.triggers.split(",").filter(Boolean));
                }
              }}
            >
              <SelectTrigger
                className="h-9 w-full bg-bg-surface text-sm"
                aria-label={tr("settings.notifications.preset", "Preset")}
              >
                <SelectValue
                  placeholder={tr("settings.notifications.presetCustom", "Custom triggers")}
                />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="__custom__">
                  {tr("settings.notifications.presetCustom", "Custom triggers")}
                </SelectItem>
                {(presetsQuery.data ?? []).map((preset) => (
                  <SelectItem key={preset.id} value={preset.id}>
                    {preset.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            {selectedPreset && (
              <p className="mt-1 text-[11.5px] text-text-muted">{selectedPreset.description}</p>
            )}
          </div>

          {/* Her 60 (house rule G): the blocks inside a card stand on --c-bg-elevated. Her own
              tint sat one unit off the card ground — a step you cannot see in light. */}
          <div className="rounded-input border border-border-soft bg-bg-elevated p-2.5">
            <p className="text-xs font-medium text-text-secondary">
              {tr("settings.notifications.exampleTitle", "Example for this service")}
            </p>
            <p className="mt-1 text-[11.5px] text-text-muted">
              {tr(
                "settings.notifications.exampleHint",
                "Replace placeholders with your own credentials before saving.",
              )}
            </p>
            <code className="mt-2 block rounded-input border border-border-soft bg-bg-elevated px-2 py-1 text-[11.5px] text-text-secondary break-all">
              {selectedServiceMeta.example}
            </code>
            <div className="mt-2 flex flex-wrap gap-2">
              {/* Her house rules B and C of 17 September: no wand on a settings button, and a
                text button takes the app's 9px radius rather than the input's 10px. */}
              <button
                type="button"
                onClick={() => setTargetUrl(selectedServiceMeta.example)}
                className="inline-flex items-center gap-1 rounded-pill border border-border px-2.5 py-1 text-xs font-medium text-text-secondary hover:bg-bg-elevated hover:text-text-primary"
              >
                {tr("settings.notifications.useExample", "Use example URL")}
              </button>
              <button
                type="button"
                onClick={() => {
                  const fallbackServiceName =
                    serviceLabel.get(selectedServiceMeta.type) ?? selectedServiceMeta.fallbackLabel;
                  setName(
                    tr("settings.notifications.suggestedName", "{service} alerts", {
                      service: fallbackServiceName,
                    }),
                  );
                }}
                className="inline-flex items-center gap-1 rounded-pill border border-border px-2.5 py-1 text-xs font-medium text-text-secondary hover:bg-bg-elevated hover:text-text-primary"
              >
                {/* Rules B and C again: words, no wand, and the 9px button radius. */}
                {tr("settings.notifications.useSuggestedName", "Use suggested name")}
              </button>
            </div>
          </div>

          {selectedServicePreset ? (
            /* Her 60 (house rule G): the same block ground as the example above. */
            <div className="rounded-input border border-border-soft bg-bg-elevated p-2.5">
              <p className="text-xs font-medium text-text-secondary">
                {tr("settings.notifications.quickSetupTitle", "Quick setup")}
              </p>
              <p className="mt-1 text-[11.5px] text-text-muted">
                {tr(
                  "settings.notifications.quickSetupHint",
                  "Fill these fields and generate a ready-to-use target URL.",
                )}
              </p>
              <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                {selectedServicePreset.fields.map((field) => (
                  <div key={`${selectedService}-${field.key}`}>
                    <label className="mb-1 block text-xs font-medium text-text-secondary">
                      {tr(field.labelKey, field.fallbackLabel)}
                    </label>
                    <input
                      type={field.type ?? "text"}
                      value={selectedPresetValues[field.key] ?? ""}
                      onChange={(event) => {
                        setPresetField(field.key, event.target.value);
                      }}
                      required={field.required !== false}
                      aria-invalid={
                        showPresetValidation &&
                        missingPresetFields.some((entry) => entry.key === field.key)
                      }
                      placeholder={field.placeholder}
                      className={`h-9 w-full rounded-input border bg-bg-surface px-3 text-sm text-text-primary focus:border-border-strong focus:outline-none ${
                        showPresetValidation &&
                        missingPresetFields.some((entry) => entry.key === field.key)
                          ? "border-expense/70"
                          : "border-border"
                      }`}
                    />
                  </div>
                ))}
              </div>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    if (!canGeneratePresetUrl) {
                      setShowPresetValidation(true);
                      return;
                    }
                    setTargetUrl(generatedPresetUrl);
                    setShowPresetValidation(false);
                  }}
                  className="inline-flex items-center gap-1 rounded-pill border border-border px-2.5 py-1 text-xs font-medium text-text-secondary hover:bg-bg-elevated hover:text-text-primary disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]"
                >
                  {/* Rules B and C again: words, no wand, and the 9px button radius. */}
                  {tr("settings.notifications.generateUrl", "Generate URL from fields")}
                </button>
                <button
                  type="button"
                  onClick={clearPresetFields}
                  className="inline-flex items-center gap-1 rounded-input border border-border px-2.5 py-1 text-xs font-medium text-text-secondary hover:bg-bg-elevated hover:text-text-primary"
                >
                  {tr("settings.notifications.clearFields", "Clear fields")}
                </button>
              </div>
              {showPresetValidation && missingPresetFields.length > 0 && (
                <p className="mt-2 text-[11.5px] text-danger">
                  {tr(
                    "settings.notifications.quickSetupMissing",
                    "Fill required fields: {fields}.",
                    {
                      fields: missingPresetFields
                        .map((field) => tr(field.labelKey, field.fallbackLabel))
                        .join(", "),
                    },
                  )}
                </p>
              )}
            </div>
          ) : (
            /* Her 60 (house rule G): the same block ground as the two above. */
            <div className="rounded-input border border-border-soft bg-bg-elevated px-2.5 py-2 text-[11.5px] text-text-muted">
              {tr(
                "settings.notifications.manualUrlHint",
                "For this service type, paste the full Apprise target URL manually.",
              )}
            </div>
          )}

          <div>
            <label className="text-xs font-medium text-text-secondary mb-1 block">
              {tr("settings.notifications.targetUrl", "Apprise target URL")}
            </label>
            <input
              type="text"
              value={targetUrl}
              onChange={(event) => setTargetUrl(event.target.value)}
              placeholder={selectedServiceMeta.example}
              className="w-full rounded-input border border-border bg-bg-surface px-3 py-1.5 text-sm text-text-primary focus:border-border-strong focus:outline-none"
            />
          </div>

          <div>
            <p className="text-xs font-medium text-text-secondary mb-1.5">
              {tr("settings.notifications.triggers", "Notification triggers")}
            </p>
            <div className="flex flex-wrap gap-1.5">
              {ALL_CHANNEL_TRIGGERS.map(({ key, labelKey, labelFallback }) => {
                const active = selectedTriggers.includes(key);
                return (
                  <button
                    key={key}
                    type="button"
                    onClick={() => {
                      setSelectedTriggers((prev) =>
                        prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key],
                      );
                    }}
                    className={`px-2.5 py-1 rounded-full text-xs border transition-colors ${
                      active
                        ? "border-brand/40 bg-brand-soft text-brand"
                        : "border-border bg-bg-surface text-text-muted hover:bg-bg-tint"
                    }`}
                  >
                    {tr(labelKey, labelFallback)}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => void handleCreate()}
              disabled={!canCreate}
              className={cn(
                "btn-primary text-sm disabled:opacity-[var(--disabled-opacity)]",
                createChannel.isPending && "is-waiting",
              )}
            >
              {/* Her 59 (house rule B): button rows in settings carry no icon — the plus came
                  off this pill. The wand, the bin and the tick elsewhere are hers and stay. */}
              {tr("settings.notifications.addChannel", "Add channel")}
            </button>
            <p className="text-[11.5px] text-text-muted">
              {tr("settings.notifications.securityHint", "Stored encrypted at rest.")}
            </p>
          </div>

          {/* Her 61: the loading line and the empty state fold into the create card. Two
              sentences do not get a card of their own, and on the page ground they would
              otherwise stand bare once this topic becomes loose blocks. */}
          {isLoading ? (
            <p className="text-sm text-text-muted">{tr("settings.loading", "Loading...")}</p>
          ) : channelList.length === 0 ? (
            <p className="text-sm text-text-muted">
              {tr("settings.notifications.empty", "No channels configured yet.")}
            </p>
          ) : null}
        </div>

        {!isLoading && channelList.length > 0 && (
          <div className="space-y-2">
            {
              /* The list itself renders only when there is something to list. */
              (data ?? []).map((channel) => {
                const channelService = serviceByType(channel.channel_type);
                const channelServiceLabel =
                  serviceLabel.get(channelService.type) ?? channelService.fallbackLabel;
                return (
                  <div
                    key={channel.id}
                    /* A post card, so it takes her post-card ground — panel 34. It read
                       `bg-bg-card`, which is the shadcn `--background-card`: near-white #FDFDFB in
                       light and `34 33% 8%` = #1B150E in dark, a Cognac Noir espresso on a
                       Middernacht card. Same shape as the tiles on Beleggingen and Bezittingen,
                       so the same ground. */
                    className="rounded-card border border-border bg-bg-postcard p-3 space-y-2"
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex min-w-0 items-center gap-2">
                          <p className="text-sm font-medium text-text-primary truncate">
                            {channel.name}
                          </p>
                          {/* ONE NEUTRAL GLYPH FOR ALL EIGHT — her panel 22: "Neutrale glyph met
                            de naam ernaast, geen merken. […] bij de meldingskanalen één
                            lucide-glyph voor alle diensten." Not a logo each, which is what makes
                            it one rule instead of eight licences; `Webhook` is what every one of
                            them is, whatever it is called. Crypto's answer to the same ruling is
                            its mono badge, which that component already draws. */}
                          <span className="inline-flex shrink-0 items-center gap-1 rounded-full border border-border-soft bg-bg-elevated px-1.5 py-0 text-[10.5px] text-text-secondary">
                            <Webhook size={11} strokeWidth={1.6} aria-hidden />
                            {channelServiceLabel}
                          </span>
                        </div>
                        <p className="text-xs text-text-muted truncate">{channel.target_masked}</p>
                      </div>
                      <div className="flex items-center gap-2">
                        <label className="inline-flex items-center gap-1.5 text-xs text-text-muted">
                          <input
                            type="checkbox"
                            checked={channel.is_active}
                            onChange={(event) => {
                              updateChannel.mutate({
                                id: channel.id,
                                payload: { is_active: event.target.checked },
                              });
                            }}
                            className="h-4 w-4 rounded-input border-border accent-brand"
                          />
                          {tr("settings.notifications.active", "Active")}
                        </label>
                        {/* R14, and this one CANNOT take an undo. The rule asks for a rollback
                          wherever one is possible, but a channel's target URL is a webhook
                          secret and the read model only ever returns it masked — re-creating
                          from what the client can see would restore a channel that silently
                          delivers nowhere. So it keeps a dialog, which is what the rule
                          reserves for a delete that cannot be taken back. */}
                        <button
                          onClick={async () => {
                            const ok = await confirm({
                              title: tr("settings.notifications.remove", "Remove channel"),
                              message: tr(
                                "settings.notifications.removeConfirm",
                                "“{name}” will be removed. Its address is stored encrypted and never shown in full, so this cannot be undone.",
                                { name: channel.name },
                              ),
                              confirmLabel: tr("common.delete", "Delete"),
                              tone: "danger",
                            });
                            if (ok) deleteChannel.mutate(channel.id);
                          }}
                          className="inline-flex h-7 w-7 items-center justify-center rounded-round hover:bg-bg-elevated text-text-muted hover:text-danger"
                          aria-label={tr("settings.notifications.remove", "Remove channel")}
                          title={tr("settings.notifications.remove", "Remove channel")}
                        >
                          {/* Her house rule C: an icon button is round and 1:1 — round is the
                            shape of the button itself, not of a pill. */}
                          <Trash2 size={14} />
                        </button>
                      </div>
                    </div>

                    <div className="flex flex-wrap gap-1.5">
                      {ALL_CHANNEL_TRIGGERS.map(({ key, labelKey, labelFallback }) => {
                        const channelTriggers = (channel.triggers || "")
                          .split(",")
                          .map((s) => s.trim())
                          .filter(Boolean);
                        const active = channelTriggers.includes(key);
                        return (
                          <button
                            key={key}
                            type="button"
                            onClick={() => {
                              const next = active
                                ? channelTriggers.filter((k) => k !== key)
                                : [...channelTriggers, key];
                              if (next.length === 0) return;
                              updateChannel.mutate({
                                id: channel.id,
                                payload: { triggers: next.join(",") },
                              });
                            }}
                            className={`px-2 py-0.5 rounded-full text-[11.5px] border transition-colors ${
                              active
                                ? "border-brand/40 bg-brand-soft text-brand"
                                : "border-border bg-bg-elevated text-text-muted hover:bg-bg-tint"
                            }`}
                          >
                            {tr(labelKey, labelFallback)}
                          </button>
                        );
                      })}
                    </div>

                    {(presetsQuery.data ?? []).length > 0 && (
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-[11.5px] text-text-muted">
                          {tr("settings.notifications.applyPreset", "Apply preset:")}
                        </span>
                        {(presetsQuery.data ?? []).map((preset) => (
                          <button
                            key={`${channel.id}-${preset.id}`}
                            onClick={() => {
                              setMsg(null);
                              applyChannelPreset
                                .mutateAsync({ id: channel.id, presetId: preset.id })
                                .then(() => {
                                  setMsg({
                                    kind: "ok",
                                    text: tr(
                                      "settings.notifications.presetApplied",
                                      "Preset '{name}' applied.",
                                      { name: preset.name },
                                    ),
                                  });
                                })
                                .catch((error: unknown) => {
                                  console.error("[notifications] preset apply failed", error);
                                  setMsg({
                                    kind: "error",
                                    text: tr(
                                      "settings.notifications.presetApplyError",
                                      "Could not apply preset.",
                                    ),
                                  });
                                });
                            }}
                            disabled={applyChannelPreset.isPending}
                            className="px-2 py-0.5 rounded-input text-[11.5px] border border-border bg-bg-elevated text-text-muted transition-colors hover:bg-bg-tint hover:text-text-primary disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]"
                          >
                            {preset.name}
                          </button>
                        ))}
                      </div>
                    )}

                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => {
                          setMsg(null);
                          testChannel
                            .mutateAsync(channel.id)
                            .then(() => {
                              setMsg({
                                kind: "ok",
                                text: tr(
                                  "settings.notifications.testSuccess",
                                  "Test notification sent.",
                                ),
                              });
                            })
                            .catch((error: unknown) => {
                              console.error("[notifications] channel test failed", error);
                              setMsg({
                                kind: "error",
                                text: tr(
                                  "settings.notifications.testError",
                                  "Test notification failed.",
                                ),
                              });
                            });
                        }}
                        disabled={testChannel.isPending}
                        className={cn(
                          "btn-ghost text-xs disabled:opacity-[var(--disabled-opacity)]",
                          testChannel.isPending && "is-waiting",
                        )}
                      >
                        {/* Rule B: no flask — the button says what it does. */}
                        {tr("settings.notifications.test", "Send test")}
                      </button>

                      {channel.last_error && (
                        <p className="text-[11.5px] text-danger truncate">{channel.last_error}</p>
                      )}
                    </div>
                  </div>
                );
              })
            }
          </div>
        )}

        {msg && <Toast kind={msg.kind}>{msg.text}</Toast>}
      </div>
    </SectionCard>
  );
}
