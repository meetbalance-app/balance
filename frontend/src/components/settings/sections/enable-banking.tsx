"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { AlertCircle, Check, FileText, KeyRound } from "lucide-react";
import { useSystemConfig, useUpdateSystemConfig, useUploadCert } from "@/hooks/use-api";
import { ErrorState } from "@/components/dashboard/error-state";
import { HelpForError } from "@/components/help/help-for-error";
import { HelpLink } from "@/components/help/help-link";
import { ProviderReason } from "@/components/help/provider-reason";
import { RequestId } from "@/components/help/request-id";
import { SectionCard, SettingsIntroBand, Toast } from "../section-card";
import { useSettingsTopicIntro, useSettingsTopicState } from "../settings-chrome";
import { SettingsWorking } from "../settings-working";
import { ApiError, api } from "@/lib/api";
import { useT } from "@/lib/i18n/context";
import { copyText } from "@/lib/clipboard";
import { cn } from "@/lib/utils";
import { SettingsHelp } from "../settings-help";
import { BankRouteNotice } from "@/components/bank-route-notice";
import { enableBankingCountry, useBankRoute } from "@/lib/bank-route";

/**
 * THE FIXED TAIL OF THE REDIRECT ADDRESS — her panel 2 of 20 September 2026: "het pad dat
 * system.py met een regex afdwingt, staat als niet-bewerkbaar staartstuk rechts in het veld."
 * Only the beginning is the reader's. The server's `_REDIRECT_URL_RE` refuses anything that does
 * not end in this, so with the tail in the form the mistake is no longer available to make.
 *
 * NOT TRANSLATED, and neither is `balance.example.com` below: a path is a path in every language,
 * and `example.com` is reserved for exactly this — it exists in no language differently and can
 * never turn out to be somebody's.
 */
const CALLBACK_PATH = "/api/v1/sync/callback";
const EXAMPLE_ORIGIN = "https://balance.example.com";
const EMPTY_APP_ID = "00000000-0000-0000-0000-000000000000";

/** The editable beginning of a stored redirect URL: everything before the fixed tail.
 * @internal Test seam (#1560): enable-banking.test.tsx reads a stored URL's beginning alone.
 */
export function originOf(url: string): string {
  const trimmed = url.trim().replace(/\/+$/, "");
  if (trimmed.toLowerCase().endsWith(CALLBACK_PATH)) return trimmed.slice(0, -CALLBACK_PATH.length);
  /* A value that never carried the tail — an install from before the rule — keeps its scheme and
     host and loses whatever path it had, because that path was the wrong one by definition. */
  try {
    return new URL(trimmed).origin;
  } catch {
    return trimmed;
  }
}

/**
 * HER FOUR-LINE TEST: `https:` and a host that is not an IP literal. Enable Banking asks for
 * https, and https does not work on an IP address, because a certificate is issued to a NAME.
 * A beginning that does not parse gets no line — the server refuses it on Save with its own
 * sentence, and a warning about names on top of that would be two findings about one field.
 * @internal Test seam (#1560): enable-banking.test.tsx holds the rule without a form.
 */
export function needsHttpsOnAName(origin: string): boolean {
  let url: URL;
  try {
    url = new URL(origin);
  } catch {
    return false;
  }
  const host = url.hostname;
  const ipv4 = /^\d{1,3}(\.\d{1,3}){3}$/.test(host);
  const ipv6 = host.startsWith("[");
  return url.protocol !== "https:" || ipv4 || ipv6;
}

/**
 * WHY AN UPLOAD WAS REFUSED, per the code the server puts beside its English sentence (#1794).
 * The section printed one general sentence for every refusal, so a file that held a certificate
 * and no key read the same as a key that was not RSA. `cert.key_too_short` is a refusal of an RSA
 * key below the minimum length.
 */
const CERT_REFUSALS: Record<string, string> = {
  "cert.empty": "settings.eb.certRefused.empty",
  "cert.too_large": "settings.eb.certRefused.tooLarge",
  "cert.not_pem": "settings.eb.certRefused.notPem",
  "cert.no_private_key": "settings.eb.certRefused.noPrivateKey",
  "cert.unreadable": "settings.eb.certRefused.unreadable",
  "cert.not_rsa": "settings.eb.certRefused.notRsa",
  "cert.key_too_short": "settings.eb.certRefused.keyTooShort",
};

