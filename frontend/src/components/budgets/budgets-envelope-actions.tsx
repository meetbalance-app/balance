"use client";

import { useMemo, useState } from "react";

import { CategoryPickerButton, FIELD_TRIGGER } from "@/components/dashboard/category-picker";
import {
  useAdjustEnvelopeBudget,
  useAllocateEnvelopeBudget,
  useBudgetEnvelopes,
  useCategories,
  useCategoryName,
  useDeleteCategory,
  useMoveEnvelopeBudget,
  useReorderCategories,
  useUpdateCategory,
} from "@/hooks/use-api";
import { cn, formatEur } from "@/lib/utils";
import { useWorksThrough } from "@/components/budgets/budgets-works-through";
import { refusalKey } from "@/components/budgets/budgets-refusal";
import { useT } from "@/lib/i18n/context";
import { useUndoToast } from "@/components/ui/undo-toast";
import { useConfirm } from "@/components/ui/confirm-dialog";
import type { BudgetEnvelopeBoard, CategoryRead } from "@/lib/types";
import { formatNumberInput, parseMoney } from "@/lib/money-input";
import { getBaseCurrency } from "@/lib/installation-region";
import { amountOf, minorOf } from "@/lib/money";
import { getActiveBcp47 } from "@/lib/i18n/runtime";

type Row = BudgetEnvelopeBoard["items"][number];
/** Which panel is open above the row, if any. */
type Panel = "move" | "rename" | "group" | null;

/** Her `Van ▾` / `Naar ▾` carry one entry that is not an envelope. */
const POOL = "__pool__";

/**
 * Her §7 action row: *Move money · Rename · To another group · Put aside · Delete*, text buttons
 * with dots between them, and the three that need one open a panel ABOVE the row.
 *
 * WHY DELETE IS AN UNDO BAR AND NOT HER DIALOG. Her line reads "Verwijderen (gevaar-tekst; dialoog,
 * want de geschiedenis gaat mee — R14)", and the premise is what does not hold here: deleting a
 * category in Balance is a SOFT archive server-side (`is_archived = true`), so every transaction,
 * budget, envelope and rollover survives it untouched. R14's own preference then applies — do it,
 * and let it be taken back — and `categories-section.tsx` settled the same question the same way.
 *
 * THE ONE EXCEPTION IS AN ENVELOPE THAT HOLDS MONEY (#1257, the owner's decision of 20 September
 * 2026, adopting her answer that names this row). What it holds goes back to Ready to assign, so it
 * gets her archive dialog with the balance line first, and the pill names the amount — the same
 * dialog and keys as Settings, and still no danger tone, because nothing is lost.
 *
 * THE GROUP PICKER OFFERS ONLY GROUPS THE MOVE CAN LAND IN. One budget per branch: an envelope
 * carrying money cannot move under a group that carries money of its own, and the server refuses it
 * with a 422. Offering such a group would be a door onto that error, so the list is filtered to
 * top-level categories with no budget — plus *No group*, which is where an envelope with no group
 * already stands in her list.
 *
 * MOVE MONEY IS THREE HANDLINGS BEHIND ONE FORM, and which one it is comes from the two pickers:
 * Ready to assign → envelope is an `allocate`, envelope → Ready to assign is a negative `adjust`,
 * and envelope → envelope is the `move` that writes both sides under one id. A red envelope opens
 * it pre-filled the way she drew it — from Ready to assign, for exactly the shortfall, into this
 * envelope — so the commonest repair is one press away without being done unasked.
 */
