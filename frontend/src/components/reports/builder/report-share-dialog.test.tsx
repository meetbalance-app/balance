import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import en from "@/lib/i18n/messages/en.json";

import { ReportShareDialog } from "./report-share-dialog";

vi.mock("@/lib/i18n/context", () => ({
  useT: () => (key: string) => key,
}));

describe("ReportShareDialog regressions", () => {
  it("stands the failure line UNDER the button row, as she draws it (§25)", async () => {
    const user = userEvent.setup();
    render(
      <ReportShareDialog
        open
        onClose={() => {}}
        onSubmit={async () => {
          throw new Error("smtp down");
        }}
        isSubmitting={false}
      />,
    );
    await user.type(screen.getByLabelText("reports.builderUi.recipientEmail"), "a@example.com");
    await user.click(screen.getByRole("button", { name: "Send" }));
    const line = await screen.findByRole("alert");
    const button = screen.getByRole("button", { name: "Send" });
    expect(button.compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("renders fallback copy when i18n keys are unavailable", () => {
    render(
      <ReportShareDialog open onClose={() => {}} onSubmit={async () => {}} isSubmitting={false} />,
    );

    expect(screen.getByText("Share report")).toBeInTheDocument();
    expect(screen.getByText("Send the selected report as PDF attachment.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeInTheDocument();
  });

  it("exposes an accessible dialog label", () => {
    render(
      <ReportShareDialog open onClose={() => {}} onSubmit={async () => {}} isSubmitting={false} />,
    );

    /* THE MOCK ABOVE IS WHY THIS NEEDED A SECOND HALF. `useT` is stubbed to the identity, so the
       dialog's accessible name IS the raw key — and asserting that key is asserting what a MISSING
       translation produces. Measured (#736): delete `shareDialogAria` from `en.json` and this test
       still passed, while the real app would announce "reports.builderUi.shareDialogAria" to a
       screen reader.

       So the first half proves the dialog is labelled from that key, which is what the mock lets it
       prove, and the second proves the key exists and carries a sentence. Neither alone is the
       claim; together they are. */
    expect(
      screen.getByRole("dialog", { name: "reports.builderUi.shareDialogAria" }),
    ).toBeInTheDocument();

    const label = en.reports.builderUi.shareDialogAria;
    expect(label, "the key the dialog is labelled from must exist").toBeTruthy();
    expect(label, "and hold a sentence rather than its own name").not.toContain("builderUi");
  });
});
