// Bank-statement import file support. The import dialog routes to the bank preflight, whose
// parser registry reads ING CSV, ABN AMRO statement text (PDF), and — since #102 — CAMT.053 XML
// and MT940, and since #1796 OFX and QFX. The file-input `accept` is DERIVED from the same
// accepted set below, so it can never advertise a format (e.g. .qif) the backend has no parser for.
// A file outside the set is named in the dialog with a sentence, never dropped unsaid (#1971).
// `test_import_format_contract.py` posts a fixture of every format listed here and asserts the
// preflight accepts it: a format added here without a parser fails that gate.

import { ApiError } from "@/lib/api";

const ACCEPTED_EXTENSIONS = /\.(pdf|csv|xml|sta|mt940|940|ofx|qfx)$/i;

// Not Excel's type (#1971): an .xls came in by it and the server refused it; a Windows CSV of that
// type comes in by its name.
const ACCEPTED_TYPES = new Set([
  "application/pdf",
  "text/csv",
  "application/csv",
  "text/xml",
  "application/xml",
  "application/x-ofx",
  "application/vnd.intu.qfx",
]);

/** `accept` attribute for the import file input — only the formats `isImportFile` takes. */
export const IMPORT_ACCEPT_ATTR = [
  ".pdf",
  ".csv",
  ".xml",
  ".sta",
  ".mt940",
  ".940",
  ".ofx",
  ".qfx",
  ...ACCEPTED_TYPES,
].join(",");

/** Whether a statement reader takes the file, known by its name or by its type. */
export function isImportFile(file: File): boolean {
  return ACCEPTED_EXTENSIONS.test(file.name) || ACCEPTED_TYPES.has(file.type);
}

/**
 * THE SERVER'S SENTENCE FOR A STATEMENT OF TWO ACCOUNTS (#1885), `bank_importers.TWO_ACCOUNTS_REFUSAL`:
 * a CAMT.053, MT940 or OFX file holding statements for more than one account is refused before a row
 * is read. The dialog showed "Could not read this file." over it, which says nothing about what to do;
 * the designer's sentence of 1 October 2026 says it, in the reader's language
 * (`import.twoAccounts`). A test reads the Python constant, so the two cannot drift apart.
 */
const TWO_ACCOUNTS_REFUSAL =
  "This file contains two accounts. Export them separately from your bank.";

/**
 * THE SERVER'S OTHER FIXED SENTENCES (#2052), each shown as "Could not read this file." or "Import
 * failed." until then: a format no parser reads (`bank_importers.py`), any of the nine file refusals
 * of `ofx_statement.py` (each starts "The OFX "), an ABN AMRO file without rows, a server without
 * the OCR programs (`receipt_ocr.py` names them after a colon, so the start is matched), and the
 * demo's refused start (`transactions.py`, a 403 that has other causes too, so the sentence is
 * matched, not the status). `import-refusal-sentences.test.ts` reads each against the Python source.
 */
const UNSUPPORTED_FORMAT = "Unsupported bank statement format. No parser matched the input.";
const OFX_REFUSAL_START = "The OFX ";
const ABN_NO_ROWS = "No ABN AMRO transaction rows detected in file.";
const OCR_MISSING_START = "Missing OCR runtime dependencies for PDF import";
const DEMO_REFUSAL = "Import is not available in demo mode.";

/** The message key for a file the preflight refused: its own sentence where the server's is known, else the general one. */
export function importRefusalKey(error: unknown, fromPaste: boolean): string {
  const message = error instanceof Error ? error.message : "";
  if (message === TWO_ACCOUNTS_REFUSAL) return "import.twoAccounts";
  if (message.startsWith(OFX_REFUSAL_START)) return "import.ofxUnreadable";
  if (message === ABN_NO_ROWS) return "import.abnNoRows";
  if (message.startsWith(OCR_MISSING_START)) return "import.ocrMissing";
  // Pasted rows were never a file in some format, so the formats a file may have are not their answer.
  if (!fromPaste && message === UNSUPPORTED_FORMAT) return "import.unsupportedFormat";
  return fromPaste ? "import.pasteError" : "import.fileError";
}

/** The message key for an import the server refused to start: one already running, the demo, else the general one. */
export function importStartFailureKey(error: unknown): string {
  if (!(error instanceof ApiError)) return "import.failed";
  if (error.status === 409) return "import.alreadyRunning";
  if (error.status === 403 && error.message === DEMO_REFUSAL) return "import.demoUnavailable";
  return "import.failed";
}
