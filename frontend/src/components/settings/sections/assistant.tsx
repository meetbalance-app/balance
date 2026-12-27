"use client";

import { useState } from "react";
import { cn } from "@/lib/utils";
import { Sparkles, Trash2, Pencil, Check, X } from "lucide-react";

import {
  useAddMemory,
  useAssistantMemory,
  useAssistantModels,
  useAssistantTest,
  useDeleteMemory,
  useSystemConfig,
  useUpdateMemory,
  useUpdateSystemConfig,
} from "@/hooks/use-api";
import { ApiError } from "@/lib/api";
import type { AssistantTestResult, SystemConfigUpdate } from "@/lib/types";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { SectionCard, SettingsIntroBand, Toast } from "../section-card";
import { useSettingsTopicState } from "../settings-chrome";
import { useT } from "@/lib/i18n/context";
import { Toggle } from "@/components/ui/toggle";
import { SettingsHelp } from "../settings-help";
import { useFixedSetting } from "../fixed-setting";

/** The line under a control the operator set in the environment (#2331). */
function FixedNote({ text }: { text: string | undefined }) {
  return text ? <p className="mt-0.5 text-[11.5px] text-text-muted">{text}</p> : null;
}

const PROVIDERS = ["anthropic", "openai", "ollama"] as const;

/* THE BARE BRAND, for the topic's state pill. Not an i18n key: these are proper nouns, identical
   in all 22 locales, and three keys would be handed to the machine translator for nothing. The
   existing `provider_*` keys cannot be reused — they carry the select's disambiguator
   ("Anthropic (Claude)"), which in an uppercase pill reads as a second sentence. */
const PROVIDER_BADGE: Record<string, string> = {
  anthropic: "Anthropic",
  openai: "OpenAI",
  ollama: "Ollama",
};

// Ollama is on-box (local): no API key, talks to a local server URL instead.
const DEFAULT_OLLAMA_URL = "http://localhost:11434";

const PROVIDER_KEY_URL: Record<string, string> = {
  anthropic: "https://console.anthropic.com/settings/keys",
  openai: "https://platform.openai.com/api-keys",
};

const MODELS: Record<string, { id: string; tierKey: string }[]> = {
  anthropic: [
    { id: "claude-haiku-4-5-20251001", tierKey: "tier_fast" },
    { id: "claude-sonnet-4-6", tierKey: "tier_balanced" },
    { id: "claude-opus-4-8", tierKey: "tier_powerful" },
  ],
  openai: [
    { id: "gpt-4o-mini", tierKey: "tier_fast" },
    { id: "gpt-4o", tierKey: "tier_balanced" },
  ],
  // Ollama has no curated list — models are discovered live from the local server.
  ollama: [],
};

