import { renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { useOpenPlanFromUrl } from "./use-open-plan-from-url";

const replace = vi.fn();
let params = new URLSearchParams("");

vi.mock("next/navigation", () => ({
  useSearchParams: () => params,
  useRouter: () => ({ replace }),
}));

describe("useOpenPlanFromUrl (#909)", () => {
  it("opens the dialog when the board sent the reader here, and takes the parameter out of the URL", () => {
    params = new URLSearchParams("plan=budgets&txn_cat=cat_x");
    const open = vi.fn();
    renderHook(() => useOpenPlanFromUrl(open));
    expect(open).toHaveBeenCalledTimes(1);
    expect(replace).toHaveBeenCalledWith("/?txn_cat=cat_x", { scroll: false });
  });

  it("leaves a plain dashboard URL alone", () => {
    replace.mockClear();
    params = new URLSearchParams("txn_cat=cat_x");
    const open = vi.fn();
    renderHook(() => useOpenPlanFromUrl(open));
    expect(open).not.toHaveBeenCalled();
    expect(replace).not.toHaveBeenCalled();
  });

  it("replaces with the bare dashboard when the plan was the only parameter", () => {
    replace.mockClear();
    params = new URLSearchParams("plan=budgets");
    renderHook(() => useOpenPlanFromUrl(vi.fn()));
    expect(replace).toHaveBeenCalledWith("/", { scroll: false });
  });
});
