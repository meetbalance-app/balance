"use client";

/**
 * Her `Terugkerend versturen` — `BOUWERSCHERM.md` §24 and `tekeningen/Balance - terugkerend
 * versturen.dc.html`: one 480px dialog per report, in two states.
 *
 * SETTING IT UP: how often (three chips), on which day (the 1st · the 5th · the last day, in the
 * morning), the window that goes along — a READ-ONLY line, "de periode loopt mee en is geen
 * keuze" — the recipients as chips with one input to add an address, what they get, and her box
 * about figures that have not arrived yet. `Annuleren · Inschakelen`.
 *
 * ON: the next send and its window, how many went out and when the last did, who it goes to,
 * one line per send with `Bekijken` opening the version the recipients got, her sentence about
 * those versions outliving the ninety days, and `Stoppen · Wijzigen · Klaar`. Stopping asks
 * nothing and gives the pill `Zending gestopt · Ongedaan maken`.
 *
 * ONE SCHEDULE PER REPORT, and a report is the saved one: a sheet that is not yet a report cannot
 * carry a schedule (the backend joins on the template), so that state says so with her rule box
 * and the way forward, and nothing else.
 *
 * WHAT IS NOT HERE, AND WHY. Her `Leeslink` chip: the share link is retired (§15, the owner's
 * decision), so `PDF als bijlage` stands as a fact rather than as one chip of two. Her `vaste
 * periode` box: a report in this app stores no period of its own — the window is chosen per render
 * — so there is nothing to convert. A `stuur een proef` button: her dialog has none.
 */

import { useMemo, useState } from "react";

import { DialogShell, DialogHead, DialogBody, DialogFoot } from "@/components/ui/dialog-shell";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useUndoToast } from "@/components/ui/undo-toast";
import {
  useCreateReportSubscription,
  useReportSubscriptionDispatches,
  useReportSubscriptions,
  useUpdateReportSubscription,
} from "@/hooks/use-api";
import { useI18n, useT } from "@/lib/i18n/context";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { api } from "@/lib/api";
import type { ReportPeriodStrategy, ReportSubscriptionRecord } from "@/lib/types";
import { carriesMonthName, cn, parseIsoDate } from "@/lib/utils";

import { ChipRow } from "./inspector-controls";
import { scheduleWindowLabel } from "./schedule-window";

const RHYTHMS: ReportPeriodStrategy[] = ["previous_month", "previous_quarter", "previous_year"];
/** Her three days. "De laatste dag" is stored as 31; the dispatcher clamps it to the month. */
const DAYS = [1, 5, 31] as const;
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function dayLong(iso: string | null): string {
  if (!iso) return "";
  return new Intl.DateTimeFormat(getActiveBcp47(), { day: "numeric", month: "long" }).format(
    parseIsoDate(iso.slice(0, 10)),
  );
}

function dayShort(iso: string): string {
  const locale = getActiveBcp47();
  const day = parseIsoDate(iso.slice(0, 10));
  const short = new Intl.DateTimeFormat(locale, { day: "numeric", month: "short" }).format(day);
  /* R13: never a numeric month. Five locales answer `short` with digits (cs, sk, fi, bg, lt —
     "13. 8", "08-13"); the long form names the month in all twenty-two. The same check
     `formatDate` makes. Measured 13 September (rang1 row 27). */
  const named = carriesMonthName(short)
    ? short
    : new Intl.DateTimeFormat(locale, { day: "numeric", month: "long" }).format(day);
  return named.replace(/\.$/, "");
}

interface ReportScheduleDialogProps {
  open: boolean;
  onClose: () => void;
  /** The SAVED report's id — null for a sheet that is not a report yet. */
  templateId: string | null;
  templateName: string;
  /** Her way forward for an unsaved sheet: save it as a new report, then come back here. */
  onSaveFirst?: () => void;
}

/**
 * MOUNTED PER OPENING. The form's state is read off the schedule as it stands when the dialog
 * opens, in the initialisers; closing unmounts it, so nothing typed for one report follows the
 * next and no effect has to reset anything.
 */
