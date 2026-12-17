import { describe, expect, it } from "vitest";
import { exitWorksText, joinList, keysText, orderUtilities, setUtilities, tenantBillsText } from "./addendumHelpers";

const clause = (vars: Record<string, any> = {}) => ({
  id: "c1",
  key: "deposit",
  title: "Security deposit",
  text: "… {{bills_list}} …",
  vars_def: { bills_list: { kind: "text" as const, label: "Bills" } },
  vars,
  included: true,
  sensitive: true,
  note: "",
});

describe("addendum helpers", () => {
  it("joins lists in plain English", () => {
    expect(joinList([])).toBe("");
    expect(joinList(["gas"])).toBe("gas");
    expect(joinList(["a", "b", "c"])).toBe("a, b and c");
  });

  it("names only the services the tenant pays, with providers only if typed", () => {
    const text = tenantBillsText([
      { service: "Electricity and water", provider: "Provider A", responsible: "tenant" },
      { service: "Gas", provider: "", responsible: "tenant" },
      { service: "Internet and TV", provider: "Provider B", responsible: "landlord" },
    ]);
    expect(text).toBe("electricity and water (Provider A) and gas");
  });

  it("fills empty bill blanks and keeps wording the user typed", () => {
    const d: any = { property: { utilities: [] }, clauses: [clause(), { ...clause({ bills_list: "my own words" }), id: "c2" }] };
    setUtilities(d, [{ service: "Gas", provider: "", responsible: "tenant" }]);
    expect(d.clauses[0].vars.bills_list).toBe("gas");
    expect(d.clauses[1].vars.bills_list).toBe("my own words");
    // Changing the answer updates the generated text, still not the typed text.
    setUtilities(d, [
      { service: "Gas", provider: "", responsible: "tenant" },
      { service: "Internet/TV", provider: "", responsible: "tenant" },
    ]);
    expect(d.clauses[0].vars.bills_list).toBe("gas and internet/TV");
    expect(d.clauses[1].vars.bills_list).toBe("my own words");
  });

  it("builds exit-works and keys wording from ticks and rows only", () => {
    expect(exitWorksText(["pest control", "repainting"])).toBe("repainting and pest control");
    expect(exitWorksText([])).toBe("");
    expect(keysText([{ item: "Main door key", qty: "2" }, { item: "", qty: "1" }, { item: "Parking remote", qty: "" }])).toBe("2 × main door key and parking remote");
  });
});

describe("orderUtilities", () => {
  it("keeps the standard services in a fixed order, whichever was answered first", () => {
    const rows = [
      { service: "Internet/TV", provider: "", responsible: "tenant" },
      { service: "Water tanker", provider: "", responsible: "tenant" },
      { service: "Electricity and water", provider: "", responsible: "tenant" },
      { service: "Gas", provider: "", responsible: "" },
      { service: "District cooling (chiller)", provider: "", responsible: "" },
    ];
    expect(orderUtilities(rows).map((r) => r.service)).toEqual(["Electricity and water", "District cooling (chiller)", "Gas", "Internet/TV", "Water tanker"]);
  });
});
