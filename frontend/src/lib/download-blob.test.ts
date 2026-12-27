/**
 * A name a reader can type has to survive the trip to their disk.
 *
 * MEASURED BEFORE IT WAS DECIDED (the owner's instruction of 2 September: *"meet hem in een echte
 * browser voordat je iets besluit"*). A probe runs the real
 * `saveBlobAsFile` body on a real page from the running app, in three browsers — the headless
 * shell, full Chromium headless, and full Chromium HEADED in a window under Xvfb. All three agree:
 * one non-ASCII character in the `download` attribute costs the entire name and the file arrives
 * called `download`.
 *
 * So this asserts the rule that keeps a name rather than the browser behaviour that loses it. The
 * rule is the SERVER's — `slug_download_name` in `app/services/report_archives.py` — because the
 * archived copy is named with it, and a local file that disagrees with the row in the vault is the
 * defect that function's own docstring exists to prevent.
 */
import { describe, expect, it } from "vitest";

import { downloadSafeName } from "./download-blob";

describe("the name a download arrives under", () => {
  it("leaves a name the browser can already carry alone", () => {
    expect(downloadSafeName("huishoudelijke-cashflow-augustus-2026.pdf")).toBe(
      "huishoudelijke-cashflow-augustus-2026.pdf",
    );
    expect(downloadSafeName("gewoon.txt")).toBe("gewoon.txt");
  });

  it("keeps a name that would otherwise be lost whole", () => {
    /* These three are the measured cases, verbatim. Before this rule every one of them arrived as
       the literal word `download`; a reader had no way to tell one export from another. */
    /* `caf`, not `caf_`: the server's rule trims the underscores off both ends, and this follows
       it exactly rather than being a second rule that agrees most of the time. */
    expect(downloadSafeName("café.pdf")).toBe("caf.pdf");
    expect(downloadSafeName("a—b.pdf")).toBe("a_b.pdf");
    expect(downloadSafeName("Jaaroverzicht vermogen · augustus 2026.pdf")).toBe(
      "Jaaroverzicht_vermogen_augustus_2026.pdf",
    );
  });

  it("keeps the extension, which is what makes the file openable", () => {
    expect(downloadSafeName("ραπόρτο.pdf").endsWith(".pdf")).toBe(true);
    expect(downloadSafeName("報告書.xlsx").endsWith(".xlsx")).toBe(true);
  });

  it("falls back rather than handing back an empty name", () => {
    /* A name written entirely outside the Latin alphabet slugs to nothing, and `.pdf` is not a
       name. The fallback is the server's own, so the two copies still line up. */
    expect(downloadSafeName("報告書.pdf")).toBe("balance-report.pdf");
    expect(downloadSafeName("···.pdf")).toBe("balance-report.pdf");
  });

  it("does not mistake a leading dot for an extension", () => {
    /* `lastIndexOf(".") > 0` is what makes this true: a dotfile has its dot at 0, so the whole
       thing is the stem. The dot then trims away with the other separators — nothing this app
       hands a reader is a dotfile, and losing it beats calling the file `gitignore.` */
    expect(downloadSafeName(".gitignore")).toBe("gitignore");
  });
});
