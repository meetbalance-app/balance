import { describe, expect, it } from "vitest";

import { IMPORT_ACCEPT_ATTR, isImportFile } from "./import-file-support";

describe("import file support", () => {
  it("advertises PDF, CSV, CAMT.053, MT940, OFX and QFX — never a format the backend cannot parse", () => {
    // The dialog once advertised .ofx/.xml/.mt940/.sta/.940 with no parser behind them and then
    // silently dropped the file. `accept` is derived from the accepted set, so it can never drift
    // back to advertising an unsupported format; CAMT.053 and MT940 joined the set with their
    // parsers (#102), OFX and QFX with theirs (#1796), and QIF has none.
    expect(IMPORT_ACCEPT_ATTR).not.toMatch(/qif/i);
    for (const ext of [".pdf", ".csv", ".xml", ".sta", ".mt940", ".940", ".ofx", ".qfx"]) {
      expect(IMPORT_ACCEPT_ATTR).toContain(ext);
    }
  });

  it("takes the parseable formats and refuses the rest", () => {
    const mk = (name: string, type = "") => new File(["x"], name, { type });
    const picked = [
      mk("statement.pdf", "application/pdf"),
      mk("export.csv", "text/csv"),
      mk("bank.ofx", "application/x-ofx"),
      mk("camt.xml", "text/xml"),
      mk("statement.mt940"),
      mk("statement.STA"),
      mk("money.qif"),
      mk("download.QFX"),
      mk("card", "application/vnd.intu.qfx"),
    ];
    expect(picked.filter(isImportFile).map((f) => f.name)).toEqual([
      "statement.pdf",
      "export.csv",
      "bank.ofx",
      "camt.xml",
      "statement.mt940",
      "statement.STA",
      "download.QFX",
      "card",
    ]);
  });

  it("refuses Excel's own file, which the browser types as a spreadsheet (#1971)", () => {
    // Windows gives a CSV the same type, and its name keeps it; an .xls came in and the server refused it.
    const excel = "application/vnd.ms-excel";
    expect(isImportFile(new File(["x"], "budget.xls", { type: excel }))).toBe(false);
    expect(isImportFile(new File(["x"], "export.csv", { type: excel }))).toBe(true);
    expect(IMPORT_ACCEPT_ATTR).not.toContain(excel);
  });
});
