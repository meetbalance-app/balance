/**
 * Hand a fetched blob to the browser as a file.
 *
 * SHARED BECAUSE IT WAS NOT (#462). The desktop settings screen did this by hand; the phone screen
 * called the same mutation and consumed nothing at all. So on a phone, **Download backup** fetched
 * the entire encrypted database over the network and dropped it — no file, no message, no error.
 * The button responded and the spinner ran, which is what made it dangerous: a reader walked away
 * believing they held a backup of everything.
 *
 * Nothing here is phone-specific. A blob URL on an anchor with `download` is how every browser
 * this app supports saves a file, mobile included; the phone path had simply never been written.
 * One function so there is one behaviour, and so the next screen that needs it cannot half-do it.
 *
 * THE ANCHOR IS ATTACHED TO THE DOCUMENT before it is clicked and removed after. A detached anchor
 * is ignored by some browsers, and the failure mode is silence — the same silence this replaces.
 *
 * THE REVOKE WAITS A TASK. A blob URL revoked in the click's own task is pulled out from under a
 * save the browser has not started yet; the failure mode is a download that never appears, and it
 * is load-bearing enough on a slow machine that the wait is worth one scheduled callback.
 *
 * THE NAME IS SLUGGED, AND THAT IS NOW MEASURED RATHER THAN GUESSED.
 *
 * Chasing an exported report that arrived called `download`, this function was rewritten and the
 * name still came back `download`. The revoke was never the cause: ANY non-ASCII character in the
 * `download` attribute costs the WHOLE name, and the browser falls back to the literal word
 * `download`. On 1 September that was a headless observation and nothing was changed on the
 * strength of it. On 2 September it was measured properly, and the instrument was wrong twice
 * before it was right:
 *
 *   - a `data:` href — Chromium drops the attribute's name for those anyway, so the probe was
 *     measuring a path this function never takes;
 *   - `page.setContent` — an opaque origin, and the rule is origin-sensitive.
 *
 * The third version puts the real `saveBlobAsFile` body on a real page from the running app, and
 * runs it three ways: the headless shell, full Chromium headless, and **full Chromium HEADED in a
 * real window under Xvfb**. All three agree. `gewoon.txt` and `huishoudelijke-cashflow-augustus-
 * 2026.txt` survive; `café.txt`, `a—b.txt` and `Jaaroverzicht vermogen · augustus 2026.txt` all
 * arrive as `download`.
 *
 * SO THE NAME IS SLUGGED HERE, BY THE RULE THE BACKEND ALREADY USES — `slug_download_name` in
 * `app/services/report_archives.py`: every run of characters outside `[A-Za-z0-9-]` becomes `_`,
 * the ends are trimmed, and an empty result falls back. Deliberately NOT transliterating (`café`
 * → `cafe`), tempting as it is: the server names the archived copy with the un-transliterated
 * slug, and a local file that disagrees with the row in the vault is the defect that function's
 * own docstring was written about. The extension is kept whole, because it is what makes the file
 * openable and it is always ASCII.
 *
 * The cleanup still runs on the throwing path — the `finally` schedules it rather than doing it —
 * so a failure between creating and clicking cannot leak the blob, which for a whole-database
 * download is not a small leak.
 */
/**
 * The name a browser will actually carry, by the same rule the server slugs with.
 *
 * Exported so the one test that matters — that a name a reader could type survives at all — can
 * ask about the rule without driving a download.
 * @internal Test seam (#1560): tested without driving a download.
 */
export function downloadSafeName(fileName: string): string {
  const at = fileName.lastIndexOf(".");
  const hasExtension = at > 0 && at < fileName.length - 1;
  const stem = hasExtension ? fileName.slice(0, at) : fileName;
  const extension = hasExtension ? fileName.slice(at + 1) : "";

  const slug = (value: string) => value.replace(/[^A-Za-z0-9-]+/g, "_").replace(/^_+|_+$/g, "");
  const safeStem = slug(stem) || "balance-report";
  const safeExtension = slug(extension);
  return safeExtension ? `${safeStem}.${safeExtension}` : safeStem;
}

export function saveBlobAsFile(blob: Blob, fileName: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = downloadSafeName(fileName);
  document.body.appendChild(anchor);
  try {
    anchor.click();
  } finally {
    setTimeout(() => {
      anchor.remove();
      URL.revokeObjectURL(url);
    }, 0);
  }
}
