"""Opt-in speech-only fallbacks. No desktop tools, screenshot uploads or transcript logs."""

from __future__ import annotations

import array
import asyncio
import base64
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import wave
from pathlib import Path
from urllib.request import Request

from mccarthy_cathy_ranker import CATHY
from mccarthy_provider_bridge import ProviderBridge

# These exact origins are used only for native speech transports.
ORIGINS = {"openai": "https://api.openai.com/v1", "groq": "https://api.groq.com/openai/v1"}
OPTIONS = {
    "openai": ("HYPERDIVE_OPENAI_LIVE_MODEL", r"gpt-(?:live|realtime)[A-Za-z0-9_.-]*"),
    "groq": ("HYPERDIVE_GROQ_STT_MODEL", r"whisper[A-Za-z0-9_.-]*"),
}


def routes(store, env):
    for pid, (name, pattern) in OPTIONS.items():
        model = env.get(name, "").strip()
        entry = store.get(pid) or {}
        if not re.fullmatch(pattern, model) or len(model) > 100:
            continue
        if not entry.get("enabled", True) or not entry.get("verified") or not entry.get("api_key"):
            continue
        if (entry.get("base_url") or ORIGINS[pid]).rstrip("/") != ORIGINS[pid]:
            continue
        yield pid, model


def session_start(model):
    instructions = (
        "Speak briefly in the user's language (English, Hindi or Hinglish). You are a voice-only fallback. "
        "You have no screen access and cannot execute any actions."
    )
    if model.startswith("gpt-live"):
        return (
            "wss://api.openai.com/v1/live/sessions",
            {
                "type": "session.start",
                "session": {
                    "model": model,
                    "instructions": instructions,
                    "audio": {"format": {"type": "audio/pcm", "rate": 24000}, "output": {"voice": "marin"}},
                },
            },
            "session.started",
            "session.input_audio.append",
        )
    return (
        "wss://api.openai.com/v1/realtime?model=" + model,
        {"type": "session.update", "session": {"type": "realtime", "instructions": instructions}},
        "session.updated",
        "input_audio_buffer.append",
    )


def transcribe(model, key, pcm, transport):
    if not pcm or len(pcm) > 16 * 32000 or len(pcm) % 2:
        raise ValueError("Bad audio length")
    wav = io.BytesIO()
    with wave.open(wav, "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        out.writeframes(pcm)
    boundary = "hd" + secrets.token_hex(16)
    body = (
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="model"\r\n\r\n{model}\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="clip.wav"\r\n'
            "Content-Type: audio/wav\r\n\r\n"
        ).encode()
        + wav.getvalue()
        + f"\r\n--{boundary}--\r\n".encode()
    )
    req = Request(
        ORIGINS["groq"] + "/audio/transcriptions",
        data=body,
        headers={"Authorization": "Bearer " + key, "Content-Type": "multipart/form-data; boundary=" + boundary},
    )
    with transport(req, timeout=8) as res:
        return str(json.loads(res.read(65536))["text"]).strip()[:4096]


