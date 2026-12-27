/**
 * Measures ONE delivered COMPONENT against the same component in the running app.
 *
 * ── BEFORE YOU REPORT ANYTHING THIS FILE PRINTS ───────────────────────────────────────────────
 *
 * **Am I measuring the same element on both sides?** If the answer is not clearly yes, render both
 * (`--shots <dir>`) and LOOK before writing a word about it. That question has been the answer
 * three times: `dialogen-rekeningen` compared her standalone add-account dialog against our
 * accounts list panel; `categoriseren` compared her bulk-assign table against our per-category
 * workbench in its empty state; and this file's own row definition — `[role="switch"]` — is true
 * of her markup and false of ours, which invented a divider difference and a height difference
 * that did not exist. Twice those reached the owner as findings before anyone knew.
 *
 * A probe is perfectly capable of measuring twenty properties accurately about two things that
 * have nothing to do with each other. `ref=—` on several keys at once is the shape of a mismatch
 * rather than of a defect. Looking costs less than the repair it would otherwise cause.
 *
 * `measure.mjs` compares the dashboard: it finds surfaces by their uppercase micro-label and
 * reads type, colour and card box. That probe is blind to everything a component is made of —
 * a menu row's height, a modal's grid, a panel's header chain, a switch's knob ring. A component
 * that "looks about right" in a screenshot is exactly the case this repository has already paid
 * for twice, so components get measured too, by the same rule: one row per property that
 * differs, and every row needs a verdict — deliberate or missed.
 *
 * Run from `frontend/`:
 *   PLAYWRIGHT_BROWSERS_PATH=./.playwright-browsers node harness/design/component.mjs [case] [--theme dark]
 *
 * With no case it runs every case configured in `local.config.json` and prints a coverage block.
 *
 * ── Why this file serves the reference over HTTP ──────────────────────────────────────────────
 *
 * The delivered pages compose themselves: an in-situ page pulls its component in with
 * `<dc-import name="...">`, and the runtime resolves that by `fetch()`-ing the sibling file. Under
 * `file://` that fetch is blocked, and the failure is SILENT in the worst way — the page still
 * renders its prose, its headings and its frames, and simply leaves the component out. Zero
 * buttons, no error, a screenshot that looks like a designer's document. Every trap in this
 * harness has that shape, so this one gets the same treatment: the reference directory is served
 * over loopback HTTP, and `assertComponentMounted` refuses a frame that came back empty.
 *
 * Serving also means the harness never writes into the delivered directory. A case that needs a
 * prop the delivered file does not default to (the panel's five `geval`s) is composed as a frame
 * page in the SAME origin, so `./support.js` and the sibling fetch both resolve.
 */
import { chromium } from "playwright";
import { createServer } from "node:http";
import { readFileSync, existsSync, mkdirSync } from "node:fs";
import { extname, join, isAbsolute, dirname, basename } from "node:path";
import { fileURLToPath } from "node:url";
import { loadConfig, referenceFailure, fontMapBanner, assertReferenceFonts } from "./config.mjs";
import { openApp } from "./render.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));

// ── Serving the delivered directory ──────────────────────────────────────────────────────────

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".woff2": "font/woff2",
};

/**
 * Static server over the delivered directory, plus one virtual page: `/__frame`, whose body is
 * supplied per request from `frames`. The frame lives in the same origin as the components so
 * the runtime's sibling fetch resolves; nothing is ever written into the delivered tree.
 */
function serveReference(roots, frames) {
  const server = createServer((req, res) => {
    const url = new URL(req.url, "http://127.0.0.1");
    // Which delivery this request belongs to. The handoff is no longer one directory — v3.6 adds
    // its own support.js and tokens.css beside v3.5's, so serving them into one namespace would
    // hand a v3.5 component v3.6's runtime, or the reverse, depending on which name won. Each
    // delivery gets a mount instead, and a frame is served UNDER its own mount so the runtime's
    // relative sibling fetch lands in the right delivery without knowing any of this.
    // Decoded, because a mount is keyed by the directory's plain name: a delivery root with a
    // space in its name arrives percent-encoded, matched no mount, and every request under it,
    // the frame included, answered 404.
    const seg = url.pathname.split("/").filter(Boolean).map(decodeURIComponent);
    const mount = roots.has(seg[0]) ? seg[0] : "";
    const dir = roots.get(mount);
    const rest = "/" + seg.slice(mount ? 1 : 0).join("/");
    if (rest === "/__frame") {
      const body = frames.get(url.searchParams.get("id"));
      if (!body) {
        res.writeHead(404).end("no such frame");
        return;
      }
      res.writeHead(200, { "content-type": MIME[".html"] }).end(body);
      return;
    }
    const file = join(dir, rest);
    // Refuse a path that climbs out of the served directory. This server is loopback-only and
    // short-lived, but it is pointed at a directory that sits OUTSIDE the public tree.
    if (!file.startsWith(dir) || !existsSync(file)) {
      res.writeHead(404).end("not found");
      return;
    }
    res
      .writeHead(200, { "content-type": MIME[extname(file)] ?? "application/octet-stream" })
      .end(readFileSync(file));
  });
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => {
      const { port } = server.address();
      resolve({ origin: `http://127.0.0.1:${port}`, close: () => server.close() });
    });
  });
}

/** The frame page: the designer's own alias block, then the component, and nothing else. */
function frameHtml({ component, props, varsCss, overlayScoped, dark, frameVars }) {
  const attrs = Object.entries(props ?? {})
    .map(([k, v]) => ` ${k}="${String(v).replace(/"/g, "&quot;")}"`)
    .join("");
  return `<!DOCTYPE html><html${dark ? ' data-theme="dark"' : ""}><head><meta charset="utf-8">
<script src="./support.js"></script>
<style>
${varsCss}
html,body{margin:0;background:var(--bg);font-family:var(--f-sans),system-ui,sans-serif}
/* The frame is a fixed-height flex column so a panel's height:100% has a height to inherit.
   componenten.md §1 calls this out as the mount trap: without it the body never gets a scroll
   boundary and the footer — where the primary action lives — is pushed out of view. */
#frame{position:absolute;top:0;left:0;height:900px;display:flex;align-items:flex-start;${Object.entries(
    frameVars ?? {},
  )
    .map(([k, v]) => `${k}:${v}`)
    .join(";")}}
#frame > *{height:100%}
</style></head><body>
<x-dc>
<div id="frame"${overlayScoped ? ' class="op-overlay"' : ""}><dc-import name="${component}"${attrs}></dc-import></div>
</x-dc>
</body></html>`;
}

// ── Finding the component root on each side ──────────────────────────────────────────────────

/**
 * Find the component's own root inside the frame.
 *
 * Two shapes exist in the delivered set, and the difference is not cosmetic:
 *
 *  - an IMPORTABLE component (the menu, the panel) mounts as its own root. The runtime wraps it
 *    in hosts of its own, which carry no inline `style`; the delivered root always does, so the
 *    first inline-styled element under the frame is it.
 *  - a DOCUMENT page (the cards modal) is a whole essay — prose, a comparison table, and the
 *    component drawn twice, light and dark, inline. Taking "the first styled element" there
 *    would measure the essay's layout wrapper and report a confident set of nonsense. Those
 *    cases name the width they are looking for, and WHICH of the copies (`refRootIndex`).
 */
const REF_ROOT = ({ width, index, contains, kind, up, selector }) => {
  const frame = document.getElementById("frame");
  // A surface inside the IJKPUNT, named outright. The ijkpunt is her rank-1 source and it draws
  // several things the loose files also draw — the period popover among them — so a case that can
  // be reached there names it rather than falling back to a study she has retired.
  if (selector) {
    const hits = [...frame.querySelectorAll(selector)].filter(
      (e) => e.getBoundingClientRect().width > 0,
    );
    if (!hits.length) return { found: false, why: `nothing matches "${selector}"` };
    if (hits.length > 1 && index === undefined)
      return { found: false, why: `"${selector}" matched ${hits.length} elements; name an index` };
    hits[index ?? 0].setAttribute("data-harness-root", "1");
    return { found: true, count: hits.length };
  }
  // A region of a whole delivered PAGE — the dashboard file holds every surface at once, so a
  // case names the text that identifies its region and, optionally, what to climb to from
  // there: the enclosing card, or N parents up. Text is used to FIND the region, never to
  // measure anything in it.
  if (contains) {
    // `cardByTitle` matches the card's TITLE exactly — the element whose whole text is the name
    // and which is set at the card-title size. Substring matching is not precise enough on a
    // page that holds every surface at once: "Vermogen" is a card title AND a micro-label in the
    // KPI zone, and the smallest element containing it is the label, so a substring match
    // measured the wrong card while looking entirely correct.
    const hits =
      kind === "cardByTitle"
        ? [...frame.querySelectorAll("*")].filter((e) => {
            const r = e.getBoundingClientRect();
            return (
              (e.textContent || "").trim() === contains &&
              r.width > 0 &&
              Math.round(parseFloat(getComputedStyle(e).fontSize)) === 17
            );
          })
        : [...frame.querySelectorAll("*")].filter(
            (e) => (e.textContent || "").includes(contains) && e.getBoundingClientRect().width > 0,
          );
    if (!hits.length) return { found: false, why: `no element contains "${contains}"` };
    const area = (e) => e.getBoundingClientRect().width * e.getBoundingClientRect().height;
    let node = hits.sort((a, b) => area(a) - area(b))[0];
    if (kind === "card" || kind === "cardByTitle") {
      while (node && node !== frame) {
        const s = getComputedStyle(node);
        if (parseFloat(s.borderTopLeftRadius) >= 10 && s.backgroundColor !== "rgba(0, 0, 0, 0)")
          break;
        node = node.parentElement;
      }
      if (!node || node === frame) return { found: false, why: `no card encloses "${contains}"` };
    }
    for (let i = 0; i < (up ?? 0); i++) node = node.parentElement;
    node.setAttribute("data-harness-root", "1");
    return { found: true, count: hits.length };
  }
  if (width) {
    const hits = [...frame.querySelectorAll("*")].filter((e) => {
      const r = e.getBoundingClientRect();
      // A tolerance, because her two copies are not the same width: the light modal is 720 with
      // no border and the dark one is 720 PLUS a 1px border on each side, so an exact match
      // finds one copy and then cannot be asked for the other.
      return (
        Math.abs(r.width - width) <= 2 &&
        r.height > 40 &&
        parseFloat(getComputedStyle(e).borderTopLeftRadius) > 0
      );
    });
    if (!hits.length) return { found: false, why: `no ${width}px element in the reference page` };
    const pick = hits[index ?? 0];
    if (!pick)
      return {
        found: false,
        why: `only ${hits.length} ${width}px element(s), wanted index ${index}`,
      };
    pick.setAttribute("data-harness-root", "1");
    return { found: true, count: hits.length };
  }
  const root = frame.querySelector("[style]");
  if (!root) return { found: false, why: "no inline-styled root under the frame" };
  root.setAttribute("data-harness-root", "1");
  return { found: true, count: 1 };
};

/**
 * ASSERT — the frame actually mounted the component.
 *
 * A blocked sibling fetch leaves the frame present and EMPTY, which reads as "the component has
 * no content" rather than "the component never loaded". Check for the inline-styled root and for
 * some interactive content; refuse otherwise.
 */
async function assertComponentMounted(page, label) {
  // Poll rather than sleep-then-check. The delivered pages differ by an order of magnitude in
  // size — a 252px menu mounts in a frame, a document page that imports the whole dashboard does
  // not — and a fixed wait tuned on the small one turns the big one into "mounted nothing".
  await page
    .waitForFunction(
      () => {
        const root = document.getElementById("frame")?.querySelector("[style]");
        return !!root && root.getBoundingClientRect().width > 0;
      },
      undefined,
      { timeout: 15000 },
    )
    .catch(() => {});
  const state = await page.evaluate(() => {
    const frame = document.getElementById("frame");
    const root = frame?.querySelector("[style]");
    return {
      html: (frame?.innerHTML ?? "").length,
      hasRoot: !!root,
      width: root ? Math.round(root.getBoundingClientRect().width) : 0,
      controls: frame ? frame.querySelectorAll("button, a, input").length : 0,
    };
  });
  if (!state.hasRoot || state.width === 0) {
    throw new Error(
      `The reference frame for "${label}" mounted nothing (${state.html} chars of markup, ` +
        `${state.controls} controls). The runtime resolves <dc-import> by fetching the sibling ` +
        `file, which fails SILENTLY when the page is opened over file:// — it renders the frame ` +
        `and omits the component. Check that the reference directory is being served over HTTP.`,
    );
  }
}

// ── The probes ───────────────────────────────────────────────────────────────────────────────

/**
 * Shared measuring helpers, injected into both documents.
 *
 * Everything is read from computed style and real geometry, never from class names — the two
 * documents have nothing in common there (hers is inline-styled, ours is Tailwind + tokens), and
 * a probe that knew about either one would only ever confirm itself.
 */
