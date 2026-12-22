import { describe, expect, it } from "vitest";
import { formatTimestamp } from "./time";

describe("formatTimestamp", () => {
  it.each([
    [0, "0:00"],
    [75.9, "1:15"],
    [3599, "59:59"],
    [3600, "1:00:00"],
    [4503, "1:15:03"],
    [-2, "0:00"],
  ])("formats %d seconds as %s", (seconds, label) => {
    expect(formatTimestamp(seconds)).toBe(label);
  });
});
