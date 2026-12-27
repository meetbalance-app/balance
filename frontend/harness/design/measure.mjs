/**
 * Measures the same elements on both sides and prints the differences as a list.
 *
 * "It matches" is not a finding — a report has to name each difference and say whether it is
 * deliberate or missed. So this reads real geometry and computed styles rather than eyeballing
 * a screenshot, and prints one row per property that actually differs.
 *
 * Run from `frontend/`:
 *   PLAYWRIGHT_BROWSERS_PATH=./.playwright-browsers node harness/design/measure.mjs
 */
import { chromium } from "playwright";
import { loadConfig, fontMapBanner } from "./config.mjs";
import { openReference, openApp } from "./render.mjs";

/**
 * Elements are found STRUCTURALLY, never by text equality.
 *
 * Matching on `textContent === "Inkomen"` looked reasonable and silently resolved to a category
 * name in a chart legend further down the page, producing a confident table of nonsense. A
 * micro-label is instead "small, uppercase, carrying the designer's .09em tracking", and a
 * cell's value is the largest type inside the same flex column. That definition holds on both
 * documents without either needing test ids.
 */
const PROBE = (yCap) => {
  const r1 = (n) => Math.round(n * 10) / 10;
  const px = (v) => (v === "normal" ? 0 : parseFloat(v));

  // VISIBILITY IS THE DEFAULT, not a per-measurement afterthought. The app ships a phone variant
  // and a desktop variant of the same card, both present in the DOM, and the hidden one usually
  // comes first. Four separate measurements this project silently read the invisible copy — the
  // stat cells, a chart arrow, the column height. A zero-area rect catches all of them, so the
  // test lives here and everything downstream inherits it.
  const visible = (e) => {
    const r = e.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };

  const labels = [...document.querySelectorAll("*")].filter((e) => {
    // NOT `children.length === 0`: labels wrap an inline <svg> beside their text, and a
    // childless test drops exactly the cells this exists to measure.
    if (![...e.children].every((c) => c.tagName.toLowerCase() === "svg")) return false;
    const t = (e.textContent || "").trim();
    if (!t || t.length > 28) return false;
    if (!visible(e) || e.getBoundingClientRect().y > yCap) return false;
    const s = getComputedStyle(e);
    return (
      s.textTransform === "uppercase" && px(s.letterSpacing) > 0.7 && parseFloat(s.fontSize) < 13
    );
  });

  const column = (el) => {
    let n = el.parentElement;
    while (n && n !== document.body) {
      const s = getComputedStyle(n);
      if (s.display === "flex" && s.flexDirection === "column") return n;
      n = n.parentElement;
    }
    return el.parentElement;
  };

  const card = (el) => {
    let n = el;
    while (n && n !== document.body) {
      const s = getComputedStyle(n);
      if (parseFloat(s.borderTopLeftRadius) >= 10 && s.backgroundColor !== "rgba(0, 0, 0, 0)")
        return n;
      n = n.parentElement;
    }
    return null;
  };

  const biggest = (root) => {
    let best = null;
    for (const e of root.querySelectorAll("*")) {
      if (e.children.length || !(e.textContent || "").trim() || !visible(e)) continue;
      const size = parseFloat(getComputedStyle(e).fontSize);
      if (!best || size > best.size) best = { el: e, size };
    }
    return best?.el ?? null;
  };

  const type = (e) => {
    if (!e) return null;
    const s = getComputedStyle(e);
    return {
      text: (e.textContent || "").trim().slice(0, 24),
      size: s.fontSize,
      weight: s.fontWeight,
      // "sans-serif" CONTAINS "serif", so testing the raw stack answered yes for every
      // element inheriting the body fallback — the row could never report a difference. Drop the
      // sans- forms first, then look for the families the design actually sets.
      serif: /newsreader|georgia|lora|serif/i.test(
        s.fontFamily.replace(/sans-serif|ui-sans-serif/gi, ""),
      )
        ? "yes"
        : "no",
      track: s.letterSpacing,
      color: s.color,
    };
  };

  const box = (e) => {
    if (!e) return null;
    const s = getComputedStyle(e);
    const r = e.getBoundingClientRect();
    return { w: r1(r.width), h: r1(r.height), pad: s.padding, radius: s.borderTopLeftRadius };
  };

  // Two VISIBLE elements sharing a label means the probe cannot know which is meant. Taking
  // .first() is how a measurement quietly describes the wrong element; refuse instead.
  const counts = new Map();
  for (const l of labels) {
    const k = (l.textContent || "").trim();
    counts.set(k, (counts.get(k) ?? 0) + 1);
  }
  const ambiguous = [...counts].filter(([, n]) => n > 1).map(([k]) => k);
  if (ambiguous.length) {
    throw new Error(
      `Ambiguous label(s) with more than one VISIBLE match: ${ambiguous.join(", ")}. ` +
        `Narrow the probe — do not fall back to .first().`,
    );
  }

  return labels.map((l) => ({
    label: (l.textContent || "").trim(),
    micro: type(l),
    value: type(biggest(column(l))),
    card: box(card(l)),
  }));
};