const HELPERS = `
  const r1 = (n) => Math.round(n * 10) / 10;
  const visible = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const cs = (e) => getComputedStyle(e);
  // "sans-serif" CONTAINS "serif". A naive test therefore answered yes for every element that
  // inherits the body's sans fallback — a property that cannot fail is not a check. Drop the
  // sans- forms first, then look for the families the design actually sets.
  const isSerif = (fam) => /newsreader|georgia|lora|serif/i.test(String(fam).replace(/sans-serif|ui-sans-serif/gi, ""));
  const all = (root, sel) => [...root.querySelectorAll(sel)].filter(visible);
  const px = (v) => (v === "normal" ? 0 : parseFloat(v) || 0);
  const rect = (e) => e.getBoundingClientRect();
  // One value when every element agrees, a joined list when they do not — a component whose rows
  // are not uniform is itself a finding, and averaging it away would hide that.
  const uniform = (els, fn) => {
    const vals = [...new Set(els.map(fn).map(String))];
    return vals.length ? vals.sort().join(" | ") : null;
  };
  const type = (e) => e && ({
    size: cs(e).fontSize,
    weight: cs(e).fontWeight,
    serif: isSerif(cs(e).fontFamily) ? "yes" : "no",
    track: cs(e).letterSpacing,
    color: cs(e).color,
    transform: cs(e).textTransform,
  });
  const box = (e) => e && ({
    w: r1(rect(e).width),
    h: r1(rect(e).height),
    pad: cs(e).padding,
    radius: cs(e).borderTopLeftRadius,
    bg: cs(e).backgroundColor,
  });
  const put = (out, prefix, obj) => { for (const [k, v] of Object.entries(obj ?? {})) if (v != null) out[prefix + "." + k] = String(v); };
  /**
   * A bottom edge, as paint rather than as two properties.
   *
   * "width + colour" reported a difference on two heads that BOTH draw no rule at all: a border of
   * zero width still has a computed colour, and the two sides inherit a different one from their
   * own text colour. Nobody can see it, nobody can act on it, and it is the same class as the row
   * counts her 8 August ruling threw out — a value that is real in the DOM and absent from the
   * design. No border, no colour.
   */
  const edge = (e) => (parseFloat(cs(e).borderBottomWidth) > 0
    ? cs(e).borderBottomWidth + " " + cs(e).borderBottomColor
    : "none");
  /**
   * The largest type inside a subtree — the component's own answer, whatever element carries it.
   *
   * An element whose only element-children are SVGs counts as a leaf. A title with an icon in
   * front of it is one element with two kinds of child, and requiring zero children made the
   * probe blind to it: on the categorise workbench her bare title was found and ours -- the same
   * words, in the same serif, with a 16px mark beside them -- was skipped, so the row compared
   * her title against our SUBTITLE and reported five differences in type that were really one
   * missing element. microLabels() two blocks down had already made exactly this allowance.
   */
  const leafish = (e) => [...e.children].every((c) => c.tagName.toLowerCase() === "svg");
  const biggest = (root, max) => {
    let best = null;
    for (const e of root.querySelectorAll("*")) {
      if (!leafish(e) || !(e.textContent || "").trim() || !visible(e)) continue;
      const size = parseFloat(cs(e).fontSize);
      if (max && size > max) continue;
      if (!best || size > best.size) best = { el: e, size };
    }
    return best?.el ?? null;
  };
  // A micro-label as tokens.css defines it: small, uppercase, carrying the .09em tracking.
  const microLabels = (root) => all(root, "*").filter((e) => {
    if (![...e.children].every((c) => c.tagName.toLowerCase() === "svg")) return false;
    const s = cs(e);
    return s.textTransform === "uppercase" && px(s.letterSpacing) > 0.7 && parseFloat(s.fontSize) < 13;
  });
  /**
   * The stroke weight an icon actually PAINTS, in px.
   *
   * Comparing the stroke-width attribute is comparing two different units. Her icons are drawn
   * on viewBox 16 and ours on lucide's viewBox 24, so the same "1.3" is 1.22px in her set and
   * 0.81px in ours — a third lighter, on every icon in the app, reported as a viewBox difference
   * that reads like a note about file format. Multiply by the scale and the row means something.
   */
  const strokePx = (svg) => {
    const w = parseFloat(svg.getAttribute("stroke-width") || cs(svg).strokeWidth) || 0;
    // Split on a plain space, NOT on a whitespace regex. These probes are template literals, so
    // a lone backslash-s in one becomes the letter "s" — the split then matches nothing, the
    // viewBox silently falls back to 24, and both sides compute the same wrong number. That is
    // this harness's own failure mode, scored against itself: the row agreed and meant nothing.
    const raw = svg.getAttribute("viewBox");
    const vb = (raw || "0 0 24 24").trim().split(" ").filter(Boolean);
    const span = parseFloat(vb[2]);
    if (!span) throw new Error("unparseable viewBox: " + raw);
    return Math.round(w * (rect(svg).width / span) * 100) / 100;
  };
  // A switch, on either side: role=switch, or the delivered markup's pill-with-a-knob.
  const switches = (root) => all(root, '[role="switch"]');
  /**
   * THE ROW, and it is not the switch.
   *
   * "A row is a [role=switch]" is true of her markup — her row IS the control — and false of ours
   * since her own R17 v4.5 put a second switch on every row (the "stays full in Zen" toggle). So
   * the probe compared her ROW against our inner button and reported five differences from one
   * modelling error: 18 rows against 28 (14 cards x 2 switches), a 1px rule against 0px because
   * our rule sits on the container the probe never looked at, two heights, two paddings and two
   * radii because our second switch is a 26px circle.
   *
   * A row is therefore the smallest element containing every switch that shares its vertical
   * band. One switch on the row gives the switch; two give the container that holds both.
   */
  const rowsOf = (root) => {
    const out = new Set();
    for (const sw of switches(root)) {
      let n = sw;
      // Climb until the element is one item of a STACKED LIST — three or more visible siblings
      // that do not overlap vertically. Grouping by vertical band alone merged the modal's two
      // COLUMNS, whose first rows share a centre line, and produced a "row" 491px tall.
      while (n.parentElement && n.parentElement !== root) {
        const sibs = [...n.parentElement.children].filter(visible);
        const stacked =
          sibs.length >= 3 &&
          sibs.every((c, i) => i === 0 || rect(c).top >= rect(sibs[i - 1]).bottom - 2);
        if (stacked) break;
        n = n.parentElement;
      }
      out.add(n);
    }
    return [...out];
  };
`;

/** The account menu — 252px, rows, avatar, the version footer. */
const PROBE_MENU = `
  const out = {};
  put(out, "box", box(root));
  out["box.border"] = cs(root).borderTopWidth + " " + cs(root).borderTopStyle + " " + cs(root).borderTopColor;
  out["box.shadow"] = cs(root).boxShadow;

  // Identity block: the avatar is the round element in the 28-40px band; the name and the mail
  // address are the two text lines beside it.
  const avatar = all(root, "*").find((e) => {
    const r = rect(e); const s = cs(e);
    return parseFloat(s.borderTopLeftRadius) >= 100 && r.width >= 26 && r.width <= 40 && Math.abs(r.width - r.height) < 2;
  });
  if (avatar) { put(out, "avatar", box(avatar)); put(out, "avatar", type(avatar)); }

  // The delivered runtime wraps every interpolation in a span of its own, so the avatar's letter
  // is a LEAF inside the avatar rather than the avatar itself. Excluding the avatar node alone
  // let that letter through as "the name", and the two identity lines then shifted by one — a
  // whole block of confident, wrong rows. Exclude the avatar's subtree, not the avatar.
  const identity = avatar ? avatar.parentElement : null;
  const lines = identity ? all(identity, "*").filter((e) => !e.children.length && (e.textContent || "").trim() && !avatar.contains(e)) : [];
  if (lines[0]) put(out, "name", type(lines[0]));
  if (lines[1]) put(out, "email", type(lines[1]));

  // Rows: the menu's own items. Every one carries an icon slot and one label.
  const rows = all(root, 'button, a[href]').filter((e) => (e.textContent || "").trim().length > 0);
  out["row.count"] = String(rows.length);
  out["row.height"] = uniform(rows, (e) => r1(rect(e).height));
  out["row.pad"] = uniform(rows, (e) => cs(e).padding);
  out["row.radius"] = uniform(rows, (e) => cs(e).borderTopLeftRadius);
  out["row.gap"] = uniform(rows, (e) => cs(e).gap);
  const labels = rows.map((e) => [...e.children].map((c) => c).find((c) => (c.textContent || "").trim())).filter(Boolean);
  out["row.label.size"] = uniform(labels, (e) => cs(e).fontSize);
  out["row.label.color"] = uniform(labels, (e) => cs(e).color);
  const icons = rows.map((e) => e.querySelector("svg")).filter(Boolean);
  out["row.icon.count"] = String(icons.length);
  out["row.icon.size"] = uniform(icons, (e) => r1(rect(e).width) + "x" + r1(rect(e).height));
  out["row.icon.strokePx"] = uniform(icons, strokePx);

  // Rules: 1px separators between the groups.
  const rules = all(root, "*").filter((e) => rect(e).height <= 1.5 && rect(e).width > 40);
  out["rule.count"] = String(rules.length);
  out["rule.color"] = uniform(rules, (e) => cs(e).backgroundColor);

  // The version footer is the last text line in the menu.
  const texts = all(root, "*").filter((e) => !e.children.length && (e.textContent || "").trim());
  const foot = texts[texts.length - 1];
  if (foot) { put(out, "version", type(foot)); out["version.numeric"] = cs(foot).fontVariantNumeric; }
  return out;
`;

/** The cards modal — 720px, header band, two columns, 42px switch rows. */
const PROBE_MODAL = `
  const out = {};
  put(out, "box", box(root));
  out["box.shadow"] = cs(root).boxShadow;

  // The head is the band above the body: the child that carries a bottom border.
  const kids = [...root.children].filter(visible);
  const head = kids.find((e) => parseFloat(cs(e).borderBottomWidth) > 0) ?? kids[0];
  if (head) {
    out["head.pad"] = cs(head).padding;
    out["head.bg"] = cs(head).backgroundColor;
    out["head.border"] = edge(head);
    /* THE TITLE IS THE BIGGEST TYPE IN THE HEAD, not whichever tag we happen to use.
       This looked for h1/h2/h3, and her drawings do not use them — she titles a dialog with a
       styled <span>. So on her side the title was never found, the "sub" slot took her TITLE, and
       the probe printed twelve rows: six under head.sub with values only she had, six under
       head.title with values only we had. Every one of the six PAIRS was identical — 23px, 500,
       serif, -0.23px, the same ink. Twelve differences, none of them a difference.
       Reading the shape instead of the tag makes both sides answer the same question. */
    const title = biggest(head);
    if (title) put(out, "head.title", type(title));
    const sub = [...head.querySelectorAll("p,span")].filter((e) => !e.children.length && (e.textContent || "").trim() && e !== title)[0];
    if (sub) put(out, "head.sub", type(sub));
    const btns = all(head, "button");
    out["head.button.count"] = String(btns.length);
    out["head.button.size"] = uniform(btns, (e) => r1(rect(e).width) + "x" + r1(rect(e).height));
    out["head.button.radius"] = uniform(btns, (e) => cs(e).borderTopLeftRadius);
    const svgs = btns.map((b) => b.querySelector("svg")).filter(Boolean);
    out["head.button.icon"] = uniform(svgs, (e) => r1(rect(e).width) + "x" + r1(rect(e).height));
    out["head.button.strokePx"] = uniform(svgs, strokePx);
  }

  const body = kids[kids.length - 1];
  if (body && body !== head) {
    out["body.pad"] = cs(body).padding;
    out["body.display"] = cs(body).display;
    out["body.columns"] = cs(body).gridTemplateColumns;
    out["body.gap"] = cs(body).columnGap;
  }

  const micro = microLabels(root);
  out["col.label.count"] = String(micro.length);
  out["col.label.size"] = uniform(micro, (e) => cs(e).fontSize);
  out["col.label.track"] = uniform(micro, (e) => cs(e).letterSpacing);
  out["col.label.weight"] = uniform(micro, (e) => cs(e).fontWeight);
  out["col.label.color"] = uniform(micro, (e) => cs(e).color);

  const rows = rowsOf(root);
  out["row.count"] = String(rows.length);
  out["row.height"] = uniform(rows, (e) => r1(rect(e).height));
  /* PADDING AND RADIUS BELONG TO THE THING THAT HIGHLIGHTS, not to whatever box encloses it.
     Her row IS the switch -- one element carrying the padding, the rule and the 3px corner. Ours
     cannot be: her own R17 hung a SECOND switch on every row and it has to sit outside the first
     button. So this read her button against our wrapper and reported 10px 4px against 0px 4px,
     and radius 3 against 0, while the app paints her 10 and her 3 on the button inside to the
     pixel. Same question on both sides now -- the element that answers the pointer. */
  const hot = (e) => e.querySelector('[role="switch"]') ?? e;
  out["row.pad"] = uniform(rows, (e) => cs(hot(e)).padding);
  out["row.radius"] = uniform(rows, (e) => cs(hot(e)).borderTopLeftRadius);
  out["row.border"] = uniform(rows, edge);
  const rowLabels = rows.map((e) => [...e.querySelectorAll("*")].find((c) => !c.children.length && (c.textContent || "").trim())).filter(Boolean);
  out["row.label.size"] = uniform(rowLabels, (e) => cs(e).fontSize);
  out["row.label.color"] = uniform(rowLabels, (e) => cs(e).color);

  // The switch itself: track, then the knob inside it. The knob's contrast is a RING, so the
  // ring is measured as its own property — a knob without one is the v3.4 mistake back again.
  const tracks = rows.map((e) => [...e.querySelectorAll("*")].find((c) => {
    const rr = rect(c); return rr.width > 30 && rr.width < 46 && rr.height > 16 && rr.height < 26 && parseFloat(cs(c).borderTopLeftRadius) >= 100;
  })).filter(Boolean);
  out["switch.count"] = String(tracks.length);
  out["switch.track"] = uniform(tracks, (e) => r1(rect(e).width) + "x" + r1(rect(e).height));
  const knobs = tracks.map((t) => [...t.querySelectorAll("*")].find((c) => rect(c).width > 10 && rect(c).width < 20)).filter(Boolean);
  out["switch.knob"] = uniform(knobs, (e) => r1(rect(e).width) + "x" + r1(rect(e).height));
  out["switch.knob.bg"] = uniform(knobs, (e) => cs(e).backgroundColor);
  // The ring is the whole argument for this control, so it is read as PAINT rather than as a
  // property name: her knob draws it with a border, ours with a Tailwind ring, which is a
  // box-shadow with a spread. Taking the first shadow segment picked up the ring-OFFSET, which
  // is transparent — a ring reported as "rgb(255…" that is really the colour behind it.
  out["switch.knob.ring"] = uniform(knobs, (e) => {
    const w = parseFloat(cs(e).borderTopWidth) || 0;
    if (w > 0) return r1(w) + "px " + cs(e).borderTopColor;
    const seg = (cs(e).boxShadow.match(/(rgba?\\([^)]*\\)|#[0-9a-f]+)[^,]*/gi) || []).find((x) => {
      const nums = x.match(/-?[\\d.]+px/g) || [];
      return parseFloat(nums[nums.length - 1] || "0") > 0;
    });
    if (!seg) return "none";
    const nums = seg.match(/-?[\\d.]+px/g) || [];
    return parseFloat(nums[nums.length - 1]) + "px " + (seg.match(/rgba?\\([^)]*\\)|#[0-9a-f]+/i) || [""])[0];
  });
  return out;
`;

