"""A simulated cluster so the app runs end to end without Slurm access.

Each account gets a deterministic set of jobs whose states advance with wall
time: within a few minutes of startup jobs start, finish, fail and approach
their time limit, and a new sweep job is submitted every 15 minutes. That is
enough to exercise the poller, events and push notifications locally.
"""

import json
import math
import zlib
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from pulse.constants import CHUNK_BYTES
from pulse.domain import Clock, JobState
from pulse.slurm.base import (
    AccountRef,
    AccountSnapshot,
    Cursors,
    FileChunk,
    GpuStats,
    HostKeys,
    JobTelemetry,
    NodeStats,
    SlurmError,
    SlurmJob,
)
from pulse.slurm.parsing import failure_summary, failures_to_read, mean_gpu_usage

SWEEP_PERIOD_S = 15 * 60
LOOKBACK = timedelta(hours=24)
UNREACHABLE_SUFFIX = ".invalid"


@dataclass(frozen=True, slots=True)
class _ScriptedJob:
    offset: int  # submit time relative to the client's start, seconds
    wait_s: int
    run_s: int
    limit_s: int
    name: str
    partition: str
    nodes: int
    gpus: int
    outcome: JobState = JobState.COMPLETED
    reason: str | None = None
    exit_code: int = 0
    log_freezes_after_s: int | None = None  # simulates a hung training loop
    # Job array task (a sweep): its index and the learning rate it tries.
    array_task: int | None = None
    lr: float | None = None
    # Learning curve (rate, floor); None derives one from the account and name.
    curve: tuple[float, float] | None = None
    diverges_at: float | None = None  # progress where the loss blows up...
    nan_at: float | None = None  # ...and where it becomes NaN
    # Share of its epochs done by the end of run_s; below 1 it runs out of time.
    pace: float = 1.0
    # GPUs per node the code actually uses; the rest sit idle. None: all of them.
    busy_gpus: int | None = None


_SCRIPT = (
    _ScriptedJob(-14 * 3600, 600, 20 * 3600, 24 * 3600, "llama-7b-sft", "gpu", 8, 32),
    _ScriptedJob(-3 * 3600, 120, 9 * 3600, 12 * 3600, "vit-l-pretrain", "gpu", 4, 16),
    # Asks for 4 GPUs per node but its code uses one.
    _ScriptedJob(-1800, 1860, 3 * 3600, 8 * 3600, "diffusion-ft", "gpu", 2, 8, busy_gpus=1),
    _ScriptedJob(-5650, 30, 5700, 6300, "gnn-sweep-17", "gpu", 1, 4),
    _ScriptedJob(
        -2400,
        60,
        2580,
        7200,
        "mixtral-eval",
        "gpu-small",
        1,
        8,
        outcome=JobState.FAILED,
        reason="OUT_OF_MEMORY",
        exit_code=137,
    ),
    _ScriptedJob(-6 * 3600, 300, 2 * 3600, 4 * 3600, "tokenizer-build", "cpu", 1, 0),
    _ScriptedJob(-600, 30, 6 * 3600, 8 * 3600, "rl-ppo", "gpu", 1, 4, log_freezes_after_s=300),
    # Waits hours in the queue behind other jobs; Slurm estimates when it starts.
    _ScriptedJob(-1200, 5 * 3600, 12 * 3600, 24 * 3600, "llama-13b-sft", "gpu", 4, 16),
    # Trains too slowly for its time limit: Pulse warns before Slurm stops it.
    _ScriptedJob(
        -330,
        30,
        8 * 3600,
        8 * 3600,
        "bert-pretrain",
        "gpu",
        2,
        8,
        outcome=JobState.TIMEOUT,
        pace=0.75,
    ),
)

