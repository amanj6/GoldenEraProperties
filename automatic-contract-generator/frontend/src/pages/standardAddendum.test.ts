import { describe, expect, it } from "vitest";
import { lineProblems } from "./StandardAddendum";

const KNOWN = ["deposit", "admin_charge", "apartment_no", "items"];

describe("standard addendum line checks", () => {
  it("accepts the furnished shape with {items} once at the end", () => {
    expect(lineProblems("furnished", ["AED {deposit}/- deposit.", "Handed over: {items}"], KNOWN)).toEqual([]);
  });
  it("needs {items} exactly once for furnished, never for unfurnished", () => {
    expect(lineProblems("furnished", ["No list here."], KNOWN).join(" ")).toMatch(/exactly once/);
    expect(lineProblems("unfurnished", ["List: {items}"], KNOWN).join(" ")).toMatch(/can't contain/);
  });
  it("flags unknown placeholders and {items} not at the end", () => {
    const p = lineProblems("furnished", ["Pay {rent} now.", "Items {items} and more"], KNOWN).join(" ");
    expect(p).toMatch(/Line 1: unknown placeholder \{rent\}/);
    expect(p).toMatch(/Line 2: \{items\} must come at the end/);
  });
  it("refuses an empty list", () => {
    expect(lineProblems("unfurnished", ["  "], KNOWN)).toContain("There are no lines.");
  });
});
