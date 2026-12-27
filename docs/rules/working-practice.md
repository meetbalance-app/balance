# Working practice — how a claim about this repo is made safe

Every line here was paid for. They are not principles; they are the shapes of mistakes this
project has actually made, written down so the next one is cheaper. Where a rule has a gate, the
gate is named — a rule that is only prose regrows.

## Measuring

- **Verify before you trace, measure before you claim.** A trace explains a mechanism you have
  already shown to exist. Reversing the order produces a confident account of something that is
  not happening.
- **Capture values before the thing that expires them.** A run's exit status, a stage's timing, a
  process's memory at the moment it died: all gone the instant the run ends. `join_stages` in
  `scripts/lib/stage_runner.sh` prints the wait status for exactly this reason — #500 and #511
  were both stuck because nobody recorded a number that existed for one second. And the runner
  lives in its own file so that the printing is asserted rather than described:
  `scripts/test_preflight_stage_status.py` runs it over two synthetic stages, one exiting 1 and
  one killed (and, since #1319, one that had nothing to measure and one that exits 66 without
  saying so), and rejects a report that cannot tell them apart — including the report this
  harness used to print.
- **A measurement directory says what it measured against, in its first sentence.** Which instance,
  which database, which branch. Not for tidiness: without it the artefacts cannot be sorted later,
  and sorting them by CONTENT is impossible — measured, not assumed. Searching the untracked measurement
  tree for one real figure from the owner's ledger returned 36 files, the top of them carrying that number
  more than 550 times, as a `viewBox` coordinate. A regex cannot tell a real amount from a synthetic
  one or from a CSS value. So 76 of 158 images now sit outside the repository permanently, not
  because they are known to hold anything private but because nothing recorded where they came from
  and stamping them now would be guessing (#685). Provenance is cheap at the moment of measuring and
  unrecoverable afterwards.
- **Say what a green run did not measure.** A gate that skips is worse than one that fails: the
  failure is loud and the skip reads as success. The preflight's `NOT RUN` ledger names every
  stage it did not run, on the green path as well as the red.
- **A SUMMARY THAT ONLY SPEAKS ON THE UNHAPPY PATH CANNOT SAY WHETHER IT WORKS.** Silence then has
  two readings — "nothing to report" and "the reporter is broken" — and the second is the one nobody
  checks. Paid for on 16 September 2026: the scheduler's new prerequisite check logged which jobs it
  had parked, behind `if parked:`. On every install with a real Enable Banking app-id the check
  raised, its own fallback answered "everything is configured", nothing was parked and therefore
  nothing was said — and a fully configured install produces exactly the same output. It shipped
  measured, on a fresh install, where the condition short-circuited past the broken half. The line
  now reads `Scheduled jobs: N armed, M parked …` every time, and a reader who knows their own
  install can see at a glance that a number is wrong.
  - The same shape, three coats: a **fallback value indistinguishable from success** (`True` for
    every prerequisite, `[]` from a model that could not predict), a **gate that prints only
    failures**, a **handler that catches broadly and returns the value the happy path returns**. In
    each the absence of a complaint is doing the work of a measurement.
  - So: print the outcome, not the exception. Counts both ways, on the happy path too. And when a
    fallback must exist, make its value one that cannot be mistaken for the real answer — or make
    the fallback itself loud (`logger.error`, which is the level the journal counts report).
- **BEING MOUNTED IS NOT BEING READY** — and the whole class is presence mistaken for readiness.
  A thing that exists, is wired, and is sitting in the right place still has to be asked whether
  the thing it depends on has happened yet. Nothing in a type, a test or a gate carries that
  question, because all three see structure and none of them sees ORDER.
  - **What it cost, 30 August 2026.** A sync component was placed inside the auth provider so it
    would have a session — and fired on mount, before the provider had one. The read came back
    `200`; every write came back `403`. So the feature half-worked in the direction that is easy
    to see and did nothing in the direction that matters, and a bare `catch` meant nobody was
    told. Every gate was green. It shipped.
  - **The generalisation is not about React.** A migration that runs before its table exists, a
    client built before its token is set, a listener attached after the event it wanted, a check
    reading an index before the file is staged — all the same shape. If B needs A to have
    _finished_, ask B how it knows, and accept "it is created after A" only when creation and
    completion are the same moment. They usually are not.
  - **The only instrument that catches it is the one that runs the finished thing.** This was
    invisible to the type checker, to 1.095 unit tests, to 78 gate stages and to CI, and took one
    request against the deployed app to find. **That is what a post-deploy measurement is for**,
    and why "the gates were green" is never the last sentence of a deploy.
- **An element you moved out of sight is still in the layout, and it still lengthens the page.**
  A printed document was taken off the screen and given `position: absolute; left: -10000px` — it
  had to keep its layout, because a chart library measuring a `display:none` container draws
  nothing. The second copy of the report vanished from view and the page went from 5.815px to
  5.758: an absolutely positioned element still expands the scrollable area of its containing
  block, so its 4.348px came back as empty scroll a reader falls into and finds nothing in.
  `position: fixed` keeps the layout and adds nothing to the height. **It was only ever visible as
  a number** — on screen the change looked complete, and the two heights are what disagreed with
  it. Measure the page after moving anything out of it, and measure the page rather than the
  tallest thing on it: a sweep for the tallest scroller reported the off-screen subtree ITSELF as
  the page height, which made a page that had genuinely shrunk read as unchanged.
- **The full gate assumes it is alone in the tree, and its output goes to a FILE.** Paid for on
  2026-08-28: a full run went red while five read-only agents were running `vitest` and `pytest`
  against the same working tree, and the three runs after it — with the tree to themselves — were
  green, 76 of 76. Which stage failed is unknown, because the run was piped through `tail -12` and
  the banner scrolled past. Two rules out of one loss, and the second is the expensive one:
  **never pipe the gate to `tail` or `grep`.** Send it to a file and read the file
  (`bash scripts/release_preflight.sh > run.log 2>&1`). The output you throw away is exactly the
  output you will need, and this is the defect #500 was filed for — arriving through the front
  door, self-inflicted.
- **Never report "green" or "exit 0".** Paste the line the gate printed about itself. An exit code
  from a wrapper — `nohup … & echo started` returns 0 immediately — describes the wrapper.
- **A STATUS THAT DOES NOT SAY WHAT HAPPENED IS CHECKED, NOT FILLED IN.** Three of these have been
  paid for here, and they are one rule wearing three coats:
  - `gh issue close --comment` on an already-closed issue **exits 0 and posts nothing**. Success
    that means "the command ran", not "the text landed".
  - a piped gate hands `&&` the exit status of the **last** stage of the pipe — `… | tail -12`
    returns `tail`'s 0 while the gate was red — so a commit went through on a failing run.
    **This is the coat that looks least like a mistake, and it was paid for twice.** The second
    time (30 Aug 2026) the pipe was added for no reason but to shorten the output —
    `bash scripts/release_preflight.sh 2>&1 | tail -60` — and the run reported **exit code 0**
    while the very lines it printed ended `[preflight] FAILED — fix the stages above.` Nothing
    about `| tail` reads as a decision; it reads as formatting. It is not: it replaces the
    answer. A gate's output goes to a **file** (`> log 2>&1; echo "EXIT=$?"`) and the file is
    read afterwards — then the exit code is the gate's and the log is complete, instead of both
    being neither. `no_piped_gate.py` refuses the pipe; since #2176 also a gate after a newline or
    a lone `&`, one in the middle of a pipe, and one behind `make`'s options (`make -j4 gate`,
    `make -C backend gate`). `gate_log_summary.py` tells a script that sends a gate to a file and
    then `tail`s that file to summarise by content; since #2176 a log named by a variable (`$LOG`,
    `${LOG}`) counts too.
  - a `502 Bad Gateway` from the git host during a merge says the **request** failed, and nothing
    about whether the merge did. `gh pr view --json state` said `OPEN`, so it was retried; had it
    said `MERGED`, a retry would have been the wrong move.
  What the three share is not that they lie. It is that their answer is about **something other
  than the thing you wanted to know** — the command, the pipe, the request — and the gap between
  the two is where an assumption goes. So: read the state afterwards, from whatever holds it. Count
  the comments. Ask the gate what it printed. Ask the server what it merged. One extra call, and it
  is the difference between a report and a guess.
- **An implicit ordering is behaviour the moment something reads it in order.** Nobody chooses
  the order of `git ls-files`, of a `readdir`, of a dict filled from a query with no `ORDER BY`,
  or of the losing side of a tie in `Array.sort` — and all four reach a screen. Four help pages
  changed which group they belonged to, not one word of any page changed, and the help's search
  started answering a query with a different article: two pages scored the same and the winner was
  whichever sat earlier in the generated corpus. Give any ranking a tiebreak the code states out
  loud, and test it by handing the same input in the opposite order and demanding the same answer.
  #514 has the sweep for the rest.
- **A gate that reads the index is blind to exactly the file you are adding.**
  `scan_secret_patterns.py` walks `git ls-files`, so a new file is invisible to it until it is
  tracked. The full preflight went green on a tree holding a file it could not see, and the same
  tree went red at the commit — no content changed between the two runs. "The gate was green"
  therefore says least about the thing most likely to be wrong: the part that is new. The pre-push
  hook is what caught it, which is the argument for the hook running the gate again at the last
  moment rather than trusting a green from earlier in the session.
- **The `grep` in an interactive session is not `grep`, and it is blind to exactly the files a
  completeness claim is about.** It is a shell function that execs the harness binary as `ugrep`
  with `-G --ignore-files --hidden -I`, and `--ignore-files` honours `.gitignore`. Measured on this
  repo with one sweep for a directory inside the ignored tree: the function returns **4** lines and
  `command grep` with the same arguments returns **8**; widen the sweep to the ignored tree itself
  and it is 4 against 13. The four it hid were the only real file references in the whole sweep —
  three of them in `frontend/harness/design/local.config.json`, which is itself ignored and which
  the design harness reads on every run. `rg` is worse (0 against 13); the shadowed `find` is not
  affected. **For any claim of completeness use
  `command grep` or `grep --no-ignore-files`, and say which you used.** The tell that you used the
  function is that its output has no `./` prefix. There is no gate and there cannot be one: the
  function exists only in the interactive shell — `sh -c`, `bash -c`, a python subprocess, both git
  hooks and all nine CI workflows get `/usr/bin/grep` — so a sweep leaves no artefact for a gate to
  inspect, and the error is not the invocation but a sentence written three turns later.
- **`command grep` is BRE, so an alternation without `-E` is a filter that cannot fail.** The
  function passes `-G`, and real GNU grep defaults to the same, so `command grep "a|b|c"` searches
  for the literal five characters and returns zero on every tree there has ever been. Two separate
  audits in one day shipped exactly that as proof that something was absent, and both conclusions
  happened to survive re-running with `-E`. The next one will not. Same family as the filter that
  can only return one answer: if a proof-of-absence returns zero on the first try, run it against a
  string you know is there before you believe it.
- **Rebuild and restart before asking anyone to look, and name the commit you deployed.**
  A review instance serves a build directory, not the working tree, so an edit that is committed,
  pushed and green is still invisible there until something rebuilds it. Twice the owner opened
  :3010, saw the previous build, and had to ask which commit it was on — and both times the answer
  was reconstructed from file timestamps afterwards, which is inference. `deploy-review.sh` builds,
  restarts, and then asks the RUNNING SERVER for its build id: a restart that did not take (the old
  process still holding the port, the new one exiting on EADDRINUSE) fails there instead of in
  somebody's browser. Every report that asks for a look names the commit the instance is serving.
- **Measure alignment with a classic scrollbar, or you are measuring the friendlier of two
  worlds.** Headless Chromium and macOS draw OVERLAY scrollbars, which take no layout space;
  Windows, Linux and macOS with "always show" draw classic ones, which take 15-17px out of the
  scroll container. A brand bar outside the scroller and a page column inside it then centre in two
  different widths, and the page sits half a scrollbar left of the bar. The owner saw 8px; four
  rounds of pixel measurement here reported 0.00px; both were right. `harness/design/scrollbar.mjs`
  reproduces the layout effect (no Chromium flag on this box brings the widget back) and
  `check-column-alignment.mjs` asserts the two columns agree in BOTH conditions.
- **Applied is not merged.** A patch that runs on your tree has proved something about your tree.
  Until it is committed and merged, the repository does not have it.
- **A selector that matches nothing measures something else, in silence.** A tab comparison ran
  `[role=tablist] button, nav button` against controls that carry neither, so `count()` was 0, the
  click never happened, and four "tabs" were the same tab measured four times — reported as
  agreement between them. The failure has no error and no empty result: it returns a full, plausible
  reading of the wrong surface. So assert that you arrived: a heading, a route, a count that differs
  between the two states. If the two things you are comparing produce byte-identical readings,
  suspect the navigation before you believe the agreement.
- **A measurement against the wrong build is not a measurement.** The reports export was measured
  twice against code that did not contain the fix — once because `REPORT_PDF_RENDER_URL` is empty
  by default and the renderer then drives `127.0.0.1:3000`, the LIVE frontend, from a review backend
  on :8010; once because the review frontend had been restarted without
  `PLAYWRIGHT_BROWSERS_PATH`, so Chromium was missing and every export 500'd in 89ms. Both readings
  looked like findings about the fix. Name the build under test before the number: which commit,
  which port, and which process actually serves the code path you are exercising — a stack has more
  than one, and the default target is rarely the one you just built.

## A mistake that repeats is in the operation, not the attention

**When the same error comes back four times at the same operation, stop trying harder and change
the operation.** Care does not accumulate. An operation that makes a mistake easy will keep
producing it at whatever rate your attention happens to run that day, and each repetition costs
more than the last because you also have to undo the previous repair.

THE CASE. Four times in one day a comment written inside a template literal contained a backtick —
the natural way to quote an identifier in prose — which closes the string. The failure surfaces as
a parse error a hundred lines from the edit. Twice it was "fixed" by stripping every backtick in
range, and the second of those also removed the literal's own opening delimiter and broke the
module a different way.

The instinct was to add a gate. That gate could not fire: a stray backtick is a **parse** error, so
the module never loads and no runtime assertion is ever reached. `tsc` already reports it in
seconds — detection was never the problem. **The problem was the operation**: writing multi-line
prose into a template literal through a shell heredoc, where the delimiter is invisible until the
compiler complains.

WHAT CHANGED, and it is the shape of the answer generally:

- **Use the file tools for prose edits, not a shell heredoc.** The heredoc adds a second layer of
  quoting to reason about, on top of the literal's own.
- **Do not quote identifiers with backticks inside a template literal.** Name them plainly. The
  comment loses nothing and cannot close the string.
- **When a gate you are about to write cannot fail, that is information about the failure mode**,
  not a reason to write it anyway. Ask what already detects it — here, the type-checker — and fix
  how you respond to that instead.

## A condition that hits nothing is as broken as one that hits everything

