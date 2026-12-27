import { describe, expect, it } from "vitest";
import { fillBuckets } from "./series";

describe("fillBuckets", () => {
  it("keeps quiet periods instead of joining the points around them", () => {
    const now = Date.parse("2026-12-27T14:30:00Z");
    const rows = [{ bucket: "2026-12-27T09:00:00+00:00" }, { bucket: "2026-12-27T14:00:00+00:00" }];

    const filled = fillBuckets(rows, "24h", now);

    expect(filled).toHaveLength(25);
    expect(filled.filter((slot) => slot.row)).toHaveLength(2);
    expect(filled.at(-1)?.row).toBe(rows[1]);
    expect(filled.at(-2)?.row).toBeUndefined();
  });
});