function MemoryManager() {
  const t = useT();
  const { data: memories } = useAssistantMemory();
  const add = useAddMemory();
  const update = useUpdateMemory();
  const del = useDeleteMemory();
  const [draft, setDraft] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editText, setEditText] = useState("");

  const submit = () => {
    const content = draft.trim();
    if (!content) return;
    add.mutate(content, { onSuccess: () => setDraft("") });
  };

  const cancelEdit = () => {
    setEditingId(null);
    setEditText("");
  };
  const saveEdit = (id: string) => {
    const content = editText.trim();
    if (!content) return;
    update.mutate({ id, content }, { onSuccess: cancelEdit });
  };

  return (
    <section className="card">
      <label className="text-xs font-medium text-text-secondary block">
        {t("settings.assistant.memoryTitle")}
      </label>
      <p className="text-[11.5px] text-text-muted mt-0.5 mb-2">
        {t("settings.assistant.memoryHint")}
      </p>
      <div className="space-y-3">
        {(memories ?? []).map((m) =>
          editingId === m.id ? (
            <div
              key={m.id}
              className="flex items-start gap-2 rounded-input border border-brand/40 bg-bg-elevated/40 px-2.5 py-1.5"
            >
              <textarea
                value={editText}
                onChange={(e) => setEditText(e.target.value)}
                maxLength={500}
                rows={2}
                autoFocus
                className="min-w-0 flex-1 resize-none bg-transparent text-sm text-text-primary"
              />
              <button
                type="button"
                aria-label={t("common.save")}
                onClick={() => saveEdit(m.id)}
                disabled={!editText.trim() || update.isPending}
                className={cn(
                  "rounded-input p-1 text-text-muted transition-colors hover:text-income disabled:opacity-[var(--disabled-opacity)]",
                  update.isPending && "is-waiting",
                )}
              >
                {<Check size={13} />}
              </button>
              <button
                type="button"
                aria-label={t("common.cancel")}
                onClick={cancelEdit}
                className="rounded-input p-1 text-text-muted transition-colors hover:text-text-primary"
              >
                <X size={13} />
              </button>
            </div>
          ) : (
            <div
              key={m.id}
              className="group flex items-start gap-2 rounded-input border border-border bg-bg-elevated/40 px-2.5 py-1.5"
            >
              <span className="min-w-0 flex-1 whitespace-pre-wrap break-words text-sm text-text-primary">
                {m.content}
              </span>
              <button
                type="button"
                aria-label={t("common.edit")}
                onClick={() => {
                  setEditingId(m.id);
                  setEditText(m.content);
                }}
                className="rounded-input p-1 text-text-muted transition-colors hover:text-text-primary"
              >
                <Pencil size={13} />
              </button>
              <button
                type="button"
                aria-label={t("common.delete")}
                onClick={() => del.mutate(m.id)}
                className="rounded-input p-1 text-text-muted transition-colors hover:text-expense"
              >
                <Trash2 size={13} />
              </button>
            </div>
          ),
        )}
        {(memories ?? []).length === 0 && (
          <p className="text-[11.5px] text-text-muted">{t("settings.assistant.memoryEmpty")}</p>
        )}
      </div>
      <div className="mt-2 flex gap-2">
        <input
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              submit();
            }
          }}
          placeholder={t("settings.assistant.memoryPlaceholder")}
          maxLength={500}
          className="flex-1 text-sm bg-bg-elevated border border-border rounded-input px-3 py-2 focus:border-brand"
        />
        <button
          onClick={submit}
          disabled={!draft.trim() || add.isPending}
          className={cn(
            "btn-ghost text-sm disabled:opacity-[var(--disabled-opacity)]",
            add.isPending && "is-waiting",
          )}
        >
          {/* Her house rule B of 17 September: a settings button row carries words. */}
          {t("settings.assistant.memoryAdd")}
        </button>
      </div>
    </section>
  );
}