export function EnableBankingSection() {
  const t = useT();
  const { data: config, isLoading, isError, refetch } = useSystemConfig();
  const updateConfig = useUpdateSystemConfig();
  const uploadCert = useUploadCert();
  // Which connection the installation's country is offered, and the country the key test lists
  // banks for: its own when Enable Banking covers it (#1799).
  const bankRoute = useBankRoute();

  const [appId, setAppId] = useState<string | null>(null);
  const [origin, setOrigin] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [copied, setCopied] = useState(false);
  const [msg, setMsg] = useState<{ kind: "ok" | "warn" | "error"; text: string } | null>(null);
  // "TEST KEY" SPENDS ONE CALL THAT NEEDS ONLY THE SIGNATURE (#1106): `list-aspsps` goes to Enable
  // Banking with the JWT and nothing else, so what comes back is the earliest possible answer to
  // "does this key belong to this app-id" — until now the first link attempt was the only one.
  // The provider's own words and the help section for the code are drawn under the verdict.
  const [sessionsLeft, setSessionsLeft] = useState(0);
  const [keyTest, setKeyTest] = useState<
    | { state: "idle" }
    | { state: "busy" }
    | { state: "ok"; banks: number }
    | { state: "failed"; error: unknown }
  >({ state: "idle" });
  const fileInput = useRef<HTMLInputElement>(null);

  /* "GEKOPIEERD" FOR A MOMENT, then the verb again. A timer in an effect rather than in the click
     handler, so an unmount mid-moment does not set state on a component that is gone. */
  useEffect(() => {
    if (!copied) return;
    const handle = setTimeout(() => setCopied(false), 1500);
    return () => clearTimeout(handle);
  }, [copied]);

  /* WHERE THIS TOPIC STANDS — her panels 28c and 30, and Enable Banking is the proof because all
     three shapes are reachable here: a state, a state with a figure in its line, and a refusal.

     IT CLAIMS ONLY WHAT IT MEASURED. The badge says "set up" once the two things the test needs
     are there; whether the key WORKS is the test's answer and stands in the band below, not in the
     pill — her 2b draws the pill reading "Ingesteld" over a band reading "De sleutel werkt", two
     facts in two places. Nothing configured at all hands up NOTHING: her rule is that the form
     without a state is complete, and an empty card saying "not set up" beside three empty steps
     is the sentence read twice.

     ABOVE THE EARLY RETURN, because every hook must be. */
  const configured = Boolean(
    config?.enable_banking_app_id_set && config?.enable_banking_cert_uploaded,
  );
  useSettingsTopicState(
    keyTest.state === "failed"
      ? {
          badge: t("settings.eb.stateRejected"),
          line: t("settings.eb.stateRejectedLine"),
          tone: "error",
        }
      : keyTest.state === "ok"
        ? {
            badge: t("settings.eb.stateConfigured"),
            line: t("settings.eb.stateBanks", { banks: keyTest.banks }),
          }
        : configured
          ? { badge: t("settings.eb.stateConfigured"), line: t("settings.eb.stateUntested") }
          : null,
  );

  /* THE SENTENCE CHANGES WITH THE STAND — her §1: what has to be the same on both sides while it
     is being set up, and what the link IS once it is. On a topic route the band's sentence comes
     from the register, so the other one is handed up like the state; off it, the card's own
     `description` below carries the same choice. Above the early return, like every hook. */
  useSettingsTopicIntro(configured ? null : t("settings.eb.descriptionSetup"));

  // A read that failed says so (#1787); it said "Loading..." for as long as the page stayed open.
  if (isError && !config) {
    return (
      <SectionCard icon={KeyRound} title={t("settings.eb.title")}>
        <ErrorState onRetry={() => void refetch()} />
      </SectionCard>
    );
  }
  if (isLoading || !config) {
    return (
      <SectionCard icon={KeyRound} title={t("settings.eb.title")}>
        <div className="text-sm text-text-muted">{t("settings.loading")}</div>
      </SectionCard>
    );
  }

  // THE APP-ID NEVER COMES BACK IN FULL (#1095): the server sends `****` and the last four, and
  // `enable_banking_app_id_set` says whether one is configured. The field therefore starts empty
  // and a value is sent only when one was typed — an empty field on Save changes nothing.
  const typedAppId = (appId ?? "").trim();
  const storedOrigin = originOf(config.enable_banking_redirect_url);
  /* THE SERVER FILLS IN WHAT IT KNOWS. While the stored address is still the compiled-in
     `localhost` default, the beginning proposed here is the address this very request came in on
     — which is often exactly the one that does NOT meet the rule below, and that is the point: the
     line under the field then says so, on the first visit, before anything is saved. */
  const proposedOrigin =
    config.enable_banking_redirect_url_is_default && config.enable_banking_installation_origin
      ? config.enable_banking_installation_origin
      : storedOrigin;
  /* ON A CLOUD TENANT THE ADDRESS IS THE HOSTING SIDE'S (#2329): shown with its copy button for
     the other end, never a field, and never sent — the server refuses it. */
  const redirectFixed = config.enable_banking_redirect_url_editable === false;
  const effectiveOrigin = redirectFixed ? storedOrigin : (origin ?? proposedOrigin);
  const fullAddress = `${effectiveOrigin}${CALLBACK_PATH}`;
  const addressDirty = !redirectFixed && fullAddress !== config.enable_banking_redirect_url;
  const dirty = typedAppId !== "" || addressDirty;
  const showSteps = !configured || editing;
  const canTest = config.enable_banking_app_id_set && config.enable_banking_cert_uploaded;

  async function testKey() {
    setKeyTest({ state: "busy" });
    try {
      const result = await api.sync.listAspsps(enableBankingCountry(bankRoute));
      setKeyTest({ state: "ok", banks: result.aspsps.length });
    } catch (e) {
      console.error("[settings] Enable Banking key test failed", e);
      setKeyTest({ state: "failed", error: e });
    }
  }

  async function save() {
    setMsg(null);
    try {
      const saved = await updateConfig.mutateAsync({
        enable_banking_app_id: typedAppId || undefined,
        enable_banking_redirect_url: addressDirty ? fullAddress : undefined,
      });
      setAppId(null);
      setOrigin(null);
      setEditing(false);
      // A NEW APP-ID LEAVES THE OLD SESSIONS STANDING (#1104). The server counts the open ones
      // made under another app-id; whether Enable Banking still honours them under the new key
      // is its answer to give, so the sentence says how many there are and what to watch.
      // The caveat is STANDING state, not a report on the click, so it leaves the toast and
      // goes to the working block below; "Saved." stays a toast, because that IS about the click.
      setSessionsLeft(saved.enable_banking_sessions_under_previous_app_id ?? 0);
      setMsg({ kind: "ok", text: t("settings.eb.savedRestart") });
    } catch (e) {
      console.error("[settings] Enable Banking config save failed", e);
      setMsg({ kind: "error", text: t("settings.eb.saveFailed") });
    }
  }

  async function copyAddress() {
    /* THE OWNER PRESSED IT ON :3010 OVER THE LAN AND NOTHING HAPPENED (20 September 2026):
       `navigator.clipboard` is undefined off a secure context, and this screen is read over plain
       http more often than not. `copyText` falls back to the textarea trick; a copy that still
       fails says so instead of flipping to "Copied" over an empty clipboard. */
    if (await copyText(fullAddress)) setCopied(true);
    else setMsg({ kind: "error", text: t("settings.eb.copyFailed") });
  }

  function pickCert(picked: File | null) {
    if (!picked) return;
    void (async () => {
      setMsg(null);
      try {
        await uploadCert.mutateAsync(picked);
        setMsg({ kind: "ok", text: t("settings.eb.certSaved") });
      } catch (e) {
        console.error("[settings] Enable Banking certificate upload failed", e);
        const refused = e instanceof ApiError && e.code ? CERT_REFUSALS[e.code] : undefined;
        setMsg({ kind: "error", text: t(refused ?? "settings.eb.certUploadFailed") });
      }
    })();
  }

  const certName =
    config.enable_banking_cert_path.split("/").pop() || config.enable_banking_cert_path;

  /* ONE HIDDEN FILE INPUT FOR BOTH SHAPES — the drop zone's label points at it in the steps, and
     "Vervangen" on the third line clicks it in the rows. Uploading happens on the pick, never on
     Save; that has not changed and her "Niet veranderd" list says so. */
  const certInput = (
    <input
      ref={fileInput}
      id="eb-cert-file"
      type="file"
      accept=".pem,.key,.crt,application/x-pem-file"
      className="sr-only"
      onChange={(e) => {
        pickCert(e.target.files?.[0] ?? null);
        e.target.value = "";
      }}
    />
  );

  /* THE ONE CONDITIONAL LINE — two short sentences and a reference, gone the moment the address
     meets the rule. The story behind it (a name, a proxy, a certificate that renews itself) is an
     afternoon's work and a whole page, and that page is where the link goes. */
  const addressCaveat =
    !redirectFixed && needsHttpsOnAName(effectiveOrigin) ? (
      <p className="flex items-start gap-2 rounded-input border border-border bg-bg-elevated px-3 py-2 text-[11.5px] leading-[1.45] text-text-secondary">
        <span
          aria-hidden="true"
          className="mt-[5px] h-[6px] w-[6px] flex-none rounded-full bg-warn"
        />
        <span>
          {t("settings.eb.addressNeedsHttpsName")}{" "}
          <HelpLink page="giving-balance-a-name" inline label={t("settings.eb.addressHelpLink")} />
        </span>
      </p>
    ) : null;

  const copyButton = (
    <button type="button" onClick={copyAddress} className="btn-ghost shrink-0 text-xs">
      {copied ? t("settings.eb.copied") : t("settings.eb.copyAddress")}
    </button>
  );

  return (
    <SectionCard
      bare
      icon={KeyRound}
      title={t("settings.eb.title")}
      description={configured ? t("settings.eb.description") : t("settings.eb.descriptionSetup")}
      help={
        /* BEHIND THE SENTENCE, like the other topics. The section written for it —
           `{#setting-eb}`, "Enable Banking setup" — is the reason the errors page is a day-one
           page: every `sync.*` code the key test can raise is answered on it. */
        <SettingsHelp topic="enable-banking" />
      }
    >
      <div className="space-y-4">
        <BankRouteNotice answer={bankRoute} />
        <section className="card space-y-0 overflow-hidden p-0">
          <SettingsIntroBand />
          {showSteps ? (
            /* 2a — THREE NUMBERED STEPS, a hairline between each: number in a ring, the name at
               13/600, the control, one 11.5px hint. The shape says there are three things and
               that they come in an order; the old form said "three fields" in four sentences. */
            <ol className="divide-y divide-border">
              <li className="flex gap-4 p-5">
                <StepNumber n={1} />
                <div className="min-w-0 flex-1 space-y-1.5">
                  <label
                    htmlFor="eb-app-id"
                    className="block text-[13px] font-semibold text-text-primary"
                  >
                    {t("settings.eb.step1")}
                  </label>
                  <input
                    id="eb-app-id"
                    type="text"
                    value={appId ?? ""}
                    onChange={(e) => setAppId(e.target.value)}
                    placeholder={
                      config.enable_banking_app_id_set ? config.enable_banking_app_id : EMPTY_APP_ID
                    }
                    autoComplete="off"
                    className="input-base w-full font-mono text-[13px]"
                  />
                  <p className="text-[11.5px] leading-[1.45] text-text-muted">
                    {config.enable_banking_app_id_set
                      ? t("settings.eb.appIdSetHint")
                      : t("settings.eb.appIdMissingHint")}
                  </p>
                </div>
              </li>

              <li className="flex gap-4 p-5">
                <StepNumber n={2} />
                <div className="min-w-0 flex-1 space-y-1.5">
                  <label
                    htmlFor={redirectFixed ? undefined : "eb-redirect-origin"}
                    className="block text-[13px] font-semibold text-text-primary"
                  >
                    {t("settings.eb.step2")}
                  </label>
                  {redirectFixed ? (
                    <div className="flex items-stretch gap-2">
                      <span
                        className="flex h-10 min-w-0 flex-1 items-center truncate rounded-pill border border-border bg-bg-elevated px-3.5 font-mono text-[13px] text-text-muted"
                        title={fullAddress}
                      >
                        {fullAddress}
                      </span>
                      {copyButton}
                    </div>
                  ) : (
                    <>
                      {/* THE REQUIREMENT IS IN THE FORM. The beginning is a field; the tail is a
                      muted, non-editable box inside the same pill; the copy button is what step 2
                      actually is — putting this address at the other end. */}
                      <div className="flex items-stretch gap-2">
                        <div className="flex min-w-0 flex-1 items-stretch overflow-hidden rounded-pill border border-border bg-bg-surface focus-within:border-accent focus-within:shadow-ring">
                          <input
                            id="eb-redirect-origin"
                            type="url"
                            value={effectiveOrigin}
                            onChange={(e) => setOrigin(e.target.value)}
                            placeholder={EXAMPLE_ORIGIN}
                            autoComplete="off"
                            spellCheck={false}
                            className="h-10 min-w-0 flex-1 bg-transparent px-3.5 font-mono text-[13px] text-text-primary placeholder:text-muted-foreground/50 focus:outline-none"
                          />
                          <span
                            aria-hidden="true"
                            className="flex flex-none items-center border-l border-border bg-bg-elevated px-3 font-mono text-[13px] text-text-muted"
                          >
                            {CALLBACK_PATH}
                          </span>
                        </div>
                        {copyButton}
                      </div>
                      <p className="text-[11.5px] leading-[1.45] text-text-muted">
                        {t("settings.eb.redirectHint")}
                      </p>
                      {addressCaveat}
                    </>
                  )}
                </div>
              </li>

              <li className="flex gap-4 p-5">
                <StepNumber n={3} />
                <div className="min-w-0 flex-1 space-y-1.5">
                  <p className="text-[13px] font-semibold text-text-primary">
                    {t("settings.eb.step3")}
                  </p>
                  {config.enable_banking_cert_uploaded ? (
                    /* A CERTIFICATE THAT IS THERE IS A LINE, NOT A DROP ZONE. Her reason for this
                       whole direction: "een leeg sleepvak onder een geüpload certificaat is de
                       grootste dode ruimte van het huidige scherm." */
                    <div className="flex items-center justify-between gap-3 rounded-pill border border-border bg-bg-surface px-3.5 py-2">
                      <span className="flex min-w-0 items-center gap-2 text-[13px] text-text-primary">
                        <Check size={14} className="flex-none text-income" aria-hidden="true" />
                        <span className="truncate font-mono text-[13px]">{certName}</span>
                      </span>
                      <button
                        type="button"
                        onClick={() => fileInput.current?.click()}
                        className={cn(
                          "text-[13px] text-text-secondary underline decoration-border-strong underline-offset-[3px] hover:text-text-primary",
                          uploadCert.isPending && "is-waiting",
                        )}
                      >
                        {t("settings.eb.certReplace")}
                      </button>
                    </div>
                  ) : (
                    <label
                      htmlFor="eb-cert-file"
                      className={cn(
                        "flex cursor-pointer items-center gap-3 rounded-pill border border-dashed border-border-strong bg-bg-surface py-2 pl-3.5 pr-2 transition-colors hover:bg-bg-elevated",
                        /* HER RULE, panel 9: "een draaiende schijf komt in dit product nergens
                           voor." The mark stays put and the FIELD waits. */
                        uploadCert.isPending && "is-waiting",
                      )}
                    >
                      <span className="grid h-6 w-6 flex-none place-items-center rounded-input bg-bg-elevated text-text-muted">
                        <FileText size={13} aria-hidden="true" />
                      </span>
                      <span className="min-w-0 flex-1 text-[13px] text-text-secondary">
                        {uploadCert.isPending
                          ? t("settings.eb.uploading")
                          : t("settings.eb.certDropHint")}
                      </span>
                      <span className="btn-ghost pointer-events-none text-xs">
                        {t("settings.eb.certChoose")}
                      </span>
                    </label>
                  )}
                  <p className="text-[11.5px] leading-[1.45] text-text-muted">
                    {t("settings.eb.certHint")}
                  </p>
                </div>
              </li>
            </ol>
          ) : (
            /* 2b — THE SAME THREE, AS TICKED LINES: a check in --c-income, the name, the value in
               mono, and ONE action per line. Fields and drop zone are gone; the screen is a
               confirmation, not a form. */
            <ol className="divide-y divide-border">
              <li className="flex items-center gap-4 px-5 py-3.5">
                <Check size={16} className="flex-none text-income" aria-hidden="true" />
                <span className="min-w-0 flex-1 text-[13px] font-medium text-text-primary">
                  {t("settings.eb.step1")}
                </span>
                <span className="font-mono text-[13px] text-text-muted">
                  {config.enable_banking_app_id}
                </span>
                <RowAction onClick={() => setEditing(true)}>
                  {t("settings.eb.appIdChange")}
                </RowAction>
              </li>
              <li className="px-5 py-3.5">
                <div className="flex items-center gap-4">
                  <Check size={16} className="flex-none text-income" aria-hidden="true" />
                  <span className="min-w-0 flex-1 text-[13px] font-medium text-text-primary">
                    {t("settings.eb.step2")}
                  </span>
                  <span
                    className="min-w-0 max-w-[45%] truncate font-mono text-[13px] text-text-muted"
                    title={fullAddress}
                  >
                    {fullAddress}
                  </span>
                  <RowAction onClick={copyAddress}>
                    {copied ? t("settings.eb.copied") : t("settings.eb.copyAddress")}
                  </RowAction>
                </div>
                {addressCaveat ? <div className="mt-2 pl-8">{addressCaveat}</div> : null}
              </li>
              <li className="flex items-center gap-4 px-5 py-3.5">
                <Check size={16} className="flex-none text-income" aria-hidden="true" />
                <span className="min-w-0 flex-1 text-[13px] font-medium text-text-primary">
                  {t("settings.eb.step3Short")}
                </span>
                <span className="font-mono text-[13px] text-text-muted">{certName}</span>
                <RowAction
                  onClick={() => fileInput.current?.click()}
                  waiting={uploadCert.isPending}
                >
                  {t("settings.eb.certReplace")}
                </RowAction>
              </li>
            </ol>
          )}
          {certInput}
        </section>

        {/* THE BAND — four outcomes, no toast. The test's result is a finding about the
          configuration and stays. ONE ROW: on the left the question and its one line until there
          is a verdict, and then the verdict IN THE QUESTION'S PLACE — her 2b draws "De sleutel
          werkt" where "Horen 1 en 3 bij elkaar?" stood, not under it; on the right the button,
          which asks the first time and asks again after. She wrote 26px for the verdict; 26 is
          not on her own R23 ladder, and 23 is the rung one step under the uitwerking's 30, which
          is what "one step smaller than the other blocks" means in rungs. `SettingsWorking` carries the card and
          the alert role; the row is its control, because a verdict beside its button is the
          shape, and the block's own answer slot would stack them. */}
        <SettingsWorking
          role={keyTest.state === "failed" ? "alert" : undefined}
          control={
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div className="min-w-0 flex-1">
                {keyTest.state === "ok" ? (
                  <>
                    <p className="font-serif text-[23px] leading-[1.1] tracking-[-0.01em] text-income">
                      {t("settings.eb.keyTestOkTitle")}
                    </p>
                    <p className="mt-1 text-[11.5px] leading-[1.45] text-text-muted">
                      {t("settings.eb.keyTestOk", { banks: keyTest.banks })}
                    </p>
                  </>
                ) : keyTest.state === "failed" ? (
                  <div className="space-y-1.5">
                    <p className="flex items-start gap-2 text-[13px] font-semibold text-expense">
                      <AlertCircle size={14} className="mt-[2px] flex-none" aria-hidden="true" />
                      <span>
                        {keyTest.error instanceof ApiError &&
                        keyTest.error.code === "sync.key_rejected"
                          ? t("settings.eb.keyTestRejected", {
                              masked: config.enable_banking_app_id,
                            })
                          : t("settings.eb.keyTestFailed")}
                      </span>
                    </p>
                    {/* The provider's own words in mono, then the help for the code — the other
                        two thirds of the answer, under the sentence they belong to. */}
                    <div className="pl-[22px] text-[11.5px] leading-[1.45] text-text-muted">
                      <ProviderReason error={keyTest.error} />
                      <RequestId error={keyTest.error} />
                      <HelpForError error={keyTest.error} />
                    </div>
                  </div>
                ) : (
                  <>
                    <p className="text-[13px] font-semibold text-text-primary">
                      {t("settings.eb.keyTestTitle")}
                    </p>
                    <p className="mt-0.5 text-[11.5px] leading-[1.45] text-text-muted">
                      {t("settings.eb.keyTestHint")}
                    </p>
                  </>
                )}
              </div>
              <div className="flex flex-none items-center gap-3">
                {!canTest ? (
                  <span className="text-[11.5px] text-text-muted">
                    {t("settings.eb.keyTestNeeds")}
                  </span>
                ) : null}
                <button
                  type="button"
                  onClick={testKey}
                  disabled={keyTest.state === "busy" || !canTest}
                  className={cn(
                    "btn-ghost shrink-0 disabled:opacity-[var(--disabled-opacity)]",
                    keyTest.state === "busy" && "is-waiting",
                  )}
                >
                  {keyTest.state === "idle" || keyTest.state === "busy"
                    ? t("settings.eb.keyTest")
                    : t("settings.eb.keyTestAgain")}
                </button>
              </div>
            </div>
          }
        />

        {sessionsLeft > 0 && (
          /* A NEUTRAL LINE WITH A WARN DOT, her §3 — not a red band: nothing is broken, something
             is still standing on the previous key and will keep reading until its consent runs out. */
          <SettingsWorking>
            <p className="flex items-start gap-2 text-[13px] font-semibold text-text-primary">
              <span
                aria-hidden="true"
                className="mt-[6px] h-[6px] w-[6px] flex-none rounded-full bg-warn"
              />
              <span>{t("settings.eb.sessionsUnderPreviousAppId", { count: sessionsLeft })}</span>
            </p>
            <p className="mt-1 pl-[14px]">{t("settings.eb.sessionsUnderPreviousAppIdLine")}</p>
          </SettingsWorking>
        )}

        {msg && <Toast kind={msg.kind}>{msg.text}</Toast>}

        {showSteps ? (
          /* SAVE STANDS OUTSIDE THE CARDS — it commits the card above it, not the page. It covers
             the app-id and the address and nothing else; the certificate saved itself on the pick. */
          <div className="flex justify-end gap-2">
            {editing ? (
              <button
                type="button"
                onClick={() => {
                  setAppId(null);
                  setOrigin(null);
                  setEditing(false);
                }}
                className="btn-ghost text-sm"
              >
                {t("settings.eb.cancel")}
              </button>
            ) : null}
            <button
              onClick={save}
              disabled={!dirty || updateConfig.isPending}
              className={cn(
                "btn-primary w-full text-sm disabled:opacity-[var(--disabled-opacity)] sm:w-auto",
                updateConfig.isPending && "is-waiting",
              )}
            >
              {/* Rule B: no diskette on a settings button. */}
              {t("settings.save")}
            </button>
          </div>
        ) : null}
      </div>
    </SectionCard>
  );
}

/** The step's number in a ring — her 2a: 24px, the figure at 11.5/600 in muted ink. Also drawn
 *  by the SimpleFIN topic (#1795), which has the same three-step shape. */
export function StepNumber({ n }: { n: number }) {
  return (
    <span
      aria-hidden="true"
      className="mt-[2px] grid h-6 w-6 flex-none place-items-center rounded-full border border-border bg-bg-elevated text-[11.5px] font-semibold text-text-muted"
    >
      {n}
    </span>
  );
}

/** The one action a ticked line carries — a text link on the line, her 2b. */
export function RowAction({
  onClick,
  waiting,
  children,
}: {
  onClick: () => void;
  waiting?: boolean;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "flex-none text-[13px] text-text-secondary underline decoration-border-strong underline-offset-[3px] hover:text-text-primary",
        waiting && "is-waiting",
      )}
    >
      {children}
    </button>
  );
}