/** The side panel — the header chain, the scrolling body, the footer that only edits get. */
const PROBE_PANEL = `
  const out = {};
  out["box.w"] = String(r1(rect(root).width));
  out["box.bg"] = cs(root).backgroundColor;
  out["box.radius"] = cs(root).borderTopLeftRadius;
  out["box.borderLeft"] = cs(root).borderLeftWidth + " " + cs(root).borderLeftColor;

  const kids = [...root.children].filter(visible);
  const scroller = kids.find((e) => /auto|scroll/.test(cs(e).overflowY));
  const head = kids.find((e) => parseFloat(cs(e).borderBottomWidth) > 0 && e !== scroller) ?? kids[0];
  const foot = kids.find((e) => parseFloat(cs(e).borderTopWidth) > 0 && e !== head && e !== scroller);

  if (head) {
    out["head.pad"] = cs(head).padding;
    out["head.bg"] = cs(head).backgroundColor;
    out["head.border"] = edge(head);
    out["head.gap"] = cs(head).rowGap;
    const eyebrow = microLabels(head)[0];
    if (eyebrow) put(out, "head.eyebrow", type(eyebrow));
    const title = biggest(head);
    if (title) put(out, "head.title", type(title));
    // The answer sits BESIDE the title at the same 20px, so "the biggest type" cannot tell them
    // apart. What distinguishes it is that it is a figure: serif AND tabular.
    const answer = all(head, "*").find((e) => !e.children.length && (e.textContent || "").trim() && isSerif(cs(e).fontFamily) && /tabular/.test(cs(e).fontVariantNumeric));
    if (answer) put(out, "head.answer", type(answer));
    const close = all(head, "button").filter((b) => !(b.textContent || "").trim())[0];
    if (close) { put(out, "head.close", box(close)); }
    const action = all(head, "button").filter((b) => (b.textContent || "").trim())[0];
    if (action) { out["head.action.pad"] = cs(action).padding; out["head.action.radius"] = cs(action).borderTopLeftRadius; out["head.action.size"] = cs(action).fontSize; }
    out["head.action.count"] = String(all(head, "button").filter((b) => (b.textContent || "").trim()).length);
  }

  if (scroller) {
    out["body.pad"] = cs(scroller).padding;
    out["body.gap"] = cs(scroller).rowGap;
    out["body.overflowY"] = cs(scroller).overflowY;
    // The panel root must be exactly as tall as its container; taller means a layer in the mount
    // chain swallowed height:100%, the body never got a scroll boundary and the footer left the
    // screen. componenten.md §1 names this the mount trap.
    out["body.fillsHeight"] = String(Math.abs(rect(root).height - (root.parentElement ? rect(root.parentElement).height : window.innerHeight)) < 2);
    // The section card: the first bordered, radiused block inside the body.
    const section = all(scroller, "*").find((e) => parseFloat(cs(e).borderTopLeftRadius) >= 10 && parseFloat(cs(e).borderTopWidth) > 0);
    if (section) { out["section.pad"] = cs(section).padding; out["section.radius"] = cs(section).borderTopLeftRadius; out["section.bg"] = cs(section).backgroundColor; out["section.border"] = cs(section).borderTopWidth + " " + cs(section).borderTopColor; }
    // The summary is the body's FIRST block, not merely something round and unbordered — the
    // password panel's strength meter is four pill segments, and searching the whole subtree
    // found one of those and reported it as the summary, complete with a confident padding and
    // ground. A summary is a direct child of the scroller and carries the 30px answer.
    const summary = [...scroller.children].filter(visible).find((e) => {
      if (parseFloat(cs(e).borderTopLeftRadius) < 10 || cs(e).backgroundColor === "rgba(0, 0, 0, 0)") return false;
      const big = biggest(e);
      return big && parseFloat(cs(big).fontSize) >= 24;
    });
    if (summary) {
      out["summary.pad"] = cs(summary).padding;
      out["summary.bg"] = cs(summary).backgroundColor;
      out["summary.radius"] = cs(summary).borderTopLeftRadius;
      const amount = biggest(summary);
      if (amount) put(out, "summary.amount", type(amount));
    }
  }

  /* ── WHAT A SECTION CONTAINS ────────────────────────────────────────────────────────────────
     Everything above reads the panel's ANATOMY: the head, the scroller, the first section's box,
     the summary, the footer. Four of the five panels scored zero on all of it while the rendered
     pictures visibly differed, because none of it looks INSIDE a section. Rendering both sides and
     looking is what found that; this block is what makes the probe able to find it.

     Three readings, one per gap that the pictures showed, and each one deliberately structural so
     no text content is compared. There was a fourth — a count of in-flow text links — and the
     designer ruled it out on 8 August 2026: eight budgets make eight links and her fixture makes
     none, so her 0 and our 8 were both correct and the difference could never be acted on:
       tiles   her budget rows carry ONE tile colour, ours tint per category. 'uniform' returns a
               joined list when the values disagree, so "one ground" and "nine grounds" are
               different strings rather than an average that hides it.
       fields  her transaction DETAILS is a 3x3 grid of nine labelled fields; ours puts three on a
               row and then breaks to one column. Read as the DECLARED track count of the grid the
               labels stand in — her ruling, and the correction of this reading's first form, which
               counted distinct left edges and was therefore a tally of where the data landed.
       lines   our micro-labels run longer than hers and two of them wrap. Measured as height over
               line-height, never as text: a label that takes two lines is two lines in any
               language, which is the point. */
  if (scroller) {
    /* A SECTION IS A BORDERED, RADIUSED BLOCK — not whatever happens to be a direct child of the
       scroller. Taking the children worked on our panels and found NOTHING on hers, because her
       markup nests one level further; the diff then printed ref=— on three keys, which reads as
       "she does not have these" when the truth was "the probe did not look". Same shape as the
       findings this widening exists to catch, introduced by the widening itself.
       Falls back to the scroller so a panel with no section card is still read rather than skipped. */
    const sections = all(scroller, "*").filter(
      (e) => parseFloat(cs(e).borderTopLeftRadius) >= 10 && parseFloat(cs(e).borderTopWidth) > 0,
    );
    /* OUTERMOST ONLY. A section card can hold another one, and counting both made every label
       count twice — once under its own block and once under the block around it — which is where
       "7 columns" came from on a three-column grid. */
    const outer = sections.filter((e) => !sections.some((o) => o !== e && o.contains(e)));
    sections.length = 0;
    sections.push(...(outer.length ? outer : [scroller]));
    const inSections = (sel) => [...new Set(sections.flatMap((sec) => all(sec, sel)))];

    /* A tile is the small square ahead of a row's name: a bounded box, roughly square, with a
       ground of its own and no text. Bounded by size so a section card is never mistaken for one. */
    const tiles = inSections("*").filter((e) => {
      const r = rect(e);
      if (r.width < 18 || r.width > 46 || Math.abs(r.width - r.height) > 6) return false;
      if ((e.textContent || "").trim()) return false;
      /* A TILE IS A MARK, NOT A CONTROL. Her round 28px save button is square, wordless and
         filled, so it matched every test above and was reported as a third tile shape — a
         27px round on ink against our 40px square on white, which is a comparison between a
         button and a logo. Three "tile shapes" in one file turned out to be two tiles and a
         control, and the difference it produced could not have been acted on. */
      if (e.closest("button, a[href], [role='button'], [role='switch']")) return false;
      return cs(e).backgroundColor !== "rgba(0, 0, 0, 0)";
    });
    if (tiles.length) {
      /* NO RAW COUNT. How many tiles a panel has is how many rows the dataset has — her accounts
         fixture shows one expanded row against our fourteen — and reporting that as a difference
         is the same mistake one level down. What is DESIGN here is whether the tiles agree with
         each other, which 'uniform' says without counting anything. */
      out["section.tile.size"] = uniform(tiles, (e) => r1(rect(e).width) + "x" + r1(rect(e).height));
      out["section.tile.radius"] = uniform(tiles, (e) => cs(e).borderTopLeftRadius);
      // THE ONE THAT CAUGHT IT: one ground across every tile, or one per row.
      out["section.tile.bg"] = uniform(tiles, (e) => cs(e).backgroundColor);
    }

    /* A LABEL NAMES A FIELD; A PARAGRAPH IS PROSE. Small type alone caught her description block
       and reported it as a label five lines tall, which is true of the element and false about the
       panel. A label stands in a column and is therefore narrower than the section it sits in;
       prose fills the width. Measured against its own section, so it survives any panel width. */
    const labels = inSections("*").filter((e) => {
      if (![...e.children].every((c) => c.tagName.toLowerCase() === "svg")) return false;
      if (!(e.textContent || "").trim()) return false;
      const f = parseFloat(cs(e).fontSize);
      if (!(f > 0 && f <= 12)) return false;
      const own = sections.find((sec) => sec.contains(e));
      return own ? rect(e).width < rect(own).width * 0.6 : true;
    });
    if (labels.length) {
      /**
       * THE COLUMN COUNT IS A DECLARATION, NOT A TALLY — her ruling of 8 August 2026, and she is
       * right that the old form made this meter the defect.
       *
       * It used to bucket every label's LEFT EDGE to 8px and count the distinct buckets, which is
       * a count of where the data happened to land. Her fixture has three fields on a row and ours
       * has five, so the probe printed "3" against "5" and called a difference on a grid both
       * sides declare identically. Her words: a tally with a shape's name is a broken meter, and
       * this file had already written the same lesson two blocks up for the tiles ("NO RAW COUNT")
       * and then not applied it here.
       *
       * The property grid-template-columns computes to used pixel TRACKS, so widths move with the panel
       * but the NUMBER of tracks is what was declared — three tracks stay three tracks whether two
       * fields or nine landed in them. A section that lays its fields out with flex-wrap declares
       * no tracks at all, and says so rather than being given a number it does not have.
       */
      const trackCount = (sec) => {
        /* THE GRID THAT HOLDS THE LABELS, not every grid under the section. A display:grid is a
           centring trick as often as it is a layout — an icon box using place-items:center is a
           one-track grid and would join the reading with a plus, making a difference out of an
           implementation detail rather than out of the field grid being measured. */
        const own = labels.filter((l) => sec.contains(l));
        const holders = [
          ...new Set(
            own
              .map((l) => {
                let e = l.parentElement;
                while (e && e !== sec.parentElement) {
                  if (/grid/.test(cs(e).display)) return e;
                  e = e.parentElement;
                }
                return null;
              })
              .filter(Boolean),
          ),
        ];
        if (!holders.length) return "no grid";
        return [
          ...new Set(
            holders.map((g) => {
              const tpl = cs(g).gridTemplateColumns;
              /* SPLIT ON A PLAIN SPACE. This probe is a TEMPLATE LITERAL, so a backslash in it is
                 cooked before the browser ever sees it: a backslash-s written here arrives as the letter
                 s, so the regex becomes /s+/, and "111px 111px 111px" then splits into ONE
                 element. Every grid then reads "1" — on BOTH sides, so the row agrees and means
                 nothing. This file already carries that warning two hundred lines up and README
                 section 9 is titled after it; it was written into this very function anyway, and
                 caught by re-reading the cooked probe string rather than the source. The computed
                 value of grid-template-columns is single-space separated, so a plain space is
                 also simply correct. */
              return !tpl || tpl === "none" ? "auto" : String(tpl.trim().split(" ").length);
            }),
          ),
        ]
          .sort()
          .join("+");
      };
      out["section.field.columns"] = uniform(
        sections.filter((sec) => labels.some((l) => sec.contains(l))),
        trackCount,
      );
      /* A label that wraps. 'lines' is the height divided by one line — 1 for a label that fits,
         2 for one that does not — and 'uniform' makes "all of them fit" and "two of them do not"
         two different strings. */
      out["section.label.lines"] = uniform(labels, (e) => {
        const lh = px(cs(e).lineHeight) || parseFloat(cs(e).fontSize) * 1.2;
        return Math.max(1, Math.round(rect(e).height / lh));
      });
    }

    /* The property section.link.count IS GONE — her ruling, same date and the same reasoning one step
       further. It counted borderless text affordances inside the sections, which is a count of the
       ROWS THE DATA PRODUCED: eight budgets make eight links, and her fixture makes none. Her 0
       and our 8 were both correct, so the difference it reported could never be acted on. A
       measurement nobody can act on trains the reader to skim the list, which is the one thing a
       gate must not do. */
  }

  out["foot.present"] = String(!!foot);
  // The footer being ON SCREEN is the mount trap's actual symptom: when a layer swallows
  // height:100% the body grows instead of scrolling and pushes the primary action out of view.
  if (foot) out["foot.onScreen"] = String(rect(foot).bottom <= rect(root).bottom + 1);
  if (foot) {
    out["foot.pad"] = cs(foot).padding;
    out["foot.bg"] = cs(foot).backgroundColor;
    out["foot.border"] = cs(foot).borderTopWidth + " " + cs(foot).borderTopColor;
    const btns = all(foot, "button");
    out["foot.button.count"] = String(btns.length);
    // ORDER is the finding — "the primary button stands right, the destructive one left" is a
    // rule of hers that one delivered panel broke. Raw x-positions would differ with every label
    // length, so each button is classified by what it IS and the row is read left to right.
    const ordered = btns.slice().sort((a, b) => rect(a).left - rect(b).left);
    const rgb = (v) => (String(v).match(/[\\\d.]+/g) ?? []).map(Number);
    const kind = (b) => {
      const bg = rgb(cs(b).backgroundColor);
      const filled = (bg[3] ?? 1) > 0.05 && String(cs(b).backgroundColor) !== cs(foot).backgroundColor;
      if (filled) return "primary";
      // Destructive is carried by the TEXT colour — the ground only arrives on hover, and hover
      // is not a state this probe reads. Clay is the only warm hue in the set: red leads.
      const [r, g, bl] = rgb(cs(b).color);
      return r > g + 25 && r > bl + 25 ? "destructive" : "secondary";
    };
    out["foot.button.order"] = ordered.map(kind).join(",");
    const last = ordered[ordered.length - 1];
    if (last) {
      out["foot.primary.pad"] = cs(last).padding;
      out["foot.primary.radius"] = cs(last).borderTopLeftRadius;
      out["foot.primary.size"] = cs(last).fontSize;
      out["foot.primary.weight"] = cs(last).fontWeight;
      out["foot.primary.bg"] = cs(last).backgroundColor;
      out["foot.primary.color"] = cs(last).color;
    }
  }
  return out;
`;

