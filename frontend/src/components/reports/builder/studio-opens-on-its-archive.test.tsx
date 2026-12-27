/**
 * Insights' *Archive* opens the builder on its archive (her brief of 25 September 2026, §11): the
 * studio takes the view it starts on, and without one it starts on the sheet as it always did.
 */
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { screen } from "@testing-library/react";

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

import { ReportBuilderStudio } from "./report-builder-studio";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() =>
  answerFetches({
    "/api/v1/accounts": NO_ANSWER,
    "/api/v1/categories": NO_ANSWER,
    "/api/v1/region": NO_ANSWER,
  }),
);

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

describe("the view the studio starts on", () => {
  it("opens on the archive when it is asked to, with the way back to the sheet", () => {
    renderWithI18n(<ReportBuilderStudio initialView="archive" />);

    expect(screen.getByRole("button", { name: "← Report Builder" })).toBeInTheDocument();
    expect(document.querySelector("[data-paper-stack]")).toBeNull();
  });

  it("opens on the sheet when nothing is asked", () => {
    renderWithI18n(<ReportBuilderStudio />);

    expect(screen.queryByRole("button", { name: "← Report Builder" })).toBeNull();
    expect(document.querySelector("[data-paper-stack]")).not.toBeNull();
  });
});
