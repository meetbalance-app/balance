/**
 * HER ARCHIEF AS A REGISTER (§16), measured on the rendered list: one list for two kinds, the
 * four columns with a dash and "volgt de keuze" on a template, the one muted word for a schedule,
 * the four headings that sort, the three chips with the search inside them, twenty-five at a time,
 * and the empty archive's three cards.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";

import { renderWithI18n, screen } from "@/test/render";
import type { ReportArchive } from "@/lib/types";

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isPending: false,
    isError: false,
    error: null,
    mutate: vi.fn(),
    mutateAsync: vi.fn(async () => ({})),
    reset: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)]));
});

import * as useApi from "@/hooks/use-api";

import { ReportArchiveVault } from "./report-archive-vault";
import { REPORT_TEMPLATE_PRESETS } from "./template-presets";

function print(over: Partial<ReportArchive> & { id: string; title: string }): ReportArchive {
  return {
    created_at: "2026-08-27T09:00:00Z",
    filename: `${over.id}.pdf`,
    period_from: "2026-08-01",
    period_to: "2026-08-31",
    pages: 3,
    template_id: null,
    template_name: null,
    description: null,
    schedule: null,
    ...over,
  };
}

const PRINTS: ReportArchive[] = [
  print({
    id: "a1",
    title: "Huishoudelijke cashflow",
    description: "Kopie van het standaardsjabloon",
    schedule: "previous_month",
  }),
  print({
    id: "a2",
    title: "Kwartaal voor de boekhouder",
    created_at: "2026-07-14T09:00:00Z",
    period_from: "2026-04-01",
    period_to: "2026-06-30",
    pages: 2,
    description: "Zonder tegenpartijen, met de resultaatstaat vooraan",
  }),
  print({
    id: "a0",
    title: "Oude afdruk",
    created_at: "2026-01-02T09:00:00Z",
    period_from: null,
    period_to: null,
    pages: null,
  }),
];

function archives(items: ReportArchive[]) {
  vi.mocked(useApi.useReportArchives).mockReturnValue({
    data: { items, total: items.length, page: 1, page_size: 500, pages: 1 },
    isLoading: false,
    isError: false,
  } as unknown as ReturnType<typeof useApi.useReportArchives>);
}

function rows() {
  return Array.from(document.querySelectorAll<HTMLElement>("[data-register-row]"));
}
function names() {
  return rows().map((row) => row.querySelector(".truncate")?.textContent?.trim());
}
async function click(el: Element | null | undefined) {
  if (!el) throw new Error("nothing to click");
  await act(async () => {
    (el as HTMLElement).click();
  });
}

const mount = () =>
  renderWithI18n(<ReportArchiveVault onOpenTemplate={vi.fn()} onNewReport={vi.fn()} />);

beforeEach(() => {
  vi.mocked(useApi.useReportArchives).mockReset();
});

describe("one list for two kinds (§16)", () => {
  it("puts the prints first on updated, newest first, and the fourteen under them", () => {
    archives(PRINTS);
    const { unmount } = mount();
    const kinds = rows().map((row) => row.dataset.registerRow);
    expect(kinds.slice(0, 3)).toEqual(["print", "print", "print"]);
    expect(kinds.filter((k) => k === "template").length).toBe(REPORT_TEMPLATE_PRESETS.length);
    expect(names().slice(0, 3)).toEqual([
      "Huishoudelijke cashflow",
      "Kwartaal voor de boekhouder",
      "Oude afdruk",
    ]);
    unmount();
  });

  it("gives a print its four columns and its report's line, and a template a dash and 'follows the choice'", () => {
    archives(PRINTS);
    const { unmount } = mount();
    const first = rows()[0]!;
    expect(first.textContent).toContain("Kopie van het standaardsjabloon");
    expect(first.textContent).toContain("3 pages");
    expect(first.querySelector("[data-register-schedule]")?.textContent).toBe("monthly");
    const old = rows()[2]!;
    expect(old.textContent).toContain("—");
    const template = rows().find((row) => row.dataset.registerRow === "template")!;
    expect(template.textContent).toContain("follows the choice");
    expect(
      template.querySelector("[data-register-delete]"),
      "a Balance row has no delete",
    ).toBeNull();
    expect(template.querySelector("[data-register-open]")).not.toBeNull();
    expect(first.querySelector("[data-register-delete]")).not.toBeNull();
    unmount();
  });

  it("sorts on a heading, flips on the second click, and keeps the dashes at the bottom", async () => {
    archives(PRINTS);
    const { unmount } = mount();
    await click(document.querySelector("[data-register-sort='report']"));
    const az = names().map((n) => n ?? "");
    expect(az).toEqual(
      [...az].sort((a, b) => a.localeCompare(b, undefined, { sensitivity: "base" })),
    );
    await click(document.querySelector("[data-register-sort='report']"));
    expect(names()[0]).toBe(az.at(-1));
    await click(document.querySelector("[data-register-sort='period']"));
    const kinds = rows().map((row) => row.dataset.registerRow);
    expect(names().slice(0, 2)).toEqual(["Huishoudelijke cashflow", "Kwartaal voor de boekhouder"]);
    expect(kinds.at(-1)).toBe("template");
    unmount();
  });

  it("says when a print was made relatively when it just was (her F7 · R13)", () => {
    const twoHoursAgo = new Date(Date.now() - 2 * 3600_000).toISOString();
    archives([print({ id: "fresh", title: "Net gemaakt", created_at: twoHoursAgo }), ...PRINTS]);
    const { unmount } = mount();
    const fresh = Array.from(document.querySelectorAll('[data-register-row="print"]')).find((row) =>
      (row.textContent ?? "").includes("Net gemaakt"),
    );
    expect(fresh, "the fresh print is listed").toBeTruthy();
    expect(fresh?.textContent).toMatch(/hours? ago/i);
    const old = Array.from(document.querySelectorAll('[data-register-row="print"]')).find((row) =>
      (row.textContent ?? "").includes("Huishoudelijke cashflow"),
    );
    expect(old?.textContent, "past seven days: absolute").toMatch(/27 Aug/);
    unmount();
  });

  it("the search is a pill: one line, so 999px, not 8 (her R27)", () => {
    archives(PRINTS);
    const { unmount } = mount();
    const search = screen.getByLabelText("Search the archive");
    expect(search).toHaveClass("rounded-full");
    expect(search).not.toHaveClass("rounded-[8px]");
    unmount();
  });

  it("filters on the chips, searches within the chip, and says what the filter hides", async () => {
    archives(PRINTS);
    const { unmount } = mount();
    await click(document.querySelector("[data-register-origin='own']"));
    expect(rows().length).toBe(3);
    const search = screen.getByLabelText("Search the archive") as HTMLInputElement;
    await act(async () => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
      setter.call(search, "boekhouder");
      search.dispatchEvent(new Event("input", { bubbles: true }));
    });
    expect(names()).toEqual(["Kwartaal voor de boekhouder"]);
    expect(document.querySelector("[data-register-count]")?.textContent).toContain("1 of 15");
    unmount();
  });

  it("shows twenty-five at a time and offers the next twenty-five", async () => {
    archives(
      Array.from({ length: 30 }, (_, i) =>
        print({
          id: `p${i}`,
          title: `Print ${i}`,
          created_at: `2026-0${1 + (i % 9)}-01T09:00:00Z`,
        }),
      ),
    );
    const { unmount } = mount();
    expect(rows().length).toBe(25);
    await click(document.querySelector("[data-register-more]"));
    expect(rows().length).toBe(30 + REPORT_TEMPLATE_PRESETS.length);
    expect(document.querySelector("[data-register-more]")).toBeNull();
    unmount();
  });

  it("an empty archive shows the sentence, the promise and the same three cards as the builder", async () => {
    archives([]);
    const onOpenTemplate = vi.fn();
    const { unmount } = renderWithI18n(
      <ReportArchiveVault onOpenTemplate={onOpenTemplate} onNewReport={vi.fn()} />,
    );
    expect(document.querySelector("[data-register-fresh]")?.textContent).toContain(
      "You have no reports of your own yet.",
    );
    const cards = document.querySelectorAll("[data-register-starter]");
    expect(cards.length).toBe(3);
    await click(cards[0]);
    expect(onOpenTemplate).toHaveBeenCalledWith(REPORT_TEMPLATE_PRESETS[0]!.id);
    expect(rows().length, "the fourteen are still below").toBe(REPORT_TEMPLATE_PRESETS.length);
    expect(document.querySelector("[data-register-count]")?.textContent).toContain(
      "no reports of your own yet",
    );
    unmount();
  });
});
