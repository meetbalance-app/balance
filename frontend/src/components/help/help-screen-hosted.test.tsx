import { renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

/**
 * A HOSTED BALANCE'S HELP SCREEN NAMES NO SERVER STEPS (#2874). The screen reads the deployment
 * from the system config, as Settings does; a self-hosted Balance, and one whose config has not
 * answered, shows every page and every section as before.
 */
let params = new URLSearchParams("");
let deployment: "cloud" | "selfhost" | undefined;

vi.mock("@/hooks/queries/system", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/queries/system")>()),
  useSystemConfig: () => ({ data: deployment ? { deployment } : undefined }),
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/help",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => params,
}));

import { HelpScreen } from "./help-screen";

beforeEach(() => {
  params = new URLSearchParams("");
  deployment = undefined;
});

function openBackups() {
  params = new URLSearchParams("p=backups");
  render(<HelpScreen />);
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Backups");
}

describe("the help screen", () => {
  it("on a hosted Balance leaves out the self-hosting sections and keeps the rest", () => {
    deployment = "cloud";
    openBackups();
    expect(
      screen.queryByRole("heading", { name: "The one you have to arrange yourself" }),
    ).toBeNull();
    expect(screen.queryByRole("heading", { name: "Erasing everything" })).toBeNull();
    expect(screen.getAllByRole("heading", { name: "In Balance Cloud" }).length).toBeGreaterThan(0);
    expect(screen.getByText(/Erase my account/)).toBeInTheDocument();
    expect(
      screen.getAllByRole("heading", { name: "Downloading one yourself" }).length,
    ).toBeGreaterThan(0);
  });

  it("on a hosted Balance does not open a self-hosting page", () => {
    deployment = "cloud";
    params = new URLSearchParams("p=trust-on-your-phone");
    render(<HelpScreen />);
    expect(screen.queryByRole("article")).toBeNull();
  });

  it.each([["selfhost" as const], [undefined]])(
    "with deployment %s shows every section and every page",
    (value) => {
      deployment = value;
      openBackups();
      expect(
        screen.getAllByRole("heading", { name: "The one you have to arrange yourself" }).length,
      ).toBeGreaterThan(0);
      expect(screen.getAllByRole("heading", { name: "Erasing everything" }).length).toBeGreaterThan(
        0,
      );
    },
  );

  it("on a self-hosted Balance opens a self-hosting page", () => {
    deployment = "selfhost";
    params = new URLSearchParams("p=trust-on-your-phone");
    render(<HelpScreen />);
    expect(screen.getByRole("article")).toBeInTheDocument();
  });
});
