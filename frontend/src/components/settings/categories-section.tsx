"use client";

import { useEffect, useRef, useState } from "react";
import { ChevronDown, GripVertical, Lock, Plus, Tags, type LucideIcon } from "lucide-react";
import {
  DndContext,
  KeyboardSensor,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
  type Announcements,
  type UniqueIdentifier,
} from "@dnd-kit/core";
import {
  SortableContext,
  rectSortingStrategy,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import {
  useArchivedCategories,
  useCategories,
  useCreateCategory,
  useDeleteCategory,
  useReorderCategories,
  useUpdateCategory,
  useCategoryName,
} from "@/hooks/use-api";
import { byReaderOrder, flatOrder, moveTo, type PanelOrder } from "@/lib/category-order";
import { cn } from "@/lib/utils";
import { categoryMarkColor } from "@/lib/category-family";
import { CATEGORY_MARK_HAIRLINE } from "@/components/ui/category-mark";
import { useT } from "@/lib/i18n/context";
import { SectionCard, SettingsIntroBand } from "./section-card";
import { IconPicker } from "./icon-picker";
import { getCategoryIcon } from "@/lib/category-icons";
import { useUndoToast } from "@/components/ui/undo-toast";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/lib/api";
import { formatEur, formatMonthLabel } from "@/lib/utils";
import { Toggle } from "@/components/ui/toggle";
import { CategoryPickerButton } from "@/components/dashboard/category-picker";
import type { CategoryRead } from "@/lib/types";
import { SettingsHelp } from "./settings-help";

// ── Categories CRUD ────────────────────────────────────────────────────────────

const SYSTEM_CATEGORY_IDS = new Set(["cat_uncategorized", "cat_internal"]);

/**
 * THE COLOUR IS THE FAMILY'S, and this list shows it rather than edits it — her zending of
 * 14 September 2026 (one colour per family, a child takes its parent's) and the owner's ruling
 * the same day that this list carries those colours. The per-row picker that stood here wrote a
 * free hex to `categories.color`, which no desktop surface has read since the ladder: it repainted
 * to the same derived tone whatever you chose. A control that changes nothing is not a control.
 *
 * 9px SQUARE WITH A 3px RADIUS, BESIDE THE NAME — her drawing 1a of 18 September. It stood at the
 * far end of a thousand-pixel row; colour and icon are both identity, and putting them at
 * opposite ends of the row was "precies wat de rij zo leeg maakt".
 */
function FamilySwatch({ category, className }: { category: CategoryRead; className?: string }) {
  return (
    <span
      aria-hidden
      className={cn("inline-block h-[9px] w-[9px] flex-shrink-0 rounded-[3px]", className)}
      style={{ background: categoryMarkColor(category), boxShadow: CATEGORY_MARK_HAIRLINE }}
    />
  );
}

/**
 * ONE CATEGORY AS A CHIP — her 1a: "de veertien losse categorieën als chips in een wikkelrij".
 * A chip is the reading stand of panel 35's row: a click opens the category's fields under the
 * row it sits in, and the open one carries the stronger border so the block below has an owner.
 * A system category is not a button at all — nothing on it can be changed, and a chip that opens
 * on an empty block would be a control that does nothing; the lock says why.
 */
function CategoryChip({
  category,
  name,
  open,
  onOpen,
  onStep,
  excludedLabel,
  systemLabel,
}: {
  category: CategoryRead;
  name: string;
  open: boolean;
  onOpen: () => void;
  /** One place left or right in its own row: Ctrl or Cmd with an arrow, the builder's chip keys. */
  onStep: (step: -1 | 1) => void;
  excludedLabel: string;
  systemLabel: string;
}) {
  const excluded = category.is_excluded_from_cashflow ?? false;
  const isSystem = SYSTEM_CATEGORY_IDS.has(category.id);
  const face = cn(
    "inline-flex items-center gap-2 rounded-round border py-[6px] pl-[10px] pr-[12px] text-[13px] leading-[1.2]",
    /* Her excluded chip stands one step down from the others — #F3F0E9 against #FCFAF6 — and
       ours takes the same step in tokens: the page ground against the card. */
    excluded || isSystem ? "bg-bg-base" : "bg-bg-surface",
    isSystem ? "text-text-muted" : "text-text-primary",
    open ? "border-border-strong shadow-soft" : "border-border",
  );
  const body = (
    <>
      <FamilySwatch category={category} />
      <span className="min-w-0 truncate">{name}</span>
      {excluded ? <ExcludedPill label={excludedLabel} /> : null}
      {isSystem ? <Lock size={11} aria-hidden="true" className="text-text-muted" /> : null}
    </>
  );
  if (isSystem)
    return (
      <span className={face} title={systemLabel} data-category-chip={category.id}>
        {body}
      </span>
    );
  return (
    <button
      type="button"
      onClick={onOpen}
      onKeyDown={(event) => {
        if (!(event.metaKey || event.ctrlKey)) return;
        const step = event.key === "ArrowLeft" ? -1 : event.key === "ArrowRight" ? 1 : 0;
        if (step === 0) return;
        event.preventDefault();
        event.stopPropagation();
        onStep(step);
      }}
      aria-expanded={open}
      className={cn(face, "transition-colors hover:border-border-strong")}
      data-category-chip={category.id}
    >
      {body}
    </button>
  );
}

/**
 * THE ONE PILL THAT STAYS. Sixteen of eighteen rows said "Inbegrepen"; a column that repeats the
 * same word on 89% of its rows tells nothing, so only the exception is marked — hers, 18 September.
 * The shape is the wallet's "Uit" pill, the same one on all three of this round's screens.
 */
function ExcludedPill({ label }: { label: string }) {
  return (
    <span className="label-micro flex-none rounded-round bg-bg-elevated px-[9px] py-[3px] text-text-muted">
      {label}
    </span>
  );
}

/** The dashed chip that leads to the form — "Onder deze kop" under an open head, "Nieuwe categorie" at the end of the loose ones. */
function AddChip({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="inline-flex items-center gap-2 rounded-round border border-dashed border-border bg-transparent py-[6px] pl-[10px] pr-[12px] text-[13px] leading-[1.2] text-text-muted transition-colors hover:border-border-strong hover:text-text-primary"
    >
      <Plus size={12} strokeWidth={2} aria-hidden="true" />
      {label}
    </button>
  );
}

/**
 * ONE LIST THAT CAN BE PUT IN ORDER, and only within itself: the heads, the chips under one head,
 * or the chips without one (#1078, F54). A chip is never dropped under another head — moving
 * between groups is what the group field is for, and a drag across a heading would be that act
 * under another name, the rule the board's Move up and Move down already keep.
 *
 * Only a head lifts from the keyboard, because only a head has a grip that does nothing else; on a
 * chip Enter opens it, so a chip moves with Ctrl or Cmd and an arrow instead. The pointer starts a
 * drag after 6px, as the report builder's page chips do, which is what keeps a click a click. A
 * screen reader hears the board's own four sentences, with the name rather than an id.
 */
function Reorderable({
  ids,
  rows = false,
  nameOf,
  onMove,
  className,
  children,
}: {
  ids: string[];
  /** A column of rows (the heads) rather than a wrap of chips. */
  rows?: boolean;
  nameOf: (id: string) => string;
  onMove: (id: string, target: string) => void;
  className?: string;
  children: React.ReactNode;
}) {
  const t = useT();
  const pointer = useSensor(PointerSensor, { activationConstraint: { distance: 6 } });
  const keyboard = useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates });
  const sensors = useSensors(pointer, rows ? keyboard : null);
  const name = (id: UniqueIdentifier) => nameOf(String(id));
  const place = (id: UniqueIdentifier) => ids.indexOf(String(id)) + 1;
  const announcements: Announcements = {
    onDragStart: ({ active }) => t("dashboard.drag.dragStart", { card: name(active.id) }),
    onDragOver: ({ active, over }) =>
      over
        ? t("dashboard.drag.dragOver", { card: name(active.id), position: place(over.id) })
        : undefined,
    onDragEnd: ({ active, over }) =>
      over
        ? t("dashboard.drag.dragEnd", { card: name(active.id), position: place(over.id) })
        : undefined,
    onDragCancel: ({ active }) => t("dashboard.drag.dragCancel", { card: name(active.id) }),
  };
  return (
    <DndContext
      sensors={sensors}
      collisionDetection={closestCenter}
      accessibility={{ announcements }}
      onDragEnd={({ active, over }) => {
        if (over && active.id !== over.id) onMove(String(active.id), String(over.id));
      }}
    >
      <SortableContext
        items={ids}
        strategy={rows ? verticalListSortingStrategy : rectSortingStrategy}
      >
        <div className={className}>{children}</div>
      </SortableContext>
    </DndContext>
  );
}

