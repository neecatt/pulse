from datetime import UTC, datetime, timedelta

from httpx import AsyncClient

from pulse.domain import JobState
from pulse.services.container import Services
from pulse.services.forecast import (
    epoch_done,
    forecast_finish,
    is_confident,
    needs_more_time,
    record_progress,
)
from pulse.slurm.base import SlurmJob
from tests.conftest import FakeClock

START = datetime(2026, 1, 1, 12, tzinfo=UTC)
HOUR = timedelta(hours=1)


def running(**kwargs: object) -> SlurmJob:
    return SlurmJob(
        slurm_id="1",
        name="train",
        partition="gpu",
        state=JobState.RUNNING,
        start_time=START,
        **kwargs,  # type: ignore[arg-type]
    )


def test_epoch_done_counts_finished_epochs() -> None:
    assert epoch_done("1/10") == 0
    assert epoch_done("4/10") == 0.3
    assert epoch_done("0/10") is None
    assert epoch_done("11/10") is None
    assert epoch_done("3") is None


def test_marks_follow_the_epochs() -> None:
    marks = record_progress({}, None, "1/10", START)
    marks = record_progress(marks, "1/10", "1/10", START + HOUR / 2)  # no change
    marks = record_progress(marks, "1/10", "2/10", START + HOUR)
    marks = record_progress(marks, "2/10", "3/10", START + 2 * HOUR)
    assert marks == {
        "first": [START.isoformat(), 0],
        "last": [(START + 2 * HOUR).isoformat(), 0.2],
    }
    # Back to the first epoch: a restart, so the old pace no longer applies.
    assert record_progress(marks, "3/10", "1/10", START + 3 * HOUR) == {}


def test_job_first_seen_midway_waits_for_the_next_epoch() -> None:
    assert record_progress({}, None, "4/10", START) == {}
    marks = record_progress({}, "4/10", "5/10", START + HOUR)
    assert marks["first"] == marks["last"] == [(START + HOUR).isoformat(), 0.4]
    assert not is_confident(marks)


def test_forecast_uses_the_pace_between_marks() -> None:
    # Start-up took an hour, then each epoch took an hour.
    marks = {
        "first": [(START + HOUR).isoformat(), 0.0],
        "last": [(START + 3 * HOUR).isoformat(), 0.2],
    }
    assert forecast_finish(marks, START) == START + 11 * HOUR
    assert is_confident(marks)


def test_forecast_from_one_mark_falls_back_to_the_start() -> None:
    marks = {"first": [(START + HOUR).isoformat(), 0.1], "last": [(START + HOUR).isoformat(), 0.1]}
    assert forecast_finish(marks, START) == START + 10 * HOUR
    assert forecast_finish(marks, None) is None
    assert forecast_finish({}, START) is None


def test_needs_more_time_only_well_past_the_limit() -> None:
    limit = int(8 * HOUR.total_seconds())
    assert needs_more_time(running(time_limit_s=limit), START + 10 * HOUR) == 10 * 3600
    assert needs_more_time(running(time_limit_s=limit), START + 8.2 * HOUR) is None  # margin
    assert needs_more_time(running(), START + 10 * HOUR) is None  # no limit
    assert needs_more_time(running(time_limit_s=limit), None) is None


async def test_slow_job_is_forecast_and_warned_once(
    client: AsyncClient, services: Services, clock: FakeClock
) -> None:
    account = await client.post("/api/accounts", json={"username": "a", "host": "h.example"})
    account_id = account.json()["id"]
    await services.poller.poll_account(account_id)
    for _ in range(9):  # three hours: bert-pretrain finishes two epochs, at 75% of the pace
        clock.advance(1200)
        await services.poller.poll_account(account_id)

    jobs = {j["name"]: j for j in (await client.get("/api/jobs")).json()}
    bert = jobs["bert-pretrain"]
    finish = datetime.fromisoformat(bert["finish_at"])
    needed = finish - datetime.fromisoformat(bert["start_time"])
    # 8 h of training at 75% speed is ~10.7 h; 20-minute polls see each epoch late.
    assert 9.5 * HOUR < needed < 12.5 * HOUR
    # The hung job never gets past its first epoch, so it has no forecast.
    assert jobs["rl-ppo"]["finish_at"] is None

    overruns = [e for e in (await client.get("/api/events")).json() if e["kind"] == "job_overrun"]
    assert [e["message"].split(" won't")[0] for e in overruns] == ["bert-pretrain"]
    assert "of its 8h 00m limit" in overruns[0]["message"]
