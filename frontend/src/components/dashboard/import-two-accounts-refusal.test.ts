/**
 * A STATEMENT OF TWO ACCOUNTS SAYS WHAT TO DO, IN THE READER'S LANGUAGE (#1885), the designer's
 * sentence of 1 October 2026. The server refuses a CAMT.053, MT940 or OFX file for more than one
 * account with one sentence (`bank_importers.TWO_ACCOUNTS_REFUSAL`); the dialog showed "Could not
 * read this file." over it. It now shows `import.twoAccounts`, and the frontend's copy of the
 * server's sentence is read against the Python constant so the two cannot drift apart.
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { ApiError } from "@/lib/api";
import en from "@/lib/i18n/messages/en.json";
import nl from "@/lib/i18n/messages/nl.json";
import { importRefusalKey } from "./import-file-support";

describe("a statement of two accounts", () => {
  // The server's sentence is read from the Python constant, so the frontend's copy cannot drift.
  const python = readFileSync(
    join(process.cwd(), "..", "backend", "app", "services", "bank_importers.py"),
    "utf8",
  );
  const serverSentence = python.match(/^TWO_ACCOUNTS_REFUSAL = "([^"]+)"$/m)?.[1] ?? "";

  it("gets its own message for the server's own sentence, and any other refusal the general one", () => {
    expect(serverSentence).not.toBe("");
    expect(importRefusalKey(new ApiError(422, serverSentence), false)).toBe("import.twoAccounts");
    expect(importRefusalKey(new ApiError(422, "Could not parse the file."), false)).toBe(
      "import.fileError",
    );
    expect(importRefusalKey(new ApiError(422, "Could not parse the file."), true)).toBe(
      "import.pasteError",
    );
  });

  it("reads the designer's words in English and in Dutch", () => {
    expect(en.import.twoAccounts).toBe(
      "This file contains two accounts. Export them separately from your bank.",
    );
    expect(nl.import.twoAccounts).toBe(
      "Dit bestand bevat twee rekeningen. Exporteer ze apart bij je bank.",
    );
  });
});
