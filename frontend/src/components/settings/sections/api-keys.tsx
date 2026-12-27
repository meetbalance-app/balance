"use client";

import { useState } from "react";
import { Key, X } from "lucide-react";
import { useApiKeys, useCreateApiKey, useDeleteApiKey } from "@/hooks/use-api";
import { SectionCard, SettingsIntroBand } from "../section-card";
import { useSettingsTopicState } from "../settings-chrome";
import { useT } from "@/lib/i18n/context";
import { copyText } from "@/lib/clipboard";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { ApiKeyStepUpPanel } from "@/components/auth/api-key-step-up-panel";
import { cn, formatDateTime, utcStamp } from "@/lib/utils";
import type { ApiKeyCreated, ApiKeyScope } from "@/lib/types";
import { SettingsHelp } from "../settings-help";
import { RevealOnMount } from "../reveal-on-mount";

const ALL_SCOPES: ApiKeyScope[] = ["read", "write", "sync", "admin"];

/* HER DIM FOR A KEY THAT NO LONGER WORKS — `--disabled-opacity` is 0.45 in both themes, the same
   value a switched-off rule wears in the rules list. It is spent on what the key IS, never on the
   state pill or the delete cross: the pill is what explains the dim, and removing a dead key is
   the one thing still worth doing to it. */
const MUTED = "opacity-[var(--disabled-opacity)]";

/* The one-time key, held across mounts and nowhere else — see the comment at its `useState`. */
let _heldKey: ApiKeyCreated | null = null;