export function ReportScheduleDialog(props: ReportScheduleDialogProps) {
  const subscriptions = useReportSubscriptions();
  const schedule = useMemo(
    () =>
      props.templateId
        ? ((subscriptions.data ?? []).find((row) => row.template_id === props.templateId) ?? null)
        : null,
    [subscriptions.data, props.templateId],
  );
  if (!props.open) return null;
  return <ScheduleDialog {...props} schedule={schedule} />;
}

function ScheduleDialog({
  onClose,
  templateId,
  templateName,
  onSaveFirst,
  schedule,
}: ReportScheduleDialogProps & { schedule: ReportSubscriptionRecord | null }) {
  const t = useT();
  /* THE MAIL IS WRITTEN IN THE READER'S LANGUAGE, and the reader is the one at this keyboard: the
     old panel had a `locale` text field, which her dialog does not, so the active locale goes
     along instead. */
  const { locale } = useI18n();
  const showUndo = useUndoToast();
  const create = useCreateReportSubscription();
  const update = useUpdateReportSubscription();

  /* `editing` is the form on top of an existing schedule — her `Wijzigen`. A stopped schedule
     opens in the form too, prefilled, so `Inschakelen` is one press. */
  const [editing, setEditing] = useState(false);
  const [rhythm, setRhythm] = useState<ReportPeriodStrategy>(
    () => (schedule?.period_strategy as ReportPeriodStrategy | undefined) ?? "previous_month",
  );
  const [day, setDay] = useState<number>(() => schedule?.day_of_month ?? 1);
  const [recipients, setRecipients] = useState<string[]>(() => schedule?.recipients ?? []);
  const [draft, setDraft] = useState("");
  const [draftError, setDraftError] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const busy = create.isPending || update.isPending;
  const showForm = !schedule || !schedule.is_active || editing;

  function addDraft(): boolean {
    const address = draft.trim().toLowerCase();
    if (!address) return true;
    if (!EMAIL.test(address)) {
      setDraftError(true);
      return false;
    }
    if (!recipients.includes(address)) setRecipients([...recipients, address]);
    setDraft("");
    setDraftError(false);
    return true;
  }

  async function enable() {
    if (!templateId) return;
    if (!addDraft()) return;
    const list =
      draft.trim() && EMAIL.test(draft.trim().toLowerCase())
        ? [...recipients, draft.trim().toLowerCase()]
        : recipients;
    if (list.length === 0) return;
    setError(null);
    try {
      if (schedule) {
        await update.mutateAsync({
          subscriptionId: schedule.id,
          body: {
            period_strategy: rhythm,
            day_of_month: day,
            recipients: list,
            report_format: "pdf",
            locale,
            is_active: true,
          },
        });
      } else {
        await create.mutateAsync({
          name: templateName,
          template_id: templateId,
          report_format: "pdf",
          period_strategy: rhythm,
          day_of_month: day,
          recipients: list,
          locale,
          is_active: true,
        });
      }
      setEditing(false);
    } catch (err) {
      // The reader gets the translated sentence; the diagnostic stays for whoever has to fix it.
      console.error("report scheduleSaveError", err);
      setError(t("reports.builderUi.schedule.saveError"));
    }
  }

  async function stop(current: ReportSubscriptionRecord) {
    setError(null);
    try {
      await update.mutateAsync({ subscriptionId: current.id, body: { is_active: false } });
      onClose();
      showUndo({
        message: t("reports.builderUi.schedule.stopped"),
        onUndo: () => update.mutate({ subscriptionId: current.id, body: { is_active: true } }),
      });
    } catch (err) {
      console.error("report scheduleStopError", err);
      setError(t("reports.builderUi.schedule.saveError"));
    }
  }

  return (
    <DialogShell
      ariaLabel={t("reports.builderUi.bar.recurring")}
      size="form"
      closeOnBackdrop={false}
      onClose={() => {
        if (!busy) onClose();
      }}
    >
      <DialogHead>
        {/* HER TITLE IS NEWSREADER 19 — the dialog rung of the ladder. */}
        <h3 className="font-serif text-[19px] leading-tight text-text-primary">
          {t("reports.builderUi.bar.recurring")}
        </h3>
        {showForm && templateId ? (
          <p className="mt-2 text-[11.5px] leading-[1.6] text-text-secondary">
            {t("reports.builderUi.schedule.lead")}
          </p>
        ) : null}
      </DialogHead>

      {!templateId ? (
        <>
          <DialogBody>
            <RuleBox
              title={t("reports.builderUi.schedule.unsavedTitle")}
              body={t("reports.builderUi.schedule.unsavedBody")}
              action={
                onSaveFirst
                  ? { label: t("reports.builderUi.schedule.saveFirst"), run: onSaveFirst }
                  : undefined
              }
            />
          </DialogBody>
          <DialogFoot>
            <button type="button" className="btn-ghost" onClick={onClose}>
              {t("common.cancel")}
            </button>
          </DialogFoot>
        </>
      ) : showForm ? (
        <>
          <DialogBody>
            <div data-schedule-form className="space-y-[18px]">
              <ChipRow
                label={t("reports.builderUi.schedule.howOften")}
                value={rhythm}
                options={RHYTHMS.map((value) => ({
                  value,
                  label: t(`reports.builderUi.schedule.rhythm.${value}` as never),
                }))}
                onPick={(next: string | number) => setRhythm(next as ReportPeriodStrategy)}
              />

              <label className="block">
                <span className="panel-field-label">
                  {t("reports.builderUi.schedule.whichDay")}
                </span>
                <Select value={String(day)} onValueChange={(value) => setDay(Number(value))}>
                  <SelectTrigger
                    data-schedule-day
                    className="mt-[6px] h-[33px] w-full bg-bg-surface text-[12.5px]"
                    aria-label={t("reports.builderUi.schedule.whichDay")}
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {DAYS.map((value) => (
                      <SelectItem key={value} value={String(value)}>
                        {t(`reports.builderUi.schedule.day.${value}` as never)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <span className="mt-[6px] block text-[10.5px] leading-[1.5] text-text-muted">
                  {t("reports.builderUi.schedule.morning")}
                </span>
              </label>

              {/* THE WINDOW IS NOT A CHOICE — a read-only line, her `readOnlyLine`, on the tint. */}
              <div>
                <span className="panel-field-label">
                  {t("reports.builderUi.schedule.windowLabel")}
                </span>
                <p
                  data-schedule-window
                  className="mt-[6px] rounded-[9px] border border-border-soft bg-bg-tint px-2.5 py-2 text-[12.5px] leading-[15px] text-text-primary"
                >
                  {t(`reports.builderUi.schedule.window.${rhythm}` as never)}
                </p>
                <p className="mt-[6px] text-[10.5px] leading-[1.5] text-text-muted">
                  {t(`reports.builderUi.schedule.windowNote.${rhythm}` as never)}
                </p>
              </div>

              <div>
                <span className="panel-field-label">{t("reports.builderUi.schedule.toWhom")}</span>
                {recipients.length > 0 ? (
                  <div data-schedule-recipients className="mt-[6px] flex flex-wrap gap-1.5">
                    {recipients.map((address) => (
                      <span
                        key={address}
                        data-recipient={address}
                        className="inline-flex items-center gap-1.5 rounded-full border border-border py-1 pl-1 pr-2 text-[11.5px] leading-[14px] text-text-primary"
                      >
                        <span
                          aria-hidden
                          className="flex h-5 w-5 flex-none items-center justify-center rounded-full bg-chrome text-[10.5px] font-medium text-on-chrome"
                        >
                          {address.slice(0, 1).toUpperCase()}
                        </span>
                        {address}
                        <button
                          type="button"
                          aria-label={t("reports.builderUi.schedule.removeRecipient", { address })}
                          onClick={() =>
                            setRecipients(recipients.filter((entry) => entry !== address))
                          }
                          className="ml-0.5 text-[12.5px] leading-none text-text-muted hover:text-text-primary"
                        >
                          ×
                        </button>
                      </span>
                    ))}
                  </div>
                ) : null}
                <input
                  data-schedule-add
                  type="email"
                  value={draft}
                  onChange={(event) => {
                    setDraft(event.target.value);
                    setDraftError(false);
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === "," || event.key === " ") {
                      event.preventDefault();
                      addDraft();
                    }
                  }}
                  /* NO CHIP ON BLUR. It read as a courtesy and it lost the click: typing an
                     address and pressing Inschakelen made the blur draw the chip row ABOVE this
                     field, the button moved down under the pointer between mousedown and mouseup,
                     and the click landed on nothing — measured by the e2e chain, 13 September
                     (chip drawn, no request). `enable()` reads the field itself, so an address
                     left typed is sent; Enter, comma and space still make it a chip. */
                  placeholder={t("reports.builderUi.schedule.addAddress")}
                  aria-invalid={draftError || undefined}
                  className={cn(
                    "mt-[6px] block w-full rounded-[9px] border bg-bg-surface px-2.5 py-2 text-[12.5px] leading-[15px] text-text-primary focus:outline-none focus:ring-2 focus:ring-focus-ring",
                    draftError ? "border-danger" : "border-border",
                  )}
                />
                {draftError ? (
                  <p className="mt-[6px] text-[10.5px] leading-[1.5] text-danger">
                    {t("reports.builderUi.schedule.addressInvalid")}
                  </p>
                ) : null}
              </div>

              <div>
                <span className="panel-field-label">
                  {t("reports.builderUi.schedule.whatTheyGet")}
                </span>
                <p className="mt-[6px] rounded-[9px] border border-border-soft bg-bg-tint px-2.5 py-2 text-[12.5px] leading-[15px] text-text-primary">
                  {t("reports.builderUi.schedule.pdfAttachment")}
                </p>
                <p className="mt-[6px] text-[10.5px] leading-[1.5] text-text-muted">
                  {t("reports.builderUi.schedule.pdfNote")}
                </p>
              </div>

              <RuleBox
                title={t("reports.builderUi.schedule.lateTitle")}
                body={t("reports.builderUi.schedule.lateBody")}
              />

              {error ? <p className="text-[11.5px] text-danger">{error}</p> : null}
            </div>
          </DialogBody>
          <DialogFoot>
            <button
              type="button"
              className="btn-ghost"
              disabled={busy}
              onClick={() => (schedule?.is_active && editing ? setEditing(false) : onClose())}
            >
              {t("common.cancel")}
            </button>
            <button
              type="button"
              data-schedule-enable
              className="btn-primary"
              disabled={
                busy || (recipients.length === 0 && !EMAIL.test(draft.trim().toLowerCase()))
              }
              onClick={() => {
                void enable();
              }}
            >
              {schedule?.is_active ? t("common.save") : t("reports.builderUi.schedule.enable")}
            </button>
          </DialogFoot>
        </>
      ) : (
        <ScheduleOn
          schedule={schedule}
          onEdit={() => setEditing(true)}
          onStop={() => {
            void stop(schedule);
          }}
          onDone={onClose}
          busy={busy}
          error={error}
        />
      )}
    </DialogShell>
  );
}

/** Her `ruleBox`: a bold 11.5 line, a secondary sentence, and at most one small button. */
function RuleBox({
  title,
  body,
  action,
}: {
  title: string;
  body: string;
  action?: { label: string; run: () => void };
}) {
  return (
    <div className="rounded-[9px] border border-border bg-bg-tint px-[13px] py-3">
      <p className="text-[11.5px] font-semibold text-text-primary">{title}</p>
      <p className="mt-[3px] text-[11.5px] leading-[1.55] text-text-secondary">{body}</p>
      {action ? (
        <button
          type="button"
          onClick={action.run}
          className="mt-[10px] inline-block rounded-[9px] border border-border-strong bg-bg-surface px-[11px] py-1.5 text-[11.5px] font-semibold text-text-primary transition-colors hover:bg-ctl-bg-hover"
        >
          {action.label}
        </button>
      ) : null}
    </div>
  );
}

function ScheduleOn({
  schedule,
  onEdit,
  onStop,
  onDone,
  busy,
  error,
}: {
  schedule: ReportSubscriptionRecord;
  onEdit: () => void;
  onStop: () => void;
  onDone: () => void;
  busy: boolean;
  error: string | null;
}) {
  const t = useT();
  const history = useReportSubscriptionDispatches(schedule.id);
  const rows = history.data ?? [];
  const nextWindow =
    schedule.next_period_from && schedule.next_period_to
      ? scheduleWindowLabel(schedule.next_period_from, schedule.next_period_to, t)
      : null;

  return (
    <>
      <DialogBody>
        <div data-schedule-on>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-[7px] text-[12.5px] text-text-secondary">
            <dt className="text-text-muted">{t("reports.builderUi.schedule.next")}</dt>
            <dd data-schedule-next className="text-text-primary">
              {schedule.next_run_date
                ? `${dayLong(schedule.next_run_date)}, ${t("reports.builderUi.schedule.inTheMorning")}${nextWindow ? ` · ${nextWindow}` : ""}`
                : "—"}
            </dd>
            <dt className="text-text-muted">{t("reports.builderUi.schedule.sent")}</dt>
            <dd data-schedule-sent>
              {t("reports.builderUi.schedule.sentTimes", { count: schedule.sent_count })}
              {schedule.last_sent_at
                ? ` · ${t("reports.builderUi.schedule.lastOn", { date: dayLong(schedule.last_sent_at) })}`
                : ""}
            </dd>
            <dt className="text-text-muted">{t("reports.builderUi.schedule.to")}</dt>
            <dd data-schedule-to className="break-words">
              {schedule.recipients.join(", ")}
            </dd>
          </dl>

          {rows.length > 0 ? (
            <ul data-schedule-history className="mt-[18px]">
              {rows.map((row, index) => (
                <li
                  key={row.id}
                  data-dispatch={row.status}
                  className={cn(
                    "flex items-center justify-between gap-3 border-t border-border-soft",
                    index === 0 ? "pt-[10px]" : "mt-2 pt-2",
                  )}
                >
                  <span className="text-[11.5px] text-text-secondary">
                    {dayShort(row.sent_at)} ·{" "}
                    {scheduleWindowLabel(row.period_from, row.period_to, t)}
                    {row.status === "sent"
                      ? row.pages != null
                        ? ` · ${t("reports.builderUi.templatePages", { count: row.pages })}`
                        : ""
                      : ` · ${t("reports.builderUi.schedule.notSent")}`}
                  </span>
                  {row.archive_id ? (
                    <button
                      type="button"
                      data-dispatch-open
                      onClick={() =>
                        window.open(
                          api.reports.archiveOpenUrl(row.archive_id!),
                          "_blank",
                          "noopener",
                        )
                      }
                      className="rounded-[6px] border border-border bg-bg-surface px-2.5 py-[5px] text-[11.5px] text-text-primary transition-colors hover:border-border-strong"
                    >
                      {t("reports.builderUi.schedule.view")}
                    </button>
                  ) : null}
                </li>
              ))}
            </ul>
          ) : null}

          <p className="mt-4 text-[11.5px] leading-[1.6] text-text-muted">
            {t("reports.builderUi.schedule.versionsKept")}
          </p>
          {error ? <p className="mt-2 text-[11.5px] text-danger">{error}</p> : null}
        </div>
      </DialogBody>
      <DialogFoot className="justify-between">
        <button
          type="button"
          data-schedule-stop
          onClick={onStop}
          disabled={busy}
          className="text-[12.5px] text-danger hover:underline"
        >
          {t("reports.builderUi.schedule.stop")}
        </button>
        <div className="flex gap-[9px]">
          <button type="button" className="btn-ghost" onClick={onEdit} disabled={busy}>
            {t("reports.builderUi.schedule.change")}
          </button>
          <button type="button" className="btn-primary" onClick={onDone}>
            {t("common.done")}
          </button>
        </div>
      </DialogFoot>
    </>
  );
}
