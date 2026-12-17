import { describe, expect, it } from "vitest";
import { toastDuration } from "./ui";

describe("message timings", () => {
  it("routine success closes after about 2.5 seconds", () => expect(toastDuration({})).toBe(2500));
  it("Undo offers stay long enough to use", () => expect(toastDuration({ action: { label: "Undo", fn: () => {} } })).toBe(8000));
  it("guidance gets reading time", () => expect(toastDuration({ info: true })).toBe(6000));
  it("errors and messages needing action stay until closed", () => {
    expect(toastDuration({ bad: true })).toBeNull();
    expect(toastDuration({ sticky: true })).toBeNull();
    expect(toastDuration({ bad: true, action: { label: "Retry", fn: () => {} } })).toBeNull();
  });
});
