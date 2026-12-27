/**
 * FOUR CLAIMS OF HER CHECKLIST THAT WERE TRUE AND HELD BY NOTHING — the status of 14 September
 * (slice 6, `poort: geen`): T6 the inspector does not take the focus · R3.11 an empty name is
 * `Rapport · augustus 2026`, never Naamloos · the stack keeps no theme, selection, scroll or
 * Bijwerken · the stack lives for the session and not beyond it. Each is a gate now, and each was
 * run once with its fact reversed to see it go red (the report of 14 September names the output).
 */
import { act } from "react";
import { fireEvent, renderHook } from "@testing-library/react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";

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
  const mocked = Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)]));
  return mocked;
});

// The installation's answer to `GET /region`: none until a test gives one (#1832).
const region = vi.hoisted(() => ({ answer: undefined as Record<string, unknown> | undefined }));
vi.mock("@/hooks/queries/region", () => ({
  useInstallationRegion: () => ({ data: region.answer }),
}));

vi.mock("@/hooks/queries/accounts", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return { ...actual, useAccounts: vi.fn(() => ({ data: undefined })) };
});

import * as accountsApi from "@/hooks/queries/accounts";
import * as useApi from "@/hooks/use-api";
import en from "@/lib/i18n/messages/en.json";

import { ReportBuilderStudio } from "./report-builder-studio";
import { useReportHistory } from "./use-report-shortcuts";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/categories": NO_ANSWER }));

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

type Ask = {
  config_json: { widgets: { id: string; type: string; datasource: { key: string } }[] };
};

function answerAtOnce() {
  const mutateAsync = vi.fn(async (payload: Ask) => ({
    template_id: "t1",
    generated_at: "2026-09-14T06:00:00Z",
    warnings: [],
    resolved_widgets: payload.config_json.widgets.map((w) => ({
      widget_id: w.id,
      widget_type: w.type,
      datasource_key: w.datasource.key,
      dataset: [{ month: "2026-01", income: 100, expenses: 60, net: 40 }],
    })),
  }));
  vi.mocked(useApi.usePreviewReportTemplate).mockReturnValue({
    isPending: false,
    reset: vi.fn(),
    mutateAsync,
  } as unknown as ReturnType<typeof useApi.usePreviewReportTemplate>);
  return mutateAsync;
}

async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

