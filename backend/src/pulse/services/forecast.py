"""When a running job will finish, from how fast its epochs go by. Pure logic; no I/O.

The poller can't see when an epoch started, only when the printed ``epoch a/b``
changes, so it keeps two marks: the first and the latest change it saw, each
with the share of training done at that moment. The pace between them leaves
out start-up (loading data, compiling), which would otherwise make every
forecast look late.
"""

import re
from datetime import datetime, timedelta
from typing import Any

from pulse.domain import JobState
from pulse.slurm.base import SlurmJob

_EPOCH = re.compile(r"(\d+)/(\d+)")

# A forecast this far past the time limit is reported; closer calls are noise.
OVERRUN_MARGIN = 0.05


def epoch_done(epoch: str | None) -> float | None:
    """Share of training done when ``a/b`` is first printed: a - 1 of b epochs."""
    m = _EPOCH.fullmatch(epoch or "")
    if not m:
        return None
    current, total = int(m.group(1)), int(m.group(2))
    if total <= 0 or not 1 <= current <= total:
        return None
    return (current - 1) / total


def record_progress(
    marks: dict[str, Any], before: str | None, epoch: str | None, now: datetime
) -> dict[str, Any]:
    """The marks after a poll: a new latest mark when the epoch moved on."""
    if epoch == before:
        return marks
    done = epoch_done(epoch)
    if done is None:
        return marks
    previous = epoch_done(before)
    if previous is None:
        # First epoch seen: only a run that is just starting says when it began.
        mark = [now.isoformat(), done]
        return {"first": mark, "last": mark} if done == 0 else {}
    if done < previous:
        return {}  # restarted from scratch or a new run in the same job
    mark = [now.isoformat(), done]
    return {"first": marks.get("first", mark), "last": mark}


def forecast_finish(marks: dict[str, Any], start_time: datetime | None) -> datetime | None:
    """Expected end of training at the pace seen so far, or None if unknown."""
    if "last" not in marks:
        return None
    first_at, first_done = datetime.fromisoformat(marks["first"][0]), marks["first"][1]
    last_at, last_done = datetime.fromisoformat(marks["last"][0]), marks["last"][1]
    if last_done > first_done:
        pace = (last_done - first_done) / (last_at - first_at).total_seconds()
    elif start_time is not None and last_done > 0 and last_at > start_time:
        pace = last_done / (last_at - start_time).total_seconds()  # includes start-up
    else:
        return None
    return last_at + timedelta(seconds=(1 - last_done) / pace)


def is_confident(marks: dict[str, Any]) -> bool:
    """Two marks apart: the pace was measured, not guessed from the start time."""
    return "last" in marks and marks["last"][1] > marks["first"][1]


def needs_more_time(job: SlurmJob, finish: datetime | None) -> int | None:
    """Seconds of run time training needs, when that's well past the time limit."""
    if (
        finish is None
        or job.state is not JobState.RUNNING
        or job.start_time is None
        or not job.time_limit_s
    ):
        return None
    needed = int((finish - job.start_time).total_seconds())
    return needed if needed > job.time_limit_s * (1 + OVERRUN_MARGIN) else None