/**
 * WHICH properties can be compared on WHICH cell.
 *
 * The reference is a static mock with fixed figures. Its numbers are June's, so on any other
 * month `ref=€ 24,4K app=€ 25,9K` is two different datasets, not a difference — and a
 * value's COLOUR is data-driven too, because a positive cashflow is ink where a negative one
 * is clay. Comparing those across periods manufactures findings and buries the real ones.
 *
 * STRUCTURAL properties hold on every cell regardless of the data: the micro-label's type and
 * colour, the value's size, weight and face, the card's box. Those are the design.
 * DATA-DEPENDENT ones are only meaningful on the cell whose month the mock was drawn from.
 */
const STRUCTURAL = {
  label: ["size", "weight", "track", "color"],
  value: ["size", "weight", "serif"],
  card: ["h", "pad", "radius"],
};
const DATA_DEPENDENT = { value: ["color", "text"] };

export function diff(refRows, appRows, { includeData = true } = {}) {
  const key = (x) => x.label.toLowerCase();
  const app = Object.fromEntries(appRows.map((x) => [key(x), x]));
  const findings = [];

  for (const r of refRows) {
    const a = app[key(r)];
    if (!a) {
      findings.push({ where: r.label, what: "element", ref: "present", app: "NOT FOUND" });
      continue;
    }
    // Same invisible-space normalisation as the data assert: Intl puts U+00A0 after the
    // currency symbol, so "€ 285" and "€ 285" compare unequal and EVERY amount reports a
    // phantom difference. A diff tool that cries wolf on characters nobody can see is worse
    // than no diff tool — the real findings drown in it.
    const flatten = (v) => String(v).replace(/[\u00a0\u202f\u2009]/g, " ");
    const cmp = (where, what, rv, av) => {
      if (rv === undefined || av === undefined) return;
      if (flatten(rv) !== flatten(av)) findings.push({ where, what, ref: rv, app: av });
    };
    for (const k of STRUCTURAL.label) cmp(`${r.label} · label`, k, r.micro?.[k], a.micro?.[k]);
    for (const k of STRUCTURAL.value) cmp(`${r.label} · value`, k, r.value?.[k], a.value?.[k]);
    for (const k of STRUCTURAL.card) cmp(`${r.label} · card`, k, r.card?.[k], a.card?.[k]);
    if (includeData) {
      for (const k of DATA_DEPENDENT.value)
        cmp(`${r.label} · value`, k, r.value?.[k], a.value?.[k]);
    }
  }
  return findings;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const cfg = loadConfig();
  const browser = await chromium.launch();
  const yCap = cfg.viewport.height * 0.7;

  const ref = await openReference(browser, cfg);
  const refRows = await ref.evaluate(PROBE, yCap);

  const app = await openApp(browser, cfg);
  const appRows = await app.evaluate(PROBE, yCap);
  await browser.close();

  const findings = diff(refRows, appRows);
  const banner = fontMapBanner(cfg);
  console.log(`\nCompared ${refRows.length} labelled surfaces at ${cfg.viewport.width}px.`);
  if (banner) console.log(banner);
  console.log("");
  if (!findings.length) {
    console.log("No measured differences. Note this covers type, colour, card box and card");
    console.log("radius — NOT icon glyphs, spacing between cards, or anything below the fold.");
  } else {
    for (const f of findings) {
      console.log(
        `  ${f.where.padEnd(34)} ${f.what.padEnd(7)} ref=${String(f.ref).padEnd(24)} app=${f.app}`,
      );
    }
    console.log(`\n${findings.length} difference(s). Each needs a verdict: deliberate or missed.`);
  }
}

export { PROBE };
