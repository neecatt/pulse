"""Background loop that refreshes job snapshots and records events."""

import asyncio
import contextlib
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from pulse.config import Settings
from pulse.constants import (
    CANCEL_REQUEST_SECONDS,
    FAILURES_REMEMBERED_HOURS,
    POLL_TICK_SECONDS,
    SYSTEM_PREFIX,
)
from pulse.domain import Clock, EventKind, JobState
from pulse.metrics.ingest import ingest_files, load_cursors, store_points
from pulse.metrics.logs import parse_log_metrics
from pulse.metrics.model import Point
from pulse.models import Account, Event, Job, User, utcnow
from pulse.schemas import EventOut, Monitoring
from pulse.services.broadcaster import Broadcaster
from pulse.services.demo import remove_expired_guests
from pulse.services.events import (
    DetectedEvent,
    MetricLatches,
    count_idle_gpus,
    format_duration,
    is_near_time_limit,
    is_stalled,
    metric_alerts,
    state_change_event,
    track_idle_gpus,
)
from pulse.services.forecast import (
    forecast_finish,
    is_confident,
    needs_more_time,
    record_progress,
)
from pulse.services.notifier import Notifier
from pulse.services.teams import (
    alert_recipients,
    audience,
    audiences,
    hide_username,
    partial_viewers,
)
from pulse.slurm import AccountSnapshot, JobTelemetry, SlurmClient, SlurmError, SlurmJob
from pulse.slurm.base import NodeStats
from pulse.slurm.parsing import mean_gpu_usage

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PollResult:
    user_id: int
    account_id: int
    events: list[dict[str, Any]] = field(default_factory=list)
    # Everyone who sees this account live: the owner, plus their team if it's shared.
    viewers: set[int] = field(default_factory=set)
    # Viewers who see only some of its jobs, and which: they get only those events.
    partial: dict[int, set[int]] = field(default_factory=dict)


