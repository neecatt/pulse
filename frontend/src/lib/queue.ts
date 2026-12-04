import type { Job } from "@/api/types";

import { LIMIT_REASON, PENDING_REASONS } from "./labels";

/** Seconds until a pending job should start, or null without a usable estimate. */
export function untilStart(job: Job, now: number = Date.now()): number | null {
  if (job.state !== "PENDING" || !job.expected_start) return null;
  const seconds = (Date.parse(job.expected_start) - now) / 1000;
  // A passed estimate is stale: the scheduler hasn't looked at the job again.
  return seconds > 0 ? seconds : null;
}

/** Slurm's pending reason in plain words, when it's one people run into. */
export function pendingReason(reason: string | null): string | null {
  if (!reason) return null;
  if (Object.hasOwn(PENDING_REASONS, reason)) return PENDING_REASONS[reason] ?? null;
  return /^(QOS|Assoc)\w*(Grp|Limit)/.test(reason) ? LIMIT_REASON : null;
}
