import type { EventKind, JobState } from "@/api/types";

/** Text colour per job state; colour is reserved for state and account identity. */
export const stateTone: Record<JobState, string> = {
  RUNNING: "text-run",
  PENDING: "text-pend",
  COMPLETED: "text-muted-foreground",
  FAILED: "text-fail",
  // Running until the time limit is often the plan, so it isn't shown as a failure.
  TIMEOUT: "text-muted-foreground",
  CANCELLED: "text-muted-foreground",
};

/** How a state reads in badges; Slurm's "TIMEOUT" sounds like an error. */
export const STATE_LABELS: Record<JobState, string> = {
  RUNNING: "RUNNING",
  PENDING: "PENDING",
  COMPLETED: "COMPLETED",
  FAILED: "FAILED",
  TIMEOUT: "TIME LIMIT",
  CANCELLED: "CANCELLED",
};

export const EVENT_LABELS: Record<EventKind, string> = {
  job_started: "Job started",
  job_completed: "Job completed",
  job_timed_out: "Reached time limit",
  job_failed: "Job failed",
  job_cancelled: "Job cancelled",
  job_time_limit: "Near time limit",
  job_stalled: "Training stalled",
  job_nan: "Loss became NaN",
  job_diverging: "Loss diverging",
  job_plateau: "Loss plateaued",
  job_overrun: "Won't finish in time",
  job_idle_gpu: "GPUs unused",
};

export const EVENT_STATE: Record<EventKind, JobState> = {
  job_started: "RUNNING",
  job_completed: "COMPLETED",
  job_timed_out: "TIMEOUT",
  job_failed: "FAILED",
  job_cancelled: "CANCELLED",
  job_time_limit: "PENDING",
  job_stalled: "FAILED",
  job_nan: "FAILED",
  job_diverging: "FAILED",
  job_plateau: "PENDING",
  job_overrun: "FAILED",
  job_idle_gpu: "FAILED",
};

/** Slurm's reason for a failure, when its output doesn't say more. */
export const FAILURE_REASONS: Record<string, string> = {
  OUT_OF_MEMORY: "Ran out of memory (Slurm stopped it)",
  NODE_FAIL: "A node it ran on failed",
  BOOT_FAIL: "Its node failed to start",
  SPECIAL_EXIT: "Exited in a way Slurm marks as special",
};

/** Why a job is still queued, from Slurm's pending reason. */
export const PENDING_REASONS: Record<string, string> = {
  Priority: "Jobs with higher priority are ahead of it in the queue.",
  Resources: "It's next in line, waiting for enough nodes to free up.",
  Dependency: "Waiting for a job it depends on to finish.",
  DependencyNeverSatisfied:
    "The job it depends on didn't succeed, so this one will never start. Cancel it and resubmit.",
  BeginTime: "It was submitted to start no earlier than a set time.",
  JobHeldUser: "You put it on hold. It starts after scontrol release.",
  JobHeldAdmin: "An administrator put it on hold.",
  ReqNodeNotAvail: "The nodes it needs are unavailable, often for maintenance.",
  Reservation: "Waiting for its reservation to begin.",
  PartitionTimeLimit:
    "It asks for more time than the partition allows, so it won't start. Resubmit with a shorter --time.",
  PartitionNodeLimit:
    "It asks for more nodes than the partition allows, so it won't start. Resubmit with fewer nodes.",
  PartitionDown: "Its partition is down.",
};

/** Usage limits on the account or QOS (QOSMaxGPUPerUserLimit, AssocGrpGRES, ...). */
export const LIMIT_REASON =
  "You've reached a usage limit for your account or QOS. It starts as your other jobs finish.";
