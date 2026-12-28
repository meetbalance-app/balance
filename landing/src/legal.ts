import { CLOUD_LEGAL_ENABLED, PRIVACY_ENABLED, REPO_PUBLIC, WAITLIST_ENABLED } from './config';
import type { LegalPage } from './urls';

/* ─── The legal pages' text (#487) ─────────────────────────────────────────────
   ENGLISH ON EVERY LOCALE until it is translated, by the owner's decision of 7 September 2026; a
   Dutch or German page says so in its own language (`legal.englishOnly` in copy.ts).

   A DRAFT, NOT LEGAL ADVICE. It follows the designer's delivery of 7 September
   (`balance-juridisch`), with every sentence about what Balance does checked against the code and
   corrected where her draft said otherwise. What only the owner can supply — a name, an address,
   a number, a provider, a period — is a PLACEHOLDER: capitals between square brackets.
   `components/Legal.tsx` shows each one marked, so an unfilled detail cannot pass for a real one,
   and scripts/check_legal_pages.mjs fails a built page that shows one bare. A lawyer writes or
   reads the text of the terms and the imprint before their switch (config.ts) is turned on.

   THE PRIVACY STATEMENT COVERS THE PUBLIC SITE AND THE WAITLIST, AND NOTHING ELSE YET (the owner's
   decision of 6 October 2026, #487). The public release goes out without founding payments and
   before the Chamber of Commerce registration, so it names no Balance Cloud processing, no founding
   payment, no Mollie and no KvK number; the Cloud rows left it with that decision and come back
   with Cloud, from this file's history. The owner put it on the site on 28 December 2026 with
   his name and no postal address, in his own words and before a lawyer read it. It says what the
   site does today: GitHub serves it, and the waitlist's rows stand only while the waitlist does. A
   detail still open is a placeholder, and the privacy page stays out of the build while any placeholder
   is open in it: vite.config.ts refuses to build it (scripts/legal-placeholders.mjs).

   WHEN THE BALANCE CLOUD ROWS COME BACK THEY STATE THE CODE'S DEFAULTS (backend/app/core/config.py),
   as they did before they left, and as the terms still do: sign-in attempts
   kept 90 days, the activity log 30, a copilot conversation 180 days after its last use, seven
   nightly backups, a session of at most 30 days. A Cloud that runs with other values makes this
   text untrue, so changing one of them there is changing a sentence here. The same holds for the
   numbers that live elsewhere (#487, 1 October 2026): five pre-update copies (the update script),
   the short numbers a category proposal may still carry (services/model_proposals.py), and the copy
   of the ledger the browser uses for a day (the frontend's components/providers.tsx and
   public/sw.js), and the 30 days an off-site copy is kept (scripts/backup_offsite.sh, #1908). That
   script is OFF by default; the backups row, the storage provider in "Who else sees it" and the
   backups sentence of the terms say the Cloud switches it on, and a Cloud that does not makes them
   untrue. Two more things make the 30 days true, and neither is in the script: the storage behind
   it deletes for real, keeping no versions, trash or recycle bin (backup-and-recovery.md), and
   removing a customer's installation deletes its copies there too, because the prune stops with
   the installation and the erase script (backend/scripts/erase_instance.py) does not reach them.

   `updated` is the day a document's text last changed, and the date its page shows at the top:
   change it with the text. */

export type LegalBlock =
  | { kind: 'p'; text: string }
  /** Her "In short" box: the core in a few lines, each behind a tan dot. */
  | { kind: 'short'; items: string[] }
  /** Two cards side by side, a label over a paragraph. */
  | { kind: 'cards'; items: [label: string, body: string][] }
  /** Her data table under a caption: Data · Purpose · Basis · Kept. */
  | { kind: 'table'; caption: string; rows: [data: string, purpose: string, basis: string, kept: string][] }
  /** Her list of parties: a name beside what it does, hairlines between. */
  | { kind: 'list'; items: [name: string, what: string][] };

interface LegalSection {
  title: string;
  blocks: LegalBlock[];
}

export interface LegalDoc {
  title: string;
  intro: string;
  /** YYYY-MM-DD. */
  updated: string;
  sections: LegalSection[];
}

