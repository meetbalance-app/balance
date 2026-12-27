"use client";

import { useState } from "react";
import { Landmark } from "lucide-react";
import { cn } from "@/lib/utils";
import { stroke16 } from "@/lib/icon-stroke";

/**
 * THE BANK'S TILE, and WHAT IS IN IT DECIDES THE GROUND.
 *
 * Her rule, in one place because two copies of one rule always drift: a LOGO brings its own
 * colour, drawn for a light ground, so it stands on white in both themes — the single surface in
 * this app that does not move with the theme. A LETTER is our type in our ink, so it stands on
 * our own `--card2`. The two are branches of the same expression rather than two states, which
 * is what makes the white one reachable the moment a brand image resolves.
 *
 * White comes from `--logo-ground` and not from `bg-white`: the utility layer turns bg-white
 * into the card colour in dark, which is right for cards and wrong for exactly this tile.
 *
 * The logos are real: Enable Banking serves a brand image per bank, so the white branch is the
 * ordinary case and the letter is the fallback for a bank whose image does not load.
 */
const ABN_AMRO_LOGO_URL = "https://enablebanking.com/brands/NL/ABN%20AMRO/";

export function isAbnAmro(name?: string | null): boolean {
  if (!name) return false;
  const normalized = name.toLowerCase().replace(/[^a-z0-9]/g, "");
  return (
    normalized.includes("abnamro") || (normalized.includes("abn") && normalized.includes("amro"))
  );
}

export function normalizeBankName(name?: string | null): string | null {
  if (!name) return null;
  if (isAbnAmro(name)) return "ABN AMRO";
  return name;
}

function bankLogoUrl(name?: string | null, country?: string | null): string | null {
  if (isAbnAmro(name)) return ABN_AMRO_LOGO_URL;
  if (!name || !country) return null;
  return `https://enablebanking.com/brands/${encodeURIComponent(country)}/${encodeURIComponent(name)}/`;
}

export function BankLogo({
  name,
  country,
  warn,
  /**
   * What stands in when there is no logo. "glyph" is the accounts panel's long-standing bank
   * mark; "letter" is what her D4 draws — the bank's initial on `--card2`.
   */
  fallback = "glyph",
}: {
  name?: string | null;
  country?: string | null;
  warn?: boolean;
  fallback?: "glyph" | "letter";
}) {
  const [failed, setFailed] = useState(false);
  const normalizedName = normalizeBankName(name);
  const normalizedCountry = isAbnAmro(name) ? "NL" : country;
  const url = bankLogoUrl(normalizedName, normalizedCountry);

  if (url && !failed) {
    return (
      /* White in both themes, precisely because the content is not ours. 34 at --r2, the one
        tile size: 36 against 34 was two pixels and never a decision. */
      <span className="grid h-[34px] w-[34px] flex-shrink-0 place-items-center overflow-hidden rounded-pill border border-border-soft bg-logo-ground">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={url}
          alt={normalizedName ?? ""}
          className="w-full h-full object-contain p-1"
          onError={() => setFailed(true)}
        />
      </span>
    );
  }

  if (isAbnAmro(name)) {
    return (
      /* A LETTER, so --card2: this is our type in our colour, and it belongs on our ground. */
      <span className="grid h-[34px] w-[34px] flex-shrink-0 place-items-center overflow-hidden rounded-pill bg-bg-elevated text-text-secondary">
        <span className="text-[9px] font-semibold tracking-wide">{"ABN"}</span>
      </span>
    );
  }

  if (fallback === "letter") {
    return (
      <span className="grid h-[34px] w-[34px] flex-shrink-0 place-items-center rounded-pill bg-bg-elevated text-[13px] font-semibold text-text-secondary">
        {(normalizedName ?? "—").slice(0, 1).toUpperCase()}
      </span>
    );
  }

  return (
    <span
      className={cn(
        "grid h-[34px] w-[34px] flex-shrink-0 place-items-center rounded-pill",
        warn ? "bg-warn/10 text-warn" : "bg-accent/10 text-accent",
      )}
    >
      <Landmark size={16} strokeWidth={stroke16(1.3)} />
    </span>
  );
}