# A learning-rate sweep as a 6-task job array: two tasks still queued, and the
# highest running learning rate diverges ~5 min after startup, then NaNs at ~15 min.
_SWEEP_WAIT_S = 60
_SWEEP = tuple(
    _ScriptedJob(
        offset=-started_ago - _SWEEP_WAIT_S if started_ago else -3600,
        wait_s=_SWEEP_WAIT_S if started_ago else 6 * 3600,
        run_s=run_s,
        limit_s=10 * 3600,
        name="lr-sweep",
        partition="gpu",
        nodes=1,
        gpus=4,
        array_task=task,
        lr=lr,
        curve=curve,
        diverges_at=0.36 if task == 3 else None,
        nan_at=0.42 if task == 3 else None,
    )
    for task, (lr, curve, started_ago, run_s) in enumerate(
        [
            # lr,  (rate, floor),  started seconds ago (0 = queued),  run length
            (1e-4, (2.0, 0.55), 3 * 3600, 8 * 3600),  # learns too slowly
            (3e-4, (4.0, 0.33), int(2.5 * 3600), 8 * 3600),
            (1e-3, (6.0, 0.24), 2 * 3600, 8 * 3600),  # best
            (3e-3, (7.0, 0.30), 3600, 3 * 3600),  # unstable: diverges, then NaN
            (1e-2, (7.0, 0.30), 0, 3 * 3600),
            (3e-2, (7.0, 0.30), 0, 3 * 3600),
        ]
    )
)


