"use client";

import { useState, type FormEvent } from "react";

import { useConfirm } from "@/components/ui/confirm-dialog";
import { AFTER_PAGE_HEAD, PageHead } from "@/components/ui/page-head";
import {
  useEraseWaitlistSignup,
  useSendLaunchMail,
  useWaitlist,
  useWaitlistLookup,
  useWaitlistUnsubscribes,
} from "@/hooks/use-api";
import { api, ApiError } from "@/lib/api";
import { useT } from "@/lib/i18n/context";
import type { WaitlistEntry, WaitlistLaunchResult, WaitlistLaunchWords } from "@/lib/types";
import { cn, formatDateTime, monthLabel } from "@/lib/utils";

const PAGE = 50;
const LANGUAGES = ["en", "nl", "de"] as const;
type Language = (typeof LANGUAGES)[number];
const LANGUAGE_KEYS: Record<Language, string> = {
  en: "waitlist.language.en",
  nl: "waitlist.language.nl",
  de: "waitlist.language.de",
};
const languageKey = (locale: string): string =>
  LANGUAGE_KEYS[locale as Language] ?? LANGUAGE_KEYS.en;
const EMPTY_WORDS: Record<Language, WaitlistLaunchWords> = {
  en: { subject: "", body: "" },
  nl: { subject: "", body: "" },
  de: { subject: "", body: "" },
};

/**
 * The owner's waitlist screen (#2080). Reached by its address alone — no menu leads here — and
 * only answered on the installation that runs the landing page; behind the login like every screen.
 *
 * EVERY READ OF THE ADDRESSES IS LOGGED on the server, one activity row per opening, search and
 * export, so the list is fetched when the page opens and when the owner asks: a search is sent on
 * submit, never per keystroke, and nothing refetches by itself.
 */
