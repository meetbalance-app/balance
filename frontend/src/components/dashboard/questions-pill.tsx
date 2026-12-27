"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { CategoryCommandPicker } from "@/components/dashboard/category-command-picker";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  useAnswerQuestion,
  useCategories,
  useCategoryName,
  useQuestions,
  useQuestionsStrip,
  useStartRound,
  useStripSeen,
  useSyncStatus,
} from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import type { QuestionRead } from "@/lib/types";
import { formatMoney, formatPercent } from "@/lib/utils";

const pct = (share: number) => formatPercent(Math.round(share * 100));

// "After a short pause": a pointer crossing the month row on its way to the switch must not open
// a card over the board.
// The hover is "a tint lighter" (her brief; #3A3228 in light) and not the primary button's move to
// `--c-text-secondary`: that one lands the pill's cream text on a light ground in dark. The tint is
// mixed from the pill's own two tokens, so each theme gets its own and no hex is added.
const HOVER_DELAY_MS = 300;

/**
 * The questions pill in the month row — the designer's brief of 23 September 2026 (6a/6b), the
 * owner's decision: the strip above the board with its black button, its cross and its full-width
 * line is gone.
 *
 * AT REST a 36px pill in the theme's ink, a ring with today's share and "{n} questions to
 * answer" — questions, which is what it counts; it said transactions over them until #1586 — in
 * every mode alike because the month row does not change with the mode. It is drawn
 * while the strip endpoint says there is a round to begin or to resume, and at no other moment:
 * never during the first sync, and never with zero open questions.
 *
 * OPEN (hover after a pause, or click) a 320px card under it: today's share large and the goal
 * small, "→ 74% after 20 questions" — the owner's decision of 2 October 2026 (#1892): the goal stood
 * large and a tester read it as where he stood — no sentence under them (her A2 of 5 October 2026:
 * it said the same again), a bar inked to the share, the real first question with its proposed
 * categories, and "Do all {n} →", which opens the question screen as "Start" did.
 *
 * There is no cross any more: "wie niet wil, kijkt er niet naar". A finished round is marked
 * seen at once, because its closing line no longer has a place to stand.
 */
export function QuestionsPill() {
  const t = useT();
  const router = useRouter();
  const sync = useSyncStatus();
  const firstSync = !!sync.data?.is_syncing && !sync.data?.last_success_at;
  const strip = useQuestionsStrip(!firstSync);
  const [open, setOpen] = useState(false);
  const overview = useQuestions(open);
  const startRound = useStartRound();
  const seen = useStripSeen();
  const marked = useRef(false);
  const hover = useRef<number | null>(null);

  const state = strip.data?.state ?? "none";
  useEffect(() => {
    if (state === "done" && !marked.current) {
      marked.current = true;
      seen.mutate(undefined, { onSuccess: () => void strip.refetch() });
    }
  }, [state, seen, strip]);
  useEffect(() => () => window.clearTimeout(hover.current ?? undefined), []);

  const active = state === "begin" || state === "resume";
  if (firstSync || !strip.data || !active || strip.data.questions < 1) return null;
  const { share, goal, questions: count } = strip.data;

  const openQuestions = () =>
    state === "begin"
      ? startRound.mutate(undefined, { onSuccess: () => router.push("/questions") })
      : router.push("/questions");

  // The first question of the round when one runs, the first ranked question otherwise — the
  // question screen's own order. A trip is a label and a card repayment a link (#1843), not a
  // category, so the card skips both. It skips a party nothing knows too while one with chips is
  // there: the card is for a question one click answers (her A1 of 5 October 2026).
  const round = overview.data?.round;
  const inRound = new Set(round && !round.finished ? round.ids : []);
  const pool = (overview.data?.questions ?? []).filter(
    (q) => q.kind !== "trip" && q.kind !== "card_payment",
  );
  const asked = inRound.size ? pool.filter((q) => inRound.has(q.id)) : pool;
  const first = asked.find((q) => q.candidates.length > 0) ?? asked[0];

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          onMouseEnter={() => {
            hover.current = window.setTimeout(() => setOpen(true), HOVER_DELAY_MS);
          }}
          onMouseLeave={() => window.clearTimeout(hover.current ?? undefined)}
          className="inline-flex h-[36px] flex-none items-center gap-[9px] whitespace-nowrap rounded-full bg-[rgb(var(--pill-bg))] pl-[8px] pr-[16px] text-[13px] font-semibold text-[rgb(var(--pill-ink))] transition-colors duration-[var(--t-vinger)] hover:bg-[color-mix(in_srgb,rgb(var(--pill-bg))_88%,rgb(var(--pill-ink)))]"
        >
          <ShareRing share={share} />
          {t("questions.pill.label", { count })}
        </button>
      </PopoverTrigger>
      <PopoverContent
        bare
        align="end"
        sideOffset={10}
        onOpenAutoFocus={(e) => e.preventDefault()}
        className="flex w-[320px] flex-col gap-4 rounded-card border border-border-card bg-[rgb(var(--c-card-bg))] px-6 pb-5 pt-6 shadow-overlay"
      >
        <span className="label-micro -mb-2">{t("questions.pill.title")}</span>
        <div className="flex items-baseline gap-[10px]">
          <span className="num text-[52px] leading-none text-text-primary">{pct(share)}</span>
          <span className="text-[13px] text-text-muted">
            {t("questions.pill.goal", { goal: pct(goal), count })}
          </span>
        </div>
        {/* The bar follows the figure (her A2 of 5 October 2026): ink up to today's share, over the
            muted fill that runs on to the goal. */}
        <span className="relative block h-[6px] w-full overflow-hidden rounded-full bg-bg-elevated">
          <span
            className="absolute inset-y-0 left-0 bg-text-muted"
            style={{ width: `${Math.min(100, goal * 100)}%` }}
          />
          <span
            className="absolute inset-y-0 left-0 bg-text-primary"
            style={{ width: `${Math.min(100, share * 100)}%` }}
          />
        </span>
        {first ? <FirstQuestion key={first.id} question={first} /> : null}
        <button
          type="button"
          className="btn-primary h-[42px] w-full"
          disabled={startRound.isPending}
          onClick={openQuestions}
        >
          {t("questions.pill.doAll", { count })}
        </button>
      </PopoverContent>
    </Popover>
  );
}

