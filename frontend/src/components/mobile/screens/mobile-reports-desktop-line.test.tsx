/**
 * The phone's reports screen says where reports are really made (#644, the owner's decision of
 * 20 September 2026, point 31 A): one line under the head — "Reports are built and read in full on
 * a larger screen" — until the post-launch splinter takes the old screen away.
 *
 * `untilApplyscript644` was `it.fails` while `mobile-reports.tsx` (a money-guarded path,
 * maintainer-applied) still lacked the line; the applyscript that landed it flipped the alias to
 * `it` — the contract #1116 and #1085 used — so the test now runs as an ordinary one.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import en from "@/lib/i18n/messages/en.json";

const untilApplyscript644 = it;

/** The dictionary value behind a dotted key, so the test asserts the sentence the reader gets. */
function message(key: string): string {
  const value = key
    .split(".")
    .reduce<unknown>((node, part) => (node as Record<string, unknown>)[part], en);
  if (typeof value !== "string") throw new Error(`${key} is not a string in en.json`);
  return value;
}

vi.mock("framer-motion", async () => {
  const React = await import("react");
  const motion = new Proxy(
    {},
    {
      get: (_t, key) => {
        const tag = typeof key === "string" ? key : "div";
        const Comp = React.forwardRef(
          ({ children, ...props }: { children?: ReactNode; [k: string]: unknown }, ref) =>
            React.createElement(tag, { ...props, ref }, children),
        );
        Comp.displayName = `motion.${tag}`;
        return Comp;
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

vi.mock("next/navigation", () => ({
  usePathname: () => "/reports",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isFetching: false,
    isError: false,
    mutate: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
  };
});

import { MobileReports } from "./mobile-reports";

describe("the phone's reports screen", () => {
  untilApplyscript644("says under its head that reports are made on a larger screen", () => {
    render(<MobileReports />);
    expect(screen.getByText(message("mobile.reportsOnDesktop"))).toBeInTheDocument();
  });
});