/**
 * A popover — the floating surface itself, and the two properties that decide whether it reads
 * as floating: the GROUND it stands on and the SHADOW that lifts it. A popover painted like a
 * card, over a card, reads as having landed on what is underneath rather than hovering above it,
 * and no amount of repositioning fixes that.
 */
const PROBE_POPOVER = `
  const out = {};
  put(out, "box", box(root));
  out["box.border"] = cs(root).borderTopWidth + " " + cs(root).borderTopStyle + " " + cs(root).borderTopColor;
  out["box.shadow"] = cs(root).boxShadow;
  out["box.gap"] = cs(root).rowGap;

  // The answer between the arrows, and the reading line under it.
  const answer = biggest(root);
  if (answer) put(out, "answer", type(answer));
  const micro = microLabels(root);
  out["group.label.count"] = String(micro.length);
  out["group.label.size"] = uniform(micro, (e) => cs(e).fontSize);
  out["group.label.track"] = uniform(micro, (e) => cs(e).letterSpacing);
  out["group.label.weight"] = uniform(micro, (e) => cs(e).fontWeight);

  // The stepper's arrows: the popover's only icon-only buttons.
  const arrows = all(root, "button").filter((b) => !(b.textContent || "").trim() && b.querySelector("svg"));
  out["stepper.count"] = String(arrows.length);
  out["stepper.size"] = uniform(arrows, (e) => r1(rect(e).width) + "x" + r1(rect(e).height));
  out["stepper.radius"] = uniform(arrows, (e) => cs(e).borderTopLeftRadius);
  out["stepper.icon"] = uniform(arrows.map((a) => a.querySelector("svg")).filter(Boolean), (e) => r1(rect(e).width));
  out["stepper.icon.strokePx"] = uniform(arrows.map((a) => a.querySelector("svg")).filter(Boolean), strokePx);

  /* THE CHIPS, because the box height had nowhere else to come from.
     Everything above matched and the popover still measured 30px taller than hers. A height is the
     sum of what is inside it, so a probe that reads the box and not its rows can say THAT they
     differ and never WHERE — which is the same shape as the panel probe reading the anatomy and
     not the section. Nine chips over two groups: their padding, size and radius are the height. */
  const chips = all(root, "button").filter((b) => {
    const t = (b.textContent || "").trim();
    if (!t || !arrows.every((a) => a !== b)) return false;
    const r = rect(b);
    if (!(r.height > 16 && r.height < 44 && r.width < rect(root).width * 0.6)) return false;
    /* The month between the arrows is a <button> with text too, and it was coming back as a
       thirteenth chip 40px tall — a set of heights compared against a set is exactly where an
       unpaired member hides. A chip carries CONTROL type; the month carries answer type. */
    /* And it has SIDE padding: a pill is padded away from its own text. The thirteenth had
       '8px 0px' and 13px type — a control of another kind, and one unpaired member is enough to
       make a set comparison say nothing. */
    return parseFloat(cs(b).fontSize) <= 13 && parseFloat(cs(b).paddingLeft) > 0;
  });
  out["chip.count"] = String(chips.length);
  out["chip.size"] = uniform(chips, (e) => r1(rect(e).height));
  out["chip.pad"] = uniform(chips, (e) => cs(e).padding);
  out["chip.radius"] = uniform(chips, (e) => cs(e).borderTopLeftRadius);
  out["chip.type"] = uniform(chips, (e) => cs(e).fontSize + "/" + cs(e).fontWeight);
  /* The PAINTED line, because a chip's height is its padding plus its line and the padding
     matched — reading the height alone says the chips differ and never why. Painted rather than
     declared: hers computes 'normal' and ours now declares 14px, and those two strings differ
     while the ink does not. Same trap as comparing a declared font-family against a computed one. */
  out["chip.line"] = uniform(chips, (e) => {
    const st = cs(e);
    const chrome =
      px(st.paddingTop) + px(st.paddingBottom) + px(st.borderTopWidth) + px(st.borderBottomWidth);
    return r1(rect(e).height - chrome);
  });
  return out;
`;

/** The account chip bar above the transactions card: one row of pills, each an account. */
const PROBE_CHIPS = `
  const out = {};
  out["row.gap"] = cs(root).columnGap;
  const chips = [...root.children].filter(visible);
  out["chip.count"] = String(chips.length);
  out["chip.h"] = uniform(chips, (e) => r1(rect(e).height));
  out["chip.pad"] = uniform(chips, (e) => cs(e).padding);
  out["chip.radius"] = uniform(chips, (e) => cs(e).borderTopLeftRadius);
  out["chip.bg"] = uniform(chips, (e) => cs(e).backgroundColor);
  out["chip.border"] = uniform(chips, (e) => cs(e).borderTopWidth + " " + cs(e).borderTopColor);
  out["chip.gap"] = uniform(chips, (e) => cs(e).columnGap);
  out["chip.size"] = uniform(chips, (e) => cs(e).fontSize);
  out["chip.color"] = uniform(chips, (e) => cs(e).color);

  const icons = chips.map((c) => c.querySelector("svg")).filter(Boolean);
  out["chip.icon.size"] = uniform(icons, (e) => r1(rect(e).width) + "x" + r1(rect(e).height));
  out["chip.icon.strokePx"] = uniform(icons, strokePx);
  out["chip.icon.stroke"] = uniform(icons, (e) => cs(e).stroke);

  // The amount at the end of each chip: the only serif thing in the row, and the only place
  // the row carries a sign colour.
  const amounts = chips
    .map((c) => [...c.querySelectorAll("*")].filter((e) => !e.children.length && /[0-9]/.test(e.textContent || "")).pop())
    .filter(Boolean);
  out["chip.amount.count"] = String(amounts.length);
  out["chip.amount.serif"] = uniform(amounts, (e) => (isSerif(cs(e).fontFamily) ? "yes" : "no"));
  out["chip.amount.size"] = uniform(amounts, (e) => cs(e).fontSize);
  // A separator with its own ink — hers is --ink3 against the chip's --ink2.
  const seps = chips
    .map((c) => [...c.querySelectorAll("*")].find((e) => !e.children.length && (e.textContent || "").trim() === "|"))
    .filter(Boolean);
  out["chip.separator.count"] = String(seps.length);
  out["chip.separator.color"] = uniform(seps, (e) => cs(e).color);
  return out;
`;

