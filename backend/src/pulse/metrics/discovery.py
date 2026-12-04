"""Which files in a job's working directory carry metrics or hyperparameters,
and which of them the job itself wrote.

The agent (pulse/agent/pulse_agent.py) has its own copy of these rules, since
it must stay standalone; a test keeps the two in agreement.
"""

import posixpath
import re
from collections.abc import Collection, Iterable
from typing import Literal

from pulse.constants import CONFIG_NAMES

MetricFileKind = Literal["tfevents", "jsonl", "csv", "config"]

# Files last written this long before the job started are another run's. The
# margin covers clocks that differ between the login node and the file server.
START_SLACK_SECONDS = 120
# Shorter numbers in folder names are seeds, versions and years, not Slurm job ids.
MIN_JOB_ID_DIGITS = 4


def classify(path: str) -> MetricFileKind | None:
    name = posixpath.basename(path).lower()
    if name.startswith("events.out.tfevents."):
        return "tfevents"
    if name.endswith(".jsonl") and "metric" in name:
        return "jsonl"
    if name.endswith(".csv") and ("metric" in name or name == "progress.csv"):
        return "csv"
    if name in CONFIG_NAMES:
        return "config"
    return None


def _folder_pattern(job_ids: Iterable[str]) -> re.Pattern[str] | None:
    """Matches a folder named after any of these jobs: ``5046893``, ``run_5046893``,
    ``123_4`` for an array task, but not ``150468930``."""
    ids = sorted(
        {i for i in job_ids if re.fullmatch(r"\d+(_\d+)?", i) and len(i) >= MIN_JOB_ID_DIGITS},
        key=len,
        reverse=True,
    )
    if not ids:
        return None
    return re.compile(r"(?<!\d)(?:" + "|".join(map(re.escape, ids)) + r")(?![\d])")


def own_files(
    found: list[tuple[float, str]],
    work_dir: str,
    job_id: str,
    started: float | None,
    other_jobs: Collection[str],
) -> list[tuple[float, str]]:
    """The (mtime, path) entries this job wrote, out of everything found under its
    working directory, which several jobs often share:

    - files in a folder named after this job are its own, and then the only ones;
    - files in a folder named after another of the user's jobs never are;
    - other metric files are its own only if written since it started. Config
      files are exempt: a job's ``config.yaml`` is often written before it runs.
    """
    root = work_dir.rstrip("/") + "/"

    def folders(path: str) -> str:
        return posixpath.dirname(path[len(root) :] if path.startswith(root) else path)

    mine = _folder_pattern([job_id])
    if mine is not None:
        in_own = [f for f in found if mine.search(folders(f[1]))]
        if in_own:
            return in_own
    others = _folder_pattern(i for i in other_jobs if i != job_id)
    return [
        (mtime, path)
        for mtime, path in found
        if not (others and others.search(folders(path)))
        and (
            started is None or classify(path) == "config" or mtime >= started - START_SLACK_SECONDS
        )
    ]
