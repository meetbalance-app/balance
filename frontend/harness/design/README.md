# Design harness — check a build against a delivered design, yourself

This renders **both** the delivered design and the running app at the same viewport, and prints
the measured differences. It exists so nobody has to be asked "does this look right?" — the
answer is obtainable here.

It is **manual on purpose**. It is not wired into `release_preflight.sh` and not into CI: a
visual check in CI goes red on trivial rendering differences, and a check that cries wolf is a
check people learn to ignore. Run it when you are working against a delivered design.

## Setup, once per box

```bash
cp harness/design/local.config.example.json harness/design/local.config.json
# then fill in the paths to the delivered design files and the review instance URL
```

`local.config.json` is gitignored. The paths and the address are not committed because
`scripts/check_public_tree.py` rejects `private/*` paths and RFC-1918 literals in public files —
and because they differ per box.

## When material arrives from the designer

```bash
python3 ../scripts/check_delivery.py "<the delivery directory>"
```

**Before reading the letter that came with it.** Five deliveries in three weeks had a description
and a set of files that said different things — a `<style>` block the files did not carry, Dutch
text in an English corpus, entities escaped twice so the reader sees `&euro;` instead of `€` — and
every one of them was found at the END of a block, a week after it arrived, after work had been
planned around the description.

The script asks only what a delivery cannot be useful without: does it draw at all, does it follow
the theme with a fallback, is it in one language, are entities escaped once. It has no opinion about
whether the drawing is any good — that is hers.

A red means a message the same day. The point is a review loop measured in hours instead of weeks.

## The scrollbar this box does not have

```bash
npm run design:column                # /help
npm run design:column -- /settings   # any route
```

**Every render here has overlay scrollbars, which take no layout space.** Half the world's screens
draw classic ones, which take 15-17px out of the scroll container's content box — and the brand bar
is not in that box. Both centre a 1300px column, so a classic scrollbar puts the page column 7.5px
left of the bar's and the brand mark 6.25px right of the eyebrow it lines up with. It survived four
rounds of pixel measurement here at 0.00px while the owner was looking straight at it.

`scrollbar.mjs` reproduces the layout effect — no Chromium flag on this box brings the widget back
(`--disable-features=OverlayScrollbar` and `--disable-blink-features=OverlayScrollbars` were both
measured: the gutter stays 0) — and it honours the page's own `scrollbar-gutter`, which is what
makes the fix testable at all. **Any measurement about a left edge runs both conditions.**

## Putting a commit on the review instance

```bash
bash harness/design/deploy-review.sh
```

Build, restart, and **verify**: the script asks the running server for its build id and fails
unless it matches the one it just wrote. That check is the reason it exists — `kill` followed by a
new `node server.mjs` is a race, and when the old process still holds the port the new one exits on
EADDRINUSE while the OLD build keeps answering out of a directory that now holds the new one.
Nothing about that looks wrong from the outside; it looks like the change did not work.