class Poller:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        client: SlurmClient,
        notifier: Notifier,
        broadcaster: Broadcaster,
        settings: Settings,
        clock: Clock = utcnow,
    ) -> None:
        self._sessions = sessions
        self._clock = clock
        self._client = client
        self._notifier = notifier
        self._broadcaster = broadcaster
        self._settings = settings
        self._wakeup = asyncio.Event()

    def trigger(self) -> None:
        """Run the next poll now instead of waiting for the interval."""
        self._wakeup.set()

    async def run_forever(self) -> None:
        force = True  # poll everything at startup
        while True:
            try:
                await self.poll_all(force=force)
            except Exception:
                logger.exception("poll cycle failed")
            force = False
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wakeup.wait(), POLL_TICK_SECONDS)
                force = True  # trigger(): new account, app opened, settings changed
            self._wakeup.clear()

    def interval_for(self, owner: User, viewers: Iterable[int] = ()) -> int:
        """Seconds between polls of an account, by its owner's settings: fast while
        the owner, or a teammate it's shared with, is watching."""
        monitoring = Monitoring.resolve(owner.monitoring_prefs, self._settings)
        watching = {owner.id, *viewers}
        if any(self._broadcaster.has_subscribers_for(uid) for uid in watching):
            return monitoring.live_refresh_seconds
        return monitoring.idle_refresh_seconds

    async def poll_all(self, *, force: bool = True) -> None:
        """Poll every direct account that is due (or all of them when forced)."""
        now = self._clock()
        async with self._sessions() as session:
            # Even with PULSE_DEMO off now, guests made while it was on expire.
            await remove_expired_guests(session, now)
            await session.commit()
            direct = await session.scalars(
                select(Account)
                .where(Account.connection == "direct")
                .options(selectinload(Account.user))
            )
            teams = await audiences(session)
            account_ids = [a.id for a in direct if force or self._is_due(a, now, teams)]
            stale = await self._flag_silent_agents(session)
        limit = asyncio.Semaphore(self._settings.poll_concurrency)

        async def guarded(account_id: int) -> PollResult | None:
            async with limit:
                return await self.poll_account(account_id)

        results = await asyncio.gather(*(guarded(i) for i in account_ids))
        self._publish([r for r in results if r is not None] + stale)

    async def _flag_silent_agents(self, session: AsyncSession) -> list[PollResult]:
        """Agent accounts don't get polled, so notice when one stops reporting."""
        cutoff = self._clock() - timedelta(seconds=self._settings.agent_stale_seconds)
        silent = await session.scalars(
            select(Account).where(
                Account.connection == "agent",
                Account.last_polled_at < cutoff,
                Account.last_error.is_(None),
            )
        )
        results = []
        for account in silent:
            account.last_error = (
                f"The agent on {account.cluster} stopped reporting. If the cluster doesn't "
                "allow cron jobs, nothing keeps the agent running: connect this cluster "
                "directly instead (with a jump host if needed). Otherwise see "
                "~/.config/pulse-agent/agent.log on the login node."
            )
            viewers = await audience(session, account)
            results.append(
                PollResult(user_id=account.user_id, account_id=account.id, viewers=viewers)
            )
        await session.commit()
        return results

    def _publish(self, results: list[PollResult]) -> None:
        """One live update per viewer per cycle, so clients refetch once."""
        by_user: dict[int, list[PollResult]] = {}
        for result in results:
            for viewer in result.viewers or {result.user_id}:
                by_user.setdefault(viewer, []).append(result)
        for user_id, items in by_user.items():
            self._broadcaster.publish(
                user_id,
                {
                    "type": "update",
                    "accounts": [r.account_id for r in items],
                    "events": [e for r in items for e in _visible(r, user_id)],
                },
            )

    async def poll_account(self, account_id: int) -> PollResult | None:
        """Fetch a snapshot from the cluster and ingest it."""
        async with self._sessions() as session:
            account = await session.get(Account, account_id)
            if account is None:
                return None
            owner = await session.get(User, account.user_id)
            ref = account.ref(public_only=not (owner and owner.is_admin))
            cursors = await load_cursors(session, account_id)
            ended = await load_ended(session, account_id, self._clock())
        try:
            snapshot: AccountSnapshot | SlurmError = await self._client.snapshot(
                ref, cursors, ended
            )
        except SlurmError as exc:
            logger.info("account %s unreachable: %s", account_id, exc)
            snapshot = exc
        return await self.ingest(account_id, snapshot)

    async def ingest_and_publish(
        self, account_id: int, snapshot: AccountSnapshot | SlurmError
    ) -> PollResult | None:
        """Ingest a snapshot pushed by an agent and notify live clients at once."""
        result = await self.ingest(account_id, snapshot)
        if result is not None:
            self._publish([result])
        return result

    async def ingest(
        self, account_id: int, snapshot: AccountSnapshot | SlurmError
    ) -> PollResult | None:
        """Store a snapshot (or the error that prevented one), record events and
        send notifications. Shared by polling and agent reports."""
        async with self._sessions() as session:
            account = await session.get(
                Account,
                account_id,
                options=[
                    selectinload(Account.jobs).selectinload(Job.metric_files),
                    selectinload(Account.user),
                ],
            )
            if account is None:
                return None
            now = self._clock()
            result = PollResult(
                user_id=account.user_id,
                account_id=account.id,
                viewers=await audience(session, account),
                partial=await partial_viewers(session, account),
            )
            if isinstance(snapshot, SlurmError):
                account.last_error = str(snapshot)[:500]
                account.last_polled_at = now
                await session.commit()
                return result

            # The first snapshot of an account only records its jobs; announcing
            # every pre-existing job as "started" would flood the user. A demo
            # account does announce them, so its activity isn't empty at first.
            announce = account.last_polled_at is not None or account.simulated
            events = await self._apply_snapshot(session, account, snapshot, now, announce=announce)
            account.last_polled_at = now
            account.last_error = None
            account.pin_host_keys(snapshot.host_keys)
            await session.commit()

            result.events = [EventOut.model_validate(e).model_dump(mode="json") for e in events]
            if events and account.notify:
                await self._notifier.send_events(session, account.user_id, events)
            # Teammates who opted in, for the events of what's shared with them.
            for user_id, theirs in (await alert_recipients(session, account, events)).items():
                await self._notifier.send_events(
                    session, user_id, theirs, shared_by=account.user.username
                )
            return result

    def _is_due(self, account: Account, now: datetime, teams: dict[int, set[int]]) -> bool:
        if account.last_polled_at is None:
            return True
        viewers = teams.get(account.id, set())
        if account.simulated and not any(
            self._broadcaster.has_subscribers_for(u) for u in {account.user_id, *viewers}
        ):
            return False  # a demo nobody is looking at costs nothing
        # A tick of slack so a 10 s interval doesn't slip to 15 s on a 5 s tick.
        elapsed = (now - account.last_polled_at).total_seconds()
        return elapsed + POLL_TICK_SECONDS / 2 >= self.interval_for(account.user, viewers)

    async def _apply_snapshot(
        self,
        session: AsyncSession,
        account: Account,
        snapshot: AccountSnapshot,
        now: datetime,
        *,
        announce: bool,
    ) -> list[Event]:
        rows = {job.slurm_id: job for job in account.jobs}
        monitoring = Monitoring.resolve(account.user.monitoring_prefs, self._settings)
        events: list[Event] = []
        new_points: list[tuple[Job, list[Point]]] = []
        for slurm_job in snapshot.jobs:
            row = rows.get(slurm_job.slurm_id)
            previous_state = row.state if row else None
            if row is None:
                # Column defaults apply only on INSERT; set what's read before then.
                row = Job(
                    slurm_id=slurm_job.slurm_id,
                    metric_files=[],
                    hparams={},
                    tags=[],
                    metric_summary={},
                    node_stats={},
                    progress={},
                    gpu_idle_since={},
                )
                account.jobs.append(row)
            _copy_job_fields(row, slurm_job)
            requested = row.cancel_requested_at
            if requested and (now - requested).total_seconds() > CANCEL_REQUEST_SECONDS:
                row.cancel_requested_at = None

            telemetry = snapshot.telemetry.get(slurm_job.slurm_id)
            if telemetry is not None:
                epoch_before = row.epoch
                new_points.append((row, _record_telemetry(row, telemetry)))
                row.progress = record_progress(row.progress or {}, epoch_before, row.epoch, now)
            running = slurm_job.state is JobState.RUNNING
            if not running:
                row.gpu_idle_since = {}
            elif telemetry is not None and telemetry.nodes:  # GPUs are sampled now and then
                row.gpu_idle_since = track_idle_gpus(row.gpu_idle_since or {}, telemetry.nodes, now)
            row.finish_at = forecast_finish(row.progress or {}, row.start_time) if running else None

            detected = self._detect(
                row, slurm_job, previous_state, telemetry, now, monitoring, account.username
            )
            if announce:
                events.extend(
                    Event(account=account, job=row, kind=d.kind, message=d.message)
                    for d in detected
                )
        session.add_all(events)
        await session.flush()  # new jobs need ids before their points are stored
        jobs_by_id = {j.slurm_id: j for j in snapshot.jobs}
        for row, points in new_points:
            non_finite = await store_points(session, row, points, now)
            detected = self._metric_alerts(
                row, jobs_by_id[row.slurm_id], non_finite, now, monitoring
            )
            if announce:
                metric_events = [
                    Event(account=account, job=row, kind=d.kind, message=d.message)
                    for d in detected
                ]
                session.add_all(metric_events)
                events.extend(metric_events)
        return events

    def _metric_alerts(
        self,
        row: Job,
        job: SlurmJob,
        non_finite: set[str],
        now: datetime,
        monitoring: Monitoring,
    ) -> list[DetectedEvent]:
        latches = MetricLatches(row.warned_nan, row.warned_divergence, row.warned_plateau)
        detected = metric_alerts(
            job,
            row.primary_metric,
            row.metric_summary or {},
            non_finite,
            latches,
            now,
            diverge_percent=monitoring.diverge_percent,
            plateau_minutes=monitoring.plateau_minutes,
        )
        row.warned_nan, row.warned_divergence, row.warned_plateau = (
            latches.nan,
            latches.divergence,
            latches.plateau,
        )
        return detected

    def _detect(
        self,
        row: Job,
        job: SlurmJob,
        previous_state: JobState | None,
        telemetry: JobTelemetry | None,
        now: datetime,
        monitoring: Monitoring,
        username: str,
    ) -> list[DetectedEvent]:
        detected: list[DetectedEvent] = []
        # Alerts may reach teammates, who never see the owner's cluster login.
        error = hide_username(telemetry.error, username) if telemetry else None
        if change := state_change_event(previous_state, job, error):
            detected.append(change)

        warn_ratio = monitoring.time_limit_warning_percent / 100
        if not row.warned_time_limit and is_near_time_limit(job, warn_ratio):
            row.warned_time_limit = True
            assert job.time_limit_s is not None
            used = round(100 * job.elapsed_s / job.time_limit_s)
            detected.append(
                DetectedEvent(
                    job.slurm_id,
                    EventKind.JOB_TIME_LIMIT,
                    f"{job.name} has used {used}% of its time limit",
                )
            )

        needed = needs_more_time(job, row.finish_at)
        if needed and not row.warned_overrun and is_confident(row.progress or {}):
            row.warned_overrun = True
            assert job.time_limit_s is not None
            detected.append(
                DetectedEvent(
                    job.slurm_id,
                    EventKind.JOB_OVERRUN,
                    f"{job.name} won't finish in time: training needs about "
                    f"{format_duration(needed)} of its {format_duration(job.time_limit_s)} limit",
                )
            )

        idle_minutes = monitoring.idle_gpu_minutes
        row.idle_gpus = count_idle_gpus(
            row.gpu_idle_since or {}, now, timedelta(minutes=idle_minutes)
        )
        if row.idle_gpus and not row.warned_idle_gpu:
            total = job.gpus or len(row.gpu_idle_since or {})
            detected.append(
                DetectedEvent(
                    job.slurm_id,
                    EventKind.JOB_IDLE_GPU,
                    f"{job.name}: {row.idle_gpus} of {total} GPUs unused "
                    f"for {idle_minutes}+ minutes",
                )
            )
        row.warned_idle_gpu = row.idle_gpus > 0

        running = job.state is JobState.RUNNING
        if running and telemetry is not None and telemetry.log_updated_at is not None:
            stall_minutes = monitoring.stall_minutes
            stalled = is_stalled(telemetry, now, timedelta(minutes=stall_minutes))
            if stalled and not row.warned_stall:
                detected.append(
                    DetectedEvent(
                        job.slurm_id,
                        EventKind.JOB_STALLED,
                        f"{job.name} has written no output for {stall_minutes}+ minutes",
                    )
                )
            row.warned_stall = stalled
        return detected


