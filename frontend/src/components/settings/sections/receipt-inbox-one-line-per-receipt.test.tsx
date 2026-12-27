import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import type { TransactionAttachment, TransactionRead } from "@/lib/types";

/**
 * HER 1a/1b OF 18 SEPTEMBER 2026 — "paneel 35 voor de derde keer". Every receipt stood open as a
 * form with three amount proposals, a picker and four buttons: fifteen buttons on one screen, and
 * that is what asked for 1248px. Now it is one line per receipt and one open; "niet gekoppeld"
 * says nothing because the list consists of it; the queue line is gone; the healthy runtime is
 * one quiet line with the versions; the top amount proposal is not printed twice.
 *
 * MEASURED HERE: the shape and the words. The pixels are the design harness's.
 */

function receipt(partial: Partial<TransactionAttachment> & { id: number }): TransactionAttachment {
  return {
    user_id: 1,
    transaction_id: null,
    filename: `Bon_${partial.id}.jpg`,
    storage_path: `data/attachments/${partial.id}.jpg`,
    content_type: "image/jpeg",
    file_size: 284 * 1024,
    ocr_status: "unmatched",
    extracted_amount: null,
    extracted_date: null,
    created_at: "2026-09-12T10:00:00Z",
    ...partial,
  };
}

const FIVE: TransactionAttachment[] = [
  receipt({
    id: 1,
    filename: "Bon_20260912.jpg",
    extracted_amount: 41.8,
    extracted_date: "2026-09-12",
    ocr_amount_candidates: [
      {
        amount: 41.8,
        score: 10,
        has_decimals: true,
        has_currency: true,
        line_has_total_keyword: true,
      },
      // The engine lists a figure twice when it reads it on two lines; one pill per amount.
      {
        amount: 41.8,
        score: 9,
        has_decimals: true,
        has_currency: false,
        line_has_total_keyword: false,
      },
      {
        amount: 3.8,
        score: 4.6,
        has_decimals: true,
        has_currency: false,
        line_has_total_keyword: false,
      },
      {
        amount: 0.79,
        score: 1.2,
        has_decimals: true,
        has_currency: false,
        line_has_total_keyword: false,
      },
    ],
  }),
  receipt({
    id: 2,
    filename: "IMG_4021.heic",
    content_type: "image/heic",
    ocr_status: "processing",
  }),
  receipt({
    id: 3,
    filename: "Bon_20260903.pdf",
    content_type: "application/pdf",
    ocr_status: "ocr_failed",
    file_missing: true,
  }),
  receipt({ id: 4, filename: "Bon_20260901.jpg", extracted_amount: 12.5 }),
  receipt({ id: 5, filename: "Bon_20260830.png", content_type: "image/png" }),
];

const TX: TransactionRead[] = [
  {
    id: "tx-jumbo",
    booking_date: "2026-09-12",
    amount: -41.8,
    currency: "EUR",
    counterparty_name: "Jumbo Utrecht Centrum",
    description: "Jumbo",
  } as TransactionRead,
];

let inbox: TransactionAttachment[] = FIVE;
let health: {
  ready: boolean;
  checks: Record<string, { version?: string }>;
  missing: string[];
  recommended_install_command: string;
} = {
  ready: true,
  checks: { tesseract: { version: "tesseract 5.3.4" }, pdftoppm: { version: "pdftoppm 24.02.0" } },
  missing: [],
  recommended_install_command: "",
};

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useAttachmentInbox: () => ({ data: inbox, isLoading: false, refetch: vi.fn() }),
    useTransactions: () => ({ data: { items: TX }, isLoading: false }),
    useOcrRuntimeHealth: () => ({ data: health, isLoading: false }),
    useUploadReceipt: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useLinkAttachment: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useDeleteAttachmentById: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useRerunAttachmentOcr: () => ({ mutateAsync: vi.fn(), isPending: false }),
  };
});

import { ReceiptInboxSection } from "./receipt-inbox";

function row(id: number): HTMLElement {
  const el = document.querySelector(`[data-receipt-row="${id}"] > button`);
  if (!el) throw new Error(`no row for ${id}`);
  return el as HTMLElement;
}

