/**
 * The two readers every phone screen draws its answers through (#1788): an answer in the shape
 * the screen reads is kept, anything else reads as empty and FAILED — and nothing has failed
 * before the first answer.
 */
import { describe, expect, it } from "vitest";

import { readList, readRecord } from "./answer-shape";

describe("readList", () => {
  it("keeps a list answer as it came, and a failed refetch keeps its rows", () => {
    const rows = [{ id: "a" }];
    expect(readList({ data: rows, isError: false })).toEqual({ rows, failed: false });
    expect(readList({ data: rows, isError: true })).toEqual({ rows, failed: true });
  });

  it("has not failed before the first answer, and has once the read failed", () => {
    expect(readList({ data: undefined, isError: false })).toEqual({ rows: [], failed: false });
    expect(readList({ data: undefined, isError: true })).toEqual({ rows: [], failed: true });
  });

  it.each([
    ["an object", { items: [{ id: "a" }] }],
    ["null", null],
    ["a number", 3],
  ])("reads %s where a list belongs as no rows that failed", (_what, data) => {
    expect(readList({ data: data as unknown, isError: false })).toEqual({
      rows: [],
      failed: true,
    });
  });

  it("takes the list out of an object answer, and fails when the object has none", () => {
    const pick = (board: { items: { id: string }[] }) => board.items;
    const items = [{ id: "a" }];
    expect(readList({ data: { items }, isError: false }, pick)).toEqual({
      rows: items,
      failed: false,
    });
    expect(readList({ data: [{ items }] as never, isError: false }, pick)).toEqual({
      rows: [],
      failed: true,
    });
    expect(readList({ data: {} as never, isError: false }, pick).failed).toBe(true);
    expect(readList({ data: null as never, isError: false }, pick).failed).toBe(true);
  });

  it("hands back the same empty list every time, so a memo on the rows does not rerun", () => {
    expect(readList({ data: undefined, isError: false }).rows).toBe(
      readList({ data: {}, isError: false }).rows,
    );
  });
});

describe("readRecord", () => {
  it("keeps an object answer, and a failed refetch keeps it", () => {
    const value = { total: 1 };
    expect(readRecord({ data: value, isError: false })).toEqual({ value, failed: false });
    expect(readRecord({ data: value, isError: true })).toEqual({ value, failed: true });
  });

  it("has not failed before the first answer", () => {
    expect(readRecord({ data: undefined, isError: false })).toEqual({
      value: undefined,
      failed: false,
    });
  });

  it.each([
    ["a list", [{ total: 1 }]],
    ["null", null],
    ["a string", "Internal Server Error"],
  ])("reads %s where an object belongs as nothing that failed", (_what, data) => {
    expect(readRecord({ data: data as unknown, isError: false })).toEqual({
      value: undefined,
      failed: true,
    });
  });
});