export function AssistantSection() {
  const t = useT();
  const { data: config } = useSystemConfig();
  const update = useUpdateSystemConfig();
  const fixedBy = useFixedSetting();
  const [draft, setDraft] = useState<{
    assistant_provider?: string;
    assistant_api_key?: string;
    assistant_ollama_url?: string;
    assistant_model?: string;
    assistant_share_transactions?: boolean;
    assistant_insights?: boolean;
  }>({});
  // `{kind, text}`, not a bare string: this card drew the FAILURE text inside a green
  // success toast, so "something went wrong" arrived in the colour that means it did not.
  // `enable-banking.tsx` has carried the two-field shape since it was written.
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [customMode, setCustomMode] = useState(false);
  const test = useAssistantTest();
  const [testResult, setTestResult] = useState<AssistantTestResult | null>(null);
  const modelsM = useAssistantModels();
  const [discovered, setDiscovered] = useState<string[]>([]);
  const [modelsMsg, setModelsMsg] = useState<string | null>(null);

  /* WHO ANSWERS, AND WITH WHAT — her panels 28c and 30. It reads the draft first, exactly as the
     fields below do, so the state follows what is on screen rather than what was last saved.
     The model select stores a TIER for the curated entries, so a raw value would put the word
     "balanced" where her drawing has a model name; the three tier keys already exist for that.
     Nothing chosen hands up nothing. ABOVE THE EARLY RETURN, because every hook must be. */
  // Balance Cloud offers Anthropic and OpenAI only: an Ollama address is the hosting side's
  // network, so the option and its field are not drawn there and the server refuses them (#2328).
  const cloud = config?.deployment === "cloud";
  const offeredProviders = cloud ? PROVIDERS.filter((p) => p !== "ollama") : PROVIDERS;
  const statedProvider = offeredProviders.find(
    (candidate) => candidate === (draft.assistant_provider ?? config?.assistant_provider),
  );
  const statedModel = draft.assistant_model ?? config?.assistant_model ?? "";
  useSettingsTopicState(
    statedProvider
      ? {
          badge: PROVIDER_BADGE[statedProvider] ?? statedProvider,
          line:
            statedModel === "fast"
              ? t("settings.assistant.tier_fast")
              : statedModel === "balanced"
                ? t("settings.assistant.tier_balanced")
                : statedModel === "powerful"
                  ? t("settings.assistant.tier_powerful")
                  : statedModel || t("settings.assistant.modelDefault"),
        }
      : null,
  );

  async function runTest() {
    setTestResult(null);
    try {
      setTestResult(await test.mutateAsync());
    } catch (e) {
      // The reader gets the translated sentence; the diagnostic stays for whoever has to
      // fix it (#654).
      console.error("[assistant] connection test failed", e);
      setTestResult({ ok: false, message: t("settings.assistant.testFailed") });
    }
  }

  if (!config) return null;

  const provider = draft.assistant_provider ?? config.assistant_provider ?? "";
  const model = draft.assistant_model ?? config.assistant_model ?? "";
  const providerValue = provider || "none";
  const isOllama = provider === "ollama" && !cloud;
  const ollamaUrl = draft.assistant_ollama_url ?? config.assistant_ollama_url ?? DEFAULT_OLLAMA_URL;
  const keySet =
    provider === "anthropic"
      ? config.assistant_api_key_anthropic_set
      : provider === "openai"
        ? config.assistant_api_key_openai_set
        : false;
  /* WHETHER A KEY IS STORED AT ALL, which is a different question from whether THIS provider has
     one. `keySet` above is scoped to the chosen provider and is therefore `false` the moment none
     is chosen — so her "Testen verschijnt zodra er een provider is óf er een sleutel staat" could
     never reach its second half: a box with a stored key and the provider set back to none showed
     no Test button. */
  const anyKeySet = Boolean(
    config.assistant_api_key_anthropic_set || config.assistant_api_key_openai_set,
  );
  const curated = MODELS[provider] ?? [];
  const tierOf = (id: string) => curated.find((m) => m.id === id)?.tierKey;
  // Stable model tiers (S7): picking a tier stores its keyword (fast/balanced/powerful); the
  // backend resolves it to the provider's current model, so it tracks new releases automatically.
  const tierKeys = curated.map((m) => m.tierKey.replace("tier_", ""));
  // Live-discovered models win; fall back to the curated list when none fetched yet.
  const optionIds = discovered.length > 0 ? discovered : curated.map((m) => m.id);
  const knownIds = new Set([...optionIds, ...tierKeys]);
  const isCustom = customMode || (model !== "" && !knownIds.has(model));
  // Both routes run `_ollama_base` before the destination check: a `?`/`#` in the URL decides.
  const refusedAddress = (judged: string | undefined) =>
    judged && /[?#]/.test(judged)
      ? t("settings.assistant.addressHasQuery")
      : t("settings.assistant.addressRefused");

  async function loadModels() {
    setModelsMsg(null);
    // For Ollama the second arg carries the server URL (no API key); for cloud it's the key.
    const probe = isOllama ? ollamaUrl || undefined : draft.assistant_api_key || undefined;
    try {
      const res = await modelsM.mutateAsync({ provider, apiKey: probe });
      if (res.error) {
        setDiscovered([]);
        // Surface a friendly hint rather than the raw provider error (e.g. "HTTP 401: invalid
        // x-api-key"), which just means the key/URL isn't valid yet.
        setModelsMsg(
          t(
            cloud
              ? "settings.assistant.modelsLoadFailedCloud"
              : "settings.assistant.modelsLoadFailed",
          ),
        );
      } else {
        setDiscovered(res.models);
        if (res.models.length === 0) setModelsMsg(t("settings.assistant.modelsEmpty"));
      }
    } catch (err) {
      // A refused address (422, #1779) gets its own sentence; the server's rule, in English, stays
      // in the console for whoever has to fix it.
      console.error("assistant: loading the model list failed", err);
      setModelsMsg(
        err instanceof ApiError && err.status === 422
          ? refusedAddress(isOllama ? probe || config?.assistant_ollama_url : undefined)
          : t("common.actionFailed"),
      );
    }
  }
  /* THE ABSENT CASE IS THE RESTRICTIVE ONE. This ended `?? true`, so a status that arrived without
     the field would have drawn this toggle ON while the server had it OFF — and a reader who then
     saved anything on this page would have switched transaction sharing on without choosing to.
     `ASSISTANT_SHARE_TRANSACTIONS` defaults to False in config.py; the fallback now agrees with it.
     Unreachable today (the response model declares the field non-optional) but `AssistantStatus`
     types it optional, so the frontend believes it can be missing. On a privacy flag the direction
     of an unreachable branch still matters. */
  const shareTx =
    draft.assistant_share_transactions ?? config.assistant_share_transactions ?? false;
  // Off unless it was saved on: the same restrictive fallback as the switch above it.
  const insightsAi = draft.assistant_insights ?? config.assistant_insights ?? false;
  const dirty =
    (draft.assistant_provider !== undefined &&
      draft.assistant_provider !== config.assistant_provider) ||
    (draft.assistant_model !== undefined && draft.assistant_model !== config.assistant_model) ||
    (draft.assistant_ollama_url !== undefined &&
      draft.assistant_ollama_url !== config.assistant_ollama_url) ||
    (draft.assistant_api_key !== undefined && draft.assistant_api_key !== "") ||
    (draft.assistant_share_transactions !== undefined &&
      draft.assistant_share_transactions !== config.assistant_share_transactions) ||
    (draft.assistant_insights !== undefined &&
      draft.assistant_insights !== config.assistant_insights);

  async function save() {
    setMsg(null);
    const payload: SystemConfigUpdate = {};
    try {
      if (draft.assistant_provider !== undefined)
        payload.assistant_provider = draft.assistant_provider;
      if (draft.assistant_model !== undefined) payload.assistant_model = draft.assistant_model;
      if (draft.assistant_ollama_url !== undefined)
        payload.assistant_ollama_url = draft.assistant_ollama_url;
      if (draft.assistant_share_transactions !== undefined)
        payload.assistant_share_transactions = draft.assistant_share_transactions;
      if (draft.assistant_insights !== undefined)
        payload.assistant_insights = draft.assistant_insights;
      // Route the typed key to the currently-selected provider's slot.
      if (draft.assistant_api_key) {
        if (provider === "anthropic") payload.assistant_api_key_anthropic = draft.assistant_api_key;
        else if (provider === "openai") payload.assistant_api_key_openai = draft.assistant_api_key;
      }
      await update.mutateAsync(payload);
      setDraft({});
      setMsg({ kind: "ok", text: t("settings.assistant.saved") });
    } catch (err) {
      // A refused Ollama address (422, #1779) gets its own sentence; the server's rule stays in the
      // console.
      console.error("assistant: saving the settings failed", err);
      setMsg({
        kind: "error",
        text:
          err instanceof ApiError && err.status === 422
            ? refusedAddress(payload.assistant_ollama_url)
            : t("common.actionFailed"),
      });
    }
  }

  return (
    <SectionCard
      help={<SettingsHelp topic="assistant" />}
      bare
      icon={Sparkles}
      title={t("settings.assistant.title")}
      description={t("settings.assistant.explainer")}
    >
      {/* HER PANEL 18: the provider and its key are one card, what the assistant REMEMBERS is
        another, and the two buttons stand loose under both. One card held all three, so a list of
        remembered facts read as one more field in a form. */}
      <div className="space-y-4">
        <section className="card overflow-hidden p-0">
          <SettingsIntroBand />
          <div className="p-[var(--cp)] space-y-4">
            <div>
              <label className="text-xs font-medium text-text-secondary mb-1 block">
                {t("settings.assistant.providerLabel")}
              </label>
              <Select
                value={providerValue}
                disabled={!!fixedBy("assistant_provider")}
                onValueChange={(v) =>
                  // Clear the typed key when switching providers — keys are per-provider.
                  setDraft((d) => ({
                    ...d,
                    assistant_provider: v === "none" ? "" : v,
                    assistant_api_key: "",
                  }))
                }
              >
                <SelectTrigger className="w-full bg-bg-elevated border-border">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">{t("settings.assistant.providerNone")}</SelectItem>
                  {offeredProviders.map((p) => (
                    <SelectItem key={p} value={p}>
                      {t(`settings.assistant.provider_${p}`)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <FixedNote text={fixedBy("assistant_provider")} />
              {/* HER TWO LINES, and the first is the one that matters most on this screen. It says
            where the computing happens, which is the question a reader actually has when they see
            a cloud provider in a personal-finance app: the figures never leave this server, the
            provider only puts the answer into words. */}
              <p className="mt-1.5 max-w-[680px] text-[11.5px] leading-[1.45] text-text-muted [text-wrap:pretty]">
                {t("settings.assistant.providerPrivacyHint")}
              </p>
              <p className="mt-1.5 max-w-[680px] text-[11.5px] leading-[1.45] text-text-muted [text-wrap:pretty]">
                {t(
                  cloud
                    ? "settings.assistant.providerHintCloud"
                    : "settings.assistant.providerHint",
                )}
              </p>
            </div>
            {provider && (
              <details className="rounded-input border border-border bg-bg-elevated/50 p-3">
                <summary className="cursor-pointer select-none text-xs font-medium text-text-secondary">
                  {t("settings.assistant.modelLabel")}
                </summary>
                <div className="mt-3">
                  <div className="mb-1 flex items-center justify-end gap-2">
                    <button
                      type="button"
                      onClick={loadModels}
                      disabled={modelsM.isPending}
                      className={cn(
                        "inline-flex items-center gap-1 text-[11.5px] text-accent hover:underline disabled:opacity-[var(--disabled-opacity)]",
                        modelsM.isPending && "is-waiting",
                      )}
                    >
                      {/* Rule B: words, not a glyph. */}
                      {t("settings.assistant.loadModels")}
                    </button>
                  </div>
                  <Select
                    value={isCustom ? "custom" : model === "" ? "default" : model}
                    disabled={!!fixedBy("assistant_model")}
                    onValueChange={(v) => {
                      if (v === "custom") {
                        setCustomMode(true);
                      } else {
                        setCustomMode(false);
                        setDraft((d) => ({ ...d, assistant_model: v === "default" ? "" : v }));
                      }
                    }}
                  >
                    <SelectTrigger className="w-full bg-bg-elevated border-border">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {tierKeys.map((tk) => (
                        <SelectItem key={`tier-${tk}`} value={tk}>
                          {t(`settings.assistant.tier_${tk}`)}
                        </SelectItem>
                      ))}
                      <SelectItem value="default">
                        {t("settings.assistant.modelDefault")}
                      </SelectItem>
                      {/* Show only the friendly name. Models that map to a tier are already covered by the
                    presets above, so hide them (unless one is the current pick) to avoid duplicates;
                    only genuinely extra models are listed, by id. */}
                      {optionIds
                        .filter((id) => id === model || !tierOf(id))
                        .map((id) => {
                          const tier = tierOf(id);
                          return (
                            <SelectItem key={id} value={id}>
                              {tier ? t(`settings.assistant.${tier}`) : id}
                            </SelectItem>
                          );
                        })}
                      <SelectItem value="custom">{t("settings.assistant.modelCustom")}</SelectItem>
                    </SelectContent>
                  </Select>
                  <FixedNote text={fixedBy("assistant_model")} />
                  {modelsMsg && <p className="text-[11.5px] text-warn mt-1">{modelsMsg}</p>}
                  {isCustom && (
                    <input
                      type="text"
                      value={model}
                      onChange={(e) => setDraft((d) => ({ ...d, assistant_model: e.target.value }))}
                      disabled={!!fixedBy("assistant_model")}
                      placeholder={t("settings.assistant.modelPlaceholder")}
                      className="w-full text-sm bg-bg-elevated border border-border rounded-input px-3 py-2 mt-2 focus:border-brand"
                    />
                  )}
                </div>
              </details>
            )}

            {isOllama ? (
              // On-box Ollama: no API key — just the local server address.
              <div>
                <label className="text-xs font-medium text-text-secondary mb-1 block">
                  {t("settings.assistant.ollamaUrlLabel")}
                </label>
                <input
                  type="text"
                  autoComplete="off"
                  value={ollamaUrl}
                  onChange={(e) =>
                    setDraft((d) => ({ ...d, assistant_ollama_url: e.target.value }))
                  }
                  placeholder={DEFAULT_OLLAMA_URL}
                  disabled={!!fixedBy("assistant_ollama_url")}
                  className="w-full text-sm bg-bg-elevated border border-border rounded-input px-3 py-2 focus:border-brand"
                />
                <p className="text-[11.5px] text-text-muted mt-1">
                  {t("settings.assistant.ollamaUrlHint")}
                </p>
                <FixedNote text={fixedBy("assistant_ollama_url")} />
              </div>
            ) : (
              provider && (
                <div>
                  <label className="text-xs font-medium text-text-secondary mb-1 block">
                    {t("settings.assistant.apiKeyLabelFor", {
                      provider: t(`settings.assistant.provider_${provider}`),
                    })}
                  </label>
                  <input
                    type="password"
                    autoComplete="off"
                    value={draft.assistant_api_key ?? ""}
                    onChange={(e) => setDraft((d) => ({ ...d, assistant_api_key: e.target.value }))}
                    placeholder={
                      keySet
                        ? t("settings.assistant.apiKeySet")
                        : t("settings.assistant.apiKeyPlaceholder")
                    }
                    className="w-full text-sm bg-bg-elevated border border-border rounded-input px-3 py-2 focus:border-brand"
                  />
                </div>
              )
            )}

            {provider && (
              <div className="mt-4 flex items-start justify-between gap-4 rounded-input border border-border bg-bg-elevated/50 p-3">
                <div className="min-w-0">
                  <p className="text-xs font-medium text-text-secondary">
                    {t("settings.assistant.shareTxLabel")}
                  </p>
                  <p className="text-[11.5px] text-text-muted mt-0.5">
                    {t("settings.assistant.shareTxHintAsked")}
                  </p>
                  <FixedNote text={fixedBy("assistant_share_transactions")} />
                </div>
                <Toggle
                  className="mt-0.5"
                  checked={shareTx}
                  onChange={() =>
                    setDraft((d) => ({ ...d, assistant_share_transactions: !shareTx }))
                  }
                  label={t("settings.assistant.shareTxLabel")}
                  disabled={!!fixedBy("assistant_share_transactions")}
                />
              </div>
            )}

            {/* INSIGHTS WITH AI, her settings drawing (brief §12): under the transactions switch,
              on its condition and in its form. Switched on, it says what an explanation is built
              from, and that follows the switch above, which decides whether the shops and payments
              behind a finding go too. The figures on Insights come from Balance either way. */}
            {provider && (
              <div className="mt-4 rounded-input border border-border bg-bg-elevated/50 p-3">
                <div className="flex items-start justify-between gap-4">
                  <div className="min-w-0">
                    <p className="text-xs font-medium text-text-secondary">
                      {t("settings.assistant.insightsAiLabel")}
                    </p>
                    <p className="text-[11.5px] text-text-muted mt-0.5">
                      {t("settings.assistant.insightsAiHint")}
                    </p>
                    <FixedNote text={fixedBy("assistant_insights")} />
                  </div>
                  <Toggle
                    className="mt-0.5"
                    checked={insightsAi}
                    onChange={() => setDraft((d) => ({ ...d, assistant_insights: !insightsAi }))}
                    label={t("settings.assistant.insightsAiLabel")}
                    disabled={!!fixedBy("assistant_insights")}
                  />
                </div>
                {insightsAi && (
                  <div
                    data-insights-ai-scope
                    className="mt-3 space-y-2 border-t border-border-soft pt-3"
                  >
                    <p className="label-micro">{t("settings.assistant.insightsAiScopeTitle")}</p>
                    <p className="text-sm leading-[1.55] text-text-primary [text-wrap:pretty]">
                      {shareTx
                        ? t("settings.assistant.insightsAiScopeShared")
                        : t("settings.assistant.insightsAiScopeCategories")}
                    </p>
                    <p className="text-[11.5px] leading-[1.45] text-text-muted [text-wrap:pretty]">
                      {t("settings.assistant.insightsAiScopeNote")}
                    </p>
                  </div>
                )}
              </div>
            )}

            {provider && PROVIDER_KEY_URL[provider] && (
              <>
                {/* HER 89: the block says what is inside it before you open it. The caption was
                written for this branch and rendered nowhere. */}
                {/* HER STATE 23a: "hier staan ze open, want zonder sleutel is dit het enige dat
                  je nog moet doen." A provider chosen and no key stored is the one moment these
                  three steps ARE the screen, and folding them put the only remaining action
                  behind a click. With a key on file they fold again — the reader is past them. */}
                <details
                  open={!keySet}
                  className="mt-4 rounded-input border border-border bg-bg-elevated/50 p-3 text-[11.5px] text-text-muted"
                >
                  <summary className="cursor-pointer select-none font-medium text-text-secondary">
                    {t("settings.assistant.helpTitle")}
                    <span className="ml-2 font-normal text-text-muted">
                      {t("settings.assistant.helpSummary")}
                    </span>
                  </summary>
                  <ol className="mt-2 list-decimal list-inside space-y-0.5">
                    <li>
                      {t(`settings.assistant.help_${provider}`)}{" "}
                      <a
                        href={PROVIDER_KEY_URL[provider]}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-accent hover:underline"
                      >
                        {t("settings.assistant.getKey")}
                      </a>
                    </li>
                    <li>{t("settings.assistant.helpPasteStep")}</li>
                    <li>{t("settings.assistant.helpModelStep")}</li>
                  </ol>
                </details>
                {/* HER 90 OF 17 SEPTEMBER: the privacy paragraph stands open under the block. One
                you have to unfold is one nobody reads. */}
                <p className="mt-2 max-w-[680px] text-[11.5px] leading-[1.45] text-text-muted [text-wrap:pretty]">
                  {t("settings.assistant.privacyNoteAsked")}
                </p>
              </>
            )}

            {isOllama && (
              <details className="mt-4 rounded-input border border-border bg-bg-elevated/50 p-3 text-[11.5px] text-text-muted">
                {/* HER 89 OF 17 SEPTEMBER: this branch gets a caption of its own. Hers read "what
                the provider receives", and on the branch where nothing leaves the machine that
                is the one thing it does not say. */}
                <summary className="cursor-pointer select-none font-medium text-text-secondary">
                  {t("settings.assistant.helpTitle")}
                  <span className="ml-2 font-normal text-text-muted">
                    {t("settings.assistant.ollamaHelpSummary")}
                  </span>
                </summary>
                <ol className="mt-2 list-decimal list-inside space-y-0.5">
                  <li>
                    {t("settings.assistant.help_ollama")}{" "}
                    <a
                      href="https://ollama.com/download"
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-accent hover:underline"
                    >
                      {t("settings.assistant.ollamaDownload")}
                    </a>
                  </li>
                  <li>{t("settings.assistant.ollamaPullStep")}</li>
                  <li>{t("settings.assistant.ollamaModelStep")}</li>
                </ol>
                <p className="mt-2">{t("settings.assistant.ollamaPrivacyNote")}</p>
              </details>
            )}
          </div>
        </section>

        <MemoryManager />

        {msg && <Toast kind={msg.kind}>{msg.text}</Toast>}
        {testResult && (
          <p className={cn("text-xs", testResult.ok ? "text-income" : "text-expense")}>
            {testResult.message}
          </p>
        )}
        {/* LOOSE UNDER BOTH CARDS, hers. Behind a hairline inside the first card, Save looked
          like it committed that card alone — and it commits the provider, the key and the
          toggle together. */}
        <div className="flex justify-end gap-2">
          {(provider || anyKeySet) && (
            <button
              onClick={runTest}
              disabled={test.isPending}
              className={cn(
                "btn-ghost text-sm disabled:opacity-[var(--disabled-opacity)]",
                test.isPending && "is-waiting",
              )}
            >
              {/* Rule B: words, not a glyph. */}
              {t("settings.assistant.test")}
            </button>
          )}
          <button
            onClick={save}
            disabled={!dirty || update.isPending}
            className={cn(
              "btn-primary text-sm disabled:opacity-[var(--disabled-opacity)]",
              update.isPending && "is-waiting",
            )}
          >
            {/* Rule B: no diskette on a settings button. */}
            {t("settings.save")}
          </button>
        </div>
      </div>
    </SectionCard>
  );
}
