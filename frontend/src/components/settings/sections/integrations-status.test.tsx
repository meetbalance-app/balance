import { renderWithI18n as render, screen } from "@/test/render";
import { describe, expect, it, vi } from "vitest";

import type { IntegrationItem } from "@/lib/types";
import { IntegrationsSection } from "./integrations";

/**
 * THE CATALOGUE SAYS WHAT THE SWITCH SAYS — the owner, 24 September 2026: "de catalogus toont
 * dezelfde status als de schakelaar. Eén waarheid." Category proposals that are on but whose last
 * run failed read "Not working" here, not "Active".
 */
const item = (status: IntegrationItem["status"]): IntegrationItem => ({
  key: "anthropic_proposals",
  name: "Anthropic (category proposals)",
  category: "ai",
  hosts: ["api.anthropic.com"],
  purpose: "Proposes a category.",
  data_sent: "A counterparty's name.",
  auth: "api_key",
  optional: true,
  trigger: "Nightly.",
  sends_your_data: true,
  docs_url: "",
  alternatives: [],
  status,
});

let items: IntegrationItem[] = [];
vi.mock("@/hooks/use-api", () => ({
  useSystemIntegrations: () => ({ data: { items }, isLoading: false }),
}));
vi.mock("../settings-help", () => ({ SettingsHelp: () => null }));

describe("the integrations catalogue", () => {
  it("says a failing service is not working, as its switch does", () => {
    items = [item("failing")];
    render(<IntegrationsSection />);
    expect(screen.getAllByText("Not working").length).toBeGreaterThan(0);
    expect(screen.queryByText("Active")).toBeNull();
  });

  it("still says Active while the service works", () => {
    items = [item("in_use")];
    render(<IntegrationsSection />);
    expect(screen.getAllByText("Active").length).toBeGreaterThan(0);
  });
});
