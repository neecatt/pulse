import { describe, expect, it } from "vitest";

import type { Job } from "@/api/types";

import { LIMIT_REASON, PENDING_REASONS } from "./labels";
import { pendingReason, untilStart } from "./queue";

const NOW = Date.parse("2026-01-01T12:00:00Z");

function job(expected: string | null, state: Job["state"] = "PENDING"): Job {
  return { state, expected_start: expected } as Job;
}

describe("untilStart", () => {
  it("counts down to the scheduler's estimate", () => {
    expect(untilStart(job("2026-01-01T14:30:00Z"), NOW)).toBe(2.5 * 3600);
  });

  it("drops passed estimates and jobs that aren't queued", () => {
    expect(untilStart(job("2026-01-01T11:00:00Z"), NOW)).toBeNull();
    expect(untilStart(job(null), NOW)).toBeNull();
    expect(untilStart(job("2026-01-01T14:30:00Z", "RUNNING"), NOW)).toBeNull();
  });
});

describe("pendingReason", () => {
  it("explains common reasons and usage limits", () => {
    expect(pendingReason("Priority")).toBe(PENDING_REASONS["Priority"]);
    expect(pendingReason("QOSMaxGPUPerUserLimit")).toBe(LIMIT_REASON);
    expect(pendingReason("AssocGrpGRES")).toBe(LIMIT_REASON);
    expect(pendingReason("AssocMaxJobsLimit")).toBe(LIMIT_REASON);
  });

  it("stays quiet about reasons it doesn't know", () => {
    expect(pendingReason("REQUEUED")).toBeNull();
    expect(pendingReason(null)).toBeNull();
    expect(pendingReason("toString")).toBeNull();
  });
});