/** A placeholder: capitals between square brackets, as in `[KVK NUMBER]`. One capture group, so
    `split` hands back the text and the placeholders in turn. */
export const PLACEHOLDER = /(\[[A-Z][A-Z0-9 ,:.\/-]*\])/;

/* THE VISITOR COUNTER IS A BUILD-TIME CHOICE (umami.ts), so the page says what THIS build loads
   instead of promising there is none. Member access, for the reason umami.ts gives: a build without
   the variables carries no trace of them. */
const COUNTER_HOST = ((): string => {
  const src = import.meta.env.VITE_UMAMI_SRC;
  if (!src || !import.meta.env.VITE_UMAMI_ID) return '';
  try {
    return new URL(src, 'https://meetbalance.app').host;
  } catch {
    return src;
  }
})();

const WAITLIST_ROWS: [string, string, string, string][] = [
  ['The waitlist: your e-mail address, your language, and when you confirmed it with the button on the page our mail links to', 'One note when Balance Cloud opens', 'Consent', 'Until you unsubscribe, which every mail lets you do; at the latest 30 days after that note, or 24 months after you confirmed if Balance Cloud does not open. An address that is not confirmed within seven days is removed. After that a week longer in the nightly backups, and in the copies made before an update until five more updates have run'],
  ['After you unsubscribe: an unreadable fingerprint of your address, and the date', 'Make sure the address is not put on the list again unless you confirm it yourself', 'Legitimate interest', '24 months, or 30 days after the note that Balance Cloud is open, whichever comes first'],
];

const PRIVACY: LegalDoc = {
  title: 'Privacy',
  intro: 'What happens to your data on this website — and what does not, because you can also run Balance yourself.',
  updated: '2026-12-28',
  sections: [
    {
      title: 'In short',
      blocks: [{
        kind: 'short',
        items: [
          'Run Balance yourself and we never see your data. This statement covers this website only.',
          'We sell nothing, we mine nothing, and there are no advertising trackers.',
        ],
      }],
    },
    {
      title: 'Who is responsible',
      blocks: [{
        kind: 'p',
        text: 'This website is run by Mark Frelink, in the Netherlands. For anything about your data, write to info@meetbalance.app.',
      }],
    },
    {
      title: 'What we process, and why',
      blocks: [
        { kind: 'p', text: 'One row per kind of data: what it is, what it is for, on what legal basis, and how long it is kept.' },
        {
          kind: 'table',
          caption: 'On this website',
          rows: [
            ['Your visit: your network address, the page asked for, the time', 'Send you the page, keep the site running, stop abuse', 'Legitimate interest', 'We keep no log of visits and cannot see one. GitHub, which serves these pages, records the network address of each visitor for security, and its privacy statement says how long'],
            ['Your e-mail, if you write to us: your address and what you say', 'Answer you', 'Legitimate interest', 'As long as it takes to answer you; ask, and we remove it sooner'],
            ...(WAITLIST_ENABLED ? WAITLIST_ROWS : []),
          ],
        },
        { kind: 'p', text: 'The demo runs entirely in your own browser, on an invented household. What you do in it is sent to nobody, and most of it is gone when you close the page; its settings, such as the language and the theme, stay in your browser until you clear them.' },
      ],
    },
    {
      title: 'Who else sees it',
      blocks: [
        { kind: 'p', text: 'Two companies help run this website. Both can process data in the United States, and each says in its own privacy statement how it protects it.' },
        {
          kind: 'list',
          items: [
            ['GitHub, part of Microsoft, United States', 'Serves the pages of this website, and sees your network address when you open one. See docs.github.com, under GitHub General Privacy Statement.'],
            ['Apple, with iCloud Mail', 'Carries the e-mail between you and us.'],
            ...(COUNTER_HOST
              ? [[`Umami, at ${COUNTER_HOST}`, 'Counts visits to this website. It receives your network address and the page you open.'] as [string, string]]
              : []),
          ],
        },
      ],
    },
    {
      title: 'Cookies',
      blocks: [
        { kind: 'p', text: 'This website sets no cookies. It remembers one thing in your browser, and only when you pick a language: that choice, so your next visit opens in it. The demo keeps its own settings there too, as section 3 says.' },
        {
          kind: 'p',
          text: COUNTER_HOST
            ? `Visits are counted with Umami, loaded from ${COUNTER_HOST} (see section 4). There is no advertising tracker, and the fonts come from this site itself.`
            : 'There is no analytics and no advertising tracker on this site, and its fonts come from this site itself rather than from anyone else.',
        },
      ],
    },
    {
      title: 'Your rights',
      blocks: [
        { kind: 'p', text: 'You can ask to see your data, to correct it, to delete it, to receive it in a form you can take elsewhere, and to object to or restrict what we do with it. Write to info@meetbalance.app and you get an answer within one month. Where we rely on your consent, you can withdraw it at any time.' },
        { kind: 'p', text: 'If you think we handle your data wrongly, you can complain to the Dutch data protection authority, the Autoriteit Persoonsgegevens (autoriteitpersoonsgegevens.nl), or to the authority where you live.' },
      ],
    },
    {
      title: 'Changes',
      blocks: [
        { kind: 'p', text: 'When the service or the law changes, this page changes with it, and the date at the top moves. If a change matters for what we do with your data, we tell you before it takes effect.' },
      ],
    },
  ],
};

