import { describe, it, expect, vi, beforeEach } from "vitest";
import { render } from "@testing-library/react";

const { notFound, isProductionBuild } = vi.hoisted(() => ({
  notFound: vi.fn(() => {
    throw new Error("NEXT_NOT_FOUND");
  }),
  isProductionBuild: vi.fn(() => false),
}));

vi.mock("next/navigation", () => ({ notFound }));
vi.mock("next/link", () => ({ default: (props: { children?: unknown }) => props.children }));
vi.mock("@/lib/i18n/context", () => ({ useT: () => (key: string) => key }));
vi.mock("@/lib/runtime-env", () => ({ isProductionBuild }));

import CrashTestPage from "./page";

describe("crash-test route production gate (C7)", () => {
  beforeEach(() => {
    notFound.mockClear();
    isProductionBuild.mockReset();
  });

  it("renders normally outside production", () => {
    isProductionBuild.mockReturnValue(false);
    const { container } = render(<CrashTestPage />);
    expect(notFound).not.toHaveBeenCalled();
    expect(container.textContent).toContain("crashTest.title");
  });

  it("returns notFound() on a production build", () => {
    isProductionBuild.mockReturnValue(true);
    expect(() => render(<CrashTestPage />)).toThrow();
    expect(notFound).toHaveBeenCalled();
  });
});
