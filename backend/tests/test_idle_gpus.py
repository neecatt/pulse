"""Idle-GPU alerts end to end on the simulated cluster."""

from httpx import AsyncClient

from pulse.services.container import Services
from tests.conftest import FakeClock


async def test_unused_gpus_are_reported_once(
    client: AsyncClient, services: Services, clock: FakeClock
) -> None:
    account = await client.post("/api/accounts", json={"username": "a", "host": "h.example"})
    account_id = account.json()["id"]
    await services.poller.poll_account(account_id)
    for _ in range(6):  # an hour: past the 20-minute window for both jobs
        clock.advance(600)
        await services.poller.poll_account(account_id)

    events = (await client.get("/api/events")).json()
    idle = sorted(e["message"] for e in events if e["kind"] == "job_idle_gpu")
    assert idle == [
        # Asks for 4 GPUs per node on 2 nodes, and its code uses one per node.
        "diffusion-ft: 6 of 8 GPUs unused for 20+ minutes",
        # Hung: its training loop stopped, so every GPU sits unused.
        "rl-ppo: 4 of 4 GPUs unused for 20+ minutes",
    ]

    jobs = {j["name"]: j for j in (await client.get("/api/jobs")).json()}
    assert jobs["diffusion-ft"]["idle_gpus"] == 6
    assert jobs["llama-7b-sft"]["idle_gpus"] == 0