export function BudgetsEnvelopeActions({
  row,
  name,
  monthKey,
}: {
  row: Row;
  name: string;
  monthKey: string;
}) {
  const t = useT();
  const catName = useCategoryName();
  const showUndo = useUndoToast();
  /* A CHANGE TO A MONTH THAT HAS BEEN SAYS HOW FAR IT REACHES — her §9, point 4, in the pill.
     Only the money action below carries it: renaming or regrouping an envelope is not scoped to
     a month at all, so a clause about later months would be answering a question nobody asked. */
  const worksThrough = useWorksThrough(monthKey);
  const board = useBudgetEnvelopes(monthKey);
  const categories = useCategories();
  const update = useUpdateCategory();
  const remove = useDeleteCategory();
  const confirm = useConfirm();
  const allocate = useAllocateEnvelopeBudget();
  const adjust = useAdjustEnvelopeBudget();
  const move = useMoveEnvelopeBudget();
  const reorder = useReorderCategories();

  const shortfall =
    row.available_amount !== null && row.available_amount < -0.005 ? -row.available_amount : 0;
  const [panel, setPanel] = useState<Panel>(null);
  const [from, setFrom] = useState(shortfall > 0 ? POOL : row.category_id);
  const [to, setTo] = useState(shortfall > 0 ? row.category_id : "");
  const [amount, setAmount] = useState(
    shortfall > 0 ? formatNumberInput(onBaseGrid(shortfall)) : "",
  );
  const [rename, setRename] = useState(name);
  const [problem, setProblem] = useState<string | null>(null);

  /* MEMOISED because `?? []` builds a new array every render, and the neighbour list below reads
     it: without this the memo recomputes on every keystroke in the rename field. The lint rule that
     asks for it is right about the cause and understates the effect. */
  const items = useMemo(() => board.data?.items ?? [], [board.data?.items]);

  /* A CATEGORY BALANCE SHIPS KEEPS ITS NAME AND STAYS: her A6 of 25 September 2026, "ja, weg —
     Instellingen heeft gelijk" (#1359). Every screen shows a shipped category under its translated
     name, so a rename here wrote a name nobody would see, and Settings → Categories offers neither
     Rename nor Delete on one. The same flag, read the same way, so the two screens cannot part. */
  const shipped =
    categories.data?.find((candidate) => candidate.id === row.category_id)?.is_shipped ?? false;

  /* WHO THIS ENVELOPE CAN TRADE PLACES WITH: the rows under the same heading, in the order the
     board draws them. Not the whole board -- moving past a group boundary would file an envelope
     under a heading it does not belong to, which is her *To another group* wearing the wrong word. */
  const neighbours = useMemo(
    () => items.filter((candidate) => (candidate.parent_id ?? null) === (row.parent_id ?? null)),
    [items, row.parent_id],
  );
  const here = neighbours.findIndex((candidate) => candidate.category_id === row.category_id);
  const atTop = here <= 0;
  const atBottom = here < 0 || here >= neighbours.length - 1;

  /** Swap with the neighbour one step away, then send the WHOLE board in its new order. */
  async function shift(step: -1 | 1) {
    const target = here + step;
    if (here < 0 || target < 0 || target >= neighbours.length) return;
    const moved = [...neighbours];
    const [taken] = moved.splice(here, 1);
    if (!taken) return;
    moved.splice(target, 0, taken);

    /* THE WHOLE BOARD, in board order, with this group's rows replaced by their new sequence. The
       endpoint writes position-in-list, so sending only the group would renumber it from 0 and lift
       it above every other group. */
    const byGroup = moved.map((candidate) => candidate.category_id);
    let taken_from = 0;
    const order = items.map((candidate) =>
      (candidate.parent_id ?? null) === (row.parent_id ?? null)
        ? (byGroup[taken_from++] ?? candidate.category_id)
        : candidate.category_id,
    );

    setProblem(null);
    try {
      await reorder.mutateAsync(order);
    } catch {
      setProblem(t("budgets.act.failed"));
    }
  }
  const busy =
    update.isPending ||
    remove.isPending ||
    allocate.isPending ||
    adjust.isPending ||
    move.isPending ||
    reorder.isPending;

  /* TOP-LEVEL AND EMPTY-HANDED. A group that carries a budget of its own would make two levels of
     one branch claim the same euro, which is the 422 the server answers with. */
  const groups = useMemo(
    () =>
      (categories.data ?? [])
        .filter(
          (candidate) =>
            !candidate.parent_id &&
            !candidate.is_archived &&
            candidate.id !== row.category_id &&
            !(candidate.monthly_budget !== null && candidate.monthly_budget > 0),
        )
        .map((candidate) => ({ id: candidate.id, label: catName(candidate.id, candidate.name) })),
    [categories.data, catName, row.category_id],
  );
  /* HER GROUP PICKER (answer A2 of 24 September 2026) is the one category picker with only its
     upper layer; everything that is not one of the groups above is what it may not offer. */
  const notGroups = useMemo(
    () =>
      (categories.data ?? [])
        .filter((candidate) => !groups.some((group) => group.id === candidate.id))
        .map((candidate) => candidate.id),
    [categories.data, groups],
  );

  return (
    <div className="flex flex-col gap-[10px]">
      {panel === "move" && (
        <div className="flex flex-wrap items-end gap-[10px]">
          <Envelope
            label={t("budgets.act.from")}
            value={from}
            onChange={setFrom}
            rows={items}
            categories={categories.data ?? []}
          />
          <label className="min-w-0 flex-[0_1_110px]">
            <div className="label-micro mb-[7px]">{t("settingsEnvelopes.amount")}</div>
            <input
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
              inputMode="decimal"
              aria-label={t("settingsEnvelopes.amount")}
              className="input-base num h-10 w-full"
            />
          </label>
          <span aria-hidden className="pb-[10px] text-[13px] text-text-muted">
            &rarr;
          </span>
          <Envelope
            label={t("budgets.act.to")}
            value={to}
            onChange={setTo}
            rows={items}
            categories={categories.data ?? []}
          />
          <button
            type="button"
            disabled={busy}
            onClick={() => void moveMoney()}
            className={cn("btn-primary h-10 px-[18px] text-xs", busy && "is-waiting")}
          >
            {t("budgets.act.move")}
          </button>
        </div>
      )}
      {panel === "move" && (
        <p className="text-[11.5px] text-text-muted">
          {shortfall > 0
            ? t("budgets.act.moveSaidRed", { name, amount: formatEur(shortfall, "row") })
            : t("budgets.act.moveSaid")}
        </p>
      )}

      {panel === "rename" && (
        <div className="flex flex-wrap items-end gap-[10px]">
          <label className="min-w-0 flex-[1_1_220px]">
            <div className="label-micro mb-[7px]">{t("budgets.act.rename")}</div>
            <input
              value={rename}
              onChange={(event) => setRename(event.target.value)}
              aria-label={t("budgets.act.rename")}
              maxLength={100}
              className="input-base h-10 w-full"
            />
          </label>
          <button
            type="button"
            disabled={busy}
            onClick={() => void commitRename()}
            className={cn("btn-primary h-10 px-[18px] text-xs", busy && "is-waiting")}
          >
            {t("common.save")}
          </button>
        </div>
      )}

      {panel === "group" && (
        <label className="min-w-0 max-w-[320px]">
          <div className="label-micro mb-[7px]">{t("budgets.act.group")}</div>
          {/* "No group" is the row above the groups and chooses nothing; `moveToGroup` still reads
              that as POOL and sends null. */}
          <CategoryPickerButton
            categories={categories.data ?? []}
            value={row.parent_id ?? ""}
            onChange={(value) => void moveToGroup(value || POOL)}
            placeholder={t("budgets.act.noGroup")}
            levels="top"
            exclude={notGroups}
            creatable={false}
            noneLabel={t("budgets.act.noGroup")}
            ariaLabel={t("budgets.act.group")}
            className={FIELD_TRIGGER}
          />
        </label>
      )}

      <div className="flex flex-wrap items-center gap-x-[8px] gap-y-[4px] text-[11.5px]">
        <Action onClick={() => toggle("move")} busy={busy}>
          {t("budgets.act.moveMoney")}
        </Action>
        {!shipped && (
          <>
            <Dot />
            <Action onClick={() => toggle("rename")} busy={busy}>
              {t("budgets.act.rename")}
            </Action>
          </>
        )}
        <Dot />
        <Action onClick={() => toggle("group")} busy={busy}>
          {t("budgets.act.group")}
        </Action>
        {/* HER ROW, TWO ENTRIES LONGER — and in her grammar rather than a new control. The board
          needed a way to be reordered at all: auto-assign fills in board order until Ready to
          assign is gone, so that order IS the priority when the pot is short, and until 9 September
          it was the alphabet with nothing to change it with. A drag handle on every row is a
          shape she has not drawn; two text actions in the row she DID draw are not.

          THEY MOVE WITHIN THE GROUP, never across one. Moving past a group boundary would put an
          envelope under a heading it does not belong to, which is a different act wearing the same
          word — her *To another group* is the one for that. */}
        {neighbours.length > 1 && (
          <>
            <Dot />
            <Action onClick={() => void shift(-1)} busy={busy || atTop}>
              {t("budgets.act.moveUp")}
            </Action>
            <Dot />
            <Action onClick={() => void shift(1)} busy={busy || atBottom}>
              {t("budgets.act.moveDown")}
            </Action>
          </>
        )}
        <Dot />
        <Action onClick={() => void putAside()} busy={busy}>
          {t("budgets.hidden.action")}
        </Action>
        {!shipped && (
          <>
            <Dot />
            <Action onClick={() => void erase()} busy={busy}>
              {t("settings.delete")}
            </Action>
          </>
        )}
      </div>

      {problem && (
        <p role="alert" className="text-[11.5px] text-expense-text">
          {problem}
        </p>
      )}
    </div>
  );

  function toggle(next: Exclude<Panel, null>) {
    setProblem(null);
    setPanel((open) => (open === next ? null : next));
  }

  async function run(what: () => Promise<unknown>, after?: () => void): Promise<boolean> {
    if (busy) return false;
    setProblem(null);
    try {
      await what();
      after?.();
      return true;
    } catch (err) {
      refused(err);
      return false;
    }
  }

  function refused(err: unknown) {
    // The reader gets the translated sentence; the diagnostic stays for whoever has to fix it.
    console.error("[budgets] envelope action failed", err);
    setProblem(t(refusalKey(err) ?? "budgets.act.failed"));
  }

  /* AN UNDO'S REFUSAL IS SAID ON THE BAR, NOT ON THE ROW (#2227), with no Undo, as #1574 answers
     one: a move that empties this envelope takes it off the board, so this row may be gone. */
  function undoRefused(err: unknown) {
    console.error("[budgets] envelope undo failed", err);
    showUndo({ message: t(refusalKey(err) ?? "budgets.act.failed") });
  }

  async function commitRename() {
    const typed = rename.trim();
    // An empty name would leave a row with nothing to click, and the server takes it — so the
    // refusal is here, where it can say which field is empty.
    if (!typed || typed === name) return setPanel(null);
    const ok = await run(() => update.mutateAsync({ id: row.category_id, body: { name: typed } }));
    if (ok) {
      setPanel(null);
      showUndo({
        message: t("budgets.act.pillRenamed", { from: name, to: typed }),
        onUndo: () =>
          void update.mutateAsync({ id: row.category_id, body: { name } }).catch(undoRefused),
      });
    }
  }

  async function moveToGroup(value: string) {
    const parent_id = value === POOL ? null : value;
    if (parent_id === (row.parent_id ?? null)) return;
    const was = row.parent_id ?? null;
    const ok = await run(() => update.mutateAsync({ id: row.category_id, body: { parent_id } }));
    if (ok) {
      setPanel(null);
      showUndo({
        message: parent_id
          ? t("budgets.act.pillGrouped", {
              name,
              group: groups.find((g) => g.id === parent_id)?.label ?? parent_id,
            })
          : t("budgets.act.pillUngrouped", { name }),
        onUndo: () =>
          void update
            .mutateAsync({ id: row.category_id, body: { parent_id: was } })
            .catch(undoRefused),
      });
    }
  }

  async function putAside() {
    const ok = await run(() =>
      update.mutateAsync({ id: row.category_id, body: { is_hidden_from_budgets: true } }),
    );
    if (ok) {
      showUndo({
        /* A BALANCE LEAVES THE BOARD WITH IT, which is why this carries the reach clause and
           renaming does not. Her correction of 10 September: the test is whether money moves, not
           what the handling is called. An envelope put aside with nothing in it moves nothing, and
           the helper says so by reading the figure rather than the verb. */
        message: worksThrough(t("budgets.act.pillAside", { name }), row.available_amount),
        onUndo: () =>
          void update
            .mutateAsync({ id: row.category_id, body: { is_hidden_from_budgets: false } })
            .catch(undoRefused),
      });
    }
  }

  async function erase() {
    /* ONLY A BALANCE ABOVE ZERO GOES BACK, so only that one asks (#1257). A red envelope gives the
       pool nothing: Ready to assign is accounts minus what the envelopes hold minus what they
       overspent, so its row nets to nothing there, and "€ -30 goes back" would be false. */
    const available = row.available_amount;
    const holds = available !== null && Number.isFinite(available) && available > 0.005;
    if (holds) {
      const yes = await confirm({
        title: t("settings.categories.archiveTitle", { name }),
        detail: t("settings.categories.archiveBody"),
        message: t("settings.categories.archiveHolds", {
          name,
          amount: formatEur(available, "row"),
        }),
        confirmLabel: t("settings.categories.archiveConfirm"),
      });
      if (!yes) return;
    }
    const ok = await run(() => remove.mutateAsync(row.category_id));
    if (ok) {
      showUndo({
        /* Same rule, and hers names this one too: *"Hetzelfde voor verwijderen zodra dat een saldo
           vrijgeeft."* Deleting is a soft archive, so the row leaves the board and whatever it held
           leaves with it. */
        message: worksThrough(
          holds
            ? t("settings.categories.removedWithBalance", {
                name,
                amount: formatEur(available, "row"),
              })
            : t("budgets.act.pillDeleted", { name }),
          available,
        ),
        onUndo: () =>
          void update
            .mutateAsync({ id: row.category_id, body: { is_archived: false } })
            .catch(undoRefused),
      });
    }
  }

  async function moveMoney() {
    const parsed = parseMoney(amount, getActiveBcp47()) ?? Number.NaN;
    // A HALF CENT, not `> 0`: amounts are Float (ADR-0003), so a typed "0.001" is not a sum the
    // month can show and an exact comparison would let it through.
    if (!Number.isFinite(parsed) || parsed < 0.005) return setProblem(t("budgets.act.needsAmount"));
    if (!from || !to || from === to) return setProblem(t("budgets.act.needsTwo"));

    const label = (id: string) =>
      id === POOL
        ? t("settingsEnvelopes.readyToAssign")
        : catName(id, items.find((item) => item.category_id === id)?.category_name ?? id);
    const said = t("budgets.act.pillMoved", {
      amount: formatEur(parsed, "row"),
      from: label(from),
      to: label(to),
    });

    const ok = await run(() => handle(from, to, parsed));
    if (ok) {
      setPanel(null);
      showUndo({
        message: worksThrough(said, parsed),
        onUndo: () => void handle(to, from, parsed).catch(undoRefused),
      });
    }
  }

  /** The three handlings behind one form, chosen by which side is Ready to assign. */
  function handle(source: string, target: string, value: number): Promise<unknown> {
    if (source === POOL) {
      return allocate.mutateAsync({
        month_key: monthKey,
        category_id: target,
        amount: value,
        notes: null,
      });
    }
    if (target === POOL) {
      return adjust.mutateAsync({
        month_key: monthKey,
        category_id: source,
        amount: -value,
        notes: null,
      });
    }
    return move.mutateAsync({
      month_key: monthKey,
      from_category_id: source,
      to_category_id: target,
      amount: value,
      notes: null,
    });
  }
}

