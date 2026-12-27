"use client";

import { useId, useMemo, useRef, useState, type DragEvent } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Loader2,
  Upload,
  X,
} from "lucide-react";
import {
  useAccounts,
  useStartImport,
  useTask,
  useUndoImportRun,
  useBankImportPreflight,
  useCreateAccountForce,
  useUpdateAccount,
} from "@/hooks/use-api";
import { cn, formatDate, formatMoney, groupIban } from "@/lib/utils";
import { isLoanInCredit } from "@/lib/api";
import { type ManualAccountKind } from "@/lib/account-kinds";
import { KindPicker } from "@/components/dashboard/accounts/kind-picker";
import { useT } from "@/lib/i18n/context";
import { useUndoToast } from "@/components/ui/undo-toast";
import { DialogShell, DialogHead, DialogBody, DialogFoot } from "@/components/ui/dialog-shell";
import {
  IMPORT_ACCEPT_ATTR,
  importRefusalKey,
  importStartFailureKey,
  isImportFile,
} from "@/components/dashboard/import-file-support";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { shortIban } from "@/components/dashboard/duplicate-difference";
import type {
  AccountRead,
  BankImportCommitResult,
  BankImportPreviewResult,
  BankImportPreviewRow,
  DateOrder,
  ManualAccountCreate,
  TaskRead,
} from "@/lib/types";
import { HelpLink } from "@/components/help/help-link";
import { DuplicateSuspectsDialog } from "./duplicate-suspects-dialog";
import { DateOrderQuestion } from "./import-date-order-question";
import { putBack } from "./hidden-rows";

interface ImportTransactionsDialogProps {
  open: boolean;
  onClose: () => void;
  /** Closing keeps the batch, so the welcome card's Continue reopens the review where the reader
   *  left it (#1276). Every other caller starts over on close, as before. */
  keepOnClose?: boolean;
  /** Hears the names of the files the reader picked, and `[]` when the batch is thrown away. */
  onFilesChosen?: (names: string[]) => void;
}

type BatchItemStatus = "pending" | "preflighting" | "ready" | "error";

interface BatchItem {
  file: File;
  preview: BankImportPreviewResult | null;
  linkAccountId: string;
  selectedTokens: Set<string>;
  error: string | null;
  /** What creating an account from this file did to the books: reactivated one, or made one
   *  without a balance. Said once, under the account field, because neither is visible from
   *  the name alone (#629). */
  notice: string | null;
  status: BatchItemStatus;
}

type Step = "setup" | "preflighting" | "review" | "done";
type RowFilter = "all" | "toCheck";

/** What undoing this import came to (#1041): `kept` rows carry the reader's work since, `linked`
 *  rows stayed because a duplicate is hidden behind them (#1577). */
interface Undone {
  hidden: number;
  kept: number;
  linked: number;
  total: number;
}

/* THE PARSER'S WARNING CODES IN THE READER'S WORDS (#1457). A code stays the wire's name for what
   the parser could not read for certain; on screen it is a sentence, in the row's details. A code
   missing here shows as it came (`t` answers an unknown key with the key itself), so a new warning
   is never dropped in silence. A year the file does not state is not here: it holds for the whole
   file, so the file's summary says it once (#1544). */
const WARNING_KEYS: Record<string, string> = {
  date_year_from_card_payment: "import.warningYearFromCardPayment",
  sign_inferred_from_description: "import.warningSignFromDescription",
  description_kind_unknown: "import.warningDescriptionKindUnknown",
  multiline_transaction: "import.warningMultiline",
  batch_entry: "import.warningBatchEntry",
};

/* WHAT TO CHECK ON A ROW, IN WORDS (#1544). Each row showed a percentage, and on a real statement
   it was one number on every row (#1542): a figure about the file, never about the row. A row now
   names the field of THAT row the parser could not read for certain, and shows nothing when there
   is none. */
const CHECK_FIELD_KEYS: Record<string, string> = {
  date_year_from_card_payment: "import.checkFieldDate",
  sign_inferred_from_description: "import.checkFieldSign",
  description_kind_unknown: "import.checkFieldDescription",
};

function fieldsToCheck(row: BankImportPreviewRow): string[] {
  return row.warnings.flatMap((w) => {
    const key = CHECK_FIELD_KEYS[w];
    return key ? [key] : [];
  });
}

/* The stated figures a statement's rows can miss, by their wire name (#1544). */
const TOTALS_FIGURE_KEYS: Record<"out" | "in" | "closing", string> = {
  out: "import.totalsFigureOut",
  in: "import.totalsFigureIn",
  closing: "import.totalsFigureClosing",
};

/* The readers whose statement is a credit card's, by `bank_key`: ICS's (#1552), OFX's (#1796). */
const CARD_STATEMENTS = new Set(["ics_card_text", "ofx_card"]);

/** Page numbers for a sentence (#1644): a run of pages as its first and last, the rest listed. */
function pageList(pages: number[]): string {
  const runs: [number, number][] = [];
  for (const page of pages) {
    const run = runs[runs.length - 1];
    if (run && page === run[1] + 1) run[1] = page;
    else runs.push([page, page]);
  }
  return runs.map(([first, last]) => (first === last ? `${first}` : `${first}–${last}`)).join(", ");
}

/** The rows a review starts with ticked: every row the check did not flag. */
function defaultSelection(preview: BankImportPreviewResult): Set<string> {
  return new Set(
    preview.rows
      .filter((r) => !r.potential_duplicate && !r.in_psd2_window && !r.already_imported)
      .map((r) => r.import_token),
  );
}

/* A SUSPECT, NOT A FACT (#1545): the name check takes the row for one the account already has, or
   the sync covers its day. It starts unticked; ticked anyway, it is written, and the server hides
   it when its own check agrees. "Already imported" is the fact, and it cannot be ticked at all. */
function isSuspect(row: BankImportPreviewRow): boolean {
  return !row.already_imported && (row.potential_duplicate || row.in_psd2_window);
}

/** An IBAN the way the server compares one: no spaces, capitals, and "" for none (#1547). */
/** The reader's answer to how the file's dates read (#1831), which a check run again keeps. */
function answeredDateOrder(item: BatchItem): DateOrder | undefined {
  const reading = item.preview?.date_reading;
  return reading?.decided_by === "reader" ? reading.order : undefined;
}

function ibanKey(iban: string | null | undefined): string {
  return (iban ?? "").replace(/\s+/g, "").toUpperCase();
}

