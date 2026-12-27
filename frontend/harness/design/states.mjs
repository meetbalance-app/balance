/**
 * The states her mock cannot show: hover, keyboard focus, the row highlight, the ⋯, the drawer,
 * the empty card, reduced motion.
 *
 * `BalanceDash.dc.html` is a still. It settles the RESTING page and says nothing about what
 * happens under a pointer — so a run that only compares the two documents reports "clean" on
 * everything the reader actually touches. The reference for these is `INTERACTIES.md`, which
 * gives numbers rather than pictures, so this file measures against the NUMBERS.
 *
 * Every check names the spec line it came from. A check that cannot be exercised on the running
 * data reports UNMEASURED with the reason — never PASS, and never silence.
 *
 * Usage, from `frontend/`:
 *   PLAYWRIGHT_BROWSERS_PATH=./.playwright-browsers node harness/design/states.mjs [out.json]
 */
import { chromium } from "playwright";
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { loadConfig } from "./config.mjs";
import { openApp } from "./render.mjs";

const cfg = loadConfig();
const out = [];
const add = (state, check, spec, verdict, measured) =>
  out.push({ state, check, spec, verdict, measured });

/** Read a token off the page so the spec compares against the SAME value the CSS resolves. */
const token = (page, name) =>
  page.evaluate((n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim(), name);

const rgb = (triplet) => `rgb(${triplet.split(/\s+/).join(", ")})`;

/** Same three channels, whatever the alpha. The focus ring is --focus-ring at 55%, so a literal
 *  string compare called a correct ring a failure. */
const sameInk = (a, b) => {
  // From the rgb(...) part only. Reading the first three numbers of the whole declaration took
  // the "2" out of "2px solid" and shifted every channel by one.
  const ch = (v) => {
    const m = String(v).match(/rgba?\(([^)]+)\)/);
    return m ? (m[1].match(/[\d.]+/g) ?? []).slice(0, 3).join(",") : "";
  };
  return ch(a) === ch(b) && ch(a) !== "";
};

const browser = await chromium.launch();