async def load_ended(session: AsyncSession, account_id: int, now: datetime) -> list[str]:
    """Recently failed jobs that already had their final output read."""
    since = now - timedelta(hours=FAILURES_REMEMBERED_HOURS)
    rows = await session.scalars(
        select(Job.slurm_id).where(
            Job.account_id == account_id,
            Job.state == JobState.FAILED,
            (Job.end_time >= since) | Job.end_time.is_(None),
        )
    )
    return list(rows)


async def load_cancels(session: AsyncSession, account_id: int) -> list[str]:
    """Jobs on the account still waiting for the owner's cancel request."""
    rows = await session.scalars(
        select(Job.slurm_id).where(
            Job.account_id == account_id, Job.cancel_requested_at.is_not(None)
        )
    )
    return list(rows)


def _copy_job_fields(row: Job, job: SlurmJob) -> None:
    row.name = job.name
    row.partition = job.partition
    row.state = job.state
    row.reason = job.reason
    row.nodes = job.nodes
    row.gpus = job.gpus
    row.node_list = job.node_list
    row.submit_time = job.submit_time
    row.start_time = job.start_time
    row.end_time = job.end_time
    row.time_limit_s = job.time_limit_s
    row.elapsed_s = job.elapsed_s
    row.exit_code = job.exit_code
    row.array_id = job.array_id
    row.expected_start = job.expected_start
    if job.state.is_terminal:
        row.cancel_requested_at = None


