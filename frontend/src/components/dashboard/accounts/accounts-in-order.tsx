"use client";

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
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { useQueryClient } from "@tanstack/react-query";
import { useAccounts, useReorderAccounts } from "@/hooks/use-api";
import { DragHandleProvider } from "@/hooks/use-drag-handle";
import { panelOrder, withGroupOrder } from "@/lib/account-order";
import { moveTo } from "@/lib/category-order";
import { useT } from "@/lib/i18n/context";
import type { AccountRead } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useUndoToast } from "@/components/ui/undo-toast";
import { AccountCard } from "./account-card";

/**
 * ONE CARD THAT CAN BE MOVED. The handle travels to the card's tile through the board's own
 * context, so the tile is the grip (her A5) without the card knowing where it is mounted.
 * `data-grip-row` is what the tile's cross-fade in globals.css hangs on: this panel is no `.card`.
 */
function SortableAccount({
  id,
  label,
  children,
}: {
  id: string;
  label: string;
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
      data-grip-row=""
      data-account-row={id}
      className={cn("relative rounded-card", isDragging && "z-10")}
      style={{
        transform: CSS.Translate.toString(transform),
        transition,
        boxShadow: isDragging ? "var(--shadow-drag)" : undefined,
      }}
    >
      <DragHandleProvider
        value={{ props: { ...attributes, ...listeners, ref: setActivatorNodeRef }, label }}
      >
        {children}
      </DragHandleProvider>
    </div>
  );
}

/**
 * ONE GROUP OF THE ACCOUNTS PANEL, IN THE READER'S ORDER (#1078, F40). Her answer of 20 September
 * 2026: one list per object, in the panel that already exists, with a grip on the left of every
 * row, the way the tile works on a card (her A5). A card moves within its own group only; a bank
 * account among the manual ones would stand in a group it does not belong to.
 *
 * A MOVE SENDS THE WHOLE PANEL, both groups, because the route writes position in the list and one
 * group alone would be numbered from 0 over the other; and it offers Undo, which sends back the
 * order the reader was looking at before it. The pointer starts a drag after 6px, so a click stays
 * a click; from the keyboard the tile lifts with Space and moves with the arrow keys, and a screen
 * reader hears the board's own four sentences, with the account's name. A group of one has nothing
 * to be ordered against, so its tile stays the mark it was.
 */
export function AccountsInOrder({ accounts }: { accounts: AccountRead[] }) {
  const t = useT();
  const queryClient = useQueryClient();
  const { data: panel } = useAccounts();
  const reorder = useReorderAccounts();
  const showUndo = useUndoToast();
  const pointer = useSensor(PointerSensor, { activationConstraint: { distance: 6 } });
  const keyboard = useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates });
  const sensors = useSensors(pointer, keyboard);

  const ids = accounts.map((account) => account.id);
  const nameOf = (id: UniqueIdentifier) =>
    accounts.find((account) => account.id === id)?.name ?? String(id);
  const place = (id: UniqueIdentifier) => ids.indexOf(String(id)) + 1;
  const announcements: Announcements = {
    onDragStart: ({ active }) => t("dashboard.drag.dragStart", { card: nameOf(active.id) }),
    onDragOver: ({ active, over }) =>
      over
        ? t("dashboard.drag.dragOver", { card: nameOf(active.id), position: place(over.id) })
        : undefined,
    onDragEnd: ({ active, over }) =>
      over
        ? t("dashboard.drag.dragEnd", { card: nameOf(active.id), position: place(over.id) })
        : undefined,
    onDragCancel: ({ active }) => t("dashboard.drag.dragCancel", { card: nameOf(active.id) }),
  };

  /* THE LIST STAYS WHERE IT WAS DROPPED while the server writes it, as in the Categories panel:
     without the cache written first it jumps back for one round trip and forward again. A refused
     write puts the server's order back. */
  function apply(order: string[]) {
    queryClient.setQueryData<AccountRead[]>(["accounts"], (old) =>
      old?.map((account) => {
        const at = order.indexOf(account.id);
        return at < 0 ? account : { ...account, sort_order: at };
      }),
    );
    reorder.mutate(order, {
      onError: () => void queryClient.invalidateQueries({ queryKey: ["accounts"], exact: true }),
    });
  }

  function move(id: string, target: string) {
    const next = moveTo(ids, id, target);
    if (!next) return;
    const before = panelOrder(panel ?? accounts);
    apply(withGroupOrder(before, next));
    showUndo({
      message: t("accountsPanel.moved", { name: nameOf(id) }),
      onUndo: () => apply(before),
    });
  }

  if (accounts.length < 2) {
    return (
      <div className="space-y-2">
        {accounts.map((account) => (
          <AccountCard key={account.id} account={account} />
        ))}
      </div>
    );
  }

  return (
    <DndContext
      sensors={sensors}
      collisionDetection={closestCenter}
      accessibility={{ announcements }}
      onDragEnd={({ active, over }) => {
        if (over && active.id !== over.id) move(String(active.id), String(over.id));
      }}
    >
      <SortableContext items={ids} strategy={verticalListSortingStrategy}>
        <div className="space-y-2">
          {accounts.map((account, index) => (
            <SortableAccount
              key={account.id}
              id={account.id}
              label={t("dashboard.customize.dragToReorderAt", {
                card: account.name,
                index: index + 1,
                total: accounts.length,
              })}
            >
              <AccountCard account={account} />
            </SortableAccount>
          ))}
        </div>
      </SortableContext>
    </DndContext>
  );
}