/** The transactions card: its head, its control rows, its column heads and its rows. */
const PROBE_TXNCARD = `
  const out = {};
  out["card.pad"] = cs(root).padding;
  out["card.radius"] = cs(root).borderTopLeftRadius;
  out["card.bg"] = cs(root).backgroundColor;
  out["card.border"] = cs(root).borderTopWidth + " " + cs(root).borderTopColor;
  out["card.gap"] = cs(root).rowGap;

  // HEAD — the icon tile, the serif title, the count badge, and the tool buttons.
  const title = all(root, "*").find((e) => !e.children.length && isSerif(cs(e).fontFamily) && parseFloat(cs(e).fontSize) >= 15);
  if (title) put(out, "head.title", type(title));
  const head = title ? (() => { let n = title.parentElement; while (n && !all(n, "svg").length) n = n.parentElement; return n; })() : null;
  const tile = head ? all(head, "*").find((e) => { const r = rect(e); return Math.abs(r.width - r.height) < 2 && r.width >= 24 && r.width <= 32 && e.querySelector("svg"); }) : null;
  if (tile) { out["head.tile.size"] = r1(rect(tile).width) + "x" + r1(rect(tile).height); out["head.tile.radius"] = cs(tile).borderTopLeftRadius; out["head.tile.bg"] = cs(tile).backgroundColor; }
  const badge = all(root, "*").find((e) => !e.children.length && /^[0-9]+$/.test((e.textContent || "").trim()) && parseFloat(cs(e).borderTopLeftRadius) >= 8 && rect(e).top < rect(root).top + 60);
  if (badge) { out["head.badge.pad"] = cs(badge).padding; out["head.badge.size"] = cs(badge).fontSize; out["head.badge.bg"] = cs(badge).backgroundColor; out["head.badge.border"] = cs(badge).borderTopWidth + " " + cs(badge).borderTopColor; }

  // The tool buttons are the square icon-only controls IN THE HEAD ROW — scoped there, because
  // an unscoped search over the whole card found 101 of them in our table's cells and reported
  // a confident set of numbers about the wrong elements.
  const headRow = title ? (() => { let n = title; while (n && rect(n).width < rect(root).width * 0.8) n = n.parentElement; return n; })() : null;
  const tools = (headRow ? all(headRow, "button, span, a") : []).filter((e) => {
    const r = rect(e);
    return Math.abs(r.width - r.height) < 2 && r.width >= 24 && r.width <= 34 && e.querySelector("svg") && !(e.textContent || "").trim() && e !== tile;
  });
  out["tool.count"] = String(tools.length);
  out["tool.size"] = uniform(tools, (e) => r1(rect(e).width) + "x" + r1(rect(e).height));
  out["tool.radius"] = uniform(tools, (e) => cs(e).borderTopLeftRadius);
  out["tool.bg"] = uniform(tools, (e) => cs(e).backgroundColor);
  out["tool.border"] = uniform(tools, (e) => cs(e).borderTopWidth + " " + cs(e).borderTopColor);
  out["tool.icon"] = uniform(tools.map((t) => t.querySelector("svg")).filter(Boolean), (e) => r1(rect(e).width));
  out["tool.icon.strokePx"] = uniform(tools.map((t) => t.querySelector("svg")).filter(Boolean), strokePx);

  // The search field: the widest rounded control on the card — hers is a styled span, ours a
  // real input inside a wrapper, so it is found by shape rather than by tag.
  const search = all(root, "*")
    .filter((e) => parseFloat(cs(e).borderTopLeftRadius) >= 8 && rect(e).width > 300 && rect(e).height > 20 && rect(e).height < 60)
    .sort((a, b) => rect(b).width - rect(a).width)[0];
  if (search) { out["search.h"] = r1(rect(search).height); out["search.pad"] = cs(search).padding; out["search.bg"] = cs(search).backgroundColor; out["search.border"] = cs(search).borderTopWidth + " " + cs(search).borderTopColor; out["search.size"] = cs(search).fontSize; }

  // Column heads: the small labels ABOVE the first row. The bound matters — without it the
  // filter also matched the badges inside the rows ("Automatische incasso", "Vaste Lasten"),
  // which are the same size and shape, and the report then carried a colour difference that
  // described a badge while claiming to describe a column head.
  const firstAvatarTop = (() => {
    const a = all(root, "*").find((e) => {
      const r = rect(e);
      return parseFloat(cs(e).borderTopLeftRadius) >= 100 && r.width >= 22 && r.width <= 32 && Math.abs(r.width - r.height) < 2;
    });
    return a ? rect(a).top : Infinity;
  })();
  const heads = all(root, "*").filter(
    (e) =>
      !e.children.length &&
      parseFloat(cs(e).fontSize) <= 11 &&
      (e.textContent || "").trim().length > 3 &&
      // A generous height bound: her heads are bare spans (14px) and ours are table cells that
      // carry their own bottom padding (22px). The "above the first row" test is what makes the
      // set precise; the height is only there to exclude prose.
      rect(e).height < 30 &&
      rect(e).width > 40 &&
      rect(e).bottom <= firstAvatarTop,
  );
  out["colhead.count"] = String(heads.length);
  out["colhead.size"] = uniform(heads, (e) => cs(e).fontSize);
  out["colhead.color"] = uniform(heads, (e) => cs(e).color);
  out["colhead.transform"] = uniform(heads, (e) => cs(e).textTransform);

  // ROWS — found by their avatar: a round 26px monogram, one per row.
  const avatars = all(root, "*").filter((e) => {
    const r = rect(e);
    return parseFloat(cs(e).borderTopLeftRadius) >= 100 && r.width >= 22 && r.width <= 32 && Math.abs(r.width - r.height) < 2 && /^[A-Z]{1,2}$/.test((e.textContent || "").trim());
  });
  out["row.count"] = String(avatars.length);
  out["row.avatar.size"] = uniform(avatars, (e) => r1(rect(e).width) + "x" + r1(rect(e).height));
  out["row.avatar.type"] = uniform(avatars, (e) => cs(e).fontSize + "/" + cs(e).fontWeight);
  out["row.avatar.color"] = uniform(avatars, (e) => cs(e).color);
  // The bubble takes the CATEGORY's colour, so the fills differ per row on purpose: what is
  // checked is that they are filled at all and that they are drawn from the ladder.
  out["row.avatar.filled"] = String(avatars.every((e) => cs(e).backgroundColor !== "rgba(0, 0, 0, 0)"));

  const rows = avatars.map((a) => { let n = a; while (n && rect(n).width < rect(root).width * 0.9) n = n.parentElement; return n; }).filter(Boolean);
  out["row.pad"] = uniform(rows, (e) => cs(e).padding);
  out["row.gap"] = uniform(rows, (e) => cs(e).columnGap);

  // The amount cell: the last figure on each row.
  // No regex escapes here on purpose: these probes are template literals, which eat a lone
  // backslash — the same trap that once made a check agree with itself. Plain includes().
  const isAmount = (e) => {
    const t = (e.textContent || "").trim();
    return !e.children.length && /[0-9]/.test(t) && (t.includes("\u20AC") || t.includes("\u2212") || t.includes("+"));
  };
  const amounts = rows.map((r) => [...r.querySelectorAll("*")].filter(isAmount).pop()).filter(Boolean);
  out["row.amount.count"] = String(amounts.length);
  out["row.amount.size"] = uniform(amounts, (e) => cs(e).fontSize);
  out["row.amount.serif"] = uniform(amounts, (e) => (isSerif(cs(e).fontFamily) ? "yes" : "no"));
  return out;
`;

/**
 * A dashboard CARD, in the three zones the handoff gives it: head, answer, detail.
 *
 * This exists because ten cards were built to her numbers and then LOOKED AT, which is the
 * weaker thing — "the structure is right" and "it matches" are different claims, and the
 * difference is exactly where a block gets called finished before it is.
 *
 * Two of the rows here are invariants rather than comparisons, and they are the point:
 * `answer.count` (a card states ONE figure at the answer size — a second is the card
 * contradicting itself) and `answer.gapAbove` (the answer sits under the head, not floated
 * somewhere in the detail).
 */