/**
 * One of her text buttons, and they are all the same ink — including the last one.
 *
 * DELETE USED TO BE COLOURED and she took the colour off herself on 9 September 2026, in the
 * same breath as the ruling that there is no dialog: *"Als er niets verloren gaat, moet de
 * gevaar-inkt er ook af. Rode inkt is een belofte dat dit onherstelbaar is; bij een zachte
 * archivering met een ongedaan-pil is die belofte onwaar, en dan is de inkt net zo'n valse
 * waarschuwing als de dialoog die we net weglaten."* The row keeps the other two halves of
 * that ruling: delete is last, and the undo pill sits under it. The dialog came back for one case
 * only, an envelope that holds money (#1257), and it carries no danger tone either.
 *
 * So there is no `danger` prop. It was removed rather than left unused at one call site,
 * because a prop that paints a promise the screen cannot keep is the thing she ruled out.
 */
function Action({
  onClick,
  busy,
  children,
}: {
  onClick: () => void;
  busy: boolean;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      disabled={busy}
      onClick={onClick}
      className={cn(
        "underline-offset-2 transition-colors hover:underline",
        "text-text-secondary hover:text-text-primary",
      )}
    >
      {children}
    </button>
  );
}

function Dot() {
  return (
    <span aria-hidden className="text-text-subtle">
      ·
    </span>
  );
}

