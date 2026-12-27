"use client";

import { useState } from "react";
import { Plus, Trash2 } from "lucide-react";

import { DialogShell, DialogHead, DialogBody, DialogFoot } from "@/components/ui/dialog-shell";
import { DateInput } from "@/components/ui/date-input";
import { useUndoToast } from "@/components/ui/undo-toast";
import { useT } from "@/lib/i18n/context";
import { formatDate } from "@/lib/utils";
import { useMilestones, useCreateMilestone, useDeleteMilestone } from "@/hooks/use-api";

/**
 * Milestones, moved out of the card and onto the shell.
 *
 * HER SPLIT, and the scroll bar was only the symptom: the drawer SHOWS, the work surface EDITS.
 * Reading milestones is detail on Vermogen's answer and belongs in that card's drawer; adding and
 * deleting them is work, and work does not belong on a board where a card may not grow. The list
 * had been truncated at 128px precisely because growth is not allowed there, and truncating is
 * what produces a scroll area — two rules pointing the same way, which is usually the sign that
 * the place is wrong rather than the measure.
 *
 * Here it may grow: the shell bounds it against the viewport instead of against a card.
 */
export function MilestonesDialog({ onClose }: { onClose: () => void }) {
  const t = useT();
  const titleId = "milestones-title";
  const showUndo = useUndoToast();
  const { data: milestones } = useMilestones();
  const createMilestone = useCreateMilestone();
  const deleteMilestone = useDeleteMilestone();
  const [newDate, setNewDate] = useState("");
  const [newLabel, setNewLabel] = useState("");

  const rows = milestones ?? [];

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!newDate || !newLabel.trim()) return;
    createMilestone.mutate(
      { date: newDate, label: newLabel.trim() },
      {
        onSuccess: () => {
          setNewDate("");
          setNewLabel("");
        },
      },
    );
  }

  return (
    // Category B: it holds a half-typed milestone (date + label).
    <DialogShell onClose={onClose} labelledById={titleId} size="form" closeOnBackdrop={false}>
      <DialogHead className="flex flex-col gap-1.5">
        <h2 className="font-serif text-xl leading-[1.2] text-text-primary [font-weight:var(--num-weight)] [letter-spacing:var(--num-tracking)]">
          {t("netWorthTrend.milestones")}
        </h2>
        <p className="text-sm leading-[1.55] text-text-secondary" id={titleId}>
          {t("netWorthTrend.milestonesHint")}
        </p>
      </DialogHead>

      <DialogBody className="min-h-0 flex-1 overflow-y-auto">
        {rows.length === 0 ? (
          <p className="py-2 text-sm text-text-muted">{t("netWorthTrend.milestonesEmpty")}</p>
        ) : (
          <ul className="flex flex-col">
            {rows.map((m) => (
              <li
                key={m.id}
                className="flex items-center gap-3 border-b border-border-soft py-[10px] last:border-b-0"
              >
                <span className="flex-shrink-0 text-[11.5px] text-text-muted">
                  {formatDate(m.date)}
                </span>
                <span className="flex-1 truncate text-sm text-text-primary">
                  {m.icon ? `${m.icon} ` : ""}
                  {m.label}
                </span>
                {/* R14: it deleted silently. A milestone is three fields, so the rollback is the
                    create call with the same body — the undo bar is the whole guard. */}
                <button
                  type="button"
                  aria-label={t("common.delete")}
                  onClick={() => {
                    deleteMilestone.mutate(m.id);
                    showUndo({
                      message: t("netWorthTrend.milestoneRemoved", { label: m.label }),
                      onUndo: () =>
                        createMilestone.mutate({ date: m.date, label: m.label, icon: m.icon }),
                    });
                  }}
                  className="flex-shrink-0 text-text-muted transition-colors hover:text-danger"
                >
                  <Trash2 size={13} />
                </button>
              </li>
            ))}
          </ul>
        )}

        <form onSubmit={submit} className="mt-4 flex items-center gap-2">
          <DateInput value={newDate} onChange={setNewDate} className="input-base h-9 w-auto" />
          <input
            type="text"
            placeholder={t("netWorthTrend.milestonePlaceholder")}
            value={newLabel}
            onChange={(e) => setNewLabel(e.target.value)}
            className="input-base h-9 min-w-0 flex-1"
            required
          />
          <button
            type="submit"
            disabled={createMilestone.isPending || !newDate || !newLabel.trim()}
            className="btn-primary h-9 flex-shrink-0 disabled:opacity-[var(--disabled-opacity)]"
          >
            <Plus size={14} />
            {t("common.add")}
          </button>
        </form>
      </DialogBody>

      <DialogFoot>
        <button type="button" onClick={onClose} className="btn-ghost">
          {t("common.close")}
        </button>
      </DialogFoot>
    </DialogShell>
  );
}
