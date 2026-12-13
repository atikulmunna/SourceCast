import asyncio
import logging

import httpx
import pytest

from app.services import spend_tracker
from app.services.openrouter_client import OpenRouterClient

CHAT_OK = {
    "id": "gen-1",
    "model": "openai/gpt-5-mini",
    "choices": [{"message": {"role": "assistant", "content": "Answer [E1]"}}],
    "usage": {"prompt_tokens": 120, "completion_tokens": 8, "cost": 0.00042},
}


def make_client(*responses: httpx.Response) -> OpenRouterClient:
    queue = list(responses)

    async def no_sleep(seconds: float) -> None:
        return None

    return OpenRouterClient(
        api_key="sk-or-test",
        base_url="https://openrouter.test/api/v1",
        timeout_seconds=5,
        max_retries=3,
        transport=httpx.MockTransport(lambda request: queue.pop(0)),
        sleep=no_sleep,
    )


def test_calls_outside_a_tracked_block_are_ignored() -> None:
    spend_tracker.record("chat", 0.5)  # no error, nothing to add to


def test_a_tracked_block_totals_its_calls_and_logs_once(caplog) -> None:
    caplog.set_level(logging.INFO, logger="app.services.spend_tracker")

    with spend_tracker.track("job=j1") as spend:
        spend_tracker.record("transcription", 0.0045)
        spend_tracker.record("transcription", 0.0040)
        spend_tracker.record("embeddings", 0.000002)
        spend_tracker.record("chat", None)

    assert (spend.calls, spend.unpriced) == (4, 1)
    assert spend.cost == pytest.approx(0.008502)
    [line] = [r.getMessage() for r in caplog.records if r.name == "app.services.spend_tracker"]
    assert line == (
        "spend job=j1 calls=4 cost=$0.008502 unpriced=1 "
        "by_operation={'embeddings': 2e-06, 'transcription': 0.0085}"
    )


def test_a_block_without_calls_logs_nothing(caplog) -> None:
    caplog.set_level(logging.INFO, logger="app.services.spend_tracker")

    with spend_tracker.track("ask user=u"):
        pass

    assert not [r for r in caplog.records if r.name == "app.services.spend_tracker"]


async def test_concurrent_requests_keep_separate_totals() -> None:
    async def request(label: str, costs: list[float]) -> float:
        with spend_tracker.track(label) as spend:
            for cost in costs:
                await asyncio.sleep(0)
                spend_tracker.record("chat", cost)
        return spend.cost

    first, second = await asyncio.gather(
        request("ask user=a", [0.1, 0.1]), request("ask user=b", [0.5])
    )

    assert (first, second) == (pytest.approx(0.2), pytest.approx(0.5))


async def test_tasks_started_inside_a_block_add_to_its_total() -> None:
    with spend_tracker.track("job=j2") as spend:
        await asyncio.create_task(asyncio.to_thread(spend_tracker.record, "embeddings", 0.25))

    assert spend.cost == pytest.approx(0.25)


async def test_the_client_records_each_priced_call() -> None:
    client = make_client(httpx.Response(200, json=CHAT_OK))

    with spend_tracker.track("ask user=u") as spend:
        await client.chat_completion({"model": "openrouter/auto", "messages": []})

    assert (spend.calls, spend.unpriced) == (1, 0)
    assert spend.cost == pytest.approx(0.00042)


async def test_the_client_counts_errors_inside_a_200_as_unpriced_calls() -> None:
    failed_mid_answer = httpx.Response(200, json={"error": {"code": 502, "message": "provider died"}})
    client = make_client(failed_mid_answer, httpx.Response(200, json=CHAT_OK))

    with spend_tracker.track("ask user=u") as spend:
        await client.chat_completion({"model": "openrouter/auto", "messages": []})

    # The retried attempt may be billed too, so it is counted, without a price.
    assert (spend.calls, spend.unpriced) == (2, 1)
    assert spend.cost == pytest.approx(0.00042)