const TERMS: LegalDoc = {
  title: 'Terms',
  intro: 'The agreement for Balance Cloud and this website. The self-hosted app is covered by its own licence, and stays free.',
  updated: '2026-10-05',
  sections: [
    {
      title: 'In short',
      blocks: [{
        kind: 'short',
        items: [
          'These terms cover Balance Cloud and this website. The self-hosted app is covered by its licence, AGPL-3.0, and nothing here limits that licence.',
          'Balance Cloud costs €69 per year or €7.99 per month [VAT STATEMENT], and you can cancel at any time.',
          'Balance shows you your money. It is not a bank, not a payment service and not financial advice.',
          'Your data stays yours: these terms give us no right to it beyond running the service for you.',
        ],
      }],
    },
    {
      title: 'The two things you can get',
      blocks: [{ kind: 'p', text: 'The software is free and open, under AGPL-3.0: download it, run it, change it, keep it. That is the licence, and it does not expire. Balance Cloud is a paid service — the same software, run, updated and backed up by us. When you pay, you pay for the hosting and the upkeep, never for a feature.' }],
    },
    {
      title: 'Your account',
      blocks: [{ kind: 'p', text: 'You need an account to use Balance Cloud. Signing in takes a password and a code from an authenticator app or one of your recovery codes, or a passkey on its own, and what you sign in with stays with you. An account has one login, for one person — Balance is built for one user — and you may not resell access to it.' }],
    },
    {
      title: 'Price, payment and cancelling',
      blocks: [{ kind: 'p', text: 'Balance Cloud costs €69 per year or €7.99 per month [VAT STATEMENT]. Payment runs through Stripe (card, Apple Pay, Google Pay). A subscription renews for the same period until you cancel; you can cancel at any time, and the service then runs to the end of the period you paid for. Prices can change, but never during a period you have already paid. After you cancel we keep your data for [RETENTION PERIOD: AFTER CANCELLING], and then delete it. What we delete stays in our backups a while longer, as the privacy statement says: it is gone from the nightly copies a week later, from the copies made before an update after five more updates, and from the second server 30 days later.' }],
    },
    {
      title: 'Fourteen days to change your mind',
      blocks: [{ kind: 'p', text: 'If you are a consumer in the EU, you can withdraw from the subscription within fourteen days of signing up and get your money back. If you ask us to start the service straight away within those fourteen days, we may charge for the days you used.' }],
    },
    {
      title: 'What we promise, and what we do not',
      blocks: [{ kind: 'p', text: 'We do our best to keep Balance Cloud available and your data safe, and we say plainly that we cannot promise it never goes down. Maintenance happens, banks change their interfaces, and sometimes a sync fails. We give no uptime guarantee; if you need one, self-hosting puts it in your own hands.' }],
    },
    {
      title: 'The bank connection',
      blocks: [{ kind: 'p', text: 'Bank data comes in read-only, through one of two services. In Europe and the UK it is Enable Banking, a licensed account information provider, with your consent at your bank. In Balance Cloud that connection runs on an Enable Banking registration of your own, which is free. A consent lasts a limited time, and renewing it takes one login at your bank. In the US and Canada it is SimpleFIN Bridge: you take out and pay for a subscription there yourself, and sign in to your bank there, never in Balance. Balance itself is not a bank, holds no money and cannot make a payment for you.' }],
    },
    {
      title: 'Not advice',
      blocks: [{ kind: 'p', text: 'Forecasts, valuations and copilot answers are calculations on your own numbers, meant to help you look ahead. They are not financial, tax or investment advice, and the decisions you take on them stay yours.' }],
    },
    {
      title: 'Fair use',
      blocks: [{ kind: 'p', text: "Use Balance Cloud for your own finances. Do not break into it, do not overload it, and do not use it to handle someone else's data without their consent. The API is there to automate your own syncs and reports; if a script starts slowing the service down for others, we will ask you to slow it down." }],
    },
    {
      title: 'Liability',
      blocks: [{ kind: 'p', text: 'If we cause you damage, our liability is limited to what you paid in the twelve months before it happened. That limit does not apply to intent or gross negligence, and it does not affect the rights consumers have by law.' }],
    },
    {
      title: 'Changes and ending',
      blocks: [{ kind: 'p', text: 'We can change these terms and the service. If a change is to your disadvantage we tell you at least thirty days beforehand, and you can cancel before it takes effect. We can close an account that breaks these terms, and we say why. Either way, you can ask us for a copy of your data first.' }],
    },
    {
      title: 'Law, disputes and contact',
      blocks: [{ kind: 'p', text: 'Dutch law applies. If we cannot settle a dispute together, it goes to the court in [PLACE OF THE COURT]. Consumers keep the right to go to the court of their own country. Anything else: [CONTACT E-MAIL].' }],
    },
  ],
};

