import { describe, expect, it } from "vitest";
import { fmt } from "./format";

describe("fmt", () => {
  it("shortens large numbers", () => {
    expect([fmt(999), fmt(1_500), fmt(2_300_000)]).toEqual(["999", "1.5k", "2.3M"]);
  });
});
