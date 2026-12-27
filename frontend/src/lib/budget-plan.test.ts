/**
 * The monthly plan leaves income out by the category's own `kind` (#1042), not by its id.
 */
import { describe, expect, it } from "vitest";

import type { CategoryRead } from "@/lib/types";
import { planCategories, planTotal } from "./budget-plan";

const cat = (over: Partial<CategoryRead>): CategoryRead => ({
  id: "cat_x",
  name: "X",
  color: null,
  icon: null,
  base_currency: "EUR",
  monthly_budget: 0,
  is_system: false,
  parent_id: null,
  kind: "expense",
  ...over,
});

describe("the monthly plan", () => {
  it("leaves out a top-level income category, whatever its id, and keeps spending", () => {
    const categories = [
      cat({ id: "cat_income", kind: "income", monthly_budget: 3000 }),
      cat({ id: "cat_side_jobs", kind: "income", monthly_budget: 500 }),
      cat({ id: "cat_groceries", monthly_budget: 400 }),
    ];
    expect(planCategories(categories).map((c) => c.id)).toEqual(["cat_groceries"]);
    expect(planTotal(categories)).toBe(400);
  });
});
