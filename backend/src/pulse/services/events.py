"""Turn successive job snapshots into user-facing events. Pure logic; no I/O."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from pulse.constants import IDLE_GPU_UTIL_PERCENT, MIN_POINTS_FOR_ALERTS
from pulse.domain import EventKind, JobState
from pulse.slurm.base import JobTelemetry, NodeStats, SlurmJob


@dataclass(frozen=True, slots=True)
class DetectedEvent:
    slurm_id: str
    kind: EventKind
    message: str


_TERMINAL_EVENTS: dict[JobState, EventKind] = {
    JobState.COMPLETED: EventKind.JOB_COMPLETED,
    JobState.FAILED: EventKind.JOB_FAILED,
    JobState.TIMEOUT: EventKind.JOB_TIMED_OUT,
    JobState.CANCELLED: EventKind.JOB_CANCELLED,
}


def state_change_event(
    prev: JobState | None, job: SlurmJob, error: str | None = None
) -> DetectedEvent | None:
    """Event for a state transition, or None if the change isn't worth announcing.

    ``prev`` is None for a job seen for the first time; ``error`` is what a
    failed job's output says went wrong. Moves out of a terminal
    state (e.g. a requeue) are silent; the following start is announced instead.
    """
    if prev == job.state or (prev is not None and prev.is_terminal):
        return None
    if job.state is JobState.RUNNING:
        where = f" on {job.node_list}" if job.node_list else ""
        return DetectedEvent(job.slurm_id, EventKind.JOB_STARTED, f"{job.name} started{where}")
    kind = _TERMINAL_EVENTS.get(job.state)
    if kind is None:
        return None
    return DetectedEvent(job.slurm_id, kind, _terminal_message(job, error))


def _terminal_message(job: SlurmJob, error: str | None) -> str:
    match job.state:
        case JobState.COMPLETED:
            return f"{job.name} completed in {format_duration(job.elapsed_s)}"
        case JobState.CANCELLED:
            return f"{job.name} was cancelled"
        case JobState.TIMEOUT:
            return f"{job.name} ran until its time limit ({format_duration(job.elapsed_s)})"
        case _:
            detail = error or job.reason or (f"exit code {job.exit_code}" if job.exit_code else "")
            return f"{job.name} failed" + (f" — {detail}" if detail else "")


def is_near_time_limit(job: SlurmJob, ratio: float) -> bool:
    return (
        job.state is JobState.RUNNING
        and job.time_limit_s is not None
        and job.elapsed_s >= ratio * job.time_limit_s
    )


def is_stalled(telemetry: JobTelemetry | None, now: datetime, stall_after: timedelta) -> bool:
    return (
        telemetry is not None
        and telemetry.log_updated_at is not None
        and now - telemetry.log_updated_at >= stall_after
    )


def track_idle_gpus(
    since: dict[str, str], nodes: dict[str, NodeStats], now: datetime
) -> dict[str, str]:
    """When each GPU went idle, kept for as long as every reading says it still is."""
    idle: dict[str, str] = {}
    for node, stats in nodes.items():
        for index, gpu in enumerate(stats["gpus"]):
            if gpu["util"] < IDLE_GPU_UTIL_PERCENT:
                key = f"{node}/{index}"
                idle[key] = since.get(key, now.isoformat())
    return idle


def count_idle_gpus(since: dict[str, str], now: datetime, window: timedelta) -> int:
    """GPUs idle for at least ``window``."""
    return sum(now - datetime.fromisoformat(t) >= window for t in since.values())


def format_duration(seconds: int) -> str:
    hours, rest = divmod(max(seconds, 0), 3600)
    minutes = rest // 60
    return f"{hours}h {minutes:02d}m" if hours else f"{minutes}m"


# Metric alerts. They apply to loss-like metrics, where lower is better.


@dataclass(slots=True)
class MetricLatches:
    """One-shot flags so each metric alert fires once per episode."""

    nan: bool = False
    divergence: bool = False
    plateau: bool = False


def metric_alerts(
    job: SlurmJob,
    primary: str | None,
    summaries: dict[str, dict[str, Any]],
    non_finite: Iterable[str],
    latches: MetricLatches,
    now: datetime,
    *,
    diverge_percent: int,
    plateau_minutes: int,
) -> list[DetectedEvent]:
    """NaN/Inf losses, diverging loss and plateaus. Updates ``latches`` in place."""
    events: list[DetectedEvent] = []
    broken = sorted(n for n in non_finite if n == primary or "loss" in n.lower())
    if broken and not latches.nan:
        latches.nan = True
        events.append(
            DetectedEvent(
                job.slurm_id, EventKind.JOB_NAN, f"{job.name}: {broken[0]} became NaN/Inf"
            )
        )

    s = summaries.get(primary or "")
    if s is None or s["n"] < MIN_POINTS_FOR_ALERTS or job.state is not JobState.RUNNING:
        return events

    # Compare smoothed against smoothed: noise and one-off good batches don't count.
    best, smoothed = s.get("ema_min", s["min"]), s["ema"]
    limit = best + abs(best) * diverge_percent / 100
    if smoothed > limit and not latches.divergence:
        latches.divergence = True
        events.append(
            DetectedEvent(
                job.slurm_id,
                EventKind.JOB_DIVERGING,
                f"{job.name}: {primary} is rising ({smoothed:.4g}, best {s['min']:.4g})",
            )
        )
    elif smoothed <= best + abs(best) * diverge_percent / 200:
        latches.divergence = False  # recovered well below the threshold

    # A job can't have been stuck for longer than it has run, whatever its files say.
    since = datetime.fromisoformat(s["best_at"])
    if job.start_time is not None and job.start_time > since:
        since = job.start_time
    stuck_for = now - since
    if stuck_for >= timedelta(minutes=plateau_minutes):
        if not latches.plateau:
            latches.plateau = True
            events.append(
                DetectedEvent(
                    job.slurm_id,
                    EventKind.JOB_PLATEAU,
                    f"{job.name}: no improvement in {primary} for "
                    f"{format_duration(int(stuck_for.total_seconds()))} (best {s['min']:.4g})",
                )
            )
    else:
        latches.plateau = False  # a new best resets it
    return events
