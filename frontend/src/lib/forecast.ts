import type { Job } from "@/api/types";
import { OVERRUN_MARGIN } from "@/config/constants";

/** When a running job's training should end, from the server's forecast. */
export interface Forecast {
  finishAt: string;
  /** Seconds from now; 0 once the forecast time has passed. */
  remaining: number;
  /** Run time training needs in all, from its start. */
  needed: number | null;
  /** False when that's well past the time limit; null without a limit. */
  fits: boolean | null;
}

export function jobForecast(job: Job, now: number = Date.now()): Forecast | null {
  if (job.state !== "RUNNING" || !job.finish_at) return null;
  const end = Date.parse(job.finish_at);
  const start = job.start_time ? Date.parse(job.start_time) : null;
  const needed = start === null ? null : (end - start) / 1000;
  return {
    finishAt: job.finish_at,
    remaining: Math.max(0, (end - now) / 1000),
    needed,
    fits:
      needed === null || !job.time_limit_s
        ? null
        : needed <= job.time_limit_s * (1 + OVERRUN_MARGIN),
  };
}
