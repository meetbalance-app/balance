"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { AlertCircle, Check, Eye, EyeOff } from "lucide-react";
import { ApiError, authApi, signedOutOnEndedSession } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useWaiting } from "@/hooks/use-waiting";
import { useAttemptSave } from "@/hooks/use-attempt-save";
import { useT } from "@/lib/i18n/context";
import { disableAppLock } from "@/lib/security/app-lock";
import {
  PanelFooter,
  PanelPrimaryButton,
  PanelSecondaryButton,
  PanelSection,
  PanelAttemptSummary,
  SidePanel,
} from "@/components/ui/side-panel";
import { stroke16 } from "@/lib/icon-stroke";

/**
 * Changing the password, as a PANEL — v3.5 componenten §3.
 *
 * It used to live in the account dropdown, and the delivery rejected that with three reasons
 * that are all checkable against what was there:
 *
 *  1. The form could not FIT. 252px held two fields where three belong — "repeat the new
 *     password" was simply missing — with no room for strength, requirements or an error.
 *  2. A dropdown closes on any click outside it. Right for navigation, wrong for a half-filled
 *     form: there was a Cancel button that could not mean anything, because leaving was free.
 *  3. The section head said CURRENT PASSWORD above BOTH fields, so the second one had only a
 *     placeholder for a label — and a placeholder disappears the moment you type.
 *
 * The server enforces a 12-character minimum (`MIN_PASSWORD_LENGTH`) and refuses a common, leaked
 * or obvious password (#2027), which it names after the save. The other two lines are therefore shown
 * as what they are — what the strength meter is reading — and not as requirements, because a
 * "requirement" you can save without is a lie the form tells about itself.
 *
 * Deliberate omission: her mock carries a "Forgot password?" link. This app is single-user and
 * self-hosted with no mail path — recovery is an operator action on the box — so the link would
 * have nowhere to go. A dead link is worse than an absent one. (The sign-in screen carries one only
 * where the hosting side runs a recovery page, `FORGOT_PASSWORD_URL`; this panel is signed in.)
 */

/** The status ramp, not the category ladder: weak → fair → strong is a state, not an identity. */
const RAMP = [
  { fill: "bg-expense", text: "text-expense" },
  { fill: "bg-warn", text: "text-warn" },
  { fill: "bg-income", text: "text-income" },
] as const;

const MIN_LENGTH = 12;
const MAX_LENGTH = 256;

function assess(password: string) {
  // In code points and without the spaces around it, as the server counts (#2049, #2114, #2166).
  const characters = Array.from(password.trim()).length;
  const long = characters >= MIN_LENGTH;
  const digitOrPunct = /[\d\p{P}\p{S}]/u.test(password);
  const bothCases = /\p{Ll}/u.test(password) && /\p{Lu}/u.test(password);
  // Four segments, three inputs: the fourth is earned by length beyond the minimum, so a long
  // passphrase without punctuation can still reach the top. Length is what actually buys
  // entropy; the character-class rules mostly buy predictable substitutions.
  const score =
    (long ? 1 : 0) + (digitOrPunct ? 1 : 0) + (bothCases ? 1 : 0) + (characters >= 16 ? 1 : 0);
  return { long, digitOrPunct, bothCases, score };
}

