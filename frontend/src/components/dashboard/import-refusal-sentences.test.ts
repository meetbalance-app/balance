/**
 * A REFUSED FILE, AND A REFUSED START IN THE DEMO, SAY WHY IN THE READER'S LANGUAGE (#2052). The
 * dialog recognises each reason by the server's fixed sentence, as it does the statement of two
 * accounts (#1885), so each sentence is read here from the Python source: when one changes there,
 * this fails instead of the dialog silently falling back to "Could not read this file."
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { ApiError } from "@/lib/api";
import en from "@/lib/i18n/messages/en.json";
import nl from "@/lib/i18n/messages/nl.json";
import { importRefusalKey, importStartFailureKey } from "./import-file-support";

const python = (...path: string[]) =>
  readFileSync(join(process.cwd(), "..", "backend", "app", ...path), "utf8");

/** The nine file refusals of `ofx_statement.py`; the row skips are not among them. */
const OFX_FILE_REFUSALS = [
  "_BAD_HEADER",
  "_NOT_XML",
  "_BAD_TAG",
  "_BAD_CLOSE",
  "_CUT_SHORT",
  "_AFTER_END",
  "_NO_STATEMENT",
  "_NO_TRANSACTIONS",
  "_BAD_CURDEF",
];

describe("a refused file", () => {
  it.each([
    [
      "Unsupported bank statement format. No parser matched the input.",
      "bank_importers.py",
      "import.unsupportedFormat",
    ],
    ["No ABN AMRO transaction rows detected in file.", "bank_importers.py", "import.abnNoRows"],
  ])("“%s” is the server's own sentence, and gets its own message", (sentence, file, key) => {
    expect(python("services", file)).toContain(`"${sentence}"`);
    expect(importRefusalKey(new ApiError(422, sentence), false)).toBe(key);
  });

  it("knows a server without the OCR programs by the start the server puts before their names", () => {
    const start = "Missing OCR runtime dependencies for PDF import: ";
    expect(python("services", "receipt_ocr.py")).toContain(`"${start}"`);
    expect(importRefusalKey(new ApiError(422, `${start}pdftoppm, tesseract`), false)).toBe(
      "import.ocrMissing",
    );
  });

  it.each(OFX_FILE_REFUSALS)("knows the OFX refusal %s by how it starts", (name) => {
    // The first literal of the constant; two of them are parenthesised over several lines.
    const literal = python("services", "ofx_statement.py").match(
      new RegExp(`^${name} = \\(?\\s*(["'])((?:(?!\\1).)*)\\1`, "m"),
    )?.[2];
    expect(literal, `${name} in ofx_statement.py`).toBeDefined();
    expect(literal!.startsWith("The OFX ")).toBe(true);
    expect(importRefusalKey(new ApiError(422, literal!), false)).toBe("import.ofxUnreadable");
  });

  it("keeps pasted rows on their own sentence for a format no parser reads, and anything else on the general one", () => {
    const unsupported = new ApiError(
      422,
      "Unsupported bank statement format. No parser matched the input.",
    );
    expect(importRefusalKey(unsupported, true)).toBe("import.pasteError");
    expect(
      importRefusalKey(new ApiError(422, "No ABN AMRO transaction rows detected in file."), true),
    ).toBe("import.abnNoRows");
    expect(
      importRefusalKey(new ApiError(422, "No text could be extracted from the PDF."), false),
    ).toBe("import.fileError");
  });
});

describe("a refused start", () => {
  it("knows the demo by the server's own sentence, and nothing else by its status alone", () => {
    const sentence = "Import is not available in demo mode.";
    expect(python("api", "v1", "endpoints", "transactions.py")).toContain(`"${sentence}"`);
    expect(importStartFailureKey(new ApiError(403, sentence))).toBe("import.demoUnavailable");
    expect(importStartFailureKey(new ApiError(403, "Forbidden"))).toBe("import.failed");
    expect(importStartFailureKey(new ApiError(409, "import is already running"))).toBe(
      "import.alreadyRunning",
    );
    expect(importStartFailureKey(new Error(sentence))).toBe("import.failed");
  });
});

describe("the five sentences", () => {
  it.each(["unsupportedFormat", "ofxUnreadable", "abnNoRows", "ocrMissing", "demoUnavailable"])(
    "%s is written in Dutch as well",
    (key) => {
      const english = (en.import as Record<string, string>)[key];
      const dutch = (nl.import as Record<string, string>)[key];
      expect(english).toBeTruthy();
      expect(dutch).toBeTruthy();
      expect(dutch).not.toBe(english);
    },
  );
});
