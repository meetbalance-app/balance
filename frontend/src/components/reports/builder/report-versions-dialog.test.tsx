/**
 * Her §16 version list, and the two rules about it that a reader notices immediately.
 *
 * THE TOP LINE IS THE CURRENT VERSION and carries *Bekijken*; every other line carries
 * *Terugzetten*. Getting that the wrong way round offers to restore the state you are already in,
 * on a list where every line looks the same.
 *
 * And the two sentences under the list are not decoration: a loose letter does not explain itself,
 * and nobody looks back if looking back might cost something.
 */
import { act } from "react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import { parseBareStampsInAmsterdamSummer } from "@/test/reader-clock";
import { renderWithI18n } from "@/test/render";
import type { ReportTemplateVersionRecord } from "@/lib/types";
import { ReportVersionsDialog } from "./report-versions-dialog";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

function version(
  versionNo: number,
  overrides: Partial<ReportTemplateVersionRecord> = {},
): ReportTemplateVersionRecord {
  return {
    id: `ver_${versionNo}`,
    template_id: "tpl_1",
    version_no: versionNo,
    created_at: "2026-08-30T12:04:00Z",
    created_by_user_id: 1,
    pages: 3,
    blocks: 6,
    change_key: "blocks_added",
    change_count: 1,
    author_initial: "M",
    ...overrides,
  };
}

const THREE = [version(3), version(2), version(1, { change_key: "created", change_count: 1 })];

/* ONE DIALOG AT A TIME. `document.body` holds every mounted portal, so a second `open()` in the
   same test reads the FIRST dialog's rows — which is how "expected 'M' to be '·'" arrived: the
   assertion about an anonymous version was measuring a named one, two dialogs up. */
const mounted: Array<{ unmount: () => void }> = [];
afterEach(() => {
  while (mounted.length) mounted.pop()?.unmount();
});

/* THE SHELL RENDERS THROUGH A PORTAL, so the render result's own `container` is empty and every
   assertion against it passes by measuring nothing. Found on the first run: six tests red at once
   with "expected [] to have length 3", which is the honest shape of that mistake — a portal test
   that reads its own container fails loudly rather than silently agreeing. */
function open(
  versions: ReportTemplateVersionRecord[],
  onRestore = vi.fn(),
  extra: { onView?: () => void; templateName?: string } = {},
) {
  const view = renderWithI18n(
    <ReportVersionsDialog
      versions={versions}
      onRestore={onRestore}
      onView={extra.onView ?? vi.fn()}
      onClose={vi.fn()}
      templateName={extra.templateName}
    />,
  );
  mounted.push(view);
  return { onRestore, view, container: document.body };
}

describe("the version list", () => {
  it("View on the top line reaches its handler, and the head names the report and the count", () => {
    /* Measured 13 September (§16 row 74): `Bekijken` had an optional handler nobody passed, so
       the click did nothing; the head had no name and no count while her drawing carries both. */
    const onView = vi.fn();
    const { container } = open(THREE, vi.fn(), { onView, templateName: "Vaste lasten 2026" });
    const top = container.querySelector(
      "[data-version-current='true'] button",
    ) as HTMLButtonElement;
    act(() => top.click());
    expect(onView).toHaveBeenCalledWith(3);
    expect(container.querySelector("[data-versions-subtitle]")?.textContent).toBe(
      "Vaste lasten 2026 · 3 versions kept",
    );
  });

  it("says when a version closed relatively when it was under seven days ago (F7 · R13)", () => {
    const twoHoursAgo = new Date(Date.now() - 2 * 3600_000).toISOString();
    const { container } = open([version(2, { created_at: twoHoursAgo }), version(1)]);
    const top = container.querySelector("[data-version-no='2']")!;
    expect(top.textContent).toMatch(/hours? ago/i);
    expect(top.textContent, "no clock on the relative rung").not.toMatch(/\d{1,2}:\d{2}/);
    const older = container.querySelector("[data-version-no='1']")!;
    expect(older.textContent, "past seven days: day, month and time").toMatch(/30 August/);
  });

  it("makes no promise about ninety days — there is no cleanup (owner, 13 September)", () => {
    const { container } = open(THREE);
    expect(container.textContent).not.toMatch(/ninety days|negentig dagen/);
  });

  it("gives the top line View and every other line Restore", () => {
    const { container } = open(THREE);
    const rows = Array.from(container.querySelectorAll("[data-version-no]"));
    expect(rows).toHaveLength(3);
    expect(rows[0]?.getAttribute("data-version-current")).toBe("true");
    expect(rows[0]?.querySelector("button")?.textContent).toBe("View");
    expect(rows[1]?.querySelector("button")?.textContent).toBe("Restore");
    expect(rows[2]?.querySelector("button")?.textContent).toBe("Restore");
  });

  it("puts the size and what happened on the line, in her order", () => {
    const { container } = open(THREE);
    const row = container.querySelector("[data-version-no]");
    const text = row?.textContent ?? "";
    expect(text).toContain("1 blocks added");
    expect(text).toContain("3 pages");
    expect(text).toContain("6 blocks");
  });

  it("carries one initial per line, not a column of names", () => {
    const { container } = open(THREE);
    const initials = Array.from(container.querySelectorAll("[data-version-initial]"));
    expect(initials).toHaveLength(3);
    expect(initials[0]?.textContent).toBe("M");
  });

  it("keeps the slot when the author is gone, so the lines stay aligned", () => {
    const { container } = open([version(1, { author_initial: null })]);
    expect(container.querySelector("[data-version-initial]")?.textContent).toBe("·");
  });

  it("restores on the first press, with no question in between", () => {
    /* NO QUESTION IN FRONT OF THIS (her §16, R14): "Terugzetten gooit niets weg: het maakt een
       nieuwe versie met de inhoud van de oude." The button used to relabel itself "Restore this
       one?" and act on the second press — a confirmation in all but shape, on the one action that
       costs nothing. Measured 3 September 2026. */
    const onRestore = vi.fn();
    const { container } = open(THREE, onRestore);
    const rows = Array.from(container.querySelectorAll("[data-version-no]"));
    const button = rows[1]?.querySelector("button") as HTMLButtonElement;

    act(() => button.click());
    expect(onRestore).toHaveBeenCalledWith(2);
    expect(button.textContent).toBe("Restore");
  });

  it("says what the letter is and what restoring costs", () => {
    const { container } = open(THREE);
    const text = container.textContent ?? "";
    expect(text).toContain("whoever saved that version");
    expect(text).toContain("throws nothing away");
  });

  it("has no comparison between two versions, which she rules out by name", () => {
    const { container } = open(THREE);
    const text = (container.textContent ?? "").toLowerCase();
    expect(text).not.toContain("compare");
  });

  it("explains the empty case rather than showing an empty box", () => {
    const { container } = open([]);
    expect(container.textContent).toContain("ninety seconds of quiet");
  });

  it("reads the server's naive created_at as UTC, like the same stamp with its Z (#1379)", () => {
    /* The column is naive UTC and arrives without a zone; a bare `new Date` put the day, month and
       time of an older version two hours early in Amsterdam summer time. */
    const undo = parseBareStampsInAmsterdamSummer();
    try {
      const { container } = open([
        version(2, { created_at: "2026-08-30T12:04:00", change_key: null }),
        version(1, { created_at: "2026-08-30T12:04:00Z", change_key: null }),
      ]);
      const when = (no: number) =>
        container.querySelector(`[data-version-no='${no}'] p`)?.textContent;
      expect(when(2)).toBe(when(1));
    } finally {
      undo();
    }
  });
});
