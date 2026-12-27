/**
 * A templates answer the builder cannot read is no saved reports, with the sentence a failed read
 * gets (#1792).
 *
 * The builder called `.map` on the answer, so an object where the list belongs threw inside an
 * effect and the whole page fell to the error screen. A read that failed said nothing at all: the
 * rail drew Balance's own templates as if the reader had saved none.
 */
import { act } from "react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n, screen } from "@/test/render";
import en from "@/lib/i18n/messages/en.json";

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isPending: false,
    isError: false,
    error: null,
    mutate: vi.fn(),
    // A preview that never answers: this file measures the templates read alone.
    mutateAsync: vi.fn(() => new Promise(() => {})),
    reset: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  const mocked = Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)]));
  return mocked;
});

import * as useApi from "@/hooks/use-api";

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

function answer(data: unknown, isError = false) {
  const refetch = vi.fn();
  vi.mocked(useApi.useReportTemplates).mockReturnValue({
    data,
    isLoading: false,
    isError,
    refetch,
  } as unknown as ReturnType<typeof useApi.useReportTemplates>);
  return refetch;
}

async function mount() {
  renderWithI18n(<ReportBuilderStudio />);
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

describe("a templates answer the builder cannot read", () => {
  it.each([
    ["an object where the list belongs", { items: [] }],
    ["a string", "templates"],
  ])("reads %s as no saved reports, and says it could not read them", async (_, data) => {
    const refetch = answer(data);

    await mount();

    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
    screen.getByRole("button", { name: en.common.retry }).click();
    expect(refetch).toHaveBeenCalled();
  });

  it("says the same for a read that failed", async () => {
    answer(undefined, true);

    await mount();

    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
  });

  it("says nothing of the kind over a list, empty or not", async () => {
    answer([]);

    await mount();

    expect(screen.queryByText(en.common.loadError)).not.toBeInTheDocument();
  });
});
