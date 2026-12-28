/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: "class",
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // ── Balance semantic tokens (light + dark via CSS variables) ──
        background: "hsl(var(--background) / <alpha-value>)",
        foreground: "hsl(var(--foreground) / <alpha-value>)",
        card: {
          DEFAULT: "hsl(var(--background-card) / <alpha-value>)",
          foreground: "hsl(var(--foreground) / <alpha-value>)",
        },
        popover: {
          DEFAULT: "hsl(var(--popover) / <alpha-value>)",
          foreground: "hsl(var(--foreground) / <alpha-value>)",
        },
        input: "hsl(var(--input) / <alpha-value>)",
        "muted-foreground": "hsl(var(--muted-foreground) / <alpha-value>)",
        "accent-warm": "hsl(var(--accent-warm) / <alpha-value>)",
        "border-hover": "hsl(var(--border-hover) / <alpha-value>)",
        bg: {
          base: "rgb(var(--c-bg-base) / <alpha-value>)",
          surface: "rgb(var(--c-bg-surface) / <alpha-value>)",
          elevated: "rgb(var(--c-bg-elevated) / <alpha-value>)",
          tint: "rgb(var(--c-bg-tint) / <alpha-value>)",
          // The tile INSIDE a card — a holding, an asset, a nota row — and the ground of a
          // field. Her panel 34 gives both a colour of their own in each theme; before it the
          // post card was `bg-bg-elevated/35`, a composite nobody had chosen, and in dark it
          // came out DARKER than the card it sat on.
          postcard: "rgb(var(--c-bg-postcard) / <alpha-value>)",
          field: "rgb(var(--c-bg-field) / <alpha-value>)",
          segment: "rgb(var(--c-bg-segment) / <alpha-value>)",
          // The ground a FLOATING surface stands on — menu, popover, modal. Its own slot
          // because in dark it is LIGHTER than every card ground, which is why anything
          // measured against a card has to be re-pointed there (`.op-overlay`).
          overlay: "rgb(var(--c-bg-overlay) / <alpha-value>)",
          card: "hsl(var(--background-card) / <alpha-value>)",
          input: "hsl(var(--input) / <alpha-value>)",
        },
        border: {
          DEFAULT: "rgb(var(--c-border) / <alpha-value>)",
          strong: "rgb(var(--c-border-strong) / <alpha-value>)",
          soft: "rgb(var(--c-border-soft) / <alpha-value>)",
          // A hole has a top edge: in dark this line is LIGHTER than the field it encloses.
          field: "rgb(var(--c-border-field) / <alpha-value>)",
          // The hairline around a CARD, which is not the same line as a control's. The token
          // existed in both themes and had no utility, so cards borrowed --c-border — and in
          // dark those two are #1B212A and #242C35, a visibly heavier line on every card. In
          // light they are identical, which is exactly why a light-only check never caught it.
          card: "rgb(var(--card-line) / <alpha-value>)",
        },
        text: {
          primary: "rgb(var(--c-text-primary) / <alpha-value>)",
          secondary: "rgb(var(--c-text-secondary) / <alpha-value>)",
          muted: "rgb(var(--c-text-muted) / <alpha-value>)",
          subtle: "rgb(var(--c-text-subtle) / <alpha-value>)",
        },
        income: "rgb(var(--c-income) / <alpha-value>)",
        "income-soft": "rgb(var(--c-income-soft) / <alpha-value>)",
        expense: "rgb(var(--c-expense) / <alpha-value>)",
        "expense-soft": "rgb(var(--c-expense-soft) / <alpha-value>)",
        transfer: "rgb(var(--c-transfer) / <alpha-value>)",
        "transfer-soft": "rgb(var(--c-transfer-soft) / <alpha-value>)",
        accent: "rgb(var(--c-accent) / <alpha-value>)",
        "accent-soft": "rgb(var(--c-accent-soft) / <alpha-value>)",
        brand: "rgb(var(--c-accent) / <alpha-value>)",
        "brand-soft": "rgb(var(--c-brand-soft) / <alpha-value>)",
        "brand-ink": "rgb(var(--c-brand-ink) / <alpha-value>)",
        // The label colour ON an accent fill. Its own role rather than borrowing
        // bg-base: measured 5.55:1 on light accent against bg-base's 5.09:1, and in
        // dark the two happen to be equal — which is exactly how a borrowed token
        // stays unnoticed until the palette moves.
        "on-accent": "rgb(var(--on-accent) / <alpha-value>)",
        // The ground a bank LOGO stands on: white in both themes, because the mark is not
        // ours to recolour. Named, so the dark-mode bg-white net cannot take it back.
        "logo-ground": "rgb(var(--logo-ground) / <alpha-value>)",
        // Chrome is sage kept as a PLACE (R17b): the page header only, where no amount
        // stands next to it. Two carriers and no more — the avatar and the filled half
        // of the Alles/Zen switch. Anything below the header uses accent, which is ink.
        chrome: "rgb(var(--c-chrome) / <alpha-value>)",
        "on-chrome": "rgb(var(--on-chrome) / <alpha-value>)",
        // Control planes. Dark rule 1: a control carries a PLANE, not a border —
        // --ctl-line is `transparent` there, so the same markup gives a bordered chip
        // in light and a borderless plane in dark with no conditional class.
        "ctl-bg": "rgb(var(--ctl-bg) / <alpha-value>)",
        "ctl-bg2": "rgb(var(--ctl-bg2) / <alpha-value>)",
        // A control's HOVER plane. It existed as a variable and had no utility, so every
        // hover in the tree picked some other token that happened to look close.
        "ctl-bg-hover": "rgb(var(--ctl-bg-hover) / <alpha-value>)",
        // The "this one is chosen" pair — a fill and the ink that reads on it. Chosen is not
        // the same statement as accent-soft: a selected row is a state, not a brand surface.
        selected: {
          DEFAULT: "rgb(var(--c-selected-bg) / <alpha-value>)",
          text: "rgb(var(--c-selected-text) / <alpha-value>)",
        },
        "brand-cream": "rgb(var(--c-brand-cream) / <alpha-value>)",
        "brand-dot": "rgb(var(--c-brand-dot) / <alpha-value>)",
        "brand-dot-text": "rgb(var(--c-brand-dot-text) / <alpha-value>)",
        warn: "rgb(var(--c-warn) / <alpha-value>)",
        "warn-soft": "rgb(var(--c-warn-soft) / <alpha-value>)",
        // Budget-bar STATUS fills. A budget bar codes how you are doing against the budget,
        // never which category it is — that is already in the label. `bud-over` is the
        // expense role by definition (--bud-over is literally var(--c-expense)), so it has
        // no token of its own and no second value to drift from.
        "bud-ok": "rgb(var(--bud-ok) / <alpha-value>)",
        "bud-near": "rgb(var(--bud-near) / <alpha-value>)",
        // A switch states its position with colour, so both states carry their own pair.
        "toggle-track-off": "rgb(var(--toggle-track-off) / <alpha-value>)",
        "toggle-track-on": "rgb(var(--toggle-track-on) / <alpha-value>)",
        "toggle-knob": "rgb(var(--toggle-knob) / <alpha-value>)",
        "toggle-track-off-line": "rgb(var(--toggle-track-off-line) / <alpha-value>)",
        "toggle-knob-ring": "rgb(var(--toggle-knob-ring) / <alpha-value>)",
        danger: "rgb(var(--c-danger) / <alpha-value>)",
        "danger-soft": "rgb(var(--c-danger-soft) / <alpha-value>)",
        // Destructive FILL, separate from the danger ink so the two themes can
        // differ in lightness without the button losing weight (ADR-0017).
        "danger-fill": "rgb(var(--c-danger-fill) / <alpha-value>)",
        // Neutral by design — Papier has no hue for "system message".
        info: "rgb(var(--c-info) / <alpha-value>)",
        "info-soft": "rgb(var(--c-info-soft) / <alpha-value>)",
        // Categorical palette "Papier" — 4 lightness-ordered slots + "Other"
        // (ADR-0017). Four on purpose: with direct labelling carrying identity, a
        // 5th series folds into cat-neutral or takes a texture variant — never a
        // generated hue. Do not extend without re-running the palette gate.
        // The ten category FAMILIES (`--cat-*`, her zending of 14 September 2026)
        // are a separate series, not slots 5–14: they paint only a mark beside a
        // category's NAME and are reached as `rgb(var(--cat-<family>))` through
        // lib/category-family.ts — no utility here, so they cannot be spent on a
        // shape without a name. The palette gate holds their contrast.
        // Allocation ladder — composition, never semantics (v3.7 beleggingen.md).
        alloc: {
          1: "rgb(var(--alloc-1) / <alpha-value>)",
          2: "rgb(var(--alloc-2) / <alpha-value>)",
          3: "rgb(var(--alloc-3) / <alpha-value>)",
          4: "rgb(var(--alloc-4) / <alpha-value>)",
        },
        cat: {
          1: "rgb(var(--c1) / <alpha-value>)",
          2: "rgb(var(--c2) / <alpha-value>)",
          3: "rgb(var(--c3) / <alpha-value>)",
          4: "rgb(var(--c4) / <alpha-value>)",
          neutral: "rgb(var(--c-neutral) / <alpha-value>)",
        },
        // THE INSIGHTS MASTHEAD (her v4.12, brief §13): one dark field with three inks of its own,
        // and the ochre that marks the month being read. `insight-mark` is spent as TEXT only —
        // its dot and dashed line are SVG attributes — so the dual-use gate never has to ask it
        // for a `-text` twin. `--c-masthead-line` is an rgba and has no utility.
        masthead: "rgb(var(--c-masthead) / <alpha-value>)",
        "masthead-text": "rgb(var(--c-masthead-text) / <alpha-value>)",
        "masthead-muted": "rgb(var(--c-masthead-muted) / <alpha-value>)",
        "masthead-accent": "rgb(var(--c-masthead-accent) / <alpha-value>)",
        "insight-mark": "rgb(var(--c-insight-mark) / <alpha-value>)",
        "insight-mark-soft": "rgb(var(--c-insight-mark-soft) / <alpha-value>)",
      },
      textColor: {
        // Sage as TEXT resolves to the darkened --c-accent-text (ADR-0017); as a
        // fill or border it stays --c-accent. Splitting it here rather than at the
        // ~150 call sites keeps `text-accent` meaning "the readable sage".
        accent: "rgb(var(--c-accent-text) / <alpha-value>)",
        // Same split for danger, and for the same reason: the dark FILL is
        // deliberately quiet so border+icon+weight can carry the alarm, which makes
        // it unreadable as type. `text-danger` therefore means "the readable brick"
        // at ~90 call sites; `bg-danger` / `border-danger` keep the quiet fill.
        danger: "rgb(var(--c-danger-text) / <alpha-value>)",
        // Income is a DUAL-USE token — 157 text sites and 82 fill sites — and its fill
        // measured 3.76-4.36:1 as type across every ground in Linnen. Same split, same
        // reason. See ADR-0017 decision 9: any semantic colour used as BOTH text and
        // fill needs its own text variant, in BOTH themes.
        income: "rgb(var(--c-income-text) / <alpha-value>)",
        expense: "rgb(var(--c-expense-text) / <alpha-value>)",
        transfer: "rgb(var(--c-transfer-text) / <alpha-value>)",
        // Axis labels and comparison columns (v3.8 regels.md R3). The token existed; it had no
        // utility, so axis type reached for `subtle` — which R3 reserves for what you could
        // delete without the reader losing anything.
        "axis-tick": "rgb(var(--c-axis-tick) / <alpha-value>)",
        warn: "rgb(var(--c-warn-text) / <alpha-value>)",
        // `brand` is a pure alias of `accent` (see `colors` above), so it needs the
        // SAME text split — it did not get one, and that was a live AA failure:
        // `text-brand` resolved to the mark token #6f7f6e and measured 3.33-4.21:1
        // across every light ground it renders on, best case included. An alias that
        // shares a colour must share its role split, or the fix only covers half the
        // call sites. Dark is unaffected — there --c-accent-text IS --c-accent.
        brand: "rgb(var(--c-accent-text) / <alpha-value>)",
      },
      ringColor: {
        // Default focus ring → dark-brown ink (theme-aware), not Tailwind's blue.
        DEFAULT: "rgb(var(--c-text-primary) / 0.5)",
      },
      fontFamily: {
        // Both read `--font-sans`, which globals.css defines once as Next's self-hosted
        // Instrument Sans followed by the family name and the system fallbacks. Spelling the
        // stack out here as well is how the two drifted apart before: the token said Instrument
        // Sans, these arrays said Hanken, and nothing compared them.
        sans: ["var(--font-sans)"],
        display: ["var(--font-sans)"],
        // The logo wordmark, and nothing else (handoff v3.2). Deliberately NOT folded
        // into `display`: that family sets 13 mobile screen titles, and the handoff
        // scopes Lora to the wordmark.
        // One name for the wordmark face. Spelling the stack here as well is how the token
        // and the utility drifted apart everywhere else in this file.
        logo: ["var(--f-wordmark)"],
        // Serif figures (Cognac Noir dark theme only — see `.font-amount` in globals.css).
        serif: ["var(--font-newsreader)", "Newsreader", "Georgia", "serif"],
        // Reads the variable Next writes, exactly as `sans` and `logo` do above — spelling the
        // family name here instead is how this one lied for months: the array named JetBrains
        // Mono, nothing loaded it, and every `font-mono` site fell through to whatever monospace
        // the reader's machine happened to have. See `layout.tsx` for the measurement.
        mono: ["var(--font-mono)", "ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
      },
      // EIGHT sizes, and every alias lands on one of them (v4.0 OVERDRACHT §2).
      //
      // There were twenty-five in the tree. Her rounding rule is "nearest step, ties upward",
      // and the aliases follow it like anything else: 12.5/13.5/14/14.5 collapse to 13 because
      // they were all "a line in a list", 11 and 12 to 11.5 because they were all "secondary
      // text", everything under 10 to 9 because they were all axis labels.
      //
      // 9 stays its own bottom step and NEVER rounds up: folding it into 10.5 truncates the
      // category names in Geldstroom.
      //
      // Redefining the aliases rather than rewriting their 631 call sites is not a shortcut —
      // it is the only way the collapse holds. A rewritten call site can drift back; a scale
      // with no 14 in it cannot produce one.
      fontSize: {
        // Tailwind's own scale, re-pointed. base/lg both land on 17 and xl/2xl both on 23:
        // that collapse IS the change.
        xs: ["11.5px", { lineHeight: "16px" }],
        sm: ["13px", { lineHeight: "18px" }],
        base: ["17px", { lineHeight: "24px" }],
        lg: ["17px", { lineHeight: "24px" }],
        xl: ["23px", { lineHeight: "30px" }],
        "2xl": ["23px", { lineHeight: "30px" }],
        "3xl": ["30px", { lineHeight: "36px" }],
        // The semantic names. `label`, `title`, `hero` and `mega` are gone — all four had zero
        // call sites, and an unused size outside the scale is how a ninth one gets back in.
        caption: ["11.5px", { lineHeight: "16px", letterSpacing: "0.01em" }],
        table: ["13px", { lineHeight: "20px" }],
        body: ["13px", { lineHeight: "20px" }],
        heading: ["23px", { lineHeight: "30px", fontWeight: "600" }],
      },
      borderRadius: {
        input: "10px",
        card: "14px",
        xl2: "24px",
        pill: "9px",
        round: "9999px",
      },
      boxShadow: {
        // NOTE: do NOT add a `card` key here. A `card` color also exists (see
        // colors above), so `.shadow-card` collides with the generated shadow-
        // *color* utility, which sets --tw-shadow-color to the opaque card bg
        // and produces a pale halo (a "white dropshadow" in dark mode). Use
        // `shadow-soft` instead — identical value, no name collision.
        // A floating surface's own shadow, per theme — it is the only thing separating an
        // overlay from the page in dark, where the surface is LIGHTER than what it covers.
        overlay: "var(--shadow-overlay)",
        // The side panel's shadow falls LEFT, because the panel is anchored to the right edge.
        panel: "-14px 0 40px rgba(36, 32, 24, 0.2)",
        "card-hover": "0 2px 4px rgba(45,38,26,0.06), 0 14px 32px rgba(60,50,35,0.08)",
        premium: "0 1px 2px rgba(45,38,26,0.05), 0 12px 30px rgba(60,50,35,0.06)",
        soft: "0 1px 2px rgba(45,38,26,0.05), 0 8px 22px rgba(60,50,35,0.055)",
        ring: "0 0 0 4px rgba(111,127,110,0.16)",
        glow: "0 8px 28px -12px rgba(111,127,110,0.28)",
        "glow-income": "0 8px 28px -12px rgba(95,128,104,0.26)",
        "glow-expense": "0 8px 28px -12px rgba(181,120,107,0.24)",
      },
      backgroundImage: {
        "mesh-1":
          "radial-gradient(900px 500px at 100% -10%, rgb(var(--c-accent) / 0.06), transparent 60%), radial-gradient(800px 600px at -10% 110%, rgb(var(--c-income) / 0.05), transparent 60%)",
        "gradient-income":
          "linear-gradient(135deg, rgb(var(--c-income)) 0%, rgb(var(--c-transfer)) 100%)",
        "gradient-expense":
          "linear-gradient(135deg, rgb(var(--c-expense)) 0%, rgb(var(--c-warn)) 100%)",
        "gradient-savings":
          "linear-gradient(135deg, rgb(var(--c-transfer)) 0%, rgb(var(--c-accent)) 100%)",
      },
      // ONE LADDER, TWO CURVES — `SPEC/beweging.md` v5.0.
      //
      // The DEFAULT is what the ~285 unqualified `transition-colors` sites in this tree move on,
      // and that population is almost entirely hover and colour. So the default duration is
      // `--t-vinger` (everything under the cursor) and the default CURVE is plain `ease`, not
      // `--ease`: her rule 1 is that geometry gets `--ease` and colour and opacity get `ease`,
      // and a face that changes colour has no mass to decelerate.
      //
      // Geometry therefore names its curve: `ease-vorm`. Naming it rather than spelling it keeps
      // `check-motion-ladder.mjs` able to see it — a bare `ease-out` is a second opinion about
      // how this product decelerates, and the gate refuses one.
      transitionTimingFunction: {
        DEFAULT: "ease",
        vorm: "var(--ease)",
        weg: "var(--ease-weg)",
      },
      transitionDuration: { DEFAULT: "var(--t-vinger)" },
      keyframes: {
        // THE LIFT. 1.2 degrees and 1.02, off her drag study. `toestanden.json` says "the drag
        // shadow, nothing further" and drops the tilt (rank 3 over rank 4) — the owner has
        // overruled that cell and wants the tilt, and it costs her decision nothing: v4.8 says
        // the board stands still and only the card in your hand moves, which is exactly the one
        // element this turns. It unwinds to flat over the fall, so the card lands square.
        "card-lift": {
          "0%": { transform: "rotate(0deg) scale(1)" },
          "100%": { transform: "rotate(1.2deg) scale(1.02)" },
        },
        shimmer: {
          "0%": { backgroundPosition: "-200% 0" },
          "100%": { backgroundPosition: "200% 0" },
        },
        "fade-up": {
          "0%": { opacity: "0", transform: "translateY(6px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
        "sheet-up": {
          "0%": { transform: "translateY(100%)" },
          "100%": { transform: "translateY(0)" },
        },
        // No transform on purpose. A dialog interrupts; it does not travel.
        "dialog-in": {
          "0%": { opacity: "0" },
          "100%": { opacity: "1" },
        },
        // The card menu arriving — her one sanctioned pair of movements on a single face.
        "menu-in": {
          "0%": { opacity: "0", transform: "translateY(4px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
        // The insert line leaving, over the same 160ms as everything else the drop sets going.
        "line-out": {
          "0%": { opacity: "1" },
          "100%": { opacity: "0" },
        },
      },
      animation: {
        // A loop has a PERIOD, not a duration — `--loop-skelet`, kept apart from the five rungs
        // for exactly that reason. 1.8s was a literal with nothing behind it to check it against.
        shimmer: "shimmer var(--loop-skelet) linear infinite",
        // The lift is the one thing in your hand, so it answers like a press: `--t-tik`.
        "card-lift": "card-lift var(--t-tik) var(--ease) forwards",
        // Geometry, all three: `--t-vorm` on `--ease`. `fade-up` and `sheet-up` both travel, and
        // `line-out` is the insert line leaving with the drop.
        "fade-up": "fade-up var(--t-vorm) var(--ease)",
        "sheet-up": "sheet-up var(--t-vorm) var(--ease)",
        // No transform: a dialog interrupts, it does not travel — so this is opacity alone, and
        // opacity is content arriving. `--t-vlak`, on `ease`, and it loses `ease-out` with it.
        "dialog-in": "dialog-in var(--t-vlak) ease",
        "line-out": "line-out var(--t-vorm-weg) var(--ease-weg) forwards",
        "menu-in": "menu-in var(--t-vlak) ease",
      },
    },
  },
  plugins: [],
};