/**
 * The month's envelopes in the one category picker, with Ready to assign as a block of its own at
 * the top — her answer A1 of 24 September 2026. It is a block and not an envelope, so the picker
 * draws it without a square or a count and never files it among the recents.
 */
function Envelope({
  label,
  value,
  onChange,
  rows,
  categories,
}: {
  label: string;
  value: string;
  onChange: (next: string) => void;
  rows: Row[];
  categories: CategoryRead[];
}) {
  const t = useT();
  const notEnvelopes = useMemo(() => {
    const envelopes = new Set(rows.map((item) => item.category_id));
    return categories.filter((c) => !envelopes.has(c.id)).map((c) => c.id);
  }, [categories, rows]);
  return (
    <label className="min-w-0 flex-[1_1_170px]">
      <div className="label-micro mb-[7px]">{label}</div>
      <CategoryPickerButton
        categories={categories}
        value={value}
        onChange={onChange}
        placeholder={t("budgets.inbox.pick")}
        pool={{ id: POOL, label: t("settingsEnvelopes.readyToAssign") }}
        exclude={notEnvelopes}
        creatable={false}
        ariaLabel={label}
        className={FIELD_TRIGGER}
      />
    </label>
  );
}

/**
 * On the base's grid, so a shortfall of 28.999999999 opens the field as 29 rather than as a
 * machine's answer — and on the base's OWN grid (#1906): to the cent, a dinar envelope 1.234 short
 * opened on 1.23 and stayed a fil in the red after the move. Written in the reader's decimal sign,
 * because a dinar's three decimals after a point read as a thousands group in Dutch.
 */
function onBaseGrid(value: number): number {
  const minor = minorOf(value, getBaseCurrency());
  return minor === null ? value : amountOf(minor);
}
