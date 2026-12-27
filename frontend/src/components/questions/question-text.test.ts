import { describe, expect, it } from "vitest";
import type { QuestionRead } from "@/lib/types";
import { factsLine } from "./question-text";

const t = (key: string, vars?: Record<string, string | number>) =>
  vars ? `${key}${JSON.stringify(vars)}` : key;

function question(direction: QuestionRead["direction"]): QuestionRead {
  return {
    id: "q",
    kind: "category",
    party: "Two Way",
    rows: 2,
    row_ids: ["a", "b"],
    amount_total: null,
    amount_min: null,
    amount_max: null,
    currency: null,
    certain: false,
    candidates: [],
    reason: { source: "engine" },
    pattern: null,
    trip: null,
    direction,
  };
}

describe("factsLine", () => {
  it("says paid or received only where the server knows which (#1850)", () => {
    expect(factsLine(question("out"), t)).toBe('questions.nextRows{"count":2} · questions.factOut');
    expect(factsLine(question("in"), t)).toBe('questions.nextRows{"count":2} · questions.factIn');
    expect(factsLine(question(null), t)).toBe('questions.nextRows{"count":2}');
  });
});