async function click(el: Element | null | undefined, what: string) {
  if (!el) throw new Error(`no control to click: ${what}`);
  await act(async () => {
    (el as HTMLElement).click();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

const blocks = () =>
  Array.from(
    document.querySelector("[data-paper-stack]")?.querySelectorAll("[data-widget-id]") ?? [],
  );
const inspector = () => document.querySelector("[data-inspector-rail]");
const headingSwitch = () =>
  inspector()?.querySelector('[role="switch"]') as HTMLButtonElement | null | undefined;
const buttonNamed = (name: string) =>
  Array.from(document.querySelectorAll("button")).find(
    (b) => (b.textContent ?? "").trim() === name,
  );

describe("T6 — the inspector does not take the focus", () => {
  it("opens beside a selected block and leaves the focus where the reader had it", async () => {
    answerAtOnce();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    const first = blocks()[0] as HTMLElement;
    first.focus();
    const before = document.activeElement;
    await click(first, "the first block");
    expect(inspector(), "the inspector opened").not.toBeNull();
    const after = document.activeElement;
    expect(inspector()!.contains(after), "focus moved into the inspector").toBe(false);
    expect(after).toBe(before);
    view.unmount();
  });
});

describe("R3.11 — a report that starts empty has her name, never Naamloos", () => {
  it("names a blank report `Report · <period>`", async () => {
    answerAtOnce();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    await click(buttonNamed(en.reports.builderUi.templateOrStartBlank), "or start blank");
    const title = document.querySelector(
      `input[aria-label="${en.reports.builderUi.templateNameLabel}"]`,
    ) as HTMLInputElement | null;
    expect(title, "the sheet names itself in an input").not.toBeNull();
    expect(title!.value).toMatch(new RegExp(`^${en.reports.builderUi.archiveReportName} · .+`));
    expect(title!.value).not.toMatch(/untitled|naamloos/i);
    view.unmount();
  });

  /* THE ACCOUNT LINE, MEASURED FROM THE ACCOUNTS AND NOT FROM A PROP. `report-blank-start` holds
     what the canvas draws when it is told there is no linked account; this holds that the studio
     TELLS it — off the accounts list, hand-kept ones not counting — because a gate on the prop
     alone stayed green with the studio's switch turned off (measured 14 September). */
  it("stands above the cards while every account is hand-kept, and stands down for one bank account", async () => {
    answerAtOnce();
    vi.mocked(accountsApi.useAccounts).mockReturnValue({
      data: [{ id: "m1", name: "Spaarpot", is_manual: true }],
    } as unknown as ReturnType<typeof accountsApi.useAccounts>);
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    // The cards stand on the blank sheet (§29), and the notice above them.
    await click(buttonNamed(en.reports.builderUi.templateOrStartBlank), "or start blank");
    const notice = document.querySelector("[data-no-account-notice]");
    expect(notice, "the notice, from the accounts list").not.toBeNull();
    // The bank link, by name — `#accounts` landed on the default topic by fallback (19 September 2026).
    expect(notice?.querySelector("a")?.getAttribute("href")).toBe("/settings/enable-banking");
    view.unmount();

    vi.mocked(accountsApi.useAccounts).mockReturnValue({
      data: [{ id: "b1", name: "Betaalrekening", is_manual: false }],
    } as unknown as ReturnType<typeof accountsApi.useAccounts>);
    const linked = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    await click(buttonNamed(en.reports.builderUi.templateOrStartBlank), "or start blank");
    expect(
      document.querySelector("[data-canvas-empty]"),
      "the instrument: the blank sheet",
    ).not.toBeNull();
    expect(
      document.querySelector("[data-no-account-notice]"),
      "one bank account: no notice",
    ).toBeNull();
    linked.unmount();
    vi.mocked(accountsApi.useAccounts).mockReturnValue({
      data: undefined,
    } as unknown as ReturnType<typeof accountsApi.useAccounts>);
  });
});

/* THE WAY IN IS THE INSTALLATION'S (#1832). Both of the builder's doors to a first account — the
   notice above the cards and the inspector's box under an unconnected block — led to Enable
   Banking's settings in every country. Where Enable Banking reaches no bank the door is SimpleFIN
   Bridge (#1795) or the statement import (#1799). */
describe("the builder's way to a first account follows the bank route (#1832)", () => {
  it.each([
    ["enable_banking", "NL", "/settings/enable-banking", false],
    ["simplefin", "US", "/settings/simplefin", false],
    ["import", "JP", "/transactions?import=1", true],
  ] as const)("%s (%s) leads to %s", async (route, country, href, imports) => {
    region.answer = { country, timezone: "UTC", currency: "EUR", bank_route: route, chosen: true };
    vi.mocked(useApi.usePreviewReportTemplate).mockReturnValue({
      isPending: false,
      reset: vi.fn(),
      mutateAsync: vi.fn(async (payload: Ask) => ({
        template_id: "t1",
        generated_at: "2026-09-14T06:00:00Z",
        warnings: [],
        resolved_widgets: payload.config_json.widgets.map((w) => ({
          widget_id: w.id,
          widget_type: w.type,
          datasource_key: w.datasource.key,
          dataset: [],
          empty_reason: "source_unavailable",
        })),
      })),
    } as unknown as ReturnType<typeof useApi.usePreviewReportTemplate>);
    vi.mocked(accountsApi.useAccounts).mockReturnValue({
      data: [{ id: "m1", name: "Spaarpot", is_manual: true }],
    } as unknown as ReturnType<typeof accountsApi.useAccounts>);
    const importLabel = en.connectBank.routeImportAction;

    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    await click(blocks()[0], "the first block");
    const box = inspector()?.querySelector("[data-block-solution] a");
    expect(box?.getAttribute("href"), "the inspector's door").toBe(href);
    expect(box?.textContent === importLabel, "the inspector's words").toBe(imports);
    view.unmount();

    const blank = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    await click(buttonNamed(en.reports.builderUi.templateOrStartBlank), "or start blank");
    const notice = document.querySelector("[data-no-account-notice] a");
    expect(notice?.getAttribute("href"), "the notice's door").toBe(href);
    expect(notice?.textContent === importLabel, "the notice's words").toBe(imports);
    blank.unmount();

    region.answer = undefined;
    vi.mocked(accountsApi.useAccounts).mockReturnValue({
      data: undefined,
    } as unknown as ReturnType<typeof accountsApi.useAccounts>);
  });
});

describe("the stack — what is in it and what is not", () => {
  it("keeps no theme, selection, scroll or Bijwerken: one cmd-Z takes back the last real change", async () => {
    answerAtOnce();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    await click(blocks()[0], "the first block");
    const was = headingSwitch()?.getAttribute("aria-checked");
    expect(was, "the inspector opened on a switch").toBeTruthy();
    await click(headingSwitch(), "the heading switch — the one real change");
    expect(headingSwitch()?.getAttribute("aria-checked")).not.toBe(was);

    // Four things that are not changes: the theme, selecting another block, scrolling, and
    // Bijwerken. The theme is what `next-themes` does to the app — the class on <html>
    // (`darkMode: "class"`) — and the builder has no switch of its own for it; the stack reads
    // the config and nothing else, and this is the measurement that it stays that way.
    await act(async () => {
      document.documentElement.classList.toggle("dark");
      window.dispatchEvent(new StorageEvent("storage", { key: "theme", newValue: "dark" }));
    });
    await click(blocks()[1], "another block");
    await act(async () => {
      window.dispatchEvent(new Event("scroll"));
      document.querySelector("[data-paper-stack]")?.dispatchEvent(new Event("scroll"));
    });
    await click(buttonNamed(en.reports.builderUi.bar.update), "Bijwerken");
    await settle();

    await click(blocks()[0], "back to the first block");
    await act(async () => {
      fireEvent.keyDown(window, { key: "z", metaKey: true });
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(
      headingSwitch()?.getAttribute("aria-checked"),
      "one cmd-Z reaches the switch: nothing else was stacked on top of it",
    ).toBe(was);
    document.documentElement.classList.remove("dark");
    view.unmount();
  });

  it("lives for the session and touches no storage", () => {
    const first = renderHook(() => useReportHistory<{ n: number }>());
    act(() => first.result.current.remember({ n: 1 }));
    expect(first.result.current.canUndo).toBe(true);
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
    first.unmount();
    const second = renderHook(() => useReportHistory<{ n: number }>());
    expect(second.result.current.canUndo, "a new mount starts with nothing to undo").toBe(false);
    let restored: { n: number } | null = { n: -1 };
    act(() => {
      restored = second.result.current.undo({ n: 9 });
    });
    expect(restored, "and has nothing to hand back either").toBeNull();
  });
});
