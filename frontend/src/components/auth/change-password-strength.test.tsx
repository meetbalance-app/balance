/**
 * The strength meter's fourth segment counts characters, as its minimum does (#2114, item 5).
 *
 * The minimum counts code points, as the server does (#2049), but the fourth segment was earned at
 * sixteen UTF-16 units: twelve emoji and three letters and digits, fifteen characters, read as
 * twenty-seven and showed the meter full. The segment now counts the same characters.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import en from "@/lib/i18n/messages/en.json";

import { ChangePasswordPanel } from "./change-password-panel";

const EMOJI = "\u{1F600}"; // one character, two UTF-16 units

function meterFor(next: string) {
  render(<ChangePasswordPanel open onClose={vi.fn()} />);
  fireEvent.change(screen.getByLabelText(en.auth.newPassword), { target: { value: next } });
  // The panel renders in a portal, outside the render's container.
  const segments = Array.from(document.body.querySelectorAll("i.h-1.rounded-full"));
  expect(segments).toHaveLength(4);
  return segments.filter((segment) => !segment.classList.contains("bg-toggle-track-off")).length;
}

describe("the strength meter's fourth segment", () => {
  it("is not earned by fifteen characters that are twenty-seven UTF-16 units", () => {
    const next = `Aa1${EMOJI.repeat(12)}`;
    expect(Array.from(next)).toHaveLength(15);
    expect(meterFor(next)).toBe(3);
    expect(screen.getByText(en.auth.passwordFair)).toBeInTheDocument();
    expect(screen.queryByText(en.auth.passwordStrong)).toBeNull();
  });

  it("is earned by sixteen characters", () => {
    const next = `Aa1${EMOJI.repeat(13)}`;
    expect(Array.from(next)).toHaveLength(16);
    expect(meterFor(next)).toBe(4);
    expect(screen.getByText(en.auth.passwordStrong)).toBeInTheDocument();
  });
});
