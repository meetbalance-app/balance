"use client";

import { useState } from "react";
import { Tags } from "lucide-react";

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useTransactionTags } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import { stroke16 } from "@/lib/icon-stroke";
import { cn, formatCount } from "@/lib/utils";

/**
 * *Tags* in the filter row (#1077, F43). Her answer of 20 September 2026 puts the tag filter in the
 * row that is already there, not in a new one, so it takes the shape of the pills beside it.
 *
 * One or more tags, and a row matches when it carries ANY of them — the way the account and
 * category lists already combine. What is offered is what the rows carry, asked for when the list
 * opens; a tag chosen earlier (from the address, a preset) stays on offer even when no row carries
 * it any more, so it can always be taken off here as well as on its chip.
 */
export function TagFilterButton({
  value,
  onChange,
}: {
  value: readonly string[];
  onChange: (tags: string[]) => void;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const { data } = useTransactionTags(open);
  const carried = data ?? [];
  const offered = [
    ...carried,
    ...value
      .filter((tag) => !carried.some((entry) => entry.tag === tag))
      .map((tag) => ({ tag, count: null })),
  ];
  const toggle = (tag: string) =>
    onChange(value.includes(tag) ? value.filter((x) => x !== tag) : [...value, tag]);

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        data-tag-filter=""
        className={cn(
          "inline-flex items-center gap-[6px] whitespace-nowrap rounded-full border px-[13px] py-[8px] text-[13px] transition-colors",
          value.length > 0
            ? "border-accent bg-accent/10 text-accent"
            : "border-border bg-bg-surface text-text-secondary hover:bg-bg-tint hover:text-text-primary",
        )}
      >
        <Tags size={11} strokeWidth={stroke16(1.3)} />
        {t("transactions.filterTags")}
        {value.length > 0 && (
          <span className="tabular inline-flex items-center rounded-full bg-text-primary px-[4px] text-[10.5px] font-medium leading-[17px] text-bg-base">
            {formatCount(value.length)}
          </span>
        )}
      </PopoverTrigger>
      <PopoverContent align="start" className="w-[280px] p-[12px]">
        {offered.length === 0 ? (
          <p className="text-[11.5px] text-text-muted">{t("transactions.tagsNone")}</p>
        ) : (
          <div className="flex flex-wrap gap-[6px]">
            {offered.map(({ tag, count }) => {
              const on = value.includes(tag);
              return (
                <button
                  key={tag}
                  type="button"
                  data-tag-option={tag}
                  aria-pressed={on}
                  onClick={() => toggle(tag)}
                  className={cn(
                    "inline-flex items-center gap-[4px] rounded-full border px-[9px] py-[3px] text-[11.5px] transition-colors",
                    on
                      ? "border-accent bg-accent/10 text-accent"
                      : "border-border bg-bg-surface text-text-secondary hover:border-accent hover:text-accent",
                  )}
                >
                  {tag}
                  {count !== null && (
                    <span className="tabular text-[10.5px] text-text-muted">
                      {formatCount(count)}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        )}
      </PopoverContent>
    </Popover>
  );
}
