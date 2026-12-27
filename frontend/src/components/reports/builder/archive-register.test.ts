import { describe, expect, it } from "vitest";

import { matchesSearch, sortRegister, type RegisterRow } from "./archive-register";

const row = (over: Partial<RegisterRow> & { id: string; name: string }): RegisterRow => ({
  kind: "print",
  note: "",
  scope: null,
  periodFrom: null,
  periodTo: null,
  pages: null,
  updatedAt: null,
  schedule: null,
  ...over,
});

const print = (id: string, name: string, updated: string, from: string, pages: number) =>
  row({ id, name, updatedAt: updated, periodFrom: from, periodTo: from, pages });
const template = (id: string, name: string, pages: number) =>
  row({ id, name, kind: "template", pages });

const rows = [
  print("p1", "Kwartaal voor de boekhouder", "2026-07-14T09:00:00Z", "2026-04-01", 2),
  print("p2", "Huishoudelijke cashflow", "2026-08-27T09:00:00Z", "2026-08-01", 3),
  template("t1", "Winst & verlies", 1),
  template("t2", "Uitgavenpatroon", 1),
  row({ id: "p0", name: "Oude afdruk", updatedAt: "2026-01-02T09:00:00Z" }),
];

const names = (list: RegisterRow[]) => list.map((r) => r.id);

describe("her register's order (§16)", () => {
  it("opens on updated, newest first, and the fourteen sink under the prints", () => {
    expect(names(sortRegister(rows, "updated", true))).toEqual(["p2", "p1", "p0", "t2", "t1"]);
  });

  it("keeps the dashes at the bottom whichever way the arrow points", () => {
    expect(names(sortRegister(rows, "updated", false))).toEqual(["p0", "p1", "p2", "t2", "t1"]);
  });

  it("sinks the templates on period too, and a print without a window with them", () => {
    expect(names(sortRegister(rows, "period", true))).toEqual(["p2", "p1", "p0", "t2", "t1"]);
  });

  it("sorts names A to Z with the collator, templates interleaved — they have names", () => {
    expect(names(sortRegister(rows, "report", false))).toEqual(["p2", "p1", "p0", "t2", "t1"]);
    expect(names(sortRegister(rows, "report", true))).toEqual(["t1", "t2", "p0", "p1", "p2"]);
  });

  it("breaks a tie on the name, so equal keys never reorder at random", () => {
    expect(names(sortRegister(rows, "size", true))).toEqual(["p2", "p1", "t2", "t1", "p0"]);
  });
});

describe("the search reads the name and the line under it", () => {
  it("is case-insensitive and ignores the edges", () => {
    const r = row({ id: "x", name: "Vaste lasten 2026", note: "Alleen terugkerende posten" });
    expect(matchesSearch(r, " LASTEN ")).toBe(true);
    expect(matchesSearch(r, "terugkerende")).toBe(true);
    expect(matchesSearch(r, "vakantie")).toBe(false);
    expect(matchesSearch(r, "")).toBe(true);
  });
});