/**
 * A HEAD THAT CAN BE MOVED (#1078, F54). Her answer of 20 September 2026 puts a grip on the left of
 * every row of this panel, the way the tile works on a card (her A5): grip on the left, controls on
 * the right, and the same cross-fade. So the head's icon tile IS the grip, a real button in the
 * tab order, and it fades to the six dots through the card's own two classes in globals.css
 * (`tile-ico`, `tile-greep`). The rest of the row still opens the head.
 */
function SortableHead({
  id,
  icon: Icon,
  gripLabel,
  className,
  row,
  children,
}: {
  id: string;
  icon: LucideIcon;
  gripLabel: string;
  className: string;
  row: React.ReactNode;
  children: React.ReactNode;
}) {
  const {
    attributes,
    listeners,
    setNodeRef,
    setActivatorNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({ id });
  return (
    <div
      ref={setNodeRef}
      data-category-head={id}
      className={cn(className, "relative", isDragging && "z-10")}
      style={{
        transform: CSS.Translate.toString(transform),
        transition,
        boxShadow: isDragging ? "var(--shadow-drag)" : undefined,
      }}
    >
      {/* The 26px tile with 11px above and below: the row keeps the 48px it had when the tile sat
        inside the button. */}
      <div className="flex items-stretch gap-[11px] pl-[14px]">
        <button
          ref={setActivatorNodeRef}
          type="button"
          {...attributes}
          {...listeners}
          aria-label={gripLabel}
          className="relative my-[11px] grid h-[26px] w-[26px] flex-none cursor-grab touch-none place-items-center rounded-[8px] border border-border bg-bg-surface text-text-secondary active:cursor-grabbing"
        >
          <Icon
            size={13}
            strokeWidth={1.7}
            aria-hidden="true"
            className="tile-ico transition-opacity duration-[var(--t-vinger)]"
          />
          <GripVertical
            size={13}
            strokeWidth={1.7}
            aria-hidden="true"
            className="tile-greep absolute transition-opacity duration-[var(--t-vinger)]"
          />
        </button>
        {row}
      </div>
      {children}
    </div>
  );
}

/** A chip that moves within its own row; the chip itself stays the button that opens it. */
function SortableChip({ id, children }: { id: string; children: React.ReactNode }) {
  const { listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id });
  return (
    <span
      ref={setNodeRef}
      {...listeners}
      className={cn("relative inline-flex", isDragging && "z-10")}
      style={{ transform: CSS.Translate.toString(transform), transition }}
    >
      {children}
    </span>
  );
}