It refuses to run on a dirty tree, because the commit it records would then name content that was
never built, and from the live tree `/opt/balance`, because review runs from its own clone
([working-practice.md](../../../docs/rules/working-practice.md), "The review instance is where the
owner looks"). It writes `frontend/.next-shots/DEPLOYED_COMMIT` — sha, subject, build id, time — so
"which commit is :3010 on" is answered by a file.

**Run it after every change, before asking anyone to look**, and name that commit in the report.

## Running it


Everything runs from `frontend/`. There is no "copy the script somewhere first" step: the
scripts live inside the package, so node resolves playwright normally.

```bash
export PLAYWRIGHT_BROWSERS_PATH=./.playwright-browsers

# 1. build into the ISOLATED dist dir (never a bare `npm run build` — see trap 1)
NEXT_DIST_DIR=.next-shots npm run build

# 2. (re)start the review instance — restart after EVERY build, it caches the manifest at boot.
#    `setsid ... & disown` matters: started any other way the server is a child of the calling
#    shell and dies with it (SIGTERM, exit 144), which looks like "the instance crashed".
setsid env NEXT_DIST_DIR=.next-shots NODE_ENV=production \
  BACKEND_URL=<review backend> NEXT_PUBLIC_API_URL=<review backend> \
  DASHBOARD_PORT=3010 EXPOSE_HOST=0.0.0.0 node server.mjs > /dev/null 2>&1 < /dev/null & disown

# 3. render both sides to PNGs you can open
node harness/design/render.mjs harness-out

# 4. print the measured differences
node harness/design/measure.mjs
```

`measure.mjs` prints one row per property that differs. It covers type, colour, card box and
radius above a y-cap, and it is the quick look — it does **not** cover icon glyphs, the space
between surfaces, hover/focus states, or anything below the fold. **A clean `measure.mjs` run is
not evidence that a build matches a design.** For that, use the four below.

## The full pass — every surface, both themes, no y-cap

```bash
npm run design:audit                     # resting state, both documents, both themes
npm run design:states                    # hover · focus · row hover · ⋯ · drawer · empty · reduced-motion
npm run design:card -- Vermogen          # one card, both documents, in reading order
```

`audit.mjs` reports its own SCOPE first (how many elements and cards it visited, on each side, in
each theme) and then gives **every** difference a verdict from `verdicts.mjs`: **DATA** (the two
documents are showing different numbers), **BEWUST** (a deliberate deviation, defended in place)
or **VRAAG** (hers to answer). Anything that matches no rule comes out **OPEN**.

It pairs **every element** inside every paired card — not a fixed list of parts. An earlier
version compared seven named parts per card and reached 85 of 1631 painted elements, 5.2%, so its
"no open findings" described the probe and not the screen. Three things make element-level pairing
survive two documents that share no markup:

- **A size gate.** Two elements whose type sizes differ by more than a third never pair, whatever
  the distance between them. Her 30px answer sitting 12px from our 11.5px reading line is not the
  same thing, and that single pairing produced fifty phantom typeface findings.
- **A row gate.** Nothing pairs with an element more than 16px away vertically — under one row of
  this design. Lists are where most elements live, and their rows are the same size and the same
  kind; only distance tells them apart.
- **No alignment correction.** Subtracting the median offset bought 147 more pairs and eleven
  phantom findings; a phantom costs more than a pair. The offset is reported as its own finding
  per card instead.

**Every finding names both sides** — her element and ours, each with its position inside the card.
That is not decoration: a mis-pairing is obvious the moment both names are on the line and
invisible while only one is, and this harness produced three rounds of phantom findings before it
printed them.

**The list is sorted by VISIBILITY**, not by file or property: what a reader notices first is at
the top, in four bands, so a line can be drawn partway down and everything above it is known to
matter more. The score multiplies which property differs, how far out it is, and how big and how
high on the page the element is — an invisible layout wrapper scores near zero however large it
is, because its presence is not something anyone can see.

**The typeface is isolated rather than tolerated.** Her prototype renders in Instrument Sans and
the app in Hanken Grotesk, and both are installed here, so every text box measured differently for
that reason alone. The reference is now read twice: its declared families first, then its font
token is remapped to ours and the geometry is taken. Widths compare like for like, and `ff`
compares her DECLARED family against our computed one — so a wrong typeface anywhere else still
shows, and the index join between the two reads is asserted rather than assumed.

`states.mjs` measures what a still cannot show, against the numbers in the handoff's
`INTERACTIES.md` rather than against a picture. A check it cannot exercise reports **UNMEASURED**
with the reason — never PASS, and never silence.

Its empty-card pass needs a second instance whose backend answers with nothing:

```bash
npm run design:hollow -- 8012 http://127.0.0.1:8010 &
NEXT_DIST_DIR=.next-shots NODE_ENV=production BACKEND_URL=http://127.0.0.1:8012 \
  DASHBOARD_PORT=3011 EXPOSE_HOST=127.0.0.1 node server.mjs &
```

The proxy forwards every request to the real backend and hollows the response — arrays to `[]`,
numbers to `0`, shape and strings intact — so each card renders its own empty branch against its
own contract.

It carries a second state, switched at runtime, because one card state cannot be reached any other
way:

```bash
curl -s '127.0.0.1:8012/__mode?set=unavailable'   # every figure real, health reports uncomputable
curl -s '127.0.0.1:8012/__mode?set=hollow'        # back to the empty-card state
```

`unavailable` is her "gap in a filled bar": the bar has its figures and one cell alone cannot be
computed. Hollowing cannot produce it (an empty bar wins over an absent cell) and neither can the
browser (the request is server-side). `states.mjs` drives both modes itself and asserts which one
it is in before measuring — a run that started against a leftover mode would report live figures
under a heading that said empty. **Intercepting the browser's requests does not work**: the dashboard's data is
fetched by the Next server, so a client-side hollow reached seven calls out of fifty and left the
cards showing live figures under a heading that said they were empty.

### Traps this harness has already fallen into

Each of these made a report look clean or invented differences that were not there:

- **The pointer stays where it clicked.** The first card then reports its hover border and hover
  shadow as resting values — in one theme only. Move the mouse to (0,0) before probing.
- **A 0px border is not a border.** Comparing the shorthand made 152 absent borders differ from
  one another by an inherited colour.
- **A card is inside its own box.** "The last block with a rule above it" fell through to the
  card, which has a rule on all four sides, on every card without a real footer.
- **sr-only text reads as a heading.** Her signal sentences live in a 1x1 clipped box at 17px
  serif and out-scored the actual titles.
- **Line-height on a box with no text paints nothing**, and comparing it produced a hundred
  findings about icon tiles.

## What type the app ACTUALLY draws — `faces.mjs`

```bash
node harness/design/faces.mjs                     # /help, a help article, /budgets
node harness/design/faces.mjs /reports /settings  # or any paths you name
```

Every distinct family · size · weight on a page, marked against R23's ladder — **and, first, which
faces the app itself DELIVERED against which the page asked for.** Read that pair before the type
table.

The delivered list is the point. On 11 September 2026 `tailwind.config.js` named JetBrains Mono
and nothing loaded it: every `font-mono` site rendered in whatever monospace the machine held, so
on the box that wrote it the result looked exactly like the config promised. `document.fonts.check`
is no help there — it answers about the SYSTEM, not about what the page delivered — which is why
this reads `document.fonts` instead.

It reports and never fails a build. `scripts/check_font_stacks.py` is the half that *is* mechanical
and does run in the preflight: it reads the source and asks whether every stack's first entry is a
variable the app loads and applies. It cannot see what a browser did with the cascade, and this
cannot run in CI, because the session it needs lives in the gitignored `local.config.json`.

**An off-ladder size here is a question, not a verdict.** Two are legitimate and will always print:
the Lora wordmark at 20px, which is a logo and sits outside the ladder by handoff v3.2, and an
inline `code` span at `0.86em`, which tracks whatever context it sits in. An **undelivered face**
is never a question.

The other thing it catches is a class override that lost. `cn` in this tree is plain concatenation,
not tailwind-merge, so a caller passing `text-[19px]` to a component whose own list says `text-xs`
gets both in the attribute and the stylesheet decides — measured, the size lost and the family
won, and the source said 19 while the reader saw 11.5.

## Measuring a COMPONENT, not the dashboard

`measure.mjs` finds surfaces by their uppercase micro-label, which makes it blind to everything a
component is made of: a menu row's height, a modal's grid, a panel's header chain, a switch's
knob ring. Those get their own entry point:

```bash
npm run design:component                     # every configured case, light
npm run design:component -- accountmenu      # one case
npm run design:component -- --theme dark     # the dark copy of the reference
npm run design:component -- panel-accounts --ref-only   # her numbers, before you build to them
```

`--ref-only` is the one to reach for first. It prints what the delivered markup measures, which
is not always what the prose says — the account menu is written up as a 38px row and draws a
33px one. **The markup is the reference**; a prose/markup disagreement is a finding to report,
not a number to average.

Each case is configured in `local.config.json` under `components`:

| key                                             | what                                                                                                                                                                                                                              |
| ----------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `component`                                     | the delivered file's name, without `.dc.html`                                                                                                                                                                                     |
| `props`                                         | props the case needs (the panel's `geval`)                                                                                                                                                                                        |
| `frameVars`                                     | CSS variables the frame sets (`--paneel-breedte: 640px` for the wide case)                                                                                                                                                        |
| `probe`                                         | `menu` · `modal` · `panel` · `popover` · `chips` · `txncard`                                                                                                                                                                      |
| `refRootWidth` / `refRootIndex`                 | for a delivered file that is a _document_ rather than an importable component: which box on the page is the component, and which of the light/dark copies                                                                         |
| `refRootContains` / `refRootKind` / `refRootUp` | for a REGION of a delivered page (the whole dashboard holds every surface at once): the text that identifies the region, then what to climb to — `card`, or N parents up. Text FINDS the region; it never measures anything in it |
| `surfaceSelector`                               | for a surface that is already on the page and has nothing to open. Must resolve to exactly one element                                                                                                                            |
| `floats`                                        | `false` for a surface that sits on the page. Only floating surfaces take the dark overlay-scoped set; framing a page surface with it re-points every control token in the reference                                               |
| `appPath`                                       | a route to open in the app before `surfaceSelector` or `openPath` is tried (`/questions`). The dashboard still loads first: its period chip is how a run knows the session is real                                                |
| `openPath`                                      | the selectors to click, in order, to open it in the app                                                                                                                                                                           |
| `surfaceRole`                                   | the ARIA role of the surface that should appear (default `dialog`)                                                                                                                                                                |

The app side never identifies the surface by a selector of its own: it counts the surfaces with
that role before the click path and takes **the one that appeared**. A path that opened the wrong
thing, or nothing, fails there rather than producing a confident table about another dialog.

## Moving the pin (month, locale, expected data)

In `local.config.json`:

- `locale` — set on the cookie _and_ seeded into localStorage. Setting only one leaves a fresh
  account rendering English.
- `monthSteps` — how many months to step back from the current one. A fresh account opens on the
  current month, which in a fixture dataset is usually **empty**, and a design built around large
  figures says nothing when every value is zero.
- `expectValue` — a figure that appears in both the reference and the app on the pinned period
  (for example the net-worth headline). It is asserted after pinning, so it catches both "the pin
  landed on the wrong month" and "the dataset changed underneath us".

## Adding a new reference

1. Point `refHtml` at the delivered markup. **The markup is the reference, not a screenshot** —
   it carries exact px values and token names and can be re-read at any time.
2. Point `refVars` at the CSS variable block. A delivered dashboard file usually styles itself
   from variables that live in a _separate_ delivered file; opening it alone renders it unstyled,
   which reads as a broken reference rather than a missing import.
3. Update `expectValue` to a figure the new reference and the app share.

### When the delivery is not on the box

Every one of these paths points into `private/`, which is gitignored in full: there is no second
copy, and the delivered directory is not grown but placed — its 614 files carry one mtime, the
signature of a sync target that the next delivery replaces wholesale.

`refHtml` and `refDir` are read by every run, so a run that cannot find them stops with one
sentence naming each missing key, its path and what it is for — not a stack trace (#585).

The three CSS files are **fallbacks**, read only when the reference carries no inline token block.
Measured 2026-08-27: all three of them are already gone — the directory they name is not on this
box — and every run had been green, because the reference does carry its own block.
So they are printed as a stated absence at the top of every run instead of failing it, and they
fail only when something actually reads one.

## Getting a session — the harness provisions its own

**The design instance exists so this can happen without the owner.** Every round that waits on a
pasted cookie is a round the design block waits on a person for something a command can do.

This README used to say "share the session, not the credentials": open a browser, copy the
`balance_session` cookie out of DevTools, paste it into `local.config.json`. That was written when
the review instance was thought of as a second window onto the owner's data. It is not. `:3010`
talks to `:8010`, which runs against **its own throwaway database** — the one `local.config.json`
names as `reviewDatabase`, which exists for screenshots and holds no production data. Its operator
is ours to set.

Two facts settle it. Nothing in the STOP list forbids USING a login endpoint; what it forbids is
committing a change to auth code, which none of this does. And a session issued by the live
instance would not even work here — sessions live in the database that issued them, so a
balancePRIVE cookie is not a shortcut, it is simply invalid against `screenshot.db`.

### The sequence

Run from `backend/`, and note the `DATABASE_URL` override on every step that touches data — without
it these commands hit the LIVE database.

```bash
# 0. The review database's path is box-specific and lives outside the public tree, so it is read
#    from the gitignored harness config rather than written here.
REVIEW_DB="sqlite+aiosqlite:///$(python3 -c \
  "import json;print(json.load(open('../frontend/harness/design/local.config.json'))['reviewDatabase'])")"

# 1. Drop the review operator back to the setup wizard. Data survives; only 2FA, passkeys and
#    sessions are cleared. THE OVERRIDE IS THE WHOLE SAFETY: without it this hits the live DB.
DATABASE_URL="$REVIEW_DB" uv run python -m scripts.reset_2fa --yes

# 2. Restart the review backend so it serves the reset state.
kill "$(ss -ltnp | grep :8010 | grep -oP 'pid=\K[0-9]+' | head -1)"
setsid env DATABASE_URL="$REVIEW_DB" \
  .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8010 >/dev/null 2>&1 < /dev/null &

# 3. Prove the reset landed HERE and nowhere else. This pair is the check that matters.
curl -s http://127.0.0.1:8010/api/v1/auth/status   # setup_complete: false  <- the wizard is open
curl -s http://127.0.0.1:8000/api/v1/auth/status   # setup_complete: true   <- live, untouched

# 4. Walk the wizard and mint a session. The wizard asks for the operator's current password, so
#    the script sends the one it saved on its last run (a database with no operator yet gets a
#    generated one), computes the first TOTP code with pyotp, and writes `sessionToken` into
#    local.config.json (gitignored). Refused? It prints how to set one with reset_2fa --new-password.
uv run python scripts/provision_review_session.py
```

Step 3 is not ceremony. Every command above carries a database path, and the failure mode of
getting it wrong is resetting the owner's own 2FA — so the run states, in its own output, which
instance it changed and which it did not.

### What must still not happen

- **Never change the operator.** The app is single-user, so the harness and the owner share one
  login — provisioning means RE-ENROLLING the account that is already there. Given its current
  password, which the script holds, `/auth/setup` renames an existing operator silently and takes
  its TOTP secret with it, so a "fresh" username locks the owner out of an instance whose own
  access note says not to touch the login.
  The script reads the name from `reviewAccessNote` and refuses to run without it.
- **Re-enrolling always issues a NEW TOTP secret.** The old authenticator entry stops working; the
  script writes the new one into the access note, and whoever logs in by hand re-scans once.
- **No credential in the repo.** The operator's password and TOTP secret go to a `0600` file outside
  the tree. `local.config.json` is gitignored (`frontend/.gitignore:8`) and holds only the session
  token.
- **No production data.** The review database is not a copy of the live one and must not become
  one. If it needs richer data, seed it synthetically.
- **Revoke on teardown.** Deleting `local.config.json` removes your copy of the token, not the
  session. Lifetimes are 30 days absolute, 7 idle.

### The trap this replaces

`reset_2fa` used to be recorded here as unusable on a database copy, because it "leaves
`setup_complete` true, so global-setup has no wizard to run and still writes a dead cookie". That
note is **stale**: the script sets `totp_enabled = False`, and `is_setup_complete()` reads
`user is not None and user.totp_enabled` — so the wizard does reopen. Measured, not assumed. The
half of that trap which still holds is about finding the old server: `pgrep -f DASHBOARD_PORT=3010`
misses one started with the variable in its environment rather than its argv, and an orphan holding
the port makes the next start die with `EADDRINUSE` while `curl` still answers 200. Locate it by
the port: `ss -ltnp | grep :3010`.

## The five traps

All five have the same shape: **they produce a plausible picture instead of a crash.** That is
what makes them expensive — you debug the wrong thing for a long time. Each now has an assert.

### 1. A shared `.next` — your own build breaks the running server

**Symptom.** Every Playwright locator reports `TimeoutError`. The page is served, returns 200,
and shows a loading string forever with zero interactive elements.

**Why it misled.** A timeout reads as a bad selector, so the natural response is to rewrite the
selector. Two full rounds went into rewriting selectors that were fine. The server was serving a
dist directory whose chunks had been replaced underneath it by a plain `npm run build`.

**The assert.** `openApp()` refuses to continue when the page has no interactive elements and
tells you it is the server, not the selector. `assertIsolatedBuild()` refuses to start at all
unless the listening process has its own `NEXT_DIST_DIR`.

**Diagnosis rule.** When a locator times out, dump `body.innerText` and the button count first.
If the body is a loading string, restart the server; do not touch the selector.

### 2. A review server without `NODE_ENV` — dev mode breaks the LIVE build

**Symptom.** The live app goes down. It renders a loading string with dozens of chunk requests
returning 400.

**Why it misled.** Nothing about the review instance suggests it can affect the live one. But
`server.mjs` computes `dev = NODE_ENV !== "production"`, so a review server started without it
runs Next in dev mode — and a dev server _writes_ into its dist directory. Sharing that directory
with the production service means damage flows in both directions, not just build → server.
Recovery is a manual `npm run build` plus a service restart.

**The assert.** `assertIsolatedBuild()` throws when `NODE_ENV` is not `production`.

### 3. `getByRole(...).first()` — a plausible screenshot of the wrong month

**Symptom.** None. The click succeeds, nothing throws, the screenshot looks right — and it is the
wrong period.

**Why it misled.** Matching the month stepper by accessible name resolved to **three** elements,
and `.first()` was a nameless 26×26 icon button belonging to a chart further down the page.
Clicking it steps a graph and leaves the period alone.

**The assert.** The stepper is matched on the `aria-label` **attribute**, which the chart arrow
does not carry, and `assertPeriodMoved()` compares the chip's label before and after. A shot of
the wrong month is worse than no shot.

**Related.** The period picker itself is fine — the chevron commits immediately and the new
period survives Escape, an outside click and a chip toggle. That was verified before blaming it.

### 4. A dead session that looks provisioned — and a diagnosis that outlived its cause

**Symptom.** The auth state file is written and looks normal, but every page is the loading
screen. `/auth/status` reports `authenticated: false`.

**What this entry used to say, and why it was wrong.** It blamed `reset_2fa`: that running it
"revokes the existing sessions _and_ leaves `setup_complete` true, so global-setup has no wizard to
run and still writes a state file — with a cookie that is already dead." Half of that is right; the
half that named the cause is not. `reset_2fa` sets `totp_enabled = False`, and `is_setup_complete()`
reads `user is not None and user.totp_enabled` — so the wizard **does** reopen. Measured against the
script, not inferred from the symptom.

**Why it survived so long.** The symptom is real and the fix that was written down (re-copy, reset,
restart, re-run) does work — so every application of it confirmed the entry. A remedy that works
for the wrong reason is the hardest kind of wrong note to find: nothing ever fails.

**What the symptom actually is.** A state file written from a session that is no longer valid — the
process forgot the RESTART. `reset_2fa` writes to the database; the running backend keeps serving
until it is restarted, so a session minted against the old process is dead the moment it is.

**The assert.** `openApp()` fails loudly on the loading screen instead of screenshotting it, and
the provisioning script above verifies `/auth/me` before it writes anything.

**Finding the old server.** `pgrep -f DASHBOARD_PORT=3010` misses one started with the variable in
its environment rather than its argv — an orphan holds the port and the next start dies with
`EADDRINUSE` while `curl` still returns 200 from the orphan. Locate it by the port instead:
`ss -ltnp | grep :3010`.

**Recovery.** The sequence under "Getting a session" above, in that order, including its step 3 —
the pair of `/auth/status` calls that proves which instance changed.

### 5. A reference in substitute typefaces — confident measurements of the wrong metrics

**Symptom.** None. Every row of the report is populated and internally consistent; a card height
is simply a few px off and stays off no matter what you change in the app.

**Why it misled.** The delivered markup names its families (`--f-sans: 'Instrument Sans'`,
`--f-serif: 'Newsreader'`) and carries no `@font-face` — it was drawn on a machine that had them.
On a box that does not, the browser silently substitutes, and **the half of the report that is
declared in the markup stays perfectly correct**: font-size, weight, tracking and colour all still
match. Only what the font decides is wrong — every height, every width. So the report reads as
"almost right", which is the most expensive kind of wrong.

Measured, on this box: none of the four families resolve on the reference page, and re-rendering
the same mock with only the sans changed moves the hero card between **143px and 145px**. A 7.3px
card-height difference was chased into the app against the 143.

Note the app side does not have this problem: `next/font` self-hosts Hanken Grotesk, Newsreader
and Lora, so the app serves its own faces over HTTP and renders exactly what it ships.

**The assert.** `assertReferenceFonts()` collects every family the reference's computed styles
name and tests each against the three generics — an uninstalled family falls through to the
generic, so its measured width is identical to that generic's for all three. It throws before any
measurement is taken, rather than letting geometry rows through with a footnote: a report that
mixes trustworthy type rows with untrustworthy geometry rows is the plausible-looking wrong answer
this harness exists to refuse.

`component.mjs` runs it on the case's root once that is found, over the root and everything in it
rather than the whole page. A document page draws things no case measures: her question-screen
study tags each option in `ui-monospace, Menlo`, which this box does not have, and a whole-page
check stopped every case on that page over a family none of them renders with. `render.mjs` still
checks the whole reference page.

**Recovery.** Install the families for the account that runs the harness — a user font directory
(`~/.local/share/fonts`) plus `fc-cache -f` is enough, the browser reads fontconfig. Per-user, not
system-wide: the services and the PDF renderer run as another account and must keep resolving
exactly what they ship. Never vendor the files into the tree.

### …and its other half: the design asks for a face the app does not ship

Installing the families is only half the answer, because one of them — the sans — is a family the
app deliberately does **not** ship. Rendering her mock in Instrument Sans against an app in Hanken
Grotesk reports the typeface on every height and width and buries everything else.

`refFontMap` in `local.config.json` substitutes on the reference side so both render the same
face:

```json
"refFontMap": { "Instrument Sans": "Hanken Grotesk" }
```

It is applied to the reference's own variable block, so the assert above then checks the family
actually rendered; every entry point prints the substitution above its output; and a mapping that
matches nothing **throws**, because a silent no-op would mean believing the two sides are
comparable when they are not.

Substituting is not the same as pretending: the deviation belongs in `docs/rules/design-system.md`
with its reason and a trigger for revisiting it. The point of the map is that a font disagreement
gets recorded once, deliberately, instead of re-reported as a few pixels on every geometry row
forever.

### 6. A reference opened over `file://` — a designer's document with the design missing

**Symptom.** The delivered in-situ page renders: its heading, its prose, its comparison table,
its frames. The component itself is simply not there. Zero buttons, no error in the console.

**Why it misled.** It looks like a page that has not finished, or like a component with no
content. It is neither: the delivered runtime resolves `<dc-import>` by `fetch()`-ing the sibling
file, and under `file://` that fetch is blocked. Everything the page owns still renders, so the
result is a plausible screenshot of the wrong thing.

**The fix and the assert.** `component.mjs` serves the delivered directory over loopback HTTP and
composes each case as a frame page in that same origin — which also means the harness never
writes into the delivered tree to get at a prop the file does not default to.
`assertComponentMounted` refuses a frame whose component came back empty and says why.

**A dependency worth knowing.** That runtime loads React from **unpkg**, so a component run needs
outbound network. An early version of this harness blocked all external requests to stop the
Google-Fonts link interfering; the frames then mounted nothing and were reported as this very
trap. Only the font hosts are neutralised now, and they are answered with an empty 200 rather
than aborted, because the runtime treats a failed stylesheet as a reason to stop.

### 7. A Google-Fonts link over a locally-installed family — "not installed" for a font that is

**Symptom.** `assertReferenceFonts` names a family that `fc-list` plainly shows installed.

**Why it misled.** Her document pages add a Google Fonts `<link>` for convenience. When that
stylesheet loads but a face behind it does not, the family is **defined and unloadable**, so the
browser skips past it to the generic — which is exactly the signature the assert reads as "not
installed". The local copy never gets a chance.

**The fix.** The font hosts are answered empty, so the page falls back to the installed families
and the assert measures what it thinks it is measuring. There is no third state left.

### 8. A frame that omits a variable the design relies on

**Symptom.** Every column head in the reference measured `text-transform: none` while the app's
measured `uppercase`, so the app looked wrong.

**Why it misled.** The delivered dashboard sets `--lt` / `--tt` / `--lw` on its own wrapper and
reads them in every micro-label. The component frame's variable block did not carry them, so the
reference rendered in sentence case with no tracking — and the diff blamed the app for the
frame's omission. A frame that leaves out a variable the design depends on is not a neutral
frame; it is a different design.

**The rule.** When a reference row looks like the app is wrong about something the app has no
opinion on, check the frame before the component.

### 9. A backslash in a probe — a check that agreed with itself

**Symptom.** A newly added row compared equal on both sides. Nothing failed; the report simply
had one more line saying the two agreed.

**Why it misled.** The probes are **template literals**, and a template literal eats escapes:
`/\s+/` written inside one arrives as `/s+/`. The affected line split an SVG's `viewBox` on
whitespace, got nothing, fell back to the default 24 — on _both_ sides — and the icon stroke
width then matched perfectly while the two sets were actually a third apart. The check added to
catch a real difference reported agreement instead.

**The fix and the assert.** Every backslash inside the probe strings is doubled, the viewBox is
split on a plain space rather than a regex, and an unparseable `viewBox` now **throws** instead of
defaulting. A default that silently produces a plausible number is the whole failure.

### 10. `sans-serif` contains `serif` — a check that could not fail

**Symptom.** None. Every `serif` row in every report said `yes`, on both sides, so it never
produced a difference.

**Why it misled.** The test was `/newsreader|georgia|serif/i` against the computed font stack.
Anything inheriting the body's `sans-serif` fallback matches. A property that cannot disagree
looks like a property that agrees. Both probes now strip the `sans-` forms first.

### 11. A probe that looks for a TAG — twelve differences, none of them a difference

**Symptom.** The confirmation dialog opened at 14 differences. Twelve of them came in two blocks
of six: `head.sub.*` with values only the reference had, `head.title.*` with values only the app
had. Every one of the six pairs was identical — 23px, 500, serif, -0.23px, the same ink.

**Why it misled.** The modal probe found the head's title with `querySelector("h1,h2,h3")`. She
titles a dialog with a styled `<span>`, so on her side the title was never found, the sub slot
took her title, and the two sides answered two different questions in adjacent rows. It now reads
the biggest type in the head on both sides — the shape, not the tag. 14 → 7.

The same run carried a smaller version of it: a head with **no** rule reported `0px rgb(36,30,22)`
against `0px rgb(227,222,210)`. A zero-width border still has a computed colour, and the two sides
inherit a different one. One probe already knew that and had the fix written inline; the other
three did not. It is a helper now (`edge`), and a border of zero width says `none`.

### 12. Whole-pixel text — a word space that is in the page and not in the picture

**Symptom.** Her plate of the assets topic read *35%schuld*, and *3items*, *26%of* on other
11.5px lines. The text carries U+0020 in every language.

**Why it misled.** Chromium here, launched as every script above launches it, draws text with
hinting on and glyphs on whole pixels. Instrument Sans's space is 0.2em, 2.3px at 11.5px, and is
drawn 2px wide; at the harness's scale of 2 the ink between "%" and "s" is then one CSS pixel,
less than between the letters of *schuld*. With `--font-render-hinting=none` (subpixel positions,
as a Mac draws) the same page gives 2.3px and 3.5px of ink (#2128). A spacing question on a plate
is measured both ways before it is called the page's.

## `NEXT_DIST_DIR` — never put it in an env file

Put it on the command line only. **Never** in `frontend/.env.local` and **never** in
`backend/.env`:

- `server.mjs` loads `.env.local` before calling `next()`, so a value there redirects the **live**
  service to a dist directory it never built.
- the frontend systemd unit loads `backend/.env`, with the same effect on the deploy build.

`next.config.js` carries the same warning next to the `distDir` line. One variable decides both
what a build _writes_ and what a server _serves_; that is what makes it useful here and dangerous
there.
