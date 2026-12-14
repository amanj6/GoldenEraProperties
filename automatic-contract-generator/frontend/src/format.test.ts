import { describe, expect, it } from "vitest";
import { formatAED, formatDate, parseMoney } from "./format";
import { renderClause } from "./clauses";

describe("money", () => {
  it("parses to integer fils without float drift", () => {
    expect(parseMoney("85,000")).toBe(8500000);
    expect(parseMoney("90000.50")).toBe(9000050);
    expect(parseMoney("0.1")).toBe(10);
    expect(parseMoney("")).toBe(null);
    expect(parseMoney("12.345")).toBe("invalid");
    expect(parseMoney("abc")).toBe("invalid");
  });
  it("formats with AED", () => {
    expect(formatAED(8500000)).toBe("AED 85,000");
    expect(formatAED(9000050)).toBe("AED 90,000.50");
  });
});

describe("dates", () => {
  it("shows ISO dates as DD/MM/YYYY", () => {
    expect(formatDate("2027-02-01")).toBe("01/02/2027");
  });
});

describe("clause rendering", () => {
  it("marks missing variables instead of inventing them", () => {
    const c: any = { id: "1", key: "x", title: "t", text: "Pay {{fee}} by {{who}}.", vars_def: { fee: { kind: "money", label: "Fee" }, who: { kind: "choice", label: "Payer", options: ["tenant"] } }, vars: { who: "tenant" }, included: true, sensitive: false, note: "" };
    const d: any = { fields: {}, property: { furnishing: "unknown" } };
    const r = renderClause(c, d);
    expect(r.missing).toEqual(["Fee"]);
    expect(r.text).toBe("Pay [Fee] by tenant.");
    c.vars.fee = 75000;
    expect(renderClause(c, d).text).toBe("Pay AED 750 by tenant.");
  });
});

import { parseServerTime } from "./format";

describe("server times", () => {
  it("treats times without an offset as UTC", () => {
    expect(parseServerTime("2027-01-15T08:00:00").toISOString()).toBe("2027-01-15T08:00:00.000Z");
    expect(parseServerTime("2027-01-15T08:00:00+00:00").toISOString()).toBe("2027-01-15T08:00:00.000Z");
    expect(parseServerTime("2027-01-15T12:00:00+04:00").toISOString()).toBe("2027-01-15T08:00:00.000Z");
  });
});
