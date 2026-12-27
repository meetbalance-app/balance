"use client";

import { MoneyInput } from "@/components/ui/money-input";
import { FieldRefusal, REFUSED_RING } from "@/components/ui/field-refusal";
import { useT } from "@/lib/i18n/context";
import { cn } from "@/lib/utils";

/**
 * THE PURCHASE PRICE FIELD (#1088, owner's decision of 19 September 2026, form A): only
 * `cost_basis`, in the form — no purchase date, no `manual_assets`. Its own module so the holding's
 * row (a money-guard file) mounts it in one line; the label, the key and the input live here.
 * Money is drafted as the reader typed it and parsed by the row on save, like the value.
 */
export function CostBasisField({
  value,
  onValueChange,
  className,
  refusalId,
}: {
  value: string;
  onValueChange: (raw: string) => void;
  className: string;
  /** Set while the typed price cannot be read: the field then refuses it under itself (her
   *  answer B1 of 24 September 2026). The row decides; this only draws it. */
  refusalId?: string;
}) {
  const t = useT();
  return (
    <div>
      <label className="block space-y-1">
        <p className="label-micro">{t("settings.investments.costBasis")}</p>
        <MoneyInput
          value={value}
          onValueChange={onValueChange}
          aria-label={t("settings.investments.costBasis")}
          aria-invalid={refusalId ? true : undefined}
          aria-describedby={refusalId}
          className={cn(className, refusalId && REFUSED_RING)}
        />
      </label>
      {refusalId && <FieldRefusal id={refusalId}>{t("common.amountUnreadable")}</FieldRefusal>}
    </div>
  );
}
