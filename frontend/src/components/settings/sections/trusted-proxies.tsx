"use client";

import { useState } from "react";
import { Lock, Network, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { useSystemConfig, useUpdateSystemConfig } from "@/hooks/use-api";
import { ApiError } from "@/lib/api";
import { SectionCard, SettingsIntroBand, Toast } from "../section-card";
import { SettingsWorking } from "../settings-working";
import { useT } from "@/lib/i18n/context";
import { SettingsHelp } from "../settings-help";

/**
 * TRUSTED_PROXY_IPS FROM THE DASHBOARD (#1116 follow-up).
 *
 * The list of peers Balance believes about the visitor — the client address for the rate limiter,
 * and since #1116 the forwarded host and scheme that decide the passkey RP ID and the cookie's
 * `Secure` flag. Two things this screen holds to, and both are held SERVER-SIDE as well
 * (`client_ip.normalise_trusted_proxies`): the two loopback entries are shown, always present and
 * not removable — take the bundled frontend proxy off the list and the rate-limit buckets, the
 * RP ID and the Secure flag break at once — and only additions are edited. A range of every
 * address, or one containing the saver's own address, comes back refused with the server's
 * sentence, which is printed as it arrived.
 *
 * NO RESTART. The backend clears its settings cache on save; the frontend proxy re-reads the
 * line when the file's mtime moves. Both are measured through the real stack in
 * `e2e/proxy-trust.spec.ts`, and the second reader is not assumed: the proxy tells the backend
 * which list it applies on every request, and `trusted_proxy_ips_in_sync` below is that answer.
 * Where the list is provisioned (`OPERATOR_ACTIONS=false`, a Balance Cloud container) the screen
 * is read-only and says who sets it.
 */
const LOOPBACK = ["127.0.0.1", "::1"] as const;

function additionsOf(raw: string | undefined): string[] {
  return (raw ?? "")
    .split(",")
    .map((s) => s.trim())
    .filter((s) => s && !(LOOPBACK as readonly string[]).includes(s));
}

export function TrustedProxiesSection() {
  const t = useT();
  const { data: config } = useSystemConfig();
  const update = useUpdateSystemConfig();
  const [draft, setDraft] = useState<string[] | null>(null);
  const [input, setInput] = useState("");
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  if (!config) return null;

  const saved = additionsOf(config.trusted_proxy_ips);
  const additions = draft ?? saved;
  const editable = config.trusted_proxy_ips_editable === true;
  const dirty = draft !== null && draft.join(",") !== saved.join(",");

  function add() {
    const value = input.trim();
    setInput("");
    if (!value || additions.includes(value)) return;
    setDraft([...additions, value]);
  }

  function remove(entry: string) {
    setDraft(additions.filter((a) => a !== entry));
  }

  async function save() {
    if (draft === null) return;
    setMsg(null);
    try {
      await update.mutateAsync({ trusted_proxy_ips: draft.join(",") });
      setDraft(null);
      setMsg({ kind: "ok", text: t("settings.trustedProxies.saved") });
    } catch (err) {
      // The backend's own sentence — which range, and why — rather than a generic failure.
      setMsg({
        kind: "error",
        text: err instanceof ApiError && err.message ? err.message : t("common.actionFailed"),
      });
    }
  }

  const proxy = config.trusted_proxy_ips_proxy;
  const inSync = config.trusted_proxy_ips_in_sync;

  /* HER PANEL 5, and the three states are the shape of it. What the frontend proxy in front of
     this dashboard is applying is not a toast — it is a FINDING about the machine, true until it
     changes — so it lives in the uitwerking block with the rest of the surface's findings, and
     it keeps its colour: the same list is income, a different one is a warning that must stay on
     screen, and a list the operator provisions is neither. */
  const state: { title: string; body: string; tone: "income" | "warn" | "neutral" } = !editable
    ? {
        title: t("settings.trustedProxies.setByOperatorTitle"),
        body: t("settings.trustedProxies.setByOperator"),
        tone: "neutral",
      }
    : inSync
      ? {
          title: t("settings.trustedProxies.inSyncTitle"),
          body: t("settings.trustedProxies.inSync"),
          tone: "income",
        }
      : {
          title: t("settings.trustedProxies.outOfSyncTitle"),
          body: t("settings.trustedProxies.outOfSync", { proxy: proxy || "\u2014" }),
          tone: "warn",
        };
  const knowsProxy = proxy !== null && proxy !== undefined;

  return (
    <SectionCard
      bare
      icon={Network}
      title={t("settings.trustedProxies.title")}
      description={t("settings.trustedProxies.description")}
      help={
        /* BEHIND THE SENTENCE — her answer 124 of 17 September 2026. The right-hand end of the
           intro band carries the action and the state; the mark goes 8px after the sentence. */
        /* The right page, and now the right place on it: `{#setting-trusted-proxies}` is the
           eleventh of eleven headings. */
        <SettingsHelp topic="trusted-proxies" />
      }
    >
      <div className="space-y-4">
        {/* HER FIRST CARD: the label and the state on one line, a hairline, then the list. The
          old shape put the list, the add row, the sync sentence and Save in one undivided card,
          so nothing said where the setting stopped and its consequence began. */}
        <section className="card overflow-hidden p-0">
          <SettingsIntroBand />
          <div className="p-5">
            <div className="flex items-center justify-between gap-4">
              <p className="text-sm text-text-primary">{t("settings.trustedProxies.listLabel")}</p>
              {knowsProxy ? (
                <span
                  data-testid="trusted-proxies-state"
                  className={cn(
                    "label-micro shrink-0 rounded-full px-2.5 py-1",
                    state.tone === "income" && "bg-income-soft text-income",
                    state.tone === "warn" && "bg-warn-soft text-warn",
                    state.tone === "neutral" && "bg-bg-elevated text-text-muted",
                  )}
                >
                  {state.title}
                </span>
              ) : null}
            </div>

            {/* Soft inside the card — her house rule E of 17 September. */}
            <hr className="my-4 border-border-soft" />

            <ul
              className="flex flex-wrap gap-2"
              aria-label={t("settings.trustedProxies.listLabel")}
            >
              {LOOPBACK.map((entry) => (
                /* THE LOCK IS HER DETAIL AND IT CARRIES ITS OWN WEIGHT: without it the two fixed
                  entries look exactly like the ones that can go, and only the sentence below the
                  list says otherwise. The mark says it where the reader is looking; the sentence
                  stays for whoever wants to know why. */
                <li
                  key={entry}
                  className="inline-flex items-center gap-1.5 rounded-input border border-border bg-bg-elevated px-2 py-1 font-mono text-xs text-text-secondary"
                  title={t("settings.trustedProxies.loopbackHint")}
                >
                  <Lock size={11} aria-hidden="true" className="shrink-0 text-text-subtle" />
                  {entry}
                </li>
              ))}
              {additions.map((entry) => (
                <li
                  key={entry}
                  className="inline-flex items-center gap-1 rounded-input border border-border-strong bg-bg-surface px-2 py-1 font-mono text-xs text-text-primary"
                >
                  {entry}
                  {editable && (
                    <button
                      type="button"
                      onClick={() => remove(entry)}
                      aria-label={t("settings.trustedProxies.remove", { entry })}
                      className="text-text-muted hover:text-text-primary"
                    >
                      <X size={12} />
                    </button>
                  )}
                </li>
              ))}
            </ul>

            {editable ? (
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <input
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      add();
                    }
                  }}
                  aria-label={t("settings.trustedProxies.addLabel")}
                  placeholder="203.0.113.7 · 198.51.100.0/24"
                  className="min-w-[12rem] flex-1 rounded-input border border-border bg-bg-elevated px-3 py-2 font-mono text-sm focus:border-brand focus:outline-none"
                />
                <button type="button" onClick={add} className="btn-ghost shrink-0 text-sm">
                  {/* Her house rule B of 17 September: a settings button row carries words. */}
                  {t("settings.trustedProxies.add")}
                </button>
              </div>
            ) : null}

            {/* HER ONE NEW SENTENCE, and the two read as one paragraph — hers: the subhead says
              what you are setting, this says what then happens. It exists because shortening the
              subhead to one line took the words "X-Forwarded" out of this topic altogether, and
              that is the word somebody looking for this screen searches for. She measured it:
              one hit before, none after. */}
            <p className="mt-3 text-xs leading-[1.5] text-text-muted">
              {t("settings.trustedProxies.headersHint")} {t("settings.trustedProxies.loopbackHint")}
            </p>
          </div>
        </section>

        {/* THE OPERATOR MESSAGE DOES NOT WAIT FOR THE PROXY TO SPEAK. This block was gated on the
          frontend proxy having reported its list, which is the right condition for the two
          IN-SYNC findings and the wrong one for the third: on an instance where the operator
          provisions the list, and whose proxy sits off this box and reports nothing, the whole
          card went read-only — no add field, no crosses, no Save — with no sentence anywhere
          saying why. Her panel 5 puts `setByOperator` in exactly this place. */}
        {knowsProxy || !editable ? (
          <SettingsWorking
            answer={state.title}
            tone={state.tone}
            control={<p className="label-micro">{t("settings.workingTitle")}</p>}
            role={state.tone === "warn" ? "alert" : undefined}
          >
            {/* The testid rides the SENTENCE and not the pill above it. The pill says which of
              the three states this is; only this line names the other list and what to do about
              it, and that is what `trusted-proxies.test.tsx` has always measured. */}
            <span data-testid="trusted-proxies-sync">{state.body}</span>
          </SettingsWorking>
        ) : null}

        {msg && <Toast kind={msg.kind}>{msg.text}</Toast>}

        {editable ? (
          /* SAVE OUTSIDE BOTH CARDS, hers: it commits the list above, and a primary button inside
            the card competed with Add for the same corner. */
          <div className="flex justify-end">
            <button
              type="button"
              onClick={save}
              disabled={!dirty || update.isPending}
              className={cn(
                "btn-primary w-full text-sm disabled:opacity-[var(--disabled-opacity)] sm:w-auto",
                update.isPending && "is-waiting",
              )}
            >
              {/* Her 73 (house rule B): a settings button row carries no icon — the diskette in
                  her own panel 29 was a slip and is out of the drawing. */}
              {t("settings.save")}
            </button>
          </div>
        ) : null}
      </div>
    </SectionCard>
  );
}
