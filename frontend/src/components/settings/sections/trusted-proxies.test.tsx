/**
 * The trusted-proxies section: loopback is shown and never editable, additions are what a save
 * sends, the server's refusal is printed as it arrived, a provisioned instance is read-only, and
 * the proxy's own answer about the list it applies is on the screen.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api";

const mutateAsync = vi.fn();
const config = {
  trusted_proxy_ips: "127.0.0.1,::1,203.0.113.7",
  trusted_proxy_ips_editable: true,
  trusted_proxy_ips_proxy: "127.0.0.1,::1,203.0.113.7",
  trusted_proxy_ips_in_sync: true,
};

vi.mock("@/hooks/use-api", () => ({
  useSystemConfig: () => ({ data: config }),
  useUpdateSystemConfig: () => ({ mutateAsync, isPending: false }),
}));

import { TrustedProxiesSection } from "./trusted-proxies";

beforeEach(() => {
  mutateAsync.mockReset();
  config.trusted_proxy_ips = "127.0.0.1,::1,203.0.113.7";
  config.trusted_proxy_ips_editable = true;
  config.trusted_proxy_ips_proxy = "127.0.0.1,::1,203.0.113.7";
  config.trusted_proxy_ips_in_sync = true;
});

describe("TrustedProxiesSection", () => {
  it("shows loopback without a remove button, and the addition with one", () => {
    render(<TrustedProxiesSection />);
    const list = screen.getByRole("list", { name: "Trusted proxies" });
    expect(list).toHaveTextContent("127.0.0.1");
    expect(list).toHaveTextContent("::1");
    expect(list).toHaveTextContent("203.0.113.7");
    expect(screen.queryByRole("button", { name: "Remove 127.0.0.1" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove ::1" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove 203.0.113.7" })).toBeInTheDocument();
  });

  it("sends only the additions — loopback is the server's to keep", async () => {
    mutateAsync.mockResolvedValue({});
    render(<TrustedProxiesSection />);
    await userEvent.type(
      screen.getByLabelText("Add an address or a range"),
      "198.51.100.0/24{Enter}",
    );
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(mutateAsync).toHaveBeenCalledWith({ trusted_proxy_ips: "203.0.113.7,198.51.100.0/24" });
    // TWO PLACES SAY IT SINCE 18 SEPTEMBER: the save toast, and the in-sync finding, which took
    // back the second half of her sentence. The toast is what this test is about, so it is named
    // rather than found among both.
    expect(await screen.findByText(/^Saved\./)).toBeInTheDocument();
  });

  it("removing the last addition sends an empty list, which the server turns back into loopback", async () => {
    mutateAsync.mockResolvedValue({});
    render(<TrustedProxiesSection />);
    await userEvent.click(screen.getByRole("button", { name: "Remove 203.0.113.7" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(mutateAsync).toHaveBeenCalledWith({ trusted_proxy_ips: "" });
  });

  it("prints the server's refusal as it arrived", async () => {
    mutateAsync.mockRejectedValue(
      new ApiError(422, "'0.0.0.0/0' would trust every address on the internet."),
    );
    render(<TrustedProxiesSection />);
    await userEvent.type(screen.getByLabelText("Add an address or a range"), "0.0.0.0/0{Enter}");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText(/would trust every address/)).toBeInTheDocument();
  });

  it("is read-only where the operator sets the list", () => {
    config.trusted_proxy_ips_editable = false;
    render(<TrustedProxiesSection />);
    expect(screen.getByText(/set by your operator/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove 203.0.113.7" })).not.toBeInTheDocument();
  });

  it("says when the proxy in front is applying a different list, and names that list", () => {
    config.trusted_proxy_ips_proxy = "127.0.0.1,::1";
    config.trusted_proxy_ips_in_sync = false;
    render(<TrustedProxiesSection />);
    const line = screen.getByTestId("trusted-proxies-sync");
    expect(line).toHaveTextContent(/different list/);
    expect(line).toHaveTextContent("127.0.0.1,::1");
    // The frontend reads the backend's copy of the line (#1765), which the backend rewrites when it
    // starts: restarting the backend is what brings the two together, and the frontend follows it.
    expect(line).toHaveTextContent(/backend\/\.env\.frontend/);
    expect(line).toHaveTextContent(/restart balance\.service/);
    /* HER PANEL 5 SPLITS THIS IN TWO, and the split is what the second assertion protects: the
       pill says WHICH of the three states this is, the sentence says what to do about it. A pill
       reading "A different list" over a sentence saying everything is fine is exactly the failure
       one check alone would miss. */
    expect(screen.getByTestId("trusted-proxies-state")).toHaveTextContent(/different list/i);
  });

  it("says nothing about the proxy when the request did not come through one", () => {
    config.trusted_proxy_ips_proxy = null as unknown as string;
    config.trusted_proxy_ips_in_sync = null as unknown as boolean;
    render(<TrustedProxiesSection />);
    expect(screen.queryByTestId("trusted-proxies-sync")).not.toBeInTheDocument();
  });
});