export function ApiKeysSection() {
  const t = useT();
  const { data: keys, isLoading } = useApiKeys();
  const create = useCreateApiKey();
  const remove = useDeleteApiKey();
  const confirm = useConfirm();

  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<ApiKeyScope[]>(["read"]);
  /* THE ONE-TIME BLOCK OUTLIVES THE COMPONENT, her panel 17: *"Het verdwijnt pas als je op 'Ik heb
     het opgeslagen' drukt — nooit automatisch, en niet bij het verlaten van de pagina."* It was
     plain component state, so walking to another settings topic and back threw away the one copy
     of a key the server will never send again — no warning, no way back.

     IN MEMORY, AND DELIBERATELY NOWHERE ELSE. A module-level holder survives this component being
     unmounted and mounted again, which is what moving between the twenty topics does. It does NOT
     survive a reload, and that is the right boundary rather than a shortcoming: a plaintext key in
     `sessionStorage` would outlive the moment it belongs to, and a reload has ended that moment
     anyway. Cleared by Dismiss, which is the only thing her rule lets clear it. */
  const [newKey, setNewKey] = useState<ApiKeyCreated | null>(_heldKey);
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const [creating, setCreating] = useState(false);
  const [steppingUp, setSteppingUp] = useState(false);

  /* THE LIST, AND HOW MUCH OF IT STILL WORKS — her panel 30. Expiry is the backend's own test:
     a key with no `expires_at` never expires, which today is every key this screen can create.
     So the expired half stays silent rather than printing a permanent zero.

     BADGE PLUS LINE RATHER THAN HER ONE SENTENCE, and the reason is mechanical: `tone` reaches
     the badge only, so "1 expired" written into the line would be grey 11.5px text — the half
     that matters, in the quietest ink on the card. Asked. */
  const keyList = keys ?? [];
  // `new Date()` and not `Date.now()`: the purity rule names the latter, and the neighbouring
  // sections read the clock this way for the same reason (see the log window in `logs.tsx`).
  const now = new Date().getTime();
  const expiredKeys = keyList.filter(
    (k) => k.expires_at !== null && new Date(utcStamp(k.expires_at)).getTime() < now,
  ).length;
  /* A KEY THAT NO LONGER WORKS STAYS IN THE LIST, hers: muted, with a state pill. Hiding it
     would let a key that is still pasted into someone's script disappear without a trace.
     Neither state is a guess — `is_active` is the backend's own revocation flag, and the expiry
     test is the one the badge above already counts with. */
  const rows = keyList.map((k) => {
    const revoked = !k.is_active;
    const expired = k.expires_at !== null && new Date(utcStamp(k.expires_at)).getTime() < now;
    return { k, revoked, inactive: revoked || expired };
  });
  useSettingsTopicState(
    isLoading || keyList.length === 0
      ? null
      : expiredKeys > 0
        ? {
            badge: t("settings.apiKeys.stateExpired", { count: expiredKeys }),
            line: t("settings.apiKeys.stateCount", { count: keyList.length }),
            tone: "error",
          }
        : { line: t("settings.apiKeys.stateCount", { count: keyList.length }) },
  );

  function toggleScope(s: ApiKeyScope) {
    setScopes((prev) => (prev.includes(s) ? prev.filter((x) => x !== s) : [...prev, s]));
  }

  /* THE PASSWORD AND THE CODE FIRST (#1584): Create opens the step-up panel, and the panel makes
     the key with the name and the rights chosen here — the passkey's step-up, in the passkey
     panel's shape. */
  function handleCreate() {
    if (!name.trim()) return;
    setSteppingUp(true);
  }

  async function createWithStepUp(currentPassword: string, totpCode: string) {
    const data = await create.mutateAsync({
      name: name.trim(),
      scopes,
      current_password: currentPassword,
      totp_code: totpCode,
    });
    _heldKey = data;
    setNewKey(data);
    setName("");
    setScopes(["read"]);
    setCreating(false);
    setSteppingUp(false);
  }

  async function handleCopy(key: string) {
    // Through `copyText`: over plain http on the LAN the Clipboard API does not exist, and the
    // bare call threw out of this handler with nothing on screen — for a key shown once (#1379).
    if (await copyText(key)) {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } else {
      setCopyFailed(true);
      setTimeout(() => setCopyFailed(false), 2000);
    }
  }

  return (
    <SectionCard
      help={<SettingsHelp topic="api-keys" />}
      bare
      icon={Key}
      title={t("settings.apiKeys.title")}
      description={t("settings.apiKeys.description")}
      action={
        /* HER ONE PILL. The whole create form — a name field and four scope toggles — used to
          stand permanently at the top of the topic, so the first thing this screen showed was a
          form for a key most readers already have. It opens on demand now. */
        <button
          type="button"
          onClick={() => setCreating((v) => !v)}
          className="btn-primary text-sm"
        >
          {/* Her house rule B of 17 September: a settings button row carries words. */}
          {t("settings.apiKeys.newKeyLabel")}
        </button>
      }
    >
      <div className="space-y-4">
        {creating && (
          <section className="card">
            <RevealOnMount />
            <div className="flex gap-2">
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && handleCreate()}
                placeholder={t("settings.apiKeys.namePlaceholder")}
                aria-label={t("settings.apiKeys.namePlaceholder")}
                maxLength={128}
                className="input-base flex-1 text-sm"
                autoComplete="off"
              />
              <button
                onClick={handleCreate}
                disabled={!name.trim() || create.isPending}
                className={cn(
                  "btn-primary flex items-center gap-2 px-3 py-1.5 text-sm disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]",
                  create.isPending && "is-waiting",
                )}
              >
                {/* Rule B: words, not a glyph. */}
                {t("settings.apiKeys.create")}
              </button>
            </div>
            <div className="mt-3 flex items-center gap-2">
              <span className="text-[11.5px] text-text-muted">
                {t("settings.apiKeys.scopesLabel")}
              </span>
              <div className="flex flex-wrap gap-1.5">
                {ALL_SCOPES.map((s) => (
                  <button
                    key={s}
                    onClick={() => toggleScope(s)}
                    className={cn(
                      "rounded-full border px-2 py-0.5 text-[11.5px] font-semibold transition-colors",
                      scopes.includes(s)
                        ? "border-brand bg-brand text-white"
                        : "border-border bg-bg-elevated text-text-muted hover:border-brand/50",
                    )}
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>
          </section>
        )}

        {/* HER ONE-TIME BLOCK. It was a warn-tinted alarm with a shield; hers is a neutral card
          whose HEADING is the warning — the sentence does the work, and the amber is spent on the
          scopes that can write instead. */}
        {newKey && (
          <div className="flex flex-col gap-[14px] rounded-card border border-border-strong bg-bg-tint px-[22px] pb-[18px] pt-5">
            <p className="label-micro">{t("settings.apiKeys.saveWarning")}</p>
            <div className="flex flex-wrap items-center gap-3">
              <code className="flex-1 break-all rounded-input border border-border bg-bg-surface px-3 py-2 font-mono text-[11.5px] text-text-primary">
                {newKey.plaintext_key}
              </code>
              <button
                onClick={() => handleCopy(newKey.plaintext_key)}
                className="btn-ghost shrink-0 text-[13px]"
              >
                {/* Rule B: words, not a glyph — and the label already says which state it is in. */}
                {copied
                  ? t("settings.apiKeys.copied")
                  : copyFailed
                    ? t("common.copyFailed")
                    : t("settings.apiKeys.copy")}
              </button>
              <button
                onClick={() => {
                  _heldKey = null;
                  setNewKey(null);
                }}
                className="btn-primary shrink-0 text-[13px]"
              >
                {t("settings.apiKeys.dismiss")}
              </button>
            </div>
          </div>
        )}

        {/* HER TABLE. The keys were a stack of separately bordered boxes with the prefix and
          "Last used:" crammed into a muted second line, so nothing lined up between rows. Three
          columns and a header strip put every name, every set of rights and every date under the
          same heading. */}
        <section className="card overflow-hidden p-0">
          <SettingsIntroBand />
          <div className="grid grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_168px_40px] items-center gap-4 border-b border-border bg-bg-elevated px-[22px] py-[9px]">
            <span className="label-micro-9">{t("settings.apiKeys.colName")}</span>
            <span className="label-micro-9">{t("settings.apiKeys.colScopes")}</span>
            <span className="label-micro-9">{t("settings.apiKeys.colLastUsed")}</span>
            <span />
          </div>

          {isLoading ? (
            <div className="space-y-2 p-5">
              {[0, 1].map((i) => (
                <div key={i} className="skeleton h-10 w-full" />
              ))}
            </div>
          ) : (keys ?? []).length === 0 ? (
            /* Centred, her panel 24 — an empty state is the whole card, not a first row. */
            <p className="p-5 text-center text-sm text-text-muted">{t("settings.apiKeys.empty")}</p>
          ) : (
            <div className="divide-y divide-border-soft">
              {rows.map(({ k, revoked, inactive }) => (
                <div
                  key={k.id}
                  className="grid grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_168px_40px] items-center gap-4 px-[22px] py-[11px]"
                >
                  {/* THE KEY'S FIRST CHARACTERS AS A MUTED SECOND LINE, hers. Two keys may carry
                    the same name, so the prefix is the only thing that ties a row to the value
                    sitting in a script — and she will not spend a fourth column on it, because
                    the table cannot carry one. The state pill sits beside the name, where the
                    reader looks first, and borrows the scope chips' geometry so a dead key does
                    not make its row taller. */}
                  <span className="flex min-w-0 items-center gap-1.5">
                    <span className={cn("flex min-w-0 flex-col gap-[3px]", inactive && MUTED)}>
                      <span className="truncate text-[13px] text-text-primary">{k.name}</span>
                      <code className="truncate font-mono text-[11.5px] text-text-muted">
                        {k.key_prefix}…
                      </code>
                    </span>
                    {inactive && (
                      <span className="shrink-0 rounded-full bg-bg-elevated px-2 py-0.5 text-[10.5px] font-semibold text-text-muted">
                        {revoked
                          ? t("settings.apiKeys.rowRevoked")
                          : t("settings.apiKeys.rowExpired")}
                      </span>
                    )}
                  </span>
                  <span className={cn("flex flex-wrap gap-[5px]", inactive && MUTED)}>
                    {k.scopes.map((s) => (
                      /* AMBER ON WRITE, THE STRONG TONE ON ADMIN — hers: read and sync are quiet,
                        write changes your data, and admin is louder still, because it was the only
                        scope that could mint further keys. Since #1584 no key mints one, and on a
                        production install admin grants only SimpleFIN's connect and disconnect
                        (#1993; #1731: `/apikeys` and `/system/*` admit only a session or the machine
                        token once `API_TOKEN` is set). The column stays elastic: she would rather
                        all four rights wrap to a second line than see one cut off. */
                      <span
                        key={s}
                        className={cn(
                          "rounded-full px-2 py-0.5 text-[10.5px] font-semibold",
                          s === "admin"
                            ? "bg-danger-soft text-danger"
                            : s === "write"
                              ? "bg-warn-soft text-warn"
                              : "bg-bg-elevated text-text-secondary",
                        )}
                      >
                        {s}
                      </span>
                    ))}
                  </span>
                  <span className={cn("text-[11.5px] text-text-muted", inactive && MUTED)}>
                    {k.last_used_at ? formatDateTime(k.last_used_at) : t("settings.apiKeys.never")}
                  </span>
                  {/* R14, and this one CANNOT take an undo. There was no guard here at all, but
                    the rollback the rule prefers does not exist: the plaintext key is shown once
                    and never returned again, so "undo" could only create a NEW key — a different
                    secret under the same name, with every script that used the old one still
                    broken. A delete that cannot be taken back keeps a dialog, and the message
                    says why. The glyph is hers: a thin cross, not a red bin — the dialog is where
                    the danger is stated, and a row of red bins reads as a page of hazards. */}
                  <button
                    onClick={async () => {
                      const ok = await confirm({
                        title: t("settings.apiKeys.deleteTitle"),
                        message: t("settings.apiKeys.deleteConfirm", { name: k.name }),
                        confirmLabel: t("common.delete"),
                        tone: "danger",
                      });
                      if (!ok) return;
                      remove.mutate(k.id);
                    }}
                    className="justify-self-end text-text-muted transition-colors hover:text-text-primary"
                    title={t("settings.apiKeys.deleteTitle")}
                    aria-label={t("settings.apiKeys.deleteTitle")}
                  >
                    <X size={13} strokeWidth={1.95} />
                  </button>
                </div>
              ))}
            </div>
          )}
        </section>

        <ApiKeyStepUpPanel
          open={steppingUp}
          onClose={() => setSteppingUp(false)}
          onConfirm={createWithStepUp}
        />
      </div>
    </SectionCard>
  );
}