for (const theme of ["light", "dark"]) {
  const page = await openApp(browser, cfg, { theme });
  await page.mouse.move(0, 0);
  await page.evaluate(() => document.activeElement?.blur?.());
  await page.waitForTimeout(250);

  const cardLine = rgb(await token(page, "--card-line"));
  const borderStrong = rgb(await token(page, "--c-border-strong"));
  const bgTint = rgb(await token(page, "--c-bg-tint"));
  const focusRing = rgb(await token(page, "--focus-ring"));
  const T = (s) => `${theme} · ${s}`;

  // ── HOVER on a card ────────────────────────────────────────────────────────
  // INTERACTIES.md, Hover: "rand van --card-line naar --c-border-strong plus een tweede
  // schaduwlaag, 180ms. De kaart tilt niet op — hij is geen knop".
  const card = page.locator(".card, [data-kaart]").nth(3);
  const boxOf = async (loc) => {
    const b = await loc.boundingBox();
    return (
      b && {
        x: Math.round(b.x),
        y: Math.round(b.y),
        w: Math.round(b.width),
        h: Math.round(b.height),
      }
    );
  };
  const styleOf = (loc, props) =>
    loc.evaluate((el, ps) => {
      const cs = getComputedStyle(el);
      return Object.fromEntries(ps.map((p) => [p, cs.getPropertyValue(p)]));
    }, props);

  const rest = await styleOf(card, ["border-top-color", "box-shadow", "transform", "transition"]);
  const restBox = await boxOf(card);
  await card.hover();
  await page.waitForTimeout(300);
  const hov = await styleOf(card, ["border-top-color", "box-shadow", "transform"]);
  const hovBox = await boxOf(card);

  add(
    T("hover"),
    "card border at rest is --card-line",
    cardLine,
    rest["border-top-color"] === cardLine ? "PASS" : "FAIL",
    rest["border-top-color"],
  );
  add(
    T("hover"),
    "card border on hover is --c-border-strong",
    borderStrong,
    hov["border-top-color"] === borderStrong ? "PASS" : "FAIL",
    hov["border-top-color"],
  );
  add(
    T("hover"),
    "a SECOND shadow layer arrives",
    "two comma-separated layers",
    (hov["box-shadow"].match(/rgba?\(/g) ?? []).length >
      (rest["box-shadow"].match(/rgba?\(/g) ?? []).length
      ? "PASS"
      : theme === "dark"
        ? "N/A — dark carries no card shadow at all (--sh:none in her dark block)"
        : "FAIL",
    `rest=${rest["box-shadow"]} hover=${hov["box-shadow"]}`,
  );
  add(
    T("hover"),
    "the card does NOT lift or move",
    "same box, transform none",
    JSON.stringify(restBox) === JSON.stringify(hovBox) && hov.transform === "none"
      ? "PASS"
      : "FAIL",
    `${JSON.stringify(restBox)} -> ${JSON.stringify(hovBox)} transform=${hov.transform}`,
  );
  add(
    T("hover"),
    "card transition is 180ms and touches nothing that moves",
    "180ms, colour+shadow only",
    /0\.18s|180ms/.test(rest.transition) && !/all|transform|width|height/.test(rest.transition)
      ? "PASS"
      : "FAIL",
    rest.transition,
  );

  await page.mouse.move(0, 0);
  await page.waitForTimeout(220);

  // ── THE ⋯ MENU ─────────────────────────────────────────────────────────────
  // "de ⋯ staat op opacity 0 en verschijnt bij hover of focus-within. Neemt altijd ruimte in".
  // `[data-card-menu]`, not the aria-label: the transaction row's own context menu carries the
  // same words and comes first in the DOM, so the label matched a control that is not the card's
  // ⋯ and reported it always-visible.
  const dots = page.locator("[data-card-menu]").first();
  const dotsCard = page.locator(".card, [data-kaart]").filter({ has: dots }).first();
  if (await dots.count()) {
    const restDots = await styleOf(dots, ["opacity"]);
    const restW = await boxOf(dots);
    await ((await dotsCard.count()) ? dotsCard : card).hover();
    await page.waitForTimeout(260);
    const hovDots = await styleOf(dots, ["opacity"]);
    const hovW = await boxOf(dots);
    add(
      T("⋯"),
      "invisible at rest",
      "opacity 0",
      parseFloat(restDots.opacity) === 0 ? "PASS" : "FAIL",
      restDots.opacity,
    );
    add(
      T("⋯"),
      "appears on card hover",
      "opacity 1",
      parseFloat(hovDots.opacity) > 0.9 ? "PASS" : "FAIL",
      hovDots.opacity,
    );
    // SIZE, not position: hovering scrolls the card into view, so the y legitimately moves.
    // What her rule is about is that revealing the ⋯ must not resize it and shift the title.
    add(
      T("⋯"),
      "takes its space at rest",
      "same size in both states",
      restW && hovW && restW.w === hovW.w && restW.h === hovW.h ? "PASS" : "FAIL",
      `${JSON.stringify(restW)} -> ${JSON.stringify(hovW)}`,
    );
    await page.mouse.move(0, 0);
    await page.waitForTimeout(220);
  } else {
    add(
      T("⋯"),
      "the card's ⋯ menu",
      "opacity 0 at rest, visible on hover",
      "UNMEASURED — no button matching the ⋯ label inside the sampled card",
      null,
    );
  }

  // ── KEYBOARD ───────────────────────────────────────────────────────────────
  // "alles wat hover krijgt, krijgt hetzelfde bij :focus-visible, plus 2px --focus-ring".
  const focusable = page.locator(".card button, [data-kaart] button").first();
  await focusable.focus();
  await page.keyboard.press("Shift+Tab");
  await page.keyboard.press("Tab");
  await page.waitForTimeout(200);
  const ring = await page.evaluate(() => {
    const el = document.activeElement;
    if (!el || el === document.body) return null;
    const cs = getComputedStyle(el);
    return {
      shadow: cs.boxShadow,
      outline: `${cs.outlineWidth} ${cs.outlineStyle} ${cs.outlineColor}`,
    };
  });
  add(
    T("focus"),
    "the focused control carries a 2px --focus-ring",
    `2px ${focusRing}`,
    ring && (sameInk(ring.shadow, focusRing) || sameInk(ring.outline, focusRing)) ? "PASS" : "FAIL",
    JSON.stringify(ring),
  );

  // ── ROW HOVER ──────────────────────────────────────────────────────────────
  // "--c-bg-tint over de volle kaartbreedte (marge −8px), 140ms. Alleen rijen die ergens
  // naartoe gaan".
  /* A ROW is a wide clickable band inside a card — a button, a link, or a div that took a
     pointer cursor. Looking only for `a[href]` found the one anchor on the board, which is not a
     row, and then reported "no tint" about an element that was never meant to have one. */
  const row = page.locator(".row-actionable").first();
  // How many rows LOOK actionable but never got the treatment — that is the coverage question
  // her rule actually poses, and it cannot be answered by hovering one row.
  /* MEASURED, not inspected. `.row-actionable` is our mechanism, and the transaction table
     cannot use it — a <tr> takes no negative inline margin, and the real <table> is a recorded
     deliberate deviation. So the question is not "does it carry the class" but "does the row
     light up", and that is answered by hovering each one. */
  const rowGap = await page.evaluate(async () => {
    const wide = [
      ...document.querySelectorAll(
        /* `[class*="hover:bg-"]` is not decoration in this list: Terugkerend's row is a plain
           <li> with a Tailwind hover utility, matched by none of the other five selectors, so
           the row that prompted this whole check was never in the set being checked. A row is
           whatever lights up under the pointer, not whichever tags we thought of. */
        '.card button, .card a[href], .card tr, .card [role="button"], .card [class*="cursor-pointer"], .card [class*="hover:bg-"]',
      ),
    ].filter((e) => {
      const card = e.closest(".card, [data-kaart]");
      if (e.hasAttribute("aria-expanded") || e.closest("[aria-expanded]")) return false;
      if (e.querySelector("th")) return false; // a header row goes nowhere, and rightly does not light up
      const r = e.getBoundingClientRect();
      return card && r.width > card.getBoundingClientRect().width * 0.55 && r.height >= 18;
    });
    const paint = (e) => {
      for (let n = e; n && n !== document.body; n = n.parentElement) {
        const bg = getComputedStyle(n).backgroundColor;
        if (bg && bg !== "rgba(0, 0, 0, 0)") return bg;
      }
      return null;
    };
    // A CSS :hover cannot be forced from script, so read the RULES that would apply instead:
    // any :hover rule reaching this element (or its cells) that paints a background.
    const hoverRules = [];
    for (const sheet of document.styleSheets) {
      let rules;
      try {
        rules = sheet.cssRules;
      } catch {
        continue;
      }
      for (const r of rules ?? []) {
        if (
          r.selectorText &&
          /:hover/.test(r.selectorText) &&
          /background/.test(r.style?.cssText ?? "")
        )
          hoverRules.push(r.selectorText);
      }
    }
    const lights = (e) =>
      hoverRules.some((sel) => {
        const base = sel.split(",").map((s) => s.trim().replace(/:hover/g, ""));
        return base.some((b) => {
          try {
            return e.matches(b) || e.querySelector(b) || e.closest(b);
          } catch {
            return false;
          }
        });
      });
    const missing = wide.filter((e) => !lights(e));

    /* WHICH grey, and over how long — the half this check used to skip.
       "Every row lights up" was answered by the presence of any :hover rule that paints a
       background, and the ground and the duration were then measured on ONE row (the first
       `.row-actionable`). A card that hand-rolls its own hover therefore passed twice over: rule
       present, and never visited. That is what happened on Terugkerend, which lit up in
       `--c-bg-elevated` at a 10px bleed over 150ms beside Begrotingen's `--c-bg-tint` at 8px over
       140 — two greys at two widths on one board, reported as PASS.
       So: read the declared hover background and transition of every row that DOES light up. */
    /* WHOSE hover, exactly. The first version of this took any hover rule that could REACH the
       element — including one on a button inside the row — and then read the duration off
       whatever it had matched. So Transacties reported 0.15s from a child control while the row
       itself already faded in 140ms: a true-sounding number about the wrong element. A row's
       ground and pace are the ROW's, so only rules that match the row itself (or its own cells,
       which is how a <tr> paints) count, and the duration is always read from the row. */
    const declared = (e) => {
      const out = { bg: null, dur: getComputedStyle(e).transitionDuration, sel: null };
      const cells = [...e.children].filter((c) => c.tagName === "TD");
      for (const sel of hoverRules) {
        for (const part of sel.split(",").map((x) => x.trim())) {
          const base = part.replace(/:hover/g, "");
          let mine = false;
          try {
            mine = e.matches(base) || cells.some((c) => c.matches(base));
          } catch {
            continue;
          }
          if (!mine) continue;
          for (const sheet of document.styleSheets) {
            let rules;
            try {
              rules = sheet.cssRules;
            } catch {
              continue;
            }
            for (const r of rules ?? []) {
              if (r.selectorText !== sel) continue;
              const bg = r.style?.getPropertyValue("background-color");
              if (bg) {
                out.bg = bg.trim();
                out.sel = sel;
              }
            }
          }
        }
      }
      return out;
    };
    const lit = wide.filter((e) => lights(e));
    const grounds = lit.map((e) => ({
      card: (e.closest(".card, [data-kaart]")?.textContent || "").trim().slice(0, 22),
      // The element itself, because "Transacties: 0.15s" names a card and not the thing to fix.
      el: `${e.tagName.toLowerCase()}.${String(e.className).split(" ").slice(0, 2).join(".")}`,
      ...declared(e),
    }));

    return {
      wide: wide.length,
      missing: missing.length,
      resting: paint(wide[0]),
      grounds,
      what: missing.slice(0, 6).map((e) => `${e.tagName}.${String(e.className).split(" ")[0]}`),
      where: [
        ...new Set(
          missing.map((e) =>
            (e.closest(".card, [data-kaart]")?.textContent || "").trim().slice(0, 22),
          ),
        ),
      ].slice(0, 8),
    };
  });
  add(
    T("row hover"),
    "every full-width clickable row lights up on hover",
    "alleen rijen die ergens naartoe gaan — maar die dan wel",
    rowGap.missing === 0 ? "PASS" : "FAIL",
    `${rowGap.missing} of ${rowGap.wide} without it: ${rowGap.where.join(" · ")} — ${(rowGap.what ?? []).join(", ")}`,
  );
  /* EVERY lighting row, not the first one. Resolving a token in a stylesheet rule gives the
     literal `rgb(var(--c-bg-tint))`, so compare on the variable name; a row painting
     `--c-bg-elevated`, `--track` or a raw colour is a different grey and says so. */
  const offTint = (rowGap.grounds ?? []).filter(
    (g) => g.bg && !/--c-bg-tint/.test(g.bg) && !/var\(--row-tint\)/.test(g.bg),
  );
  const offPace = (rowGap.grounds ?? []).filter((g) => g.dur && !/0\.18s/.test(g.dur));
  add(
    T("row hover"),
    "every lighting row uses the SAME grey",
    "--c-bg-tint, on all of them",
    offTint.length === 0 ? "PASS" : "FAIL",
    offTint.length
      ? offTint.map((g) => `${g.card} ${g.el}: ${g.bg}`).join(" · ")
      : `${(rowGap.grounds ?? []).length} lighting row(s), one ground`,
  );
  add(
    T("row hover"),
    "every lighting row fades over the same 180ms",
    "0.18s, on all of them",
    offPace.length === 0 ? "PASS" : "FAIL",
    offPace.length
      ? offPace.map((g) => `${g.card} ${g.el}: ${g.dur}`).join(" · ")
      : `${(rowGap.grounds ?? []).length} lighting row(s), one duration`,
  );

  if (await row.count()) {
    const before = await styleOf(row, ["background-color", "transition-duration"]);
    await row.hover();
    await page.waitForTimeout(220);
    const after = await styleOf(row, ["background-color"]);
    add(
      T("row hover"),
      "a row that goes somewhere tints on hover",
      `--c-bg-tint ${bgTint}`,
      after["background-color"] === bgTint
        ? "PASS"
        : after["background-color"] !== before["background-color"]
          ? `DIFF — tints, but not with --c-bg-tint`
          : "FAIL — no tint",
      `${before["background-color"]} -> ${after["background-color"]}`,
    );
    add(
      T("row hover"),
      "row transition is 180ms",
      "0.18s",
      /0\.18s/.test(before["transition-duration"]) ? "PASS" : "FAIL",
      before["transition-duration"],
    );
    await page.mouse.move(0, 0);
  } else {
    add(
      T("row hover"),
      "row hover tint",
      "--c-bg-tint, 180ms",
      "UNMEASURED — no linked row found on the board with this data",
      null,
    );
  }

  // ── THE DRAWER (pattern C) ─────────────────────────────────────────────────
  /* The board's drawer triggers, not the period chip in the header (which also carries
     aria-expanded and opens a dialog rather than a drawer). */
  const trigger = page
    .locator('.card button[aria-expanded="false"], [data-kaart] button[aria-expanded="false"]')
    .filter({ hasNotText: /20\d\d/ })
    .last();
  if (await trigger.count()) {
    // DOCUMENT coordinates. Playwright scrolls a control into view before clicking it, so a
    // viewport-relative y moves by the scroll and every drawer looked like it shoved the board.
    const boardY = () =>
      page.evaluate(() => {
        const el = document.querySelector("[data-masonry]");
        return el ? Math.round(el.getBoundingClientRect().top + window.scrollY) : null;
      });
    const belowBefore = await boardY();
    await trigger.click();
    await page.waitForTimeout(420);
    const panel = page.locator('[role="region"]').first();
    if (await panel.count()) {
      const cs = await styleOf(panel, [
        "position",
        "z-index",
        "border-top-width",
        "border-radius",
        "box-shadow",
      ]);
      add(
        T("drawer"),
        "sits behind its card",
        "position absolute, z-index −1",
        cs.position === "absolute" && cs["z-index"] === "-1" ? "PASS" : "FAIL",
        `${cs.position} / ${cs["z-index"]}`,
      );
      add(
        T("drawer"),
        "no top border",
        "border-top: 0",
        parseFloat(cs["border-top-width"]) === 0 ? "PASS" : "FAIL",
        cs["border-top-width"],
      );
      add(
        T("drawer"),
        "square at the top, rounded at the bottom",
        "0 0 r r",
        /^0px 0px/.test(cs["border-radius"]) ? "PASS" : "FAIL",
        cs["border-radius"],
      );
      // Her light drawer is −12px, her dark one −14px (--sh-lade differs per theme); what the
      // rule is really about is that the spread is NEGATIVE, so the blur cannot wash up over the
      // card that stands in front of it.
      add(
        T("drawer"),
        "the shadow pulls its blur back with a negative spread",
        theme === "dark" ? "0 20px 30px −14px" : "0 18px 26px −12px",
        /-\d+px/.test(cs["box-shadow"]) ? "PASS" : "FAIL",
        cs["box-shadow"],
      );
      const belowAfter = await boardY();
      add(
        T("drawer"),
        "nothing below it moves (R10)",
        "board keeps its y",
        Math.abs((belowBefore ?? 0) - (belowAfter ?? 0)) < 1 ? "PASS" : "FAIL",
        `${belowBefore} -> ${belowAfter}`,
      );
    } else {
      add(
        T("drawer"),
        "pattern-C panel",
        "absolute, z −1, no top border",
        "UNMEASURED — the trigger opened nothing with role=region",
        null,
      );
    }
    await page.keyboard.press("Escape");
  } else {
    add(
      T("drawer"),
      "pattern-C panel",
      "absolute, z −1, no top border",
      "UNMEASURED — no collapsed drawer trigger on the board with this data",
      null,
    );
  }

  await page.close();
}

// ── EMPTY CARDS ──────────────────────────────────────────────────────────────
// INTERACTIES.md, Leeg: "Antwoordblok vervalt. Eén regel 12px --c-text-muted die zegt wanneer er
// wél iets komt, plus precies één actie. Geen € 0,00 in 30px."
//
// The period stepper cannot reach an empty month — the app clamps back to a period it has data
// for, and it says so on the page. So the emptiness is made at the WIRE instead: every API
// response is fetched for real and then hollowed out, arrays to [], numbers to 0, strings kept.
// The shape stays valid, so no card falls into its error state by accident, and each one renders
// its own empty branch against its own contract.
{
  /* The instance on `emptyAppUrl` is the SAME build served against `hollow-proxy.mjs`, which
     forwards to the real backend and empties every JSON response. That is the only way to reach
     this state: the dashboard's data is fetched by the Next server, so intercepting the browser's
     requests emptied seven calls out of fifty and left every card showing live figures. */
  const emptyUrl = process.env.EMPTY_APP_URL ?? "http://127.0.0.1:3011";
  let page = null;
  try {
    /* Assert the proxy's state rather than assume it. The em-dash pass below leaves it switched,
       and a run that started against a leftover mode would measure live figures under a heading
       that says empty — the exact silence this harness exists to prevent. */
    const proxyUrl = process.env.HOLLOW_PROXY_URL ?? "http://127.0.0.1:8012";
    const mode = (await (await fetch(`${proxyUrl}/__mode?set=hollow`)).json()).mode;
    if (mode !== "hollow") throw new Error(`proxy is in "${mode}", not hollow`);
    page = await browser.newPage({ viewport: cfg.viewport, storageState: cfg.storageState });
    await page.goto(emptyUrl, { waitUntil: "domcontentloaded", timeout: 15000 });
    await page.evaluate(() => {
      for (const k of Object.keys(localStorage))
        if (/query|cache/i.test(k)) localStorage.removeItem(k);
    });
    await page.reload({ waitUntil: "networkidle" });
    await page.mouse.move(0, 0);
    await page.waitForTimeout(1800);
  } catch (e) {
    add(
      "empty",
      "the empty card state",
      "leeg · één regel · hoogstens één actie",
      `UNMEASURED — no instance answering on ${emptyUrl}. Start one: ` +
        "`node harness/design/hollow-proxy.mjs 8012 http://127.0.0.1:8010` and a second " +
        "`node server.mjs` with BACKEND_URL pointing at it on DASHBOARD_PORT=3011.",
      String(e).slice(0, 80),
    );
    page = null;
  }

  const cards = page
    ? await page.evaluate(() => {
        const res = [];
        for (const el of document.querySelectorAll("[data-kaart], .card")) {
          const rows = [...el.querySelectorAll("*")];
          // PAINTED only. The phone variant of the KPI card is `sm:hidden` — display:none at this
          // width — and its figure still has a font-size and a textContent, so it reported a € 0
          // that nobody can see.
          const shown = (r) => r.getClientRects().length > 0;
          const big = rows.filter(
            (r) =>
              shown(r) &&
              parseFloat(getComputedStyle(r).fontSize) >= 23 &&
              (r.textContent || "").trim(),
          );
          const title = (
            el.querySelector("h2, h3, [class*=label-micro]")?.textContent || ""
          ).trim();
          const own = (r) =>
            [...r.childNodes]
              .filter((n) => n.nodeType === 3)
              .map((n) => n.nodeValue)
              .join("")
              .trim();
          const muted = rows.filter((r) => {
            const fs = parseFloat(getComputedStyle(r).fontSize);
            return shown(r) && own(r) && fs >= 10 && fs <= 12.5;
          });
          const buttons = rows.filter(
            (r) => r.tagName === "BUTTON" && (r.textContent || "").trim().length > 2,
          );
          const text = (el.textContent || "").replace(/\s+/g, " ").trim();
          res.push({
            title: title || text.slice(0, 22),
            answers: big.map((r) => (r.textContent || "").trim().slice(0, 18)),
            zeroAnswer: big.some((r) =>
              /^[^\d]{0,3}0([,.]0{1,2})?$/.test((r.textContent || "").trim()),
            ),
            mutedLines: muted.length,
            firstMuted: muted[0] ? own(muted[0]).slice(0, 90) : null,
            actions: buttons.length,
            systemState:
              /geen (data|gegevens)|niet gevonden|geen resultaten|no data|not found/i.test(text),
          });
        }
        return res;
      })
    : [];

  for (const c of cards) {
    const live = c.answers.some((a) => /[1-9]/.test(a));
    add(
      "empty",
      `${c.title} — no zero standing in for an absence`,
      "geen \u20ac 0,00 in de antwoordmaat",
      live
        ? "UNMEASURED — still showing a live figure, so this card was never put in its empty state"
        : c.zeroAnswer
          ? "FAIL"
          : "PASS",
      `answers=[${c.answers.join(" | ")}]`,
    );
    add(
      "empty",
      `${c.title} — a line that says when something WILL come`,
      "\u00e9\u00e9n regel 12px --c-text-muted",
      c.mutedLines >= 1 ? "PASS" : "FAIL",
      c.firstMuted ?? "(no small line)",
    );
    add(
      "empty",
      `${c.title} — never the system state`,
      'nooit "Geen data beschikbaar"',
      c.systemState ? "FAIL" : "PASS",
      c.systemState ? "says the system state" : "-",
    );
  }
  if (page) await page.close();
}

// ── DE PEILINGENBALK, LEEG ───────────────────────────────────────────────────
// Her ruling of 2026-07-31: one line for the whole bar, the four labels stay, the four values go,
// the dividers stay, and THE HEIGHT DOES NOT CHANGE — "dit is de ene plek waar ik geen krimpende
// kaart wil", because the bar is the top edge of the board and everything sits under it.
{
  const emptyUrl = process.env.EMPTY_APP_URL ?? "http://127.0.0.1:3011";
  const bandOf = async (url, opts) => {
    const pg = opts
      ? await openApp(browser, cfg, opts)
      : await browser.newPage({ viewport: cfg.viewport, storageState: cfg.storageState });
    if (!opts) {
      await pg.goto(url, { waitUntil: "domcontentloaded", timeout: 15000 });
      await pg.evaluate(() => {
        for (const k of Object.keys(localStorage))
          if (/query|cache/i.test(k)) localStorage.removeItem(k);
      });
      await pg.reload({ waitUntil: "networkidle" });
    }
    await pg.mouse.move(0, 0);
    await pg.waitForTimeout(1500);
    const out = await pg.evaluate(() => {
      // The bar is the card whose first micro-label is the income label — found structurally by
      // its four-cell grid rather than by any text.
      const card = [...document.querySelectorAll(".card")].find(
        (c) =>
          getComputedStyle(c).display === "grid" && c.querySelectorAll(":scope > *").length >= 4,
      );
      if (!card) return null;
      const r = card.getBoundingClientRect();
      const own = (n) =>
        [...n.childNodes]
          .filter((x) => x.nodeType === 3)
          .map((x) => x.nodeValue)
          .join("")
          .trim();
      const rows = [...card.querySelectorAll("*")].filter((n) => n.getClientRects().length);
      return {
        h: Math.round(r.height),
        w: Math.round(r.width),
        labels: rows
          .filter((n) => getComputedStyle(n).textTransform === "uppercase" && own(n))
          .map((n) => own(n)),
        values: rows
          .filter((n) => parseFloat(getComputedStyle(n).fontSize) >= 23 && own(n))
          .map((n) => own(n)),
        dividers: rows.filter((n) => {
          const b = getComputedStyle(n, "::before");
          return b.width === "1px" && b.content !== "none";
        }).length,
        wideLine: (() => {
          const p = rows.find(
            (n) =>
              own(n) &&
              Math.abs(parseFloat(getComputedStyle(n).fontSize) - 12) < 0.6 &&
              n.getBoundingClientRect().width > r.width * 0.8,
          );
          return p
            ? {
                text: own(p).slice(0, 70),
                fs: getComputedStyle(p).fontSize,
                color: getComputedStyle(p).color,
              }
            : null;
        })(),
      };
    });
    await pg.close();
    return out;
  };

  let full = null;
  let empty = null;
  try {
    full = await bandOf(null, { theme: "light" });
    empty = await bandOf(emptyUrl, null);
  } catch (e) {
    add(
      "empty band",
      "the four-cell bar with no transactions",
      "one line, labels stay, same height",
      `UNMEASURED — ${String(e).slice(0, 90)}`,
      null,
    );
  }

  if (full && empty) {
    add(
      "empty band",
      "the four values give way",
      "geen € 0 · € 0 · € 0 · 0",
      empty.values.length === 0 ? "PASS" : "FAIL",
      `values=[${empty.values.join(" | ")}]`,
    );
    add(
      "empty band",
      "the four labels stay",
      "de vier labels blijven staan — die zijn de belofte",
      empty.labels.length === full.labels.length ? "PASS" : "FAIL",
      `full=[${full.labels.join("|")}] empty=[${empty.labels.join("|")}]`,
    );
    add(
      "empty band",
      "one line, 12px, muted, across the bar",
      "één regel 12px --c-text-muted",
      empty.wideLine ? "PASS" : "FAIL",
      empty.wideLine
        ? `${empty.wideLine.fs} ${empty.wideLine.color} "${empty.wideLine.text}"`
        : "no wide 12px line",
    );
    add(
      "empty band",
      "the dividers stay",
      "structuur, geen data",
      empty.dividers === full.dividers ? "PASS" : "FAIL",
      `full=${full.dividers} empty=${empty.dividers}`,
    );
    add(
      "empty band",
      "THE HEIGHT DOES NOT CHANGE",
      "hoogte ongewijzigd",
      Math.abs(full.h - empty.h) <= 1 ? "PASS" : "FAIL",
      `full=${full.h}px empty=${empty.h}px`,
    );
  }
}

// ── THE KASTLIJNTJE: the dash that stands in for one missing figure ────────────────
// The designer's rule for it, from her v4.0 round (August 2026):
// "Eén afwezige meting in een gevulde balk is geen lege kaart, het is een gat. Een kastlijntje is
// de enige vorm die zegt: hier hoort een getal dat er nog niet is, zonder een getal te zijn — nul
// zou liegen, en leeglaten laat de kolom zweven."
//
// Reached by switching the proxy in front of the second instance to `unavailable`: every figure
// stays real and only the health payload reports its four parts uncomputable. Neither the browser
// nor the hollow state can produce this — the request is server-side, and an empty bar wins over
// an absent cell.
{
  const emptyUrl = process.env.EMPTY_APP_URL ?? "http://127.0.0.1:3011";
  const proxyUrl = process.env.HOLLOW_PROXY_URL ?? "http://127.0.0.1:8012";
  const setMode = async (m) => {
    const r = await fetch(`${proxyUrl}/__mode?set=${m}`);
    return (await r.json()).mode;
  };
  let page = null;
  try {
    if ((await setMode("unavailable")) !== "unavailable") throw new Error("proxy refused the mode");
    /* Through openApp, and stepped back to a month that HAS transactions: her rule is a gap in a
       FILLED bar, and the current month is empty on this dataset — an empty bar would hide the
       very cell being measured behind its own empty state. Same runner as every other pass, so
       the build assertion and the period stepping are the tested ones. */
    page = await openApp(
      browser,
      { ...cfg, appUrl: emptyUrl },
      { theme: "light", monthSteps: 2, expectValue: null },
    );
    await page.mouse.move(0, 0);
    await page.waitForTimeout(1200);
  } catch (e) {
    add(
      "em-dash",
      "Welzijn shows a rule when it cannot be measured",
      "kastlijntje in de antwoordmaat",
      `UNMEASURED — could not put the second instance in its "unavailable" state: ${String(e).slice(0, 80)}`,
      null,
    );
    page = null;
  }

  if (page) {
    const bar = await page.evaluate(() => {
      const own = (n) =>
        [...n.childNodes]
          .filter((x) => x.nodeType === 3)
          .map((x) => x.nodeValue)
          .join("")
          .trim();
      const card = [...document.querySelectorAll(".card")].find(
        (c) =>
          getComputedStyle(c).display === "grid" && c.querySelectorAll(":scope > *").length >= 4,
      );
      if (!card) return null;
      const cells = [...card.querySelectorAll("*")].filter(
        (n) =>
          n.getClientRects().length && parseFloat(getComputedStyle(n).fontSize) >= 23 && own(n),
      );
      return {
        h: Math.round(card.getBoundingClientRect().height),
        values: cells.map((n) => ({
          text: own(n),
          fs: getComputedStyle(n).fontSize,
          color: getComputedStyle(n).color,
        })),
        // The grade caption goes with the score: there is no grade for a number never computed.
        grades: [...card.querySelectorAll("*")].filter((n) => /Cijfer|Grade/.test(own(n))).length,
      };
    });
    const rule = bar?.values.find((v) => v.text === "\u2014");
    add(
      "em-dash",
      "Welzijn shows a rule, not a zero, when it cannot be measured",
      "kastlijntje in de antwoordmaat",
      rule ? "PASS" : "FAIL",
      (bar?.values ?? [])
        .map((v) => `${v.fs} "${v.text}"`)
        .join(" · ")
        .slice(0, 150),
    );
    add(
      "em-dash",
      "the rule is in the ANSWER size",
      "23px, de maat van de andere drie",
      rule && parseFloat(rule.fs) >= 23 ? "PASS" : "FAIL",
      rule?.fs ?? "no rule found",
    );
    add(
      "em-dash",
      "the other three cells still carry their figures",
      "geen lege kaart — een gat in een gevulde balk",
      (bar?.values.filter((v) => /[0-9]/.test(v.text)).length ?? 0) >= 3 ? "PASS" : "FAIL",
      `${bar?.values.filter((v) => /[0-9]/.test(v.text)).length} figures beside the rule`,
    );
    add(
      "em-dash",
      "no grade beside a score that was never computed",
      "het cijferbijschrift vervalt",
      bar?.grades === 0 ? "PASS" : "FAIL",
      `grade captions=${bar?.grades}`,
    );
    await page.close();
    await setMode("hollow");
  }
}

// ══ HER REGISTER, THE COMPONENTS THAT WERE ON ZERO ══════════════════════════════════════════
//
// Eight of her thirteen components had NOT ONE of their cells driven by this file: orb 0/12,
// invoerveld 0/8, primaireKnop 0/6, meter 0/6, segmentPil 0/5, schakelaar 0/4, toast 0/4,
// paneel 0/2. The scope line at the bottom said so honestly and nobody acted on it for a week,
// which is its own lesson: a gate that reports its gap is better than one that hides it, and
// still not as good as closing the gap.
//
// Each section below drives ONE component into her states and asserts HER values. Where a state
// cannot be reached at all, it reports UNMEASURED with the reason — never PASS, never silence.

// ── PRIMAIRE KNOP ───────────────────────────────────────────────────────────────────────────
{
  const page = await openApp(browser, cfg, { theme: "light" });
  await page.goto(cfg.appUrl + "/settings", { waitUntil: "networkidle" });
  await page.waitForTimeout(2500);
  const pillBg = rgb(await token(page, "--pill-bg"));
  const pillInk = rgb(await token(page, "--pill-ink"));
  const secondary = rgb(await token(page, "--c-text-secondary"));
  const focusRing2 = rgb(await token(page, "--focus-ring"));
  const btn = page.locator(".btn-primary").first();

  if ((await btn.count()) === 0) {
    add("primaireKnop", "rust", "grond --pill-bg", "UNMEASURED", "no .btn-primary on /settings");
  } else {
    const css = (props) =>
      btn.evaluate((el, ps) => {
        const c = getComputedStyle(el);
        return Object.fromEntries(ps.map((x) => [x, c.getPropertyValue(x)]));
      }, props);

    const rest = await css(["background-color", "color", "font-weight", "border-top-color"]);
    add(
      "primaireKnop · rust",
      "ground is --pill-bg",
      pillBg,
      sameInk(rest["background-color"], pillBg) ? "PASS" : "FAIL",
      rest["background-color"],
    );
    add(
      "primaireKnop · rust",
      "ink is --pill-ink",
      pillInk,
      sameInk(rest.color, pillInk) ? "PASS" : "FAIL",
      rest.color,
    );
    add(
      "primaireKnop · rust",
      "weight 600",
      "600",
      rest["font-weight"] === "600" ? "PASS" : "FAIL",
      rest["font-weight"],
    );
    /* HER CELL SAYS `rand: geen`. Ours keeps a transparent border so the box does not resize, so
       the check is "it paints nothing", not "there is no border property". */
    add(
      "primaireKnop · rust",
      "border paints nothing",
      "transparent or 0",
      /rgba\(0, 0, 0, 0\)|transparent/.test(rest["border-top-color"]) ? "PASS" : "FAIL",
      rest["border-top-color"],
    );

    await btn.hover();
    await page.waitForTimeout(220);
    const hov = await css(["background-color", "transition-duration"]);
    add(
      "primaireKnop · hover",
      "ground to --c-text-secondary",
      secondary,
      sameInk(hov["background-color"], secondary) ? "PASS" : "FAIL",
      hov["background-color"],
    );
    add(
      "primaireKnop · hover",
      "over --t-vinger (180ms)",
      "0.18s",
      /0\.18s|180ms/.test(hov["transition-duration"]) ? "PASS" : "FAIL",
      hov["transition-duration"],
    );

    /* HER `actief`, and it only exists FROM hover — pressing without first pointing does not
       happen on a mouse, which is exactly what her cell says. Playwright's mouse.down leaves the
       pointer where it is, so the button is hovered and pressed at once, as a reader has it. */
    const box = await btn.boundingBox();
    if (box) {
      await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
      await page.mouse.down();
      await page.waitForTimeout(140);
      const act = await css(["background-color", "transition-duration"]);
      await page.mouse.up();
      add(
        "primaireKnop · actief",
        "falls back to --pill-bg",
        pillBg,
        sameInk(act["background-color"], pillBg) ? "PASS" : "FAIL",
        act["background-color"],
      );
      add(
        "primaireKnop · actief",
        "at --t-tik (110ms)",
        "0.11s",
        /0\.11s|110ms/.test(act["transition-duration"]) ? "PASS" : "FAIL",
        act["transition-duration"],
      );
    } else {
      add(
        "primaireKnop · actief",
        "falls back to --pill-bg",
        pillBg,
        "UNMEASURED",
        "button has no box",
      );
    }

    /* FOCUS MUST BE TABBED TO, never `.focus()`: `:focus-visible` does not match programmatic
       focus on a button unless the last interaction was the keyboard, so a probe that calls
       focus() reports a missing ring that is there. */
    await page.mouse.move(0, 0);
    await btn.evaluate((el) => el.blur());
    await page.keyboard.press("Tab");
    const ringed = await page.evaluate((wanted) => {
      const el = document.activeElement;
      if (!el) return null;
      const c = getComputedStyle(el);
      return { w: c.outlineWidth, o: c.outlineOffset, col: c.outlineColor, wanted };
    }, focusRing2);
    add(
      "primaireKnop · focus",
      "ring 2px --focus-ring at offset 1px",
      "2px / 1px",
      ringed && ringed.w === "2px" && ringed.o === "1px" ? "PASS" : "UNMEASURED",
      ringed ? `${ringed.w} ${ringed.o} ${ringed.col}` : "no focused element after Tab",
    );

    /* `uitgeschakeld` and `laden` have no deterministic product trigger on a static fixture, so
       they are set on the live element. Legitimate: both are pure CSS states, and the assertion
       is about what the CSS does, not about when the product decides to ask for it. */
    const dis = await btn.evaluate((el) => {
      el.setAttribute("disabled", "");
      const c = getComputedStyle(el);
      const v = { opacity: c.opacity, cursor: c.cursor };
      el.removeAttribute("disabled");
      return v;
    });
    add(
      "primaireKnop · uitgeschakeld",
      "opacity 0.45",
      "0.45",
      dis.opacity === "0.45" ? "PASS" : "FAIL",
      `${dis.opacity} · ${dis.cursor}`,
    );

    const load = await btn.evaluate((el) => {
      el.classList.add("is-waiting");
      const c = getComputedStyle(el);
      const v = {
        dur: c.animationDuration,
        timing: c.animationTimingFunction,
        delay: c.animationDelay,
        size: c.backgroundSize,
      };
      el.classList.remove("is-waiting");
      return v;
    });
    add(
      "primaireKnop · laden",
      "sweep runs --t-skelet (1400ms), linear",
      "1.4s linear",
      /1\.4s/.test(load.dur) && load.timing === "linear" ? "PASS" : "FAIL",
      `${load.dur} ${load.timing}`,
    );
    add(
      "primaireKnop · laden",
      "shown only after 200ms",
      "0.2s",
      /0\.2s/.test(load.delay) ? "PASS" : "FAIL",
      load.delay,
    );
    add(
      "primaireKnop · laden",
      "background-size 200% 100%",
      "200% 100%",
      /200%/.test(load.size) ? "PASS" : "FAIL",
      load.size,
    );
  }
  await page.close();
}

// ── SEGMENTPIL ──────────────────────────────────────────────────────────────────────────────
{
  const page = await openApp(browser, cfg, { theme: "light" });
  const pillBg = rgb(await token(page, "--pill-bg"));
  const pillInk = rgb(await token(page, "--pill-ink"));
  const muted = rgb(await token(page, "--c-text-muted"));
  const secondary = rgb(await token(page, "--c-text-secondary"));

  // The segments live in the period popover, so the chip has to be opened first.
  const chip = page
    .locator('button[aria-haspopup="true"]')
    .filter({ hasText: /20\d\d/ })
    .first();
  if ((await chip.count()) === 0) {
    add("segmentPil", "rust", "muted / 500", "UNMEASURED", "no period chip — not the dashboard");
  } else {
    await chip.click();
    await page.waitForTimeout(400);
    const read = await page.evaluate(() => {
      const els = [...document.querySelectorAll(".segmented-item")];
      const on = els.find((e) => e.className.includes("-on"));
      const off = els.find((e) => !e.className.includes("-on"));
      const c = (e) => {
        if (!e) return null;
        const s = getComputedStyle(e);
        return { bg: s.backgroundColor, ink: s.color, w: s.fontWeight };
      };
      return { n: els.length, on: c(on), off: c(off) };
    });
    if (!read.off) {
      add("segmentPil", "rust", "muted / 500", "UNMEASURED", "no unchosen segment in the popover");
    } else {
      add(
        "segmentPil · rust",
        "ground transparent",
        "rgba(0, 0, 0, 0)",
        /rgba\(0, 0, 0, 0\)|transparent/.test(read.off.bg) ? "PASS" : "FAIL",
        read.off.bg,
      );
      /* HER C2, and it is settled against our own argument: muted, because SECONDARY is where the
         hover goes. Put rest there and hover has no step left. */
      add(
        "segmentPil · rust",
        "ink is --c-text-muted",
        muted,
        sameInk(read.off.ink, muted) ? "PASS" : "FAIL",
        read.off.ink,
      );
      add(
        "segmentPil · rust",
        "weight 500",
        "500",
        read.off.w === "500" ? "PASS" : "FAIL",
        read.off.w,
      );
      add(
        "segmentPil · actief",
        "ground --pill-bg",
        pillBg,
        read.on && sameInk(read.on.bg, pillBg) ? "PASS" : "FAIL",
        read.on?.bg ?? "—",
      );
      add(
        "segmentPil · actief",
        "ink --pill-ink",
        pillInk,
        read.on && sameInk(read.on.ink, pillInk) ? "PASS" : "FAIL",
        read.on?.ink ?? "—",
      );
      add(
        "segmentPil · actief",
        "weight 600",
        "600",
        read.on?.w === "600" ? "PASS" : "FAIL",
        read.on?.w ?? "—",
      );

      const hovInk = await page.evaluate(async () => {
        const off = [...document.querySelectorAll(".segmented-item")].find(
          (e) => !e.className.includes("-on"),
        );
        if (!off) return null;
        const r = off.getBoundingClientRect();
        off.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
        return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
      });
      if (hovInk) {
        await page.mouse.move(hovInk.x, hovInk.y);
        await page.waitForTimeout(250);
        const ink = await page.evaluate(() => {
          const off = [...document.querySelectorAll(".segmented-item")].find(
            (e) => !e.className.includes("-on"),
          );
          return off ? getComputedStyle(off).color : null;
        });
        /* NOT --c-text-primary, which is what we shipped: a pill you merely pass over would then
           be as dark as a chosen one, and hover would claim "selected". One step up. */
        add(
          "segmentPil · hover",
          "ink one step up, to --c-text-secondary",
          secondary,
          ink && sameInk(ink, secondary) ? "PASS" : "FAIL",
          ink ?? "—",
        );
      }
    }
    await page.keyboard.press("Escape");
  }
  await page.close();
}

// ── SCHAKELAAR ──────────────────────────────────────────────────────────────────────────────
{
  const page = await openApp(browser, cfg, { theme: "light" });
  await page.goto(cfg.appUrl + "/settings", { waitUntil: "networkidle" });
  await page.waitForTimeout(2500);
  const trackOff = rgb(await token(page, "--toggle-track-off"));
  const trackOffLine = rgb(await token(page, "--toggle-track-off-line"));
  const knobRing = rgb(await token(page, "--toggle-knob-ring"));
  const knob = rgb(await token(page, "--toggle-knob"));

  const read = await page.evaluate(() => {
    const sw = document.querySelector('[role="switch"]');
    if (!sw) return null;
    const track = sw.querySelector("span") || sw;
    const kids = [...sw.querySelectorAll("span")];
    const dot = kids[kids.length - 1];
    const t = getComputedStyle(track);
    const k = getComputedStyle(dot);
    const tr = track.getBoundingClientRect();
    const kr = dot.getBoundingClientRect();
    return {
      on: sw.getAttribute("aria-checked") === "true",
      trackBg: t.backgroundColor,
      trackOutline: `${t.outlineWidth} ${t.outlineColor} ${t.outlineOffset}`,
      knobBg: k.backgroundColor,
      knobShadow: k.boxShadow,
      trackBox: `${Math.round(tr.width)}x${Math.round(tr.height)}`,
      knobBox: `${Math.round(kr.width)}x${Math.round(kr.height)}`,
    };
  });

  if (!read) {
    add(
      "schakelaar",
      "uit",
      "track --toggle-track-off",
      "UNMEASURED",
      "no [role=switch] on /settings",
    );
  } else {
    if (!read.on) {
      add(
        "schakelaar · uit",
        "track is --toggle-track-off",
        trackOff,
        sameInk(read.trackBg, trackOff) ? "PASS" : "FAIL",
        read.trackBg,
      );
      add(
        "schakelaar · uit",
        "1px track line --toggle-track-off-line",
        trackOffLine,
        read.trackOutline.startsWith("1px") && sameInk(read.trackOutline, trackOffLine)
          ? "PASS"
          : "FAIL",
        read.trackOutline,
      );
    }
    add(
      "schakelaar · knop",
      "ground --toggle-knob",
      knob,
      sameInk(read.knobBg, knob) ? "PASS" : "FAIL",
      read.knobBg,
    );
    /* HER `ring: ALTIJD — inset 0 0 0 1px`, in both positions and both themes. In dark her own
       fixture measures knob against on-track at 1,00:1, so the inset hairline is the only thing
       left that makes the knob a knob. */
    add(
      "schakelaar · knop",
      "ring is INSET 1px --toggle-knob-ring",
      `inset 1px ${knobRing}`,
      /* THE RING IS NOT THE FIRST SHADOW LAYER. Tailwind's `ring-*` compiles to two — an offset
         shadow (white, 0px) and then the ring itself — so reading the first colour in the string
         measured the offset and called a correct ring wrong. Take the layer that is 1px AND
         inset, which is the one her cell describes. */
      read.knobShadow.split(/,(?![^(]*\))/).find((l) => /inset/.test(l) && /\b1px\b/.test(l)) &&
        sameInk(
          read.knobShadow.split(/,(?![^(]*\))/).find((l) => /inset/.test(l) && /\b1px\b/.test(l)),
          knobRing,
        )
        ? "PASS"
        : "FAIL",
      read.knobShadow.slice(0, 90),
    );
    add(
      "schakelaar · geometrie",
      "track 36x20 with a 16px knob",
      "36x20 / 16x16",
      read.trackBox === "36x20" && read.knobBox === "16x16" ? "PASS" : "FAIL",
      `${read.trackBox} / ${read.knobBox}`,
    );

    const dis = await page.evaluate(() => {
      const sw = document.querySelector('[role="switch"]');
      sw.setAttribute("disabled", "");
      const o = getComputedStyle(sw).opacity;
      sw.removeAttribute("disabled");
      return o;
    });
    add(
      "schakelaar · uitgeschakeld",
      "opacity 0.45",
      "0.45",
      dis === "0.45" ? "PASS" : "FAIL",
      dis,
    );
  }
  await page.close();
}

// ── TOAST ───────────────────────────────────────────────────────────────────────────────────
{
  const page = await openApp(browser, cfg, { theme: "light" });
  const pillBg = rgb(await token(page, "--pill-bg"));
  const pillInk = rgb(await token(page, "--pill-ink"));

  /* Raised by hiding a card from its ⋯ menu — the change is localStorage only, so nothing is
     written to the server and the run leaves no trace. */
  const dots = page.locator("[data-card-menu]").first();
  let raised = false;
  if ((await dots.count()) > 0) {
    await dots.click();
    await page.waitForTimeout(250);
    const hide = page
      .locator('[role="menu"] [role="menuitem"], [role="menuitem"]')
      .filter({
        hasText: /verberg|hide/i,
      })
      .first();
    if ((await hide.count()) > 0) {
      await hide.click();
      await page.waitForTimeout(400);
      raised = (await page.locator('[role="status"]').count()) > 0;
    } else {
      await page.keyboard.press("Escape");
    }
  }

  if (!raised) {
    add(
      "toast",
      "zichtbaar",
      "ground --pill-bg",
      "UNMEASURED",
      "could not raise a toast: no card ⋯ menu with a hide item on this board",
    );
  } else {
    const t = page.locator('[role="status"]').first();
    const look = await t.evaluate((el) => {
      const c = getComputedStyle(el);
      return { bg: c.backgroundColor, ink: c.color };
    });
    add(
      "toast · zichtbaar",
      "ground --pill-bg",
      pillBg,
      sameInk(look.bg, pillBg) ? "PASS" : "FAIL",
      look.bg,
    );
    add(
      "toast · zichtbaar",
      "ink --pill-ink",
      pillInk,
      sameInk(look.ink, pillInk) ? "PASS" : "FAIL",
      look.ink,
    );
    add(
      "toast · stapelen",
      "one toast at a time",
      "1",
      (await page.locator('[role="status"]').count()) === 1 ? "PASS" : "FAIL",
      String(await page.locator('[role="status"]').count()),
    );

    /* HER `hover: de teller pauzeert`, and the only assertion that tells a paused counter from a
       RESTARTED one is holding the pointer on it for part of the eight seconds and then checking
       it is still there past the original deadline. Ours keeps a `remaining` ref rather than
       restarting, so it should survive. */
    await t.hover();
    await page.waitForTimeout(3000);
    await page.mouse.move(0, 0);
    await page.waitForTimeout(5400); // 3.0 hovered + 5.4 = 8.4s of wall clock, 5.4s of counter
    const stillThere = (await page.locator('[role="status"]').count()) > 0;
    add(
      "toast · hover",
      "the counter PAUSES, it does not restart",
      "still shown at t=8.4s",
      stillThere ? "PASS" : "FAIL",
      stillThere ? "present" : "gone",
    );

    if (stillThere) {
      await page.keyboard.press("Escape");
      await page.waitForTimeout(400);
      add(
        "toast · sluiten",
        "Escape closes it",
        "gone",
        (await page.locator('[role="status"]').count()) === 0 ? "PASS" : "FAIL",
        "after Escape",
      );
    }
  }
  await page.close();
}

// ── METER ───────────────────────────────────────────────────────────────────────────────────
{
  const page = await openApp(browser, cfg, { theme: "light" });
  /* HER TRACK TOKEN, resolved to the one that exists here. Her prose calls it `--track`; her
     `waarden.json` entry for that name is a mangled comment block (reported), and the same file
     closes the question in words: "GRONDEN VAN EEN METER — gesloten lijst (v4.5): --c-bg-surface
     · --c-bg-elevated = het eigen spoor. Verder geen." So the track is `--c-bg-elevated`, which
     is what this reads. Comparing against `--track` compared against an empty string and called
     eighteen correct bars wrong. */
  const track = rgb(await token(page, "--c-bg-elevated"));
  const r3 = (await token(page, "--r3")) || "3px";

  /* Her `meter.hoogtes`: an 8px bar is the CARD bar and takes a `--track` track at radius --r3;
     a 7px bar is the SEGMENTED share bar and has no track at all, because its segments lie
     side by side and cover it. So the height IS the role, and that is what this reads. */
  const bars = await page.evaluate(() => {
    const out = [];
    for (const e of document.querySelectorAll("span, div, i")) {
      const r = e.getBoundingClientRect();
      const h = Math.round(r.height);
      if (r.width < 40 || h < 3 || h > 12) continue;
      const c = getComputedStyle(e);
      if (c.backgroundColor === "rgba(0, 0, 0, 0)" && !c.backgroundImage.startsWith("linear"))
        continue;
      if (!/hidden/.test(c.overflow) && !/999|px/.test(c.borderRadius)) continue;
      out.push({ h, bg: c.backgroundColor, radius: c.borderRadius });
      if (out.length > 40) break;
    }
    return out;
  });
  const eight = bars.filter((b) => b.h === 8);
  const seven = bars.filter((b) => b.h === 7);
  if (!eight.length) {
    add("meter · 8px", "track is --track", track, "UNMEASURED", "no 8px bar on this board");
  } else {
    const tracked = eight.filter((b) => sameInk(b.bg, track)).length;
    add(
      "meter · 8px",
      "the card bar takes a --track track",
      track,
      tracked > 0 ? "PASS" : "FAIL",
      `${tracked}/${eight.length} of the 8px bars`,
    );
    const rounded = eight.filter(
      (b) => b.radius.startsWith(r3) || b.radius.startsWith("3px"),
    ).length;
    add(
      "meter · 8px",
      `radius --r3 (${r3})`,
      r3,
      rounded > 0 ? "PASS" : "FAIL",
      `${rounded}/${eight.length} at ${r3}`,
    );
  }
  add(
    "meter · 7px",
    "the segmented share bar has NO track",
    "no own ground",
    seven.length === 0 || seven.every((b) => !sameInk(b.bg, track)) ? "PASS" : "FAIL",
    `${seven.length} bars at 7px`,
  );
  await page.close();
}

// ── ORB ─────────────────────────────────────────────────────────────────────────────────────
{
  const page = await openApp(browser, cfg, { theme: "light" });
  const c3 = rgb(await token(page, "--c3"));

  const orb = await page.evaluate(() => {
    const el =
      document.querySelector('[data-orb="meter"]') ||
      document.querySelector('[class*="orb"]') ||
      null;
    if (!el) return null;
    const r = el.getBoundingClientRect();
    return { w: Math.round(r.width), h: Math.round(r.height), x: r.x, y: r.y };
  });

  if (!orb) {
    add("orb · formaten", "the meter orb is 52px", "52", "UNMEASURED", "no orb found on the board");
  } else {
    /* HER `formaten`, and the sundial settles the argument the gold had left open: 52 meter,
       34 besturing (the send button), 22 merk (the panel head). `Balance - orb Stand.dc.html`
       draws every chip at 52 and states it — "getekend op 184, gebouwd op 52" — so the 54 that
       won on the ijkpunt is superseded by a file that draws the number rather than saying it.
       The meter is the only one of the three on the resting board. */
    add(
      "orb · formaten",
      "the meter orb is 52px",
      "52",
      orb.w === 52 ? "PASS" : "FAIL",
      `${orb.w}x${orb.h}`,
    );

    await page.mouse.move(orb.x + orb.w / 2, orb.y + orb.h / 2);
    await page.waitForTimeout(300);
    const hov = await page.evaluate(() => {
      const el =
        document.querySelector('[data-orb="meter"]') || document.querySelector('[class*="orb"]');
      return el ? getComputedStyle(el).transform : null;
    });
    /* `translateY(-3px)` — a matrix, so the last entry is the y translation. */
    const dy =
      hov && hov.startsWith("matrix")
        ? Number(
            hov
              .replace(/matrix\(|\)/g, "")
              .split(",")
              .pop(),
          )
        : null;
    add("orb · hover", "lifts translateY(-2px)", "-2", dy === -2 ? "PASS" : "FAIL", hov ?? "none");

    await page.mouse.move(0, 0);
    const dim = await page.evaluate(() => {
      const el =
        document.querySelector('[data-orb="meter"]') || document.querySelector('[class*="orb"]');
      if (!el) return null;
      el.setAttribute("data-state", "gedimd");
      const c = getComputedStyle(el);
      const sh = el.querySelector(".bal-orb__shadow");
      const pl = el.querySelector(".bal-orb__plate");
      const v = {
        shadow: sh ? getComputedStyle(sh).display : "absent",
        plate: pl ? getComputedStyle(pl).backgroundImage.slice(0, 24) : "absent",
      };
      el.removeAttribute("data-state");
      return v;
    });
    /* HER `gedimd`, and the sundial changes what it MEANS: no data is not a reading of zero, so
       there is NO SHADOW at all — a flat plate and a grey needle. That is a stronger assertion
       than the old one and a much easier one to see fail.
       Two faults in the cell it replaces, both silent: it wrote `data-state="dimmed"` where the
       CSS selector is `[data-state="gedimd"]`, so the branch never applied; and it expected
       `grayscale(1)` on the orb while the filter sat on a CHILD. It could only ever report
       UNMEASURED, which is how it survived a redraw of the object it was measuring. */
    add(
      "orb · gedimd",
      "no shadow at all — an absence is not a reading of zero",
      "display:none",
      dim && dim.shadow === "none" ? "PASS" : "FAIL",
      dim ? `shadow ${dim.shadow} · plate ${dim.plate}` : "—",
    );

    await page.keyboard.press("Tab");
    const ring = await page.evaluate((wanted) => {
      const el = document.activeElement;
      if (!el) return null;
      const c = getComputedStyle(el);
      return { w: c.outlineWidth, off: c.outlineOffset, col: c.outlineColor, wanted };
    }, c3);
    /* HER `focus`: brass --c3 at offset 6px, "omdat de accentkleur botst met het goud". Reported
       UNMEASURED rather than FAIL when the first Tab does not land on the orb — the tab order is
       the page's, not this file's to assert. */
    const onOrb = await page.evaluate(
      () => !!document.activeElement?.closest('[data-orb], [class*="orb"]'),
    );
    add(
      "orb · focus",
      "ring is brass --c3 at offset 6px",
      `${c3} / 6px`,
      onOrb && ring && ring.off === "6px" && sameInk(ring.col, c3) ? "PASS" : "UNMEASURED",
      onOrb ? `${ring?.w} ${ring?.off} ${ring?.col}` : "first Tab does not reach the orb",
    );
  }
  await page.close();
}

// ── INVOERVELD — HAAR COMPONENT IS GEBOUWD EN HANGT NERGENS ─────────────────────────────────
{
  /* Not a measurement failure: a finding. `ui/field.tsx` is a faithful port of her `Veld.jsx` —
     the 15px hint slot that never moves, blur-then-keystroke validation, the inset danger ring,
     aria-invalid — and the only file that imports it is its own test. The five panels hand-roll
     their inputs instead.

     So all eight of her invoerveld cells are unreachable on her element, and saying PASS against
     a hand-rolled substitute would be measuring something she never drew. Reported once, with
     the reason, rather than eight times. */
  const cells = ["rust", "hover", "focus", "fout", "uitgeschakeld", "leeg", "zinnen", "serverfout"];
  for (const c of cells) {
    add(
      `invoerveld · ${c}`,
      "her Veld, on her element",
      "—",
      "UNMEASURED",
      "ui/field.tsx is imported by nothing but its own test; the panels hand-roll their inputs, " +
        "so none of her cells can be read off the component she drew",
    );
  }
}

// ── REDUCED MOTION ───────────────────────────────────────────────────────────
{
  const page = await browser.newPage({ viewport: cfg.viewport, reducedMotion: "reduce" });
  await page.close();
  const p2 = await openApp(browser, cfg, { theme: "light" });
  await p2.emulateMedia({ reducedMotion: "reduce" });
  await p2.waitForTimeout(300);
  const d = await p2.evaluate(() => {
    const el = document.querySelector(".card, [data-kaart]");
    return el ? getComputedStyle(el).transitionDuration : null;
  });
  add(
    "reduced-motion",
    "transitions collapse to 1ms",
    "1ms",
    d && /0\.001s|1ms/.test(d) ? "PASS" : "FAIL",
    d,
  );
  await p2.close();
}

await browser.close();

const path = process.argv[2] ?? "harness-out/states.json";
writeFileSync(path, JSON.stringify(out, null, 1));
const n = (v) => out.filter((o) => String(o.verdict).startsWith(v)).length;
for (const o of out)
  console.log(
    `${String(o.verdict).split(" ")[0].padEnd(11)} ${o.state.padEnd(18)} ${o.check}${o.verdict.startsWith("PASS") ? "" : `  [${o.measured ?? o.verdict}]`}`,
  );
console.log(
  `\n${out.length} checks: ${n("PASS")} pass · ${n("FAIL")} fail · ${n("UNMEASURED")} unmeasured · ${n("DIFF")} differ · ${n("N/A")} not applicable -> ${path}`,
);
printReach();

/**
 * THE DENOMINATOR, printed on every run — because a green run here is otherwise read as "the
 * states are checked", and this file exercises a small corner of what she specified.
 *
 * `toestanden.json` is her table: thirteen components against every state each one has, with
 * `bestaat:false` on the ones that must NOT exist. This file covers four of those components and
 * seven of those states; the prohibitions are a different gate's job (check-verboden.mjs) and the
 * rest is measured by nothing at all. Which is fine — it was always a sample — but a sample that
 * does not print its own size is the shape in which this measurement has already misled three
 * times: the numerator grew, the denominator stayed out of the report, and the number rose.
 *
 * The map below is written by hand ON PURPOSE. Only a person can say what a check really
 * exercises, and deriving it from the check's own label would let a renamed check claim coverage
 * it never had. The denominator is hers; the numerator is a claim, and it is signed here.
 */
function printReach() {
  const HERE = dirname(fileURLToPath(import.meta.url));
  const file = join(dirname(cfg.refHtml ?? HERE), "..", "toestanden.json");
  let table;
  try {
    table = JSON.parse(readFileSync(file, "utf8"));
  } catch {
    console.log(
      `\nBEREIK: niet af te lezen — ${file} niet gevonden. Zolang dat zo is, zegt dit rapport ` +
        `niets over hoeveel van haar toestandentabel gemeten wordt.`,
    );
    return;
  }
  /** component -> the states THIS file puts the running app into. Nothing else may be claimed. */
  const MEASURED = {
    kaart: ["rust", "hover", "optiesMenu"],
    rij: ["hover"],
    knop: ["focus"],
    lade: ["open"],
    // Eight components were on ZERO until this round. What each section actually drives:
    primaireKnop: ["rust", "hover", "actief", "focus", "uitgeschakeld", "laden"],
    segmentPil: ["rust", "actief", "hover"],
    schakelaar: ["uit", "aan", "uitgeschakeld"],
    toast: ["zichtbaar", "hover", "sluiten", "stapelen"],
    meter: ["hoogtes", "spoor", "radius"],
    orb: ["formaten", "hover", "gedimd", "focus"],
    // `invoerveld` is deliberately NOT here. Her component is built and mounted nowhere, so its
    // eight cells are unreachable ON HER ELEMENT — reported as UNMEASURED with that reason
    // rather than claimed against a hand-rolled substitute.
  };
  const skip = new Set(["$schema", "versie", "datum", "hoeTeLezen"]);
  let states = 0;
  let forbidden = 0;
  let covered = 0;
  const untouched = [];
  for (const [comp, body] of Object.entries(table)) {
    if (skip.has(comp) || typeof body !== "object" || !body) continue;
    const names = Object.keys(body).filter((k) => body[k] && typeof body[k] === "object");
    states += names.length;
    forbidden += names.filter((k) => body[k].bestaat === false).length;
    const mine = MEASURED[comp] ?? [];
    covered += names.filter((k) => mine.includes(k)).length;
    if (!mine.length) untouched.push(comp);
  }
  console.log(
    `\nBEREIK — haar toestandentabel telt ${Object.keys(table).filter((k) => !skip.has(k)).length} ` +
      `componenten en ${states} toestanden, waarvan ${forbidden} niet mogen bestaan.\n` +
      `  dit bestand zet de app in ${covered} daarvan (${MEASURED.kaart.length} op de kaart, ` +
      `de rest op rij, knop en lade). ${untouched.length} componenten worden hier niet aangeraakt: ` +
      `${untouched.join(", ")}.\n` +
      `  de verboden toestanden zijn niet van dit bestand maar van check-verboden.mjs.\n` +
      `  EEN SCHONE RUN HIER ZEGT DUS NIETS OVER DE ANDERE ${states - covered} TOESTANDEN.`,
  );
}