export function WaitlistPage() {
  const t = useT();
  const [draft, setDraft] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const list = useWaitlist(q, page, PAGE);

  if (list.error instanceof ApiError && list.error.status === 404) {
    return (
      <Shell>
        <p className="card px-[24px] py-[20px] text-[13px] text-text-secondary">
          {t("waitlist.notHere")}
        </p>
      </Shell>
    );
  }

  const data = list.data;
  const search = (event: FormEvent) => {
    event.preventDefault();
    setQ(draft.trim());
    setPage(1);
  };

  return (
    <Shell>
      <section className="card flex flex-col gap-3 px-[24px] py-[20px]">
        {data ? (
          <p className="text-[13px] tabular-nums text-text-primary" data-waitlist-counts>
            {[
              q ? null : t("waitlist.counts.confirmed", { count: data.total }),
              t("waitlist.counts.pending", { count: data.pending }),
              t("waitlist.counts.unsubscribed", { count: data.unsubscribed }),
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        ) : null}
        <form className="flex flex-wrap items-center gap-2" onSubmit={search} role="search">
          <input
            className="input-base h-9 min-w-[220px] flex-1 text-[13px]"
            type="search"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            aria-label={t("waitlist.searchLabel")}
            placeholder={t("waitlist.searchLabel")}
          />
          <button type="submit" className="btn-primary text-[13px]">
            {t("waitlist.searchButton")}
          </button>
          {q ? (
            <button
              type="button"
              className="btn-ghost text-[13px]"
              onClick={() => {
                setDraft("");
                setQ("");
                setPage(1);
              }}
            >
              {t("waitlist.clearSearch")}
            </button>
          ) : null}
          <a href={api.waitlist.exportUrl()} className="btn-ghost text-[13px]" download>
            {t("waitlist.export")}
          </a>
        </form>
      </section>

      {list.isError ? (
        <p role="alert" className="card px-[24px] py-[20px] text-[13px] text-danger">
          {t("waitlist.loadFailed")}
        </p>
      ) : !data ? (
        <div className="card h-48 animate-pulse" />
      ) : data.items.length === 0 ? (
        <p className="card px-[24px] py-[20px] text-[13px] text-text-secondary">
          {q ? t("waitlist.emptySearch", { q }) : t("waitlist.empty")}
        </p>
      ) : (
        <section className="card flex flex-col px-[24px] py-[8px]">
          <ul>
            {data.items.map((entry) => (
              <SignupRow key={entry.id} entry={entry} />
            ))}
          </ul>
          {data.total > PAGE ? (
            <div className="flex items-center justify-end gap-2 py-3 text-[13px] tabular-nums">
              <button
                type="button"
                className="btn-ghost text-[13px]"
                disabled={page === 1}
                onClick={() => setPage((p) => p - 1)}
              >
                {t("waitlist.previous")}
              </button>
              <span className="text-text-muted">
                {t("waitlist.pageOf", { page, pages: Math.ceil(data.total / PAGE) })}
              </span>
              <button
                type="button"
                className="btn-ghost text-[13px]"
                disabled={page * PAGE >= data.total}
                onClick={() => setPage((p) => p + 1)}
              >
                {t("waitlist.next")}
              </button>
            </div>
          ) : null}
        </section>
      )}

      <Unsubscribes />
      {data ? <LaunchMail mailed={data.launch_mailed} waiting={data.launch_waiting} /> : null}
    </Shell>
  );
}

function Shell({ children }: { children: React.ReactNode }) {
  const t = useT();
  return (
    <div className="mx-auto flex w-full max-w-[964px] flex-col">
      <PageHead title={t("waitlist.title")} sub={t("waitlist.lead")} />
      <div className={cn(AFTER_PAGE_HEAD, "flex flex-col gap-4")}>{children}</div>
    </div>
  );
}

function SignupRow({ entry }: { entry: WaitlistEntry }) {
  const t = useT();
  const confirm = useConfirm();
  const erase = useEraseWaitlistSignup();

  const onErase = async () => {
    const ok = await confirm({
      title: t("waitlist.eraseTitle"),
      detail: entry.email,
      message: t("waitlist.eraseMessage"),
      confirmLabel: t("waitlist.erase"),
      tone: "danger",
    });
    if (ok) erase.mutate(entry.id);
  };

  return (
    <li
      data-waitlist-row={entry.id}
      className="grid grid-cols-1 gap-1 border-b border-border-soft py-3 last:border-b-0 md:grid-cols-[minmax(0,1fr)_120px_170px_auto] md:items-center md:gap-4"
    >
      <span className="text-[13px] font-semibold text-text-primary [overflow-wrap:anywhere]">
        {entry.email}
      </span>
      <span className="text-[13px] text-text-secondary">{t(languageKey(entry.locale))}</span>
      <span className="text-[13px] tabular-nums text-text-muted">
        {formatDateTime(entry.confirmed_at)}
      </span>
      <span className="flex flex-col items-start gap-1 md:items-end">
        <button
          type="button"
          className="btn-ghost text-[13px]"
          disabled={erase.isPending}
          onClick={() => void onErase()}
        >
          {t("waitlist.erase")}
        </button>
        {erase.isError ? (
          <span role="alert" className="text-[11.5px] text-danger">
            {t("waitlist.eraseFailed")}
          </span>
        ) : null}
      </span>
    </li>
  );
}

function Unsubscribes() {
  const t = useT();
  const stats = useWaitlistUnsubscribes();
  const lookup = useWaitlistLookup();
  const [email, setEmail] = useState("");

  const ask = (event: FormEvent) => {
    event.preventDefault();
    if (email.trim()) lookup.mutate(email.trim());
  };

  return (
    <section className="card flex flex-col gap-3 px-[24px] py-[20px]">
      <h2 className="text-[17px] font-semibold text-text-primary">
        {t("waitlist.unsubscribes.title")}
      </h2>
      <p className="text-[13px] leading-[1.5] text-text-secondary">
        {t("waitlist.unsubscribes.lead")}
      </p>
      {stats.data && stats.data.months.length > 0 ? (
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-[13px] tabular-nums text-text-primary">
          {stats.data.months.map((m) => (
            <li key={m.month}>
              {t("waitlist.unsubscribes.month", {
                month: `${monthLabel(m.month, false)} ${m.month.slice(0, 4)}`,
                count: m.count,
              })}
            </li>
          ))}
        </ul>
      ) : stats.data ? (
        <p className="text-[13px] text-text-muted">{t("waitlist.unsubscribes.none")}</p>
      ) : null}
      <form className="flex flex-wrap items-center gap-2" onSubmit={ask}>
        <input
          className="input-base h-9 min-w-[220px] flex-1 text-[13px]"
          type="email"
          value={email}
          onChange={(e) => {
            setEmail(e.target.value);
            lookup.reset();
          }}
          aria-label={t("waitlist.lookup.label")}
          placeholder={t("waitlist.lookup.label")}
        />
        <button type="submit" className="btn-ghost text-[13px]" disabled={lookup.isPending}>
          {t("waitlist.lookup.button")}
        </button>
      </form>
      {lookup.data ? (
        <p role="status" className="text-[13px] text-text-primary">
          {lookup.data.unsubscribed && lookup.data.unsubscribed_at
            ? t("waitlist.lookup.yes", { date: formatDateTime(lookup.data.unsubscribed_at) })
            : t("waitlist.lookup.no")}
        </p>
      ) : lookup.isError ? (
        <p role="alert" className="text-[13px] text-danger">
          {t("waitlist.lookup.failed")}
        </p>
      ) : null}
    </section>
  );
}

function LaunchMail({ mailed, waiting }: { mailed: number; waiting: number }) {
  const t = useT();
  const confirm = useConfirm();
  const send = useSendLaunchMail();
  const [words, setWords] = useState(EMPTY_WORDS);
  const [result, setResult] = useState<WaitlistLaunchResult | null>(null);
  const complete = LANGUAGES.every((l) => words[l].subject.trim() && words[l].body.trim());

  const set = (language: Language, field: keyof WaitlistLaunchWords, value: string) =>
    setWords((current) => ({ ...current, [language]: { ...current[language], [field]: value } }));

  const onSend = async () => {
    const ok = await confirm({
      title: t("waitlist.launch.sendTitle"),
      message: t("waitlist.launch.sendMessage", { count: waiting }),
      confirmLabel: t("waitlist.launch.send", { count: waiting }),
    });
    if (!ok) return;
    setResult(null);
    send.mutate(words, { onSuccess: setResult });
  };

  const failure =
    send.error instanceof ApiError && send.error.status === 503
      ? t("waitlist.launch.noMailer")
      : send.isError
        ? t("waitlist.launch.failed")
        : null;

  return (
    <section className="card flex flex-col gap-3 px-[24px] py-[20px]">
      <h2 className="text-[17px] font-semibold text-text-primary">{t("waitlist.launch.title")}</h2>
      <p className="text-[13px] leading-[1.5] text-text-secondary">{t("waitlist.launch.lead")}</p>
      <p className="text-[13px] tabular-nums text-text-primary">
        {t("waitlist.launch.counts", { mailed, waiting })}
      </p>
      {LANGUAGES.map((language) => (
        <fieldset key={language} className="flex flex-col gap-2">
          <legend className="text-[13px] font-semibold text-text-primary">
            {t(LANGUAGE_KEYS[language])}
          </legend>
          <input
            className="input-base h-9 w-full text-[13px]"
            value={words[language].subject}
            maxLength={200}
            onChange={(e) => set(language, "subject", e.target.value)}
            aria-label={`${t("waitlist.launch.subject")} (${t(LANGUAGE_KEYS[language])})`}
            placeholder={t("waitlist.launch.subject")}
          />
          <textarea
            className="input-base min-h-[120px] w-full text-[13px]"
            value={words[language].body}
            onChange={(e) => set(language, "body", e.target.value)}
            aria-label={`${t("waitlist.launch.body")} (${t(LANGUAGE_KEYS[language])})`}
            placeholder={t("waitlist.launch.bodyHint")}
          />
        </fieldset>
      ))}
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          className="btn-primary text-[13px]"
          disabled={!complete || waiting === 0 || send.isPending}
          onClick={() => void onSend()}
        >
          {t("waitlist.launch.send", { count: waiting })}
        </button>
        {!complete ? (
          <span className="text-[11.5px] text-text-muted">{t("waitlist.launch.allLanguages")}</span>
        ) : null}
      </div>
      {result ? (
        <p role="status" className="text-[13px] tabular-nums text-text-primary">
          {t("waitlist.launch.result", {
            sent: result.sent,
            failed: result.failed,
            deferred: result.deferred,
            remaining: result.remaining,
          })}
        </p>
      ) : failure ? (
        <p role="alert" className="text-[13px] text-danger">
          {failure}
        </p>
      ) : null}
    </section>
  );
}
