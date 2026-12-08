import { describe, expect, it } from "vitest";
import { unresolvedBlockingCount } from "./api";
import { manualReviewError } from "./exportFlow";

describe("manualReviewError", () => {
  it("explains each missing manual review requirement instead of leaving a dead disabled button", () => {
    expect(manualReviewError([], "", false)).toContain("勾选至少一条");
    expect(manualReviewError(["e1"], "太短", false)).toContain("至少 10 个字");
    expect(manualReviewError(["e1"], "原文明确说明本人负责该模块", false)).toContain("勾选确认");
    expect(manualReviewError(["e1"], "原文明确说明本人负责该模块", true)).toBe("");
  });
});

describe("unresolvedBlockingCount", () => {
  it("counts only unresolved blocking issues, not warnings or suggestions", () => {
    expect(unresolvedBlockingCount([
      { item_id: "a", severity: "blocking", code: "unsupported", message: "x" },
      { item_id: "b", severity: "warning", code: "fit", message: "y" },
      { item_id: "c", severity: "suggestion", code: "quality", message: "z" },
      { item_id: "d", severity: "blocking", code: "unsupported", message: "w",
        resolution: { action: "source_reviewed", revision: 1 } },
    ])).toBe(1);
  });
});
