import { describe, expect, it } from "vitest";

import type { Job } from "@/api/types";

import { jobForecast } from "./forecast";

const START = Date.parse("2026-01-01T12:00:00Z");
const HOUR = 3600 * 1000;

function job(finishHours: number | null, limitHours: number | null = 8): Job {
  return {
    state: "RUNNING",
    start_time: new Date(START).toISOString(),
    finish_at: finishHours === null ? null : new Date(START + finishHours * HOUR).toISOString(),
    time_limit_s: limitHours === null ? null : limitHours * 3600,
  } as Job;
}

describe("jobForecast", () => {
  it("says how long is left and whether it fits", () => {
    const forecast = jobForecast(job(6), START + 2 * HOUR);
    expect(forecast).toMatchObject({ remaining: 4 * 3600, needed: 6 * 3600, fits: true });
    expect(jobForecast(job(10), START + 2 * HOUR)?.fits).toBe(false);
    // Within the margin: too close to call a miss.
    expect(jobForecast(job(8.3), START)?.fits).toBe(true);
    expect(jobForecast(job(10, null), START)?.fits).toBeNull();
  });

  it("has nothing to say without a forecast or once the job stops", () => {
    expect(jobForecast(job(null))).toBeNull();
    expect(jobForecast({ ...job(6), state: "COMPLETED" })).toBeNull();
    expect(jobForecast(job(6), START + 7 * HOUR)?.remaining).toBe(0);
  });
});
