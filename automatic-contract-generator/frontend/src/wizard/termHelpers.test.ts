import { describe, expect, it } from "vitest";
import { addMonths, defaultInterval, splitCheques, suggestEndDate } from "./termHelpers";

describe("end date suggestion (one year less a day)", () => {
  it.each([
    ["2027-02-01", "2028-01-31"],
    ["2027-01-01", "2027-12-31"],
    ["2027-01-31", "2028-01-30"],
    ["2027-03-01", "2028-02-29"], // the year contains 29 February 2028
    ["2028-02-29", "2029-02-28"], // leap day start
    ["2028-03-01", "2029-02-28"],
    ["2027-12-31", "2028-12-30"],
  ])("%s → %s", (start, end) => {
    expect(suggestEndDate(start)).toBe(end);
  });

  it("gives nothing for a missing or malformed date", () => {
    expect(suggestEndDate("")).toBeNull();
    expect(suggestEndDate("01/02/2027")).toBeNull();
  });
});

describe("adding months", () => {
  it("keeps the day but stops at the end of short months", () => {
    expect(addMonths("2027-01-31", 1)).toBe("2027-02-28");
    expect(addMonths("2028-01-31", 1)).toBe("2028-02-29");
    expect(addMonths("2027-08-31", 3)).toBe("2027-11-30");
    expect(addMonths("2027-11-15", 3)).toBe("2028-02-15");
  });
});

describe("splitting into cheques", () => {
  it("adds up exactly, remainder on the first cheque", () => {
    const rows = splitCheques(9000050, 4, "2027-02-01", 3);
    expect(rows.map((r) => r.amount)).toEqual([2250014, 2250012, 2250012, 2250012]);
    expect(rows.reduce((n, r) => n + (r.amount || 0), 0)).toBe(9000050);
    expect(rows.map((r) => r.date)).toEqual(["2027-02-01", "2027-05-01", "2027-08-01", "2027-11-01"]);
  });

  it("leaves dates blank without a first date and refuses nonsense", () => {
    expect(splitCheques(100000, 2, "", 6).map((r) => r.date)).toEqual(["", ""]);
    expect(splitCheques(0, 4, "2027-02-01", 3)).toEqual([]);
    expect(splitCheques(100000, 0, "2027-02-01", 3)).toEqual([]);
    expect(splitCheques(100000, 30, "2027-02-01", 1)).toEqual([]);
  });

  it("suggests an interval only when it divides the year", () => {
    expect(defaultInterval(4)).toBe(3);
    expect(defaultInterval(12)).toBe(1);
    expect(defaultInterval(5)).toBe(1);
  });
});
