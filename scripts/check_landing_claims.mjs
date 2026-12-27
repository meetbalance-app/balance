#!/usr/bin/env node
/**
 * check-landing-claims — a privacy or encryption promise on the landing page must have a
 * mechanism in the code behind it.
 *
 * WHY THIS EXISTS. On 2026-08-04 the landing page said, in three languages and in JSON-LD:
 * "Balance Cloud is zero-knowledge: your device encrypts your budget … the server holds your
 * data but can't read it." None of it was built. There is no client-side encryption anywhere in
 * `frontend/src` or `landing/src`; `Transaction.amount` is a plain Float column that the server
 * SUMS in SQL (`money_agg.py`), which only works on readable figures; and the only at-rest
 * encryption is a Fernet key derived from `SECRET_KEY`, which lives in `backend/.env` ON THE
 * SERVER. The claim was the exact inverse of the architecture, in the present tense, on a page
 * taking money.
 *
 * It was found by accident — a knowledge-graph run put "Client-side encryption claim" next to
 * "SECRET_KEY (at-rest encryption key)" as a surprising connection. Nothing was watching that
 * seam, and copy is rewritten far more often than architecture is.
 *
 * WHAT THIS CHECKS, and it is deliberately narrow: a fixed list of STRONG claims — the ones that
 * assert the operator cannot read the data — must not appear in landing copy. Each is paired
 * with the fact that contradicts it, so the failure message says why rather than just "banned
 * word". Weak-but-true claims ("encrypted backups", "read-only bank access") are NOT listed:
 * they have mechanisms, and a gate that fires on them would be noise. Since #1282 (a) the list also
 * holds one promise about filing: that machine learning files your transactions, or that Balance
 * asks "when confidence is low" — `automatic_filing.py` does neither. Since #1991 it also holds the
 * security contact to the repository-public switch (`securityContactFindings` below): a reporting
 * route that answers 404 is a promise too.
 *
 * WHAT IT DOES NOT COVER, because a gate that hides its reach goes blind:
 *  - It reads the landing SOURCE **and the BUILT ARTEFACT** (`landing/dist`, JS bundles
 *    included). Reading the source alone is how this gate stood green through #735: the claim
 *    was removed from `copy.ts` on 5 August by `1cf69843` and the box kept serving a build from
 *    24 July, so for three weeks the gate was right about the source and the reader was being
 *    lied to. Copy that reaches a reader another way — a blog post, an app-store listing, a
 *    screenshot — is still outside it.
 *  - It cannot see the box. A local `dist` proves only that the LAST LOCAL BUILD is clean; the
 *    server can still serve an older one. That is the actual #735 defect, and it is closed by
 *    `scripts/smoke_public.sh`, which probes the live origin every two hours.
 *  - It matches PHRASES, not meaning. "the server cannot decrypt your budget" is caught;
 *    an equivalent sentence built from words not on this list is not. The list is a tripwire on
 *    the known claims, not a semantic judge.
 *  - It cannot tell whether a mechanism was BUILT later. If client-side encryption ever lands,
 *    the pairing note below has to be revisited by hand — deliberately, so the claim and its
 *    proof are reconnected by a person rather than by a regex going quiet.
 *
 * Exit 1 on findings, 0 on pass. stdlib only, no deps.
 */
import { existsSync, readFileSync, readdirSync, realpathSync, statSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "..");
const LANDING = resolve(ROOT, "landing");

/**
 * The banned claims. `why` is printed on a hit and names the code that contradicts it — the
 * point is that whoever writes the copy learns the architecture, not just that a word is on a
 * list.
 */
