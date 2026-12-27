/**
 * THE AUTH LINE SAYS IT IN WORDS (#919). The mail row is a server the owner names, and the
 * catalogue marks it `user_configured` — which printed raw, the way "jwt" once did, until the
 * label had a key. Web push is signed with this server's VAPID key, and says so the same way.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import type { IntegrationItem } from "@/lib/types";

const smtp: IntegrationItem = {
  key: "smtp",
  name: "Mail server (SMTP)",
  category: "notifications",
  hosts: ["your mail server (SMTP_HOST)"],
  purpose: "Sends e-mail alerts and scheduled reports.",
  data_sent: "The alert or the report itself, to the addresses you set.",
  auth: "user_configured",
  optional: true,
  trigger: "When an e-mail alert fires, or a report schedule is due.",
  sends_your_data: true,
  docs_url: "",
  alternatives: [],
  status: "in_use",
};

const push: IntegrationItem = {
  ...smtp,
  key: "web_push",
  name: "Web push",
  hosts: ["fcm.googleapis.com"],
  auth: "vapid",
};

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    useSystemIntegrations: () => ({ data: { items: [smtp, push] }, isLoading: false }),
  };
});

import { IntegrationsSection } from "./integrations";

describe("IntegrationsSection", () => {
  it("names a server the owner set up in words, not by the catalogue's enum", () => {
    render(<IntegrationsSection />);
    expect(screen.getByText("Your own server and login · Optional")).toBeInTheDocument();
    expect(screen.queryByText(/user_configured/)).not.toBeInTheDocument();
  });

  it("names the push signature in words, not by the catalogue's enum", () => {
    render(<IntegrationsSection />);
    expect(screen.getByText("Signed with this server's VAPID key · Optional")).toBeInTheDocument();
    expect(screen.queryByText(/vapid/)).not.toBeInTheDocument();
  });
});
