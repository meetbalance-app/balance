/**
 * WHAT A HOSTED READER READS INSTEAD (#2903). Beside the sections a hosted Balance leaves out
 * (`index.ts`), some paragraphs a hosted reader is shown name the server's `backend/.env` or
 * `backend/data`: a key to set there, a folder to copy. A Balance Cloud reader has neither, so on a
 * hosted Balance each of those passages reads as below, and a self-hosted reader keeps every word.
 *
 * Per language and page, a list of [what the page says, what a hosted reader reads instead]. The
 * first is plain text as the page shows it (formatting and links dropped), found within one
 * paragraph, list item or table cell; the second replaces exactly that stretch, and the words around
 * it keep their formatting. Data rather than a marker in the markdown, as with the sections, because
 * a marker is words against the page's cap, and no hosted page is longer than its self-hosted one.
 * `index-hosted-wording.test.ts` holds each passage to its page, and every page a hosted reader is
 * shown to naming neither.
 */
export type HostedRewording = readonly [said: string, hosted: string];

export const HOSTED_WORDING: Readonly<
  Record<string, Readonly<Record<string, readonly HostedRewording[]>>>
> = {
  en: {
    backups: [
      [
        "Keep these off this machine:",
        "Balance Cloud backs your instance up nightly; the key is yours to keep:",
      ],
      [" — backend/data/backups/auto/balance_YYYYMMDD.db, or the off-host copy", ""],
      [", on a new machine too, without this one's .env.", ", on a new machine too."],
      [": not on this machine, and not where the off-host copy is", ""],
      [" — backend/data/attachments/,", ","],
      ["The nightly backup produces the first one only. ", ""],
      ["unreadable without your SECRET_KEY", "unreadable without this Balance's key"],
      [
        " on the machine (data/backups/) is encrypted as well, and opens with a key from that same SECRET_KEY or with your recovery key: the first guards against a copied backup file, not against whoever can read .env on the machine.",
        " is encrypted as well, and opens with that same key or with your recovery key.",
      ],
      [
        " The off-host copy opens only with your recovery key, and is encrypted again by the crypt remote it goes to, with that remote's own password — keep that password off this machine too, because without it the off-host copy cannot be read back.",
        "",
      ],
    ],
    "brokers-and-investments": [
      [
        "; an ETHERSCAN_API_KEY in the backend's .env, empty out of the box, only raises the request limit",
        "",
      ],
      [
        ", set by CRYPTO_SYNC_INTERVAL_HOURS in the backend's .env; the Configuration reference lists it and the Etherscan key",
        "",
      ],
    ],
    copilot: [
      [" in backend/.env on this machine", " on this machine"],
      ["the shared low-balance threshold in backend/.env", "the shared low-balance threshold"],
    ],
    errors: [
      [
        " The number is ACTIVITY_LOG_RETENTION_DAYS in backend/.env if you want a longer or a shorter memory; the Configuration reference has the key.",
        "",
      ],
      [
        " Those three seconds are SLOW_REQUEST_MS in backend/.env (zero drops the slow lines, not the failures); the Configuration reference has the key.",
        "",
      ],
      [" at backend/data/logs/balance.jsonl:", ":"],
      [
        "The two text fields go to backend/.env, the key to backend/data/certs/, both readable only by the account Balance runs as — which is why a database restored onto a new machine has no bank link until those are put back too. Backups covers what to keep alongside the snapshot.",
        "Both are kept apart from it, readable only by the account Balance runs as.",
      ],
    ],
    glossary: [["the same SECRET_KEY and schema version", "the same key and schema version"]],
    "how-balance-learns": [
      [
        ", in backend/data/backups/manual, named …pre-reset-learning-… or …pre-reset-all-… with the time, pruned like the daily snapshots but never the newest copy of each kind",
        "",
      ],
    ],
    notifications: [
      [" ahead of backend/.env", ""],
      ["three settings in backend/.env", "set by Balance Cloud"],
      [
        ", and both of those live in backend/.env rather than on a screen",
        ", both set by Balance Cloud, not on a screen",
      ],
    ],
    reports: [
      [", and that is SMTP_HOST in backend/.env, not a screen", ", set by Balance Cloud"],
      ["; REPORT_ARCHIVE_RETENTION_DAYS sets the year, and 0 keeps them", ""],
    ],
  },
  de: {
    errors: [
      [
        " Die Zahl ist ACTIVITY_LOG_RETENTION_DAYS in backend/.env, wenn du ein längeres oder kürzeres Gedächtnis willst; die Konfigurationsreferenz nennt den Schlüssel.",
        "",
      ],
      [
        " Diese drei Sekunden sind SLOW_REQUEST_MS in backend/.env; setzt du den Wert auf null, fallen die langsamen Zeilen weg, und die Fehler bleiben. Die Konfigurationsreferenz nennt den Schlüssel.",
        "",
      ],
      [" unter backend/data/logs/balance.jsonl:", ":"],
      [
        "Die zwei Textfelder landen in backend/.env, der Schlüssel in backend/data/certs/, beide nur lesbar für das Benutzerkonto, unter dem Balance läuft — deshalb hat eine Datenbank, die auf einem neuen Rechner wiederhergestellt wird, keine Bankverbindung, bis auch diese beiden zurückkopiert sind. Backups beschreibt, was du neben dem Snapshot aufbewahren solltest.",
        "Beide liegen getrennt davon, nur lesbar für das Benutzerkonto, unter dem Balance läuft.",
      ],
    ],
    security: [
      [
        " – und eine Sache von dort gehört auch hierher: Deine .env enthält den Schlüssel, der die verschlüsselten Werte in der Datenbank liest, auch dein Zwei-Faktor-Geheimnis. Wird eine Datenbank auf einem Rechner ohne diese Datei wiederhergestellt, bleiben diese Werte unlesbar, also gehören die Datei und das Backup an denselben Ort.",
        ".",
      ],
    ],
  },
};