/** 22px: the track at 28% of the pill's text colour, the fill in it, round ends. Her drawing's
 *  own geometry — a 36 box with r 13 and a 4 stroke, drawn at 22 — so the stroke is hers too. */
function ShareRing({ share }: { share: number }) {
  const r = 13;
  const length = 2 * Math.PI * r;
  const filled = Math.max(0, Math.min(1, share)) * length;
  return (
    <svg
      width="22"
      height="22"
      viewBox="0 0 36 36"
      aria-hidden="true"
      className="flex-none -rotate-90"
    >
      <circle
        cx="18"
        cy="18"
        r={r}
        fill="none"
        stroke="currentColor"
        strokeOpacity={0.28}
        strokeWidth="4"
      />
      <circle
        cx="18"
        cy="18"
        r={r}
        fill="none"
        stroke="currentColor"
        strokeWidth="4"
        strokeLinecap="round"
        strokeDasharray={`${filled} ${length}`}
      />
    </svg>
  );
}

/** The real first question: a tap on a chip answers it, and the next one takes its place. */
function FirstQuestion({ question: q }: { question: QuestionRead }) {
  const t = useT();
  const nameOf = useCategoryName();
  const categories = useCategories();
  const answer = useAnswerQuestion();
  const [picking, setPicking] = useState(false);
  const catName = (id: string) => nameOf(id, categories.data?.find((c) => c.id === id)?.name ?? id);
  const file = (categoryId: string) => answer.mutate({ id: q.id, rowIds: q.row_ids, categoryId });

  return (
    <div className="flex flex-col gap-[10px] border-t border-border-soft pt-4">
      <span className="label-micro">{t("questions.pill.firstQuestion")}</span>
      <div className="flex items-baseline justify-between gap-3">
        <span className="min-w-0 truncate text-[13px] font-semibold text-text-primary">
          {q.party}
        </span>
        {q.amount_total !== null ? (
          <span className="num flex-none whitespace-nowrap text-[17px] text-text-primary">
            {formatMoney(q.amount_total, q.currency ?? undefined)}
          </span>
        ) : null}
      </div>
      {picking ? (
        <div className="rounded-input border border-border-soft">
          <CategoryCommandPicker
            categories={categories.data ?? []}
            onPick={(id) => {
              setPicking(false);
              file(id);
            }}
            onClose={() => setPicking(false)}
            suggestedId={q.candidates[0]}
          />
        </div>
      ) : (
        <div className="flex flex-wrap gap-[6px]">
          {q.candidates.map((id) => (
            <button
              key={id}
              type="button"
              className="rounded-full border border-border px-[10px] py-[5px] text-[13px] leading-none text-text-primary hover:border-border-strong disabled:opacity-60"
              disabled={answer.isPending}
              onClick={() => file(id)}
            >
              {catName(id)}
            </button>
          ))}
          <button
            type="button"
            className="rounded-full border border-border px-[10px] py-[5px] text-[13px] leading-none text-text-muted hover:border-border-strong disabled:opacity-60"
            disabled={answer.isPending}
            onClick={() => setPicking(true)}
          >
            {t("questions.pill.somethingElse")}
          </button>
        </div>
      )}
    </div>
  );
}