export function CategoriesSection() {
  const t = useT();
  const catName = useCategoryName();
  const { data: cats } = useCategories();
  const create = useCreateCategory();
  const update = useUpdateCategory();
  const del = useDeleteCategory();
  const confirm = useConfirm();
  const queryClient = useQueryClient();
  const showUndo = useUndoToast();
  const reorder = useReorderCategories();
  const { data: archived } = useArchivedCategories();
  const [showArchived, setShowArchived] = useState(false);
  /* THE MONEY MOVES WITH THE CATEGORY (#2187, the owner's ruling A of 12 October 2026): under a
     group that carries the budget it is no envelope, so what it held moves to the group and the
     reader sees one line saying so. Refused only when a balance cannot be counted yet. */
  const [moveRefused, setMoveRefused] = useState<{
    id: string;
    group: string;
    code: string;
  } | null>(null);
  const [moneyMoved, setMoneyMoved] = useState<{ id: string; line: string } | null>(null);
  /* NO UITWERKING ON THIS SCREEN — the owner, 19 September 2026. Her panel 10 gave the tree a
     third card that said what the rollover switch carries ("€3.285 schuift door"); that figure
     is the budget board's, and on this list it read as a stray. What an envelope carries is read
     on Budgets. */
  const allCats = cats ?? [];

  /* NO `id` HERE. It was derived from the name — "Wonen & Overig" and "Wonen Overig" both give
     `cat_wonen_overig`, so two names that differ only in punctuation collided and the reader got
     a 409 for something that is not wrong. And an id from the name stops being true the first
     time somebody fixes a typo. The server's `default_factory` makes `cat_<uuid8>`; the client
     simply does not send one. Existing categories keep their ids — those are what the
     transactions hang on. */
  const [newCat, setNewCat] = useState<{
    name: string;
    icon: string;
    parent_id: string;
  }>({
    name: "",
    icon: "tag",
    parent_id: "",
  });
  // Heads are collapsed by default; ids in this set are the ones the reader opened.
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  /* ONE CATEGORY OPEN AT A TIME, and Escape closes it — panel 35's rule, the same as on
     Investments. The id lives here so that opening a second one closes the first by
     construction rather than by two chips agreeing to. */
  const [openId, setOpenId] = useState<string | null>(null);
  useEffect(() => {
    if (openId == null) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      /* An open dropdown takes the Escape for itself — read where the key lands, in the capture
         phase, because the list is gone from the tree before a bubbling listener looks. The group
         picker is a popover rather than a listbox, and its Escape closes the picker, not the
         category. */
      const target = e.target as HTMLElement | null;
      if (target?.closest?.('[role="listbox"], [data-radix-popper-content-wrapper]')) return;
      setOpenId(null);
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [openId]);
  const [duplicateId, setDuplicateId] = useState(false);
  const nameInputRef = useRef<HTMLInputElement>(null);

  /* THE DASHED CHIPS LEAD HERE. Her drawing puts "Nieuwe categorie" at the end of the loose
     chips and "Onder deze kop" under an open head; the form itself she does not touch, so both
     chips carry the reader to it — the second with the head already chosen. */
  function startNew(parentId: string) {
    setNewCat((c) => ({ ...c, parent_id: parentId }));
    setDuplicateId(false);
    nameInputRef.current?.focus();
  }

  async function addCategory() {
    if (!newCat.name.trim()) return;
    setDuplicateId(false);
    try {
      // No colour: it follows the family of the parent chosen here (`lib/category-family.ts`).
      await create.mutateAsync({
        ...newCat,
        monthly_budget: 0,
        parent_id: newCat.parent_id || null,
      });
      setNewCat({ name: "", icon: "tag", parent_id: "" });
    } catch (err: unknown) {
      const status = (err as { response?: { status?: number } })?.response?.status;
      if (status === 409) setDuplicateId(true);
    }
  }

  // Build tree: parents (top-level) and their children
  const childrenByParent = new Map<string, CategoryRead[]>();
  const topLevel: CategoryRead[] = [];
  const allParentIds = new Set(allCats.filter((c) => c.parent_id).map((c) => c.parent_id!));

  /* IN THE READER'S ORDER (#1078, F54), the one the board funds in, read the way the server sorts
     it. A list nobody has reordered reads as the API sends it, by name. */
  for (const c of [...allCats].sort(byReaderOrder)) {
    if (c.parent_id) {
      const arr = childrenByParent.get(c.parent_id) ?? [];
      arr.push(c);
      childrenByParent.set(c.parent_id, arr);
    } else {
      topLevel.push(c);
    }
  }

  // Top-level parents that have children — the heads, drawn as rows
  const topLevelParents = topLevel.filter((c) => allParentIds.has(c.id));
  // Top-level categories without children — the loose ones, drawn as chips
  const topLevelStandalone = topLevel.filter((c) => !allParentIds.has(c.id));

  /* WHAT A GROUP PICKER MAY NOT OFFER: the system categories. The picker itself keeps to the upper
     layer and drops the archived, which is what this list used to filter by hand. */
  const notGroupable = allCats.filter((c) => c.is_system).map((c) => c.id);

  /* WHAT THE PANEL DRAWS, as ids: the order a move is made in, and the whole of what it sends. */
  const panel: PanelOrder = {
    heads: topLevelParents.map((c) => c.id),
    children: new Map(
      topLevelParents.map((head): [string, string[]] => [
        head.id,
        (childrenByParent.get(head.id) ?? []).map((c) => c.id),
      ]),
    ),
    loose: topLevelStandalone.map((c) => c.id),
  };
  const nameOf = (id: string) => {
    const category = allCats.find((c) => c.id === id);
    return category ? catName(category.id, category.name) : id;
  };

  /**
   * ONE MOVE, SENT AS THE WHOLE LIST (#1078, F54). The route writes position in the list, and the
   * board reads that position twice: as the order envelopes sit in under their group, and as the
   * order auto-assign funds them in when the pot is short. So a move here is a move there, and the
   * undo sends back the order the reader was looking at before it: an order is data (R14).
   */
  function move(
    list: string[],
    id: string,
    target: string,
    withList: (next: string[]) => PanelOrder,
  ) {
    const next = moveTo(list, id, target);
    if (!next) return;
    const before = flatOrder(panel);
    apply(flatOrder(withList(next)));
    showUndo({
      message: t("settings.categories.moved", { name: nameOf(id) }),
      onUndo: () => apply(before),
    });
  }

  /* THE LIST STAYS WHERE IT WAS DROPPED while the server writes it: without the cache written first
     it jumps back for one round trip and forward again. A refused write puts the server's order
     back. */
  function apply(order: string[]) {
    queryClient.setQueryData<CategoryRead[]>(["categories"], (old) =>
      old?.map((c) => {
        const at = order.indexOf(c.id);
        return at < 0 ? c : { ...c, sort_order: at };
      }),
    );
    reorder.mutate(order, {
      onError: () => void queryClient.invalidateQueries({ queryKey: ["categories"] }),
    });
  }

  function rename(cat: CategoryRead, name: string) {
    if (name !== cat.name) update.mutate({ id: cat.id, body: { name } });
  }
  function setIcon(cat: CategoryRead, icon: string) {
    if (icon !== (cat.icon ?? "tag")) update.mutate({ id: cat.id, body: { icon } });
  }

  /**
   * R14: an undo, not a dialog. Deleting a category is a soft archive server-side
   * (is_archived = true) — every transaction, budget and rollover survives it — so
   * un-archiving is an exact rollback, not an approximation of one.
   *
   * THE ONE EXCEPTION IS AN ENVELOPE THAT STILL HOLDS MONEY (#1257, her ruling of 20 September
   * 2026). An archived category is no row on the board, so what its envelope held goes back to
   * Ready to assign — by construction, not by a second write — and that is a thing the reader
   * must be told before it happens: "Vakantie houdt € 120. Dat bedrag gaat terug naar Nog te
   * verdelen." So a category with a balance on this month's board gets her dialog first; one
   * with nothing in its envelope is archived on the spot as before ("houdt de envelop € 0, dan
   * staat de regel er niet en verandert er niets"). The undo pill reverses both: un-archiving
   * puts the row back on the board and its balance back out of the pool.
   */
  async function removeCategory(cat: CategoryRead) {
    // Capture the row BEFORE the delete: afterwards it is gone from the categories cache.
    const gone = { id: cat.id, name: catName(cat.id, cat.name) };
    const held = await envelopeBalance(gone.id);
    if (held !== null) {
      const ok = await confirm({
        title: t("settings.categories.archiveTitle", { name: gone.name }),
        detail: t("settings.categories.archiveBody"),
        message: t("settings.categories.archiveHolds", {
          name: gone.name,
          amount: formatEur(held, "row"),
        }),
        confirmLabel: t("settings.categories.archiveConfirm"),
      });
      if (!ok) return;
    }
    del.mutate(gone.id);
    setOpenId(null);
    showUndo({
      message:
        held !== null
          ? t("settings.categories.removedWithBalance", {
              name: gone.name,
              amount: formatEur(held, "row"),
            })
          : t("settings.categories.removed", { name: gone.name }),
      onUndo: () => update.mutate({ id: gone.id, body: { is_archived: false } }),
      // Repeatable by construction — a list of rows each with its own delete. Merging keeps every
      // un-archive reachable from the one bar instead of only the last.
      mergeKey: "category-removed",
      mergedMessage: (count) => t("settings.categories.removedCount", { count: String(count) }),
    });
  }

  /**
   * What the category's envelope holds above zero on THIS month's board, or null (no row, or a red
   * one, which gives the pool nothing back, #2117). Read through the board's own query (the current
   * month, the only month the board writes rows for), fetched on the click rather than mounted:
   * the categories screen has no board of its own and would otherwise load one for every visit.
   */
  async function envelopeBalance(categoryId: string): Promise<number | null> {
    try {
      const board = await queryClient.fetchQuery({
        queryKey: ["budgets", "envelopes", null],
        queryFn: () => api.budgets.envelopes(),
        staleTime: 30_000,
      });
      const row = board.items.find((item) => item.category_id === categoryId);
      if (!row || row.available_amount === null || !Number.isFinite(row.available_amount))
        return null;
      return row.available_amount > 0.005 ? row.available_amount : null;
    } catch {
      // A board that cannot be read is no reason to refuse the archive; the reader just gets no
      // line about the balance. The pool follows the rows either way.
      return null;
    }
  }

  function toggleHead(id: string) {
    setExpanded((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  }

  /**
   * THE OPEN STAND — what a chip or a head shows once it is clicked: the name, the icon, the
   * switch that keeps it out of the totals, the head it hangs under, and the way out. Panel 35's tinted band, reaching the card's edges the way the open holding does.
   *
   * WHAT THE DRAWING DOES NOT SAY. Her 1a draws the chips and the heads and says of the rest
   * "wat ik niet aanraak" — but a chip has to open somewhere, or nothing on this screen can be
   * renamed or excluded any more. Panel 35 is her own rule for exactly this ("lezen en wijzigen
   * zijn twee standen"), so the chip takes it; the question is on the list for her.
   */
  function renderEditor(c: CategoryRead, inset = false) {
    const isSystem = SYSTEM_CATEGORY_IDS.has(c.id);
    // The server says which categories ship with Balance (#1359): a list kept here fell eight
    // ids behind the tree, and those rows showed their raw Dutch name and offered Delete.
    const isBuiltin = c.is_shipped ?? false;
    const excluded = c.is_excluded_from_cashflow ?? false;
    const isContainer = allParentIds.has(c.id); // has children → can't get a parent
    const CategoryIcon = getCategoryIcon(c.icon);
    return (
      <div
        data-category-editor={c.id}
        className={cn(
          "bg-bg-elevated py-[14px]",
          /* Under the loose chips the band reaches the card's edges, as the open holding does;
             inside an open head's box it stays within the box and takes the box's padding. */
          inset
            ? "border-t border-border-soft px-[14px]"
            : "mx-[calc(var(--cp-x)*-1)] px-[var(--cp-x)]",
        )}
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 flex-1 items-center gap-2.5">
            {isSystem ? (
              <span className="flex h-8 w-9 items-center justify-center rounded-input border border-border bg-bg-surface text-text-secondary">
                <CategoryIcon size={14} />
              </span>
            ) : (
              <IconPicker
                value={c.icon}
                onChange={(icon) => setIcon(c, icon)}
                compact
                className="ml-0"
              />
            )}
            {isBuiltin ? (
              <span className="min-w-0 truncate text-sm font-medium text-text-primary">
                {catName(c.id, c.name)}
              </span>
            ) : (
              <input
                type="text"
                defaultValue={c.name}
                onBlur={(e) => rename(c, e.target.value)}
                aria-label={t("settings.categories.namePlaceholder")}
                className="min-w-0 flex-1 rounded-input border border-border bg-bg-field px-2 py-1 text-sm font-medium text-text-primary"
              />
            )}
            <span className="hidden font-mono text-[10.5px] text-text-subtle sm:inline">
              {c.id}
            </span>
          </div>
          {!isBuiltin && (
            /* R14: archive now, offer the rollback, no two-step. And her house rules B and C of
               17 September: words rather than a bin, on the 9px radius. */
            <button
              onClick={() => removeCategory(c)}
              className="inline-flex items-center gap-1 rounded-pill border border-border px-2 py-1 text-[11.5px] text-text-secondary hover:bg-expense-soft hover:text-expense"
            >
              {t("settings.delete")}
            </button>
          )}
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2 text-[11.5px] text-text-muted">
          <label className="flex cursor-pointer select-none items-center gap-1.5">
            <Toggle
              tone="warn"
              checked={excluded}
              onChange={() =>
                !isSystem &&
                update.mutate({ id: c.id, body: { is_excluded_from_cashflow: !excluded } })
              }
              disabled={isSystem}
              label={t("settings.categories.excludeFromTotals")}
              title={t("settings.categories.excludeFromTotalsHint")}
            />
            <span className="label-micro">{t("settings.categories.notCounted")}</span>
          </label>

          {!isSystem && !isContainer && (
            <span className="flex items-center gap-1.5">
              <span className="shrink-0 label-micro">{t("settings.categories.groupLabel")}</span>
              {/* HER GROUP PICKER — answer A2 of 24 September 2026: the one category picker with
                  only its upper layer, and "No group" as the row above that layer. */}
              <CategoryPickerButton
                categories={allCats}
                value={c.parent_id ?? ""}
                onChange={(value) => {
                  if ((value || null) === (c.parent_id ?? null)) return;
                  setMoveRefused(null);
                  setMoneyMoved(null);
                  update.mutate(
                    { id: c.id, body: { parent_id: value || null } },
                    {
                      onSuccess: (read) => {
                        const moved = read.money_moved;
                        if (!moved) return;
                        const words = {
                          name: catName(c.id, c.name),
                          // A shipped group is stored in Dutch: the line names it as the screen does.
                          group: catName(moved.group_id, moved.group_name),
                        };
                        if (moved.direction === "out_of_group") {
                          // Every envelope and the pool were kept in place (#2187): say so.
                          setMoneyMoved({
                            id: c.id,
                            line: t("settings.categories.leftGroupKeepsBalances", words),
                          });
                          return;
                        }
                        // The line is worded from the running month alone (#2187): what the
                        // category held there, or its shortfall. A later month's amount is a plan
                        // that moved, not money held, and adding it to a balance says nothing
                        // true (a balance of 120 beside a plan of -120 is not "nothing moved");
                        // what a later month does to Ready to assign is worded below.
                        const running =
                          moved.months.find((m) => m.month_key === moved.running_month)?.amount ??
                          0;
                        const short = running < 0 ? -running : 0;
                        const took = running > 0 ? running : 0;
                        const line =
                          took > 0
                            ? t("settings.categories.moneyMoved", {
                                ...words,
                                amount: formatEur(took),
                              })
                            : short > 0
                              ? t("settings.categories.shortfallMoved", {
                                  ...words,
                                  amount: formatEur(short),
                                })
                              : "";
                        // A later month's plan moves along too (ruling A, 12 October): each one is
                        // named in a sentence of its own, never added to the running month's.
                        const planned = moved.months
                          .filter((m) => m.month_key !== moved.running_month && m.amount !== 0)
                          .map((m) =>
                            t("settings.categories.plannedMoved", {
                              ...words,
                              amount: formatEur(m.amount),
                              month: formatMonthLabel(m.month_key),
                            }),
                          )
                          .join(" ");
                        // WHAT READY TO ASSIGN DOES (OA-24): the first month it moves in, as the
                        // board measured it before and after. Listed from the running month; a
                        // figure one side could not read (null) ends the search, since a later
                        // month's words would say the months before it did not move.
                        // Every later month that moves by another amount than the month before it
                        // gets a sentence of its own (an overspending covered in September, more of
                        // it in October, a plan covering it in November), and the month of a null
                        // is named as one that could not be measured.
                        let rta: { month_key: string; amount: number } | undefined;
                        const later: { month_key: string; amount: number }[] = [];
                        let unmeasured: string | undefined;
                        for (const m of moved.ready_to_assign ?? []) {
                          if (m.amount === null) {
                            unmeasured = m.month_key;
                            break;
                          }
                          if (!rta) {
                            if (m.amount !== 0) rta = { month_key: m.month_key, amount: m.amount };
                          } else if (m.amount !== (later.at(-1) ?? rta).amount) {
                            later.push({ month_key: m.month_key, amount: m.amount });
                          }
                        }
                        let effect = "";
                        if (rta) {
                          const size = Math.abs(rta.amount);
                          const rises = rta.amount > 0;
                          if (rta.month_key !== moved.running_month)
                            effect = t(
                              rises
                                ? "settings.categories.readyToAssignRisesFrom"
                                : "settings.categories.readyToAssignFallsFrom",
                              {
                                ...words,
                                change: formatEur(size),
                                month: formatMonthLabel(rta.month_key),
                              },
                            );
                          else if (rises && took > 0)
                            effect = t("settings.categories.readyToAssignRisesCovering", {
                              ...words,
                              change: formatEur(size),
                            });
                          else if (rises && short > 0)
                            effect = t("settings.categories.readyToAssignRisesAbsorbing", {
                              ...words,
                              change: formatEur(size),
                            });
                          else
                            effect = t(
                              rises
                                ? "settings.categories.readyToAssignRises"
                                : "settings.categories.readyToAssignFalls",
                              { ...words, change: formatEur(size) },
                            );
                        }
                        for (const next of effect ? later : []) {
                          effect += ` ${t(
                            next.amount > 0
                              ? "settings.categories.readyToAssignRisesFrom"
                              : next.amount < 0
                                ? "settings.categories.readyToAssignFallsFrom"
                                : "settings.categories.readyToAssignAsBeforeFrom",
                            {
                              change: formatEur(Math.abs(next.amount)),
                              month: formatMonthLabel(next.month_key),
                            },
                          )}`;
                        }
                        // A MONTH AHEAD COUNTS THE PLAN (#2748), so a plan the move changed moves
                        // Ready to assign once more in every month after the list: said once, from
                        // the list's last month, never as a figure that stands for every later one.
                        const step = moved.ready_to_assign_each_month_after;
                        const last = moved.ready_to_assign?.at(-1);
                        if (!unmeasured && last && step != null && step !== 0)
                          effect = [
                            effect,
                            t(
                              step > 0
                                ? "settings.categories.readyToAssignRisesEachMonthAfter"
                                : "settings.categories.readyToAssignFallsEachMonthAfter",
                              {
                                change: formatEur(Math.abs(step)),
                                month: formatMonthLabel(last.month_key),
                              },
                            ),
                          ]
                            .filter(Boolean)
                            .join(" ");
                        // A month one side could not read is said, also when it is the first one,
                        // so a silent line never reads as "Ready to assign did not move".
                        if (unmeasured)
                          effect = [
                            effect,
                            t("settings.categories.readyToAssignUnmeasuredFrom", {
                              month: formatMonthLabel(unmeasured),
                            }),
                          ]
                            .filter(Boolean)
                            .join(" ");
                        const said = [line, planned, effect].filter(Boolean).join(" ");
                        if (said) setMoneyMoved({ id: c.id, line: said });
                      },
                      onError: (err) => {
                        if (
                          err instanceof ApiError &&
                          (err.code === "categories.move_holds_money" ||
                            err.code === "categories.move_changes_balances")
                        )
                          setMoveRefused({ id: c.id, group: value, code: err.code });
                      },
                    },
                  );
                }}
                placeholder={t("settings.categories.noGroup")}
                levels="top"
                exclude={[...notGroupable, c.id]}
                creatable={false}
                noneLabel={t("settings.categories.noGroup")}
                ariaLabel={t("settings.categories.groupLabel")}
                className="flex h-9 max-w-full items-center justify-between gap-2 rounded-input border border-border bg-bg-field px-3 text-[11.5px] text-text-secondary outline-none transition-colors hover:border-border-strong"
              />
            </span>
          )}
          {moveRefused?.id === c.id && (
            <p role="alert" className="basis-full text-[11.5px] text-expense-text">
              {t(
                moveRefused.code === "categories.move_changes_balances"
                  ? "settings.categories.moveChangesBalances"
                  : "settings.categories.moveHoldsMoney",
                { name: catName(c.id, c.name), group: nameOf(moveRefused.group) },
              )}
            </p>
          )}
          {moneyMoved?.id === c.id && (
            <p role="status" className="basis-full text-[11.5px] text-text-secondary">
              {moneyMoved.line}
            </p>
          )}

          {/* NO ROLLOVER SWITCH — the owner, 28 September 2026. The board carries every
            envelope's surplus by itself (the decision of 9 September, `budget_rollover.py`) and
            never read the switch, so it changed nothing; it left, and the glossary says so. */}
        </div>
      </div>
    );
  }

  /**
   * A wrap row of chips, and — when one of them is open — its stand directly under the row. The
   * row can be put in order (#1078, F54); `withList` says where in the panel it stands, so a move
   * inside it can be sent as the whole list.
   */
  function renderChips(
    list: CategoryRead[],
    tail: React.ReactNode,
    withList: (next: string[]) => PanelOrder,
    className?: string,
    inset = false,
  ) {
    const openHere = list.find((c) => c.id === openId);
    const ids = list.map((c) => c.id);
    return (
      <>
        <Reorderable
          ids={ids}
          nameOf={nameOf}
          onMove={(id, target) => move(ids, id, target, withList)}
          className={cn("flex flex-wrap gap-[7px]", className)}
        >
          {list.map((c, index) => (
            <SortableChip key={c.id} id={c.id}>
              <CategoryChip
                category={c}
                name={catName(c.id, c.name)}
                open={openId === c.id}
                onOpen={() => setOpenId((cur) => (cur === c.id ? null : c.id))}
                onStep={(step) => {
                  const target = ids[index + step];
                  if (target) move(ids, c.id, target, withList);
                }}
                excludedLabel={t("settings.categories.excludedOn")}
                systemLabel={t("settings.categories.systemCategory")}
              />
            </SortableChip>
          ))}
          {tail}
        </Reorderable>
        {openHere ? renderEditor(openHere, inset) : null}
      </>
    );
  }

  return (
    <SectionCard
      help={<SettingsHelp topic="categories" />}
      bare
      icon={Tags}
      title={t("settings.categories.title")}
      description={t("settings.categories.description")}
    >
      {/* HER PANEL 10: the tree is one card and the form that adds to it is another. In one card
        the "new category" row read as the last row of the list — a row you type into, under
        thirty you do not.

        THE COLUMN'S WIDTH, NOT HER 640. Her 1a of 18 September drew the card at 640px — a chip
        row breaks where it ends and needs no column to line up on, so the card could be as narrow
        as its longest name. The owner's ruling of 19 September, on seeing it: one width for every
        topic, the 964 the other nineteen take. The chips wrap wider and the heads stretch; what
        stays from her drawing is the shape — heads as rows, the rest as chips, the pill on the
        exception only. */}
      <div className="w-full space-y-4">
        <section className="card overflow-hidden p-0">
          <SettingsIntroBand />
          <div className="flex flex-col gap-[18px] p-[var(--cp)]">
            {/* ONCE, ABOVE THE LIST — hers: "common.openHint staat één keer boven een lijst en niet
              per rij". */}
            <p className="text-[11.5px] text-text-subtle">{t("common.openHint")}</p>

            {/* THE HEADS AS ROWS, WITH THEIR COUNT. "De vier koppen zijn het enige in deze lijst
              dat structuur is; de rest is een verzameling labels." One chevron, and the whole row
              is the button — the second chevron that opened the fields is gone, because the
              fields now open under the chips of the open head. */}
            {topLevelParents.length > 0 ? (
              <Reorderable
                ids={panel.heads}
                rows
                nameOf={nameOf}
                onMove={(id, target) =>
                  move(panel.heads, id, target, (heads) => ({ ...panel, heads }))
                }
                className="flex flex-col gap-[2px]"
              >
                {topLevelParents.map((parent, index) => {
                  const children = childrenByParent.get(parent.id) ?? [];
                  const isOpen = expanded.has(parent.id);
                  const name = catName(parent.id, parent.name);
                  const excluded = parent.is_excluded_from_cashflow ?? false;
                  const childOpen = children.some((c) => c.id === openId);
                  return (
                    /* AN OPEN HEAD IS ONE BOX — the owner, 19 September 2026: with the chips
                       hanging loose under the row the hierarchy read as nothing. The row is the
                       box's head, the children sit inside it, and the head's own fields close it
                       at the foot; the box's stronger border is what says "these belong to that". */
                    <SortableHead
                      key={parent.id}
                      id={parent.id}
                      icon={getCategoryIcon(parent.icon)}
                      gripLabel={t("dashboard.customize.dragToReorderAt", {
                        card: name,
                        index: index + 1,
                        total: topLevelParents.length,
                      })}
                      className={cn(
                        "rounded-pill border bg-bg-surface transition-colors",
                        isOpen
                          ? "overflow-hidden border-border-strong shadow-soft"
                          : "border-border",
                      )}
                      row={
                        <button
                          type="button"
                          onClick={() => toggleHead(parent.id)}
                          aria-expanded={isOpen}
                          className="flex min-w-0 flex-1 items-center justify-between gap-[11px] rounded-pill py-[11px] pr-[14px] text-left"
                        >
                          <span className="flex min-w-0 items-center gap-[11px]">
                            <FamilySwatch category={parent} />
                            <span className="min-w-0 truncate text-[13px] text-text-primary">
                              {name}
                            </span>
                            {excluded ? (
                              <ExcludedPill label={t("settings.categories.excludedOn")} />
                            ) : null}
                          </span>
                          <span className="flex flex-none items-center gap-3">
                            <span className="text-[11.5px] text-text-muted">
                              {t("settings.categories.childCount", {
                                count: String(children.length),
                              })}
                            </span>
                            <ChevronDown
                              size={13}
                              strokeWidth={1.9}
                              aria-hidden="true"
                              className={cn(
                                "transition-transform duration-[var(--t-kaart)]",
                                isOpen ? "rotate-180 text-text-primary" : "text-text-muted",
                              )}
                            />
                          </span>
                        </button>
                      }
                    >
                      {isOpen ? (
                        <div className="border-t border-border-soft">
                          {renderChips(
                            children,
                            <AddChip
                              label={t("settings.categories.underThisHead")}
                              onClick={() => startNew(parent.id)}
                            />,
                            (next) => ({
                              ...panel,
                              children: new Map(panel.children).set(parent.id, next),
                            }),
                            /* 51px: the row's 14px padding, the 26px icon tile and the 11px gap
                               — the chips start under the head's name. */
                            "pb-[12px] pl-[51px] pr-[14px] pt-[10px]",
                            true,
                          )}
                          {/* THE HEAD'S OWN STAND IS THE FOOT OF ITS BOX — its icon, its switch
                            — and it steps aside while one of its children is open,
                            so the box never shows two stands at once. The drawing shows the chips
                            only; where a head's own fields belong is the question for her. */}
                          {childOpen ? null : renderEditor(parent, true)}
                        </div>
                      ) : null}
                    </SortableHead>
                  );
                })}
              </Reorderable>
            ) : null}

            {/* THE LOOSE ONES — "Zonder kop · 14". A head and a loose label used to look exactly
              alike; now only a head is a row. */}
            <div
              className={cn(
                "flex flex-col gap-[10px]",
                topLevelParents.length > 0 && "border-t border-border-soft pt-4",
              )}
            >
              <span className="label-micro">
                {t("settings.categories.withoutHead")} · {topLevelStandalone.length}
              </span>
              {renderChips(
                topLevelStandalone,
                <AddChip label={t("settings.categories.newTitle")} onClick={() => startNew("")} />,
                (loose) => ({ ...panel, loose }),
              )}
            </div>

            {/* THE ARCHIVED ONES, UNDER A LINE OF THEIR OWN (#1078, F53) — the form the budget board
              already has for what was put aside: a line with the count, the sentence that says what
              it means, and Bring back on each. Archiving had no lasting list; the undo pill was the
              only way back, for eight seconds. */}
            {archived && archived.length > 0 ? (
              <div
                data-archived-categories
                className="flex flex-col gap-[8px] border-t border-border-soft pt-4"
              >
                <div className="flex flex-wrap items-baseline gap-[10px]">
                  <button
                    type="button"
                    aria-expanded={showArchived}
                    className="text-[11.5px] text-text-secondary underline-offset-2 hover:text-text-primary hover:underline"
                    onClick={() => setShowArchived((v) => !v)}
                  >
                    {showArchived
                      ? t("settings.categories.archivedHide")
                      : t("settings.categories.archivedShow", { count: archived.length })}
                  </button>
                  <span className="text-[10.5px] text-text-muted">
                    {t("settings.categories.archivedSaid")}
                  </span>
                </div>
                {showArchived &&
                  archived.map((c) => (
                    <div
                      key={c.id}
                      data-archived-category={c.id}
                      className="flex flex-wrap items-center justify-between gap-[12px]"
                    >
                      <span className="flex min-w-0 items-center gap-2 text-[13px] text-text-muted">
                        <FamilySwatch category={c} />
                        <span className="min-w-0 truncate">{catName(c.id, c.name)}</span>
                      </span>
                      <button
                        type="button"
                        className="btn-ghost"
                        disabled={update.isPending}
                        onClick={() => update.mutate({ id: c.id, body: { is_archived: false } })}
                      >
                        {t("settings.categories.bringBack")}
                      </button>
                    </div>
                  ))}
              </div>
            ) : null}
          </div>
        </section>

        <section className="card">
          <div className="text-xs font-medium text-text-secondary mb-2">
            {t("settings.categories.newTitle")}
          </div>
          <div className="flex flex-wrap items-start gap-2">
            <div className="flex flex-shrink-0 items-center gap-1.5">
              <IconPicker
                value={newCat.icon}
                onChange={(icon) => setNewCat((c) => ({ ...c, icon }))}
              />
              {/* The colour is not chosen here: it is the family of the parent picked below, or
                the neutral for a head of its own — shown, so the reader sees what they get. */}
              <FamilySwatch
                category={{ id: "", parent_id: newCat.parent_id || null } as CategoryRead}
                className="h-9 w-9 rounded-[6px]"
              />
            </div>
            <div className="flex flex-col gap-0.5 flex-1 min-w-[140px]">
              <input
                ref={nameInputRef}
                type="text"
                placeholder={t("settings.categories.namePlaceholder")}
                value={newCat.name}
                onChange={(e) => {
                  const name = e.target.value;
                  setNewCat((c) => ({ ...c, name }));
                  setDuplicateId(false);
                }}
                className={cn(
                  "text-sm bg-bg-elevated border rounded-input px-3 py-2 w-full",
                  duplicateId ? "border-expense" : "border-border",
                )}
              />
              {duplicateId && (
                <span className="text-[10.5px] text-expense">
                  {t("settings.categories.duplicateId")}
                </span>
              )}
            </div>
            <CategoryPickerButton
              categories={allCats}
              value={newCat.parent_id}
              onChange={(value) => setNewCat((c) => ({ ...c, parent_id: value }))}
              placeholder={t("settings.categories.noParent")}
              levels="top"
              exclude={notGroupable}
              creatable={false}
              noneLabel={t("settings.categories.noParent")}
              ariaLabel={t("settings.categories.noParent")}
              className="flex h-9 min-w-[140px] max-w-[200px] items-center justify-between gap-2 rounded-input border border-border bg-bg-elevated px-3 text-sm text-text-secondary outline-none transition-colors hover:border-border-strong"
            />
            <button
              onClick={addCategory}
              disabled={!newCat.name.trim() || create.isPending}
              className="btn-primary text-xs disabled:opacity-[var(--disabled-opacity)]"
            >
              {t("settings.categories.add")}
            </button>
          </div>
          {/* HER SENTENCE, and it answers the question this form provokes: there is a colour square
          and no colour picker. The colour is the group's, and the square shows what you will get
          — without the sentence the square reads as a control that does not work. */}
          <p className="mt-3 max-w-[680px] text-[11.5px] leading-[1.45] text-text-muted [text-wrap:pretty]">
            {t("settings.categories.colourFollowsGroup")}
          </p>
        </section>
      </div>
    </SectionCard>
  );
}
