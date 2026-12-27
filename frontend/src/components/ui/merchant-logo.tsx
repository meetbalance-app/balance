interface MerchantAvatarProps {
  name?: string | null;
  size?: number;
  className?: string;
  muted?: boolean;
  /**
   * The fill, when the bubble is standing in for something that HAS a colour — in the
   * transactions list that is the row's category, which is what the delivered dashboard paints
   * these with. Left out, the avatar stays the calm monochrome one.
   */
  fill?: string | null;
}

/**
 * Two letters, and a one-word name gives its first two rather than its first one.
 *
 * "Vattenfall" and "Vitens" both reduced to "V", so two rows in one list carried the same tile —
 * and a mark that is the same for two things is doing no work at all. Two words still give their
 * two initials ("Lease Gemak" is LG); it is the single-word case that had nothing to fall back on.
 */
function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) return "";
  if (words.length === 1) return (words[0] ?? "").slice(0, 2).toUpperCase();
  return words
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase() ?? "")
    .join("");
}

/**
 * Pick the ink that READS on a given fill, rather than assuming one.
 *
 * The delivered mock puts `--on-accent` on every bubble, which works on the two dark ladder
 * slots and disappears on the two light ones (`--c3` #A88C5C, `--c4` #D8CFBC). Her own file
 * shows the failure: one avatar there has no fill at all and a near-white letter on it. So the
 * fill decides the ink — WCAG relative luminance, the same measure the palette gate uses.
 */
function inkFor(fill: string): string {
  const m = fill.match(/#?([0-9a-f]{6})\b/i) ?? fill.match(/(\d+),\s*(\d+),\s*(\d+)/);
  let rgb: number[];
  if (m && m[1] && m[1].length === 6) {
    rgb = [0, 2, 4].map((i) => parseInt(m[1]!.slice(i, i + 2), 16));
  } else if (m && m.length >= 4) {
    rgb = [Number(m[1]), Number(m[2]), Number(m[3])];
  } else {
    return "rgb(var(--on-accent))";
  }
  const lum = rgb
    .map((v) => v / 255)
    .map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
    .reduce((acc, v, i) => acc + v * [0.2126, 0.7152, 0.0722][i]!, 0);
  return lum > 0.45 ? "rgb(var(--c-text-primary))" : "rgb(var(--on-accent))";
}

/**
 * A calm initial-circle avatar for a counterparty/merchant.
 * (Merchant logos were removed — the app intentionally shows clean initials.)
 */
export function MerchantLogo({
  name,
  size = 20,
  className = "",
  muted = false,
  fill = null,
}: MerchantAvatarProps) {
  const label = name ? initials(name) : "";
  if (!label) return null;

  return (
    <span
      className={`inline-flex flex-shrink-0 items-center justify-center rounded-full font-medium ${
        fill
          ? ""
          : muted
            ? "bg-bg-elevated text-text-muted"
            : "bg-text-primary/[0.09] text-text-secondary"
      } ${className}`}
      style={{
        width: size,
        height: size,
        // Rounded to the half-pixel: 26 x 0.385 is 10.01, and a type size that is 0.01px off
        // is a difference the probe reports forever and no eye will ever see.
        fontSize: Math.round(size * 0.385 * 2) / 2,
        // R3b: a fill series is not a text ground. This bubble used to take the CATEGORY colour
        // and print initials on it, which is the case the rule names — white on --c4 measures
        // 1.48. And per v4.2 the ring is a SHAPE, not an identity: it claimed one per
        // counterparty, of which a period holds seventy, and four tones cannot carry seventy
        // things. The initials are the identity; the ring only says "this is one of those".
        boxShadow: "inset 0 0 0 1px rgb(var(--c-border-strong))",
        ...(fill ? { background: fill, color: inkFor(fill) } : {}),
      }}
      aria-hidden="true"
    >
      {label}
    </span>
  );
}