export function ChangePasswordPanel({ open, onClose }: { open: boolean; onClose: () => void }) {
  const t = useT();
  const [current, setCurrent] = useState("");
  const [code, setCode] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const [reveal, setReveal] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    if (open) return;
    setCurrent("");
    setCode("");
    setNext("");
    setRepeat("");
    setReveal(false);
    setError(null);
    setSaved(false);
  }, [open]);

  const strength = useMemo(() => assess(next), [next]);
  /* Set on blur, cleared when the field empties — "traag om te komen, gretig om te gaan". Once
     the verdict stands it re-checks on every keystroke through `matches` below, so it leaves the
     instant the two agree. */
  const [repeatTouched, setRepeatTouched] = useState(false);
  const matches = repeat.length > 0 && repeat === next;
  /**
   * SAVE IS NEVER DISABLED ON VALIDITY — her `paneel.opslaanKnop.uitgeschakeldBijFouten = false`.
   * This was `disabled={!canSave}`, so someone whose two new passwords differed got a grey button
   * and no sentence: the panel knew exactly what was wrong and mimed it instead of saying it.
   * `busy` stays — a request in flight is not a refusal to explain.
   */
  const { failures, attempt, reset } = useAttemptSave();
  const waiting = useWaiting(busy);
  const currentRef = useRef<HTMLInputElement>(null);
  const codeRef = useRef<HTMLInputElement>(null);
  const nextRef = useRef<HTMLInputElement>(null);
  const repeatRef = useRef<HTMLInputElement>(null);
  const tone = strength.score <= 1 ? 0 : strength.score <= 3 ? 1 : 2;

  async function submit() {
    const ok = attempt([
      {
        ok: current.length > 0,
        message: t("auth.attemptCurrentRequired"),
        ref: currentRef,
      },
      { ok: /^\d{6,8}$/.test(code.trim()), message: t("auth.invalidCode"), ref: codeRef },
      { ok: strength.long, message: t("auth.attemptTooShort"), ref: nextRef },
      {
        ok: Array.from(next).length <= MAX_LENGTH,
        message: t("auth.passwordTooLong"),
        ref: nextRef,
      },
      { ok: matches, message: t("auth.attemptNoMatch"), ref: repeatRef },
    ]);
    if (!ok) return;
    setBusy(true);
    setError(null);
    try {
      await authApi.changePassword(current, code.trim(), next);
      // Every passkey went with the old password, this browser's too, so its app lock goes off.
      disableAppLock();
      reset();
      setSaved(true);
      onClose();
    } catch (err) {
      // An ended session is no wrong password or code (#2114, #2146): the sign-in screen takes over.
      if (signedOutOnEndedSession(err)) return;
      const status = err instanceof ApiError ? err.status : 0;
      const refusal = err instanceof ApiError ? err.code : undefined;
      // A code works once; the next attempt needs the next one.
      if (status === 401) setCode("");
      setError(
        refusal === "password.common"
          ? t("auth.passwordCommon")
          : refusal === "password.guessable"
            ? t("auth.passwordGuessable")
            : refusal === "password.short"
              ? t("auth.passwordShortWithoutSpaces")
              : status === 401
                ? t("auth.stepUpRefused")
                : status === 423
                  ? t("auth.accountLocked")
                  : status === 429
                    ? t("auth.tooManyAttempts")
                    : t("auth.genericError"),
      );
    } finally {
      setBusy(false);
    }
  }

  const requirements: Array<{ met: boolean; text: string }> = [
    { met: strength.long, text: t("auth.passwordReqLength", { count: MIN_LENGTH }) },
    { met: strength.digitOrPunct, text: t("auth.passwordReqDigit") },
    { met: strength.bothCases, text: t("auth.passwordReqCase") },
  ];

  const fieldClass =
    "w-full rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg px-[13px] py-[9px] text-[13px] text-text-primary outline-none transition-colors placeholder:text-text-muted focus:border-accent";

  return (
    <SidePanel
      open={open}
      onClose={onClose}
      eyebrow={t("header.account")}
      title={t("header.changePassword")}
      meta={t("auth.changePasswordConsequence")}
      closeDisabled={busy}
      // Category B, and the one where losing the form costs most: two password fields.
      // `closeDisabled` only covers the moment a save is in flight, not the typing before it.
      closeOnOutside={false}
      summary={<PanelAttemptSummary failures={failures} />}
      footer={
        <PanelFooter
          secondary={
            <PanelSecondaryButton onClick={onClose} disabled={busy}>
              {t("common.cancel")}
            </PanelSecondaryButton>
          }
          primary={
            <PanelPrimaryButton
              onClick={() => void submit()}
              disabled={busy}
              className={cn(waiting && "is-waiting")}
            >
              {t("auth.savePassword")}
            </PanelPrimaryButton>
          }
        />
      }
    >
      <PanelSection className="gap-[16px]">
        {/* 1 — current */}
        <div className="flex flex-col gap-[6px]">
          <label className="label-micro" htmlFor="pw-current">
            {t("auth.currentPassword")}
          </label>
          <input
            ref={currentRef}
            id="pw-current"
            type="password"
            autoComplete="current-password"
            value={current}
            onChange={(e) => setCurrent(e.target.value)}
            className={fieldClass}
          />
        </div>
        <div className="flex flex-col gap-[6px]">
          <label className="label-micro" htmlFor="pw-code">
            {t("auth.code")}
          </label>
          <input
            ref={codeRef}
            id="pw-code"
            type="text"
            inputMode="numeric"
            autoComplete="one-time-code"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            className={cn(fieldClass, "tabular")}
          />
        </div>

        {/* 2 — new, with the meter and what it is reading */}
        <div className="flex flex-col gap-[8px] border-t border-border-soft pt-[14px]">
          <label className="label-micro" htmlFor="pw-new">
            {t("auth.newPassword")}
          </label>
          <div className="relative">
            <input
              ref={nextRef}
              id="pw-new"
              type={reveal ? "text" : "password"}
              autoComplete="new-password"
              value={next}
              onChange={(e) => setNext(e.target.value)}
              className={cn(fieldClass, "pr-[38px]")}
            />
            <button
              type="button"
              onClick={() => setReveal((v) => !v)}
              title={reveal ? t("auth.hidePassword") : t("auth.showPassword")}
              aria-label={reveal ? t("auth.hidePassword") : t("auth.showPassword")}
              className={cn(
                "absolute right-[13px] top-1/2 grid h-5 w-5 -translate-y-1/2 place-items-center rounded-full transition-colors",
                reveal ? "text-accent" : "text-text-muted hover:text-text-primary",
              )}
            >
              {reveal ? (
                <EyeOff size={13} strokeWidth={stroke16(1.3)} />
              ) : (
                <Eye size={13} strokeWidth={stroke16(1.3)} />
              )}
            </button>
          </div>

          <div className="flex items-center gap-[9px]">
            <span className="flex flex-1 gap-[3px]">
              {[0, 1, 2, 3].map((i) => (
                <i
                  key={i}
                  className={cn(
                    "block h-1 flex-1 rounded-full",
                    i < strength.score ? RAMP[tone]!.fill : "bg-toggle-track-off",
                  )}
                />
              ))}
            </span>
            <span className={cn("flex-none text-[10.5px] font-semibold", RAMP[tone]!.text)}>
              {
                [t("auth.passwordWeak"), t("auth.passwordFair"), t("auth.passwordStrong")][
                  tone
                ] as string
              }
            </span>
          </div>

          <ul className="mt-[2px] flex flex-col gap-[5px]">
            {requirements.map((req) => (
              <li
                key={req.text}
                className="flex items-center gap-[7px] text-[11.5px] leading-[1.4]"
              >
                <span className="grid h-[13px] w-[13px] flex-none place-items-center">
                  {req.met ? (
                    <Check size={11} strokeWidth={1.8} className="text-income" />
                  ) : (
                    <i className="block h-[5px] w-[5px] rounded-full bg-text-muted" />
                  )}
                </span>
                <span className="text-text-secondary">{req.text}</span>
              </li>
            ))}
          </ul>
        </div>

        {/* 3 — repeat, the field that was missing entirely */}
        <div className="flex flex-col gap-[6px] border-t border-border-soft pt-[14px]">
          <label className="label-micro" htmlFor="pw-repeat">
            {t("auth.repeatNewPassword")}
          </label>
          <div className="relative">
            <input
              ref={repeatRef}
              id="pw-repeat"
              type={reveal ? "text" : "password"}
              autoComplete="new-password"
              value={repeat}
              onChange={(e) => {
                setRepeat(e.target.value);
                if (!e.target.value) setRepeatTouched(false);
              }}
              onBlur={() => setRepeatTouched(true)}
              className={cn(fieldClass, "pr-[38px]")}
            />
            {matches && (
              <span className="absolute right-[13px] top-1/2 grid h-5 w-5 -translate-y-1/2 place-items-center text-income">
                <Check size={13} strokeWidth={1.8} />
              </span>
            )}
          </div>
          {/* HER TWO FIELD RULES, both of which this row broke.
            1. THE SLOT IS ALWAYS THERE, 15px, empty or not. It rendered only once the field had
               a character, so typing the first one pushed everything below it down — a panel
               that jumps at the exact moment the reader is being told something is wrong. R10.
            2. SLOW TO ARRIVE, EAGER TO LEAVE. It judged on every keystroke, so "wachtwoorden
               verschillen" appeared on the first character of a field that could not possibly
               match yet — calling the reader wrong before they had finished. It now waits for
               blur, and only re-checks per keystroke once the verdict stands. */}
          <span
            role={repeatTouched && !matches ? "alert" : undefined}
            className={cn(
              "min-h-[15px] text-[11.5px]",
              !repeatTouched ? "text-text-muted" : matches ? "text-income" : "!text-danger",
            )}
          >
            {repeatTouched && repeat.length > 0
              ? matches
                ? t("auth.passwordsMatch")
                : t("auth.passwordsDiffer")
              : ""}
          </span>
        </div>

        {/* `--c-danger`, not the expense clay. Clay says money went OUT; brick says this cannot
          be saved. A failed password change is the second, and the first put a spending colour on
          a sentence about credentials. */}
        {error && (
          <p className="flex items-center gap-1.5 text-[11.5px] text-danger">
            <AlertCircle size={12} />
            {error}
          </p>
        )}
        {saved && (
          <p className="flex items-center gap-1.5 text-[11.5px] text-income">
            <Check size={12} />
            {t("header.changePasswordSaved")}
          </p>
        )}
      </PanelSection>
    </SidePanel>
  );
}