const PROBE_CARD = `
  const out = {};
  // The selector may hand us the widget WRAPPER; the card is the first thing inside it that
  // paints like one.
  if (!(parseFloat(cs(root).borderTopLeftRadius) >= 10 && cs(root).backgroundColor !== "rgba(0, 0, 0, 0)")) {
    const inner = all(root, "*").find((e) => parseFloat(cs(e).borderTopLeftRadius) >= 10 && cs(e).backgroundColor !== "rgba(0, 0, 0, 0)" && rect(e).width > rect(root).width * 0.8);
    if (inner) root = inner;
  }
  out["card.pad"] = cs(root).padding;
  out["card.radius"] = cs(root).borderTopLeftRadius;
  out["card.bg"] = cs(root).backgroundColor;
  out["card.border"] = cs(root).borderTopWidth + " " + cs(root).borderTopColor;
  // The card's own shadow. Never measured until her state spec arrived, and the omission was
  // load-bearing: ours carried a HEAVIER rest shadow than hers, so the layer she adds on hover
  // made a card lighter when you pointed at it — the opposite of the rule.
  out["card.shadow"] = cs(root).boxShadow;

  // HEAD — icon tile, serif title, optional subtitle, optional single action.
  const title = all(root, "*").find((e) => !e.children.length && Math.round(parseFloat(cs(e).fontSize)) === 17 && isSerif(cs(e).fontFamily));
  if (title) put(out, "head.title", type(title));
  const headBox = title ? (() => { let n = title; while (n && rect(n).width < rect(root).width * 0.6) n = n.parentElement; return n; })() : null;
  const tile = headBox ? all(headBox, "*").find((e) => { const r = rect(e); return Math.abs(r.width - r.height) < 2 && r.width >= 24 && r.width <= 32 && e.querySelector("svg"); }) : null;
  if (tile) {
    out["head.tile.size"] = r1(rect(tile).width) + "x" + r1(rect(tile).height);
    out["head.tile.radius"] = cs(tile).borderTopLeftRadius;
    out["head.tile.bg"] = cs(tile).backgroundColor;
    const glyph = tile.querySelector("svg");
    if (glyph) { out["head.tile.icon"] = r1(rect(glyph).width); out["head.tile.strokePx"] = strokePx(glyph); }
  }
  // A subtitle is the line directly under the title, in the same column, at the head's small
  // size. Searched from the HEAD BOX rather than from the title's parent: her markup makes the
  // two siblings, ours wraps the title with its badge in a row of their own, so the subtitle is
  // the title's *grandchild*-sibling and a parent-scoped search reported "no subtitle" for three
  // cards that plainly have one.
  const sub = headBox
    ? all(headBox, "*").find(
        (e) =>
          !e.children.length &&
          e !== title &&
          (e.textContent || "").trim() &&
          parseFloat(cs(e).fontSize) <= 12 &&
          rect(e).top >= rect(title).bottom - 2 &&
          Math.abs(rect(e).left - rect(title).left) < 4,
      )
    : null;
  out["head.subtitle.present"] = String(!!sub);
  if (sub) put(out, "head.subtitle", type(sub));

  // THE HEAD'S ONE AFFORDANCE, on the right. Hers is a text ellipsis and ours an icon button, so
  // the box is not comparable — but the INK is, and that is where the difference hid: a glyph set
  // at 40% of the muted ink reads as absent next to hers at full strength.
  // To the RIGHT of the title, not merely "the last thing that is not the title": a head whose
  // left group is not wrapped puts the icon TILE last in that filter, and the probe then reports
  // a card as carrying an affordance it does not have, in the tile's ink.
  let action = headBox
    ? [...headBox.children]
        .filter((e) => visible(e) && !e.contains(title) && rect(e).left >= rect(title).right)
        .pop()
    : null;
  out["head.action.present"] = String(!!action);
  if (action) {
    // Step through wrappers that add a level without adding anything. CardHeader puts its
    // action slot in a flex box of its own, so a control that is composite in her markup looks
    // single on ours and the two sides get measured by different rules.
    while (
      action.children.length === 1 &&
      !(action.textContent || "").trim().length === false &&
      action.firstElementChild &&
      rect(action.firstElementChild).width >= rect(action).width - 1
    ) {
      action = action.firstElementChild;
    }
    const glyph =
      all(action, "*").find((e) => !e.children.length && (e.textContent || "").trim()) ||
      (action.tagName.toLowerCase() === "svg" ? action : action.querySelector("svg")) ||
      action;
    // stroke BEFORE color, the same rule the row icons use. She sets the ink as an SVG
    // attribute, so reading the color property returns whatever the card happens to inherit —
    // which reported her muted flag as full-strength ink and blamed the app for the difference.
    // A COMPOSITE control (a stepper, a segmented set) has no single glyph that means the same
    // thing on both sides — hers puts its label in a bare text node and ours in a span, so one
    // probe grabs a chevron and the other the year. For those, the control's own ink and
    // footprint are what compare; the glyph rows are for a control that IS its glyph.
    const composite = action.children.length > 1;
    const inkOf = (e) => (cs(e).stroke === "none" ? cs(e).color : cs(e).stroke);
    out["head.action.ink"] = inkOf(composite ? action : glyph);
    if (!composite) {
      out["head.action.box"] = r1(rect(glyph).width) + "x" + r1(rect(glyph).height);
    }
    // The control's own footprint. The box row above measures the GLYPH, which is right for a
    // text affordance and the wrong thing for a composite one: on a year stepper it picks a
    // chevron on her side and the whole control on ours, and reports a difference that is only
    // the two probes disagreeing about what to look at.
    out["head.action.ctl"] = r1(rect(action).width) + "x" + r1(rect(action).height);
  }

  // THE ANSWER — the card's one figure, at the answer size.
  const answers = all(root, "*").filter((e) => !e.children.length && (e.textContent || "").trim() && parseFloat(cs(e).fontSize) >= 24);
  out["answer.count"] = String(answers.length);
  const answer = answers[0];
  if (answer) {
    put(out, "answer", type(answer));
    // Where it sits: under the head, not adrift in the detail.
    out["answer.gapAbove"] = String(Math.round(rect(answer).top - (headBox ? rect(headBox).bottom : rect(root).top)));
    // THE READING LINE — the line under the answer, in the same column. Taken as the WHOLE line
    // rather than as its first leaf: hers marks one segment in the expense ink, so a leaf-first
    // search compared her coloured fragment against our plain line and reported the line's colour
    // as wrong when what actually differed was whether a segment is marked at all.
    const reading = all(root, "*").find(
      (e) =>
        (e.textContent || "").trim() &&
        rect(e).top >= rect(answer).bottom - 2 &&
        rect(e).top < rect(answer).bottom + 26 &&
        parseFloat(cs(e).fontSize) <= 13 &&
        Math.abs(rect(e).left - rect(answer).left) < 4,
    );
    out["reading.present"] = String(!!reading);
    if (reading) {
      put(out, "reading", type(reading));
      // Does the line MARK part of itself — the amount you are over, say — in another ink?
      const marked = all(reading, "*").find((e) => cs(e).color !== cs(reading).color);
      out["reading.emphasis"] = marked ? cs(marked).color : "none";
      // And what sits UNDER it. The answer block's gap ABOVE has been measured since the probe
      // was written; the gap BELOW never was, so a card could stack her 17px over the answer,
      // nothing under the reading line, and pass — which four cards did. It was found by the
      // owner looking at a screenshot, which is precisely the job this file exists to take over.
      const below = all(root, "*")
        .filter((e) => visible(e) && rect(e).top >= rect(reading).bottom - 0.5)
        .sort((a, b) => rect(a).top - rect(b).top)[0];
      if (below) out["reading.gapBelow"] = String(Math.round(rect(below).top - rect(reading).bottom));
    }
  }

  // THE CHART, for a card whose detail zone is a trend rather than a list. Found as the widest
  // tall SVG in the card. Her charts are hand-drawn paths and ours come out of recharts, so the
  // markup has nothing in common — but height, line weight, ink and fill all do, and none of it
  // was measured before: a card could carry a chart twice as heavy as hers and still pass.
  const charts = all(root, "svg").filter((e) => {
    const r = rect(e);
    return r.height >= 40 && r.width >= rect(root).width * 0.6;
  });
  const chart = charts[0];
  out["chart.present"] = String(!!chart);
  if (chart) {
    const cr = rect(chart);
    out["chart.h"] = String(Math.round(cr.height));
    // How the chart meets the card: 0 = flush with the padding box, negative = it bleeds out.
    const pad = parseFloat(cs(root).paddingLeft) || 0;
    out["chart.inset"] = String(Math.round(cr.left - (rect(root).left + pad)));
    // A path's stroke-width is in viewBox units; the chart's own scale converts it to pixels.
    // The VERTICAL scale, deliberately: her chart stretches a 320-unit box across the card with
    // preserveAspectRatio="none", so the horizontal scale would report a trend line as a third
    // thicker than it paints. What you see on a mostly-horizontal line is its vertical extent.
    const vb = (chart.getAttribute("viewBox") || "").trim().split(" ").filter(Boolean);
    const scale = vb.length === 4 && parseFloat(vb[3]) ? cr.height / parseFloat(vb[3]) : 1;
    const paths = all(chart, "path");
    const stroked = paths.find(
      (p) => cs(p).stroke !== "none" && (parseFloat(cs(p).strokeWidth) || 0) > 0,
    );
    if (stroked) {
      out["chart.line.strokePx"] = String(r1(parseFloat(cs(stroked).strokeWidth) * scale));
      out["chart.line.ink"] = cs(stroked).stroke;
    }
    const filled = paths.find(
      (p) => cs(p).fill !== "none" && cs(p).fill !== "rgba(0, 0, 0, 0)" && p !== stroked,
    );
    if (filled) {
      // A gradient reports as a url(); a flat wash reports as a colour. That difference IS the
      // finding, so print the value rather than trying to resolve one into the other.
      out["chart.fill"] = cs(filled).fill;
      out["chart.fill.opacity"] = cs(filled).fillOpacity;
    }
  }

  // THE SHARE BAR: one wide track split into segments, above a composition list. It matches
  // the same shape test as a progress bar, so it is picked out by having SEGMENTS.
  const shareBars = all(root, "*").filter((e) => {
    const r = rect(e);
    return (
      r.height >= 4 &&
      r.height <= 10 &&
      r.width > rect(root).width * 0.7 &&
      e.children.length >= 3 &&
      [...e.children].every((c) => rect(c).height >= r.height - 1)
    );
  });
  const shareBar = shareBars[0];
  out["sharebar.present"] = String(!!shareBar);
  if (shareBar) {
    out["sharebar.h"] = String(r1(rect(shareBar).height));
    out["sharebar.radius"] = cs(shareBar).borderTopLeftRadius;
    out["sharebar.gap"] = cs(shareBar).columnGap;
    const segs = [...shareBar.children];
    out["sharebar.segments"] = String(segs.length);
    // One hue with a tint ladder, or several hues? The set of background COLOURS answers it.
    out["sharebar.inks"] = String(new Set(segs.map((e) => cs(e).backgroundColor)).size);
    out["sharebar.ink"] = cs(segs[0]).backgroundColor;
  }

  // THE OTHER LIST IDIOM: rows led by a DOT rather than carrying a bar. Her composition cards
  // (Inkomstenbronnen, Spaardoelen) use it, and until this section existed they measured clean
  // because nothing looked at them — the bar-row finder needs a bar, so a card whose rows have
  // none reported no rows at all rather than reporting that it could not see them.
  const dots = all(root, "*").filter((e) => {
    const r = rect(e);
    return (
      r.width >= 5 &&
      r.width <= 11 &&
      Math.abs(r.width - r.height) < 1.5 &&
      parseFloat(cs(e).borderTopLeftRadius) >= r.width / 2 - 0.5 &&
      cs(e).backgroundColor !== "rgba(0, 0, 0, 0)" &&
      !e.children.length
    );
  });
  // The row is the dot's nearest ancestor that also holds the row's figure — climb until the
  // element is wider than the dot by a real margin.
  const dotRows = dots
    .map((d) => {
      let n = d.parentElement;
      while (n && n !== root && rect(n).width < rect(root).width * 0.5) n = n.parentElement;
      return n;
    })
    .filter((n, i, a) => n && n !== root && a.indexOf(n) === i);
  if (dotRows.length >= 2) {
    out["dotrow.count"] = String(dotRows.length);
    out["dotrow.h"] = uniform(dotRows, (e) => r1(rect(e).height));
    out["dotrow.pad"] = uniform(dotRows, (e) => cs(e).paddingTop + " " + cs(e).paddingBottom);
    out["dotrow.gap"] = uniform(dotRows, (e) => cs(e).columnGap);
    // A 0px border has no observable colour, so reporting one is noise that reads as a defect.
    // This probe already knew that and the three above it did not — the fix was written here,
    // inline, and never became a helper the others could use. It is one now: edge().
    out["dotrow.rule"] = uniform(dotRows.slice(0, -1), edge);
    out["dotrow.dot.size"] = uniform(dots, (e) => r1(rect(e).width));
    out["dotrow.dot.ink"] = uniform(dots, (e) => cs(e).backgroundColor);
    // The name: the first cell with letters in it.
    // The INNERMOST element carrying the name, not the first child that happens to contain it:
    // her label puts the dot and the type on one element, ours nests the type inside a wrapper,
    // so a first-child test compared her 12px label against our wrapper's inherited 16px and
    // called it a four-pixel defect.
    const names = dotRows
      .map((r) =>
        [...r.querySelectorAll("*")].find(
          (e) =>
            /[A-Za-z]{2}/.test(e.textContent || "") &&
            ![...e.children].some((c) => /[A-Za-z]{2}/.test(c.textContent || "")),
        ),
      )
      .filter(Boolean);
    out["dotrow.name.size"] = uniform(names, (e) => cs(e).fontSize);
    out["dotrow.name.weight"] = uniform(names, (e) => cs(e).fontWeight);
    out["dotrow.name.color"] = uniform(names, (e) => cs(e).color);
    // The figure: the last cell, which her rows set in the serif at a fixed minimum width.
    const figs = dotRows.map((r) => [...r.children].pop()).filter(Boolean);
    out["dotrow.figure.size"] = uniform(figs, (e) => cs(e).fontSize);
    out["dotrow.figure.serif"] = uniform(figs, (e) => (isSerif(cs(e).fontFamily) ? "yes" : "no"));
    out["dotrow.figure.minw"] = uniform(figs, (e) => cs(e).minWidth);
  }

  // THE LIST ROWS, for a card that has them. Found by their PROGRESS BAR — a 5px rounded track
  // repeated down the card — which is the one part of a budget/goal row that is unmistakably a
  // row and not prose. The row is the bar's parent.
  const barish = all(root, "*").filter((e) => {
    const r = rect(e);
    return r.height >= 3 && r.height <= 8 && r.width > 80 && parseFloat(cs(e).borderTopLeftRadius) >= 100;
  });
  // A bar's FILL matches the same test as its track, and so does a wrapper around either. Keep
  // only the outermost of each nest, or the count comes out as "9 rows" on a card with 6.
  const nested = barish.filter((e) => !barish.some((o) => o !== e && o.contains(e)));
  // Nesting is not enough. Her fill sits INSIDE its track, ours is painted as its SIBLING, so a
  // DOM test drops hers and keeps ours — and the track colour then reports as four colours,
  // one per fill. Take the widest candidate in each horizontal band: that is the track.
  // Ties go to the earlier element, which is the track: a row that is fully spent paints its
  // fill the full width of its track, and a strict "widest wins" keeps both.
  const bars = [];
  for (const e of nested) {
    const i = bars.findIndex((b) => Math.abs(rect(b).top - rect(e).top) < 3);
    if (i === -1) bars.push(e);
    else if (rect(e).width > rect(bars[i]).width) bars[i] = e;
  }
  // The rows are the list container's own children — climbing one parent from the bar lands at a
  // different depth in each implementation (hers wraps the bar directly, ours puts it in a
  // positioning box), so find the container the bars share and take ITS children.
  const container = bars.length
    ? (() => {
        let n = bars[0];
        while (n && !bars.every((b) => n.contains(b))) n = n.parentElement;
        return n;
      })()
    : null;
  const rows = container
    ? [...container.children].filter((c) => visible(c) && bars.some((b) => c.contains(b)))
    : [];
  if (rows.length >= 2) {
    out["row.count"] = String(rows.length);
    out["row.gapInside"] = uniform(rows, (e) => cs(e).rowGap);
    out["row.h"] = uniform(rows, (e) => r1(rect(e).height));
    out["row.gapBetween"] = String(Math.round(rect(rows[1]).top - rect(rows[0]).bottom));
    out["row.bar.h"] = uniform(bars, (e) => r1(rect(e).height));
    out["row.bar.track"] = uniform(bars, (e) => cs(e).backgroundColor);
    const labels = rows
      // Not a childless test: her row label wraps its own icon, so the element carrying the
      // name has an <svg> child and a childless test skips straight past it. Same rule the
      // dashboard probe already uses for micro-labels.
      .map((r) => [...r.querySelectorAll("*")].find((e) => [...e.children].every((c) => c.tagName.toLowerCase() === "svg") && (e.textContent || "").trim().length > 2 && !/[0-9]/.test(e.textContent || "")))
      .filter(Boolean);
    out["row.label.size"] = uniform(labels, (e) => cs(e).fontSize);
    out["row.label.weight"] = uniform(labels, (e) => cs(e).fontWeight);
    out["row.label.color"] = uniform(labels, (e) => cs(e).color);
    const icons = rows.map((r) => r.querySelector("svg")).filter(Boolean);
    out["row.icon.size"] = uniform(icons, (e) => r1(rect(e).width));
    out["row.icon.strokePx"] = uniform(icons, strokePx);
    out["row.icon.color"] = uniform(icons, (e) => (cs(e).stroke === "none" ? cs(e).color : cs(e).stroke));
    // The figure on the right: the largest serif number in the row.
    const figures = rows
      .map((r) => [...r.querySelectorAll("*")].filter((e) => !e.children.length && /[0-9]/.test(e.textContent || "") && isSerif(cs(e).fontFamily)).pop())
      .filter(Boolean);
    out["row.figure.size"] = uniform(figures, (e) => cs(e).fontSize);
    out["row.figure.serif"] = uniform(figures, (e) => (isSerif(cs(e).fontFamily) ? "yes" : "no"));
  }
  return out;
`;

const PROBES = {
  menu: PROBE_MENU,
  modal: PROBE_MODAL,
  panel: PROBE_PANEL,
  popover: PROBE_POPOVER,
  chips: PROBE_CHIPS,
  txncard: PROBE_TXNCARD,
  card: PROBE_CARD,
};

// ── Opening the component on each side ───────────────────────────────────────────────────────

/**
 * Open a surface in the app by walking the configured click path, then take the surface that
 * APPEARED. Identifying it by "what is new" rather than by a selector of its own keeps the
 * measurement honest: a path that opened the wrong thing, or nothing, fails here rather than
 * producing a confident table about some other dialog.
 */
async function openSurface(page, { openPath, surfaceRole = "dialog", surfaceSelector }, label) {
  // A surface that is ALREADY on the page — the accounts bar, a card in the layout — has
  // nothing to open and nothing to appear, so "take what is new" cannot identify it. Those
  // cases name a selector instead, and it must resolve to exactly one element: a selector that
  // matched two is how a measurement quietly describes the wrong card.
  if (surfaceSelector) {
    const n = await page.locator(surfaceSelector).count();
    if (n !== 1) {
      throw new Error(
        `surfaceSelector "${surfaceSelector}" matched ${n} elements (case ${label}) — it has to ` +
          `resolve to exactly one, and "the first" is not an answer.`,
      );
    }
    return surfaceSelector;
  }
  const sel = `[role="${surfaceRole}"]`;
  const before = await page.evaluate((s) => document.querySelectorAll(s).length, sel);
  for (const step of openPath) {
    const target = page.locator(step);
    const n = await target.count();
    if (n === 0) throw new Error(`open path step "${step}" matched nothing (case ${label})`);
    if (n > 1)
      throw new Error(
        `open path step "${step}" matched ${n} elements (case ${label}) — narrow it, do not take .first()`,
      );
    await target.click();
    await page.waitForTimeout(500);
  }
  await page
    .waitForFunction(([s, n]) => document.querySelectorAll(s).length > n, [sel, before], {
      timeout: 8000,
    })
    .catch(() => {
      throw new Error(
        `No new [role="${surfaceRole}"] appeared after the open path for "${label}". The click ` +
          `landed somewhere, so this is not a crash — it is the silent kind of miss.`,
      );
    });
  await page.waitForTimeout(700);
  return sel;
}

