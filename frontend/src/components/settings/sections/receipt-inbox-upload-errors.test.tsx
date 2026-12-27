import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api";

/**
 * A REFUSED UPLOAD NAMES ITS REASON (#2120, item 1). The line used to be read from the error's
 * message, and an `ApiError` carries the server's own sentence there whenever the server wrote
 * one — so a 415 that said "Not a receipt." never matched "415" and the reader saw "Upload
 * failed." The status the error carries decides now.
 */

let rejection: unknown = null;

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useAttachmentInbox: () => ({ data: [], isLoading: false, refetch: vi.fn() }),
    useTransactions: () => ({ data: { items: [] }, isLoading: false }),
    useOcrRuntimeHealth: () => ({ data: undefined, isLoading: false }),
    useUploadReceipt: () => ({
      mutateAsync: vi.fn(() => Promise.reject(rejection)),
      isPending: false,
    }),
    useLinkAttachment: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useDeleteAttachmentById: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useRerunAttachmentOcr: () => ({ mutateAsync: vi.fn(), isPending: false }),
  };
});

import { ReceiptInboxSection } from "./receipt-inbox";

async function uploadRefusedWith(error: unknown): Promise<void> {
  rejection = error;
  render(<ReceiptInboxSection />);
  const input = document.querySelector('input[type="file"][multiple]') as HTMLInputElement;
  const pdf = new File(["%PDF-1.4"], "bon.pdf", { type: "application/pdf" });
  fireEvent.change(input, { target: { files: [pdf] } });
  await screen.findByText("Upload results");
}

describe("a refused receipt upload says why (#2120, item 1)", () => {
  it("says 'unsupported file type' for a 415 whose message is the server's sentence", async () => {
    await uploadRefusedWith(new ApiError(415, "Not a receipt."));
    expect(screen.getByText("Rejected by server: unsupported file type.")).toBeInTheDocument();
    expect(screen.queryByText("Upload failed.")).toBeNull();
  });

  it("says 'file too large' for a 413 whose message is the server's sentence", async () => {
    await uploadRefusedWith(new ApiError(413, "The file is larger than the limit."));
    expect(screen.getByText("Rejected by server: file too large.")).toBeInTheDocument();
  });

  it.each([401, 403])("says the session expired for a %i with a sentence", async (status) => {
    await uploadRefusedWith(new ApiError(status, "Not authenticated."));
    expect(screen.getByText("Upload failed: session expired or unauthorized.")).toBeInTheDocument();
  });

  it("keeps 'Upload failed.' for a refusal with any other status", async () => {
    await uploadRefusedWith(new ApiError(500, "Error 413 in the log."));
    expect(screen.getByText("Upload failed.")).toBeInTheDocument();
  });
});