export function ImportTransactionsDialog({
  open,
  onClose,
  keepOnClose = false,
  onFilesChosen,
}: ImportTransactionsDialogProps) {
  const t = useT();
  const { data: accounts } = useAccounts();
  const preflightMutation = useBankImportPreflight();
  const startMutation = useStartImport();
  const createAccountMutation = useCreateAccountForce();

  const fileInputRef = useRef<HTMLInputElement>(null);

  const activeAccounts = useMemo<AccountRead[]>(
    () => (Array.isArray(accounts) ? accounts : []).filter((a) => a.is_active !== false),
    [accounts],
  );

  const [batchItems, setBatchItems] = useState<BatchItem[]>([]);
  const [processingIdx, setProcessingIdx] = useState<number>(-1);
  /* THE IMPORT THIS DIALOG STARTED (#1541): a task on the server, known by when it started, and the
     files it was handed. The dialog follows it for as long as it is open; closed, the activity row
     does. */
  const [sent, setSent] = useState<{ startedAt: string; items: BatchItem[] } | null>(null);
  /* Asked while the dialog is open or follows an import it started; shut and idle it asks nothing,
     where it used to read the task list on every dashboard load, twice (#2673). */
  const importTask = useTask("import", open || sent !== null);
  const [step, setStep] = useState<Step>("setup");
  const [expandedFile, setExpandedFile] = useState<number | null>(null);
  const [expandedToken, setExpandedToken] = useState<string | null>(null);
  const [rowFilter, setRowFilter] = useState<RowFilter>("all");
  /* The question Import asks first when the selection holds a suspect (#1545). */
  const [askSuspects, setAskSuspects] = useState(false);
  const [result, setResult] = useState<{
    imported: number;
    duplicates: number;
    skipped: number;
    alreadyImported: number;
    /** Written, and hidden at once as a second copy of a row from another source (#1455). */
    markedDuplicate: number;
    /** Left out: dated after a closed account's closing day (#2172). */
    afterClosingDay: number;
    /** The runs this import stamped (#1041), one per file that wrote rows — the handles for undoing. */
    runIds: string[];
    /** The cards of this import that have no settlement IBAN, and the one each statement names. */
    settlement: { account: AccountRead; iban: string }[];
  } | null>(null);
  /* UNDONE FROM THE DONE PANEL (#1041, her F64): one line with the result and Undo. The server
     hides the run's untouched rows and says how many it kept because the reader had worked on
     them since, or because a duplicate is hidden behind them (#1577); the bar repeats that and
     offers to put the hidden rows back. */
  const undoRun = useUndoImportRun();
  const showUndo = useUndoToast();
  const [undone, setUndone] = useState<Undone | null>(null);
  /* THE WAY TO WHAT IT HID (#1546): the duplicates screen on Hidden, filtered on these runs. */
  const [hiddenFor, setHiddenFor] = useState<string[] | null>(null);
  const [globalError, setGlobalError] = useState<string | null>(null);
  const [createName, setCreateName] = useState("");
  const [createKind, setCreateKind] = useState<ManualAccountKind>("checking");
  const [createNumber, setCreateNumber] = useState("");
  /* PASTED ROWS (#1076, F17): the box opens on request, and the text is kept exactly as pasted. */
  const [pasting, setPasting] = useState(false);
  const [pasted, setPasted] = useState("");
  const pasteId = useId();

  /* THE TASK ENDED (#1541) — adjusted while rendering, React's way for state that follows a value,
     and before the early return below, so a caller that keeps the batch reopens on its outcome. */
  if (sent && importTask?.started_at === sent.startedAt && importTask.status !== "running") {
    setSent(null);
    if (importTask.status === "done") showOutcome(sent.items, importTask);
    else setGlobalError(t("import.failed"));
  }

  if (!open) return null;

  function reset() {
    setBatchItems([]);
    setProcessingIdx(-1);
    setSent(null);
    setStep("setup");
    setExpandedFile(null);
    setExpandedToken(null);
    setRowFilter("all");
    setAskSuspects(false);
    setResult(null);
    setGlobalError(null);
    setCreateName("");
    setCreateKind("checking");
    setCreateNumber("");
    setPasting(false);
    setPasted("");
    if (fileInputRef.current) fileInputRef.current.value = "";
    onFilesChosen?.([]);
  }

  function handleClose() {
    if (!keepOnClose) reset();
    onClose();
  }

  async function processFiles(files: File[], fromPaste = false) {
    if (!files.length) return;

    /* A FILE NO READER TAKES STANDS IN THE LIST WITH A SENTENCE (#1971), and is sent nowhere: one
       dropped with another extension did nothing at all, and an .xls came in and was refused later. */
    const unreadable = (file: File) => !fromPaste && !isImportFile(file);
    const initial: BatchItem[] = files.map((file) => ({
      file,
      preview: null,
      linkAccountId: "",
      selectedTokens: new Set<string>(),
      error: unreadable(file) ? t("import.fileUnsupported") : null,
      notice: null,
      status: (unreadable(file) ? "error" : "pending") as BatchItemStatus,
    }));
    setBatchItems(initial);
    onFilesChosen?.(files.filter((file) => !unreadable(file)).map((file) => file.name));
    setStep("preflighting");
    setGlobalError(null);
    setExpandedFile(null);

    const items = [...initial];
    for (let i = 0; i < items.length; i++) {
      const base = items[i];
      // `!base` guards noUncheckedIndexedAccess; an error here is a file no reader takes.
      if (!base || base.status === "error") continue;
      setProcessingIdx(i);
      items[i] = { ...base, status: "preflighting" };
      setBatchItems([...items]);

      try {
        const prev = await preflightMutation.mutateAsync({ file: base.file });
        /* A CARD STATEMENT NAMES ITS ACCOUNT BY A NUMBER (#1552, the owner's decision of 25
           September 2026): ICS's customer number. When no account carries it yet, it fills the
           number field and the kind starts on card, so the account made from the file is the card
           the next statement links to by itself. The reader can change both. An OFX file names
           its account by a number as well (#1796), a bank account's as often as a card's. */
        const accountNumber = prev.account_resolution.detected_account_number;
        if (accountNumber && prev.account_resolution.needs_manual_linking) {
          setCreateNumber((typed) => typed || accountNumber);
          if (CARD_STATEMENTS.has(prev.bank_key)) setCreateKind("card");
        }
        /* NO SILENT FIRST ACCOUNT (#1455). An IBAN that named no account used to fall back to
           the first account in the list: the rows had been checked against no account at all,
           and all of them stood ticked for one the reader never chose. The file waits for a
           choice now. */
        items[i] = {
          ...base,
          preview: prev,
          linkAccountId: prev.account_resolution.matched_account_id ?? "",
          selectedTokens: defaultSelection(prev),
          status: "ready",
        };
      } catch (e) {
        // The reader gets the translated sentence; the diagnostic stays for whoever has to
        // fix it (#654).
        console.error("[import] parse file failed", e);
        items[i] = {
          ...base,
          // Rows the reader pasted are not "this file" to them (#1076, F17); a file of two
          // accounts, or one refused for a reason the server names, is told what to do (#1885, #2052).
          error: t(importRefusalKey(e, fromPaste)),
          status: "error",
        };
      }
      setBatchItems([...items]);
    }

    setProcessingIdx(-1);
    setStep("review");
    const firstReady = items.findIndex((it) => it.status === "ready" || it.status === "error");
    setExpandedFile(firstReady >= 0 ? firstReady : 0);
  }

  async function handleFilesChange(fileList: FileList | null) {
    await processFiles(Array.from(fileList ?? []));
  }

  async function handleDrop(event: DragEvent<HTMLButtonElement>) {
    event.preventDefault();
    await handleFilesChange(event.dataTransfer.files);
  }

  /* PASTED ROWS TRAVEL AS A FILE OF THEIR OWN (#1076, F17), so the check, the account choice, the
     commit and the undo are the ones a file gets: the server reads the same bytes at the check and
     at the commit, which is what keeps the row tokens equal. NOT TRIMMED — a table copied with an
     empty first column starts every line with a tab, and trimming would take it off the heading
     line alone and put every heading one column left of its cells. */
  async function readPasted() {
    if (!pasted.trim()) return;
    await processFiles([new File([pasted], t("import.pastedName"), { type: "text/plain" })], true);
  }

  function updateItem(idx: number, patch: Partial<BatchItem>) {
    setBatchItems((prev) => prev.map((item, i) => (i === idx ? { ...item, ...patch } : item)));
  }

  /* ANOTHER ACCOUNT, ANOTHER CHECK (#1455). "Already imported" and "looks like one you have"
     were answered for the account the preview was made for (the one the IBAN named, or none),
     and picking another account kept those answers. The preflight runs again for the account
     picked, and the ticks start over from what it says. */
  async function chooseAccount(idx: number, accountId: string) {
    const item = batchItems[idx];
    if (!item) return;
    updateItem(idx, { linkAccountId: accountId, status: "preflighting", error: null });
    try {
      const prev = await preflightMutation.mutateAsync({
        file: item.file,
        targetAccountId: accountId,
        dateOrder: answeredDateOrder(item),
      });
      updateItem(idx, { preview: prev, selectedTokens: defaultSelection(prev), status: "ready" });
    } catch (e) {
      console.error("[import] re-check for the chosen account failed", e);
      // Unchecked is not imported: the account choice goes, and the file says why.
      updateItem(idx, { linkAccountId: "", error: t("import.fileError"), status: "ready" });
    }
  }

  /* WHICH COMES FIRST, THE DAY OR THE MONTH (#1831). A date such as 09/10/2026 is 9 October or
     10 September; where the file does not say, the reader does. The check runs again in the order
     chosen, for the account chosen, and the ticks start over from what it says. */
  async function chooseDateOrder(idx: number, order: DateOrder) {
    const item = batchItems[idx];
    if (!item) return;
    updateItem(idx, { status: "preflighting", error: null });
    try {
      const prev = await preflightMutation.mutateAsync({
        file: item.file,
        targetAccountId: item.linkAccountId || undefined,
        dateOrder: order,
      });
      updateItem(idx, { preview: prev, selectedTokens: defaultSelection(prev), status: "ready" });
    } catch (e) {
      console.error("[import] re-check in the chosen date order failed", e);
      updateItem(idx, { error: t("import.fileError"), status: "ready" });
    }
  }

  function toggleToken(fileIdx: number, token: string) {
    setBatchItems((prev) =>
      prev.map((item, i) => {
        if (i !== fileIdx) return item;
        const next = new Set(item.selectedTokens);
        if (next.has(token)) next.delete(token);
        else next.add(token);
        return { ...item, selectedTokens: next };
      }),
    );
  }

  function toggleAllForFile(fileIdx: number, rows: BankImportPreviewRow[]) {
    setBatchItems((prev) =>
      prev.map((item, i) => {
        if (i !== fileIdx) return item;
        // A row the ledger already carries is never selectable, so "all" means all the others.
        const selectable = rows.filter((r) => !r.already_imported);
        const allSelected =
          selectable.length > 0 && selectable.every((r) => item.selectedTokens.has(r.import_token));
        const next = new Set(item.selectedTokens);
        if (allSelected) {
          selectable.forEach((r) => next.delete(r.import_token));
        } else {
          selectable.forEach((r) => next.add(r.import_token));
        }
        return { ...item, selectedTokens: next };
      }),
    );
  }

  async function handleCreateManualAccount(idx: number) {
    const item = batchItems[idx];
    if (!item?.preview) return;
    /* A FILE THAT NAMES NO IBAN (#1552). A credit-card statement from ICS never does, and making
       its account stopped here at "No IBAN found". The account is made under the number the reader
       types instead, with the floor the account form has: eight characters, because the transfer
       matcher looks for this value inside descriptions (`manual-account-form.tsx`). */
    const accountNumber = (item.preview.account_resolution.detected_iban ?? createNumber)
      .replace(/\s+/g, "")
      .toUpperCase();
    if (accountNumber.length < 8) {
      updateItem(idx, { error: t("import.accountNumberHint") });
      return;
    }
    const name = createName.trim();
    if (!name) {
      updateItem(idx, { error: t("import.accountNameRequired") });
      return;
    }
    // NO BALANCE IN THIS PAYLOAD (#629). This form asks for a name and a kind and nothing
    // else, so it has no balance to send; the `balance: 0` it used to send was written by the
    // server as a figure the reader typed. Omitted, a new account is created without a stated
    // balance and an existing one keeps its own.
    const payload: ManualAccountCreate = {
      iban: accountNumber,
      name,
      account_kind: createKind,
      is_own_account: true,
      // No currency: the account starts in the installation's country's (#1799), the backend's
      // default for a new account.
    };
    updateItem(idx, { error: null });
    try {
      const account = await createAccountMutation.mutateAsync(payload);
      // The server tells which of the two happened: a brand-new account from this form always
      // has no stated balance (`absent`); anything else means an existing account came back
      // with the balance it had.
      const notice =
        account.balance_source === "absent"
          ? t("import.accountCreatedWithoutBalance", { name: account.name })
          : t("import.accountReactivated", {
              name: account.name,
              balance: formatMoney(account.balance, account.currency),
              date: account.balance_as_of ? formatDate(account.balance_as_of) : "—",
            });
      setBatchItems((prev) =>
        prev.map((it, i) => {
          if (i !== idx || !it.preview) return it;
          return {
            ...it,
            notice,
            linkAccountId: account.id,
            preview: {
              ...it.preview,
              account_resolution: {
                ...it.preview.account_resolution,
                matched_account_id: account.id,
                matched_account_name: account.name,
                needs_manual_linking: false,
              },
            },
          };
        }),
      );
    } catch (e) {
      console.error("[import] link account failed", e);
      updateItem(idx, { error: t("import.fileError") });
    }
  }

  /** Sends `items`: the ready files, or the same files without their suspects (#1545). */
  async function handleImportAll(items: BatchItem[]) {
    if (!items.length) return;

    setGlobalError(null);
    /* ONE REQUEST FOR EVERY FILE, AND THE SERVER WORKS ON (#1541). The files went one request at a
       time, so the dialog was held shut and a reload stopped the import between two of them. Now
       they go up once, with the account and the rows chosen for each; the server answers at once
       and imports them as a task, which the activity row follows — whatever becomes of this
       dialog. */
    try {
      const task = await startMutation.mutateAsync(
        items.map((item) => ({
          file: item.file,
          targetAccountId: item.linkAccountId,
          selectedTokens: Array.from(item.selectedTokens),
          // The order the rows were checked in (#1831), so the commit finds the same rows.
          dateOrder: item.preview?.date_reading?.order,
        })),
      );
      setSent({ startedAt: task.started_at, items });
    } catch (e) {
      console.error("[import] start failed", e);
      // One import at a time: a second is refused rather than queued, and the first is on the row.
      // The demo refuses every start, and says so (#2052).
      setGlobalError(t(importStartFailureKey(e)));
    }
  }

  /** The done panel, from what the finished task adds up over its files — under the names each
   *  file's commit gives them. */
  function showOutcome(items: BatchItem[], task: TaskRead) {
    const count = (key: keyof BankImportCommitResult) => task.result[key] ?? 0;
    /* THE ISSUER'S IBAN, PROPOSED (#1553): a card statement names the account the card is paid at.
       A card of this import without a settlement IBAN is offered it on the done panel, once, and
       nothing is set until the reader presses. Taken now, so the line stays once it is set. */
    const settlement = new Map<string, { account: AccountRead; iban: string }>();
    for (const item of items) {
      const iban = item.preview?.account_resolution.proposed_settlement_iban;
      const account = activeAccounts.find((a) => a.id === item.linkAccountId);
      if (iban && account?.manual_account_kind === "card" && !account.settlement_iban) {
        settlement.set(account.id, { account, iban });
      }
    }

    setResult({
      imported: count("imported"),
      duplicates: count("duplicates_skipped"),
      skipped: count("skipped_unselected"),
      alreadyImported: count("already_imported"),
      markedDuplicate: count("marked_duplicate"),
      afterClosingDay: count("after_closing_day"),
      runIds: task.runs,
      settlement: [...settlement.values()],
    });
    setUndone(null);
    setStep("done");
  }

  /* The line the bar and the panel both show. A row a duplicate is hidden behind stays too, and
     when one did, the line gives both reasons (#1577). */
  function undoneLine({ hidden, kept, linked, total }: Undone): string {
    if (linked > 0) return t("import.undoneKeptLinked", { hidden, total, kept: kept + linked });
    return kept > 0
      ? t("import.undoneKept", { hidden, total, kept })
      : t("import.undone", { hidden, total });
  }

  async function undoThisImport() {
    if (!result) return;
    let hidden = 0;
    let kept = 0;
    let linked = 0;
    let total = 0;
    const hiddenIds: string[] = [];
    try {
      for (const runId of result.runIds) {
        const res = await undoRun.mutateAsync(runId);
        hidden += res.hidden;
        kept += res.kept_edited;
        linked += res.kept_linked ?? 0;
        total += res.row_count;
        hiddenIds.push(...res.hidden_ids);
      }
    } catch (error: unknown) {
      /* AN UNDO THE SERVER REFUSES SAYS SO (#1725): refused as hiding one row is, when giving a
         row's move back would take a hand-kept loan above zero. The rows stay where they are. */
      showUndo({
        message: isLoanInCredit(error)
          ? t("transactions.hideRowLoanRefused")
          : t("common.actionFailed"),
      });
      return;
    }
    const tally: Undone = { hidden, kept, linked, total };
    setUndone(tally);
    showUndo({
      message: undoneLine(tally),
      onUndo:
        hiddenIds.length > 0
          ? () => {
              // One call for the whole import (#1597).
              /* A PUT-BACK THE SERVER REFUSES SAYS SO (#1574): the rows stay hidden, the line
                 goes on saying so, and the bar says why. */
              void putBack(hiddenIds).then(
                () => setUndone(null),
                (error: unknown) =>
                  showUndo({
                    message: isLoanInCredit(error)
                      ? t("transactions.duplicatesRestoreLoanRefused")
                      : t("common.actionFailed"),
                  }),
              );
            }
          : undefined,
    });
  }

  const readyItems = batchItems.filter(
    (item) => item.status === "ready" && item.linkAccountId && item.selectedTokens.size > 0,
  );
  /* THE QUESTION BEFORE A SUSPECT GOES IN (#1545). The owner's statement had all 89 rows on
     "Potential duplicate"; one tick on "all" and one click on Import wrote them, and only the done
     panel said what that had done. Import now asks first, with the count, per file. It is built
     from the confirmation's own parts, because it has three answers and `useConfirm` has two. */
  const suspectsPerFile = readyItems.map((item) => {
    const rows = item.preview?.rows ?? [];
    return rows.filter((r) => isSuspect(r) && item.selectedTokens.has(r.import_token)).length;
  });
  const suspectCount = suspectsPerFile.reduce((sum, n) => sum + n, 0);
  const othersCount =
    readyItems.reduce((sum, item) => sum + item.selectedTokens.size, 0) - suspectCount;

  function startImport() {
    if (suspectCount > 0) setAskSuspects(true);
    else void handleImportAll(readyItems);
  }

  function importAnyway() {
    setAskSuspects(false);
    void handleImportAll(readyItems);
  }

  /** The suspects come off the review too, so it shows what went in. */
  function importOnlyTheOthers() {
    const withoutSuspects = (item: BatchItem): BatchItem => {
      const rows = item.preview?.rows ?? [];
      const suspects = new Set(rows.filter(isSuspect).map((r) => r.import_token));
      const kept = Array.from(item.selectedTokens).filter((tok) => !suspects.has(tok));
      return { ...item, selectedTokens: new Set(kept) };
    };
    const others = readyItems.map(withoutSuspects).filter((it) => it.selectedTokens.size > 0);
    setAskSuspects(false);
    setBatchItems((prev) => prev.map(withoutSuspects));
    void handleImportAll(others);
  }
  const totalSelectedTokens = batchItems.reduce((sum, item) => sum + item.selectedTokens.size, 0);
  const canImport =
    totalSelectedTokens > 0 &&
    batchItems.every((item) => item.status !== "preflighting") &&
    batchItems.filter((item) => item.status === "ready").every((item) => !!item.linkAccountId) &&
    // A file whose dates read two ways, where nothing decided, waits for the answer (#1831).
    batchItems.every((item) => item.preview?.date_reading?.decided_by !== "none");
  /* THE DIALOG MAY CLOSE WHILE THE FILES GO IN (#1541): the server imports them whatever becomes of
     it, and the activity row says how far it is and how it went. It was held shut for as long as
     the browser sent them (#1454). Cancel still waits: there is no review left to cancel. */
  const importing = sent !== null;
  const busy = startMutation.isPending || importing;
  /* The file the task is on, as the button's caption and its count of files. */
  const onFile = importing && importTask?.status === "running" ? importTask.file : null;
  const fileNumber = Math.max(1, (sent?.items.findIndex((it) => it.file.name === onFile) ?? 0) + 1);
  const creatingAccount = createAccountMutation.isPending;

  /* THE DONE PANEL'S "SHOW THEM UNDER HIDDEN" (#1546): the duplicates screen takes this dialog's
     place, on its Hidden tab and filtered on this import's runs, and closing it closes both. */
  if (hiddenFor) {
    return (
      <DuplicateSuspectsDialog
        initialView="hidden"
        importRunIds={hiddenFor}
        onClose={() => {
          setHiddenFor(null);
          handleClose();
        }}
      />
    );
  }

  return (
    /* Category B, and the most expensive one: `handleClose` calls `reset()`, so a click beside
       this dialog threw away a batch of uploaded files and every per-file token choice. */
    <DialogShell
      onClose={handleClose}
      ariaLabel={t("import.preflightTitle")}
      size="wide"
      closeOnBackdrop={false}
    >
      <DialogHead className="flex flex-shrink-0 items-center justify-between gap-3 border-b border-border pb-[16px]">
        <div className="flex items-center gap-2.5">
          <div className="w-8 h-8 rounded-lg bg-accent-soft text-accent flex items-center justify-center">
            <Upload size={16} />
          </div>
          <div>
            <h3 className="text-base font-semibold text-text-primary">
              {t("import.preflightTitle")}
            </h3>
            <p className="text-caption text-text-muted">{t("import.preflightSubtitle")}</p>
            <HelpLink page="importing" className="mt-1" />
          </div>
        </div>
        <button
          onClick={handleClose}
          className="hidden text-text-muted hover:text-text-primary sm:inline-flex"
          aria-label={t("common.close")}
        >
          <X size={18} />
        </button>
      </DialogHead>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-[22px] pb-[20px] pt-[12px]">
        {step === "done" && result ? (
          /* ── Done ── */
          <div className="space-y-3">
            <div className="flex items-center gap-2 text-income">
              <CheckCircle2 size={18} />
              <span className="text-sm font-semibold">
                {t("import.doneMessage", {
                  imported: result.imported,
                  duplicates: result.duplicates,
                })}
              </span>
            </div>
            <div className="rounded-input border border-border bg-bg-elevated p-3 text-xs text-text-secondary">
              <div>{t("import.selectedCount", { count: result.imported + result.duplicates })}</div>
              <div>{t("import.unselectedSkipped", { count: result.skipped })}</div>
              {result.alreadyImported > 0 && (
                <div>{t("import.alreadyImportedCount", { count: result.alreadyImported })}</div>
              )}
              {result.afterClosingDay > 0 && (
                <div data-testid="import-after-closing-day">
                  {t("import.afterClosingDayCount", { count: result.afterClosingDay })}
                </div>
              )}
              {/* Written and hidden at once (#1455): the server's check found them already in the
                  ledger from another source. Said here, never asked row by row. */}
              {result.markedDuplicate > 0 && (
                <div data-testid="import-marked-duplicate">
                  {t("import.markedDuplicateCount", { count: result.markedDuplicate })}
                </div>
              )}
              {result.markedDuplicate > 0 && result.runIds.length > 0 && (
                <button
                  type="button"
                  className="btn-ghost mt-2"
                  onClick={() => setHiddenFor(result.runIds)}
                  data-testid="import-show-hidden"
                >
                  {t("import.showHidden")}
                </button>
              )}
            </div>
            {/* Above Undo, so the panel still ends with it, as the help says. */}
            {result.settlement.map(({ account, iban }) => (
              <SettlementProposal key={account.id} account={account} iban={iban} />
            ))}
            {/* One line with the result and Undo (#1041, her F64): the rows leave the list the way
                a merged duplicate does, nothing is deleted, and a row the reader has worked on
                since stays and is counted. */}
            {result.runIds.length > 0 && result.imported > 0 && (
              <div
                className="flex items-center justify-between gap-3 rounded-input border border-border bg-bg-elevated px-3 py-2 text-xs text-text-secondary"
                data-testid="import-undo-line"
              >
                <span>{undone ? undoneLine(undone) : t("import.undoWhat")}</span>
                {!undone && (
                  <button
                    type="button"
                    className="btn-ghost shrink-0"
                    disabled={undoRun.isPending}
                    onClick={() => void undoThisImport()}
                    data-testid="import-undo"
                  >
                    {t("import.undoThisImport")}
                  </button>
                )}
              </div>
            )}
            <div className="flex justify-end gap-2 pb-[max(env(safe-area-inset-bottom),0.75rem)] sm:pb-0">
              <button onClick={reset} className="btn-ghost">
                {t("import.again")}
              </button>
              <button onClick={handleClose} className="btn-primary">
                {t("common.close")}
              </button>
            </div>
          </div>
        ) : step === "preflighting" ? (
          /* ── Preflighting progress ── */
          <div className="space-y-2">
            {batchItems.map((item, i) => (
              <div key={i} className="flex items-center gap-3 py-1 text-sm">
                {item.status === "preflighting" ? (
                  <Loader2 size={14} className="animate-spin text-accent flex-shrink-0" />
                ) : item.status === "ready" ? (
                  <CheckCircle2 size={14} className="text-income flex-shrink-0" />
                ) : item.status === "error" ? (
                  <AlertTriangle size={14} className="text-danger flex-shrink-0" />
                ) : (
                  <div className="w-3.5 h-3.5 rounded-full border-2 border-border flex-shrink-0" />
                )}
                <span
                  className={
                    item.status === "pending"
                      ? "text-text-muted truncate"
                      : "text-text-primary truncate"
                  }
                >
                  {item.file.name}
                </span>
                {item.status === "error" && item.error && (
                  <span className="text-danger text-[11.5px] truncate flex-shrink-0">
                    {item.error}
                  </span>
                )}
                {item.status === "ready" && item.preview && (
                  <span className="text-text-muted text-[11.5px] ml-auto flex-shrink-0">
                    {item.preview.total_rows} {t("import.entries")}
                  </span>
                )}
              </div>
            ))}
            {processingIdx >= 0 && (
              <p className="text-caption text-text-muted pt-1">
                {t("import.processingFile", { n: processingIdx + 1, total: batchItems.length })}
              </p>
            )}
          </div>
        ) : step === "review" ? (
          /* ── Review ── */
          <div className="space-y-3">
            {batchItems.map((item, fileIdx) => {
              const isExpanded = expandedFile === fileIdx;

              if (!item.preview) {
                return (
                  <div
                    key={fileIdx}
                    className="rounded-input border border-danger/40 bg-danger/5 px-4 py-3 flex items-center gap-3 text-sm"
                  >
                    <AlertTriangle size={14} className="text-danger flex-shrink-0" />
                    <span className="text-text-primary truncate font-medium">{item.file.name}</span>
                    <span className="text-danger text-[11.5px] truncate">{item.error}</span>
                  </div>
                );
              }

              const preview = item.preview;
              const needsManualLinking = preview.account_resolution.needs_manual_linking;
              /* THE IBAN BESIDE THE NAME (#1547). With two accounts of alike names the choice was
                 a guess: the list showed names only, and the file's IBAN stood in the summary,
                 away from it. Each option carries its IBAN shortened, the account with the file's
                 IBAN comes first under a heading that says so, and one with another IBAN is still
                 a choice, with a line under the field. An account without an IBAN is not warned
                 about: it has no IBAN that differs. */
              const fileIban = ibanKey(preview.account_resolution.detected_iban);
              const ibanMatch = fileIban
                ? activeAccounts.find((a) => ibanKey(a.iban) === fileIban)
                : undefined;
              const picked = activeAccounts.find((a) => a.id === item.linkAccountId);
              const pickedIban = ibanKey(picked?.iban);
              const otherIban = !!fileIban && !!pickedIban && pickedIban !== fileIban;
              const accountOption = (a: AccountRead) => {
                const short = shortIban(a.iban);
                return (
                  <SelectItem key={a.id} value={a.id}>
                    {a.name}
                    {short ? (
                      <>
                        {" · "}
                        <span className="font-mono text-text-subtle">{short}</span>
                      </>
                    ) : null}
                  </SelectItem>
                );
              };
              const otherAccounts = activeAccounts.filter((a) => a.id !== ibanMatch?.id);
              const accountOptions = ibanMatch ? (
                <>
                  <SelectGroup>
                    <SelectLabel>{t("import.accountMatchesFile")}</SelectLabel>
                    {accountOption(ibanMatch)}
                  </SelectGroup>
                  {otherAccounts.length > 0 && (
                    <SelectGroup>
                      <SelectLabel>{t("import.accountOthers")}</SelectLabel>
                      {otherAccounts.map(accountOption)}
                    </SelectGroup>
                  )}
                </>
              ) : (
                activeAccounts.map(accountOption)
              );
              const totals = preview.totals;
              const scan = preview.scan;
              // A year the file does not state holds for the whole file: the summary says it once.
              const assumedYears = new Set<string>();
              for (const r of preview.rows) {
                if (r.warnings.includes("date_year_guessed"))
                  assumedYears.add(r.booking_date.slice(0, 4));
              }
              const filteredRows: BankImportPreviewRow[] = (() => {
                if (rowFilter === "toCheck")
                  return preview.rows.filter((r) => fieldsToCheck(r).length > 0);
                return preview.rows;
              })();
              // "All" means all the rows that can be ticked: one the ledger already carries
              // never counts against it.
              const tickableRows = filteredRows.filter((r) => !r.already_imported);
              const allFilteredSelected =
                tickableRows.length > 0 &&
                tickableRows.every((r) => item.selectedTokens.has(r.import_token));

              return (
                <div key={fileIdx} className="rounded-input border border-border overflow-hidden">
                  {/* File accordion header */}
                  <button
                    type="button"
                    className="w-full flex items-center justify-between gap-3 px-4 py-3 bg-bg-elevated hover:bg-bg-elevated/80 transition-colors text-left"
                    onClick={() => setExpandedFile(isExpanded ? null : fileIdx)}
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      {isExpanded ? (
                        <ChevronDown size={13} className="text-text-muted flex-shrink-0" />
                      ) : (
                        <ChevronRight size={13} className="text-text-muted flex-shrink-0" />
                      )}
                      <CheckCircle2 size={13} className="text-income flex-shrink-0" />
                      <span className="text-sm font-medium text-text-primary truncate">
                        {item.file.name}
                      </span>
                      <span className="text-[11.5px] text-text-muted flex-shrink-0 hidden sm:inline">
                        · {preview.bank_name}
                      </span>
                    </div>
                    <div className="flex items-center gap-2 flex-shrink-0">
                      {needsManualLinking && <AlertTriangle size={12} className="text-warn" />}
                      <span className="text-[11.5px] text-text-muted tabular-nums">
                        {item.selectedTokens.size}/{preview.total_rows}
                      </span>
                    </div>
                  </button>

                  {isExpanded && (
                    <div className="px-4 py-3 space-y-3 border-t border-border">
                      {/* Summary */}
                      <div className="rounded-input border border-border bg-bg-elevated p-3 text-xs text-text-secondary">
                        <div className="font-semibold text-text-primary">
                          {t("import.bankLabel", { name: preview.bank_name })}
                        </div>
                        <div>
                          {t("import.detectedIban", {
                            iban: preview.account_resolution.detected_iban ?? t("common.unknown"),
                          })}
                        </div>
                        <div>{t("import.totalRowsCount", { count: preview.total_rows })}</div>
                        <div>{t("import.readyForImport", { count: item.selectedTokens.size })}</div>
                        {/* The whole file looks known (#1545): every row is a suspect or already
                            imported, and at least one is a suspect. Said once, in one sentence. */}
                        {preview.rows.some(isSuspect) &&
                          preview.rows.every((r) => isSuspect(r) || r.already_imported) && (
                            <div
                              className="mt-1 font-medium text-text-primary"
                              data-testid="import-all-suspect"
                            >
                              {t("import.allRowsSuspect")}
                            </div>
                          )}
                        {/* WHAT HOLDS FOR THE WHOLE FILE IS SAID HERE, ONCE (#1544): the rows read
                            against the totals the statement states (the server compares them,
                            within half a cent, and names each figure they miss and by how much),
                            and a year the file does not state. */}
                        {totals?.adds_up && (
                          <div className="mt-1" data-testid="import-totals-hold">
                            {t("import.totalsHold", {
                              moneyOut: formatMoney(totals.stated_out),
                              moneyIn: formatMoney(totals.stated_in),
                            })}
                            {totals.opening !== null && totals.closing !== null && (
                              <div>
                                {t("import.totalsBalance", {
                                  opening: formatMoney(totals.opening),
                                  closing: formatMoney(totals.closing),
                                })}
                              </div>
                            )}
                          </div>
                        )}
                        {totals && !totals.adds_up && (
                          <div className="mt-1 text-warn" data-testid="import-totals-differ">
                            <div className="font-medium">{t("import.totalsDiffer")}</div>
                            <ul className="list-disc pl-4">
                              {totals.misses.map((m) => (
                                <li key={m.figure}>
                                  {t("import.totalsMiss", {
                                    figure: t(TOTALS_FIGURE_KEYS[m.figure]),
                                    statement: formatMoney(m.statement),
                                    rows: formatMoney(m.rows),
                                    difference: formatMoney(m.difference),
                                  })}
                                </li>
                              ))}
                            </ul>
                          </div>
                        )}
                        {/* WHAT A SCAN COULD NOT GIVE (#1644), each in its own line: a page OCR
                            got no text from and a page past the most it reads are missing from
                            the rows, and header totals it could not read checked nothing. */}
                        {scan && scan.pages_without_text.length > 0 && (
                          <div className="mt-1 text-warn" data-testid="import-scan-no-text">
                            {t("import.scanPagesWithoutText", {
                              count: scan.pages_without_text.length,
                              pages: pageList(scan.pages_without_text),
                            })}
                          </div>
                        )}
                        {scan && scan.pages_past_cap.length > 0 && (
                          <div className="mt-1 text-warn" data-testid="import-scan-past-cap">
                            {t("import.scanPagesPastCap", {
                              count: scan.pages_past_cap.length,
                              pages: pageList(scan.pages_past_cap),
                            })}
                          </div>
                        )}
                        {scan && !scan.totals_checked && (
                          <div className="mt-1 text-warn" data-testid="import-scan-totals">
                            {t("import.scanTotalsUnchecked")}
                          </div>
                        )}
                        {assumedYears.size > 0 && (
                          <div className="mt-1 text-warn" data-testid="import-year-assumed">
                            {t("import.yearAssumed", { year: [...assumedYears].join(", ") })}
                          </div>
                        )}
                      </div>

                      {/* Manual account linking */}
                      {needsManualLinking ? (
                        <div className="rounded-input border border-warn/40 bg-warn-soft p-3 space-y-3">
                          <div className="flex items-center gap-2 text-warn">
                            <AlertTriangle size={14} />
                            <span className="text-xs font-semibold">
                              {t("import.notAutoLinked")}
                            </span>
                          </div>
                          <div>
                            <label className="text-xs font-medium text-text-secondary mb-1 block">
                              {t("import.linkToExisting")}
                            </label>
                            <Select
                              value={item.linkAccountId || undefined}
                              onValueChange={(v) => void chooseAccount(fileIdx, v)}
                            >
                              <SelectTrigger className="w-full bg-bg-surface text-sm">
                                <SelectValue placeholder={t("import.selectAccount")} />
                              </SelectTrigger>
                              <SelectContent>{accountOptions}</SelectContent>
                            </Select>
                          </div>
                          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                            <input
                              value={createName}
                              onChange={(e) => setCreateName(e.target.value)}
                              placeholder={t("import.newAccountName")}
                              className="sm:col-span-2 h-9 rounded-input border border-border bg-bg-surface px-3 text-sm"
                            />
                            {/* No IBAN in the file (#1552): the number the account is made under,
                                beside its name, in the same field the name has. */}
                            {!preview.account_resolution.detected_iban && (
                              <>
                                <input
                                  value={createNumber}
                                  onChange={(e) => setCreateNumber(e.target.value)}
                                  placeholder={t("import.accountNumber")}
                                  className="h-9 rounded-input border border-border bg-bg-surface px-3 font-mono text-sm"
                                />
                                <p className="text-caption text-text-muted sm:col-span-3">
                                  {t("import.noIbanDetected")} {t("import.accountNumberHint")}
                                </p>
                              </>
                            )}
                            {/* Her picker drawing "geldt voor alle drie de kiesoppervlakken" —
                              the same list field the create form renders, so the consequence
                              line is read here too, at the moment an account is being made
                              from a statement. */}
                            <div className="sm:col-span-3">
                              <KindPicker
                                value={createKind}
                                onChange={setCreateKind}
                                idPrefix="import-account"
                              />
                            </div>
                          </div>
                          <button
                            onClick={() => void handleCreateManualAccount(fileIdx)}
                            disabled={creatingAccount}
                            className="btn-ghost text-xs"
                          >
                            {creatingAccount
                              ? t("common.loading")
                              : t("import.createManualAccount")}
                          </button>
                        </div>
                      ) : (
                        <div>
                          <label className="text-xs font-medium text-text-secondary mb-1 block">
                            {t("import.account")}
                          </label>
                          <Select
                            value={item.linkAccountId || undefined}
                            onValueChange={(v) => void chooseAccount(fileIdx, v)}
                          >
                            <SelectTrigger className="w-full bg-bg-elevated text-sm">
                              <SelectValue placeholder={t("import.selectAccount")} />
                            </SelectTrigger>
                            <SelectContent>{accountOptions}</SelectContent>
                          </Select>
                          {otherIban && (
                            <p
                              className="mt-2 flex items-start gap-1.5 text-xs text-warn"
                              data-testid="import-account-other-iban"
                            >
                              <AlertTriangle size={13} className="mt-0.5 flex-shrink-0" />
                              {t("import.accountOtherIban", {
                                iban: shortIban(preview.account_resolution.detected_iban),
                              })}
                            </p>
                          )}
                          {item.notice && (
                            <p
                              className="mt-2 text-xs text-text-secondary"
                              data-testid="import-account-notice"
                            >
                              {item.notice}
                            </p>
                          )}
                        </div>
                      )}

                      {/* WHICH COMES FIRST, THE DAY OR THE MONTH (#1831): asked where the file's
                          dates read two ways and the file itself does not say. */}
                      {preview.date_reading && (
                        <DateOrderQuestion
                          reading={preview.date_reading}
                          onChoose={(order) => void chooseDateOrder(fileIdx, order)}
                        />
                      )}

                      {/* Already imported (#794): the same line of the same statement — not a
                          suspicion, a fact, and it does not depend on a PSD2 window. */}
                      {(() => {
                        const alreadyCount = preview.rows.filter((r) => r.already_imported).length;
                        return alreadyCount > 0 ? (
                          <div className="rounded-input border border-border bg-bg-elevated px-3 py-2.5 text-xs text-text-secondary">
                            {t("import.alreadyImportedWarning", { count: alreadyCount })}
                          </div>
                        ) : null;
                      })()}

                      {/* Entries the parser refused rather than guessed at (#100, #102): an MT940
                          amount that is not the SWIFT comma form is skipped AND said here — never
                          imported lighter in silence. */}
                      {(preview.skipped_entries?.length ?? 0) > 0 && (
                        <div
                          className="rounded-input border border-border bg-warn-soft px-3 py-2.5 text-xs text-text-secondary"
                          data-testid="import-skipped-entries"
                        >
                          <div className="font-medium text-text-primary">
                            {t("import.skippedEntries", {
                              count: preview.skipped_entries?.length ?? 0,
                            })}
                          </div>
                          <ul className="mt-1 list-disc pl-4">
                            {preview.skipped_entries?.slice(0, 5).map((line) => (
                              <li key={line}>{line}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {/* PSD2 coverage banner */}
                      {preview.psd2_coverage_start &&
                        (() => {
                          const psd2Count = preview.rows.filter((r) => r.in_psd2_window).length;
                          return psd2Count > 0 ? (
                            <div className="space-y-2">
                              {psd2Count > 0 && (
                                <div className="rounded-input border border-danger/40 bg-danger/5 px-3 py-2.5 flex items-start gap-2 text-xs">
                                  <AlertTriangle
                                    size={13}
                                    className="text-danger flex-shrink-0 mt-0.5"
                                  />
                                  <div className="text-danger">
                                    <span className="font-semibold">
                                      {t("import.psd2WindowWarning", {
                                        date: formatDate(preview.psd2_coverage_start),
                                        count: psd2Count,
                                      })}
                                    </span>
                                    <span className="ml-1 text-danger/70">
                                      {t("import.psd2WindowHint")}
                                    </span>
                                  </div>
                                </div>
                              )}
                            </div>
                          ) : null;
                        })()}

                      {/* Filter toggles */}
                      <div className="flex items-center gap-1.5 flex-wrap">
                        {(["all", "toCheck"] as const).map((f) => (
                          <button
                            key={f}
                            onClick={() => setRowFilter(f)}
                            className={`rounded-full px-2.5 py-0.5 text-[11.5px] font-medium border transition-colors ${
                              rowFilter === f
                                ? "bg-accent text-white border-accent"
                                : "border-border text-text-secondary hover:border-accent/60"
                            }`}
                          >
                            {f === "all" ? t("import.filterAll") : t("import.filterToCheck")}
                          </button>
                        ))}
                        <span className="ml-auto text-[11.5px] text-text-muted">
                          {filteredRows.length} / {preview.rows.length}
                        </span>
                      </div>

                      {/* Transaction table */}
                      <div className="overflow-x-auto rounded-input border border-border">
                        <table className="text-[11.5px] w-full">
                          <thead className="bg-bg-elevated">
                            <tr>
                              <th className="px-2 py-2 text-left w-8">
                                <input
                                  type="checkbox"
                                  checked={allFilteredSelected}
                                  onChange={() => toggleAllForFile(fileIdx, filteredRows)}
                                />
                              </th>
                              <th className="px-2 py-2 text-left">{t("import.fieldDate")}</th>
                              <th className="px-2 py-2 text-left">{t("import.merchant")}</th>
                              <th className="px-2 py-2 text-right">{t("import.fieldAmount")}</th>
                            </tr>
                          </thead>
                          <tbody>
                            {filteredRows.map((row) => {
                              const checked = item.selectedTokens.has(row.import_token);
                              const toCheck = fieldsToCheck(row);
                              const shown = row.warnings.filter((w) => w !== "date_year_guessed");
                              const tokenKey = `${fileIdx}-${row.import_token}`;
                              const isExpTx = expandedToken === tokenKey;
                              const amountClass = row.amount < 0 ? "text-expense" : "text-income";
                              const rowClass = row.in_psd2_window
                                ? "border-t border-border align-top cursor-pointer bg-danger/5 hover:bg-danger/10"
                                : "border-t border-border align-top cursor-pointer hover:bg-bg-elevated/60";
                              return (
                                <>
                                  <tr
                                    key={row.import_token}
                                    className={rowClass}
                                    onClick={() => setExpandedToken(isExpTx ? null : tokenKey)}
                                  >
                                    <td className="px-2 py-2" onClick={(e) => e.stopPropagation()}>
                                      <input
                                        type="checkbox"
                                        checked={checked}
                                        disabled={row.already_imported}
                                        aria-label={
                                          row.already_imported
                                            ? t("import.alreadyImportedBadge")
                                            : undefined
                                        }
                                        onChange={() => toggleToken(fileIdx, row.import_token)}
                                      />
                                      {row.already_imported && (
                                        <span
                                          className="ml-1 text-[10.5px] text-text-muted"
                                          title={t("import.alreadyImportedBadge")}
                                        >
                                          ✓
                                        </span>
                                      )}
                                      {row.in_psd2_window && (
                                        <span
                                          className="ml-1 text-[10.5px] text-danger font-bold"
                                          title={t("import.psd2WindowBadge")}
                                        >
                                          ⚠
                                        </span>
                                      )}
                                      {!row.in_psd2_window && row.potential_duplicate && (
                                        <span
                                          className="ml-1 text-[10.5px] text-warn"
                                          title={t("import.potentialDuplicateShort")}
                                        >
                                          !
                                        </span>
                                      )}
                                    </td>
                                    <td className="px-2 py-2 text-text-secondary whitespace-nowrap">
                                      {formatDate(row.booking_date)}
                                    </td>
                                    <td className="px-2 py-2">
                                      <div className="flex items-center gap-1.5">
                                        {isExpTx ? (
                                          <ChevronDown
                                            size={11}
                                            className="text-text-muted flex-shrink-0"
                                          />
                                        ) : (
                                          <ChevronRight
                                            size={11}
                                            className="text-text-muted flex-shrink-0"
                                          />
                                        )}
                                        <div className="text-text-primary font-medium">
                                          {row.merchant_name}
                                        </div>
                                      </div>
                                      {toCheck.length > 0 && (
                                        <div className="text-[10.5px] text-warn mt-0.5 ml-4 leading-relaxed">
                                          {t("import.toCheck", {
                                            fields: toCheck.map((key) => t(key)).join(", "),
                                          })}
                                        </div>
                                      )}
                                      {row.already_imported && (
                                        <div className="text-[10.5px] text-text-muted mt-0.5 ml-4 leading-relaxed">
                                          {t("import.alreadyImportedRowHint")}
                                        </div>
                                      )}
                                      {row.in_psd2_window && (
                                        <div className="text-[10.5px] text-danger mt-0.5 ml-4 leading-relaxed">
                                          {t("import.psd2WindowRowHint")}
                                        </div>
                                      )}
                                      {!row.in_psd2_window &&
                                        row.potential_duplicate &&
                                        row.duplicate_match && (
                                          <div className="text-[10.5px] text-warn mt-0.5 ml-4 leading-relaxed">
                                            <span className="font-semibold">
                                              {t("import.potentialDuplicateShort")}
                                            </span>
                                            {" · "}
                                            {row.duplicate_match.booking_date}
                                            {" · "}
                                            {(
                                              row.duplicate_match.counterparty_name ||
                                              row.duplicate_match.description ||
                                              row.duplicate_match.transaction_id
                                            ).slice(0, 40)}
                                            {" · "}
                                            <span className="tabular">
                                              {formatMoney(row.duplicate_match.amount)}
                                            </span>
                                            {" ("}
                                            {Math.round(row.duplicate_match.similarity * 100)}
                                            {"%)"}
                                          </div>
                                        )}
                                    </td>
                                    <td
                                      className={`tabular px-2 py-2 text-right font-medium whitespace-nowrap ${amountClass}`}
                                    >
                                      {formatMoney(row.amount)}
                                    </td>
                                  </tr>
                                  {isExpTx && (
                                    <tr
                                      key={`${row.import_token}-detail`}
                                      className="border-t border-border bg-bg-elevated/40"
                                    >
                                      <td
                                        colSpan={4}
                                        className="px-4 py-3 text-[11.5px] text-text-secondary space-y-2"
                                      >
                                        {row.raw_line_excerpt && (
                                          <div>
                                            <div className="font-semibold text-text-muted mb-0.5">
                                              {t("import.evidenceRawLines")}
                                            </div>
                                            <pre className="font-mono bg-bg-surface border border-border rounded px-2 py-1.5 text-[10.5px] whitespace-pre-wrap break-all">
                                              {row.raw_line_excerpt}
                                            </pre>
                                          </div>
                                        )}
                                        {shown.length > 0 && (
                                          <div className="flex flex-wrap gap-1">
                                            {shown.map((w) => (
                                              <span
                                                key={w}
                                                className="rounded-full bg-warn/10 text-warn px-2 py-0.5 text-[10.5px] font-medium"
                                              >
                                                {t(WARNING_KEYS[w] ?? w, {
                                                  year: row.booking_date.slice(0, 4),
                                                })}
                                              </span>
                                            ))}
                                          </div>
                                        )}
                                        <div className="text-text-muted text-[10.5px]">
                                          {t("import.evidenceMeta", {
                                            strategy: row.parse_strategy,
                                            lines: row.source_lines.join(", "),
                                          })}
                                        </div>
                                      </td>
                                    </tr>
                                  )}
                                </>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>

                      {item.error && <p className="text-caption text-danger">{item.error}</p>}
                    </div>
                  )}
                </div>
              );
            })}

            {globalError && <p className="text-caption text-danger">{globalError}</p>}

            <div className="flex items-center justify-between pt-1 pb-[max(env(safe-area-inset-bottom),0.75rem)] sm:pb-0">
              <button
                onClick={reset}
                disabled={importing}
                className="btn-ghost text-sm disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]"
              >
                ← {t("common.cancel")}
              </button>
              {/* ONE LINE ON THE BUTTON. The file being read used to sit inside it as a second,
                  truncated line, and the button grew and changed shape for every file of a long
                  batch; the name is a caption beside it now, cut where the row runs out. */}
              <div className="flex min-w-0 items-center gap-3">
                {onFile && (
                  <span
                    className="text-caption text-text-muted min-w-0 max-w-[280px] truncate"
                    title={onFile}
                  >
                    {onFile}
                  </span>
                )}
                <button
                  onClick={startImport}
                  disabled={!canImport || busy}
                  className={cn(
                    "btn-primary shrink-0 disabled:opacity-[var(--disabled-opacity)] disabled:cursor-not-allowed",
                    busy && "is-waiting",
                  )}
                >
                  <span className="flex items-center gap-1.5 whitespace-nowrap">
                    {<Upload size={14} />}
                    {importing
                      ? t("import.importingFile", { n: fileNumber, total: sent.items.length })
                      : t("import.importCount", { count: totalSelectedTokens })}
                  </span>
                </button>
              </div>
            </div>
          </div>
        ) : (
          /* ── Setup ── */
          <>
            <p className="text-caption text-text-muted">{t("import.uploadHint")}</p>

            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept={IMPORT_ACCEPT_ATTR}
              onChange={(e) => void handleFilesChange(e.target.files)}
              className="hidden"
            />
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => void handleDrop(e)}
              className="w-full flex flex-col items-center justify-center gap-2 text-sm bg-bg-elevated border border-dashed border-border rounded-input px-3 py-6 text-text-secondary hover:border-accent/60 transition-colors"
            >
              <Upload size={20} className="text-text-muted" />
              <span>{t("import.dropFileHint")}</span>
              <span className="text-[11.5px] text-text-muted">{t("import.multipleFilesHint")}</span>
            </button>

            {/* PASTED ROWS (#1076, F17), the other half of "a CSV file or pasted text". A table on
                a bank's web page and a range in a spreadsheet both copy as tab-separated lines with
                their headings, and the readers a file goes through take them as they are. A quiet
                line rather than a second drop area: the file stays the common way in. */}
            {pasting ? (
              <div className="space-y-2">
                <label htmlFor={pasteId} className="text-xs font-medium text-text-secondary block">
                  {t("import.pasteLabel")}
                </label>
                <textarea
                  id={pasteId}
                  rows={6}
                  wrap="off"
                  spellCheck={false}
                  value={pasted}
                  onChange={(e) => setPasted(e.target.value)}
                  className="input-base h-auto w-full resize-y py-[8px] text-[13px]"
                />
                <p className="text-caption text-text-muted">{t("import.pasteHint")}</p>
                <div className="flex justify-end">
                  <button
                    type="button"
                    onClick={() => void readPasted()}
                    disabled={!pasted.trim()}
                    className="btn-primary disabled:opacity-[var(--disabled-opacity)] disabled:cursor-not-allowed"
                  >
                    {t("import.pasteRead")}
                  </button>
                </div>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => setPasting(true)}
                className="text-[11.5px] leading-[1.5] text-text-muted underline decoration-border underline-offset-[3px] transition-colors hover:text-text-primary"
              >
                {t("import.pasteOpen")}
              </button>
            )}

            {globalError && <p className="text-caption text-danger">{globalError}</p>}

            <div className="flex justify-end pb-[max(env(safe-area-inset-bottom),0.75rem)] sm:pb-0">
              <button onClick={handleClose} className="btn-ghost">
                {t("common.cancel")}
              </button>
            </div>
          </>
        )}
      </div>
      {askSuspects && (
        <DialogShell
          onClose={() => setAskSuspects(false)}
          ariaLabel={t("import.suspectsTitle", { count: suspectCount })}
          size="confirm"
        >
          <DialogHead className="flex flex-col gap-1.5">
            <h2 className="font-serif text-xl leading-[1.2] text-text-primary [font-weight:var(--num-weight)] [letter-spacing:var(--num-tracking)]">
              {t("import.suspectsTitle", { count: suspectCount })}
            </h2>
            <p className="text-xs leading-[1.55] text-text-secondary">{t("import.suspectsHow")}</p>
          </DialogHead>
          {readyItems.length > 1 && (
            <DialogBody>
              <ul
                className="space-y-1 text-xs text-text-secondary"
                data-testid="import-suspects-per-file"
              >
                {readyItems.map((item, i) => (
                  <li key={i} className="flex justify-between gap-3">
                    <span className="min-w-0 truncate">{item.file.name}</span>
                    <span className="tabular-nums">{suspectsPerFile[i]}</span>
                  </li>
                ))}
              </ul>
            </DialogBody>
          )}
          <DialogFoot>
            <button type="button" onClick={() => setAskSuspects(false)} className="btn-ghost">
              {t("common.back")}
            </button>
            {othersCount > 0 && (
              <button type="button" onClick={importOnlyTheOthers} className="btn-ghost">
                {t("import.suspectsOnlyOthers", { count: othersCount })}
              </button>
            )}
            <button type="button" onClick={importAnyway} className="btn-primary">
              {t("import.suspectsImportAnyway")}
            </button>
          </DialogFoot>
        </DialogShell>
      )}
    </DialogShell>
  );
}

/* ONE QUIET LINE, ONE ACTION (#1553). The statement's header names the IBAN the card is paid at;
   the settlement dialog's own update sets it (`settlement-account-dialog.tsx`), and only when the
   reader presses. A component of its own so the update is asked for only where the line stands. */
function SettlementProposal({ account, iban }: { account: AccountRead; iban: string }) {
  const t = useT();
  const update = useUpdateAccount();
  const [saved, setSaved] = useState(false);
  return (
    <div
      className="flex items-center justify-between gap-3 rounded-input border border-border bg-bg-elevated px-3 py-2 text-xs text-text-secondary"
      data-testid="import-settlement-proposal"
    >
      <span>
        {saved
          ? t("import.settlementSaved", { name: account.name })
          : t("import.settlementProposal", { name: account.name, iban: groupIban(iban) })}
      </span>
      {!saved && (
        <button
          type="button"
          className="btn-ghost shrink-0"
          disabled={update.isPending}
          onClick={() =>
            update.mutate(
              { id: account.id, body: { settlement_iban: iban } },
              { onSuccess: () => setSaved(true) },
            )
          }
        >
          {t("import.settlementUse")}
        </button>
      )}
    </div>
  );
}