**And it looks better, because discarding nothing reads as careful.** A filter that fires on every
row announces itself: the results are absurd and somebody notices. A filter that fires on no row
produces a clean run, an empty change set and a sentence like "measured against three databases,
nothing was affected" — which is indistinguishable from a correct, conservative rule right up
until you check the case it was written for.

Measured on 30 August 2026 (#750). A migration was to clear eight monthly budgets that migration
001 seeds and no reader ever chose. The first version tested each row on three signals — the amount
is still the seeded amount, the row was never updated, no envelope posting exists — and cleared
**zero rows on all three databases it was run against, including a virgin one where it should have
cleared all eight**. The two supporting signals turned out to measure nothing at all:

- **`updated_at` is already later than `created_at` on 29 of 30 categories in a database created
  seconds earlier.** The later migrations rewrite those rows during the first upgrade to head, so
  "this row was edited" is true from birth.
- **A database with zero transactions carries 16 envelope postings**, and on both real databases
  inspected every posting was `source_type` `system` or `month_close`. Not one made by a person, so
  "money was allocated against this budget" was never being asked.

That is the surface lesson, and it is the same shape as [filter dat slaagt is fout
filter](#assertions-that-cannot-fail): when every value you find passes its own test, suspect the
test.

**The deeper form is the useful one: it was testing per ROW what can only be answered per
INSTALL.** "Still 400" and "chose 400" are the same row — there is no evidence inside it that
separates a default from a decision, and no third signal was going to appear. The answerable
question is one level up: _has this reader ever expressed a budget of their own?_ A ceiling that
differs from its seeded amount, or a ceiling on a category that was never seeded, is proof of an
opinion — and then every ceiling stays, including the ones still at their default, because somebody
who budgets has adopted the set they budget within.

That predicate separates all four databases correctly on the first run: fresh and day-one clear all
eight, the synthetic demo and a real install clear none. Same three databases, same afternoon; the
only thing that changed was the level the question was asked at.

**So when a condition comes back empty, do not read it as caution. Ask which of these it is:**

1. the condition is right and the case genuinely does not occur — then say so with the case that
   _would_ have fired, and show it firing;
2. a signal in it measures nothing — check each one alone against a case whose answer you know;
3. the question is being asked at the wrong level — the evidence needed to answer it does not exist
   in the unit being tested.

The third is the one that hides, because each individual signal looks sound.

## Software that creates records nobody asked for

**This is not a tidiness problem and it must not be filed as one.** The owner, 2 September 2026:
_"Niet 'er stonden te veel sjablonen' maar: de app maakte er zevenenveertig en niet één ervan was
van mij."_

**What was measured.** The report builder's shelf held **47 saved reports, 44 of them sharing six
names**, created between 31 August and 2 September. Not one had been saved by a person. Opening one
of Balance's fourteen shipped templates and typing a single character forked a local draft, and 800
ms later the autosave POSTed that draft as a new report — once per session, for as long as anybody
used the builder.

**The distinction that matters, and it is one word.** Autosave that **updates** is a promise worth
keeping: her section 19 says there is no moment at which work can be lost, and a report that EXISTS
should never fall behind what is on screen. Autosave that **creates** is a different act wearing the
same name. It answers a question nobody asked — _should this exist?_ — and it answers yes, silently,
on a timer. The first is a safety net; the second is the app forming opinions about the reader's
library.

**Why "just clean it up" is the wrong response.** Deleting the 47 leaves the mechanism that made
them. What the reader loses is not disk space but the ability to trust the list: a shelf that mixes
things you chose with things that appeared cannot be read at a glance, and every count on it —
`Sjablonen · 14`, `n blokken · m pagina's` — is a count of a set nobody curated. The repair is that
bringing a record into existence is one act by the reader; clearing the litter is the consequence,
not the fix.

**The general test, and it is cheap.** For every write the app performs, ask: _which gesture asked
for this?_ If the answer names a timer, an effect, or a mount, it is an update or it is a defect.
There is no third case.

**Sweeping for others, and how to know the sweep works.** The sweep walks every create-shaped
mutation (`useCreate…`, `useAdd…`) and asks whether its call is reachable from a `useEffect`,
a timer, or a function handed to a hook that owns one. It reported **zero** on the first two runs and
both zeros were worthless: the first because the detector required `method: "POST"` in the hook
body and the verb lives in `lib/api.ts`, the second because the indirection crosses a FILE — the
studio handed `persistActiveTemplate` to `useReportAutosave`, and the timer was in that hook. It
was pointed at the file as it stood BEFORE the repair, and not trusted until it flagged the
known case at the right line; only then was it run over the tree. **A sweep that has not found something it was known to
contain has not been run.**

---

## A repair that lands next to the thing it was for

**Check that the fix fires in the case the finding came from — not in a case of the same shape.**
A repair aimed one step to the side of the defect looks exactly like a repair: the code is right,
the reasoning is right, the tests pass, and the original failure is untouched.

**Measured on 2 September 2026.** The E2E stage went red because Playwright takes half the
machine's cores and the box has twenty, so nine browsers drove one uvicorn over one SQLite file.
The finding was correct and the number was measured twice. The fix was `workers: CI ? 4 :
undefined` — and `scripts/release_preflight.sh` **sets no `CI`**. So the gate, the only run that had
ever been red, went on taking half the cores; the condition guarded the one environment that was
never the problem. It shipped, it read as careful ("local runs keep the default, where the
developer chooses"), and it was found a day later only because the owner asked for the same
measurement again.

**Why the shape is worth a name.** Every ingredient of a good repair was present — a real defect, a
real measurement, a plausible boundary — and the boundary was drawn around a DIFFERENT population
than the one the evidence came from. The tell is available for free and takes one line: _name the
run that failed, and check that the new code path covers it._ Here that is `does the gate set CI?`,
answerable with one grep.

**It is the same error one level down as [a condition that hits
nothing](#a-condition-that-hits-nothing-is-as-broken-as-one-that-hits-everything).** That section is
about a filter whose signals measure nothing; this is about a filter whose signals are fine and
whose SCOPE excludes the case. Both produce a clean run. Both are caught by the same question:
which concrete, already-observed instance does this fire on?

**The same week produced two more of it,** which is why it is here rather than in a commit message:
a drilldown gate written into the printed document while the CANVAS was the surface a reader
actually clicks, and a screenshot harness whose blank-page check was added after it had already
handed back five blank pages. In all three the repair was correct and aimed just past the target.

---

## Test the instrument before you trust it

**Check the tool against something whose answer you already know, before you believe what it tells
you about something you don't.** A measuring instrument is itself an artefact: it can be wrong in
exactly the ways the thing it measures can be wrong, and when it is, it does not fail — it answers
confidently. Five times in one morning a measurement reversed a conclusion that had already been
written down, and in every case the rescue was the same move.

- **A test that cannot be true here.** `git merge-base --is-ancestor <branch> main` answers "is
  this branch merged" — everywhere except a repository that squash-merges, which this one does. A
  squash writes a NEW commit, so a merged branch never becomes an ancestor of `main` and the test
  answers "not merged" for every branch that ever landed. Measured 3 September 2026: it reported
  **180 unmerged branches**, including one merged twenty minutes earlier. GitHub's own record of
  merged pull requests put the real number at **38**, and 26 of those turned out to be orphans of a
  history reset — they have no merge base with `main` at all. The instrument was not noisy or
  flaky; it was answering a question this repository cannot ask it. **Before trusting a git
  predicate, check it against one case whose answer you already know** — here, the PR merged
  minutes before.
- **A selector that matched nothing** reported four tabs in agreement. They were one tab measured
  four times, because the aria-label was the English one and the app was running in Dutch.
- **An assertion that could not fail** passed a deliberately absurd bound: fixture categories named
  `Parent 1` fused with their figures, `"Parent 1"` + `"12%"` parsed as 112, and six rows summed to 1116.
- **A probe too simple to reproduce the defect** cleared a font mechanism twice. It tested the face
  in isolation, where nothing shadows it; the real page inlines 149 KB of app CSS, and only there
  does the failure appear. The same probe, without that CSS, showed no difference at all between
  the broken and the fixed pipeline.
- **And the sharpest: a gate whose own reader was wrong.** A check written to open the exported PDF
  reported "no fonts embedded" and "no text" about documents full of both. It looked for
  `/BaseFont`, which Chromium's writer never emits here — those reports carry ten `/FontName`
  entries and not one `/BaseFont` — and it counted only `(literal) Tj`, while every subset font in
  them uses Identity-H and shows text as `<hex> Tj`.

- **And a scan that could not see through a helper.** An `ast` walk over the report planner
  reported that only 2 of 7 transaction datasources excluded duplicates, contradicting an earlier
  measurement that said all of them did. The scan read each function's own body; five of the seven
  get the clause from `_grouped_transaction_dataset`, a shared helper whose text is not in theirs.
  The scan was not lying — it was answering a narrower question than the one asked, which is the
  same failure as a selector that matches nothing, one level up. The tell was that it disagreed
  with a measurement already on record: **when a new instrument contradicts an old reading, suspect
  the instrument first.**

- **And a hand count that confirmed what a measurement refutes.** Asked how often a model column
  had shipped without a migration, a walk of the git history answered "6 of 6 commits paired a
  migration" — reassuring, and wrong. Building the schema both ways and diffing it found **ten**
  live disagreements the walk could not see: three column types and seven indexes that exist in
  the migrations and in no model. The count was not careless; it was answering a question about
  _commits_ while the question was about _schemas_, and those are only the same thing when nobody
  edits a model without touching a migration file — which is the very thing being asked. **A
  manual check that confirms what a measurement refutes is itself the finding**, and the direction
  matters: a hand count almost never reports a problem it cannot see, so its silence is worth
  nothing until something has measured the same thing a second way.

- **And a screenshot flag that changed what it photographed.** Chasing a shelf that "looked
  broken", `page.screenshot({ fullPage: true })` came back with the rail's rows standing on no card
  at all and at roughly a TENTH of the contrast of the same rows in the same run photographed with
  `clip`. The sentence "the shelf has lost its card" was already half-written. `fullPage` resizes
  the viewport to the document and re-lays-out the page to take the picture, so a sticky ancestor,
  a `100vh` box and any `backdrop-filter` are all photographed in a state no reader is ever in —
  and a translucent panel over a suddenly-4.000px-tall ground loses exactly the contrast that went
  missing. Four times in one block a picture from that flag disagreed with the running screen, and
  each time the screen was right. **Photograph the element (`locator.screenshot()`), or clip to the
  viewport; use `fullPage` only for a document you actually intend to see as one long strip** — and
  when a picture shows a defect, reproduce it on the running page before writing it down.

**A gate that has not tested its own reader gives the wrong reassurance**, and it gives it in the
most expensive direction: green. The fourth case was written specifically to catch defects nothing
else could see, so nothing else would have caught it being wrong. It was validated against
`pdffonts` and `pdftotext` — two tools whose answers were already known for those exact files —
before a single claim was made with it.

WHAT THIS COSTS AND WHY IT IS WORTH IT: one extra measurement, on an input where the answer is not
in question. If the instrument disagrees with a known answer, you have found a defect in the
instrument for the price of a minute. If it agrees, every later reading is worth something.
**Never introduce a new way of measuring and a new finding in the same step** — you will not be
able to tell which of the two is wrong.

**A JUDGING PASS IS AN INSTRUMENT TOO, and it is the one that reads as authoritative.** A script
that miscounts looks like a script; a model that reads 192 translations and returns "wrong" reads
like a verdict. On 30 August 2026 one was asked whether each translation had taken this app's sense
of an ambiguous word. It flagged **16 pairs. Eight of them were its own error** — half the finding:
`settings.theme.light` really is the light THEME, and `reports.builderUi.archiveShare` really is
the verb (a Send button, `report-archive-vault.tsx:333`). Both were "wrong" only against a sense
sheet that did not apply to those two keys. The eight that survived were real, one of them badly so
— the copilot said _Anstehende Gesetzesvorlagen_ where a reader's standing charges belong.

So: **open the cited key in the app before you count it.** The rate is not the finding; the
verified subset is. And say both numbers — "16 flagged, 8 confirmed" carries the instrument's own
error rate, where "16 wrong" hides it and inflates everything built on top.

**AN INSTRUCTION THAT REPAIRS A CLASS CAN CREATE A NEW ONE, and the only way to see it is to read
the output.** This is the sharper half, and it was paid for the same day the rule above was
written.

Two words were mistranslated in every locale — `post` as a social-media post, `dark` as a colour
theme. The fix was general and correct: a clause in the translator's system prompt, the same shape
the file already used twice. It worked. Two words later the same mechanism produced the opposite
defect: the clause protecting the PRODUCT NAME met `accountsPanel.balanceAsOf` ("Balance date"),
where the capital is only sentence case, and returned the product in **all twenty locales** —
_Дата на Balance_, _Fecha de Balance_, _Balance-Datum_. A generalisation cannot tell which side of
its own boundary a new string falls on, and the boundary is invisible until something crosses it.

What follows from that is a habit, not a caution:

- **Read the output of a fix in the same pass that applies it**, over every locale, file or row it
  touched — not the subset you were already looking at. The four measured defects were checked and
  correct; the twenty-locale regression was three keys away and would have shipped.
- **A repair is a change, so it needs its own measurement.** "The instruction fixed the thing I
  measured" is not the same claim as "the instruction is right", and only the second is worth
  acting on.
- **The wider the fix, the smaller the sample that justifies it.** A one-string edit can be checked
  by looking at that string. A rule applied to 3.249 keys cannot, so the honest move is to apply it
  narrowly — here, to the eleven keys actually carrying the word — and say so.

A third one landed in the same file on the same day and is worth naming because it does NOT
reproduce: German came back with a typo on one compound (`Nettoegebnis`, then `Netterergebnis` on
the retry). Re-rolling did not fix it; one word was set by hand. **A machine translator has a
failure mode that retrying does not clear**, and a pipeline with no place for a hand correction has
nowhere to put that.

## A measurement wider than the rule it tests reports a defect that is not there

- **And it is harder to see than one that looks too narrow, because the answer is alarming rather
  than reassuring.** Everything else in this file is a check that measured the WRONG thing and went
  green. This is a check that measured MORE than its subject and went red — and a red answer is
  believed, written into an issue, and reasoned from.
- **The case.** The PDF pipeline reports on itself: which faces are loaded, and what face the
  elements that matter resolve to. It said `amount="Instrument Sans PDF"`, and that sentence became
  a line in #660 reading "the amounts do not even resolve to the serif". The CSS rule names `.num`
  and `.font-amount`. The report measured `".num, .font-amount, .tabular"`. `.tabular` is a
  digit-width class the rule never named, so the first bare `.tabular` element in document order
  answered a question about a set the rule was never asked to cover. **The amounts had always
  resolved to the serif.** Two days of an issue described an app defect that was an instrument
  defect.
- **THE PUREST FORM: the subject of the question contains the thing it is deciding about, so the
  answer can only be yes.** An apply-script was about to delete a fold, and the check beside it
  asked whether `measuredBalance` — the helper that fold was the only user of — was still needed
  afterwards. It looked for the name anywhere in the remaining source and reported OK. The name was
  there: **in the import line the check existed to decide the fate of.** The script ran, the
  type-check refused an unread import, and the whole thing stopped one step before committing. The
  repair is one word in the question — count uses OUTSIDE the declaration, not in the file — and
  the tell is that a check about a symbol must exclude the place the symbol is declared, the way a
  check about a rule must not measure a wider set than the rule.
- **THE SHARPEST FORM IS NOT A SELECTOR AT ALL: the instrument's OWN ENVIRONMENT answered a
  question about the product.** A harness measured what the browser calls a downloaded report and
  read back `download` — no name at all — so a report went to the owner saying the export loses its
  filename, alongside two real naming defects it sat comfortably among. The app was correct: it sets
  `Balance — <report> — <from>–<to>.pdf` on the anchor and Chromium honours it. The measuring box
  ran with `LANG=C`, and in a POSIX locale Chromium drops every non-ASCII filename to its fallback.
  Five probe names, one per character class, settled it in one command: with `LANG=C.UTF-8` an em
  dash, an en dash, an accented letter and a euro sign all survive; with `LANG=C` all five become
  `download`.
  **The tell that would have caught it earlier:** the defect was reported as a property of the
  PRODUCT, but every observation of it came from one machine, in one locale, through one API
  (`suggestedFilename`) that is a browser's opinion rather than a file on disk. A claim about the
  product needs one observation that does not pass through the instrument's own settings — here,
  reading the `download` attribute the app actually sets, which took one line. It is the same shape
  as the `.tabular` case one level up: not the selector but the ROOM the selector was read in.
- **THE FOURTH CASE IS THE FIRST WHERE THE WIDTH WOULD HAVE MADE THE GATE UNUSABLE RATHER THAN
  ALARMING**, and that is a worse outcome than a wrong issue. A new hygiene check swept every
  tracked file for a missing or doubled final newline and reported **84**. The hook it was built to
  mirror carries `types: [text]`, so 62 of those were fonts, icons, screenshots and a gzip — files
  the hook never looks at. The three earlier cases each produced a false SENTENCE somebody had to
  walk back. This one would have produced a permanently red stage whose output was three-quarters
  noise, and the response to that is not a correction, it is a `--skip`. **A gate that cries wolf
  gets ignored** (CLAUDE.md), so a check that mirrors another tool must mirror that tool's FILE SET
  before it mirrors its rule — the scope is part of the rule, and it is the half nobody copies.

- **A MARKER ON A COMPOUND CLAIM IS COARSER THAN THE CLAIM, and it is read as if it were not.** A
  sweep recorded 135 invariants, each stating what holds it, and marked a heading `GEEN POORT`
  whenever ANY part of that entry was uncovered. The headline written from the markers said "70 of
  135 are held by nothing". Counted properly, when the first gates were being written: **36 were
  held by nothing**, 27 had a gate that proved part of the claim and named its own gap in the entry
  text, and **5 carried the marker with no gap at all** — their own line named a test covering the
  whole thing. The number handed over was nearly double the real one, and it was the alarming
  direction again.
  **The tell:** the marker was a boolean on a heading, and the thing it summarised was a paragraph.
  A summary that collapses a paragraph to a flag can only be right when the paragraph has one claim
  in it. Where an entry can be _partly_ held, the flag needs a third value, and the count needs to
  say which of the three it is counting. **And the flag was never re-derived from the entries** —
  it was set once, by hand, while writing each entry; nothing compared the two afterwards, so five
  disagreements sat there unseen.
- **The tell is the one to learn:** a measurement and the rule it reports on are two lists, and two
  lists drift. Hand ONE list to both — the selector that applies the rule and the selector that
  measures it — so they cannot differ. Where that is impossible, the report says which set it
  looked at, in the output, beside the verdict.
- **And when the extra members are real, count them rather than arguing from an example.** Those 92
  `.tabular` elements outside the serif rule are not a defect; they are a question about a ruling,
  and a number is what a ruling can be made about.

## A test for the absence of something needs a twin for its presence

- **On its own it proves nothing was broken about something that was not there.** "No `salary_delay`
  insight is returned" passes just as well when the endpoint returns an empty list, when the seed
  never landed, when a fixture threw and was swallowed, or when the analyzer was deleted. Every one
  of those is a green run reporting a repair that did not happen.
- **So the twin runs in the SAME harness, on the same date, over the same shape — changed in the one
  way that should make the thing appear.** The salary observation reads the pay day from history
  (#130): one test seeds a salary landing on the 28th and asserts nothing is reported late on the
  31st; its twin seeds the identical shape on the 25th and asserts the observation still speaks,
  with the working-day count it should have. If the second ever goes quiet, the first is measuring
  the harness rather than the rule.
- **The twin also tells you which of the two failed when a change lands.** Absence-only red says
  "something appeared"; absence-plus-presence red says whether the rule moved or the harness did.
- **Where the presence case cannot be built, say so in the test rather than leaving the absence
  alone.** A one-sided assertion with a sentence explaining why the other side is unreachable is a
  known limit; the same assertion without one reads as a proof.

## A defect you write down without measuring becomes an order to someone who cannot refute it

**Every row in a defect register carries its measurement, or it does not belong there.**

A register of known defects reads as work waiting to be done. Nobody re-derives it — that is the
point of writing it down — so a row lands on whoever picks it up as an instruction, complete with a
file and a line number they will trust over their own reading. If the row was never measured, the
person who acts on it cannot tell: they find nothing at the line, assume the code moved, go looking,
and either waste the afternoon or "fix" something that was never broken.

The measured case (2026-08-29). `design-system.md`'s "Known defects, not yet fixed" table carried
two rows that described nothing:

- one named a class as undefined and used, at a line number **that was wrong on the day the row was
  written** — it was 50 lines off — and the usage itself was removed two weeks later;
- the other, `warning` is not a token, **was never true at all**. At the very commit that wrote the
  row, the only occurrence in the tree was inside a test asserting the class is _not_ used. The row
  was written from a plausible pattern rather than from a grep.

Both rows sat between struck-through rows that had been closed properly, which is what made them
read as live.

- **Write the command that found it, or write the file and the line you actually opened.** "Used at
  `x.tsx:198`" is a claim; `grep -rn` and a count is a measurement. The difference costs one line
  in the register and saves the next reader an afternoon.
- **The same rule for the numbers.** A register that says "used 3×" and means one is not slightly
  wrong; it changes whether the row is worth doing at all.
- **Re-measure before you act, and strike the row if it is gone.** The table's own convention —
  strike through, keep the row — is right: a defect that turned out never to have existed is worth
  more as a record than as a deletion, because it says something about how it got written.
- **This is the register form of a plan being read as state** (below): both are documents that
  describe a moment and are read as if they described now. A defect register is worse, because it
  reads as an obligation.

## A plan says what would happen, never what did

**For a claim about the current state, read the code or the history. Never the plan.**

A planning document is written before the work and frozen at that moment. Its "not built" column is
a snapshot of the day it was made, and it does not update itself when somebody builds the thing. Six
weeks later it reads exactly like a status report, and that is the trap: it has the shape of a
finding and the age of a wish.

The measured case (29 August). Asked how much of the report builder was left, I answered from a
plan file kept outside the repository, which lists "the loop" as not started. The loop was built
on **26 August, in five steps, in about 3.5 hours** (`e638bd27`), and I had reviewed some of it
myself. One `git log --grep` would have settled it; so would opening
`report-builder-studio.tsx` and seeing `planResolution` / `mergeResolved`. The owner corrected me
from memory.

- **The tell is the tense.** "There is no X", "nothing does X", "X is not built" is a claim about
  NOW made by a document that only knows THEN. Every such sentence in a plan needs re-measuring
  before it is repeated, and the older the plan, the more of them will have rotted.
- **The same applies to a plan's numbers.** The cost table in that document priced the loop at
  20–28 engineer-days against the 3.5 hours it took, and its total at 100–133 days against a
  measured 10–13 blocks of actual throughput — a factor of twenty, twice, in one table. See
  "Estimates" below: an estimate is tested against how long comparable work here actually took.
- **A plan is still worth keeping for its LIST and its ORDER.** What is broken and what to do first
  are the expensive parts to work out, and they age far better than the state or the days. Say that
  at the top of the document rather than deleting it.
- **When a plan is found to be stale, mark it where it will be read** — a banner at the top and a
  strike through the specific claim, with today's measurement beside it. A refuted number that is
  merely known to be wrong is still quoted a month later by whoever opens the file next.

## A test that goes red because the surface changed is a test about the surface that changed

**Do not move it to a surface where it still passes.** It will go green there, and it will be
guarding the thing that did not move — while the thing that did move has nothing on it at all.

The measured case (#726, 28 August). The printed report stopped drawing a sankey and started
drawing her money-flow shape. `report-print-sankey.test.tsx` went red, because the surface it was
written for no longer existed on paper. It was re-pointed at the canvas, where the sankey is still
drawn and where the assertion still held — a defensible sentence was even written into its
docstring saying so. The full gate then passed 76 of 76 stages over a printed page carrying four
separate wrong numbers, and an adversarial read found them a day later. The one test that had ever
reached that shape had been quietly pointed somewhere else, and nothing had replaced it.

- **The red is the useful part.** It is the only signal that a surface changed enough to invalidate
  what was known about it, and moving the test is how you spend that signal without collecting it.
- **The rule is not "never move a test".** Re-pointing it at the canvas was right: the canvas still
  draws a sankey and that rule still has to hold there. What was wrong is that the move was the
  WHOLE response. A moved test leaves a hole exactly the size of the surface it left.
- **So the move is only half, and the other half ships in the same commit** — a test that renders
  the new surface and asserts the same class of claim about it. If that half is not written, the
  change is not finished, whatever the gate says.
- **Ask it out loud before moving anything: after this move, what renders the thing I just built?**
  If the answer is "nothing", stop. It is the same question as _"a gate prints what it does not
  cover"_, asked one file at a time.
- **The sharper form: green got cheaper, not truer.** A gate whose count goes up while the surface
  it covers goes down is reporting its own scope, not the code. That is the failure this whole file
  is about, and here it was self-inflicted, twelve hours after the same lesson had been written
  down for someone else's code.

## Assertions that cannot fail

The recurring defect in this codebase is _structure taken as evidence for substance_. Each of
these passed for months:

- **An assertion about an element's existence says nothing about its content.**
  `expect(table).toHaveCount(1)` is true the moment the header renders, with no rows beneath it.
- **A test that asserts a value on the model proves nothing about the way out.** The write path is
  tested; the read path is not. `test_manual_card_repayments.py:263` asserted
  `savings.balance_source == "transfers"` on the ORM object — correct, and green, while
  `GET /api/v1/accounts` answered **500 for the whole list** as soon as one row carried that value:
  the read model listed four values and the app writes five (#631). Note what the shape costs. A
  response model validates every element, so one unreadable row poisons the entire list, and a
  per-row test would still have passed. This is the #597/#608 family — two sides that must agree
  with nothing comparing them — but here the disagreement is not a wrong number on a screen, it is
  an endpoint that stops answering. **Assert through the endpoint, over a list, with one row per
  value the code can write** — and gather that set from the writers, never from the schema, or the
  test agrees with itself. Better still, add the comparison the family is missing: a plain
  assertion that the written set is a subset of the admitted one fails the day a sixth value is
  introduced, rather than the day a reader first stores one.
- **A defensive comment describes a class, not the case in front of you.** When you write down why
  a guard is needed, that sentence is a search term: go and find where the same defence is missing,
  in the same commit. `TransactionRead` carries both the treatment and the reason — _"re-declaring
  the write-side max_length here would make reading that row raise ValidationError, and one such
  row 500s every listing page it lands on"_ — and three models never got it: `AccountRead.currency`,
  `AccountRead.name`, `RuleRead.pattern`. The last one is the sharpest: the same class sheds
  `priority`'s numeric bound, with the reason written beside it, and leaves the string bound
  standing one field away. This was never "we did not know" — it was **"we applied it once"**, and
  the distance between those two is a sweep nobody ran. A reason worth writing down is worth
  grepping for.
- **A filter that can only return one answer is not a filter.** `gitleaks … | grep -q "leaks
found"` matches gitleaks' own **"no leaks found"**, so it reports every clean scan as a leak.
  Read the exit code or the report, never the log line. Its mirror: if every value you find passes
  its own test, you are testing the wrong thing.
- **A gate that goes red for the absence of a test is a gate you learn to ignore.** Running one
  check on its own with `vitest run --exclude '' <file>` did not clear the base config's exclusion:
  it matched nothing, printed **"No test files found"** and exited 1. CI would have been red — for
  the right file, at the right moment, with a message about the wrong thing entirely. A failure
  that does not describe the product trains everyone to read past it, and the next real failure
  arrives in a channel nobody watches. Make the runner name what it ran (its own config, its own
  include), and treat "zero tests selected" as a defect in the harness rather than a result.
- **Read a value from the element that carries it, never from text standing next to it.** This one
  is a gate inside the measuring tool, which is the worst place for one. A donut-legend test read
  `li.textContent` with `/(\d{1,3})\s*%/` against fixture categories named `Parent 0` … `Parent 8`:
  the name's trailing digit fused with the figure, `"Parent 1"` + `"12%"` parsed as **112**, and six
  rows summed to 1116. The threshold had been set deliberately high to catch nonsense, and 1116 sailed
  past it — the test passed a bound written to be impossible. Nothing was wrong with the component,
  the assertion or the threshold; the number never came from where it was read. The percentage lives
  in its own `<span>`; read that, and anchor the pattern (`/^(\d{1,3})\s*%$/`) so a partial match
  cannot pass for a whole one. **When a value can only be recovered by cutting a string apart, the
  cut is the assertion** — and it is untested. The general form: a deliberately absurd bound proves
  nothing about a parser that can manufacture absurd values.
- **A matcher that lets everything through is a broken matcher, not a clean codebase.** A
  100% pass rate is a finding about the matcher first. A `{card} {action}` template compiled to
  `^.+ .+$` matches every string there is.
- **A test that does not check its own input reassures you on the day it measured nothing.**
  Five silent seed failures — a 403, a unique-constraint 409, a rename with no budget, a
  subcategory the backend refuses, a table header rendered before its body — each produced a
  green run over an empty page. Assert the seed, then measure.
- **Writing a file without reading it first is the same mistake as classifying on the shape.** Both
  assume what is there instead of measuring it. `src/lib/money-input.ts` was created for #574 — and
  it already existed, holding the two helpers that had protected the account-balance fields for a
  month. The type-check caught it within a minute, which is luck rather than process: nothing
  between the intention and the write asked the question. Read the target before you write it, and
  when a name feels obvious enough not to check, that is the moment it is already taken.
- **A condition that compares an amount has to establish first that there IS one.** `NaN !== 0` is
  **true**, so a caveat gated on "this account holds money" fired on an account whose balance
  nobody ever stated — `measuredBalance` returns NaN for `balance_source: "absent"`, where the
  column holds a placeholder rather than a figure. `Number.isFinite` comes before every comparison
  on a money path, never after. Its family: NaN survives `sum()` and every `!==`, and dies only at
  `max()` and at `Math.min(...)`, which is why one unmeasured value can drag an axis to zero while
  another slips through a guard untouched.
- **A test that reads git history fails on CI when the clone is one commit deep.** The backend
  job checked out at depth 1 until #705 (`fetch-depth: 0` now; `gh` is still not authenticated
  there), so `git show <old-sha>:…` answered nothing and a loop over real data checks nothing —
  one shape fails for a reason that is not a defect, the other passes for a reason that is not a
  measurement. Split them: what the code DOES gets fixtures and always runs; the claim that those
  fixtures match a real commit is its own test, which skips out loud when the history is not there.
  Count what you actually measured, and skip at zero rather than passing.
- **A negative test anchored on the case that would pass anyway measures nothing.** The gate for
  #582 fires when a plural drifts from its singular past a threshold. Its "stays quiet" test was
  anchored on a commit where the pair grew _more_ alike — so it passed with the threshold set to
  zero, and the assertion was never about the threshold at all. The mutation is what exposed it:
  move the constant and see which assertions go red. A negative test must be anchored on the
  nearest case that does NOT trip, not on a comfortable one; if no setting of the constant turns
  it red, it is measuring the constant's existence.
- **A filter that is ON by default hands a forgetful test an empty answer that reads as a
  measurement.** `GET /transactions` defaults `exclude_internal=true`, so a test seeding two legs
  of an internal transfer and not passing `exclude_internal=false` gets zero rows — and zero rows
  reads as _"the field is not filled"_ rather than _"the rows are not there"_. Same class as the
  filter that can only return one answer: the instrument answered, and the answer was about the
  instrument. Read the endpoint's defaults before seeding, and assert the row count before
  asserting anything about a row.
- **A gate that keeps calling a settled question open teaches the reader to distrust its other
  claims.** `check-micro-label.mjs` carried a deferred list of six sites and a header saying they
  waited on the designer, with three questions written out as unanswered. She had answered all
  three; five of the six were fixed in the same pass, and the header still said otherwise — so the
  one entry that genuinely remained was described by a reason that was no longer true. The prose in
  a gate is not decoration: it is the part a reader believes when the exit code says nothing. Same
  family as the help marker that sat on a paragraph which was already false — a marker and a
  deferred entry are both a claim about the world, and both go stale silently. When an answer
  arrives, the gate's own words change in the same commit as the code.
- **As long as a gate accepts a reason in prose, it tests that something is written and never that
  it is true.** `check_precommit_parity.py` records each pre-commit hook as covered by a preflight
  stage or as deliberately uncovered _with a justification_, and the justification is free text it
  reads past. `end-of-file-fixer` carried _"prettier and ruff impose this on the paths that
  matter"_: prettier never touches `.py`, `ruff format` is not run in this repo, and `W391` sits in
  a rule group this project does not select. So the gate was green over twelve committed files the
  hook itself rejects — seven of them on the STOP list, where a refused commit stops an apply script
  halfway. The list-to-list half was mechanical and held; the drift moved into the sentence beside
  it. When a gate's entry needs a reason, the reason has to name something a later run can check —
  a stage id, a rule code, a path glob — or the entry is an opinion with a green tick on it.
  **AND AN UNCOVERED RULE DOES NOT STAND STILL, which is the argument for fixing one rather than
  documenting it.** When #598 was finally worked, the twelve were **twenty-two**, plus one file with
  trailing whitespace and fifteen carrying a shebang the shell cannot run — 38 across three
  families, on a tree whose full gate was green. Twelve is a defect; twenty-two is the same defect
  plus proof that nothing was holding the line. Closed by `check_file_hygiene.py`, which is itself
  gated by `test_file_hygiene.py` — the entry it replaced failed because it asserted something no
  run could check, and shipping its replacement unproven would have repeated that one level up.
- **THE SAME DEFECT POINTS BOTH WAYS, and the direction decides who notices.** The parity entry
  above is a gate that ACCEPTED on a false sentence and went green. Its mirror is a gate that
  REFUSED on a false basis: the ruff pre-commit hook sat pinned at `v0.7.4` while the project ran
  `0.16.3`, so it enforced `UP038` — a rule newer ruff no longer has — and blocked a commit over
  four lines the project's own `ruff check` passes. Same class, and the asymmetry is the lesson: the
  refusing one was found within the hour because it stopped somebody, and the accepting one sat for
  months because a green tick asks nothing of anybody. **Whenever two tools are supposed to agree,
  compare their VERSIONS and their SCOPES before you believe either about the code** — the
  pre-commit rev must track `ruff>=` in `backend/pyproject.toml`, and the file sets have to match
  as well as the rules.
- **Do not land a large unrelated cleanup to gate one small thing.** EXE001 was the third family in
  #598, and the obvious repair was to widen the preflight's ruff stage from `backend/` to the tree
  the hook actually lints. Measured before choosing: that lands **38 findings** under a wider rule
  set (`RUF100`, `FURB167`, `PLW1510`, `S603`/`S607`), none of them about executable bits, with
  #615 already carrying that cleanup. So the one rule that bites was checked exactly, in the
  hygiene gate, and the rest waits. **Thirty-eight unrelated errors landed to gate one is how a gate
  arrives red and gets turned off** — the counterpart to the ci-health rule about a check nobody
  can act on: there, a warning that stays up stops being read; here, a stage that starts red never
  gets to be read at all.
  - The measurement behind this bullet was itself taken under the wrong configuration, and
    the 38 were eight. See _A count taken under the wrong configuration is not a count of
    problems_ below.
- **A fixture's own identifiers must not be visible to the thing under test.** On 15 September
  2026 the search test for #1161 walked every page of a list searched for `net` and found 131
  rows where the shape of the fixture said 66 — and the test was green, because the rows were
  named `txn_net_d0`, `txn_net_c0`, … and the transaction id is one of the columns the search
  LIKEs. The fixture was matching itself: a term chosen to split the rows was in every row's
  name, so both the header and the list agreed on "all of them", which is the assertion, and the
  search under test was measured on nothing. Name fixture rows after nothing the test searches,
  filters or sums for — `txn_hdr_*` there — and when a test's discriminating term is a word, read
  the fixture for that word once before trusting a green.

## A count taken under the wrong configuration is not a count of problems

Two days after #598 deferred a `scripts/` cleanup on a measurement of **38 findings**, the commit
that carried #598 was rejected. Setting the x-bit on fifteen `scripts/` files pulled the directory
into the pre-commit ruff's changeset, and the hook's `--fix` **deleted eleven `# noqa` comments
that carry reasons** — `S603 — list-form, no shell`, `S105 — a marker literal, not a credential`,
`E402 — needs the sys.path line above`. Every one was reported as an unused suppression and every
one was correct. They were "unused" only under a rule set nobody chose.

`ruff check --show-settings` gave the cause in one line: `linter.project_root = "/opt/balance"`,
and there was **no ruff config at the repo root**. Ruff resolves its configuration by walking up
from each file, so `backend/**` found `backend/pyproject.toml` and everything else found nothing.
Under the project's own selection the 38 are **EIGHT**, and they took twenty minutes. The deferral
was right on the rule and resting on a number that was mostly an artefact of the gap it deferred.

**So a count that justifies a decision has to be taken under the configuration the decision will
live in.** The number was not wrong by a margin; it was measuring a different thing — a rule set
this project does not use — and it was large enough to look like a reason all by itself. A
measurement that argues FOR postponing is the one to re-take, because nothing downstream will
ever contradict it: work that does not happen produces no evidence.

**AND THE RULE THAT WOULD HAVE CAUGHT IT WAS ALREADY WRITTEN, ONE BULLET ABOVE, BY ME, IN THIS SAME
BLOCK, ABOUT THIS SAME PAIR OF TOOLS.** It says: _"whenever two tools are supposed to agree, compare
their VERSIONS and their SCOPES before you believe either about the code."_ The versions were
compared — both `0.16.3`, and that check is why the pre-commit rev is pinned. The scopes were not.
**A rule you wrote yourself does not read itself back to you at the moment it applies.** Writing it
down is not the same as installing it. So a rule whose subject is a tool belongs in that tool's
configuration file, where the next person to touch the tool cannot miss it — which is where this
one now lives, as the header comment of `/ruff.toml`, and not only here.

**This was the SECOND time this pair broke a commit.** The first was #612, where `ruff --fix`
stripped `# noqa` comments from a script on the commit that introduced them; #615 was opened to
record it, and described the walk-up mechanism exactly. It sat as a documented defect rather than
a fixed one, and it cost the same hour again. A gap that is written down and left open is a gap
that will be paid for twice — the interval is the only thing in doubt.

## A command that changes branch as a side effect does not belong in a sequence

`gh pr merge --delete-branch` switches to the default branch before it removes the merged one.
Handed to the maintainer as step 2 of a four-command sequence, with 31 uncommitted files in the
tree belonging to the NEXT block, it merged and then refused: git will not leave a branch when the
switch would carry that work somewhere it does not belong. The merge landed, the local
`--delete-branch` did not, and the sequence stopped halfway with the operator holding two questions
about state.

Nothing was lost — the remote branch was deleted server-side by the merge anyway — but that is
luck, not design, and the shape is the one this file keeps paying for: **a step whose side effect
is on the tree, placed in a run of steps that assumed the tree stood still.**

So, when writing a sequence for someone else to paste:

- name every step that touches the WORKING TREE or the current branch — `switch`, `merge
  --delete-branch`, `stash`, `pull --rebase` — and put it before the work accumulates or after it
  is committed, never in between;
- prefer the form that does not move: `git push origin --delete <branch>` deletes a remote branch
  from wherever you are standing, where `--delete-branch` has to go there first;
- state the precondition in the sequence itself when one exists ("this assumes a clean tree"), so
  the reader can check it rather than discover it.

The general rule is the one the STOP-guard learned in #722 and the same one for a different actor:
**a command that reaches state it does not name is dangerous in proportion to how routine it
looks.** `--delete-branch` reads like tidying up.

## A selector that finds nothing is green; a value that is not there is loud

Assertions that cannot fail are five times as common in this repo's frontend tests as in its
backend tests, and that is not carelessness on one side of the wall. Counted over the report suite
(#736, 30 aug 2026): **46 of 456 frontend assertions, 11 of 514 backend — 10.1% against 2.1%.**
The same people, the same review, the same week. What differs is what the two halves assert ON.

- A backend assertion names a **value**. `assert total == 4520.0` needs a number to exist, and an
  absent one arrives as `None` or raises. The absence is loud, and it is loud at the assertion.
- A frontend assertion names a **query into a document**. `querySelector(".legend-more")`,
  `getByText(…)`, `toBeNull()`, a regex over rendered text. Every one of those has a well-defined,
  green answer for "nothing matched" — and `toBeNull()` inverts it, so the test passes hardest
  when the page renders nothing at all.

Three of the confirmed findings are exactly that: a `toBeNull()` on a class no component renders
(`legend-more` appears twice in the tree — the assertion, and an orphaned CSS rule), a refusal test
whose only check is an absence, and a dialog test whose expected accessible name is the raw i18n
key, because `useT` is mocked to the identity and the assertion therefore encodes what a BROKEN
translation produces.

**So when reading a frontend test, ask what its assertion does when the page is empty.** If the
answer is "passes", it is measuring the instrument rather than the app, and it needs a positive
twin: prove the selector matches something in the case where it should, in the same test. This is
the same rule as _"a test for the absence of something needs a twin for its presence"_, one section
down — this entry says where to look for the violations, which is wherever the subject is a query
rather than a number.

**And it is why "assertions that cannot fail" is a frontend-shaped problem in most codebases, not
a discipline problem.** Fixing the culture would not move it; changing what the assertion names
does. A test that reads a value the component computed — through a pure helper, a props snapshot, a
returned object — inherits the backend's loudness. `spend-pulse-window.test.ts` was written that
way for exactly this reason: the figure is asserted in a pure module, and only the four claims that
genuinely need the rendered source read the file.

## A refill tool that fills what is MISSING cannot see what is WRONG

`i18n:translate` fills keys that are absent. It has no opinion about a key that is present and
holds a translation of a sentence you have since replaced — so changing an English string in place
leaves twenty locales stating the old meaning, with `i18n:check` green because every key exists in
every file. `frontend.md` says it plainly ("Changing what a key MEANS? Rename the key"), and it has
still been walked into twice.

**The second time cost a step nobody would guess: emptying the value does not work either.** The
title `mobile.upcomingTitle` was changed from "Upcoming payments" to "Next payments" because the
card shows the next three and the old title claimed all of them. Setting the twenty target values
to `""` and re-running the translator filled nothing — an empty string is _present_, and the tool
fills what is _missing_. The key has to be **deleted** from the target files and refilled.

So the sequence, when an English string changes meaning and renaming the key is not worth it (the
key is read from a file you may not edit, say):

1. change `en` and `nl` by hand — `nl` is never machine-translated;
2. **delete** the key from the other twenty files, not blank it;
3. re-run the translator and check one non-Latin locale by eye.

The general shape is worth more than the recipe: **a tool that reconciles by presence cannot
detect staleness**, and every gate built on it inherits that blindness. `i18n:check` compares key
sets. `check_locale_source_drift.py` is the one that compares meaning, and it reaches 174 of 3253
keys — the ones on the provenance trail — which it says out loud. Trust each for what it measures.

## A cap is a drawing decision, never a counting decision

A surface decides it can only show N things — six rows, ten categories, twelve months, four hundred
bars, the twenty largest. That is legitimate and usually right. The defect is letting the SAME N
reach a figure: a total, an average, a percentage, a count claim, a superlative. Then the number is
about the picture rather than about the data, and it is wrong by exactly what was cut — silently,
with every gate green, because nothing in the code says the two limits were ever the same question.

**The tell is one constant doing two jobs.** In `spend-pulse.tsx` a single `400` capped the strip
AND bounded the day-fill the totals were summed from; the card printed € 44.206 over a period the
backend answers € 59.277 for, and on a 3-year range said "nothing was spent in this period" over
€ 59.277. The repair was to make it two constants with two reasons — `STRIP_DAYS` because a bar
cannot be narrower than nothing, `MAX_SPAN_DAYS` because a corrupt range must not spin — and sums
have no drawing limit at all. Gated in `spend-pulse-window.test.ts`.

A sweep for the same shape (29 aug 2026, 109 caps read, 17 suspected, 11 confirmed by adversarial
verifiers, 6 refuted) found it in four more places, and they are worth listing because the surfaces
have nothing in common:

- `/dashboard/income-sources` returns the 20 largest by design. **Four consumers sum that list and
  print it as the total** — two phone screens, a report tab, and the dashboard card. Worse, the card
  names a remainder it computes from inside the cap: `restCount = sources.length - top.length` says
  "+14 other sources" where 21 exist. The count claim is wrong outright even where the euros barely
  move.
- The report builder's `_apply_row_limit` cuts a widget's dataset, and every KPI total, average and
  "Top {dimension}" superlative then reads the cut rows.
- `/dashboard/category-trends` kept the 10 largest categories, and the card's year total and its
  "Rent alone is 45%" both stood against that partial. **Repaired:** the endpoint returns every
  category and the card keeps its own drawing limit. Its route description still advertised the
  cap for months afterwards, in the OpenAPI document as well — which is the other half of the
  lesson: a cap that is removed has to be removed from what the endpoint SAYS about itself.
- The copilot picks its "biggest expense" candidates on RAW amount (`order_by(amount.asc())
  .limit(25)`) and then chooses the winner in EUR. The comment above it already says why that
  matters — _"a large foreign-currency charge can outrank a bigger raw local one"_ — so the
  conversion was applied to the winner and not to the selection. That is the "we applied it once"
  pattern from **Assertions that cannot fail**, in its arithmetic form.

**The shape of the repair is always the same: measure the whole before you cut, and carry it with
the cut.** `report_planner.py` already does exactly this — `total_rows` plus
`question.totals = _metric_totals(full_dataset, metrics)`, computed in the same breath and stamped
onto the question so the client can say what it is not showing. Reuse that shape rather than
inventing a second one, and note what it proves: the same file that carries the mechanism has
widgets that ignore it. **A mechanism existing is not a mechanism used** — the table widget reads
`question.totals` and names the remainder in euros; the KPI blocks beside it re-add the rows they
were handed.

**What is NOT this defect**, and each was refuted by a verifier in that sweep: a slice used only for
rendering, with every figure computed from the full list above it; a cap whose remainder is named
and carried (`cashflow-waterfall.tsx` folds the tail into "Other categories" and loses nothing —
that is the correct pattern, not a lesser one); a query `.limit()` that feeds a list and no
aggregate. Six of seventeen suspects died on those three, which is what makes the other eleven
worth acting on.

**A test whose fixture cannot reach the cap does not gate the cap.**
`test_dashboard_scope_filters.py:252` asserts that the income sources sum to the cashflow banner
within `MONEY_EPSILON` — the exact invariant the cap breaks — and its fixture has one income
source, so it can never fire. When you gate a cap, the fixture has to cross it.

## A gate at its floor is not proof of life when one key can stand for a namespace

**A usage gate can only see the keys the source NAMES. One composed key covers every sibling it
could ever produce, and from then on the gate is silent about all of them.** Measured 18 September
2026 on `settingsGovernance`: `check_i18n_key_usage.py` read **0 unrendered of 3,566** while
**73 of that namespace's 129 keys** — the whole stage order and the statistics tab, taken off the
screen in the settings redesign — were unreachable. One line asked for a group label through
`` `settingsGovernance.${g.key}` ``, and that held the namespace live as far as the gate could see.

The gate is not wrong and it does not hide this: its own output says **"87 namespace(s) are held
live wholesale by an interpolated template literal, so this is a FLOOR, not a count."** It is the
reading that goes wrong. A floor of zero says _nothing measurable is dead_, and that is a different
sentence from _nothing is dead_.

**So a cleanup counts reachability itself rather than trusting the floor**, and two rules decide it:

- **What a template literal can produce is reachable** — for that namespace, the six `group*` keys
  the breakdown builds. Everything else in it is not, whatever the gate reports.
- **A `_plural` whose singular is reachable is reachable too**, because the runtime appends that
  suffix and it is therefore never written down anywhere. `settings.governance.retrainSuccess` has
  two call sites and its plural has none; a sweep that counted literals alone would have deleted
  the plural, left the singular, and made the screen say "1 samples" for good.

The designer put the general form better than the measurement did: _"zolang dat zo is, is een poort
op nul geen bewijs van leven."_ Her answer of 18 September 2026, after that cleanup removed 1,606
values across twenty-two languages.

## A gate that asserts about a file that does not exist yet is a reminder, not a gate

A red suite gets used to. Every assertion standing red for a reason everyone knows — "that lands
later", "that one is waiting on approval" — teaches the next reader to scan past red, and the day a
real failure joins them nobody looks. So a gate may only be landed once the thing it measures can
be true.

**Split the gate by what it needs, not by what it is about.** Both halves are about the same defect;
they differ in whether they can pass today:

- **Arithmetic assertions land alone.** They exercise a pure function over a fixture and need
  nothing but themselves. `spend-pulse-window.test.ts` gates the sentence _the figure the card
  prints is the figure the backend gives over that period_ — ten assertions over `buildWindow` /
  `periodTotal`, green the moment the module exists. That is the gate the defect deserved: the card
  printed €44.206 over a period holding €59.277 (#5, 29 aug 2026).
- **Source assertions land with the file they read.** Four more assertions read `spend-pulse.tsx`
  itself — that `stats` hangs off the full window, that the strip is its tail, that the card names
  the truncation. On a STOP path those cannot be written in the same session, so they travelled in
  the apply script and arrived with the card. Landing them early would have parked four red
  assertions in the suite for however long approval took.

**The tell that you have this wrong:** you are about to explain, in the handover, why some tests
are red _and that this is correct_. If a red test needs a sentence of defence, it is not a gate yet.
The same rule as `it.fails` (see below): an assertion is only allowed to be red when its being red
is the finding.

**Prove an apply script on a copy before handing it over, and run the GATES on that copy, not just
the tests.** The apply-script harness beside the scripts themselves does this: it copies
`frontend/src`, applies the script's edit table there, and runs vitest, prettier and the
English-only check over the result. Two things it caught in one block, both of which the
maintainer would otherwise have met first:

- an assertion whose regex used a negated class — `[^)]*` — to reach a constant inside a call that
  carries its own nested parenthesis pair. The class may not cross a `)`, so it never reached the
  argument, and the assertion **could not fail**. That is the family this file is mostly about, and
  a regex over source is where it keeps reappearing: write the permissive form (`[\s\S]*?`) unless
  you have checked that nothing between the anchors can contain the excluded character;
- three blocks of Dutch prose written into `frontend/src`, against the hard English-only rule.
  The proof did **not** catch this the first time, because it ran only vitest and tsc.

That second one is the standing instruction: **a copy-proof that checks less than the gate only
moves the failure later.** Add a gate to the proof the first time you meet one your patch could
have tripped. And copy the real config with the source — the proof once ran prettier without
`.prettierrc.json`, reformatted whole files at the default width, and reported hundreds of defects
the real gate does not see. A proof that measures something other than the gate is worse than none,
because every false red spends the credit the true ones need.

## A correct rule whose scope quietly widened

- **Ask which axes the group spans, not whether the aggregation is right.** `budget_vs_actual_envelope`
  carries the envelope budget with `MAX` and sums the spend, and the comment above it explains why:
  the same budget repeats across a group's currencies, so summing it would double-count. That
  reasoning is correct — for the currency axis. The `GROUP BY` is `dimension_names + currency`, and
  `dimension_names` comes from the widget. Drop `month` from it, as any year-to-date view does, and
  the same group now spans months: `MAX` stops meaning "no double count" and starts meaning "one
  month", against spend summed over twelve. A household inside every budget printed at 798%, and a
  €23 surplus printed as a €9,917 overrun (#650).
- **Nobody was careless — the scope of a correct rule widened in silence. That cannot be caught by
  a gate that looks at the rule, only by one that looks at the group.** The rule never changed and
  reads correctly in isolation; what changed is who is in the group with it. So the question to ask
  of any fold is not _is this aggregation right_, but _which axes does this group span, and is the
  aggregation right for each of them separately_ — here, sum over months and `MAX` over currencies,
  which one aggregation cannot be.
- **This is the opposite failure to the rest of this file.** Everything above is a rule that does
  not do what it claims. This is a rule that does exactly what it claims, over a set that grew
  underneath it. Both end in a wrong number with a green tick; only the first is visible by reading
  the rule.

## The review instance is where the owner looks, and it comes first

- **:3010 before :3000, always.** The review instance is where a change is looked at; the live app
  is where it lands afterwards. Handing the owner a walkthrough of :3000 asks him to check work on
  the one instance where a mistake reaches his own ledger, and it skips the step that exists to
  catch that. Deploy to :3010, ask him to look there, and only then let anything go live.
- **Say which commit he is looking at, measured from the server.**
  `frontend/harness/design/deploy-review.sh` builds into `.next-shots`, restarts the instance, and
  then ASKS THE RUNNING SERVER for its build id, comparing it with the one just written. A restart
  that did not take — `kill` then start is a race, and an old process still holding the port makes
  the new one exit with `EADDRINUSE` while the OLD build keeps answering — fails there instead of in
  the owner's browser. It records the deployed commit in `frontend/.next-shots/deployed-commit.txt`, so "which commit is :3010 on" has a file
  to answer it rather than an inference from timestamps.
- **A dirty tree is refused, and that is the point.** The recorded commit would name a sha whose
  content is not what was built: a wrong answer that looks measured.
- **The review instance runs from its own clone, never from the live tree** (#1380). `:3010` and
  `:8010` serve out of a separate checkout beside the live one, owned by `balance`; the live
  services run out of `/opt/balance`. `deploy-review.sh` builds and serves from whichever checkout
  holds it, so from the live tree it builds, as whoever runs it, into the tree both services run
  from, and every look at `:3010` then measures the tree being worked in. On 22 September 2026 both
  review processes were found running out of `/opt/balance`. The script now refuses that tree. The
  clone has no credentials of its own: it takes a commit from the live checkout with a local
  `git fetch`, and builds as `balance`.
- **What :3010 cannot tell you.** It runs against its own copy of the database, whose shape differs
  from live — measured, its net-worth snapshots are monthly where live's are daily, so three charts
  drew nothing there and were fine in production. A defect seen on :3010 is real; its absence is not
  proof of absence live, and the reverse holds too.

## Replacing a button press with something automatic

- **Work that removes a click makes races LIKELY that were rare before it, and the wrongness it
  produces looks correct.** The report builder used to resolve only when the reader pressed
  "Update preview"; it now resolves the config on opening. Nothing else changed about the resolve
  — but an answer can only be in flight while the reader does something else if something started
  it without them. Picking another template during that window filled the document with the
  PREVIOUS template's blocks under the new template's name, and the export path scrapes that same
  document and names the file after the new template. A finished, timestamped PDF, with every
  block drawn correctly, of a report nobody asked for.
- **That is the expensive shape: invisible, and the result looks right.** There is no error, no
  spinner, no empty state — only figures that belong to a different question. The same block of
  work introduced two such defects and neither existed the day before, because neither was
  reachable without the automatic start.
- **So a change that makes something happen on its own carries a question with it:** what was
  previously impossible to do WHILE this runs, and is now merely unlikely? Answer it for each new
  automatic trigger, before counting the click you saved.
- **What found them is worth copying.** Four independent readers over the same diff, each given a
  different lens — correctness, invented numbers, the tests themselves, cost and markup — and then
  every finding handed to a second pass whose job was to REFUTE it rather than confirm it. Eight
  survived refutation and were real; the ones that did not survive were specific and useful too
  (a preset count off by one, a symptom mis-attributed to the wrong cause). Reading your own diff
  once, however carefully, does not produce that: the lenses disagree with each other, and the
  refutation pass is what stops a plausible finding from becoming a repair to something that was
  never broken.

## A control that looks redundant may be covering a hole

- **Measure what happens WITHOUT it before you remove it, not after.** The report builder had a
  manual "Update preview" that nothing needed: the loop resolves on opening, on every edit and on
  every period change, so the designer ruled it out as chrome and she was right about every path
  she knew. Removing it on that reasoning and measuring afterwards found the path nobody had
  listed — **picking a different template cleared the document and asked for nothing**, so the
  canvas sat unresolved until an edit or a period change happened to fire. The mount effect was
  literally `once, on mount`. Shipped on her word, the screen would have gone blank on the most
  ordinary action there is and stayed blank until you touched something else.
- **Twice in one week now**, both times the same shape: the removal is what surfaces the gap,
  because the control was the only thing standing where the gap is. So the order matters. Ask what
  the reader does that the remaining paths do not cover, and answer it by running them — a list of
  triggers read off the code is a list of the ones somebody remembered to write down.
- **THE SECOND HALF, AND IT IS THE SUBTLER ONE: an identity that changes while the content does
  not.** The repair — resolve when the reader picks another report — was first keyed on the
  template's id, which is what "another report" obviously means. Measured, it fired on an ordinary
  edit as well: the first edit of a SYSTEM template forks it into a copy of your own, and a fork is
  a new id carrying the same blocks. So one edit asked for the whole page on top of the per-widget
  resolve it had already started, and the per-block loop was quietly undone. Keyed on a flag set
  where the reader actually picks, it fires once. **Same class as #650**, where the scope of a
  correct rule widened underneath it: nothing was wrong with "resolve when the id changes"; what
  changed was who else could change the id.

## Working on the tree

- **A restore command knows a state, not your edit.** `git checkout`, `git reset` and `git stash`
  restore a commit; they cannot tell your uncommitted work from anyone else's. Reverse what you
  applied (`git apply -R <the patch you applied>`) rather than restoring what you did not write.
  The shell guard refuses that reversal while a file the patch names holds uncommitted work, and
  any `git diff | git apply -R` on a tree with work (#1931): it cannot tell your hunks from someone
  else's either, so commit the work first or hand the reversal to the maintainer.
- **COPY BEFORE YOU MUTATE, and copy back — never restore.** Proving a new test bites means putting
  the defect back for one run. The temptation is to undo that with git, and git is the one tool
  that cannot do it: it restores the last COMMIT, and the file also holds the repair you have not
  committed yet. `cp <file> <scratchpad>/x.keep`, mutate, run, `cp` back. Nothing else.
  Measured on 2026-08-29: `git checkout HEAD -- app/services/report_planner.py`, run to undo a
  three-line mutation, discarded a forty-line repair from the same file. It passed the #722 guard,
  correctly — that guard refuses a command that discards work it does not NAME, and this one named
  its path. **A guard that asks "did you say which file" cannot ask "did you mean the version in
  it".** Nothing was lost only because the edit was still in the conversation.
- **One patch file per issue, generated over its own paths.** `git diff > x.patch` sweeps up
  whatever else is in the tree, and reversing it then destroys unrelated work. Scope it:
  `git diff -- <the paths this issue touches>`.
- **Split a change at the STOP boundary; the guard judges the index, and that is the decision
  (#759, 4 September 2026).** The commit guard refuses an index holding any STOP path, whole —
  so a commit that mixes one guarded file with twenty ordinary ones is refused for all twenty-one.
  Measured over three commits (#751, #753, #758): 14 of 139 files were on the list, 11 of them
  rightly; the friction is real and the list is right. The owner chose to keep the mechanism and
  make the split the practice rather than move the guard to the diff: a diff-based check would
  trade a brake that provably catches `git add -A` sweeping a reviewed patch into an unrelated
  commit (`test_guard_commit_message.py`) for a subtler one whose misses nobody would see. So:
  the ordinary files go in the session's commit; the STOP files travel as an apply script the
  maintainer runs and commits on the same branch; one pull request carries both. The ratio
  already shows it — 19%, 11%, 5% of a commit on the list across those three.
  Since #1370 "the index" means everything the commit will carry: the index (a rename by both of
  its paths), every tracked change under `-a`, the paths a commit names, and a `git add` in the
  same command, behind `-C`, `-c`, `cd`, a shell's `-c` string or a git alias, asked of the repo
  the command reaches; what `xargs` hands git counts as the whole tree. A `cherry-pick`, `revert`,
  `merge` or `am` is read for the commit it writes: the commits a pick or a merge brings that no
  remote-tracking branch holds yet, every commit a revert names, and the files an `am` patch
  names — a patch or a list of commits it cannot read is refused. So is a commit the guard, or the secret
  scan, cannot finish reading within its budget: the harness passes a hook it kills. The
  split is the same practice; the guard just sees more of what would break it.
- **Absolute paths in shell commands.** The working directory survives between tool calls while
  hooks resolve from the repository root, so a relative path means two different files depending
  on when it runs.
- **Count the comments after closing an issue.** `gh issue close --comment` on an already-closed
  issue exits 0 and posts nothing. The exit code is not evidence that the text landed — one of the
  three under "a status that does not say what happened" in Measuring, above.

## Long runs: the working agreement

A run the owner is not watching — a night of issues, a block of work, a gate that takes minutes —
keeps to the terms below. Until #1382 they lived only in the maintainer's own notes, which a
session that had not read them could not keep.

- **A long command runs under `nohup`, into a log, with a time limit.**
  `nohup timeout 3600 bash scripts/release_preflight.sh > gate.log 2>&1 &` — the log because the
  output is the evidence and a pipe would replace the verdict ("Measuring", above), the limit
  because a run that hangs has to end as a failure rather than as silence, and `nohup` because the
  tool call that starts the run has a time limit of its own.
- **A progress line every ten minutes**, appended to one progress log: the time, the issue, what
  is running, what finished and how. The owner reads that log instead of the transcript, and a gap
  in it says where the run stopped.
- **Wait on the PID, never on a name.** Take `pid=$!` straight after the start, then
  `while kill -0 "$pid" 2>/dev/null; do sleep 30; done`. A loop on `pgrep -f release_preflight`
  matches its own shell, whose command line carries the same words, so it waits for itself and
  never ends. Try a waiting loop once while nothing runs: it has to return at once.
- **One branch and one commit per issue, on the branch.** A commit that carries two issues cannot
  be reviewed, reverted or merged for one of them alone. `main` does not keep that shape: a block
  of issues reaches it as one pull request, and the squash merge makes the block one commit with
  each issue's commit message in its body. On `main` one issue cannot be reverted alone; the
  commit to review, and to revert from, is the branch's.
- **A STOP-path change travels as an apply script, rehearsed in a fresh clone and handed over as
  one paste block per branch, in order.** The clone is made from the branch the script belongs to,
  and the script runs there dry, then with `--apply`, then under the gates ("Prove an apply script
  on a copy", above) — never in the shared working tree, which may hold another branch's work. The
  owner gets one block to paste per branch, in the order the branches stack. What each script must
  do by itself is in the next two sections: nothing is written without `--apply`, and a patch is
  applied only when every hunk reads OLD, left alone when every hunk reads NEW, and refused
  otherwise (the three-state table under "A gate that reads a proxy is wrong with conviction").
- **Nothing is pushed without the owner's go-ahead.** `ask_before_push.py` asks on every push it
  can see, a push inside a script the command runs included (#1512: it reads the script, and asks
  only when it really pushes); the rule also covers the ones it cannot see, such as a script behind
  a variable. Since 4 November 2026 one form of `gh pr create` in a script file passes
  (`_script_pr_create`): a whole line, in a file with no heredoc, with `-R` and a `--head` that cannot
  be empty (a plain name or `"${b:?}"`), because gh pushes nothing then, and reads an empty value as
  no `--head`, typed or not. Since #1712 it also asks
  on `gh release create`, `gh repo sync` and `gh pr create`
  typed directly, a ref written through `gh api`, `git send-pack`, `git subtree push`, a git that
  `xargs` hands its subcommand, and a git named by a variable. Since #1784 also a git found by a
  command substitution (`$(which git) push`) and a variable that holds the whole command
  (`P="git push"; $P`, also through `eval` or `bash -c`). Since #1931 also a push or a
  `gh pr create` inside an assignment or a quoted `$(…)` (`x=$(git push)`), a git alias (one the
  command defines, a `-c`, `GIT_CONFIG_KEY_<n>` or git's config) and a gh alias (`gh alias set`, or
  gh's `config.yml`), a release written through `gh api`, and `gh release -R o/r create`; an error
  in its own reading asks rather than letting the command through. Since #1943 it reads a command as
  bash does, through the reader the guards share (`.claude/hooks/_shell_words.py`): a line
  continuation, `$'…'`, a redirection before the subcommand, `true&git push`, git by its exec path, a
  subcommand held in a variable, a function or a `--config-env` alias, `${G:-git}`, a script a shell
  reads on stdin (`bash < x.sh`, `cat x.sh | bash`) and `gh pr merge`; a git subcommand it cannot
  read asks, and so does a reading that runs past its own time budget, below the hook's timeout.
  Since #2670 also a command handed `BASH_ENV`, `ENV`, `SHELLOPTS`, `BASHOPTS`, `PS0` to `PS4`,
  `PROMPT_COMMAND` or a `BASH_FUNC_<name>%%` (in front of it, as a wrapper's variable, `env -S`'s
  split string included, exported (behind `builtin` or `command` too, `local -x` beside it), in a
  bare assignment, which `set -a` or a later export hands on, or as a `NAME=` (or `NAME+=`) word,
  an assignment inside a word (`--setenv=BASH_ENV=…`, `-eBASH_ENV=…`, `-abBASH_ENV=…`) or a
  `--setenv` anywhere on the line, so that a wrapper it does not unwrap (`find -exec`, `xargs`,
  `bwrap`) cannot carry one past it), because the bash it may start runs that file, function or
  text, none of which is on the line; a value handed on with a `$(…)` or a backtick, read as the
  shell text it becomes, as bash and as sh read it; and a gh alias definition (`gh alias set`)
  that may push when it runs, wherever it stands: every shell alias (`--shell`, `-s` or `-ss`,
  bare or `=true`, before `--` wherever pflag takes it, or a `!` expansion; another dash word
  there asks on the command line), since its body runs the call's words, and a plain one with a
  quote, a backslash or a `#` (gh splits it apart from Python's shlex), a `$1` placeholder, any
  `api` or `alias`, or a `pr`, `release` or `repo` without a subcommand known to push nothing (its words
  found past gh's options and their values), which become whatever the call adds. So an alias a
  script sets on one line and runs on the next asks. A definition it cannot read (`gh alias set up
  "$CMD"`, a value from stdin) and every `gh alias import` ask too, on the command line and since
  #2690 inside a script as well (an exception to the rule of 26 September: the alias outlives the
  script in gh's config).
  Since #2690 also: on the command line, a name that steers git or gh (`GIT_*`, `GH_*`, `PATH`,
  `HOME`, `XDG_CONFIG_HOME`) handed to any command but one that runs nothing (`cat`, `echo`, `cd`, a
  declaration, …, never by a path such as `/tmp/true`; with PATH moved only a builtin with no wrapper
  in front stays so) — in front of it,
  as a wrapper's variable, set anywhere on the line, or as a `NAME=` word past it (`find -exec env
  GIT_CONFIG_…=…`, a variable handed to make; its expansions taken out, a brace form whole) — and `PATH`, `HOME`,
  `XDG_CONFIG_*` or `GH_CONFIG_DIR` handed to a git or gh itself; anywhere, a two-word
  setter (`tmux setenv`, `set-environment`, `launchctl setenv`, `--setenv`) of one of them or of a
  startup name; a startup name as a word of its own where allexport may be on (what `read`,
  `printf -v`, `for` or `${NAME:=…}` assign), read coarsely: a command with a word the shared reader
  unquotes to `set`, `shopt` or `eval` and a later `-a`-like word, `allexport`, `-o`, `+o` or word it
  cannot read (in a script too), any command followed by an `-a`-like word (in a script one named
  as a shell, `*sh` or busybox), the startup name read unquoted
  (`BASH_E''NV`), and on
  the command line any `eval` and any command with a word it cannot read; a
  nameref to a startup name, and on the command line every nameref and every name an expansion
  builds (`env $(echo BASH_ENV)=…`); any `{` with a `}` after it in a word before the command, a
  wrapper's `NAME=value` operand or a declaration's operand (`env BASH_{ENV,X}=…`,
  `export {BASH_ENV,X}=…`); a startup name joined to an expansion that is empty
  when it runs (`env "BASH_ENV${X}=…"`, `env -S 'BASH${X}_ENV=…'`); a function exported to what a
  later command starts (`export -f`, `declare -fx`; inside a script one named git, gh or a shell);
  a gh alias definition behind `find -exec` or `xargs`, and one of `extension` or of a word that is
  no gh command (an installed extension); a call of an alias whose expansion holds a quote, a
  backslash, a `#` or a placeholder, is one of `alias` or `extension` or no gh command, or is YAML
  in gh's config.yml that a line reader does not read; gh's flags read case and all, as pflag reads
  them (`--Shell`, `-S` ask); and gh's pager, editor or browser (`GH_PAGER`, `PAGER`, `EDITOR`, …,
  or `gh config set pager|editor|browser`) when it pushes, runs a script or a shell, or on the command
  line cannot be read. Inside a script a moved PATH or git config stays accepted boundary B.
  A command with more than fifty `eval` words after an `eval` asks without reading them, and since
  #2504 the shared reader reads fifty-one `eval`s nested in one another and no further: at the
  fifty-second it raises its bound (`PastCap`), so each guard that reads the line refuses or asks
  there (the PR-body guard refuses such a line whatever else it holds, and the attribution guard
  one that names `git` or `gh`, since a `$G$H pr` past the bound is a `gh … pr` no pattern sees),
  and it follows at most fifty-one levels of nesting rather than one per nested `eval`. Each level
  lexes its own text, so this bounds the levels, not the lexer calls: `eval` x 51 is fifty-two
  texts, each lexed once and asked for again from the reader's cache, 104 calls in the reader's
  `assignments` and 364 in the push gate's reading of `eval` x 51 `git status` (312 before #2281,
  which reads each text once more for the `${…}` split below; 208 when the chain
  ends in a push, where the gate stops), while `eval` x 52 or more stops at the first text
  (#2281). That bound is
  for a chain with no `$` or backtick in it. A chain with one is unknown to the reader before the
  bound; the path guard, the push gate, the commit guard and the attribution guard still refuse or
  ask through their own reading, but the PR-body guard lets most such lines through, as on main: it
  refuses one only where its own reading (handed text four levels deep) finds a body that fails,
  or breaks on a line whose text names `gh … pr` (#2281). An `eval`
  whose text it cannot read (`$(eval`) is no nesting it follows: it assigns what is unknown, as
  before; a quoted or escaped `eval` name assigns nothing, as before. An `eval` that is only an
  argument nests nothing and is read on. The shell guard's own judge reads four levels of commands
  handed over or substituted (`eval`, `bash -c`, `$(…)`) and, since the #2504 review, refuses a
  fifth rather than pass it unread (`eval` x 5 `rm <a STOP path>` went through). The
  commit-message guard reads commands handed over in one another the same way and refuses a line
  naming `git` past fifty-one of them (`eval` or `$(eval`, x 52; some spellings, a quoted
  `$(eval`, a backtick or `bash -c`, at fifty-one): `eval` x 1500 in front of a commit broke its
  recursion seven to nineteen
  seconds on, and a crashed hook lets the commit through unread. Since #2176 the push gate also
  reads a script run behind `bash -c`, `eval`, a `$(…)` or
  a `tee`. Since #2177 it also reads a trap's command, the string `env -S` splits, a here-string
  or an `echo`/`printf` fed to a shell, `${IFS}` and an array in the command's place (one it
  cannot fill asks), and a
  `GIT_CONFIG_KEY_<n>` alias only where git may receive it: the command's prefix, `env`, `sudo`,
  an export (brace-expanded; one of a name it cannot read, `export $v`, counts as any), and every
  assignment while allexport is on (`set -a`, `set -o allexport`; a `set +a` counts only where it
  surely runs); a heredoc opener in a comment or in arithmetic opens nothing. In a script a
  single quote that runs over lines is joined unread up to the line that holds the next `'`, in
  one join (#2281: one line at a time, a 512 KB quote took 1.7 to 3.7 s to join, now under 0.2 s),
  and it counts nothing against the bound of sixty-four joined lines (#2235); since #2281 that
  holds too for a single quote left open inside a `$(…)`, `<(…)` or `>(…)` left open (`x=$(awk '`
  and an 80-line program), by the one rule that a `'` quotes there as it does outside, but not
  inside backticks, which end at the first backtick whatever the quotes, so such a quote there
  still asks at the bound. The gh alias reader splits only a segment that holds `alias` once its
  quotes and backslashes are gone, since `shlex` is quadratic on one long quoted word (#2281: two
  scripts of a 512 KB quote took 7.1 s and asked, now 0.6 to 1.5 s). Since #2281 the reader also
  takes a `'` in the word of a double-quoted `${…}` (`-`, `=`, `+`, `?`, with or without `:`, after
  a `!` too) as bash and dash expand it, as text: `"${x:-'$(git push)'}"` runs the push, so it asks, while a
  pattern's `'` (`"${x#'…'}"`) and one outside double quotes quote, as in both shells; the same
  holds in a heredoc, and the `$(…)` and backticks of a data heredoc whose delimiter has no quote
  run too, on the command line and in a script, so they are read, each as a subshell whose `cd`
  moves nothing after it, from the directory both before and after its opener's line, since the
  body is expanded before a `cd` that follows the opener runs (`cat > f <<E`, `$(git push)`, `E`
  asks). Any line the gate reads (the command line, a script, or text handed to `sh -c`, `bash -c`
  or `eval`) with a `}` after a `'` in a double-quoted `${…}` asks when sh would read more than text
  after that `}` (a `"`, `$`, backtick or backslash), because bash pairs the quote while sh (dash, and
  `bash --posix`) ends the `${…}` there, and the lines after it then run as commands under sh
  (`echo "${x:-'}"`, a push, `echo "${y:-'}"` pushed unasked under `sh`); `"${x:-'{}'}"` is one
  string in both and asks nothing.
  The discard guard reads those shapes too, and what `xargs`,
  `find -exec`, `watch`, `coproc` and `time` (bash's or GNU's) run, in the tree `env -C`/`sudo -D`
  start it in; a `git status` that fails counts as work it cannot see. The discard guard reads the scripts a
  command runs too, and fails closed where the push gate stays
  quiet: a script the line runs that it cannot read (a path from a variable, one not found, a shell
  fed by `curl`, one the same command writes first), or past the number or readings it gives the
  scripts of one command, refuses while there is work to lose — and the ignored files count as
  work there, because a script can run `git clean -x`, so it is refused on a tree whose only
  changes are ignored files too. A write reaches a script under any of its names (#2366): the
  guard matches the file by device and inode, so a write through a hard link of a script counts as
  a write to it, and a link that `ln`, `link` or `cp -l`/`-s` makes in the line counts its source
  as written, a folder with all under it, and so is the place where the link lands. A path
  under `~` or `$HOME` is read from this shell's home. A
  function body that runs only quiet builtins (`echo`, `printf`, `local`, a test, arithmetic) is
  not read at every call, nor is any body read twice with the same arguments and line (#2229), so
  the installer (about 720 readings) and the update script (about 190) fit the bound of 1200 with
  room; the installer's `reset --hard` runs in the checkout it installs into, so
  `bash install.sh` is refused while that checkout holds work it would discard. Inside a script
  only what it reads refuses, because the preflight sources its own library through a variable;
  and a file another process changes after the reading is beyond what a reading can see.
  A tree that a `git clone` or `git init` joined by `&&` makes where nothing stands yet holds no
  work, so a gate run in a fresh clone in the same line is not refused (#2229).
  The shell guard no longer takes a STOP path an interpreter's inline Python only reads for a
  write target (#2177): `Path(p).read_text()`, `.read_bytes()`, `.exists()` and the like, and
  `open(p)` in a reading mode whose file is read at once (`open(p).read()`); an `open(p)` kept in a
  name or a `with`, or asked for its `.name` or descriptor, keeps the path a write target.
  The commit guard judges a commit in the directory the shell stands in when it runs (#2177): a
  `cd` in a subshell, a pipeline or behind a lone `&` moves nothing, `pushd`/`popd` and `env -C`/
  `sudo -D` move it, and a `cd` that may not run (behind `then`, `do`, `||`) judges both trees.
  A GitHub connector's write tools
  pass no hook at all, so GitHub is written to from the shell (CLAUDE.md).
- **Questions go into one file**, not one at a time into the transcript. The owner answers them
  together, and an item that waits on an answer is skipped and listed, never guessed.
- **While a gate runs, only read.** It measures the tree it runs on, so an edit made during the run
  makes it report on a tree that exists nowhere. Subagents never write (CLAUDE.md).
- **The hooks watch the main checkout, not a work clone — all but the secret scan.** The
  protected-path notice and the Stop gate find their repository from their own file, so in a clone,
  run the gate there before the commit. The secret scan reads every repository a commit in the
  command may land in (`git -C <clone> commit`, a `cd` into a clone, a shell that already stands in
  one) by this checkout's `.gitleaks.toml`, not the clone's, and refuses a commit whose repository
  it cannot tell (#1943). It diffs every staged file as text, so a `-diff` or `binary` attribute
  hides no secret (#2177).
  The two path guards judge a path by the checkout it lies in (#1784): a file in another Balance
  checkout, one that carries the guard itself, is that clone's and is not refused, while the main
  checkout's STOP paths are, by any spelling, relative ones included. A path in no checkout, such
  as a unit under `/etc`, is judged by the rules as before.

## An apply script that writes by default does the opposite of what its shape promises

An apply script — a standalone patch script the assistant writes and the maintainer runs — is the
sanctioned way to change a STOP path. The shape carries an implied promise: that you can run it once
to see what it would do, and again to do it. **That promise is not enforced anywhere, and most of
these scripts do not keep it.**

Measured 3 September 2026 across all 85 apply scripts held in the maintainer's working notes:

| | |
|---|---|
| `--apply` required before anything is written | **19** |
| inverted — writes on sight, `--check`/`--dry` opts INTO the rehearsal | **5** |
| no brake at all: reaching the bottom of the file writes | **61** |

**66 of 85 write the moment you run them.** The inverted five are the worse half of that: they have
a rehearsal mode, so reading the argument list reassures you, and the safe mode is the one you have
to ask for.

WHAT IT COST. Verifying a cleanup meant running every apply script dry to see which patches the
repo already carried — a read, or so the plan went. `APPLY-ronde21-gespaard.py` printed
`patched report_scope.py` and had already written it. That file belongs to a **paused branch that
was not merged**, so the change was neither ours to make nor easy to see. It was reversed with
`git checkout -- backend/app/services/report_scope.py` — the path NAMED, which is what the #722
guard allows — and `git status` came back to exactly what it had been. Nothing was lost, and the
only reason is that the tree was clean when it happened.

- **Read the head before you run one you did not write.** `grep -L 'apply" not in sys.argv'` over
  the apply scripts lists the ones with no `--apply` gate. What that prints, you read instead of
  running.
- **A dry run is a measurement, so the instrument gets checked first** — the standing rule under
  "Test the instrument before you trust it" applies to the thing doing the measuring, and a script
  named `APPLY-` is not self-describing about its default.
- **A script belonging to another session or an unmerged branch is not yours to run at all**, dry
  or otherwise. Its anchors are written against a tree you are not standing in, so the best case is
  that it does nothing and the worst is what happened here.
- **New apply scripts take `--apply`, never `--check`.** The dangerous mode is the one that should
  need saying out loud. A script that has both should still refuse to write without `--apply`.

**WHAT THE SCRIPTS NEVER DID, and it is worth knowing which way this fell.** They were checked for
a stronger fault than a missing brake: does any of them PROMISE a rehearsal it does not have —
a head showing `# dry run` over code with no `--apply` gate? **Zero.** Eight advertise a dry run
and all eight have one. The other sixty said nothing at all, which is why the trap was invisible
rather than dishonest: a reader had no sentence to disbelieve. That is the whole reason the fix is
a default rather than a correction — there was no wrong claim to repair.

The shape that fixes it is one shared guard the scripts call before their own body runs: without
`--apply` every write is intercepted and reported, and any route the interception cannot see
(`subprocess`, `os.system`, `shutil`, `os.replace`) is refused rather than allowed through. It has
to fail CLOSED, because a rehearsal that lets one write past is worse than none — it is believed.
The first version of that guard was wrong in exactly that way, and it is the first row of the
section below.

## A gate that reads a proxy is wrong with conviction

The sharpest case first, because it was built by the people who wrote this section. On 2 September
2026 the import gained a counter (#782): after every import it reports how many of the rows it just
wrote were already in the ledger. It was built because a tester's ledger held 1,519 duplicate pairs
from one statement imported twice, and nothing had said a word. The counter decides "already here"
by comparing the parsed counterparty name, IBAN and description of the new row with the old one.
The tester's two imports were parsed by two versions of the parser, and the parser had changed the
shape of the name — the first run stored the whole raw line, the second the cleaned name. Run
against the very case that motivated it, the counter would have reported **0 already here** over
1,519 rows. Not "unknown": zero, a reassuring number in exactly the place built to make that
number impossible. That is what a gate that reads a proxy does — it does not fail, it answers.

Four gates failed that way on one day, 3 September 2026. Each one judged a thing by reading a
stand-in for it — a name for the function, an anchor for the edit, a parsed field for the
statement line — and each returned a verdict that was not empty but **wrong, in the one sentence
it existed to make true**: "nothing would be written", "1 of 4 hunks still to apply", "no
duplicates". A gate that says nothing is distrusted; a gate that says "safe" is believed, and that
is the whole cost.

Three columns per gate, and the third one can be filled in before the gate is trusted — that is the
point of writing them down:

| gate | what it judges | which field it reads | what makes the field differ from the thing |
|---|---|---|---|
| the dry-run brake, first version | "this script would write nothing" | calls to `builtins.open` | `io.open` is a second name bound to the same function; rebinding one leaves the other pointing at the original. Four scripts wrote through it under a "nothing would be written" |
| the apply-script hunk check | "this hunk still needs applying" | whether the OLD anchor is present | an insertion keeps its anchor — a helper added above `function buildKpiValue(` leaves that line where it was — so an applied hunk reads "pending". Two scripts said 1 of 4 and 2 of 4; all eight were in the tree (#743, #751) |
| the import's duplicate check, and the counter above (#794) | "this statement line is already in the ledger" | the parsed counterparty name, compared at 0.74 similarity — and the row id, built from the parser's line number, cleaned merchant and description slice | a parser release between two imports of the same file changes every one of those fields while the line in the file stays the same. One tester: 1,519 pairs, no warning, 1 pair of 1,520 with equal names — which is why #794 keys the import on the raw line (#849). The counter keeps the name signal: a row the key recognises is refused before there is anything to count, so the counter only ever sees what got past the key |
| `git merge-base --is-ancestor` (under "Test the instrument") | "this branch is merged" | commit ancestry | a squash merge writes a new commit, so a merged branch is never an ancestor: 180 "unmerged", 38 real |
| the open-issue list | "this defect is still in the code" | the issue's open/closed state | a repair that lands under another number never closes it. #756 measured four keys wrong on 29 August; `ea629cf5` (#758, 30 August) repaired all four and the translator's instruction with them, and the issue stayed open five more days — a night-loop task set out to fix what was already fixed. The thing is the code; the list is a proxy for it |
| a sample of that list | "this many of the open issues are already repaired" | ten issues picked by hand | the ten lay in the corner the week had worked on. They gave 20% silently repaired; the whole list of 66, read the same morning, gave 1.5% (#684 alone). A sample that is not random measures the draw, not the population — and the draw was the week's attention, which is exactly where silent repairs cluster |
| the pull-request closes-line check | "this PR closes #789" | a closing keyword and an issue number on the same line | GitHub acts only on a keyword DIRECTLY before the reference. Two merged bodies wrote "Closes nothing — #789 stays open": the check read a keyword and a number and counted #789 as closed, GitHub read no pair and closed nothing — and this was the check built to guard that issues get closed correctly. The sharpest of 4 September: a gate wrong about the exact thing it exists for, because it read the line as words and the platform reads it as a pair. A closing target is now a keyword-reference pair, and `nothing` is `none` |
| the configuration reference (`docs/self-hosting/configuration.md`), 4 September | "the sentence I added is in the docs" | a different shape from every row above: not a gate reading a proxy, but a GENERATOR that silently wins. The pre-commit hook regenerates that table from `backend/scripts/gen_env_example.py`; a hand edit to the file is overwritten by the hook, the commit stops because "files were modified", and the index stays staged as if nothing happened | the sentence for `BALANCE_REPO_URL` was written into the table, the maintainer's commit ran, the hook rewrote the table without it, the commit did not land, and the only trace was a file marked both staged and modified. Same ending as the proxy rows: the change was there, was gone, and nothing said so. A generated file is edited in its source — `grep` the sentence in `scripts/` before touching a table — and the in-app help copy (`frontend/src/lib/help/content.json`, `npm run help:gen`) is the same shape |

**The rule: before trusting a gate, write its three columns.** The third column asks one question
— _what ordinary operation changes the field while the thing stays the same?_ — and if the answer
is anything that happens in normal use (a second name for the function, an insertion in front of a
line, a parser improvement, a squash merge), the gate reads a proxy, and its verdict is wrong at
exactly the moment it matters. What follows from that:

- **Read the thing, not its stand-in.** Patch every name the function answers to, or refuse when an
  unknown one is reached. Check for the replacement's presence, never for the anchor's. Key a
  duplicate on the raw source line the parser never touches, and let a parsed-name similarity be a
  second signal at most (#794). Ask GitHub's merged-PR record, not the commit graph. And before
  a task starts from an issue, read the code the issue measured: an issue list is a proxy too,
  and a sample of ten open issues on 4 September is the number to check it against (see the
  rollup of that morning in STAND).
- **Fail closed on what the gate cannot read.** The dry-run brake refuses `subprocess`, `os.system`,
  `os.replace`, `os.open` and `shutil` rather than letting them through; the hunk gate refuses a
  mixed tree rather than guessing. The cost of a false refusal is one `--apply`; the cost of a false
  pass is a file you did not mean to change, under a message that said you had not.
- **The acceptance test is the case that got through.** Not a fixture that exercises the names the
  gate knows: the exact script whose write the first version missed, the exact statement whose two
  parses differ. A gate tested only against what it knows about passes by construction.
- **Measure the surface before you patch it, and the same for file patterns.** `grep` for every
  write route the scripts actually use (`Path.write_text`, `Path.write_bytes`, `open(`, `io.open(`,
  `subprocess`) and cover exactly that list. A guard inserted into every `apply-*` file reached
  none of the twenty-six `patch-*` files — same kind of file, another prefix — and one of those
  rewrote a file in the working tree the same afternoon.
- **Name the residual.** A PDF's "raw line" is one step from the file (`pdftotext` output), and a
  poppler upgrade can move it. #794 says so in `source_line.py` and in the stamping script, with
  the import's second level (#1455) and the duplicates screen as the way back, rather than
  pretending the key is absolute. A pinned-hash fixture was considered and not built: it would
  measure the poppler of the machine running it and still not see the case it exists for, one
  install's poppler changing between two imports.

**A hunk therefore has three states, not two,** and this is the shape the rule takes for an apply
script:

| state | meaning | what to do |
|---|---|---|
| OLD | the anchor is present once, the replacement is not | apply — but only if every hunk is OLD |
| NEW | the replacement is present, whatever the anchor says | already applied; touch nothing |
| MIXED | anchor absent and replacement absent, or the anchor present twice | refuse, loudly |

All OLD, or all NEW, or refuse: a file where some hunks read OLD and others NEW is the "applied but
not merged" tree, and a script that writes into it duplicates what is already there. The refusal
prints the state of every hunk, so the reader decides on evidence rather than on a number — "1 of
4" and "2 of 4" were both wrong about what was missing. That rule lives in the shared helper the
apply scripts call (`apply_hunks`), and a script that still carries its own two-state check is one
to read, not to run. Measured across the 110 archived apply and patch scripts: 97 replace on an
anchor, 18 of their 81 readable hunks keep the anchor after the edit, and 9 of the 10 scripts that
carry such a hunk check the anchor or nothing — every one of those would have written twice on a
second run. Do not leave a half-judged script standing: either it becomes one new script with one
goal, or it goes.

## Estimates

**An estimate on this project is checked against how long comparable work here actually took, not
against a judgement made beforehand.** If no comparable work has been measured, say that instead
of producing a number: "I do not know, and here is the smallest piece that would tell us" is an
answer; a range invented from the shape of the task is not.

THE CASE THAT ESTABLISHED THIS. The report builder's loop was estimated at **20–28 engineer-days**
in a written costing, inside a programme total of 143,5–196,5 days. It was built in one evening —
all five steps, each with an acceptance sentence proven red first — in about **three and a half
hours**. That is not a range being pessimistic; it is off by a factor of forty.

**The interesting part is not the size of the miss but its shape, because the shape is repeatable.**
The estimate priced the plumbing: rewiring ten call sites, resolving widget by widget, adding a
chart-type control. Those were the visible work, and together they took under two hours. The
expensive step was the one that produced nothing to look at — establishing _which question a
dataset answers_, so a block could refuse to draw when its settings and its data disagree. That
step was not a line item at all. So the total was not merely wrong, it was assembled out of the
wrong parts, and every other figure in that document was assembled the same way.

WHAT FOLLOWS FROM IT:

- **Price the correctness, not the plumbing.** Where a change touches figures a reader will act
  on, the cost is in deciding what is true and proving it — the mechanics that follow are usually
  the cheap half. An estimate whose line items are all mechanics has left out the work.
- **A refuted estimate is marked refuted where it lives**, not quietly superseded. A number in a
  document is read as a fact months later by someone who was not in the conversation, so the
  costing that carried this one now opens with its own refutation rather than being left to be
  found and believed.
- **Build in pieces that are separately usable and report what each one cost.** Five such pieces
  produced a measured figure for the sixth, which is the only kind of estimate this project now
  accepts.

## Acceptance sentences

- **The sentence goes into the issue before the repair, and is proved red first.** A sentence
  written after the fix describes the fix; a sentence written before describes the defect.
- **Name a file and a symbol, never a line number.** An allowlist keyed on `file:line` reported
  the same site as both a stale entry and a fresh violation the moment 42 lines were inserted
  above it — in one run.
- **Closed means the sentence is green AND the full gate is green on the tree you closed on.**
  Both lines pasted. A commit that mentions the number proves nothing.

### Run the open sentences at the end of a block — a recurring action, not a one-off

- **Take the acceptance sentence of every open issue and RUN it. Do not read it.** Reading tells
  you what someone believed when they wrote the issue; running tells you what is true on the tree
  today, and the two drift apart in BOTH directions.
- **The drift runs both ways, and only running catches either one.** The first time this was
  measured, the defect was a sentence standing green with no repair behind it — an assertion that
  could not fail. The second time it was the exact inverse: the work had landed and nobody closed
  the issue. So a backlog rots in two directions at once, and a reader sees neither.
- **What it costs, measured once (2026-08-28):** twenty open issues, five read-only agents of four
  issues each, **5 minutes and 17 seconds** of wall clock, in the background while other work
  continued. It closed three issues — #664, #260, #565 — each with the command output pasted into
  the issue as the evidence, and it sorted the other seventeen into _waiting on a decision_, _open
  with nothing to choose_, and one carrying no acceptance sentence at all (#500, archived under the
  closing rule).
- **How to run it so the verdicts are worth having.** Tell each agent to prefer RUNNING the thing
  the sentence names over reading code about it, and to paste the line the command printed.
  _"Looks implemented"_ is not a verdict. An issue whose sentence has several clauses and only some
  of them hold is OPEN, and the failing clause gets named. An issue that can only be closed by
  choosing between options is a decision for the owner, not a finding.
- **The subagent rule applies in full**: the sweep writes nothing and runs nothing that changes
  state, and its prompt names the forbidden commands outright — several of them read like
  inspection.

## A note ABOUT someone else's source becomes a source once nobody re-reads it

**Before you trust a comment that quotes a spec, open the spec. Quoting is not citing.**

A comment that says what an external document requires is a claim about that document. It was true
when it was written, if it ever was — and from then on it is read instead of the thing it points
at. The next reader has no way to tell a quotation from a paraphrase from a mistake, because all
three look like a citation.

**The measured case (31 August).** The report builder's title field carried this comment:

```
/* HER TITLE IS 21px ON A 6px RADIUS. Ours was 23 on 10 — two sizes up the ladder
   from her, and a corner from the card vocabulary on a field that is not a card. */
```

Her spec says `de rapporttitel (Newsreader 23px)`, and her own markup declares `font-size:23px`.
Both. So the field had been changed FROM her value TO a wrong one, under a comment asserting the
opposite, and every later reader — including the author — took the 21 as settled because it was
written down beside the code. It was found only by rendering her file and reading the property off
the element.

**It is the fourth of this family in a week.** The others: a code comment claiming her drawing has
no inner scroller while her markup has one; a comment recording a "use this" pill as hers when her
drawing has none; and a plan describing state that seventy merged PRs had moved
(`A plan says what would happen, never what did`). The shape is the same each time — a second-hand
statement outliving the first-hand one it summarises.

**What to do instead.**

- **Cite, do not quote.** Name the file and the section (`BOUWERSCHERM.md §2`), so the next reader
  can reach the source in one step. A comment that names its source invites checking; one that
  only asserts forbids it.
- **Where a number matters, put the number in a test, not in prose.** A comment saying "hers is
  23px" is unfalsifiable; an assertion that the rendered field measures 23px fails when it is
  wrong.
- **When the prose and the markup disagree, the markup is the reference** — the design harness's
  own rule, and the reason is the same: the drawing is first-hand and the description is not.
- **Suspect any comment that argues about a source rather than pointing at it.** "Ours was 23,
  two sizes up the ladder from her" is a defence. A defence is written when someone is changing
  something, which is exactly when the source is most worth re-reading.

## A resemblance check measures ONE state of ONE screen, on ONE commit

**Building against a delivered design has two measurements, and only one of them was being run.**
Gates test whether a RULE holds: a size is on the ladder, an amount above 11,5px is set in the
serif, a floating surface stands on the overlay token. Not one of them asks whether the screen
RESEMBLES the drawing it was built from. A screen can satisfy every rule the design system has and
look nothing like what the designer delivered — and nothing in the tree was asking.

**So the resemblance check is a step inside the block, not a milestone: build, then compare, then
continue.** Render her file and the running screen at the same viewport, read every visible
property off both sides — box, face, weight, leading, tracking, ink, ground, rule, radius, padding,
shadow — and hand over one list: in the drawing and correct · in the drawing and wrong · not in the
drawing and we have it.

**What it found the first time it was run (31 August 2026):** fourteen correct, twenty-seven wrong,
and ten things built that she never drew. The largest class was not sizes but FURNITURE — every
chart stood in a tinted, bordered, 14px-radius card containing two more cards, on a sheet where the
drawing has no card at all. Four surfaces printed the one date form the house rules forbid
everywhere. None of it was reachable by any gate, because none of it broke a rule.

**And this is what makes it a recurring step rather than a good afternoon.** That run measured

- **one of the seventeen delivered drawings**,
- **one of the eight states that drawing can be put into** — its own tweak panel offers a cover
  toggle, two paper sizes, a share state, an empty start, a drag state, a block with no data and a
  block whose source is missing — and
- **the tree at one commit**, with three more landing after it.

A report that does not print those three numbers reads exactly like a complete one, and a
comparison that ran once is indistinguishable from a comparison that is current.

**What follows.**

- **The comparison closes a build block.** Not "when the section is finished" — a block, because
  the block is the unit that already ends in a gate run and a report, and this is one more line in
  that report.
- **Its first sentence names the drawing, the state and the commit it measured.** That is the rule
  the measuring section above already states for a measurement directory, and it is the whole
  defence against a stale report being read as a current one.
- **It names what it did NOT measure**, in the shape the preflight's `NOT RUN` ledger uses: which
  delivered drawings were never opened, and which states of the ones that were.
- **Prefer the designer's own state switches over states you invent.** Her drawing already
  separates a block with no data from a block whose source is missing. Both sat in the file
  unrendered while the same distinction was being reasoned out from scratch on the build side.

**And "one state" is a bigger number than the switch panel says.** Catching the backlog up meant
counting what a delivery can actually be put into, and the tweak panel is the smallest of three
tiers: **21 declared tweaks** across the seventeen drawings, **42 conditional branches** of which
**31 are reachable only by clicking** (a menu, a dialog, a selection, an empty search result), and
**88 hover and focus declarations** that no still image has ever shown. One of those clicks holds a
whole dialog that a comparison report had already recorded as _"she does not draw it"_. Enumerate
all three tiers before writing down what a delivery contains.

---

## A comparer that cannot see a kind of element will tell you to delete it

**The failure is not a wrong number. It is a recommendation to demolish.** A resemblance check
answers three questions, and the third — _not in the drawing and we have it_ — is the one that ends
in a deletion. Its evidence is an ABSENCE on the designer's side, and an absence is also exactly
what a reader returns for a kind of element it cannot see. The two are indistinguishable in the
output.

**Measured, twice in one run (31 August 2026).** The reader walked the DOM and took each element's
own text nodes.

- **It could not see form controls.** An `<input>` carries its text in a property, and the
  design-canvas format writes the authored value as a `defaultvalue` attribute its own runtime never
  applies — so her file renders two blank strips where the report title and its description are. The
  reader reported them absent on her side and present on ours. The finding that follows is _"we
  built a 23px title she never drew"_, and the advice is to remove it. It is the field her spec
  names in its **first sentence** about that band.
- **It could not see `opacity: 0`.** It tested `display` and `visibility`. The `···` inside a page
  chip is transparent until the chip is hovered — which is precisely what her section asks for — so
  it read as permanently visible on our side and absent on hers. A second phantom finding, about the
  one control that already implemented her rule.

**So before comparing two documents, prove the reader sees every kind of element they use.** The
cheap form is one pass per side: list every tag that paints (`document.querySelectorAll("*")`,
filtered to those with text, a background, a border or a shadow) and check the reader's output
covers each tag at least once. A tag present in the DOM and missing from the output is a blind spot,
not a difference.

**And treat the third question asymmetrically.** _In the drawing and wrong_ is a comparison of two
readings and survives a partially blind reader — both sides go through the same one. _Not in the
drawing and we have it_ rests on a single reading of one side, so it must be **proved on her side**:
open her markup and confirm the thing is genuinely not there, rather than accepting the reader's
silence. Silence is the reader's default answer, and demolition is not reversible through the same
gate that let the code in.

This is the fifth entry of the family in _"Test the instrument before you trust it"_ above — a
selector that matched nothing, an assertion that could not fail, a probe too simple to reproduce the
defect, a gate whose own reader was wrong, a scan that could not see through a helper. The
difference here is what the blind spot BUYS: the other four produced a wrong reading that a
re-measurement corrects. This one produces an argument, and the argument is for removing working
code.

---

## A comparer that treats the two sides differently reports itself

**One line, on one side.** A harness that renders a design beside the running app parked the pointer
after our recipe ran — `await page.mouse.move(0, 0)`, so a stray hover could not contaminate a
resting measurement — and the reference block above it had no such line. The two sides were
therefore read under different conditions.

The first hover state it measured came back _"she draws the insert line, we draw nothing"_, about a
line that draws correctly: parking the pointer fired `mouseleave` before the DOM was read. And the
line protected nothing, because every state opens a fresh page where the pointer already starts at
0,0 — so on a click state it was a no-op and on a hover state it was the whole result.

**The rule: anything a comparison harness does to ONE side, it does to both, or it does to
neither.** Setup, teardown, waits, scroll position, viewport, theme, locale, and where the pointer
is. A difference that only one side is subjected to is not a difference between the two documents.

**And a modifier has to be on the EVENT, not on the keyboard.** The same run reached for a
multi-selection with `page.keyboard.down("Shift")` around a programmatic `.click()`. A synthesized
click carries `shiftKey: false` whatever the keyboard is doing, so the additive branch read false,
the second click merely moved the selection, and the state came back looking single — which would
have been written down as _"the multi-selection branch is not drawn"_, about a branch that draws.
`dispatchEvent(new MouseEvent("click", {shiftKey: true}))` is the gesture; holding a key is not.

These are the sixth and seventh entries of the family in _"Test the instrument before you trust
it"_. What both share with the fifth is the direction of the error: a blind instrument does not
report "I could not tell". It reports an absence in the thing being measured.

---

## Rendering a comparison is not the same as looking at it

**The last step of any visual block is to render both sides, OPEN the images, and only then report
it done.** Not "the four instructions were carried out" — "I looked at the two pictures and ours
now reads like hers." Until that has happened the block is not finished, however green the gate is.

**Where this comes from.** A block delivered on 1 September produced seven image pairs, wrote them
to disk, and reported four areas complete. The pairs were never opened. The owner opened them and
the screen still did not resemble the design — and everything he could see in three seconds was
visible in files that had been sitting on disk the whole time: a dotted grid and a dotted plot box
around two bars where she draws two axis lines; bars three times her width; a legend mark that was
an 8px circle in one block and a 9px square in the next; a shelf whose first four rows were the
same report with the same picture; a percentage column printing `41%` above `7,9%`.

**It is the same defect as the chart with height zero, one level up.** That chart passed everything
that asked _does the element exist_ and drew nothing, because no check asked _what is in it_.
Rendering an image and not opening it asks the first question about the picture and never the
second. The measurement was performed; the looking was not.

**Why measuring cannot be the substitute.** A property comparison walks pairs — an element on her
side against the same element on ours. Anything that exists on ONE side has no pair and is
therefore outside every measurement: the apparatus around our chart had nothing to be compared
against, and neither did the amount column on hers. Four rounds of measurement found neither.
Three seconds of looking found both.

**The question to ask of the pair, and it is not a property question:** if someone saw these two
for three seconds, what would they say is different? Where does the eye go, what reads calm and
what busy, what reads as one thing and what as loose pieces. Then work backwards to the structural
cause — usually an ordering, a rhythm or a grouping that one side has and the other does not, not
a number that is four pixels out.

**And the standing rule the answer keeps producing:** she repeats ONE unit and leaves the rest out;
the failure mode on our side is to vary the unit and add. Every deviation found this way has fitted
that sentence — two legend marks for one job, three "selected" styles in one panel, an apparatus
around a picture she draws bare. Check it explicitly, per area, before reporting anything done.

---

## Looking and measuring each find what the other cannot

**Neither one is the safe default. Run both, and treat a finding from either as a reason to run the
other.** The section above ("Rendering a comparison is not the same as looking at it") is one half
of this; here is the half that completes it.

**What looking found that measuring could not.** A property comparison walks PAIRS — an element on
her side against the same element on ours — so anything that exists on only one side has no pair
and is outside every measurement. Four rounds of measurement missed an apparatus drawn around a
chart she draws bare, and missed an amount column she has and we did not.

**What measuring found that eleven rounds of looking could not.** On 2 September, after eleven
rounds of opening pictures of a rebuilt report builder, the gate refused it on R26
(`check-floating-ground.mjs`): a floating panel was standing on a card ground instead of the
overlay ground. Every one of those eleven rounds had been looked at in the LIGHT theme, where a
card and the overlay are near enough that nothing reads as wrong. In dark, the overlay ground is
LIGHTER than every card — so the panel was painted the same colour as the paper it floats over and
read as having landed on it. No amount of further looking in one theme would ever have found it,
because in that theme there was nothing to see.

**So the fixed form of the looking step is BOTH THEMES.** Every image pair, every screenshot round,
every "open it and say what is different" — light and dark, on the same state. A design that has
only been seen in one theme has been seen in half the app, and it is the unseen half where the
token that is wrong hides, because a token used correctly and a token used incorrectly can be
almost the same colour in one theme and opposite in the other.

**And the tell that you are relying on one of the two too heavily:** a gate that goes red on
something you have been looking at all day, or a pair of pictures that shows something no
measurement reported. Both are the same signal — the other instrument was not run — and both are
cheap to answer.

---

## Related

`docs/rules/config-and-conventions.md` holds the commands and the gate's modes.