class MockSlurmClient:
    def __init__(self, clock: Clock | None = None) -> None:
        self._clock = clock or (lambda: datetime.now(UTC))
        self._epoch = self._clock()
        # When each job was cancelled, keyed by account and job id.
        self._cancelled: dict[tuple[str, str], datetime] = {}

    def public_key_for(self, user_id: int) -> str | None:
        return None

    async def check(self, account: AccountRef) -> HostKeys:
        if account.host.endswith(UNREACHABLE_SUFFIX):
            raise SlurmError(f"SSH to {account.host} failed: host unreachable")
        return HostKeys()

    async def close(self) -> None:
        return None

    async def cancel(self, account: AccountRef, slurm_id: str) -> None:
        await self.check(account)
        now = self._clock()
        # A job cancelled before the lookback has dropped out of the listing.
        for key in [k for k, at in self._cancelled.items() if at < now - LOOKBACK]:
            del self._cancelled[key]
        self._cancelled.setdefault((_scope(account), slurm_id), now)

    async def snapshot(
        self, account: AccountRef, cursors: Cursors, ended: Collection[str] = ()
    ) -> AccountSnapshot:
        await self.check(account)
        now = self._clock()
        # A demo account's story starts when it was created, so every visitor sees
        # jobs start, fail and diverge in their first minutes.
        epoch = account.simulated_since or self._epoch
        seed = zlib.crc32(f"{account.username}@{account.host}".encode())
        jobs: list[SlurmJob] = []
        telemetry: dict[str, JobTelemetry] = {}
        array_base = 1_000_000 + seed % 8_000_000 + 500
        for index, script in enumerate(self._scripts(now, epoch)):
            if script.array_task is None:
                slurm_id = str(1_000_000 + seed % 8_000_000 + index)
            else:
                slurm_id = f"{array_base}_{script.array_task}"
            cancelled = self._cancelled.get((_scope(account), slurm_id))
            job = self._job_at(script, slurm_id, now, epoch, cancelled)
            if job is None:
                continue
            jobs.append(job)
            if job.state is JobState.RUNNING:
                files = _metric_files(account, script, job, cursors.get(slurm_id, {}))
                telemetry[slurm_id] = self._telemetry(script, job, now, seed, files)
        for job in failures_to_read(jobs, ended):
            telemetry[job.slurm_id] = _final_output(job)
        return AccountSnapshot(jobs=jobs, telemetry=telemetry)

    def _scripts(self, now: datetime, epoch: datetime) -> list[_ScriptedJob]:
        elapsed = int((now - epoch).total_seconds())
        sweeps = [
            _ScriptedJob(
                n * SWEEP_PERIOD_S + 45, 60, 600, 1800, f"hparam-sweep-{n:02d}", "gpu", 1, 2
            )
            for n in range(elapsed // SWEEP_PERIOD_S + 1)
        ]
        return [*_SCRIPT, *_SWEEP, *sweeps]

    def _job_at(
        self,
        s: _ScriptedJob,
        slurm_id: str,
        now: datetime,
        epoch: datetime,
        cancelled: datetime | None = None,
    ) -> SlurmJob | None:
        submit = epoch + timedelta(seconds=s.offset)
        start = submit + timedelta(seconds=s.wait_s)
        end = start + timedelta(seconds=s.run_s)
        outcome, reason, exit_code = s.outcome, s.reason, s.exit_code
        if cancelled is not None and cancelled < end:
            start = min(start, cancelled)
            end, outcome, reason, exit_code = cancelled, JobState.CANCELLED, None, 0
        if now < submit or end < now - LOOKBACK:
            return None
        if now < start:
            state, elapsed = JobState.PENDING, 0
        elif now < end:
            state, elapsed = JobState.RUNNING, int((now - start).total_seconds())
        else:
            state, elapsed = outcome, int((end - start).total_seconds())
        started = state is not JobState.PENDING
        return SlurmJob(
            slurm_id=slurm_id,
            name=s.name,
            partition=s.partition,
            state=state,
            reason=reason if state.is_terminal else ("Priority" if not started else None),
            nodes=s.nodes,
            gpus=s.gpus,
            node_list=_node_range(slurm_id, s.nodes) if started else None,
            submit_time=submit,
            start_time=start if started else None,
            end_time=end if state.is_terminal else None,
            time_limit_s=s.limit_s,
            elapsed_s=elapsed,
            exit_code=exit_code if state.is_terminal else None,
            array_id=slurm_id.split("_")[0] if s.array_task is not None else None,
            expected_start=None if started else start,
        )

    @staticmethod
    def _telemetry(
        s: _ScriptedJob, job: SlurmJob, now: datetime, seed: int, files: list[FileChunk]
    ) -> JobTelemetry:
        assert job.start_time is not None
        live_s = job.elapsed_s
        if s.log_freezes_after_s is not None:
            live_s = min(live_s, s.log_freezes_after_s)
        progress = live_s / s.run_s
        wobble = math.sin(live_s / 97 + seed % 7)
        loss = round(0.28 + 2.3 * math.exp(-4.5 * progress) + 0.03 * wobble, 4)
        epochs = 10
        epoch = f"{min(epochs, 1 + int(progress * s.pace * epochs))}/{epochs}"
        step = live_s * 3
        # Sweep tasks log only progress; their loss comes from metrics.jsonl.
        loss_field = "" if s.array_task is not None else " loss={:.4f}"
        log_tail = [
            f"[step {step - 30 * i}] epoch {epoch}{loss_field.format(loss + 0.002 * i)} lr=2.0e-05"
            for i in reversed(range(8))
        ]
        frozen = s.log_freezes_after_s is not None and job.elapsed_s > s.log_freezes_after_s
        nodes = _node_stats(s, job, live_s, frozen)
        gpu_util, gpu_mem = mean_gpu_usage(nodes)
        return JobTelemetry(
            loss=loss,
            epoch=epoch,
            gpu_util=gpu_util,
            gpu_mem=gpu_mem,
            nodes=nodes,
            log_tail=log_tail,
            log_updated_at=job.start_time + timedelta(seconds=live_s) if frozen else now,
            files=files,
        )


def _scope(account: AccountRef) -> str:
    return f"{account.owner_id}:{account.username}@{account.host}:{account.simulated_since}"


def _final_output(job: SlurmJob) -> JobTelemetry:
    """How a failed demo job ends: a CUDA out-of-memory traceback on stderr."""
    log_tail = [f"[step {9000 + 30 * i}] eval batch {300 + i}/512" for i in range(6)]
    err_tail = [
        "Traceback (most recent call last):",
        '  File "/scratch/demo/eval.py", line 214, in <module>',
        "    main(cfg)",
        '  File "/scratch/demo/eval.py", line 188, in main',
        "    logits = model(batch).logits",
        '  File "/opt/conda/lib/python3.11/site-packages/torch/nn/modules/module.py", '
        "line 1736, in _call_impl",
        "    return forward_call(*args, **kwargs)",
        "torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 3.91 GiB. GPU 0 has "
        "a total capacity of 79.15 GiB of which 1.20 GiB is free.",
        f"srun: error: {job.node_list}: task 0: Exited with exit code 1",
    ]
    return JobTelemetry(
        log_tail=log_tail,
        log_updated_at=job.end_time,
        err_tail=err_tail,
        error=failure_summary([*log_tail, *err_tail]),
    )


def _node_base(slurm_id: str) -> int:
    return zlib.crc32(slurm_id.encode()) % 900


def _node_range(slurm_id: str, nodes: int) -> str:
    first = _node_base(slurm_id)
    return f"gpu{first:03d}" if nodes == 1 else f"gpu[{first:03d}-{first + nodes - 1:03d}]"


def _node_stats(s: _ScriptedJob, job: SlurmJob, live_s: int, frozen: bool) -> dict[str, NodeStats]:
    """Plausible per-node CPU, memory and per-GPU usage; one node runs a bit cooler."""
    first = _node_base(job.slurm_id)
    gpus_per_node = s.gpus // max(s.nodes, 1)
    nodes: dict[str, NodeStats] = {}
    for n in range(s.nodes):
        wobble = math.sin(live_s / 97 + n)
        cool = 12 if n == s.nodes - 1 and s.nodes > 1 else 0  # e.g. a data-loading straggler
        gpus: list[GpuStats] = [
            {
                "util": 0.0
                if frozen or (s.busy_gpus is not None and g >= s.busy_gpus)
                else round(min(100, 90 + 6 * wobble - cool - g), 1),
                "mem": round(70 + 5 * math.cos(live_s / 131 + g), 1),
            }
            for g in range(gpus_per_node)
        ]
        nodes[f"gpu{first + n:03d}"] = {
            "cpu": round(5 if frozen else 55 + 20 * wobble, 1),
            "mem": round(48 + 4 * math.cos(live_s / 211 + n), 1),
            "gpus": gpus,
        }
    return nodes


METRIC_INTERVAL_S = 60  # one metrics.jsonl record per simulated minute
VAL_EVERY = 5


def _metric_files(
    account: AccountRef, s: _ScriptedJob, job: SlurmJob, cursors: Mapping[str, int]
) -> list[FileChunk]:
    """A growing metrics.jsonl and a config.yaml, like a real training script writes."""
    run_dir = f"/scratch/{account.username}/{s.name}"
    live_s = (
        job.elapsed_s
        if s.log_freezes_after_s is None
        else min(job.elapsed_s, s.log_freezes_after_s)
    )
    # Per account and job, so the same experiment on two accounts differs a little.
    salt = zlib.crc32(f"{account.username}/{s.name}".encode()) % 100 / 100
    # Each run learns a bit differently, unless its curve is scripted.
    rate, floor = s.curve or (3.5 + 2 * salt, 0.2 + 0.25 * salt)
    lines = []
    for k in range(live_s // METRIC_INTERVAL_S + 1):
        p = k * METRIC_INTERVAL_S / s.run_s
        train_loss = floor + 2.2 * math.exp(-rate * p) + 0.04 * math.sin(k / 3 + salt)
        if s.diverges_at is not None and p > s.diverges_at:
            train_loss += math.exp(40 * (p - s.diverges_at)) - 1
        if s.nan_at is not None and p > s.nan_at:
            train_loss = math.nan
        record: dict[str, float | int] = {
            "step": k * 180,
            "train/loss": round(train_loss, 4),
            "train/acc": round(min(0.99, 0.35 + (0.65 - floor / 2) * (1 - math.exp(-rate * p))), 4),
            "lr": round(3e-4 * min(1.0, p * 20) * (0.5 + 0.5 * math.cos(math.pi * p)), 8),
        }
        if k % VAL_EVERY == 0:
            record["val/loss"] = round(floor + 0.08 + 2.1 * math.exp(-0.9 * rate * p), 4)
            record["val/acc"] = round(
                min(0.97, 0.3 + (0.62 - floor / 2) * (1 - math.exp(-0.8 * rate * p))), 4
            )
        lines.append(json.dumps(record, sort_keys=True))
    metrics = ("\n".join(lines) + "\n").encode()
    lr = s.lr if s.lr is not None else 3e-4
    config = (
        f"model: {s.name.split('-')[0]}\n"
        f"optimizer:\n  name: adamw\n  lr: {lr:.1e}\n  weight_decay: {0.01 + salt / 10:.3f}\n"
        f"batch_size: {64 if s.array_task is not None else 2 ** (5 + int(salt * 4))}\n"
        f"seed: {s.array_task if s.array_task is not None else int(salt * 1000)}\n"
        f"gpus: {s.gpus}\n"
    ).encode()

    chunks = []
    for name, data in (("metrics.jsonl", metrics), ("config.yaml", config)):
        path = f"{run_dir}/{name}"
        offset = cursors.get(path, 0)
        if name == "config.yaml":
            if offset == len(data):
                continue
            offset = 0
        if offset > len(data):
            offset = 0
        chunks.append(FileChunk(path, offset, len(data), data[offset : offset + CHUNK_BYTES]))
    return chunks