const IMPRESSUM: LegalDoc = {
  title: 'Imprint',
  intro: 'Who is behind this website and Balance Cloud, and how to reach us.',
  updated: '2026-09-25',
  sections: [
    {
      title: 'Who runs this site',
      blocks: [{
        kind: 'list',
        items: [
          ['Name', '[FULL NAME]'],
          ['Trading as', '[TRADE NAME]'],
          ['Legal form', '[LEGAL FORM]'],
          ['Address', '[ADDRESS]'],
          ['E-mail', '[CONTACT E-MAIL]'],
          ['Chamber of Commerce (KvK)', '[KVK NUMBER]'],
          ['VAT number', '[VAT NUMBER]'],
        ],
      }],
    },
    {
      title: 'The software',
      /* The repository's address only while it answers (REPO_PUBLIC, config.ts; #2874): a private
         repository is a 404 to every reader of this page. */
      blocks: [{ kind: 'p', text: `Balance is open source under AGPL-3.0${REPO_PUBLIC ? ', and its code is on GitHub at github.com/meetbalance-app/balance' : ''}. A self-hosted Balance is run by whoever installs it, not by us, and this imprint does not cover it.` }],
    },
  ],
};

/** Every document in the tree, published or not: what scripts/check_landing_render.mjs reads.
    @public */
export const LEGAL_DRAFTS: Record<LegalPage, LegalDoc> = { privacy: PRIVACY, terms: TERMS, impressum: IMPRESSUM };

/* WHAT THE PAGES' BUNDLE CARRIES: only the documents whose switch is on (config.ts). The privacy
   page goes live before the terms and the imprint (#487), and a page that is not published must not
   ship its text in the script of one that is; scripts/check_legal_pages.mjs looks for it in dist. */
export const LEGAL: Partial<Record<LegalPage, LegalDoc>> = {
  ...(PRIVACY_ENABLED ? { privacy: PRIVACY } : {}),
  ...(CLOUD_LEGAL_ENABLED ? { terms: TERMS, impressum: IMPRESSUM } : {}),
};
