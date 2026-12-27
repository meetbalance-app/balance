/* ─── Palette (Linnen tokens) — the legal pages and the waitlist form.
   The home page has colours of its own (page.css).

   ALIGNED TO THE PRODUCT'S OWN TOKENS, 7 September 2026. The landing had its own rendition of
   Linnen and it had drifted: measured against `frontend/src/app/globals.css`, the ink was dE 8.67
   away, the brand green dE 9.18, the body text dE 3.71 — one product speaking in two palettes on
   the page that sells it. It surfaced from the hero delivery, whose every colour turned out to be
   a live app token rather than a proposal: --c-bg-base, --c-bg-surface, --c-border,
   --c-border-strong, --c-text-primary, --c-text-secondary, --c-text-subtle and --c-chrome. So the
   seven her hero names move to the app's values; SAGE and CLAY below are the landing's own. */
export const INK = '#241e16', INK2 = '#574e42', MUTED = '#8c8175';
/* Between INK2 and MUTED on the ladder, and the app calls it --c-text-muted. Her revised caption
   block sets its two uppercase lines in it; MUTED above is the app's --c-text-subtle, which is
   decorative and does not carry a sentence. */
export const INK3 = '#6e6355';
/* FRISSER LICHT, her answer of 25 September 2026 (evening): the app's rule, C x 0.65 in OKLCH, so
   whoever goes from here into the app lands on the same floor. BG is the app's floor, TINT the
   card at rest; SURFACE follows the rule. */
export const BG = '#f3f0ec', SURFACE = '#fbfaf7', TINT = '#f6f4f1';
export const SAGE = '#556b57', CLAY = '#b5786b';
/* THE RULES FOLLOW TOO (the owner, 27 September 2026: "the same for the landing"). The floor moved
   with her answer of 25 September; the hairlines stayed on the warmer values the app left, so
   every card edge and rule on the page read a step yellower than the app beside it. These are the
   app's --c-border, --c-border-soft and --c-border-strong now. */
export const BORDER = '#e1ded6', SOFT = '#ece9e3';
export const BORDER_STRONG = '#cfcbc1';   // --c-border-strong, the edge of a control

/* The soft rule between rows — the legal pages' tables. */
export const CHIP_SCALE_BD = '#ece9e3';  // = --c-border-soft
/* The body text of the legal pages — a step darker than INK2, which she uses for the page's
   own prose. Not an app token: the app has no card-body role. */
export const INK_BODY = '#3e372e';
/* THE LEGAL PAGES' PLACEHOLDERS (#487), in the ochre of her concept band on the same delivery: a
   detail the owner has not supplied yet is shown in these, so it cannot pass for a real one. Hers,
   not app tokens: the app has no draft state. */
export const DRAFT_BG = '#f7f1e4', DRAFT_BORDER = '#d8c9a6', DRAFT_INK = '#7a6030';
export const DOT = '#b1a07f';              // brand tan dot
/* Newsreader — the app's own serif: the headings of the legal pages. */
export const SERIF_DISPLAY = "'Newsreader', Georgia, serif";
