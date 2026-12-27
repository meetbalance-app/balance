"use client";

import { useMemo, useRef, useState } from "react";
import { ChevronDown, Search } from "lucide-react";
import { CATEGORY_ICON_OPTIONS, getCategoryIconOption } from "@/lib/category-icons";
import { cn } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { useDismissable } from "@/lib/use-dismissable";

interface IconPickerProps {
  value: string | null | undefined;
  onChange: (icon: string) => void;
  disabled?: boolean;
  className?: string;
  compact?: boolean;
}

export function IconPicker({
  value,
  onChange,
  disabled = false,
  className,
  compact = false,
}: IconPickerProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const rootRef = useRef<HTMLDivElement>(null);
  const t = useT();

  const selected = getCategoryIconOption(value);

  useDismissable({ open, onClose: () => setOpen(false), inside: [rootRef] });

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) {
      return CATEGORY_ICON_OPTIONS;
    }
    return CATEGORY_ICON_OPTIONS.filter(
      (option) => option.label.toLowerCase().includes(needle) || option.value.includes(needle),
    );
  }, [query]);

  return (
    <div ref={rootRef} className={cn("relative", className)}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        disabled={disabled}
        className={cn(
          "flex h-8 items-center gap-1.5 rounded-input border border-border bg-bg-surface px-2 text-text-secondary transition-colors",
          "hover:border-border-strong hover:text-text-primary disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]",
          compact ? "w-9 justify-center px-0" : "min-w-[122px]",
        )}
      >
        <selected.Icon size={14} />
        {!compact && (
          <>
            <span className="truncate text-xs">{selected.label}</span>
            <ChevronDown size={12} className="ml-auto" />
          </>
        )}
      </button>

      {open && (
        <div className="absolute left-0 top-full z-50 mt-1.5 w-[320px] rounded-card border border-border bg-bg-surface p-2.5 shadow-soft">
          {/* The ring belongs to the bordered box, not to the transparent input in it — same reading
              of her `invoerveld.rust` as the transactions search. */}
          <div className="mb-2 flex items-center gap-2 rounded-input border border-border bg-bg-elevated px-2 py-1.5 focus-within:outline focus-within:outline-2 focus-within:outline-offset-1 focus-within:outline-[color:rgb(var(--focus-ring))]">
            <Search size={13} className="text-text-muted" />
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={t("settings.iconSearchPlaceholder")}
              className="w-full bg-transparent text-xs text-text-primary outline-none placeholder:text-text-muted"
            />
          </div>

          <div className="grid max-h-56 grid-cols-5 gap-1 overflow-y-auto pr-1">
            {filtered.map((option) => {
              const active = option.value === selected.value;
              return (
                <button
                  key={option.value}
                  type="button"
                  onClick={() => {
                    onChange(option.value);
                    setOpen(false);
                  }}
                  title={option.label}
                  className={cn(
                    "flex h-10 items-center justify-center rounded-input border transition-colors",
                    active
                      ? "border-accent bg-accent-soft text-accent"
                      : "border-border bg-bg-elevated text-text-secondary hover:border-border-strong hover:text-text-primary",
                  )}
                >
                  <option.Icon size={16} />
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
