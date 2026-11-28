"""Voice input: the browser records the shopper speaking, we turn it into text with ElevenLabs speech-to-text.

POST /api/transcribe takes the raw audio as the request body (Content-Type: audio/webm or similar) and returns
{"text": "..."}. The key stays on the server (ELEVENLABS_API_KEY in backend/.env) and is never sent to the browser.
Audio is passed straight to ElevenLabs and is neither stored nor logged.

Every failure is reported as a short, human message the UI can show, so the shopper can just keep typing.
"""

import os

import httpx
from fastapi import APIRouter, HTTPException, Request

ENDPOINT = "https://api.elevenlabs.io/v1/speech-to-text"
MODEL = "scribe_v1"
MAX_BYTES = 10_000_000  # about a few minutes of speech: far more than a shopping list needs
TIMEOUT_S = 30.0

router = APIRouter()


@router.post("/api/transcribe")
async def transcribe(request: Request) -> dict:
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not key:
        raise HTTPException(503, "Voice input is not set up on the server (ELEVENLABS_API_KEY is missing).")

    audio = await request.body()
    if not audio:
        raise HTTPException(400, "No audio was received.")
    if len(audio) > MAX_BYTES:
        raise HTTPException(413, "That recording is too long. Try a shorter one.")
    content_type = request.headers.get("content-type", "audio/webm").split(";")[0].strip() or "audio/webm"
    if not content_type.startswith(("audio/", "video/webm")):
        raise HTTPException(415, "That is not an audio recording.")

    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
            response = await client.post(
                ENDPOINT,
                headers={"xi-api-key": key},
                files={"file": ("speech", audio, content_type)},
                data={"model_id": MODEL},
            )
    except httpx.HTTPError:
        raise HTTPException(502, "Could not reach the speech service. Please type your list instead.")

    if response.status_code in (401, 403):
        raise HTTPException(502, "The speech service rejected the server's key.")
    if not response.is_success:
        raise HTTPException(502, f"The speech service had a problem (HTTP {response.status_code}).")
    try:
        text = str(response.json().get("text", "")).strip()
    except ValueError:
        text = ""
    if not text:
        raise HTTPException(422, "Could not hear anything. Try again, a bit closer to the microphone.")
    return {"text": text}