// ── Diffing ──────────────────────────────────────────────────────────────────────────────────

/** Colours are compared as rgb triples; her hex and our tokens must resolve to the same paint. */
function normalise(v) {
  return (
    String(v)
      .replace(/[\u00a0\u202f\u2009]/g, " ")
      .replace(/rgba\(([^)]+), 1\)/g, "rgb($1)")
      // A fully transparent shadow segment paints nothing. Tailwind's shadow utilities always
      // emit two of them (the ring and inset slots) ahead of the real value, so without this
      // every shadow is a permanent difference that says nothing about how the page looks.
      .replace(/rgba\(0, 0, 0, 0\) 0px 0px 0px 0px,? ?/g, "")
      // `9999px` and `999px` are both "as round as this box gets" — no renderer can tell them
      // apart. Her token says 999; the app's utility says 9999.
      .replace(/\b9{3,}px\b/g, "999px")
      .replace(/\s+/g, " ")
      .trim()
  );
}

/**
 * Is this value WHOLLY a colour? Only those may be suppressed as theme-blind.
 *
 * The first version asked whether a value CONTAINED a colour, and several of the probe's values
 * are a length and a colour in one string — `row.border` is "1px rgb(42, 51, 62)". Her study
 * hard-codes the colour, so the pair was flagged theme-blind and dropped, taking the LENGTH with
 * it: a row that declares a 1px rule against one that declares none stopped being reported at
 * all. Hiding a real difference is worse than printing a study artefact, which is at least
 * visible and explainable, so a mixed value is never suppressed.
 */
const isColour = (v) => /^\s*(?:rgba?\([^)]*\)|#[0-9a-f]{3,8})\s*$/i.test(String(v));

/**
 * A REFERENCE VALUE THAT DOES NOT MOVE BETWEEN HER TWO TOKEN BLOCKS IS NOT A DARK REFERENCE.
 *
 * Her loose files carry hard-coded hex beside their handful of `var(--…)`, which is exactly what
 * her own SPEC says they are — "Kleur komt altijd uit de tokens. Een hex in een los bestand is een
 * studieartefact." Injecting her dark block therefore themes some of a file and none of the rest,
 * and the dark run then compares our dark surface against her light drawing: accountmenu's ground
 * came back #FFFEFB against our #1F2731, and so did the categorise modal, the dialogs and every
 * ground in between. Fourteen such findings on one card was the case that put the `themes` opt-out
 * in this file — and no case ever declared it, because declaring it is a judgement about a file
 * you have not measured.
 *
 * So it is measured instead. The reference is rendered twice in a dark run, once with each of her
 * blocks on `:root`; any colour that comes back IDENTICAL is a literal, and a literal cannot say
 * what she wanted in dark. Those keys are dropped from the comparison and counted, never silently.
 */
export function themeBlindKeys(refDark, refLight) {
  if (!refLight) return new Set();
  const blind = new Set();
  for (const key of Object.keys(refDark)) {
    if (!(key in refLight) || !isColour(refDark[key])) continue;
    if (normalise(refDark[key]) === normalise(refLight[key])) blind.add(key);
  }
  return blind;
}

export function diffMaps(ref, app, blind) {
  const findings = [];
  for (const key of Object.keys(ref)) {
    if (blind?.has(key)) continue;
    if (!(key in app)) {
      findings.push({ key, ref: ref[key], app: "NOT MEASURED" });
      continue;
    }
    if (normalise(ref[key]) !== normalise(app[key]))
      findings.push({ key, ref: ref[key], app: app[key] });
  }
  for (const key of Object.keys(app)) {
    if (!(key in ref)) findings.push({ key, ref: "—", app: app[key] });
  }
  return findings;
}

/**
 * What a component run does NOT look at. Printed every run, next to the result: a number without
 * this block reads as coverage it does not have.
 */
/**
 * WHAT EACH PROBE READS — printed on every run, beside what it does not.
 *
 * The panel probe scored zero on four of five panels whose rendered pictures visibly differed,
 * and the reason was not a bug: it read the ANATOMY and nothing inside a section. A zero about
 * the anatomy must not read as a zero about the panel, so the run says which of the two it is.
 */
export const PROBE_READS = {
  panel: {
    wel: [
      "the box: width, ground, radius, left border",
      "the head: padding, ground, border, gap, eyebrow, title, answer, close button, action count",
      "the body: padding, gap, overflow, and whether the root really fills its container",
      "the FIRST section's box, and the summary block's box and answer",
      "the footer: padding, ground, border, button count, button ORDER by kind, primary button",
      "inside a section: whether the row tiles AGREE with each other on size, radius and ground",
      "  (one tinted per category reads differently from one neutral tile everywhere),",
      "  how many columns the grid holding a section's field labels DECLARES, and how many",
      "  labels WRAP to a second line",
    ],
    niet: [
      "any text — a longer label is only visible here as the line it wraps onto",
      "a section beyond the first one's box: the second and third sections' padding and ground",
      "what a field CONTAINS — a value, a placeholder, a chosen option",
      "the order of the sections, and which section a given field belongs to",
      "anything below the fold of a scrolled body",
      "any COUNT that scales with the dataset — how many tiles or fields a panel has is how many",
      "  rows it was given, and reporting that as a difference is the mistake this widening was",
      "  meant to fix, one level down",
    ],
  },
  /* The modal probe had NO scope statement, so a 2 out of 47 on the confirmation dialog printed
     with nothing beside it saying what those 47 covered. That is the shape this whole block was
     written against — a gate that does not print its own edges gets read as covering everything. */
  modal: {
    wel: [
      "the box: width, height, padding, radius, ground, shadow",
      "the head: padding, ground, bottom rule, and the TYPE of its biggest text and the one under it",
      "the head's buttons: how many, their size, radius, icon box and painted stroke",
      "the last child as the body: padding, display, declared columns, gap",
      "  (on a dialog with a footer that IS the footer, which is why its padding is compared)",
      "micro-labels and rows, where the surface has them: size, tracking, weight, colour, height",
    ],
    niet: [
      "the MIDDLE children — a dialog's head and foot are read, a band between them is not",
      "which words are bold inside a sentence, and where a sentence breaks",
      "the footer's button ORDER and which of them is primary (the panel probe reads that; this",
      "  one does not, so 'space, secondary, primary right' is checked by eye here)",
      "height as a thing of its own: box.h follows the type rungs and the real text above it",
    ],
  },
};

export const NOT_MEASURED = [
  "icon GLYPHS — the probe reads an icon's box, stroke width and viewBox, never which shape was drawn",
  "hover, focus and active states — the probe reads the resting surface",
  "animation and transition timing (the switch is deliberately transition-free; that is not checked here)",
  "keyboard order and the focus trap",
  "text CONTENT — the app shows real data where the reference shows her fixtures, so wording is a reading question, not a measurement",
  "anything the delivered file does not contain: a case the reference has no markup for cannot be diffed, only visited",
];

// ── Entry point ──────────────────────────────────────────────────────────────────────────────

/** The deliberate typeface substitution, applied wherever the token block comes from. */
function applyFontMap(cfg, css) {
  let out = css;
  for (const [from, to] of Object.entries(cfg.refFontMap ?? {})) out = out.split(from).join(to);
  return out;
}

