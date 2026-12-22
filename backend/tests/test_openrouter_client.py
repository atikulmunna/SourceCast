import json
import logging

import httpx
import pytest

from app.core.exceptions import UpstreamServiceException
from app.services import openrouter_client, spend_tracker
from app.services.openrouter_client import OpenRouterClient, get_openrouter_client

CHAT_OK = {
    "id": "gen-1",
    "model": "openai/gpt-5-mini",
    "choices": [{"message": {"role": "assistant", "content": "Answer [E1]"}}],
    "usage": {"prompt_tokens": 120, "completion_tokens": 8, "cost": 0.00042},
}


class Recorder:
    """A MockTransport handler that replays queued responses and records requests."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def make_client(handler, *, max_retries=3):
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    client = OpenRouterClient(
        api_key="sk-or-test",
        base_url="https://openrouter.test/api/v1",
        timeout_seconds=5,
        max_retries=max_retries,
        transport=httpx.MockTransport(handler),
        sleep=fake_sleep,
    )
    return client, sleeps


def error(status: int, message: str = "nope", **metadata) -> httpx.Response:
    body = {"error": {"code": status, "message": message}}
    if metadata:
        body["error"]["metadata"] = metadata
    return httpx.Response(status, json=body)


async def test_chat_returns_body_model_and_cost_and_sends_the_key(caplog) -> None:
    handler = Recorder(httpx.Response(200, json=CHAT_OK))
    client, sleeps = make_client(handler)
    caplog.set_level(logging.INFO, logger="app.services.openrouter_client")

    result = await client.chat_completion({"model": "openrouter/auto", "messages": []})

    assert result.body == CHAT_OK
    assert result.model == "openai/gpt-5-mini"
    assert result.cost == pytest.approx(0.00042)
    request = handler.requests[0]
    assert request.url == "https://openrouter.test/api/v1/chat/completions"
    assert request.headers["Authorization"] == "Bearer sk-or-test"
    assert json.loads(request.content) == {"model": "openrouter/auto", "messages": []}
    assert sleeps == []
    assert "model=openai/gpt-5-mini cost=0.00042" in caplog.text


async def test_rate_limit_is_retried_after_the_retry_after_delay() -> None:
    limited = httpx.Response(
        429, headers={"Retry-After": "2"}, json={"error": {"code": 429, "message": "slow down"}}
    )
    handler = Recorder(limited, httpx.Response(200, json=CHAT_OK))
    client, sleeps = make_client(handler)

    result = await client.chat_completion({"model": "openrouter/auto"})

    assert result.model == "openai/gpt-5-mini"
    assert len(handler.requests) == 2
    assert sleeps == [2.0]


async def test_server_errors_back_off_exponentially_then_give_up() -> None:
    handler = Recorder(*(error(503, "no provider") for _ in range(4)))
    client, sleeps = make_client(handler, max_retries=3)

    with pytest.raises(UpstreamServiceException, match="unavailable; try again shortly"):
        await client.chat_completion({"model": "openrouter/auto"})

    assert len(handler.requests) == 4
    assert len(sleeps) == 3
    assert 1.0 <= sleeps[0] <= 1.25
    assert 2.0 <= sleeps[1] <= 2.5
    assert 4.0 <= sleeps[2] <= 5.0


async def test_error_inside_a_200_response_is_retried_when_transient() -> None:
    mid_answer_failure = httpx.Response(
        200, json={"error": {"code": 502, "message": "provider died"}, "choices": []}
    )
    handler = Recorder(mid_answer_failure, httpx.Response(200, json=CHAT_OK))
    client, sleeps = make_client(handler)

    result = await client.chat_completion({"model": "openrouter/auto"})

    assert result.body == CHAT_OK
    assert len(sleeps) == 1


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (error(401), "API key was rejected"),
        (error(402), "out of credits"),
        (error(403, limit_source="openrouter_key_limit"), "spend limit is reached"),
        (error(403, reasons=["flagged"]), "moderation or a guardrail"),
        (error(404), "no allowed model is available"),
        (error(400), "rejected as invalid"),
        (httpx.Response(200, json={"error": {"message": "model crashed"}}), "failed while answering"),
    ],
)
async def test_permanent_errors_fail_fast_with_a_clear_message(response, message) -> None:
    handler = Recorder(response)
    client, sleeps = make_client(handler)

    with pytest.raises(UpstreamServiceException, match=message) as exc_info:
        await client.chat_completion({"model": "openrouter/auto"})

    assert exc_info.value.detail.startswith("OpenRouter chat failed:")
    assert len(handler.requests) == 1
    assert sleeps == []


async def test_connection_errors_are_retried() -> None:
    handler = Recorder(httpx.ConnectError("refused"), httpx.Response(200, json=CHAT_OK))
    client, sleeps = make_client(handler)

    result = await client.chat_completion({"model": "openrouter/auto"})

    assert result.model == "openai/gpt-5-mini"
    assert len(sleeps) == 1


async def test_read_timeouts_are_not_retried_to_avoid_paying_twice() -> None:
    handler = Recorder(httpx.ReadTimeout("slow"))
    client, sleeps = make_client(handler)

    with pytest.raises(UpstreamServiceException, match="timed out"):
        await client.chat_completion({"model": "openrouter/auto"})

    assert len(handler.requests) == 1
    assert sleeps == []


async def test_unreadable_success_body_is_an_error() -> None:
    handler = Recorder(httpx.Response(200, text="<html>gateway</html>"))
    client, _ = make_client(handler)

    with pytest.raises(UpstreamServiceException, match="unreadable response"):
        await client.chat_completion({"model": "openrouter/auto"})


async def test_embeddings_send_model_and_inputs() -> None:
    body = {
        "model": "openai/text-embedding-3-small",
        "data": [{"index": 0, "embedding": [0.1, 0.2]}],
        "usage": {"prompt_tokens": 4, "cost": 0.0000001},
    }
    handler = Recorder(httpx.Response(200, json=body))
    client, _ = make_client(handler)

    result = await client.embeddings(model="openai/text-embedding-3-small", inputs=["a", "b"])

    request = handler.requests[0]
    assert request.url.path == "/api/v1/embeddings"
    assert json.loads(request.content) == {
        "model": "openai/text-embedding-3-small",
        "input": ["a", "b"],
    }
    assert result.body["data"][0]["embedding"] == [0.1, 0.2]


async def test_transcription_uploads_multipart_with_segment_timestamps() -> None:
    body = {"text": "hello", "segments": [], "usage": {"cost": 0.0005, "seconds": 9.2}}
    handler = Recorder(httpx.Response(200, json=body))
    client, _ = make_client(handler)

    result = await client.transcription(
        model="openai/whisper-large-v3", audio=b"ID3audio", filename="chunk-000.mp3", language="en"
    )

    request = handler.requests[0]
    assert request.url.path == "/api/v1/audio/transcriptions"
    assert request.headers["Content-Type"].startswith("multipart/form-data")
    content = request.content.decode("latin-1")
    for field, value in (
        ("model", "openai/whisper-large-v3"),
        ("response_format", "verbose_json"),
        ("timestamp_granularities[]", "segment"),
        ("language", "en"),
    ):
        assert f'name="{field}"\r\n\r\n{value}\r\n' in content
    assert 'name="file"; filename="chunk-000.mp3"' in content
    assert "ID3audio" in content
    assert result.cost == pytest.approx(0.0005)


def test_shared_client_requires_a_key() -> None:
    with pytest.raises(UpstreamServiceException, match="OPENROUTER_API_KEY is not configured"):
        get_openrouter_client()


async def test_shared_client_is_reused_and_closed(monkeypatch) -> None:
    monkeypatch.setattr(openrouter_client.settings, "OPENROUTER_API_KEY", "sk-or-test")

    first = get_openrouter_client()
    assert get_openrouter_client() is first

    await openrouter_client.close_openrouter_client()
    assert openrouter_client._client is None


async def test_check_key_asks_about_the_key_without_spending() -> None:
    handler = Recorder(httpx.Response(200, json={"data": {"limit": None, "limit_remaining": None}}))
    client, _ = make_client(handler)

    await client.check_key()

    [request] = handler.requests
    assert (request.method, request.url.path) == ("GET", "/api/v1/key")
    assert request.headers["Authorization"] == "Bearer sk-or-test"


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(401, json={"error": {"code": 401, "message": "API key expired."}}), "rejected"),
        (httpx.Response(200, json={"data": {"limit": 5, "limit_remaining": 0}}), "credit limit"),
        (httpx.Response(200, json={"data": {"limit": 5, "limit_remaining": -0.01}}), "credit limit"),
    ],
)
async def test_check_key_fails_for_a_key_that_cannot_be_used(response, message) -> None:
    client, sleeps = make_client(Recorder(response))

    with pytest.raises(UpstreamServiceException, match=message):
        await client.check_key()
    assert sleeps == []


async def test_check_key_reports_an_unreachable_openrouter() -> None:
    client, sleeps = make_client(Recorder(httpx.ConnectError("no route")))

    with pytest.raises(UpstreamServiceException, match="unreachable"):
        await client.check_key()
    assert sleeps == []


# ── Streaming ──────────────────────────────────────────────────────────────────


def sse(*events, done: bool = True) -> httpx.Response:
    lines = [": OPENROUTER PROCESSING", ""]
    for event in events:
        lines += [f"data: {json.dumps(event)}", ""]
    if done:
        lines += ["data: [DONE]", ""]
    return httpx.Response(200, text="\n".join(lines))


def delta(content: str, **extra) -> dict:
    return {"model": "openai/gpt-6-luna", "choices": [{"delta": {"content": content}}], **extra}


async def read(client) -> list[str]:
    return [text async for text in client.chat_completion_stream({"model": "m", "messages": []})]


async def test_stream_yields_text_and_records_the_cost_of_the_last_chunk() -> None:
    reasoning = {"choices": [{"delta": {"content": "", "reasoning": "thinking"}}]}
    handler = Recorder(sse(reasoning, delta("Hel"), delta("lo"), delta("", usage={"cost": 0.0003})))
    client, _ = make_client(handler)

    with spend_tracker.track("chat") as spend:
        assert await read(client) == ["Hel", "lo"]

    assert json.loads(handler.requests[0].content)["stream"] is True
    assert (spend.calls, spend.unpriced, spend.cost) == (1, 0, 0.0003)


@pytest.mark.parametrize(
    "first",
    [
        error(429),
        httpx.ConnectError("refused"),
        sse({"error": {"code": 502, "message": "provider died"}}, done=False),
    ],
)
async def test_stream_failures_before_any_text_are_retried(first) -> None:
    client, sleeps = make_client(Recorder(first, sse(delta("Answer"))))

    assert await read(client) == ["Answer"]
    assert len(sleeps) == 1


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (sse(delta("Half"), {"error": {"code": 502, "message": "died"}}, done=False), "unavailable"),
        (sse(delta("Half"), done=False), "connection was lost"),
    ],
)
async def test_stream_failures_after_text_are_not_retried(response, message) -> None:
    client, sleeps = make_client(Recorder(response))
    seen = []

    with pytest.raises(UpstreamServiceException, match=message):
        async for text in client.chat_completion_stream({"messages": []}):
            seen.append(text)

    assert seen == ["Half"]
    assert sleeps == []


async def test_stream_reports_a_rejected_key_without_retrying() -> None:
    client, sleeps = make_client(Recorder(error(401)))

    with pytest.raises(UpstreamServiceException, match="API key was rejected"):
        await read(client)
    assert sleeps == []


async def test_a_stream_the_reader_leaves_counts_as_an_unpriced_call() -> None:
    client, _ = make_client(Recorder(sse(delta("One"), delta("Two"))))

    with spend_tracker.track("chat") as spend:
        stream = client.chat_completion_stream({"messages": []})
        assert await anext(stream) == "One"
        await stream.aclose()

    assert (spend.calls, spend.unpriced) == (1, 1)


async def test_a_model_that_only_thinks_is_given_up_on(monkeypatch) -> None:
    clock = iter(range(0, 1000, 3))  # every look at the clock is 3 seconds later
    monkeypatch.setattr(openrouter_client.time, "monotonic", lambda: next(clock))
    thinking = {"choices": [{"delta": {"content": "", "reasoning": "hmm"}}]}
    client, sleeps = make_client(Recorder(sse(*[thinking] * 20, delta("Too late"))))

    with pytest.raises(UpstreamServiceException, match="took too long to answer"):
        await read(client)
    assert sleeps == []
