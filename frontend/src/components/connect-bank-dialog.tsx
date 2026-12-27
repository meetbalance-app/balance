"use client";

import { useEffect, useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Landmark, Loader2, X, ExternalLink, Search } from "lucide-react";
import { api, ApiError } from "@/lib/api";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { cn } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { DialogShell, DialogHead, DialogFoot } from "@/components/ui/dialog-shell";
import { HelpForError } from "@/components/help/help-for-error";
import { BankSetupGuideLink } from "@/components/help/bank-setup-guide-link";
import { ProviderReason } from "@/components/help/provider-reason";
import { RequestId } from "@/components/help/request-id";
import { getActiveLanguageTag } from "@/lib/i18n/runtime";
import { HelpLink } from "@/components/help/help-link";
import { enableBankingCountry, useBankRoute } from "@/lib/bank-route";

// Enable Banking supported countries (EEA + UK). The country determines which
// banks are fetched via /sync/list-aspsps. Names are derived locale-aware via
// Intl.DisplayNames (no manual translation per language needed).
const COUNTRY_CODES = [
  "AT",
  "BE",
  "BG",
  "HR",
  "CY",
  "CZ",
  "DK",
  "EE",
  "FI",
  "FR",
  "DE",
  "GR",
  "HU",
  "IS",
  "IE",
  "IT",
  "LV",
  "LI",
  "LT",
  "LU",
  "MT",
  "NL",
  "NO",
  "PL",
  "PT",
  "RO",
  "SK",
  "SI",
  "ES",
  "SE",
  "GB",
] as const;

interface ConnectBankDialogProps {
  open: boolean;
  onClose: () => void;
  batch?: boolean;
  /** A link out of the dialog to another page also closes what holds it (the accounts panel). */
  onLeave?: () => void;
}