def _record_telemetry(row: Job, t: JobTelemetry) -> list[Point]:
    """Update the job's live fields and return its new metric points."""
    log_advanced = t.log_updated_at is not None and t.log_updated_at != row.log_updated_at
    points: list[Point] = []
    # Only read the log when it moved, so a hung job doesn't draw a flat line.
    if log_advanced:
        points = parse_log_metrics(t.log_tail)
        if not points and t.loss is not None:
            points = [Point("loss", t.loss)]  # loss without a step number
    points.extend(
        Point(name, value)
        for name, value in (("gpu_util", t.gpu_util), ("gpu_mem", t.gpu_mem))
        if value is not None
    )
    if t.nodes:
        row.node_stats = dict(t.nodes)
        points.extend(_node_points(t.nodes))
    points.extend(ingest_files(row, t.files))

    row.epoch = t.epoch or row.epoch
    if row.primary_metric is None and t.loss is not None:
        row.last_loss = t.loss
    # GPU usage is sampled less often than jobs are polled; keep the last reading.
    row.gpu_util = t.gpu_util if t.gpu_util is not None else row.gpu_util
    row.gpu_mem = t.gpu_mem if t.gpu_mem is not None else row.gpu_mem
    if t.log_tail:
        row.log_tail = t.log_tail
    if t.err_tail:
        row.err_tail = t.err_tail
    if t.error:
        row.error = t.error
    row.log_updated_at = t.log_updated_at
    return points


def _node_points(nodes: dict[str, NodeStats]) -> list[Point]:
    """Per-node time series: sys/<node>/cpu, mem, gpu (mean util) and gpu_mem."""
    points: list[Point] = []
    for node, stats in nodes.items():
        gpu_util, gpu_mem = mean_gpu_usage({node: stats})
        values = {"cpu": stats["cpu"], "mem": stats["mem"], "gpu": gpu_util, "gpu_mem": gpu_mem}
        points.extend(
            Point(f"{SYSTEM_PREFIX}{node}/{key}", value)
            for key, value in values.items()
            if value is not None
        )
    return points


def _visible(result: PollResult, user_id: int) -> list[dict[str, Any]]:
    """The result's events this viewer may see."""
    jobs = result.partial.get(user_id)
    if jobs is None:
        return result.events
    return [e for e in result.events if e.get("job_id") in jobs]
