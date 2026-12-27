/**
 * The one state that said something and offered nothing.
 *
 * The owner, 2 September: *"'Nog niet bewaard' staat moederziel alleen linksboven. Ik weet niet wat
 * het betekent, waarom het daar staat, of wat ik eraan kan doen. Een toestand die iets zegt zonder
 * een handeling aan te bieden is een halve zin."*
 *
 * WHY IT IS A TEST AND NOT JUST A CHANGE. `idle` used to be a state a report passed THROUGH — the
 * autosave created the report a moment later, so nobody could act on it even if they had wanted
 * to. Since creating became the reader's own act, `idle` is where an unsaved report LIVES, for as
 * long as the reader leaves it there. The verb is the whole difference between those two readings,
 * and this fails on the code as it was: the old line rendered the same sentence with no button in
 * it.
 */
import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";

import { ReportSaveStateLine } from "./report-save-state";

function draw(node: React.ReactElement) {
  return renderWithI18n(node);
}

describe("the save line", () => {
  it("spells the clock in the app's language, not the browser's", () => {
    /* The test setup pins navigator.language to en-US; the app's source locale is en → "en-GB".
       Measured 13 September: the clock passed `undefined` and followed the browser, so a reader
       with Balance in Dutch on an English system read "Bewaard om 02:12 PM" beside "14:12"s. */
    const spy = vi.spyOn(Date.prototype, "toLocaleTimeString");
    draw(
      <ReportSaveStateLine
        status={{ kind: "saved", at: Date.parse("2026-09-02T14:12:00Z") }}
        onRetry={vi.fn()}
      />,
    );
    expect(spy).toHaveBeenCalled();
    expect(spy.mock.calls[0]?.[0], "the locale is the app's, never undefined").toBe("en-GB");
    spy.mockRestore();
  });

  it("offers the act that changes the state it is reporting", () => {
    const onSave = vi.fn();
    draw(<ReportSaveStateLine status={{ kind: "idle" }} onRetry={vi.fn()} onSave={onSave} />);

    const button = screen.getByRole("button");
    expect(button, "an unsaved report offers a way to save it").toBeTruthy();

    button.click();
    expect(onSave, "and the button is the save, not a link away from it").toHaveBeenCalledTimes(1);
  });

  it("still says what it is when there is nothing to press", () => {
    /* A surface that reports the state without OWNING the act — an archived run, say — gets the
       sentence and no button, rather than a button that leads nowhere. */
    const { container } = draw(<ReportSaveStateLine status={{ kind: "idle" }} onRetry={vi.fn()} />);

    expect(container.querySelector("[data-save-state='idle']")).toBeTruthy();
    expect(container.querySelector("button")).toBeNull();
  });

  it("leaves the other four states exactly as they were", () => {
    /* The point of the change is ONE state gaining a verb. `saved`, `saving` and `offline` are
       reports on something already under way and have nothing for the reader to press; `failed`
       already had its own verb and must not grow a second one. */
    for (const status of [
      { kind: "saving" as const },
      { kind: "offline" as const },
      { kind: "saved" as const, at: Date.parse("2026-09-02T14:12:00Z") },
    ]) {
      const { container, unmount } = draw(
        <ReportSaveStateLine status={status} onRetry={vi.fn()} onSave={vi.fn()} />,
      );
      expect(container.querySelectorAll("button"), status.kind).toHaveLength(0);
      unmount();
    }

    const { container } = draw(
      <ReportSaveStateLine status={{ kind: "failed" }} onRetry={vi.fn()} onSave={vi.fn()} />,
    );
    expect(container.querySelectorAll("button"), "failed keeps its one verb").toHaveLength(1);
  });
});