function loadVars(cfg, path, label) {
  const file = isAbsolute(path) ? path : join(HERE, path);
  // `variable block not found: /opt/…` named a path and nothing else — the reader could not tell
  // a delivery that moved from a typo in local.config.json. One sentence, from the same place
  // loadConfig uses, so both entry points say the same thing about the same absence (#585).
  if (!existsSync(file)) {
    throw new Error(
      referenceFailure([
        {
          key: label === "dark" ? "refComponentVarsDark" : "refComponentVars",
          what: `her ${label}-theme component tokens`,
          path: file,
        },
      ]),
    );
  }
  let css = readFileSync(file, "utf8");
  for (const [from, to] of Object.entries(cfg.refFontMap ?? {})) {
    if (!css.includes(from)) {
      throw new Error(
        `refFontMap maps "${from}" but ${basename(file)} never names it, so the two sides are ` +
          `NOT being rendered in the same face.`,
      );
    }
    css = css.split(from).join(to);
  }
  return css;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const cfg = loadConfig();
  const args = process.argv.slice(2);
  const dark = args.includes("--theme") && args[args.indexOf("--theme") + 1] === "dark";
  // `--ref-only` prints the reference's own numbers and stops. It is how you find out WHAT to
  // build to before there is anything to compare against, which otherwise means guessing from
  // prose — and the prose and the markup do not always agree (menu row: 38px written, 32px drawn).
  const refOnly = args.includes("--ref-only");
  // `--shots <dir>` writes both sides as PNGs. Measuring is not looking: a component can match
  // on every property the probe reads and still be visibly wrong in something the probe does not
  // read — an icon glyph, an overlap, a line that wraps. Two files per case, named per theme.
  const shotsDir = args.includes("--shots")
    ? (args[args.indexOf("--shots") + 1] ?? "harness-out")
    : null;
  /* A flag's VALUE is not a case name. `--shots <dir>` and `--theme dark` both put a bare word in
     argv, and this filter took it as a case to run — so `--shots out/` on a full run died with
     "No case matches out/" and a single-case run silently kept only the case, which looks the
     same as working. Skip the token after any flag that takes one. */
  const TAKES_VALUE = new Set(["--shots", "--theme"]);
  const only = args.filter(
    (a, i) => !a.startsWith("--") && !TAKES_VALUE.has(args[i - 1]) && a !== "dark" && a !== "light",
  );

  if (!cfg.components) {
    throw new Error(
      `local.config.json has no "components" block. Add one entry per case: the delivered ` +
        `component name, any props it needs, and the click path that opens it in the app.`,
    );
  }
  const cases = Object.entries(cfg.components).filter(
    ([name]) => !only.length || only.includes(name),
  );
  if (!cases.length)
    throw new Error(
      `No case matches ${only.join(", ")}. Known: ${Object.keys(cfg.components).join(", ")}`,
    );

  /* Her own token block, lifted out of the reference HTML, in preference to a hand-written file.
     The files this used to read were v3.5 vintage and still carried `--ink: #242018` while the
     delivered board had moved to #241E16 — so the frame handed her markup an older round's ink
     and every run reported the app's correct colour as a difference. Two of the four findings on
     the first panel measured were exactly that, and neither was about the panel. */
  const inline = cfg.refTokensForTheme?.(dark ? "dark" : "light");
  const varsCss = inline
    ? applyFontMap(cfg, inline)
    : loadVars(
        cfg,
        dark ? cfg.refComponentVarsDark : cfg.refComponentVars,
        dark ? "dark" : "light",
      );
  console.log(
    `  tokens: ${inline ? `${basename(cfg.refHtml)} (her own block)` : dark ? cfg.refComponentVarsDark : cfg.refComponentVars}`,
  );
  /* The SAME markup under her LIGHT block, mounted alongside in a dark run. Nothing is ever
     compared against it: it exists so a colour that comes back the same under both blocks can be
     named as a literal her dark tokens never reached. */
  const varsCssLight = dark
    ? cfg.refTokensForTheme?.("light")
      ? applyFontMap(cfg, cfg.refTokensForTheme("light"))
      : loadVars(cfg, cfg.refComponentVars, "light")
    : null;
  const frames = new Map();
  for (const [name, spec] of cases) {
    frames.set(
      name,
      frameHtml({
        component: spec.component,
        props: spec.props,
        varsCss,
        frameVars: spec.frameVars,
        overlayScoped: dark && spec.floats !== false && spec.probe !== "panel",
        dark,
      }),
    );
    if (dark)
      frames.set(
        `${name}__licht`,
        frameHtml({
          component: spec.component,
          props: spec.props,
          varsCss: varsCssLight,
          frameVars: spec.frameVars,
          overlayScoped: false,
          dark: false,
        }),
      );
  }

  // One mount per delivered directory: "" is the main handoff, and any case naming `refDir`
  // gets its own mount keyed by the directory's basename.
  const roots = new Map([["", cfg.refDir ?? dirname(cfg.refHtml)]]);
  for (const [, spec] of cases) {
    if (spec.refDir) roots.set(basename(spec.refDir), spec.refDir);
  }
  const site = await serveReference(roots, frames);
  const browser = await chromium.launch();
  const results = [];

  for (const [name, spec] of cases) {
    const result = { name, findings: [], refKeys: 0 };
    /* TWO SURFACES THAT ARE NOT THE SAME SURFACE. A case can be pointed at the wrong thing, and
       when it is, every property it compares is noise wearing a finding's clothes — thirty of
       them on `dialogen-rekeningen`, whose reference is her standalone "Rekening toevoegen"
       dialog and whose app side is the accounts LIST panel. They share one word. Twenty of the
       thirty read `ref=—` precisely because her form has no summary and no account rows, which is
       the shape of a mismatch rather than of a defect.
       A case that names `nietVergelijkbaar` says so on every run instead of producing a number.
       This is deliberately not silence: an unrun case that prints nothing is how a gap becomes
       invisible, which is the failure this whole harness exists to stop. */
    if (spec.nietVergelijkbaar) {
      result.skipped = spec.nietVergelijkbaar;
      results.push(result);
      continue;
    }
    // A reference that exists in ONE theme cannot be run in the other. Her v3.6 canvas page
    // hardcodes its light hex values and carries no dark block, so a dark run compares our dark
    // card against her light one and reports the entire palette as a difference — fourteen
    // findings, none of them real, on a card that is right. Say so instead of measuring it.
    /* GUARDS BOTH DIRECTIONS. It used to guard only the dark run, on the assumption that a
       single-theme reference is always the light one. The cards modal is the other way round —
       her page draws the dark copy first — so a LIGHT run measured our light modal against her
       dark drawing and reported twenty-one differences, eleven of them the palette. A case names
       the themes its reference actually contains, and any other run says so instead of measuring. */
    if (spec.themes && !spec.themes.includes(dark ? "dark" : "light")) {
      result.skipped =
        `the delivered reference has no ${dark ? "dark" : "light"} copy of this component, so a ` +
        `${dark ? "dark" : "light"} run would report her other theme as our defect`;
      results.push(result);
      continue;
    }
    try {
      // ── reference side ──
      /* ONE reference render, called TWICE in a dark run — once with each of her token blocks —
         so that a colour which does not move between them can be recognised as a literal instead
         of reported as our defect. See themeBlindKeys. */
      const measureReference = async (frameId, shot) => {
        const refPage = await browser.newPage({ viewport: cfg.viewport, deviceScaleFactor: 1 });
        // Cut the reference off from the network, deliberately.
        //
        // Her document pages add a Google Fonts <link> for convenience. When that stylesheet loads
        // but a face behind it does not, the family is DEFINED and unloadable, so the browser skips
        // straight past it to the generic — and the font assert then reports a family that is
        // installed on this box as missing. Blocking the request removes the third state: either
        // the family is installed locally and is used, or it is not and the assert says so. It also
        // means a run does not silently depend on this box having outbound network.
        // Neutralise the FONT hosts only, and answer empty rather than aborting.
        //
        // Two facts about the delivered runtime, both learned the expensive way. It loads React
        // from unpkg, so a blanket block on outbound requests leaves the frame mounting NOTHING —
        // which this file then reports as the file:// trap, an accurate-looking wrong answer. And
        // her document pages add a Google Fonts <link>; when that stylesheet loads but a face
        // behind it does not, the family is DEFINED and unloadable, so the browser skips past it
        // to the generic and the font assert calls a locally-installed family missing. Answering
        // the font hosts with an empty 200 removes that third state without touching the runtime:
        // either the family is installed on this box and is used, or it is not and the assert says
        // so. NOTE the consequence — a component run needs outbound network for unpkg.
        await refPage.route(/fonts\.(googleapis|gstatic)\.com/, (route) =>
          route.fulfill({ status: 200, contentType: "text/css", body: "" }),
        );
        const mount = spec.refDir ? `/${basename(spec.refDir)}` : "";
        await refPage.goto(`${site.origin}${mount}/__frame?id=${encodeURIComponent(frameId)}`, {
          waitUntil: "networkidle",
        });
        await refPage.waitForTimeout(900);
        await assertComponentMounted(refPage, name);
        // A surface her ijkpunt draws only once it is OPENED. The board is a live prototype, so the
        // way to reach its period popover is the way a reader reaches it: click the chip. Without
        // this the only reference for those surfaces is a loose file, and several of those she has
        // since retired — measuring against one reports her lapsed drawing as our defect.
        for (const sel of spec.refOpenPath ?? []) {
          await refPage.locator(sel).first().click();
          await refPage.waitForTimeout(320);
        }
        /* A whole delivered PAGE switches theme by ATTRIBUTE, not by the frame's `:root` block —
           her board carries its own `[data-th="licht"]` rules, and a descendant selector beats
           `:root` for everything inside it. So a dark run against the ijkpunt measured her LIGHT
           board and the literal-detector correctly refused to compare four colours, for the wrong
           reason. Same line as audit.mjs, which had this from the start. */
        await refPage.evaluate(
          (t) => {
            for (const el of document.querySelectorAll("[data-th]")) el.setAttribute("data-th", t);
          },
          dark ? "donker" : "licht",
        );
        await refPage.waitForTimeout(120);
        const rootState = await refPage.evaluate(REF_ROOT, {
          contains: spec.refRootContains,
          kind: spec.refRootKind,
          up: spec.refRootUp,
          width: spec.refRootWidth,
          selector: spec.refRootSelector,
          // A document page draws the component once per theme. Which copy is the reference
          // therefore depends on the run's theme, and picking the light one for a dark run would
          // report the whole palette as a difference.
          index: (dark ? spec.refRootIndexDark : spec.refRootIndex) ?? spec.refRootIndex,
        });
        if (!rootState.found)
          throw new Error(`Could not find the component root: ${rootState.why}`);
        /* HER PROSE CORRECTING HER MARKUP — never our judgement, and never silent.
           Two documents of hers can disagree about the same surface, and when one of them names a
           property the other simply omits, the omission is a transcription slip rather than a
           decision. INTERACTIES.md says the period popover is "352px buitenmaat
           (box-sizing:border-box)"; her ijkpunt markup leaves the property out, so it renders 386
           and the app's correct 352 is reported as 34px too narrow. Every entry carries the citation
           that authorises it and every citation is printed on every run, because a correction the
           report does not show is indistinguishable from a probe that was bent to agree. */
        for (const fix of spec.refFix ?? []) {
          await refPage.evaluate(
            ({ selector, style }) => {
              const root = document.querySelector("[data-harness-root]");
              const targets = selector ? [...root.querySelectorAll(selector)] : [root];
              if (!targets.length) throw new Error(`refFix selector matched nothing: ${selector}`);
              for (const el of targets) el.style.cssText += ";" + style;
            },
            { selector: fix.selector, style: fix.style },
          );
          if (frameId === name) result.fixes = [...(result.fixes ?? []), fix.bron];
        }
        /* THE FAMILIES OF THE COMPONENT, not of the page it is drawn on: checked over the root
           just found, after her corrections, right before the probe reads it. A document page
           draws things no case measures. Her question-screen study tags each option in
           `ui-monospace, Menlo`, which this box does not have, and a whole-page check stopped
           every case on that page over a family none of them renders with. */
        await assertReferenceFonts(refPage, "[data-harness-root]");
        const rows = await refPage.evaluate(
          ([helpers, probe]) =>
            new Function("root", helpers + probe)(document.querySelector("[data-harness-root]")),
          [HELPERS, PROBES[spec.probe]],
        );
        if (shot && shotsDir) {
          mkdirSync(shotsDir, { recursive: true });
          await refPage
            .locator("[data-harness-root]")
            .screenshot({ path: join(shotsDir, `${name}-${dark ? "dark" : "light"}-ref.png`) });
        }
        await refPage.close();
        return rows;
      };
      const refRows = await measureReference(name, true);
      /* Her light block over the same markup. Only used to find the literals; never compared. */
      const refRowsLight = dark ? await measureReference(`${name}__licht`, false) : null;
      const blind = dark ? themeBlindKeys(refRows, refRowsLight) : new Set();
      if (blind.size) result.themeBlind = [...blind];
      result.refKeys = Object.keys(refRows).length;
      if (refOnly) {
        result.reference = refRows;
        results.push(result);
        continue;
      }

      // ── app side ──
      const appPage = await openApp(browser, cfg, {
        monthSteps: spec.monthSteps ?? cfg.monthSteps,
        expectValue: spec.expectValue ?? null,
        theme: dark ? "dark" : "light",
      });
      /* A SURFACE ON A PAGE OF ITS OWN. openApp always lands on the dashboard, because its period
         chip is how a run knows the session is real. A case whose surface lives on another route
         (the question screen, /questions) names it here, and the surface is then found there by
         the same rule as ever: one selector, exactly one element. */
      if (spec.appPath) {
        await appPage.goto(new URL(spec.appPath, cfg.appUrl).href, { waitUntil: "networkidle" });
        await appPage.waitForTimeout(1500);
      }
      const sel = await openSurface(appPage, spec, name);
      // Scroll the surface into view and let it settle BEFORE reading it. Cards below the fold
      // hold their chart back until an IntersectionObserver says they are visible, so a probe
      // that reads them where they load reports "this card has no chart" — an app defect that
      // is really the measurement arriving early.
      await appPage.evaluate((s) => {
        const nodes = [...document.querySelectorAll(s)].filter(
          (e) => e.getBoundingClientRect().width > 0,
        );
        nodes[nodes.length - 1]?.scrollIntoView({ block: "center" });
      }, sel);
      await appPage.waitForTimeout(2500);
      const appRows = await appPage.evaluate(
        ([helpers, probe, s]) => {
          const nodes = [...document.querySelectorAll(s)].filter(
            (e) => e.getBoundingClientRect().width > 0,
          );
          const target = nodes[nodes.length - 1];
          return new Function("root", helpers + probe)(target);
        },
        [HELPERS, PROBES[spec.probe], sel],
      );
      if (shotsDir) {
        const nodes = appPage.locator(sel);
        await nodes
          .nth((await nodes.count()) - 1)
          .screenshot({ path: join(shotsDir, `${name}-${dark ? "dark" : "light"}-app.png`) });
      }
      await appPage.context().close();

      result.findings = diffMaps(refRows, appRows, blind);
    } catch (err) {
      result.error = err.message.split("\n")[0].slice(0, 200);
    }
    results.push(result);
  }

  await browser.close();
  site.close();

  const banner = fontMapBanner(cfg);
  console.log(`\n══ COMPONENTS · ${dark ? "DARK" : "LIGHT"} ══`);
  if (banner) console.log(banner);
  for (const r of results) {
    if (r.skipped) {
      /* Two different reasons a case does not run, and calling both "NOT RUN IN THIS THEME" was
         wrong for one of them: a mismatched surface is not a theme problem. The reason is the
         label. */
      console.log(`\n  ${r.name}: NOT COMPARED — ${r.skipped}`);
      continue;
    }
    if (r.error) {
      console.log(`\n  ${r.name}: NOT MEASURED — ${r.error}`);
      continue;
    }
    if (r.reference) {
      console.log(`\n  ${r.name}: ${r.refKeys} measured properties (reference only)`);
      for (const [k, v] of Object.entries(r.reference)) console.log(`      ${k.padEnd(26)} ${v}`);
      continue;
    }
    const blind = r.themeBlind?.length ?? 0;
    console.log(
      `\n  ${r.name}: ${r.refKeys - blind} properties compared, ${r.findings.length} difference(s)` +
        (blind ? `, ${blind} not comparable in dark` : ""),
    );
    /* Both of these are the report saying what it did to the reference before comparing. A probe
       that quietly corrects its own reference and prints a clean number is worth nothing. */
    for (const bron of r.fixes ?? []) console.log(`      ref gecorrigeerd · ${bron}`);
    if (blind)
      console.log(
        `      niet vergelijkbaar in donker (${r.themeBlind.join(", ")}) — deze waarden zijn ` +
          `identiek onder haar lichte én donkere tokenblok, dus vaste hex in een los bestand. ` +
          `Haar eigen regel: "een hex in een los bestand is een studieartefact".`,
      );
    for (const f of r.findings) {
      console.log(`      ${f.key.padEnd(26)} ref=${String(f.ref).padEnd(30)} app=${f.app}`);
    }
  }
  /* Per PROBE, because "not measured" as one global list let a panel's zero be read as a zero
     about the panel. A run now says what the probe that produced the zero actually looked at. */
  for (const [probe, reads] of Object.entries(PROBE_READS)) {
    if (!results.some((r) => cfg.components[r.name]?.probe === probe)) continue;
    console.log(`\n══ WHAT THE ${probe.toUpperCase()} PROBE READS ══`);
    for (const item of reads.wel) console.log(`  + ${item}`);
    console.log(`  — and NOT:`);
    for (const item of reads.niet) console.log(`      ${item}`);
    console.log(
      `  A zero here is a zero about those properties. It is not a zero about the ${probe}.`,
    );
  }
  console.log("\n══ NOT MEASURED (every probe) ══");
  for (const item of NOT_MEASURED) console.log(`  · ${item}`);
  const failed = results.filter((r) => r.error).length;
  console.log(
    `\n${results.length - failed} of ${results.length} case(s) measured. Every difference needs a ` +
      `verdict: deliberate or missed.`,
  );
}

export { frameHtml, serveReference, PROBES, HELPERS };