def speak(text):
    # Text travels on stdin. Keep it separate from the fixed command line.
    if os.name == "nt":
        exe = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        command = [
            str(exe),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            "[Console]::InputEncoding=[Text.Encoding]::UTF8; Add-Type -AssemblyName System.Speech; "
            "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.Speak([Console]::In.ReadToEnd())",
        ]
    elif shutil.which("espeak-ng"):
        command = ["espeak-ng", "--stdin", "-v", "hi" if re.search("[\u0900-\u097f]", text) else "en"]
    else:
        return
    try:
        subprocess.run(
            command, input=text.encode(), timeout=22, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
    except (OSError, subprocess.SubprocessError):
        return


async def frames(owner, mic, monitor, player):
    from hyperdive_cortex import AdaptiveAudioGate
    from hyperdive_voice import _pcm16_rms

    gate = AdaptiveAudioGate()
    while not owner._stop_flag.is_set():
        if owner._cmd_queue is not None and not owner._cmd_queue.empty():
            command = owner._cmd_queue.get_nowait()
            if command["type"] in ("cancel", "stop"):
                return
            owner.emit("action", text="Stop backup voice to use typed desktop commands.")
        pcm = await asyncio.to_thread(mic.pop_chunk, 0.08)
        if owner._stop_flag.is_set():
            return
        if not pcm:
            continue
        now = time.perf_counter()
        flags = gate.evaluate(
            _pcm16_rms(pcm),
            now,
            muted=owner.muted,
            audio_mode=owner.audio_mode,
            ptt_pressed=owner.ptt_pressed,
            ai_speaking=player.is_speaking,
            spk_rms=monitor.peak_recent if now - monitor._peak_ts < 0.65 else 0.0,
        )
        if flags["barge_in"]:
            player.flush_barge_in()
        yield (pcm if flags["allow_audio"] and not owner.muted else b"", flags["speaking"])


def to_24khz(pcm):
    """Resample a 16 kHz mono PCM16 microphone block using linear interpolation."""
    samples = array.array("h", pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    out = array.array("h")
    for j in range(len(samples) * 3 // 2):
        i, weight = divmod(2 * j, 3)
        other = samples[i + 1] if i + 1 < len(samples) else samples[i]
        out.append(((3 - weight) * samples[i] + weight * other) // 3)
    if sys.byteorder != "little":
        out.byteswap()
    return out.tobytes()


async def realtime(owner, model, key, stream, player, connect):

    url, start, ready, append = session_start(model)
    async with connect(
        url, additional_headers={"Authorization": "Bearer " + key}, open_timeout=6, close_timeout=1, max_size=2**20
    ) as ws:
        await ws.send(json.dumps(start))
        for _ in range(4):
            msg = json.loads(await asyncio.wait_for(ws.recv(), 5))
            if msg["type"] == "error":
                raise RuntimeError("Live configuration rejected")
            if msg["type"] == ready:
                break
        else:
            raise RuntimeError("No live acknowledgement")
        CATHY.observe("openai", model)
        owner.emit("state", state="listening", detail="OpenAI backup · voice only")

        async def receive():
            async for raw in ws:
                event = json.loads(raw)
                if event["type"] in ("response.output_audio.delta", "session.output_audio.delta"):
                    player.write(base64.b64decode(event["delta"], validate=True))
                if event["type"] == "error":
                    raise RuntimeError("Live stream failed")
            raise RuntimeError("Voice session closed")

        task = asyncio.create_task(receive())
        try:
            async for pcm, _ in stream:
                if task.done():
                    task.result()
                if not pcm:
                    # Silence closes the remote utterance without transmitting muted samples.
                    pcm = bytes(1920)
                await ws.send(json.dumps({"type": append, "audio": base64.b64encode(to_24khz(pcm)).decode()}))
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def turn_voice(owner, model, key, stream, mic, bridge, transport, tts):
    rows = await asyncio.to_thread(bridge.inventory)
    text_routes = CATHY.rank("brain_fast", [e for e in rows if e["provider"] == "cerebras"], capabilities=["chat"])
    if not text_routes:
        raise RuntimeError("No enabled text fallback")
    pid, mid = text_routes[0]
    CATHY.rank("voice", [dict(provider="groq", model=model, capabilities=["voice"])])
    owner.emit("state", state="listening", detail="Groq speech + Cerebras text · voice only")
    buf = bytearray()
    quiet = 0
    async for pcm, talking in stream:
        if owner.muted:
            buf.clear()
            continue
        if talking and pcm:
            buf.extend(pcm)
            quiet = 0
        elif buf:
            quiet += 1
            buf.extend(pcm or bytes(1920))
        if not buf or (quiet < 7 and len(buf) < 15 * 32000):
            continue
        audio = bytes(buf)
        buf.clear()
        if len(audio) < 16000 or owner._stop_flag.is_set():
            continue
        t = time.perf_counter()
        txt = await asyncio.to_thread(transcribe, model, key, audio, transport)
        if not txt or owner._stop_flag.is_set() or owner.muted:
            continue
        owner.emit("user_text", text=txt)
        reply = await asyncio.to_thread(
            bridge.complete,
            pid,
            mid,
            [
                {
                    "role": "system",
                    "content": "Briefly answer in the user's language. Voice only. No tools or desktop access.",
                },
                {"role": "user", "content": txt},
            ],
            thinking="MINIMAL",
            max_tokens=140,
            timeout_s=7,
        )
        answer = reply["choices"][0]["message"]["content"].strip()[:700]
        if owner._stop_flag.is_set() or owner.muted:
            return
        CATHY.observe("groq", model, ms=(time.perf_counter() - t) * 1000)
        owner.emit("ai_text", text=answer)
        await asyncio.to_thread(tts, answer)
        mic.flush()


async def fallback(owner, audio):
    if not any(os.getenv(name) for name, _ in OPTIONS.values()) or owner._stop_flag.is_set():
        return False
    from hyperdive_voice import LinuxAudioPlayer, MicRingReader, SpeakerLoopbackTracker
    from websockets.asyncio.client import connect

    studio = Path(__file__).resolve().parents[1] / "antigravity_ui"
    if str(studio) not in sys.path:
        sys.path.insert(0, str(studio))
    from orion_http import open_http
    from orion_web_gui import read_providers_store

    store = read_providers_store()
    for pid, model in routes(store, os.environ):
        if owner._stop_flag.is_set():
            return True
        mic = MicRingReader(audio["rec_cmd"], chunk_bytes=1920, max_chunks=3)
        monitor = SpeakerLoopbackTracker(audio.get("mon_cmd"))
        player = LinuxAudioPlayer(audio["play_cmd"])
        try:
            CATHY.rank("voice", [dict(provider=pid, model=model, capabilities=["voice"])])
            owner.emit("state", state="connecting", detail=f"Voice only · switching to {pid}")
            mic.start()
            monitor.start()
            player.start()
            stream = frames(owner, mic, monitor, player)
            key = store[pid]["api_key"]
            if pid == "openai":
                await realtime(owner, model, key, stream, player, connect)
            else:
                await turn_voice(owner, model, key, stream, mic, ProviderBridge(), open_http, speak)
            return True
        except Exception:
            CATHY.observe(pid, model, ok=False, cooldown=6)
        finally:
            mic.stop()
            monitor.stop()
            player.stop()
    return False