export const CLAIMS = [
  {
    re: /zero[-\s]?knowledge/i,
    why:
      "there is no client-side encryption in landing/src or frontend/src, and the server sums\n" +
      "      Transaction.amount in SQL (backend/app/services/money_agg.py) — which only works on\n" +
      "      readable figures. Zero-knowledge would mean every aggregation moves to the browser.",
  },
  {
    re: /\b(key|sleutel|Schl(ü|ue)ssel)\b[^.!?]{0,60}\b(never leaves|blijft op|verlaat[^.!?]{0,20}nooit|verl(ä|ae)sst[^.!?]{0,20}nie)\b/i,
    why:
      "the encryption key is SECRET_KEY in backend/.env, on the server (backend/app/core/config.py).\n" +
      "      Nothing derives a key on the reader's device.",
  },
  {
    re: /\b(can'?t|cannot|can not|niet kunnen|kan (die |het |ze )?niet lezen|nicht lesen)\b[^.!?]{0,40}\b(read|lezen|lesen)\b|\b(server|wij|ik|I)\b[^.!?]{0,40}\bcan'?t read\b/i,
    why:
      "the server reads every figure: categorisation, budgets, insights, the transfer matcher and\n" +
      "      the assistant all query plaintext amounts. Say what protects the data instead.",
  },
  {
    re: /\b(sealed data|verzegelde gegevens|versiegelte Daten)\b/i,
    why:
      "rows are stored in the clear; only the TOTP secret, notification targets and backup\n" +
      "      archives are Fernet-encrypted (backend/app/core/security.py).",
  },
  {
    // Both word orders: "your device encrypts" and "encrypted on your device". ADR-0023 names the
    // second, and the first half alone never matched it.
    re: /\b(your device|je apparaat|dein(em)? Ger(ä|ae)t)\b[^.!?]{0,40}\b(encrypts|versleutel[dt]|verschl(ü|ue)sselt)\b|\b(encrypted|versleuteld|verschl(ü|ue)sselt)\b[^.!?]{0,40}\b(on|op|auf)\s+(your|je|jouw|deinem)\s+(device|apparaat|Ger(ä|ae)t)\b/i,
    why: "no code on the reader's device encrypts anything — grep for crypto.subtle returns nothing.",
  },
  {
    // ADR-0023 bans the word as a claim and allows a negation ("not end-to-end encrypted, and we
    // say so"); the lookbehind is what keeps that sentence writable.
    re: /(?<!\b(?:not|no|niet|geen|nicht|kein|keine|keinen)\s)\b(end[-\s]to[-\s]end|eind[-\s]tot[-\s]eind|Ende[-\s]zu[-\s]Ende)\b/i,
    why:
      "nothing encrypts on the reader's side before sending, so there is no end to encrypt from:\n" +
      "      the server holds the keys (derived from SECRET_KEY by derive_fernet) and reads every\n" +
      "      row. ADR-0023.",
  },
  {
    re: /\b(ciphertext|cijfertekst|Chiffrat|Geheimtext)\b/i,
    why:
      "a breach of the server hands over readable rows: descriptions, counterparties and amounts\n" +
      "      are plain columns on the Transaction model because categorisation reads them on the\n" +
      "      server. ADR-0023.",
  },
  {
    // #1118 — the Cloud card said "no key of your own needed" for a year. Bank sync is bring-your-
    // own Enable Banking key on self-hosted and Cloud alike (decision of 14 September 2026, #1142):
    // no operator app in unrestricted mode exists and no review for one was requested.
    re: /\b(no key of your own|without a key of your own|geen eigen sleutel|zonder eigen sleutel|ohne (einen )?eigenen Schl(ü|ue)ssel)\b/i,
    why:
      "bank sync runs on the reader's own Enable Banking registration on every edition — the\n" +
      "      backend signs with the key uploaded on this box (backend/app/services/enable_banking.py),\n" +
      "      and no operator-side key exists (docs/self-hosting/enable-banking.md). A sync 'without a\n" +
      "      key of your own' promises a contract nobody holds.",
  },
  {
    // #1108 — eighteen sites in three languages said every backup is encrypted. Only the DOWNLOAD
    // is: `.bkp` is a Fernet archive under SECRET_KEY (system.py); the nightly copy in
    // data/backups/auto/ is a plain `VACUUM INTO` (main.py), protected by file permissions and
    // nothing else (#1124 is the issue that would change that). A determiner plus "backup(s)" and
    // an encryption word in one sentence, either order, is the shape of the claim — the singular
    // too ("your backup is encrypted" is what gets written next time) — unless that backup is
    // the download ("your backup download", "the backup you download", "die je downloadt",
    // "das du herunterlädst"), which is the true sentence and must stay writable.
    re: /\b(every|all|each|your|the|elke|alle|iedere|je|jouw|de|jedes|deine?|das|die)\s+back-?ups?\b(?![^.!?]{0,25}(download|herunterl))[^.!?]{0,40}\b(encrypted|sealed|versleuteld|verzegeld|verschl(ü|ue)sselt)\b|\b(encrypts?|encrypted|versleutelt|versleuteld|verschl(ü|ue)sselt)\s+(every|all|each|your|elke|alle|iedere|je|jouw|jedes|deine?)\s+back-?ups?\b(?![^.!?]{0,25}(download|herunterl))/i,
    why:
      "only the backup you DOWNLOAD is encrypted — a Fernet `.bkp` under SECRET_KEY\n" +
      "      (backend/app/api/v1/endpoints/system.py). The nightly copy in data/backups/auto/ is a\n" +
      "      plain database file (backend/app/main.py, VACUUM INTO). Say 'your backup download'.",
  },
  {
    // #1747 — the Dutch founding page said "je geheimen en de back-up die je downloadt zijn
    // versleuteld opgeslagen" while the English and German named the three things that are.
    // "Your secrets" and an encryption word in one sentence, either order, is the shape of it.
    re: /\b(your secrets|je geheimen|jouw geheimen|deine Geheimnisse)\b[^.!?]{0,80}\b(encrypted|versleuteld|verschl(ü|ue)sselt)\b|\b(encrypts?|encrypted|versleutelt|versleuteld|verschl(ü|ue)sselt)\b[^.!?]{0,20}\b(your secrets|je geheimen|jouw geheimen|deine Geheimnisse)\b/i,
    why:
      "only the two-factor secret, the SimpleFIN access, the notification channels and the backup\n" +
      "      download are Fernet-encrypted (backend/app/core/security.py). The Enable Banking key and\n" +
      "      the copilot API key are secrets too, and they are plain files on the server (the uploaded\n" +
      "      .pem, backend/.env). Name the four.",
  },
  {
    // #1282 (a), the owner's addendum of 25 September 2026: the categorization section said
    // Balance files "using rules, transaction history and machine learning". A sentence about
    // filing that names machine learning, either word order, is the shape of it; a sentence that
    // names machine learning for anything else stays writable.
    re: /\b(categori[sz]\w*|files?|filed|filing|sorts?|sorted|indeel\w*|ingedeeld|deelt\b[^.!?]{0,60}\bin|kategorisier\w*|einsortier\w*|zuordn\w*|ordnet\b[^.!?]{0,60}\bzu)\b[^.!?]{0,100}\b(machine[-\s]learning|maschinell\w*\s+Lernen)\b|\b(machine[-\s]learning|maschinell\w*\s+Lernen)\b[^.!?]{0,60}\b(categori[sz]\w*|files?|sorts?|deelt|indeelt|kategorisier\w*|sortiert)\b/i,
    why:
      "no model files a transaction. Balance files a row by itself only for a rule (the reader's\n" +
      "      own or one it ships), a remembered correction or an internal transfer, or for an engine\n" +
      "      answer in TRUSTED_PAIRS, the stage and bank code pairs that measured 98 % right (a known\n" +
      "      shop, a type-of-business word; backend/app/services/automatic_filing.py); the external\n" +
      "      model can only hold a row back. Say what it files on, and that it asks the rest.",
  },
  {
    // The same section's second sentence: Balance asks "when confidence is low". It asks when the
    // answer is outside the measured pairs, whatever the engine's confidence in it.
    re: /\bwhen (its |the )?confidence is low\b|\bis het niet zeker\b|\bist es sich nicht sicher\b/i,
    why:
      "what Balance asks about is decided by the pair that produced the answer, not by a confidence\n" +
      "      score: every answer outside TRUSTED_PAIRS becomes a question, however sure the engine was\n" +
      "      (backend/app/services/automatic_filing.py, held_reason).",
  },
];

/**
 * Every landing file whose text a reader can end up seeing — SOURCE and BUILT.
 *
 * The two halves want different extensions. In source the copy is `.ts`; in `dist` it is a
 * minified `.js` bundle plus the prerendered `.html`, and the JS bundle is where #735 actually
 * lived. Walking `dist` with the source's extension list would have found the HTML and missed
 * the bundle, which is a gate that reports a number and covers less than it says.
 */
function landingFiles(dir, extensions, skip = []) {
  const out = [];
  const walk = (d) => {
    for (const name of readdirSync(d)) {
      if (name === "node_modules" || name === ".git" || skip.includes(name)) continue;
      const full = join(d, name);
      if (statSync(full).isDirectory()) walk(full);
      else if (extensions.test(name)) out.push(full);
    }
  };
  walk(dir);
  return out;
}

/**
 * Every claim in one file's text, with the line it starts on — read per PARAGRAPH (#1594).
 *
 * Read line by line, a claim a formatter wrapped ("encrypted" at the end of one JSX line, "on your
 * device." at the start of the next) was two halves, and neither half matched. A paragraph is the
 * lines up to a blank one, each trimmed and joined with one space, so the indentation a wrap adds
 * does not count against a pattern's `{0,40}`. A blank line still ends one, so two paragraphs are
 * never read as one sentence.
 */
export function findClaims(text) {
  const found = [];
  const lines = text.split("\n");
  let start = 0;
  while (start < lines.length) {
    if (!lines[start].trim()) {
      start++;
      continue;
    }
    let end = start;
    let joined = "";
    const offsets = [];
    for (; end < lines.length && lines[end].trim(); end++) {
      if (joined) joined += " ";
      offsets.push(joined.length);
      joined += lines[end].trim();
    }
    for (const claim of CLAIMS) {
      const m = claim.re.exec(joined);
      if (m)
        found.push({
          line: start + offsets.findLastIndex((offset) => offset <= m.index) + 1,
          hit: m[0],
          why: claim.why,
        });
    }
    start = end;
  }
  return found;
}

/**
 * THE SECURITY CONTACT NAMES ONLY A ROUTE THAT ANSWERS (#1991). While the repository is private,
 * GitHub's private vulnerability reporting form and the SECURITY.md on GitHub both answer 404, and
 * security.txt named the form first. `REPO_PUBLIC` in landing/src/config.ts is the switch. Off: no
 * field of a security.txt (source or built) names a GitHub address, each has a mail Contact, and
 * SECURITY.md names the mail address before the form. On: nothing is held here, and the order goes
 * back by hand on the day of the flip (the owner's line in #1825). A switch this cannot read is a
 * finding, never a pass. Takes the texts: `{ config, securityMd, securityTxt: { path: text } }`.
 */
export function securityContactFindings({ config, securityMd, securityTxt }) {
  const on = /^export const REPO_PUBLIC: boolean = (true|false);$/m.exec(config ?? "");
  if (!on)
    return [
      {
        file: "landing/src/config.ts",
        line: 0,
        hit: "REPO_PUBLIC",
        why: "cannot read `export const REPO_PUBLIC: boolean = true|false;` — the switch the security contact is held to.",
      },
    ];
  if (on[1] === "true") return [];
  const found = [];
  for (const [file, text] of Object.entries(securityTxt)) {
    let mail = false;
    text.split("\n").forEach((raw, at) => {
      const field = raw.trim();
      if (!field || field.startsWith("#")) return;
      if (/^contact:\s*mailto:/i.test(field)) mail = true;
      if (/github\.com/i.test(field.slice(field.indexOf(":") + 1)))
        found.push({
          file,
          line: at + 1,
          hit: field,
          why:
            "the repository is private (REPO_PUBLIC is off), so this GitHub address answers 404: the\n" +
            "      advisory form is not on and SECURITY.md is not readable. Name the mail address alone.",
        });
    });
    if (!mail)
      found.push({
        file,
        line: 0,
        hit: "no Contact: mailto:",
        why: "while the repository is private the mail address is the one route that answers; name it.",
      });
  }
  const md = securityMd ?? "";
  const form = md.indexOf("/security/advisories/new");
  const mailAt = md.search(/[\w.+-]+@[\w-]+(\.[\w-]+)+/);
  if (form >= 0 && (mailAt < 0 || form < mailAt))
    found.push({
      file: "SECURITY.md",
      line: md.slice(0, form).split("\n").length,
      hit: "the GitHub advisory form before the mail address",
      why: "the form answers 404 while the repository is private (REPO_PUBLIC is off): name the mail address first.",
    });
  return found;
}

/**
 * A PAGE'S HEAD NAMES THE REPOSITORY ONLY WHILE IT ANSWERS (#2874). The JSON-LD in each page's head
 * (`sameAs`, `softwareLicense`) linked the repository on GitHub, a 404 while it is private; the
 * links in the page follow `REPO_PUBLIC` already (components/Shared.tsx). Off: no page's `<head>`,
 * source or built, names a github.com address. On: nothing is held, and the day of the flip puts
 * the repository back by hand, as it does for security.txt. A switch this cannot read is a finding.
 * Takes the texts: `{ config, pages: { path: html } }`.
 */
export function repositoryHeadFindings({ config, pages }) {
  const on = /^export const REPO_PUBLIC: boolean = (true|false);$/m.exec(config ?? "");
  if (!on)
    return [
      {
        file: "landing/src/config.ts",
        line: 0,
        hit: "REPO_PUBLIC",
        why: "cannot read `export const REPO_PUBLIC: boolean = true|false;` — the switch a page's head is held to.",
      },
    ];
  if (on[1] === "true") return [];
  const found = [];
  for (const [file, html] of Object.entries(pages)) {
    const end = html.search(/<\/head>/i);
    const head = end < 0 ? html : html.slice(0, end);
    head.split("\n").forEach((raw, at) => {
      if (/github\.com/i.test(raw))
        found.push({
          file,
          line: at + 1,
          hit: raw.trim(),
          why: "the repository is private (REPO_PUBLIC is off), so this GitHub address answers 404: leave it out of the head.",
        });
    });
  }
  return found;
}

const SRC = resolve(LANDING, "src");
const DIST = resolve(LANDING, "dist");
const hasDist = existsSync(DIST);
const readIfThere = (file) => (existsSync(file) ? readFileSync(file, "utf8") : null);

function main() {
  /* Source keeps ts/tsx/html; the built tree adds the JS bundles. The tracked HTML lives beside
     src in `landing/`, `landing/nl/`, `landing/de/` and `landing/founding/**` — each carrying its
     own JSON-LD copy — so the whole landing tree is walked for `.html` with dist and public
     excluded. Until #1108 only the root `index.html` was read here: five of the six JSON-LD files
     reached this gate through `dist` alone, which a fresh checkout does not have. */
  const sourceFiles = [
    ...landingFiles(SRC, /\.(ts|tsx|html)$/),
    ...landingFiles(LANDING, /\.html$/, ["src", "dist", "public"]),
  ];
  const builtFiles = hasDist ? landingFiles(DIST, /\.(js|html)$/) : [];

  const findings = [];
  let scanned = 0;
  for (const file of [...sourceFiles, ...builtFiles]) {
    const text = readFileSync(file, "utf8");
    scanned++;
    // This file names the claims in order to ban them; it must not report itself.
    for (const found of findClaims(text)) findings.push({ file: relative(ROOT, file), ...found });
  }

  // The source security.txt and the copy vite put in dist, which is the one a box serves.
  const securityTxt = {};
  for (const dir of [resolve(LANDING, "public"), DIST]) {
    const file = join(dir, ".well-known", "security.txt");
    const text = readIfThere(file);
    if (text !== null) securityTxt[relative(ROOT, file)] = text;
  }
  const config = readIfThere(resolve(SRC, "config.ts"));
  const contacts = [
    ...securityContactFindings({
      config,
      securityMd: readIfThere(resolve(ROOT, "SECURITY.md")),
      securityTxt,
    }),
    ...repositoryHeadFindings({
      config,
      pages: Object.fromEntries(
        [...sourceFiles, ...builtFiles]
          .filter((file) => file.endsWith(".html"))
          .map((file) => [relative(ROOT, file), readFileSync(file, "utf8")]),
      ),
    }),
  ];

  const print = (f) => {
    console.error(`  - ${f.file}:${f.line}  "${f.hit}"`);
    console.error(`      ${f.why}\n`);
  };
  if (findings.length) {
    console.error(
      `[landing-claims] ${findings.length} promise(s) the code does not keep:\n`,
    );
    findings.forEach(print);
    console.error(
      "A privacy claim on a page that takes money is a credibility question, not a copy question.\n" +
        "Say what is TRUE and still strong: self-hosted, the server is the reader's own and nobody\n" +
        "else can reach it; on the hosted tier, say plainly that the operator can, and what protects\n" +
        "it — encrypted secrets, encrypted backups, read-only bank access, nothing sold or mined.",
    );
  }
  if (contacts.length) {
    console.error(`[landing-claims] ${contacts.length} repository-public finding(s):\n`);
    contacts.forEach(print);
    console.error(
      "GitHub's routes go back first only once the repository is public and its private vulnerability\n" +
        "reporting is on; that day REPO_PUBLIC in landing/src/config.ts goes to true (#1825).",
    );
  }
  if (findings.length || contacts.length) process.exit(1);

  console.log(
    `[landing-claims] ${scanned} landing file(s) — ${sourceFiles.length} source, ` +
      `${builtFiles.length} built — no promise the architecture does not keep.`,
  );
  console.log(
    `  security contact: ${Object.keys(securityTxt).length} security.txt file(s) and SECURITY.md ` +
      "held to the repository-public switch (#1991), and every page's head (#2874).",
  );
  console.log(
    "  NIET GEDEKT: it matches PHRASES rather than meaning, and cannot tell whether a mechanism\n" +
      "  was built later — if client-side encryption ever ships, the pairings in this file must be\n" +
      "  revisited by hand.",
  );
  if (!hasDist) {
    console.log(
      "  NIET GEMETEN: landing/dist does not exist, so the BUILT artefact was not read. That is\n" +
        "  the half #735 needed — a source this gate calls clean can still be served as an older\n" +
        "  build. Run `cd landing && npm run build` before trusting a green run here.",
    );
  } else {
    console.log(
      "  NIET GEMETEN: the SERVED artefact. A clean local dist does not mean the box serves it —\n" +
        "  that is `scripts/smoke_public.sh`, against the live origin.",
    );
  }
}

/* Run as a script only. The test imports CLAIMS to hold each pattern to the sentences it must and
   must not catch, and an import must neither walk the landing tree nor exit the test runner. The
   path is compared through realpath because a guard that misreads its own path skips the scan,
   and this gate would then pass having read nothing. */
if (process.argv[1] && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) main();
