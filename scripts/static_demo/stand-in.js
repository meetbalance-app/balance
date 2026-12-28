/* THE STATIC DEMO'S STAND-IN FOR THE SERVER (https://meetbalance.app/demo/).
 *
 * The demo is the app itself with no server behind it: its pages are files, and this script, which
 * runs before any of the app's own, answers what the app asks. Every figure was given by the real
 * backend about an invented household, and recorded by `record.mjs`. Nothing leaves the browser.
 *
 *  - A read is answered from the recording. The list of transactions is filtered here, on sets the
 *    backend made: which row belongs to a filter was its decision, never this script's.
 *  - A read that was not recorded, and every write but the reader's own preferences, is refused in
 *    the words the app has for that. It never makes up an answer.
 *  - The clock stands at the day of the recording, so "today" and the figures belong together.
 */
(() => {
  "use strict";
  const HOME = "/demo";
  const API = "/api/v1";
  const RECORDED = "__RECORDED_DAY__";

  /* The clock: noon UTC of the recorded day, so it is that day from Honolulu to Auckland. */
  const Real = Date;
  const started = Real.now();
  const now = () => Real.parse(`${RECORDED}T12:00:00Z`) + (Real.now() - started);
  class Clock extends Real {
    constructor(...a) {
      if (a.length) super(...a);
      else super(now());
    }
    static now() {
      return now();
    }
  }
  window.Date = Clock;

  /* No worker: the demo shares its origin with the landing page. */
  try {
    delete Navigator.prototype.serviceWorker;
  } catch {
    /* A browser that keeps it: the app's registration then fails, which it takes in silence. */
  }

  /* Which household, and in which language. A link names the language; the switch in the app and the
     strip above it name the household. English opens the American household in dollars, the others the
     Dutch one; the family on a tight budget is the strip's alone. */
  const keep = (k, v) => {
    try {
      localStorage.setItem(k, v);
    } catch {
      /* Without storage the demo opens in its default each time. */
    }
  };
  const stored = (k) => {
    try {
      return localStorage.getItem(k);
    } catch {
      return null;
    }
  };
  const asked = new URLSearchParams(location.search);
  const lang = ["en", "nl", "de"].find((l) => l === asked.get("lang"));
  if (lang) keep("balance.locale", lang);
  const spoken = lang ?? stored("balance.locale") ?? (navigator.language || "en").slice(0, 2).toLowerCase();
  const known = (h) => (["us", "nl", "tight"].includes(h) ? h : null);
  const household = known(asked.get("household")) ?? (lang ? null : known(stored("balance.demo"))) ?? (spoken === "en" ? "us" : "nl");
  /* What the app kept of the household before this one (`purgeSignedInData`), or its figures would
     stand on the new one's page until each was read again. */
  if (stored("balance.demo") !== household) keep("balance-rq-cache", "");
  keep("balance.demo", household);
  // For the app's own Demo menu, which knows two households and would call this third one Dutch.
  if (household === "tight") document.documentElement.dataset.recordedHousehold = household;
  const touring = asked.has("tour");
  for (const name of ["lang", "household", "tour"]) asked.delete(name);
  /* GitHub Pages ends a page's address in a slash and Next does not: the phone's shell knows its
     screens by their address, and drew the computer's under "/budgets/". */
  const path = location.pathname === `${HOME}/` ? location.pathname : location.pathname.replace(/\/$/, "");
  const rest = asked.toString();
  const address = path + (rest && `?${rest}`) + location.hash;
  if (address !== location.pathname + location.search + location.hash) history.replaceState(history.state, "", address);

  /* Two one-time cards that ask about an installation of one's own: not here. */
  keep("balance.app-lock-onboarding.v1", "1");
  keep("balance.welcome-card.v1", "closed");

  /* Whose data this is, and the way back. Above the app, in the page's own flow. */
  const SAYS = {
    en: {
      strip: { us: "Demo: an American household.", nl: "Demo: a Dutch household.", tight: "Demo: a Dutch family on a tight budget." },
      kept: "All invented, and nothing is kept.",
      back: "Back to meetbalance.app",
      refused: "That is not part of the demo. In a Balance of your own it is.",
      tight: "See a family on a tight budget",
      roomy: "See a household with more to spare",
      tour: "Show me around",
      next: "Next",
      skip: "Skip",
      done: "Look around",
      steps: [
        ["What you can spend", "The bills still to come this month have already been taken off. So this is really yours to spend."],
        ["Where it went", "What went out this month. Click it, and you see every payment behind it."],
        ["It learns from you", "When Balance is not sure about a payment, it asks. Answer once, and it knows the next one."],
        ["Try another household", "See what this looks like when money is tight. Click anything you like: nothing here can break."],
      ],
      noClick: "What went out this month. Under Transactions you find every payment behind it.",
      lastTight: "See what this looks like with more to spare. Click anything you like: nothing here can break.",
    },
    nl: {
      strip: { us: "Demo: een Amerikaans huishouden.", nl: "Demo: een Nederlands huishouden.", tight: "Demo: een gezin met een krap budget." },
      kept: "Alles is verzonnen en er wordt niets bewaard.",
      back: "Terug naar meetbalance.app",
      refused: "Dat zit niet in de demo. In je eigen Balance wel.",
      tight: "Naar een gezin met een krap budget",
      roomy: "Naar een huishouden met meer ruimte",
      tour: "Leid me rond",
      next: "Volgende",
      skip: "Overslaan",
      done: "Zelf rondkijken",
      steps: [
        ["Wat je kunt uitgeven", "De rekeningen die deze maand nog komen, zijn er al af. Dit is dus echt vrij."],
        ["Waar het heen ging", "Dit ging er deze maand uit. Klik erop en je ziet elke betaling die erachter zit."],
        ["Het leert van jou", "Weet Balance iets niet zeker, dan vraagt het dat. Eén keer antwoorden, en de volgende herkent het zelf."],
        ["Kijk ook bij een ander", "Zie hoe dit eruitziet als het geld krap is. Klik gerust overal op: er kan hier niets stuk."],
      ],
      noClick: "Dit ging er deze maand uit. Onder Transacties vind je elke betaling die erachter zit.",
      lastTight: "Zie hoe dit eruitziet met meer ruimte. Klik gerust overal op: er kan hier niets stuk.",
    },
    de: {
      strip: { us: "Demo: ein amerikanischer Haushalt.", nl: "Demo: ein niederländischer Haushalt.", tight: "Demo: eine Familie mit knappem Budget." },
      kept: "Alles ist erfunden, und nichts wird gespeichert.",
      back: "Zurück zu meetbalance.app",
      refused: "Das gehört nicht zur Demo. In deinem eigenen Balance schon.",
      tight: "Zu einer Familie mit knappem Budget",
      roomy: "Zu einem Haushalt mit mehr Spielraum",
      tour: "Rundgang starten",
      next: "Weiter",
      skip: "Überspringen",
      done: "Selbst umsehen",
      steps: [
        ["Was du ausgeben kannst", "Die Rechnungen, die diesen Monat noch kommen, sind schon abgezogen. Das hier ist also wirklich frei."],
        ["Wohin es ging", "So viel ging diesen Monat raus. Klick darauf, und du siehst jede Zahlung dahinter."],
        ["Es lernt von dir", "Ist sich Balance bei einer Zahlung nicht sicher, fragt es nach. Einmal antworten, und die nächste erkennt es selbst."],
        ["Schau auch woanders rein", "Sieh dir an, wie es aussieht, wenn das Geld knapp ist. Klick ruhig alles an: Hier geht nichts kaputt."],
      ],
      noClick: "So viel ging diesen Monat raus. Unter „Umsätze“ findest du jede Zahlung dahinter.",
      lastTight: "Sieh dir an, wie es mit mehr Spielraum aussieht. Klick ruhig alles an: Hier geht nichts kaputt.",
    },
  };
  const tongue = SAYS[spoken] ? spoken : "en";
  const css = (el, style) => Object.assign(el.style, style);
  function strip() {
    const bar = document.createElement("div");
    const says = document.createElement("span");
    bar.id = "static-demo";
    // Which one is on screen, also after five minutes of clicking.
    const who = document.createElement("strong");
    who.textContent = SAYS[tongue].strip[household];
    says.append(who, ` ${SAYS[tongue].kept}`);
    const link = (id, text, href) => {
      const a = document.createElement("a");
      Object.assign(a, { id: `static-demo-${id}`, textContent: text, href });
      css(a, { textDecoration: "underline", textUnderlineOffset: "3px", whiteSpace: "nowrap" });
      return a;
    };
    const roomy = tongue === "en" ? "us" : "nl";
    const other = household === "tight" ? ["roomy", roomy] : ["tight", "tight"];
    const around = link("tour", SAYS[tongue].tour, `${HOME}/?tour`);
    around.addEventListener("click", (e) => { if (atHome()) { e.preventDefault(); tour(); } });
    bar.append(says, link("household", SAYS[tongue][other[0]], `${HOME}/?household=${other[1]}`), around, link("back", SAYS[tongue].back, tongue === "en" ? "/" : `/${tongue}/`));
    css(bar, { display: "flex", flexWrap: "wrap", justifyContent: "center", gap: "2px 18px", padding: "9px 16px", textAlign: "center", fontSize: "13px", lineHeight: "1.45", background: "#5a1424", color: "#f6f4f0" });
    document.body.prepend(bar);
    new MutationObserver(() => { if (!bar.isConnected) document.body.prepend(bar); }).observe(document.body, { childList: true });
    // Once by itself, for who opens the demo for the first time; after that only when asked for. In
    // a language it does not speak it waits to be asked: it finds its subjects by their names.
    if (atHome() && (touring || (SAYS[spoken] && !stored("balance.demo-tour")))) tour();
  }

  /* THE TOUR: four short cards beside what they are about, to leave at any moment. It holds nothing
     back: the page stays in use, and a card whose subject is not on this screen stands on its own. */
  const atHome = () => location.pathname.replace(/\/$/, "") === HOME;
  const shown = (el) => (el?.getClientRects().length ? el : null);
  const titled = (words) => [...document.querySelectorAll(".label-micro")].find((el) => words.includes(el.textContent.trim()) && shown(el));
  const SUBJECTS = [
    () => titled(["Safe to spend", "Vrij te besteden", "Frei verfügbar"])?.closest(".card, .bg-bg-surface"),
    () => titled(["Expenses", "Uitgaven", "Ausgaben"])?.closest('[role="button"], .bg-bg-surface, .relative'),
    () => [...document.querySelectorAll("main button, button")].find((el) => /^\d+ (question|vra|Frage)/.test(el.textContent.trim()) && shown(el))
      // On a phone the questions wait behind the bell.
      ?? shown(document.querySelector("header .lucide-bell"))?.closest("button"),
    () => document.getElementById("static-demo-household"),
  ];
  let leave = null;
  let tours = 0;
  async function tour() {
    leave?.();
    const mine = ++tours;
    for (let i = 0; i < 40 && SAYS[spoken] && !SUBJECTS[0](); i++) await new Promise((r) => setTimeout(r, 150));
    // Asked for again, or gone to another page, while the first card was still filling.
    if (mine !== tours || !atHome()) return;
    keep("balance.demo-tour", "1");
    const say = SAYS[tongue];
    const [ring, card, words, head, text, foot, count, skip, next] = ["div", "div", "div", "p", "p", "div", "span", "button", "button"].map((t) => document.createElement(t));
    ring.id = "static-demo-ring";
    card.id = "static-demo-guide";
    card.setAttribute("role", "dialog");
    card.setAttribute("aria-labelledby", "static-demo-guide-head");
    card.setAttribute("aria-describedby", "static-demo-guide-text");
    head.id = "static-demo-guide-head";
    text.id = "static-demo-guide-text";
    // The next step is read out: the button that brings it keeps the focus.
    words.setAttribute("aria-live", "polite");
    words.append(head, text);
    css(ring, { position: "fixed", zIndex: "2147482000", border: "2px solid #a3823a", borderRadius: "16px", boxShadow: "0 0 0 5px rgba(163,130,58,.22)", pointerEvents: "none" });
    css(card, { position: "fixed", zIndex: "2147482001", width: "min(340px, calc(100vw - 32px))", boxSizing: "border-box", padding: "20px 22px 16px", borderRadius: "16px", background: "#f6f4f0", color: "#231518", boxShadow: "0 24px 60px -12px rgba(42,16,22,.45)", fontSize: "15px", lineHeight: "1.5" });
    css(head, { margin: "0 0 6px", fontSize: "18px", fontWeight: "600", lineHeight: "1.3" });
    css(text, { margin: "0 0 14px" });
    css(foot, { display: "flex", alignItems: "center", gap: "8px" });
    css(count, { flex: "1", fontSize: "13px", color: "#6b5f62" });
    for (const b of [skip, next]) { b.type = "button"; css(b, { minHeight: "44px", padding: "0 16px", border: "0", borderRadius: "22px", background: "none", color: "#231518", font: "inherit", cursor: "pointer" }); }
    css(next, { background: "#5a1424", color: "#f6f4f0" });
    foot.append(count, skip, next);
    card.append(words, foot);
    let at = 0;
    let frame = 0;
    /* Beside its subject, wherever that goes: the page can scroll and the cards can still fill. */
    const place = () => {
      if (!atHome()) return leave?.();
      let box = SUBJECTS[at]()?.getBoundingClientRect();
      if (box && (box.bottom < 0 || box.top > window.innerHeight)) box = null;
      const [w, h] = [card.offsetWidth, card.offsetHeight];
      const [vw, vh] = [document.documentElement.clientWidth, window.innerHeight];
      ring.hidden = !box;
      if (box) css(ring, { left: `${box.left - 6}px`, top: `${box.top - 6}px`, width: `${box.width + 8}px`, height: `${box.height + 8}px` });
      // Under it, else above it, else at the foot of the screen, where it covers the least that matters.
      const top = box && box.bottom + 18 + h < vh - 12 ? box.bottom + 18 : box && box.top - h - 18 > 12 ? box.top - h - 18 : vh - h - 12;
      css(card, { top: `${top}px`, left: `${Math.min(Math.max(16, box ? box.left : (vw - w) / 2), vw - w - 16)}px` });
      frame = requestAnimationFrame(place);
    };
    const show = () => {
      [head.textContent, text.textContent] = say.steps[at];
      const last = at === say.steps.length - 1;
      if (last && household === "tight") text.textContent = say.lastTight;
      // On a phone that figure is no button.
      if (at === 1 && !SUBJECTS[1]()?.closest('[role="button"]')) text.textContent = say.noClick;
      count.textContent = `${at + 1} / ${say.steps.length}`;
      skip.textContent = say.skip;
      skip.hidden = last;
      next.textContent = last ? say.done : say.next;
      SUBJECTS[at]()?.scrollIntoView({ block: "center" });
      next.focus({ preventScroll: true });
    };
    const esc = (e) => { if (e.key === "Escape" && !e.defaultPrevented) leave?.(); };
    leave = () => {
      cancelAnimationFrame(frame);
      removeEventListener("keydown", esc);
      const held = card.contains(document.activeElement);
      ring.remove();
      card.remove();
      if (held) document.getElementById("static-demo-tour")?.focus({ preventScroll: true });
      leave = null;
    };
    skip.addEventListener("click", () => leave?.());
    next.addEventListener("click", () => { if (++at < say.steps.length) show(); else leave?.(); });
    addEventListener("keydown", esc);
    document.body.append(ring, card);
    show();
    place();
  }
  /* The app takes over the page it was sent. If something is in there that it did not send, it
     builds the page anew, without the bar: so the bar waits until React's own mark is on the body,
     which on a slow telephone is long after `load`. After ten seconds it comes regardless. */
  function whenTaken(then, tries = 200) {
    if (tries && !Object.keys(document.body ?? {}).some((k) => k.startsWith("__reactFiber$"))) setTimeout(whenTaken, 50, then, tries - 1);
    else setTimeout(then, 0);
  }
  if (document.readyState === "complete") whenTaken(strip);
  else addEventListener("load", () => whenTaken(strip));
  /* The app answers a refused write with its own red "saving failed, try again". Nothing failed and
     trying again does not help, so what it puts up in that first second is left out: the card
     below says what is the case. An error the app shows on its own account is untouched. */
  const RED = '[role="alert"], .state-error, p.text-danger';
  let watching = 0;
  const red = new MutationObserver((changes) => {
    for (const { addedNodes } of changes)
      for (const node of addedNodes)
        if (node instanceof Element)
          for (const el of [node, ...node.querySelectorAll(RED)]) if (el.matches(RED)) el.style.display = "none";
  });
  let hiding = 0;
  function notHere() {
    red.observe(document.body, { childList: true, subtree: true });
    clearTimeout(watching);
    watching = setTimeout(() => red.disconnect(), 1000);
    let card = document.getElementById("static-demo-says");
    if (!card) {
      card = document.createElement("div");
      card.id = "static-demo-says";
      card.setAttribute("role", "status");
      css(card, { position: "fixed", left: "50%", bottom: "calc(96px + env(safe-area-inset-bottom))", transform: "translateX(-50%)", zIndex: "2147483000", width: "max-content", maxWidth: "calc(100vw - 32px)", padding: "12px 18px", borderRadius: "12px", fontSize: "14px", lineHeight: "1.4", background: "#5a1424", color: "#f6f4f0", boxShadow: "0 12px 32px rgba(0,0,0,.28)" });
      document.body.append(card);
    }
    card.hidden = false;
    card.textContent = SAYS[tongue].refused;
    clearTimeout(hiding);
    hiding = setTimeout(() => { card.hidden = true; }, 4200);
  }

  const real = window.fetch.bind(window);
  const files = new Map();
  const file = (name) => {
    if (!files.has(name))
      files.set(name, real(`${HOME}/answers/${household}/${name}.json`).then((r) => {
        if (!r.ok) throw new TypeError(`the demo's ${name} did not load`);
        return r.json();
      }));
    return files.get(name);
  };

  const json = (body, status = 200) =>
    new Response(status === 204 ? null : JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
  const refused = () => json({ detail: "Not available in the demo." }, 403);

  /* ── The list of transactions ─────────────────────────────────────────────────────────────── */
  const MULTI = { category_ids: "category_id", account_ids: "account_id" };
  const SETS = new Set(["category_id", "account_id", "direction", "kind", "counterparty"]);
  const FLAGS = new Set(["exclude_excluded_categories", "kpi_scope", "budget_scope", "only_subscriptions", "only_fixed_costs"]);
  const SHAPE = new Set(["page", "page_size", "sort_by", "sort_dir", "sides"]);

  /** The rows a query keeps, or null when it asks for something that was not recorded. */
  function select({ items, sets, accounts, categories }, q) {
    let keepRow = items.map(() => true);
    const only = (list) => {
      const s = new Set(list);
      keepRow = keepRow.map((k, i) => k && s.has(i));
    };
    const where = (test) => {
      keepRow = keepRow.map((k, i) => k && test(items[i]));
    };
    if ((q.get("exclude_internal") ?? "true") === "true") only(sets["exclude_internal=true"]);
    for (const [key, value] of q) {
      if (SHAPE.has(key) || key === "exclude_internal" || value === "") continue;
      if (MULTI[key]) only(value.split(",").flatMap((v) => sets[`${MULTI[key]}=${v}`] ?? []));
      else if (SETS.has(key)) only(sets[`${key}=${key === "counterparty" ? value.toLowerCase() : value}`] ?? []);
      else if (FLAGS.has(key)) { if (value === "true") only(sets[`${key}=true`]); }
      else if (key === "merged_only") { if (value === "true") return []; }
      else if (key === "from_date") where((r) => r.booking_date >= value);
      else if (key === "to_date") where((r) => r.booking_date <= value);
      else if (key === "min_amount") where((r) => r.amount >= Number(value));
      else if (key === "max_amount") where((r) => r.amount <= Number(value));
      else if (key === "min_size") where((r) => Math.abs(r.amount) >= Number(value));
      else if (key === "search") {
        const words = value.toLowerCase().split(/\s+/).filter(Boolean);
        where((r) => {
          const text = [r.counterparty_name, r.description, r.merchant_clean_name, r.notes, r.tags, accounts[r.account_id], categories[r.category_id]].join(" ").toLowerCase();
          return words.every((w) => text.includes(w));
        });
      } else return null;
    }
    return items.filter((_, i) => keepRow[i]);
  }

  let opened = null;
  const book = () => (opened ??= file("rows").then(({ fields, values, ...rest }) => ({ ...rest, items: values.map((v) => Object.fromEntries(fields.map((f, i) => [f, v[i]]))) })));

  const cents = (n) => Math.round(n * 100) / 100;
  /* As `_summarize` counts (`endpoints/transactions.py`): the net leaves out what moved between the
     reader's own accounts, and under a category a split row counts the parts in it. */
  function totals(rows, currency, wanted) {
    const parts = (r) => (wanted && r.splits?.length ? r.splits.filter((p) => wanted.has(p.category_id)).map((p) => p.amount) : [r.amount]);
    const sum = (list) => cents(list.reduce((s, n) => s + n, 0));
    const names = new Set(rows.map((r) => (r.counterparty_iban ?? r.counterparty_name)?.toLowerCase()).filter(Boolean));
    const size = sum(rows.flatMap(parts).map(Math.abs));
    const net = sum(rows.filter((r) => !r.is_internal_transfer).flatMap(parts));
    return { base_currency: currency, count: rows.length, counterparties: names.size, total_abs_base: size, net_base: net, unconvertible_currencies: [], sides: null, total_abs_eur: size, net_eur: net };
  }

  const ORDER = {
    booking_date: null,
    amount: (r) => r.amount,
    description: (r) => (r.counterparty_name ?? r.description ?? "").toLowerCase(),
  };

  async function transactions(path, q) {
    const kept = await book();
    const rows = select(kept, q);
    if (!rows) return refused();
    if (path.endsWith("/summary")) {
      const filed = q.get("category_ids") ?? q.get("category_id");
      const wanted = filed ? new Set(filed.split(",")) : null;
      const all = totals(rows, kept.currency, wanted);
      if (q.get("sides") !== "true") return json(all);
      const side = (d) => (q.get("direction") && q.get("direction") !== d ? null : totals(rows.filter((r) => (d === "debit" ? r.amount < 0 : r.amount >= 0)), kept.currency, wanted));
      return json({ ...all, sides: { credit: side("credit"), debit: side("debit") } });
    }
    const by = q.get("sort_by") ?? "booking_date";
    if (!(by in ORDER)) return refused();
    // They were recorded newest first, which is the backend's own order within a day too.
    const up = q.get("sort_dir") === "asc";
    let sorted = rows;
    if (ORDER[by]) sorted = [...rows].sort((a, b) => { const [x, y] = [ORDER[by](a), ORDER[by](b)]; return (x < y ? -1 : x > y ? 1 : 0) * (up ? 1 : -1); });
    else if (up) sorted = [...rows].reverse();
    const size = Number(q.get("page_size") ?? 50);
    const page = Number(q.get("page") ?? 1);
    return json({ items: sorted.slice((page - 1) * size, page * size), total: rows.length, page, page_size: size, pages: Math.max(1, Math.ceil(rows.length / size)), running_balance_currency: null });
  }

  /* ── The rest of the API ──────────────────────────────────────────────────────────────────── */
  /* The round of questions, answered in this tab: a category goes onto the rows, the question leaves
     the list, and the share counts the rows filed, as `services/questions.py` counts it. */
  const settled = new Set();
  let filed = 0;
  async function questions() {
    const all = await recordedAnswer("/questions");
    const share = all.share + filed / all.total_rows;
    const answered = all.round.ids.filter((id) => settled.has(id)).length;
    return { ...all, share, questions: all.questions.filter((q) => !settled.has(q.id)), round: { ...all.round, answered, finished: answered === all.round.ids.length } };
  }
  async function fileUnder(ids, category) {
    const wanted = new Set(ids);
    const { items, sets } = await book();
    items.forEach((r, i) => {
      if (!wanted.has(r.id)) return;
      const from = sets[`category_id=${r.category_id}`];
      if (from) from.splice(from.indexOf(i), 1);
      (sets[`category_id=${category}`] ??= []).push(i);
      Object.assign(r, { category_id: category, is_manual_override: true });
    });
    const all = await recordedAnswer("/questions");
    for (const q of all.questions) if (!settled.has(q.id) && q.row_ids.every((id) => wanted.has(id))) { settled.add(q.id); filed += q.rows; }
    return { updated: wanted.size };
  }

  async function recordedAnswer(key) {
    for (const name of ["now", "more"]) {
      const found = (await file(name))[key];
      if (found !== undefined) return found;
    }
    return undefined;
  }

  const preferences = {};
  /** A report's preview is asked with the report itself, in the reader's language. */
  const preview = (body) => `/reports/preview ${JSON.stringify({ ...JSON.parse(body), locale: undefined })}`;

  async function answer(method, url, body) {
    const path = url.pathname.slice(API.length);
    if (method !== "GET") {
      if (path === "/auth/demo-login") return json(await recordedAnswer("/auth/me"));
      if (path === "/questions/round") return json(await questions());
      const closed = path.match(/^\/questions\/([^/]+)\/close$/);
      if (closed) {
        if (method === "DELETE") settled.delete(decodeURIComponent(closed[1]));
        else settled.add(decodeURIComponent(closed[1]));
        return json(null, 204);
      }
      if (path === "/transactions/bulk-categorize") {
        const { transaction_ids, category_id } = JSON.parse(body);
        return json(await fileUnder(transaction_ids, category_id));
      }
      if (path === "/transactions/bulk-tags") {
        const { transaction_ids, add, remove } = JSON.parse(body);
        const wanted = new Set(transaction_ids);
        for (const r of (await book()).items)
          if (wanted.has(r.id)) r.tags = [...new Set([...(r.tags ?? []), ...add])].filter((t) => !remove.includes(t));
        return json({ updated: wanted.size });
      }
      const row = path.match(/^\/transactions\/([^/]+)$/);
      if (row && method === "PATCH") {
        const change = JSON.parse(body);
        const id = decodeURIComponent(row[1]);
        if (change.category_id && Object.keys(change).every((k) => k === "category_id" || k === "remember")) {
          await fileUnder([id], change.category_id);
          return json((await book()).items.find((r) => r.id === id));
        }
      }
      if (path === "/reports/preview") {
        const found = await recordedAnswer(preview(body));
        if (found !== undefined) return json(found);
      }
      if (path === "/questions/strip/seen") return json(null, 204);
      const pref = path.match(/^\/preferences\/([^/]+)$/);
      if (pref && method === "PUT") {
        preferences[decodeURIComponent(pref[1])] = JSON.parse(body).value;
        return json({ items: preferences });
      }
      notHere();
      return refused();
    }
    if (path === "/questions") return json(await questions());
    if (path === "/questions/strip") {
      const [said, today] = [await recordedAnswer(path), await questions()];
      const left = today.round.ids.length - today.round.answered;
      return json({ ...said, share: today.share, questions: left, open_with_impact: today.questions.length, state: left ? said.state : "done" });
    }
    if (path === "/preferences") return json({ items: preferences });
    if (path === "/transactions" || path === "/transactions/summary") return transactions(path, url.searchParams);
    if (path === "/transactions/suggest") {
      const q = (url.searchParams.get("q") ?? "").toLowerCase();
      const names = [...new Set((await book()).items.map((r) => r.counterparty_name).filter(Boolean))];
      return json({ suggestions: names.filter((n) => n.toLowerCase().includes(q)).slice(0, Number(url.searchParams.get("limit") ?? 12)) });
    }
    if (/^\/transactions\/[^/]+\/attachments$/.test(path)) return json([]);
    const found = await recordedAnswer(path + url.search);
    return found === undefined ? refused() : json(found);
  }

  window.fetch = async (input, init) => {
    const request = input instanceof Request ? input : null;
    const url = new URL(request ? request.url : String(input), location.href);
    if (url.origin !== location.origin) return real(input, init);
    const headers = new Headers(init?.headers ?? request?.headers);
    if (url.pathname.startsWith("/api/")) {
      const method = (init?.method ?? request?.method ?? "GET").toUpperCase();
      return answer(method, url, init?.body ?? (request && method !== "GET" ? await request.text() : undefined));
    }
    /* The router asks the server for the route behind a link: its shape, its title, the page. The
       files beside each page are those answers (`ROUTER` in `record.mjs`); a page that is not here
       has none, and the router then loads the address itself. */
    if (headers.get("rsc") === "1") {
      const title = headers.has("next-router-prefetch") && decodeURIComponent(headers.get("next-router-state-tree") ?? "").includes("metadata-only");
      const name = headers.has("next-router-segment-prefetch") ? "tree" : title ? "head" : "page";
      const r = await real(`${url.pathname.replace(/\/$/, "")}/${name}.txt`);
      return r.ok ? new Response(await r.text(), { headers: { "content-type": "text/x-component" } }) : r;
    }
    return real(input, init);
  };
})();
