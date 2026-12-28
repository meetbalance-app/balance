import { screen } from "@testing-library/react";
import { renderWithI18n as render } from "@/test/render";
import { describe, expect, it, vi, beforeEach } from "vitest";
import * as navigation from "next/navigation";

import { SettingsTopicPage } from "./settings-topic-page";

const config = vi.hoisted(() => ({
  deployment: "cloud" as "cloud" | "selfhost",
  pending: false,
  regionPending: false,
  route: "enable_banking" as "enable_banking" | "simplefin" | "import",
}));

vi.mock("next/navigation", () => ({
  notFound: vi.fn(),
}));

vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ status: { demo_instance: false } }),
}));

vi.mock("@/lib/bank-route", () => ({
  useBankRoute: () => ({ route: config.route }),
}));

vi.mock("@/hooks/queries/region", () => ({
  useInstallationRegion: () => ({ isFetched: !config.regionPending }),
}));

vi.mock("@/hooks/use-api", () => {
  return {
    useAttachmentInbox: () => ({ data: [] }),
    useSystemConfig: () =>
      config.pending
        ? { data: undefined, isFetched: false }
        : { data: { deployment: config.deployment }, isFetched: true },
  };
});

describe("SettingsTopicPage", () => {
  beforeEach(() => {
    vi.mocked(navigation.notFound).mockClear();
    config.pending = false;
    config.regionPending = false;
    config.route = "enable_banking";
  });

  it("returns notFound when the topic is not offered", () => {
    config.deployment = "cloud";
    render(<SettingsTopicPage topicId="trusted-proxies" />);
    expect(navigation.notFound).toHaveBeenCalled();
  });

  it("renders a self-host-only topic on a self-hosted install", () => {
    config.deployment = "selfhost";
    render(<SettingsTopicPage topicId="trusted-proxies" />);
    expect(navigation.notFound).not.toHaveBeenCalled();
    expect(
      screen.getByRole("link", { name: "Reverse proxy", current: "page" }),
    ).toBeInTheDocument();
  });

  it("judges a gated topic only once the configuration has arrived", () => {
    config.deployment = "cloud";
    config.pending = true;
    const { container } = render(<SettingsTopicPage topicId="trusted-proxies" />);
    expect(navigation.notFound).not.toHaveBeenCalled();
    expect(container).toBeEmptyDOMElement();
  });

  it("does not 404 a SimpleFIN page while the installation's route is still loading", () => {
    config.deployment = "selfhost";
    config.regionPending = true;
    render(<SettingsTopicPage topicId="simplefin" />);
    expect(navigation.notFound).not.toHaveBeenCalled();
  });

  it("404s the SimpleFIN page where SimpleFIN is not the route", () => {
    config.deployment = "selfhost";
    render(<SettingsTopicPage topicId="simplefin" />);
    expect(navigation.notFound).toHaveBeenCalled();
  });
});