export function ConnectBankDialog({
  open,
  onClose,
  batch = false,
  onLeave,
}: ConnectBankDialogProps) {
  const t = useT();
  const queryClient = useQueryClient();
  // The installation's country when Enable Banking covers it, else the Netherlands (#1799).
  const defaultCountry = enableBankingCountry(useBankRoute());
  const [country, setCountry] = useState(defaultCountry);
  const [banks, setBanks] = useState<string[]>([]);
  const [selectedBank, setSelectedBank] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  const [loadingBanks, setLoadingBanks] = useState(false);
  const [psuType, setPsuType] = useState<"personal" | "business">("personal");
  const [connecting, setConnecting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The error OBJECT alongside its message: the message is for reading, this is what
  // decides whether there is a help section to offer.
  const [errorCause, setErrorCause] = useState<unknown>(null);

  const countries = useMemo(() => {
    const locale = getActiveLanguageTag();
    let names: Intl.DisplayNames | null = null;
    try {
      names = new Intl.DisplayNames([locale], { type: "region" });
    } catch {
      names = null;
    }
    return COUNTRY_CODES.map((code) => ({
      code,
      name: names?.of(code) ?? code,
    })).sort((a, b) => a.name.localeCompare(b.name, locale));
  }, []);

  // The country follows the installation's only when THAT changes: a reopen keeps the one the
  // reader picked, as the help promises (#2050). Adjusted during render, not in an effect.
  const [followedCountry, setFollowedCountry] = useState(defaultCountry);
  if (followedCountry !== defaultCountry) {
    setFollowedCountry(defaultCountry);
    setCountry(defaultCountry);
  }

  // Reset the rest when the dialog is opened
  useEffect(() => {
    if (!open) return;
    setError(null);
    setSelectedBank(null);
    setFilter("");
    setPsuType("personal");
  }, [open]);

  // Re-fetch bank list whenever country or psu_type changes while dialog is open
  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    setLoadingBanks(true);
    setError(null);
    setSelectedBank(null);
    api.sync
      .listAspsps(country, psuType)
      .then((res) => {
        if (cancelled) return;
        setBanks(res.aspsps);
      })
      .catch((e) => {
        if (cancelled) return;
        // The reader gets the translated sentence AS THE HEADLINE — the key no longer embeds an
        // {error} in its English, which is what #654 renamed it for — and `ProviderReason` draws
        // the provider's own words under it (owner's ruling, 5 Sep 2026: the real error is always
        // shown). #654's other half stands: the console keeps the object for whoever has to fix it.
        console.error("[connect-bank] list banks failed", e);
        setError(t("connectBank.loadBanksFailed", { country }));
        // The cause travels with the sentence now: the bank list fails through the SAME
        // `sync.provider_error` as the link itself, so it has both a reason worth repeating and a
        // help section written for it. Dropping it here was why a failure at the first step of the
        // flow said less than the same failure at the second.
        setErrorCause(e);
        setBanks([]);
      })
      .finally(() => {
        if (!cancelled) setLoadingBanks(false);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, country, psuType]);

  // Stop showing the spinner when the OAuth flow finishes. The bank
  // authorisation happens in a separate tab, so the startConnect() promise that
  // set `connecting` never resolves here. The return is signalled by the OAuth
  // callback page via BroadcastChannel("balance-connect") (with a
  // balance_connect_done / visibilitychange fallback for browsers without it).
  // On any of these we reset the spinner, refresh the accounts list, and close.
  // A FAILED return is signalled the same way (#1102): the callback page posts
  // `failed` with the backend's code — the bank declined, or the state had
  // expired — and the dialog stops the spinner and says so, instead of spinning
  // for five minutes over a return it never heard about.
  useEffect(() => {
    if (!connecting) return;
    if (typeof window === "undefined") return;

    let bc: BroadcastChannel | null = null;

    function finish() {
      setConnecting(false);
      void queryClient.invalidateQueries({ queryKey: ["accounts"] });
      void queryClient.invalidateQueries({ queryKey: ["sync-sessions"] });
      void queryClient.invalidateQueries({ queryKey: ["sync-status"] });
      onClose();
    }

    function fail(code: string | null) {
      setConnecting(false);
      setError(
        t(
          code === "sync.invalid_oauth_state"
            ? "connectBank.stateExpired"
            : "connectBank.declinedAtBank",
        ),
      );
    }

    function handleVisibility() {
      if (document.visibilityState !== "visible") return;
      try {
        if (localStorage.getItem("balance_connect_done")) {
          finish();
          return;
        }
        const failedCode = localStorage.getItem("balance_connect_failed");
        if (failedCode !== null) {
          localStorage.removeItem("balance_connect_failed");
          fail(failedCode);
        }
      } catch {
        // localStorage not available — ignore
      }
    }

    if ("BroadcastChannel" in window) {
      bc = new BroadcastChannel("balance-connect");
      bc.onmessage = (event: MessageEvent<{ type?: string; code?: string | null }>) => {
        if (event.data?.type === "connected") finish();
        if (event.data?.type === "failed") fail(event.data.code ?? null);
      };
    }
    document.addEventListener("visibilitychange", handleVisibility);

    // Safety net: never leave the spinner hanging indefinitely (e.g. the user
    // closed the OAuth tab without finishing). Clears the loading state without
    // closing the dialog so a retry is still possible.
    const timer = window.setTimeout(() => setConnecting(false), 5 * 60 * 1000);

    return () => {
      bc?.close();
      document.removeEventListener("visibilitychange", handleVisibility);
      window.clearTimeout(timer);
    };
  }, [connecting, queryClient, onClose, t]);

  // Reset the spinner whenever the dialog is closed so a re-open starts clean.
  useEffect(() => {
    if (!open) setConnecting(false);
  }, [open]);

  if (!open) return null;

  const visibleBanks = banks.filter((b) => b.toLowerCase().includes(filter.toLowerCase()));

  async function startConnect() {
    if (!selectedBank) return;
    setConnecting(true);
    setError(null);
    // A decline posted later has no cause of its own: the last one's id would stand under it.
    setErrorCause(null);
    // Open the tab synchronously inside the click-event: browsers block
    // window.open that happens after an await (no longer a user gesture). We
    // fill the URL once the backend returns it. Fallback to same-tab when a
    // popup blocker closes the window.
    const win = window.open("about:blank", "_blank");
    try {
      const { auth_url } = await api.sync.connect(selectedBank, country, batch, psuType);
      // PWA reconnect: store pending state so the PWA can detect return from OAuth
      try {
        localStorage.setItem(
          "balance_pending_connect",
          JSON.stringify({ aspsp: selectedBank, country, startedAt: Date.now() }),
        );
      } catch {
        // localStorage not available (private mode) — not critical
      }
      if (win) {
        win.location.href = auth_url;
      } else {
        window.location.href = auth_url;
      }
    } catch (e) {
      win?.close();
      if (e instanceof ApiError && e.code === "sync.redirect_url_outdated") {
        setError(t("connectBank.redirectOutdated"));
      } else {
        console.error("[connect-bank] start link failed", e);
        setError(t("connectBank.startFailed"));
      }
      // Kept so the message can offer the section written for this code. `HelpForError` draws
      // nothing when there is none, so this is safe for every failure that lands here.
      setErrorCause(e);
      setConnecting(false);
    }
  }

  return (
    // Category B: a bank-linking flow, several steps in.
    <DialogShell
      onClose={onClose}
      ariaLabel={t("connectBank.title")}
      size="form"
      closeOnBackdrop={false}
    >
      <DialogHead className="flex items-center justify-between gap-3 border-b border-border pb-[16px]">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-accent-soft text-accent flex items-center justify-center">
            <Landmark size={16} />
          </div>
          <div>
            <h3 className="text-heading text-text-primary">{t("connectBank.title")}</h3>
            <p className="text-caption text-text-muted">{t("connectBank.subtitle")}</p>
            {/* The consent screen is where a reader is asked to agree to something they cannot
                read here: what the bank is about to hand over, for how long, and what revoking
                it does (#489). */}
            <HelpLink page="banks-and-consent" className="mt-1" />
          </div>
        </div>
        <button
          onClick={onClose}
          className="hidden text-text-muted hover:text-text-primary sm:inline-flex"
          aria-label={t("common.close")}
        >
          <X size={18} />
        </button>
      </DialogHead>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-[22px] pb-[20px] pt-[12px]">
        <div>
          <label className="text-xs font-medium text-text-secondary mb-1 block">
            {t("connectBank.accountType")}
          </label>
          <div className="flex gap-1">
            {(["personal", "business"] as const).map((type) => (
              <button
                key={type}
                onClick={() => setPsuType(type)}
                className={cn(
                  "flex-1 rounded-input border px-3 py-1.5 text-sm transition-colors",
                  psuType === type
                    ? "border-brand bg-accent-soft text-accent font-medium"
                    : "border-border bg-bg-elevated text-text-secondary hover:bg-bg-primary",
                )}
              >
                {t(
                  type === "personal"
                    ? "connectBank.accountTypePersonal"
                    : "connectBank.accountTypeBusiness",
                )}
              </button>
            ))}
          </div>
          {/* THE HINT QUOTES THE BUTTON, so it is given the button's own label rather than a copy
          of it. Written out, the copy drifts: eighteen of the twenty-two locales translated the
          button and left the English word standing inside the sentence, so a Dutch reader was
          told to press 'Business' beside a button reading "Zakelijk". Twice that drift was made
          by hand, one line apart — `de` in August and `nl` on 4 September, each time relabelling
          the button and leaving the sentence. A placeholder is the form that cannot drift, and
          `check-i18n-placeholders.mjs` already holds the other end of it. */}
          <p className="mt-1 text-[11.5px] text-text-muted">
            {t("connectBank.accountTypeHint", { type: t("connectBank.accountTypeBusiness") })}
          </p>
        </div>

        <div>
          <label className="text-xs font-medium text-text-secondary mb-1 block">
            {t("connectBank.country")}
          </label>
          <Select value={country} onValueChange={setCountry}>
            <SelectTrigger
              className="w-full text-sm bg-bg-elevated"
              aria-label={t("connectBank.country")}
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {countries.map((c) => (
                <SelectItem key={c.code} value={c.code}>
                  {c.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <div>
          <label className="text-xs font-medium text-text-secondary mb-1 block">
            {t("connectBank.bank")}
          </label>
          <div className="relative mb-2">
            <Search
              size={13}
              className="absolute left-2.5 top-1/2 -translate-y-1/2 text-text-muted"
            />
            <input
              type="text"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              placeholder={t("connectBank.searchBank")}
              className="w-full text-sm bg-bg-elevated border border-border rounded-input pl-8 pr-3 py-2 focus:border-brand"
            />
          </div>

          {loadingBanks ? (
            <div className="flex items-center gap-2 text-sm text-text-muted py-6 justify-center">
              <Loader2 size={14} className="animate-spin" /> {t("connectBank.loadingBanks")}
            </div>
          ) : visibleBanks.length === 0 ? (
            <div className="text-sm text-text-muted py-6 text-center">
              {banks.length === 0 ? t("connectBank.noBanks") : t("connectBank.noBankMatch")}
            </div>
          ) : (
            <ul className="max-h-48 overflow-y-auto rounded-input border border-border divide-y divide-border-soft">
              {visibleBanks.map((bank) => (
                <li key={bank}>
                  <button
                    onClick={() => setSelectedBank(bank)}
                    className={cn(
                      "w-full text-left px-3 py-2 text-sm transition-colors",
                      selectedBank === bank
                        ? "bg-accent-soft text-accent font-medium"
                        : "text-text-primary hover:bg-bg-elevated",
                    )}
                  >
                    {bank}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>

        {error && (
          <div role="alert" className="space-y-1 text-sm text-danger">
            <p>{error}</p>
            {/* The provider's own words, under the sentence that says what happened. */}
            <ProviderReason error={errorCause} />
            <RequestId error={errorCause} />
            {/* IN-APP FIRST. The guide below leaves the box, which an install with no way out to
                the internet cannot follow; this one is in the bundle. It draws nothing when the
                failure has no section written for it. */}
            <HelpForError error={errorCause} className="block" />
            <BankSetupGuideLink
              onLeave={() => {
                onClose();
                onLeave?.();
              }}
            />
          </div>
        )}
      </div>

      <DialogFoot className="border-t border-border">
        <button onClick={onClose} className="btn-ghost text-sm">
          {t("connectBank.cancel")}
        </button>
        <button
          onClick={startConnect}
          disabled={!selectedBank || connecting}
          className={cn(
            "btn-primary text-sm disabled:opacity-[var(--disabled-opacity)]",
            connecting && "is-waiting",
          )}
        >
          {<ExternalLink size={14} />}
          {t("connectBank.connect")}
        </button>
      </DialogFoot>
    </DialogShell>
  );
}
