/**
 * `/settings/investments` WAS A PAGE, and since #1820 it is a place on another one. The address
 * has been in the sidebar since every topic got its own route, so it sits in bookmarks and in the
 * browser's history; it now lands on Assets & liabilities at the investments list rather than on
 * the not-found page. An address that never named a topic still gets the not-found page.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

/* Both throw, as Next's own do: neither returns to the page that called it. */
const { redirect, notFound } = vi.hoisted(() => ({
  redirect: vi.fn((to: string) => {
    throw new Error(`redirect:${to}`);
  }),
  notFound: vi.fn(() => {
    throw new Error("not-found");
  }),
}));
vi.mock("next/navigation", () => ({ redirect, notFound }));
vi.mock("@/components/settings/settings-topic-page", () => ({ SettingsTopicPage: () => null }));

import SettingsTopicRoute from "./page";

const visit = (topic: string) => SettingsTopicRoute({ params: Promise.resolve({ topic }) });

describe("the settings topic route", () => {
  beforeEach(() => {
    redirect.mockClear();
    notFound.mockClear();
  });

  it("sends the retired investments address to its list on Assets & liabilities", async () => {
    await expect(visit("investments")).rejects.toThrow("redirect:/settings/assets#investments");
  });

  it("renders a topic that exists", async () => {
    await expect(visit("assets")).resolves.toBeTruthy();
    expect(redirect).not.toHaveBeenCalled();
  });

  it("answers an address that never was a topic with the not-found page", async () => {
    await expect(visit("nothing-of-the-sort")).rejects.toThrow("not-found");
  });
});