describe("the receipt inbox — one line per receipt, one open (her 1a/1b)", () => {
  it("draws every receipt as one closed line, and says nothing on the unmatched ones", () => {
    inbox = FIVE;
    render(<ReceiptInboxSection />);
    expect(document.querySelectorAll("[data-receipt-row]")).toHaveLength(5);
    expect(document.querySelector("[data-receipt-open]")).toBeNull();
    for (const id of [1, 2, 3, 4, 5]) expect(row(id).getAttribute("aria-expanded")).toBe("false");
    // The rest state of the list carries no pill; only the two loud states do.
    expect(screen.queryByText("unmatched")).toBeNull();
    expect(row(2).textContent).toContain("processing");
    expect(row(3).textContent).toContain("ocr failed");
    // The figures stand on the line: the amount OCR read, the date, the size.
    expect(row(1).textContent).toContain("41.80");
    expect(row(1).textContent).toContain("284 KB");
    // The queue line is gone — three numbers over five rows you can see.
    expect(screen.queryByText(/OCR queue/)).toBeNull();
  });

  it("opens one receipt on its line — the sentence, the alternatives, the picker, the buttons by consequence", () => {
    inbox = FIVE;
    render(<ReceiptInboxSection />);
    fireEvent.click(row(1));
    const open = document.querySelector('[data-receipt-open="1"]')!;
    expect(open).not.toBeNull();
    expect(row(1).getAttribute("aria-expanded")).toBe("true");
    expect(open.textContent).toContain("Matched on the amount OCR read.");
    expect(open.textContent).toContain("Also found:");
    // The alternatives, with their share — and NOT the top one, which is 100% by definition and
    // already stands on the line above.
    expect(open.textContent).toContain("3.80");
    expect(open.textContent).toContain("46%");
    expect(open.textContent).toContain("0.79");
    expect(open.textContent).toContain("12%");
    expect(open.textContent).not.toContain("100%");
    expect(open.textContent).not.toContain("90%");
    expect(open.querySelectorAll("[data-receipt-alternative]")).toHaveLength(2);
    expect(screen.queryByText("Recommended")).toBeNull();
    expect(screen.queryByText("Suggested amounts")).toBeNull();
    expect(open.textContent).toContain("Link to a transaction");
    expect(open.textContent).toContain("Only transactions within 2 cents of this amount.");
    // Left the three that touch the file, right the one that closes the matter — disabled until
    // a transaction is chosen.
    const buttons = Array.from(open.querySelectorAll("button")).map((b) => b.textContent?.trim());
    expect(buttons).toEqual(expect.arrayContaining(["Zoom", "Re-run OCR", "Delete", "Match"]));
    const match = Array.from(open.querySelectorAll("button")).find(
      (b) => b.textContent?.trim() === "Match",
    ) as HTMLButtonElement;
    expect(match.disabled).toBe(true);
    // One at a time: the second opens, the first closes; Escape closes the second.
    fireEvent.click(row(4));
    expect(document.querySelector('[data-receipt-open="1"]')).toBeNull();
    expect(document.querySelector('[data-receipt-open="4"]')).not.toBeNull();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(document.querySelector("[data-receipt-open]")).toBeNull();
  });

  it("leaves a receipt whose file is gone its two buttons and no picker", () => {
    inbox = FIVE;
    render(<ReceiptInboxSection />);
    expect(row(3).textContent).toContain("The file is no longer on the server.");
    fireEvent.click(row(3));
    const open = document.querySelector('[data-receipt-open="3"]')!;
    const buttons = Array.from(open.querySelectorAll("button")).map((b) => b.textContent?.trim());
    expect(buttons).toEqual(["Re-run OCR", "Delete"]);
    expect(open.textContent).not.toContain("Link to a transaction");
  });

  it("lets the healthy runtime speak in one quiet line, and the broken one loudly", () => {
    inbox = FIVE;
    health = { ...health, ready: true };
    const { unmount } = render(<ReceiptInboxSection />);
    const quiet = document.querySelector('[data-ocr-runtime="healthy"]')!;
    expect(quiet.textContent).toContain("OCR runtime healthy");
    expect(quiet.textContent).toContain("tesseract 5.3.4 · pdftoppm 24.02.0");
    unmount();
    health = {
      ready: false,
      checks: {},
      missing: ["tesseract"],
      recommended_install_command: "apt install tesseract-ocr",
    };
    render(<ReceiptInboxSection />);
    const loud = document.querySelector('[data-ocr-runtime="missing"]')!;
    expect(loud.textContent).toContain(
      "Missing: tesseract. Install with: apt install tesseract-ocr",
    );
    health = { ...health, ready: true };
  });

  it("names an unnamed receipt by the installation's day it was uploaded, not the UTC one (#1973)", () => {
    // 23:30 UTC on the 12th is half past one on the 13th in Amsterdam; the stamp arrives naive.
    inbox = [receipt({ id: 7, filename: "blob", created_at: "2026-09-12T23:30:00" })];
    render(<ReceiptInboxSection />);
    expect(row(7).textContent).toContain("_20260913.jpg");
    inbox = FIVE;
  });

  it("puts one number at the top only once the list outgrows a screen", () => {
    inbox = FIVE;
    const { unmount } = render(<ReceiptInboxSection />);
    expect(document.querySelector("[data-receipt-waiting]")).toBeNull();
    unmount();
    inbox = Array.from({ length: 12 }, (_, i) =>
      receipt({ id: 100 + i, ocr_status: i === 0 ? "processing" : "unmatched" }),
    );
    render(<ReceiptInboxSection />);
    // Eleven wait on the reader; the one in processing waits on the machine.
    expect(document.querySelector("[data-receipt-waiting]")!.textContent).toBe(
      "11 waiting for you",
    );
    inbox = FIVE;
  });
});
