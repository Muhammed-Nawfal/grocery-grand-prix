"""Tests for voice input (voice.py). ElevenLabs is faked, so no key and no network are needed."""

import asyncio
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

import main
import voice


REAL_CLIENT = httpx.AsyncClient  # the fixture below swaps httpx.AsyncClient, so keep the real one for the test itself


def app_client():
    return REAL_CLIENT(transport=httpx.ASGITransport(app=main.app), base_url="http://test")


def post(audio=b"RIFFfake", content_type="audio/webm;codecs=opus"):
    async def go():
        async with app_client() as client:
            return await client.post("/api/transcribe", content=audio, headers={"content-type": content_type})

    return asyncio.run(go())


@pytest.fixture
def elevenlabs(monkeypatch):
    """A fake ElevenLabs. Set .reply to the response it should give. .seen collects what we sent."""
    monkeypatch.setenv("ELEVENLABS_API_KEY", "eleven-secret")
    state = type("S", (), {"seen": [], "reply": httpx.Response(200, json={"text": "milk, eggs, pasta"})})()

    def handler(request):
        state.seen.append(request)
        if isinstance(state.reply, Exception):
            raise state.reply
        return state.reply

    monkeypatch.setattr(voice.httpx, "AsyncClient", lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler), **kw))
    return state


def test_audio_is_sent_to_elevenlabs_and_the_text_comes_back(elevenlabs):
    response = post()
    assert response.status_code == 200 and response.json() == {"text": "milk, eggs, pasta"}
    request = elevenlabs.seen[0]
    assert str(request.url) == "https://api.elevenlabs.io/v1/speech-to-text"
    assert request.headers["xi-api-key"] == "eleven-secret"
    assert b"scribe_v1" in request.content and b"RIFFfake" in request.content


def test_the_key_never_appears_in_any_response(elevenlabs):
    elevenlabs.reply = httpx.Response(401, text="bad key eleven-secret")
    response = post()
    assert response.status_code == 502 and "eleven-secret" not in response.text


def test_without_a_key_it_says_so_plainly():
    response = post()
    assert response.status_code == 503 and "ELEVENLABS_API_KEY" in response.json()["detail"]


def test_bad_requests_are_rejected_before_anything_is_sent(elevenlabs):
    assert post(audio=b"").status_code == 400
    assert post(content_type="text/plain").status_code == 415
    assert post(audio=b"x" * (voice.MAX_BYTES + 1)).status_code == 413
    assert elevenlabs.seen == []


def test_silence_gives_a_friendly_error(elevenlabs):
    elevenlabs.reply = httpx.Response(200, json={"text": "  "})
    response = post()
    assert response.status_code == 422 and "hear" in response.json()["detail"]


def test_a_dead_network_or_server_error_is_a_short_message_not_a_crash(elevenlabs):
    elevenlabs.reply = httpx.ConnectError("down")
    assert post().status_code == 502
    elevenlabs.reply = httpx.Response(500, text="boom")
    assert post().status_code == 502
