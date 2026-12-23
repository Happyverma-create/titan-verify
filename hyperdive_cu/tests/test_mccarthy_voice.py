"""No provider, mic, speakers or desktop needed."""

import asyncio
import base64
import io
import json
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mccarthy_voice as speech  # noqa: E402


def owner():
    return SimpleNamespace(emit=Mock(), _stop_flag=threading.Event(), muted=False)


def test_routes_explicit_consent_and_origin():
    row = dict(verified=True, api_key="fixture")
    assert not list(speech.routes({"openai": row}, {}))
    env = dict(HYPERDIVE_OPENAI_LIVE_MODEL="gpt-live-demo", HYPERDIVE_GROQ_STT_MODEL="whisper-demo")
    assert [pid for pid, _ in speech.routes({"openai": row, "groq": row}, env)] == ["openai", "groq"]
    for extra in [dict(enabled=False), dict(verified=False), dict(base_url="https://example.invalid")]:
        assert not list(speech.routes({"openai": dict(row, **extra)}, env))
    assert not list(speech.routes({"openai": row}, dict(HYPERDIVE_OPENAI_LIVE_MODEL="gpt-live-1?proxy=other")))


@pytest.mark.parametrize(
    ("model", "ready", "append"),
    [
        ("gpt-live-test", "session.started", "session.input_audio.append"),
        ("gpt-realtime-test", "session.updated", "input_audio_buffer.append"),
    ],
)
def test_realtime_waits_before_pcm(model, ready, append):
    sent = []
    player = Mock()

    class Connection:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def send(self, msg):
            sent.append(json.loads(msg))

        async def recv(self):
            assert len(sent) == 1 and "audio" not in sent[0]
            return json.dumps(dict(type=ready))

        async def __aiter__(self):
            yield json.dumps(dict(type="session.output_audio.delta", delta="AQI="))
            await asyncio.Event().wait()

    async def stream():
        yield bytes(1920), True
        await asyncio.sleep(0.01)

    asyncio.run(speech.realtime(owner(), model, "fixture", stream(), player, lambda *a, **kw: Connection()))
    assert sent[1]["type"] == append
    assert len(base64.b64decode(sent[1]["audio"])) == 2880
    assert "fixture" not in json.dumps(sent)
    player.write.assert_called_once_with(bytes([1, 2]))


def test_speech_to_text_local_tts(monkeypatch):
    mic, bridge = Mock(), Mock()
    bridge.inventory.return_value = [dict(provider="cerebras", model="text-mini", capabilities=["chat"])]
    bridge.complete.return_value = {"choices": [{"message": {"content": "नमस्ते"}}]}

    def transport(req, timeout):
        assert b"RIFF" in req.data and b"whisper-test" in req.data
        assert req.get_header("Authorization") == "Bearer fixture"
        return io.BytesIO(b'{"text":"hello"}')

    async def chunks():
        for _ in range(9):
            yield bytes(1920), True
        for _ in range(7):
            yield b"", False

    tts = Mock()
    asyncio.run(speech.turn_voice(owner(), "whisper-test", "fixture", chunks(), mic, bridge, transport, tts))
    assert bridge.complete.call_args.args[2][-1]["content"] == "hello"
    tts.assert_called_once_with("नमस्ते")
    mic.flush.assert_called_once()


def test_no_audio_on_failed_handshake():
    class Refused:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            pass

        async def send(self, msg):
            assert json.loads(msg)["type"] == "session.start"

        async def recv(self):
            return '{"type":"error"}'

    with pytest.raises(RuntimeError):
        asyncio.run(speech.realtime(owner(), "gpt-live-test", "fixture", None, Mock(), lambda *a, **kw: Refused()))
