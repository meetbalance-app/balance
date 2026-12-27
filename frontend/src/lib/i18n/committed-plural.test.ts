/**
 * The German singular counts one charge (#2130, from #1883 and her A4).
 *
 * The line under Safe to spend takes its count through the plural rule: *1 recurring charge* /
 * *1 terugkerende post*. The German singular said "Verpflichtet für {count} wiederkehrende
 * Gebühren", a plural under a count of one, in a construction its own plural and the card line
 * beside it do not use. It now reads as they do: "zu {count} wiederkehrender Gebühr".
 */
import { beforeAll, describe, expect, it } from "vitest";

import { loadLocaleMessages } from "./messages";
import { translate } from "./translate";

describe("the committed line in German", () => {
  beforeAll(async () => {
    await Promise.all([loadLocaleMessages("de"), loadLocaleMessages("nl")]);
  });

  it("counts one charge in the singular", () => {
    const one = translate("de", "safeToSpend.committed", { count: 1 });
    expect(one).toMatch(/^Verpflichtet zu 1 wiederkehrender Gebühr$/);
  });

  it("counts three in the plural, in the same construction", () => {
    const three = translate("de", "safeToSpend.committed", { count: 3 });
    expect(three).toMatch(/^Verpflichtet zu 3 wiederkehrenden Gebühren$/);
  });

  it("keeps the English and the Dutch singular as they are", () => {
    expect(translate("en", "safeToSpend.committed", { count: 1 })).toBe(
      "Committed to 1 recurring charge",
    );
    expect(translate("nl", "safeToSpend.committed", { count: 1 })).toBe(
      "Vastgelegd voor 1 terugkerende post",
    );
  });
});
