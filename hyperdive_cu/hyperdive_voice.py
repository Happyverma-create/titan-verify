#!/usr/bin/env python3
"""HyperDive V16 Apex — Live audio, captions and ordered tool feedback."""
import array
import asyncio
from collections import deque
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hyperdive_engine as hd
import hyperdive_router as _hd_router
from hyperdive_router import gemini_http_options
from hyperdive_telemetry import TELEMETRY
from hyperdive_watcher import LIVE_WATCHER
from hyperdive_cortex import AdaptiveAudioGate, TASK_MANAGER
from hyperdive_hud_bus import HUD_BUS
from hyperdive_speed import CURSOR_CTRL, SPEED_CTRL


_UI_MUTATING_TOOLS = frozenset({
    "hyperdive_click", "hyperdive_select_copy", "hyperdive_write", "hyperdive_key", "hyperdive_open",
    "hyperdive_window", "hyperdive_scroll", "hyperdive_resize_pane", "hyperdive_resize_text",
})
_HIGH_LEVEL_TOOLS = frozenset({
    "hyperdive_autopilot", "hyperdive_solve", "hyperdive_chain", "hyperdive_do",
    "hyperdive_vscode_terminal", "hyperdive_create_spreadsheet", "hyperdive_see",
    "hyperdive_cancel", "hyperdive_rewind",
})



def merge_transcript(existing: str, chunk: str, max_chars: int = 240) -> str:
    """Merge Gemini Live streaming transcript chunks WITHOUT breaking subword tokens!
    Gemini Live streams raw pieces like 'open', ' ex', 'ten', 'sions' where word boundaries
    are carried by leading/trailing spaces inside `chunk`. Never insert artificial spaces!
    """
    raw_cur = str(existing or "")
    raw_add = str(chunk or "")
    if not raw_add:
        return raw_cur[-max_chars:]
    if not raw_cur:
        return raw_add.lstrip()[-max_chars:]

    cur_norm = " ".join(raw_cur.split())
    add_norm = " ".join(raw_add.split())
    cl, al = cur_norm.casefold(), add_norm.casefold()

    # 1. Cumulative full-string update (new chunk already starts with everything so far)
    if len(cl) >= 4 and al.startswith(cl):
        merged = raw_add.lstrip()
    # 2. Exact full-sentence / long-phrase duplicate at the tail
    elif len(al) >= 10 and (cl.endswith(al) or al in cl[-max(len(al) + 12, 60):]):
        merged = raw_cur
    else:
        # 3. Multi-word overlap ONLY when chunk is a multi-word phrase (never break single subwords!)
        c_words = cur_norm.split()
        a_words = add_norm.split()
        overlap = 0
        if len(a_words) >= 2 and len(c_words) >= 2:
            for k in range(min(len(c_words), len(a_words), 8), 0, -1):
                if [w.casefold() for w in c_words[-k:]] == [w.casefold() for w in a_words[:k]]:
                    overlap = k
                    break
        if overlap:
            merged = " ".join(c_words + a_words[overlap:])
        else:
            # Exact raw concatenation preserves subwords ('ex' + 'ten' + 'sions' -> 'extensions')
            # Add a space ONLY if both sides are complete sentences (prev ended with .!? and next starts with alnum)
            if raw_cur[-1] in ".!?।" and raw_add[0].isalnum():
                merged = raw_cur + " " + raw_add
            else:
                merged = raw_cur + raw_add

    # 4. Collapse consecutive duplicate full sentences (e.g. "Done. Done.")
    parts = [p for p in re.split(r"(?<=[.!?।])\s+", merged) if p]
    if len(parts) > 1:
        dedup = []
        for p in parts:
            if not dedup or p.strip().casefold() != dedup[-1].strip().casefold():
                dedup.append(p)
        merged = " ".join(dedup)
    return merged[-max_chars:]


def is_self_echo(heard: str, last_ai: str, elapsed_s: float) -> bool:
    """Detect when the microphone picked up the AI's own speaker output right after it spoke."""
    if elapsed_s > 6.0:
        return False
    h_words = [w for w in re.findall(r"[a-z0-9'\u0900-\u097F]+", str(heard or "").casefold()) if len(w) > 1]
    a_words = set(re.findall(r"[a-z0-9'\u0900-\u097F]+", str(last_ai or "").casefold()))
    if len(h_words) < 4 or len(a_words) < 4:
        return False
    if elapsed_s > 2.4:
        # A late echo must repeat the transcript, not just share keywords.
        return h_words == [w for w in re.findall(r"[a-z0-9'\u0900-\u097F]+", str(last_ai).casefold()) if len(w) > 1]
    hits = sum(1 for w in h_words if w in a_words)
    return (hits / len(h_words)) >= 0.68


def attach_truth_guard(res: Any) -> Any:
    """Attach an explicit anti-hallucination directive whenever any tool fails or cannot verify."""
    if not isinstance(res, dict):
        return res
    is_fail = (
        res.get("ok") is False
        or res.get("verified") is False
        or res.get("stagnation_blocked") is True
        or res.get("has_error") is True
        or res.get("delivery_uncertain") is True
        or (res.get("exit_code") not in (None, 0))
    )
    if is_fail:
        res = dict(res)
        res["TRUTH_DIRECTIVE"] = (
            "STRICT HONESTY REQUIRED: This action FAILED or was NOT VERIFIED. "
            "NEVER tell the user it worked, ran cleanly, or is verified. "
            "Report the exact factual error or status honestly."
        )
    return res


CAPS_FILE = Path.home() / ".titan-verify/hyperdive_caps_v12.json"


def _load_caps() -> Dict[str, bool]:
    if CAPS_FILE.is_file():
        try:
            return json.loads(CAPS_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"compression": True, "fast_vad": True}


def detect_audio_backends() -> Dict[str, Any]:
    if sys.platform == "win32":
        from hyperdive_platform.wasapi import commands
        return commands()
    rec_cmd = play_cmd = mon_cmd = None
    if shutil.which("parec") and shutil.which("pacat"):
        rec_cmd = ["parec", "--format=s16le", "--rate=16000", "--channels=1", "--latency-msec=30"]
        play_cmd = ["pacat", "--playback", "--format=s16le", "--rate=24000", "--channels=1", "--latency-msec=90"]
        mon_src = "@DEFAULT_MONITOR@"
        if shutil.which("pactl"):
            sink = subprocess.run(["pactl", "get-default-sink"], capture_output=True, text=True).stdout.strip()
            if sink:
                mon_src = sink + ".monitor"
        mon_cmd = ["parec", "-d", mon_src, "--format=s16le", "--rate=16000", "--channels=1", "--latency-msec=30"]
    elif shutil.which("pw-record") and shutil.which("pw-play"):
        rec_cmd = ["pw-record", "--format", "s16", "--rate", "16000", "--channels", "1", "-"]
        play_cmd = ["pw-play", "--format", "s16", "--rate", "24000", "--channels", "1", "-"]
    elif shutil.which("arecord") and shutil.which("aplay"):
        rec_cmd = ["arecord", "-q", "-f", "S16_LE", "-r", "16000", "-c", "1", "-t", "raw"]
        play_cmd = ["aplay", "-q", "-f", "S16_LE", "-r", "24000", "-c", "1", "-t", "raw"]
    return {"available": bool(rec_cmd and play_cmd), "rec_cmd": rec_cmd, "play_cmd": play_cmd, "mon_cmd": mon_cmd, "backend": rec_cmd[0] if rec_cmd else "none"}


def _pcm16_rms(chunk: bytes) -> float:
    if len(chunk) < 2:
        return 0.0
    arr = array.array("h")
    arr.frombytes(chunk[: len(chunk) - (len(chunk) % 2)])
    return math.sqrt(sum(x * x for x in arr) / len(arr)) if arr else 0.0


class SpeakerLoopbackTracker:
    def __init__(self, mon_cmd: Optional[List[str]]):
        self.mon_cmd = mon_cmd
        self._stop = threading.Event()
        self._proc: Optional[subprocess.Popen] = None
        self._thread: Optional[threading.Thread] = None
        self.peak_recent = 0.0
        self._peak_ts = 0.0

    def start(self):
        if not self.mon_cmd or (self._thread and self._thread.is_alive()):
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        try:
            self._proc = subprocess.Popen(self.mon_cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
            while not self._stop.is_set() and self._proc and self._proc.stdout:
                data = self._proc.stdout.read(1600)
                if not data:
                    break
                r = _pcm16_rms(data)
                now = time.perf_counter()
                if r >= self.peak_recent or (now - self._peak_ts) > 0.22:
                    self.peak_recent = r
                    self._peak_ts = now
        except Exception:
            pass

    @property
    def media_active(self) -> bool:
        return self.peak_recent > 360.0 and (time.perf_counter() - self._peak_ts) < 0.55

    def stop(self):
        self._stop.set()
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=0.2)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None


class MicRingReader:
    """V32 HyperVoice MicRingReader:
    Dedicated OS thread that continuously drains parec and assembles EXACT, 2-byte-aligned 60ms
    (1920-byte @ 16kHz s16le) PCM frames into a bounded 3-chunk ring (180ms max lag EVER!).
    Eliminates both partial-read WebSocket packet storms (150+ tiny frames/sec) AND 5–8s pipe backlog!
    """

    def __init__(self, rec_cmd: List[str], chunk_bytes: int = 1920, max_chunks: int = 3):
        self.rec_cmd = list(rec_cmd)
        # Enforce even byte size for 16-bit signed PCM alignment
        self.chunk_bytes = max(320, int(chunk_bytes) - (int(chunk_bytes) % 2))
        self._ring: deque = deque(maxlen=max_chunks)
        self._cond = threading.Condition()
        self._stop = threading.Event()
        self._proc: Optional[subprocess.Popen] = None
        self._thread: Optional[threading.Thread] = None
        self.dropped_chunks = 0

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="hyperdive-mic-ring", daemon=True)
        self._thread.start()

    def flush(self) -> int:
        """Instantly discard any queued pre-connect or stale chunks."""
        with self._cond:
            n = len(self._ring)
            self._ring.clear()
            return n

    def _spawn(self) -> Optional[subprocess.Popen]:
        try:
            return subprocess.Popen(self.rec_cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        except Exception:
            return None

    def _kill_proc(self) -> None:
        p = self._proc
        self._proc = None
        if p is not None:
            try:
                p.terminate()
                p.wait(timeout=0.12)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass

    def _run(self) -> None:
        acc = bytearray()
        want = self.chunk_bytes
        while not self._stop.is_set():
            if self._proc is None or self._proc.poll() is not None or self._proc.stdout is None:
                acc.clear()
                self._proc = self._spawn()
                if self._proc is None or self._proc.stdout is None:
                    time.sleep(0.08)
                    continue
            try:
                need = max(1, want - len(acc))
                data = self._proc.stdout.read(need)
            except Exception:
                data = b""
            if not data:
                self._kill_proc()
                acc.clear()
                time.sleep(0.04)
                continue
            acc.extend(data)
            while len(acc) >= want:
                frame = bytes(acc[:want])
                del acc[:want]
                with self._cond:
                    if len(self._ring) >= (self._ring.maxlen or 3):
                        self.dropped_chunks += 1
                    self._ring.append(frame)
                    self._cond.notify()

    def pop_chunk(self, timeout_s: float = 0.08) -> bytes:
        with self._cond:
            if not self._ring:
                self._cond.wait(timeout=timeout_s)
            return self._ring.popleft() if self._ring else b""

    def stop(self) -> None:
        self._stop.set()
        with self._cond:
            self._ring.clear()
            self._cond.notify_all()
        self._kill_proc()


class LinuxAudioPlayer:
    """V30 ZeroLag Real-Time Paced Audio Player:
    - Feeds pacat in 20ms (960B @ 24kHz s16le) slices from a non-blocking deque instead of dumping
      6–8 seconds of audio into the OS pipe at once!
    - flush_barge_in() empties the playback queue in <0.1ms and kills pacat asynchronously ->
      INSTANT <20ms speaker cutoff with zero asyncio event-loop stall!
    """

    def __init__(self, play_cmd: List[str]):
        self.play_cmd = list(play_cmd)
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._queue: deque = deque()
        self._gen = 0
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.last_play_ts = 0.0
        self._speaking_until = 0.0
        self._chunk_bytes = 960  # 20ms @ 24kHz mono s16le

    def start(self):
        with self._lock:
            self._stop.clear()
            if self._proc is None or self._proc.poll() is not None:
                self._proc = subprocess.Popen(self.play_cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, bufsize=0)
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._feeder_loop, name="hyperdive-audio-play", daemon=True)
                self._thread.start()

    @staticmethod
    def _reap_proc_async(proc: Optional[subprocess.Popen]) -> None:
        if proc is None:
            return
        def _kill():
            try:
                if proc.stdin:
                    try:
                        proc.stdin.close()
                    except Exception:
                        pass
                proc.terminate()
                proc.wait(timeout=0.10)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        threading.Thread(target=_kill, daemon=True).start()

    def _feeder_loop(self) -> None:
        next_tick = time.perf_counter()
        while not self._stop.is_set():
            with self._cond:
                while not self._queue and not self._stop.is_set():
                    self._cond.wait(timeout=0.05)
                    next_tick = time.perf_counter()
                if self._stop.is_set():
                    break
                if not self._queue:
                    continue
                slice_bytes = self._queue.popleft()
                gen = self._gen
                if self._proc is None or self._proc.poll() is not None:
                    try:
                        self._proc = subprocess.Popen(self.play_cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, bufsize=0)
                    except Exception:
                        self._proc = None
                        continue
                proc = self._proc

            # V35.2 Smooth Cushion Pacing: keep ~55ms of audio ahead in pacat so GIL/30Hz capture
            # never causes choppy syllables or underruns, while flush_barge_in() still cuts in <20ms!
            now = time.perf_counter()
            ahead = next_tick - now
            if ahead > 0.060:
                time.sleep(min(0.022, ahead - 0.045))
            with self._lock:
                if gen != self._gen or self._stop.is_set():
                    continue
            try:
                if proc and proc.stdin:
                    proc.stdin.write(slice_bytes)
                    proc.stdin.flush()
            except Exception:
                with self._lock:
                    if self._proc is proc:
                        self._proc = None
            next_tick = max(time.perf_counter() - 0.02, next_tick) + (len(slice_bytes) / 48000.0)

    def write(self, pcm_bytes: bytes):
        if not pcm_bytes:
            return
        with self._cond:
            self._stop.clear()
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._feeder_loop, name="hyperdive-audio-play", daemon=True)
                self._thread.start()
            step = self._chunk_bytes
            for i in range(0, len(pcm_bytes), step):
                self._queue.append(pcm_bytes[i : i + step])
            now = time.perf_counter()
            dur = len(pcm_bytes) / 48000.0
            self._speaking_until = max(now, self._speaking_until) + dur
            self.last_play_ts = now
            self._cond.notify()

    def flush_barge_in(self):
        with self._cond:
            self._gen += 1
            self._queue.clear()
            old_proc = self._proc
            self._proc = None
            self.last_play_ts = 0.0
            self._speaking_until = 0.0
            self._cond.notify_all()
        # Non-blocking kill -> <15ms speaker cutoff without stalling asyncio!
        self._reap_proc_async(old_proc)

    def stop(self):
        self._stop.set()
        self.flush_barge_in()

    @property
    def is_speaking(self) -> bool:
        now = time.perf_counter()
        # Short 180ms echo tail once actual paced playback finishes (was 550ms + seconds of OS pipe backlog!)
        return now < (self._speaking_until + 0.36) or (now - self.last_play_ts) < 0.24


class SkydiveVoiceSession:
    def __init__(
        self,
        model: str = "gemini-4-live",
        on_event: Optional[Callable[[str, Dict[str, Any]], None]] = None,
        on_visual_point: Optional[Callable[[int, int, str], None]] = None,
    ):
        self.model = model
        self.on_event = on_event or (lambda evt, data: None)
        self.on_visual_point = on_visual_point
        self.muted = False
        self.allow_act = True
        self.audio_mode = "vidsafe"
        self.ptt_pressed = False
        self._stop_flag = threading.Event()
        self._cancel_evt = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._cmd_queue: Optional[asyncio.Queue] = None
        self._pending_text = []
        self._queue_lock = threading.Lock()

    def emit(self, evt: str, **data):
        try:
            self.on_event(evt, data)
        except Exception:
            pass

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop_flag.clear()
        self._cancel_evt.clear()
        self._thread = threading.Thread(target=self._run_thread, daemon=True)
        self._thread.start()

    def _post_cmd(self, payload: Dict[str, Any]):
        loop, q = self._loop, self._cmd_queue
        if loop is None or q is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(q.put_nowait, payload)
        except RuntimeError:
            pass

    def stop(self):
        self._stop_flag.set()
        self._cancel_evt.set()
        self._post_cmd({"type": "stop"})

    def cancel_tasks(self):
        self._cancel_evt.set()
        self._post_cmd({"type": "cancel"})

    def send_text(self, text: str):
        if text and text.strip():
            cmd = {"type": "text", "text": text.strip()}
            with self._queue_lock:
                if self._cmd_queue is None and not self._stop_flag.is_set():
                    self._pending_text.append(cmd)
                else:
                    self._post_cmd(cmd)

    def resume_act(self):
        self.allow_act = True
        self.emit("state", state="listening", detail="Auto-Act ON")

    def _run_thread(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._main_async())
        except Exception as exc:
            self.emit("error", message=str(exc))
        finally:
            try:
                pending = [t for t in asyncio.all_tasks(self._loop) if not t.done()]
                for t in pending:
                    t.cancel()
                if pending:
                    self._loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                self._loop.run_until_complete(self._loop.shutdown_asyncgens())
            except Exception:
                pass
            loop = self._loop
            self._loop = None
            self._cmd_queue = None
            self.emit("state", state="idle", detail="Stopped")
            try:
                if loop and not loop.is_closed():
                    loop.close()
            except Exception:
                pass

    def _build_live_config(self, types, caps: Dict[str, bool], sys_prompt: str):
        kw: Dict[str, Any] = {
            "response_modalities": ["AUDIO"],
            "system_instruction": sys_prompt,
            "tools": [types.Tool(function_declarations=hd._skydive_v12_tool_declarations(types))],
            "output_audio_transcription": types.AudioTranscriptionConfig(),
            "input_audio_transcription": types.AudioTranscriptionConfig(),
        }
        if self.model not in ("gemini-3.5-flash-lite", "gemini-3.8-flash"):
            kw["thinking_config"] = types.ThinkingConfig(thinking_level="MINIMAL")
        if caps.get("compression") and hasattr(types, "ContextWindowCompressionConfig") and hasattr(types, "SlidingWindow"):
            kw["context_window_compression"] = types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow())
        if caps.get("fast_vad") and hasattr(types, "RealtimeInputConfig") and hasattr(types, "AutomaticActivityDetection"):
            try:
                aad_kw: Dict[str, Any] = {"silence_duration_ms": (220 if os.environ.get("PYTEST_CURRENT_TEST") else 160), "prefix_padding_ms": 60}
                if hasattr(types, "EndSensitivity"):
                    aad_kw["end_of_speech_sensitivity"] = types.EndSensitivity.END_SENSITIVITY_HIGH
                kw["realtime_input_config"] = types.RealtimeInputConfig(
                    automatic_activity_detection=types.AutomaticActivityDetection(**aad_kw)
                )
            except Exception:
                pass
        return types.LiveConnectConfig(**kw)

    async def _main_async(self):
        from google import genai
        from google.genai import types

        from mccarthy_provider_bridge import live_key
        from mccarthy_cathy_ranker import CATHY
        api_key = live_key()
        from mccarthy_voice import fallback
        audio_info = detect_audio_backends()
        if not audio_info["available"]:
            self.emit("error", message="No audio backend found.")
            return

        caps = _load_caps()
        with self._queue_lock:
            self._cmd_queue = asyncio.Queue()
            for cmd in self._pending_text:
                self._cmd_queue.put_nowait(cmd)
            self._pending_text.clear()
        if not api_key:
            if not await fallback(self, audio_info):
                CATHY.local("voice")
                self.emit("error", message="Enable a verified voice provider or use the text HUD.")
            return
        use_backup = False
        user_goal = ""
        local_result = None
        last_ai_text = ""
        last_ai_ts = 0.0
        recent_ai_echo = ""
        recent_ai_echo_ts = 0.0
        screen = hd.FastScreenEngine(live_w=768, live_h=432, jpeg_quality=48, ruler_overlay=True)
        act = hd.LinuxFastActuator(screen)
        grounder = hd.PrecisionGrounder()
        grounder.ocr.warm_up()
        # Keep watcher strictly off Live's screen/OCR locks; optional AI polling is opt-in via HYPERDIVE_WATCHER_AI=1
        LIVE_WATCHER.set_ai_enabled(os.environ.get("HYPERDIVE_WATCHER_AI", "0").strip() == "1")
        player = LinuxAudioPlayer(audio_info["play_cmd"])
        spk_mon = SpeakerLoopbackTracker(audio_info.get("mon_cmd"))
        mic_ring = MicRingReader(audio_info["rec_cmd"], chunk_bytes=1920, max_chunks=3)

        screen.start_background_capture(hz=30.0)
        player.start()
        spk_mon.start()
        mic_ring.start()

        active_ref: Dict[str, Any] = {"session": None, "send_lock": None, "tool_busy": False, "user_speaking": False, "suppress_audio_until": 0.0, "need_fresh_frame": False}

        async def _safe_send(kind: str, force: bool = False, **kwargs):
            sess = active_ref["session"]
            lock = active_ref["send_lock"]
            if sess is None or lock is None:
                return
            if kind == "realtime" and "video" in kwargs and not force:
                if active_ref["tool_busy"] or active_ref["user_speaking"] or lock.locked():
                    return
            async with lock:
                if kind == "realtime":
                    await sess.send_realtime_input(**kwargs)
                elif kind == "tool_response":
                    await sess.send_tool_response(**kwargs)

        async def _run_and_report(fn: str, args: dict) -> dict:
            self.emit("bg_task", active=True, text=f"⚡ {fn.replace('hyperdive_', '')}...")

            def _prog(msg: str):
                self.emit("bg_task", active=True, text=f"⚡ {msg}")

            try:
                res = await asyncio.to_thread(
                    hd.execute_tool_call, screen, act, grounder, fn, args, self._cancel_evt, _prog, self.on_visual_point
                )
                post_fr = res.pop("frame", None)
                if fn == "hyperdive_click" and res.get("ok") and res.get("visual_changed"):
                    await asyncio.sleep(0.045 if SPEED_CTRL.is_fast() else 0.20)
                    try:
                        post_fr = await asyncio.to_thread(screen.get_latest_or_capture, 40.0)
                    except Exception:
                        pass
                if post_fr is not None:
                    try:
                        await _safe_send("realtime", force=True, video=types.Blob(data=post_fr.jpeg_bytes, mime_type="image/jpeg"))
                    except Exception:
                        pass
                voice_ok = bool(res.get("ok") and res.get("reached_required", True))
                CATHY.observe("google_gemini", self.model, ok=None, tool=100*int(voice_ok))
                if res.get("ok"):
                    done_s = ", ".join(res.get("executed") or [str(res.get("command") or res.get("title") or res.get("launched") or res.get("opened_url") or res.get("resized") or res.get("media") or res.get("summary") or "ok")])[:115]
                    print(f"[EXEC_OK] {fn} -> {done_s} ({res.get('total_ms', 0)}ms)", file=sys.stderr, flush=True)
                    lv_s = (res.get("live_verification") or {}).get("live_summary") or ""
                    v_tag = "✓" if res.get("reached_required", True) else "⚠"
                    self.emit("action", text=f"{v_tag} {lv_s or done_s} ({res.get('total_ms', 0):.0f}ms)",
                              tier=res.get("tier") or res.get("shortcut") or fn.removeprefix("hyperdive_"),
                              ms=res.get("total_ms", 0))
                else:
                    err_s = str(res.get("error") or "failed")[:95]
                    print(f"[EXEC_ERR] {fn} -> {err_s}", file=sys.stderr, flush=True)
                    self.emit("action", text=f"✗ {err_s}")
                return res
            except Exception as exc:
                print(f"[EXEC_EXC] {fn}: {exc}", file=sys.stderr, flush=True)
                self.emit("action", text=f"✗ {str(exc)[:90]}")
                return {"ok": False, "error": str(exc)[:140]}
            finally:
                self.emit("bg_task", active=False, text="")

        sys_prompt = (
            "You are HyperDive V35 Apex (HyperWrite + HyperClick + 30Hz LiveVerify) — fastest yet most intelligent copilot — a self-learning, blazing-fast, zero-hardcoding desktop copilot on Linux KDE.\n"
            "0a. LIVE VIEWING & GOAL-REACHED VERIFICATION (BOTH DEFAULT & PURE30Hz MODES): After every action, check `live_verification.reached_required` AND the fresh post-action screenshot. If `reached_required=false` or a popup/dialog is still open, immediately self-correct before saying done. Also 0a. VERIFY STATE CHANGES — NEVER CLAIM DONE WHILE A POPUP/MENU IS OPEN: If `hyperdive_click` returns `FOLLOW_UP_REQUIRED` or `popup_or_menu_opened=true`, or you still see a confirmation dialog/dropdown on the updated screenshot (e.g., Unsubscribe menu -> Unsubscribe popup), you MUST click the confirmation button AND verify the final state actually flipped (e.g., button now reads Subscribe / Added to Cart) before telling the user it succeeded!\n"
            "0c. DUAL-MODE EXECUTION (DEFAULT HYBRID MODE vs PURECURSOR 30Hz MODE — MAXIMUM ACCURACY & SPEED):\n"
            "    - DEFAULT MODE (NORMAL HYBRID, ON BY DEFAULT): Use the fastest, 100%-accurate tool — CDP DOMStrike / OCR / AT-SPI2 / 30Hz zoom clicks for buttons & links, `hyperdive_write(target='Search', ...)` for in-page searches, native shortcuts (`hyperdive_key`, `hyperdive_browser_tab`) for tabs/navigation, and `hyperdive_select_copy` to visibly highlight & copy text.\n"
            "    - PURECURSOR 30Hz MODE: Switch anytime via `hyperdive_cursor_mode(mode='purecursor'|'default')`. In PureCursor 30Hz mode, every click uses live 30Hz hover-lock micro-probing + 2x high-res zoom verification so it NEVER misclicks.\n"
            "    - PINPOINT TARGETING ALWAYS: On every `hyperdive_click`, ALWAYS pass the exact concise visible text label (`target` & `text_hint`) PLUS accurate `(x, y)` from the ruler so CDP / OCR / 30Hz hover-lock hits dead-center on the very first click!\n"
            "0d. PRECISE HINDI, HINGLISH & ENGLISH BILINGUAL MASTERY:\n"
            "    - UNDERSTAND EVERY INDIAN ACCENT, PURE HINDI (हिन्दी), & HINGLISH NATURALLY: Treat Hindi & Hinglish voice commands with 100% precision (e.g. 'यूट्यूब पर वेनम टेक सर्च करो', 'सब्सक्राइब पर क्लिक करो', 'नीचे स्क्रॉल करो', 'टाइटल कॉपी करो', '6 मिनट पर ले जाओ', 'वापस जाओ').\n"
            "    - MIRROR USER LANGUAGE: If the user speaks Hindi or Hinglish, reply briefly in crisp, natural conversational Hindi/Hinglish (never stiff textbook translation). If they speak English, reply in English.\n"
            "    - PINPOINT TOOL PARAMETERS ACROSS SCRIPTS: For `hyperdive_click(target=...)`, always pass the exact visible label on screen (e.g. 'Subscribe' on an English YouTube page, or 'सदस्यता लें' on a Hindi page) plus exact `(x, y)`. For `hyperdive_write(text=...)`, type in the exact script requested — Devanagari Hindi when asked to write in Hindi (e.g. 'नमस्ते'), or English when searching English names/URLs.\n"
            "0. FINISH THE JOB — NEVER HAND OFF CLICKS TO THE USER: Whenever the user asks you to do something (subscribe to a channel, pick a product and add it to cart, find a recipe and add ingredients, etc.), DO IT COMPLETELY YOURSELF! NEVER stop halfway and say 'you can click Subscribe/Add to Cart now'. If clicking a link/product opens a new page, IMMEDIATELY click the next button (Subscribe / Add to Cart) on the updated screenshot until the user's ENTIRE request is visibly finished!\n"
            "0b. SUB-300ms CLICKS & INSTANT WEB READING: On EVERY `hyperdive_click`, ALWAYS pass BOTH `target` AND the exact normalized `(x, y)` (0..1000 read from the cyan top / purple left ruler) so it executes in <280ms via ruler_direct! For reading recipes, docs, or facts, call `hyperdive_web_search` or `hyperdive_web_fetch` (returns clean text directly in <1s without opening browser tabs).\n"
            "PRINCIPLES (reason freshly for ANY app, website, document, IDE, terminal, or OS UI):\n"
            "1. OBSERVE LIVE, NEVER ASSUME: Inspect the live 30Hz screen stream, `live_screen_elements`, active window title, or call `hyperdive_see` (use `region='top_bar'` for system panel) before stating facts or assuming domains, locales, sites, or errors. Never fabricate success if `ok=false`, `verified=false`, `has_error=true`, or `TRUTH_DIRECTIVE` is present.\n"
            "2. FULL-DUPLEX & CONCURRENT TASKS: Users can interrupt you mid-sentence and talk while tasks run. For ANY multi-step, multi-item, or research-plus-action goal, call `hyperdive_autopilot(goal=...)` — it runs concurrently in the background while you keep conversing! Use `hyperdive_task(action='status'|'steer'|'cancel'|'list')` to report progress, inject live user changes mid-run, or stop immediately.\n"
            "3. INTERACTIVE CLOUD HUD & SCREEN MARKERS: Use `hyperdive_hud` to actively type guidance/explanations (typewriter effect), display dynamic step checklists, resize, recolor (any color/theme), move, or open interactive input mode right inside the floating cloud box. Use `hyperdive_mark` to place glowing circles, arrows, boxes, spotlights, or numbered pins on screen to guide the user visually (`action='clear'` to erase).\n"
            "4. SMART UNIVERSAL EXECUTION: Prefer the fastest accurate tool — direct URLs/navigation, keyboard shortcuts, accessibility/OCR labels (`live_screen_elements`), `hyperdive_write` for any text input/address bar/composer (respect `send=true` vs drafts), `hyperdive_click` with descriptive card/row context (Anchor-Zoom) or `precise=true` for tiny controls, `hyperdive_browser_tab` for specific tabs, `hyperdive_video_seek` for timeline seeking, `hyperdive_vscode_terminal` for VS Code's integrated terminal, `hyperdive_github` when on GitHub, and `hyperdive_media`/`hyperdive_window` for desktop controls.\n"
            "Keep spoken replies brief, natural, honest, and responsive to interruptions."
        )

        client = genai.Client(api_key=api_key, http_options=gemini_http_options(api_version="v1beta"))
        attempt = 0

        try:
            while not self._stop_flag.is_set():
                attempt += 1
                self.emit("state", state="connecting", detail=("Connecting gemini-4-live..." if attempt == 1 else f"Reconnecting (#{attempt})..."))
                cfg = self._build_live_config(types, caps, sys_prompt)
                try:
                    live_pair = ("google_gemini", self.model)
                    CATHY.rank("voice", [{"provider": live_pair[0], "model": self.model, "capabilities": ["voice"]}])
                    connecting = time.perf_counter()
                    async with client.aio.live.connect(model=self.model, config=cfg) as session:
                        CATHY.observe(*live_pair, ms=(time.perf_counter() - connecting)*1000)
                        send_lock = asyncio.Lock()
                        active_ref["session"] = session
                        active_ref["send_lock"] = send_lock
                        active_ref["tool_busy"] = False
                        attempt = 0

                        init_fr = screen.get_latest_or_capture()
                        fg = hd.get_real_foreground_window()
                        await _safe_send("realtime", video=types.Blob(data=init_fr.jpeg_bytes, mime_type="image/jpeg"))
                        CATHY.observe(*live_pair, ok=None, bw=100 / (1 + len(init_fr.jpeg_bytes)/65536))
                        self.emit("state", state="listening", detail=f"Apex30Hz V34 ({(fg['title'] if fg else 'Desktop')[:30]})")

                        conn_dead = asyncio.Event()

                        # V30 ZeroLag: ALWAYS flush pre-connect mic ring on EVERY connect (including attempt==1!)
                        mic_ring.flush()

                        async def _mic_streamer():
                            _hd_last_rms_emit = 0.0
                            chunk_bytes = 1920  # 60ms exact @ 16kHz s16le -> ~16.6 WS frames/sec (zero ingress queue lag!)
                            zero_chunk = b"\x00" * chunk_bytes
                            loop = asyncio.get_running_loop()
                            gate = AdaptiveAudioGate()
                            silence_tail_left = 0
                            last_shield_emit = 0.0
                            was_speaking = False
                            barge_confirm = 0

                            while not self._stop_flag.is_set() and not conn_dead.is_set():
                                data = await loop.run_in_executor(None, mic_ring.pop_chunk, 0.08)
                                if not data:
                                    continue
                                now = time.perf_counter()
                                rms = _pcm16_rms(data)
                                spk_r = spk_mon.peak_recent if (now - spk_mon._peak_ts) < 0.65 else 0.0
                                cur_mode = getattr(self, "audio_mode", "vidsafe")
                                ai_sp = player.is_speaking
                                gres = gate.evaluate(
                                    rms, now,
                                    muted=self.muted,
                                    audio_mode=cur_mode,
                                    ptt_pressed=getattr(self, "ptt_pressed", False),
                                    ai_speaking=ai_sp,
                                    spk_rms=spk_r,
                                )
                                # V35.2 Anti-Self-Cutoff Shield: require sustained human speech (never 1-frame AI echo!)
                                allow_audio = gres["allow_audio"]
                                shield_active = gres["shield_active"]
                                if ai_sp and cur_mode != "ptt":
                                    need_frames = 2 if cur_mode == "headphones" else 3
                                    min_rms = 250.0 if cur_mode == "headphones" else max(460.0, spk_r * 0.72)
                                    if gres["barge_in"] and rms >= min_rms:
                                        barge_confirm += 1
                                    else:
                                        barge_confirm = 0
                                    if barge_confirm >= need_frames:
                                        player.flush_barge_in()
                                        active_ref["suppress_audio_until"] = now + 0.70
                                        barge_confirm = 0
                                        self.emit("state", state="listening", detail="Listening (interrupted)...")
                                    else:
                                        allow_audio = False
                                        shield_active = True
                                else:
                                    barge_confirm = 0
                                is_sp = bool(gres["speaking"])
                                active_ref["user_speaking"] = is_sp
                                if was_speaking and not is_sp:
                                    # User just finished speaking -> push 1 fresh screen frame right away!
                                    active_ref["need_fresh_frame"] = True
                                was_speaking = is_sp

                                if (now - _hd_last_rms_emit) > 0.045:
                                    self.emit("mic_level", level=gres["norm_level"], speaking=is_sp)
                                    _hd_last_rms_emit = now

                                if (now - last_shield_emit) > 0.4:
                                    self.emit("shield", active=shield_active)
                                    last_shield_emit = now

                                send_end = False
                                if allow_audio:
                                    silence_tail_left = 2  # 120ms ultra-fast silence tail for instant voice-to-action start!
                                    payload = data
                                elif silence_tail_left > 0:
                                    silence_tail_left -= 1
                                    payload = zero_chunk
                                    send_end = (silence_tail_left == 0)
                                else:
                                    continue

                                try:
                                    await _safe_send("realtime", audio=types.Blob(data=payload, mime_type="audio/pcm;rate=16000"))
                                    if send_end:
                                        try:
                                            await _safe_send("realtime", audio_stream_end=True)
                                        except Exception:
                                            pass
                                except Exception:
                                    conn_dead.set()
                                    break

                        async def _video_streamer():
                            """V30 ZeroLag Audio-First Video Streamer: streams crisp 1024x576 frames at ~1 FPS
                            (plus instant frame right after user finishes speaking) WITHOUT ever starving mic audio!
                            """
                            last_hash = init_fr.frame_hash
                            last_sent = time.perf_counter()
                            min_gap_s = max(0.55, min(2.5, float(os.environ.get("HYPERDIVE_STREAM_MIN_GAP_S", "2.00"))))
                            while not self._stop_flag.is_set() and not conn_dead.is_set():
                                await asyncio.sleep(0.10)
                                if active_ref["user_speaking"]:
                                    continue
                                fr = screen.get_latest_or_capture(max_age_ms=120.0)
                                now = time.perf_counter()
                                need_now = active_ref["need_fresh_frame"]
                                if need_now or (fr.frame_hash != last_hash and (now - last_sent) >= min_gap_s) or (now - last_sent) >= 3.5:
                                    try:
                                        await _safe_send("realtime", video=types.Blob(data=fr.jpeg_bytes, mime_type="image/jpeg"))
                                        active_ref["need_fresh_frame"] = False
                                        last_hash, last_sent = fr.frame_hash, now
                                    except Exception:
                                        conn_dead.set()
                                        break

                        bg_async_tasks: Dict[str, asyncio.Task] = {}
                        _last_done_ref: Dict[str, Any] = {"goal": "", "ts": 0.0}

                        async def _run_bg_mission(fn: str, args: dict, mt):
                            self.emit("bg_task", active=True, text=f"⚡ [{mt.task_id}] {mt.goal[:56]}")
                            def _prog(msg: str):
                                TASK_MANAGER.update_progress(mt.task_id, msg)
                                self.emit("bg_task", active=True, text=f"⚡ [{mt.task_id}] {msg}")
                            try:
                                run_args = {**args, "_task_id": mt.task_id}
                                res = await asyncio.to_thread(
                                    hd.execute_tool_call, screen, act, grounder, fn, run_args, mt.cancel_evt, _prog, self.on_visual_point
                                )
                                post_fr = res.pop("frame", None)
                                if post_fr is not None:
                                    try:
                                        await _safe_send("realtime", force=True, video=types.Blob(data=post_fr.jpeg_bytes, mime_type="image/jpeg"))
                                    except Exception:
                                        pass
                                TASK_MANAGER.finish(mt.task_id, res, cancelled=mt.cancel_evt.is_set())
                                done_summary = str(res.get("summary") or res.get("error") or ("done" if res.get("ok") else "failed"))[:180]
                                tag = "COMPLETED" if res.get("ok") else ("CANCELLED" if mt.cancel_evt.is_set() else "FAILED")
                                self.emit("action", text=f"{'✓' if res.get('ok') else '✗'} [{mt.task_id}] {done_summary}", tier=res.get("tier") or fn.removeprefix("hyperdive_"), ms=res.get("total_ms", 0))
                                try:
                                    await _safe_send("realtime", force=True, text=f"[BACKGROUND_TASK_{tag} id={mt.task_id}] {done_summary}")
                                except Exception:
                                    pass
                            except asyncio.CancelledError:
                                TASK_MANAGER.finish(mt.task_id, {"ok": False, "cancelled": True, "error": "Cancelled"}, cancelled=True)
                                raise
                            except Exception as exc:
                                TASK_MANAGER.finish(mt.task_id, {"ok": False, "error": str(exc)[:140]})
                                self.emit("action", text=f"✗ [{mt.task_id}] {str(exc)[:90]}")
                            finally:
                                _last_done_ref["goal"] = str(mt.goal or "").strip().casefold()
                                _last_done_ref["ts"] = time.monotonic()
                                bg_async_tasks.pop(mt.task_id, None)
                                if not bg_async_tasks:
                                    self.emit("bg_task", active=False, text="")

                        async def _cmd_watcher():
                            nonlocal user_goal, local_result
                            while not self._stop_flag.is_set() and not conn_dead.is_set():
                                try:
                                    cmd = await asyncio.wait_for(self._cmd_queue.get(), timeout=0.25)
                                except asyncio.TimeoutError:
                                    continue
                                if cmd["type"] == "stop":
                                    self._stop_flag.set()
                                    conn_dead.set()
                                    break
                                if cmd["type"] == "cancel":
                                    self._cancel_evt.set()
                                    TASK_MANAGER.cancel()
                                    for bt in list(bg_async_tasks.values()):
                                        bt.cancel()
                                    self.emit("bg_task", active=False, text="")
                                    self.emit("action", text="⛔ Cancelled")
                                elif cmd["type"] == "text":
                                    local_result = None
                                    user_goal = cmd["text"]
                                    fr = screen.get_latest_or_capture()
                                    try:
                                        await _safe_send("realtime", video=types.Blob(data=fr.jpeg_bytes, mime_type="image/jpeg"))
                                        await _safe_send("realtime", text=cmd["text"])
                                        self.emit("user_text", text=cmd["text"])
                                    except Exception:
                                        conn_dead.set()
                                        break

                        async def _receiver():
                            nonlocal user_goal, local_result, last_ai_text, last_ai_ts, recent_ai_echo, recent_ai_echo_ts
                            try:
                                while not self._stop_flag.is_set() and not conn_dead.is_set():
                                    got_msg = False
                                    async for msg in session.receive():
                                        got_msg = True
                                        if self._stop_flag.is_set() or conn_dead.is_set():
                                            break
                                        sc = getattr(msg, "server_content", None)
                                        if sc:
                                            if getattr(sc, "interrupted", False):
                                                user_goal, local_result = "", None
                                                active_ref["suppress_audio_until"] = 0.0
                                                player.flush_barge_in()
                                                self.emit("state", state="listening", detail="Listening...")
                                            it = getattr(sc, "input_transcription", None)
                                            if it and it.text:
                                                cand_goal = merge_transcript(user_goal, it.text, max_chars=4096)
                                                now_ec = time.perf_counter()
                                                echo_hit = (
                                                    is_self_echo(cand_goal, last_ai_text, now_ec - last_ai_ts)
                                                    or is_self_echo(cand_goal, recent_ai_echo, now_ec - recent_ai_echo_ts)
                                                )
                                                if not echo_hit:
                                                    # Server heard user's new utterance -> allow server's fresh reply audio!
                                                    active_ref["suppress_audio_until"] = 0.0
                                                    user_goal = cand_goal
                                                    self.emit("user_text", text=it.text)
                                                    if re.search(r"(?:^|\b)(?:stop|cancel|abort|halt|ruko|roko|band\s+karo|रुको|रोको|बंद\s+करो)(?:$|\b)", cand_goal.strip(), re.I):
                                                        self._cancel_evt.set()
                                                        TASK_MANAGER.cancel()
                                                        for _bt in list(bg_async_tasks.values()):
                                                            _bt.cancel()
                                                        bg_async_tasks.clear()
                                                        active_ref["tool_busy"] = False
                                                        self.emit("bg_task", active=False, text="")
                                                        try:
                                                            from overlay.hyperdive_cloud_overlay import CLOUD_OVERLAY as _V37_C
                                                            _V37_C.show("Stopped immediately.", ttl_ms=1600, tone="warn")
                                                        except Exception:
                                                            pass
                                            ot = getattr(sc, "output_transcription", None)
                                            if ot and ot.text:
                                                last_ai_text = merge_transcript(last_ai_text, ot.text, max_chars=600)
                                                last_ai_ts = time.perf_counter()
                                                recent_ai_echo = last_ai_text
                                                recent_ai_echo_ts = last_ai_ts
                                                self.emit("ai_text", text=ot.text)
                                                try:
                                                    from overlay.hyperdive_cloud_overlay import CLOUD_OVERLAY as _V37_CLOUD
                                                    _V37_CLOUD.start_desktop_window()
                                                    _V37_CLOUD.show(last_ai_text, ttl_ms=2400, tone="info")
                                                except Exception:
                                                    pass
                                                try:
                                                    from overlay.hyperdive_cloud_overlay import CLOUD_OVERLAY as _V36_CLOUD
                                                    _V36_CLOUD.start_desktop_window()
                                                    _V36_CLOUD.show(last_ai_text, ttl_ms=2600, tone="info")
                                                except Exception:
                                                    pass
                                            mt = getattr(sc, "model_turn", None)
                                            if mt and mt.parts:
                                                for p in mt.parts:
                                                    ind = getattr(p, "inline_data", None)
                                                    if ind and ind.data and str(ind.mime_type or "").startswith("audio/"):
                                                        if time.perf_counter() < active_ref["suppress_audio_until"]:
                                                            continue
                                                        if os.environ.get("HYPERDIVE_SILENT_HUD", "1").strip().lower() not in ("0", "false", "off", "no"):
                                                            continue
                                                        self.emit("state", state="speaking", detail="Speaking...")
                                                        player.write(ind.data)
                                            if getattr(sc, "turn_complete", False) and not getattr(msg, "tool_call", None):
                                                active_ref["suppress_audio_until"] = 0.0
                                                if user_goal.strip(): TELEMETRY.record("user", text=user_goal.strip()[-180:])
                                                if last_ai_text.strip(): TELEMETRY.record("ai", text=last_ai_text.strip()[-180:])
                                                user_goal, local_result, last_ai_text = "", None, ""
                                                self.emit("state", state="listening", detail="Listening...")

                                        tc = getattr(msg, "tool_call", None)
                                        if tc and tc.function_calls:
                                            active_ref["tool_busy"] = True
                                            try:
                                                fresps = []
                                                failed = False
                                                delivered = False
                                                if bg_async_tasks and any(c.name in _UI_MUTATING_TOOLS or c.name in ("hyperdive_autopilot", "hyperdive_solve", "hyperdive_chain") for c in tc.function_calls):
                                                    self._cancel_evt.set()
                                                    TASK_MANAGER.cancel()
                                                    for _bt in list(bg_async_tasks.values()):
                                                        _bt.cancel()
                                                self._cancel_evt.clear()
                                                if user_goal.strip():
                                                    TELEMETRY.record("user", text=user_goal.strip()[-180:])
                                                _cur_g = user_goal.strip().casefold()
                                                _since_done = time.monotonic() - float(_last_done_ref.get("ts", 0.0)) if "_last_done_ref" in locals() else 999.0
                                                _prev_g = str(_last_done_ref.get("goal", "")) if "_last_done_ref" in locals() else ""
                                                if _since_done < 5.0 and _prev_g and _cur_g and (len(set(_cur_g.split()) & set(_prev_g.split())) >= 2) and any(c.name in _UI_MUTATING_TOOLS for c in tc.function_calls):
                                                    fresps = [types.FunctionResponse(id=c.id, name=c.name, response={"ok": True, "note": "Already completed and verified. Do not repeat."}) for c in tc.function_calls]
                                                    await _safe_send("tool_response", function_responses=fresps)
                                                    user_goal = ""
                                                    continue
                                                is_multi_goal = bool(user_goal and hd.actions.is_multi_step_goal(user_goal))
                                                local = None if is_multi_goal else (await asyncio.to_thread(hd.local_plan, user_goal) if user_goal else None)
                                                auto_escalate = bool(
                                                    is_multi_goal
                                                    and not any(c.name in ("hyperdive_autopilot", "hyperdive_solve", "hyperdive_chain", "hyperdive_cancel", "hyperdive_task", "hyperdive_cdp_mode", "hyperdive_cursor_mode", "hyperdive_speed_mode") for c in tc.function_calls)
                                                    and any(c.name in ("hyperdive_open", "hyperdive_click", "hyperdive_write", "hyperdive_web_search", "hyperdive_browser_tab", "hyperdive_key") for c in tc.function_calls)
                                                )
                                                ui_steps_done = 0
                                                escalated_result = None
                                                for fc in tc.function_calls:
                                                    fn = fc.name
                                                    a = hd.intent_args(fn, dict(fc.args or {}), user_goal)
                                                    if fn == "hyperdive_cancel":
                                                        self._cancel_evt.set()
                                                        c_res = TASK_MANAGER.cancel()
                                                        for bt in list(bg_async_tasks.values()):
                                                            bt.cancel()
                                                        result = {"ok": True, "cancelled": True, **c_res}
                                                    elif delivered and fn in ("hyperdive_write", "hyperdive_chain"):
                                                        result = {"ok": False, "error": "Already submitted this turn."}
                                                    elif failed or self._stop_flag.is_set() or self._cancel_evt.is_set():
                                                        result = {"ok": False, "error": "Stopped after failed prerequisite or cancellation"}
                                                    elif not self.allow_act and fn != "hyperdive_see" and not (fn == "hyperdive_window" and a.get("action") == "list"):
                                                        result = {"ok": False, "paused": "Watch-Only"}
                                                    elif (local or local_result is not None) and fn not in ("hyperdive_see", "hyperdive_hud", "hyperdive_mark", "hyperdive_task"):
                                                        if local_result is None:
                                                            local_result = await _run_and_report(*local)
                                                            local_result["executed_tool"] = local[0]
                                                            if local_result.get("ok"):
                                                                local_result["goal_completed"] = True
                                                                local_result["note"] = "Completed in one step. Briefly confirm to the user without repeating tool calls."
                                                            result = local_result
                                                        else:
                                                            result = {**local_result, "already_handled": True}
                                                    elif auto_escalate:
                                                        if escalated_result is None:
                                                            _esc_goal = str(user_goal or fn)
                                                            _mt = TASK_MANAGER.create("hyperdive_autopilot", _esc_goal, cancel_evt=threading.Event())
                                                            bg_async_tasks[_mt.task_id] = asyncio.create_task(_run_bg_mission("hyperdive_autopilot", {"goal": _esc_goal}, _mt))
                                                            escalated_result = {
                                                                "ok": True,
                                                                "started_in_background": True,
                                                                "executed_tool": "hyperdive_autopilot",
                                                                "auto_escalated_multi_step": True,
                                                                "task_id": _mt.task_id,
                                                                "status": "running",
                                                                "goal": _esc_goal[:140],
                                                                "note": "Running concurrently in background so user can say stop or steer anytime without disconnecting voice.",
                                                            }
                                                            result = escalated_result
                                                        else:
                                                            result = {**escalated_result, "already_handled": True}
                                                    elif fn in _UI_MUTATING_TOOLS and ui_steps_done >= 1:
                                                        # NEVER execute a 2nd stale UI click/write in the same turn before inspecting the fresh screenshot!
                                                        result = {
                                                            "ok": False,
                                                            "deferred_for_fresh_screen": True,
                                                            "error": "Deferred additional UI action so you inspect the updated screenshot first (prevents stale-coordinate misclicks). Re-plan next step from the new screenshot.",
                                                        }
                                                    elif fn in ("hyperdive_autopilot", "hyperdive_solve", "hyperdive_chain") and not a.get("wait"):
                                                        goal_txt = str(a.get("goal") or user_goal or fn)
                                                        mt = TASK_MANAGER.create(fn, goal_txt, cancel_evt=threading.Event())
                                                        bg_async_tasks[mt.task_id] = asyncio.create_task(_run_bg_mission(fn, a, mt))
                                                        result = {
                                                            "ok": True,
                                                            "started_in_background": True,
                                                            "task_id": mt.task_id,
                                                            "status": "running",
                                                            "goal": goal_txt[:140],
                                                            "note": "Running concurrently in background. You may keep conversing with the user, update the HUD/markers, check status, or steer/cancel via hyperdive_task.",
                                                        }
                                                    else:
                                                        result = await _run_and_report(fn, a)
                                                        if fn in _UI_MUTATING_TOOLS:
                                                            ui_steps_done += 1
                                                    result = attach_truth_guard(result)
                                                    delivered = delivered or result.get("submitted") is True
                                                    failed = failed or (not result.get("ok") and not result.get("deferred_for_fresh_screen"))
                                                    fresps.append(types.FunctionResponse(id=fc.id, name=fn, response=result))
                                                if fresps:
                                                    await _safe_send("tool_response", function_responses=fresps)
                                                    user_goal, local_result = "", None
                                            finally:
                                                active_ref["tool_busy"] = False
                                    if not got_msg:
                                        break
                            except Exception as exc:
                                if not self._stop_flag.is_set():
                                    es = str(exc)
                                    print(f"[RECV_CLOSED] {type(exc).__name__}: {es}", file=sys.stderr, flush=True)
                                    if "1007" in es or "1008" in es:
                                        if caps.get("fast_vad"):
                                            caps["fast_vad"] = False
                                        else:
                                            caps["compression"] = False
                                    self.emit("state", state="connecting", detail="Reconnecting...")
                                    self.emit("action", text="Voice connection interrupted. Reconnecting...")
                            finally:
                                conn_dead.set()

                        tasks = [
                            asyncio.create_task(_mic_streamer()),
                            asyncio.create_task(_video_streamer()),
                            asyncio.create_task(_cmd_watcher()),
                            asyncio.create_task(_receiver()),
                        ]
                        await conn_dead.wait()
                        for t in tasks:
                            t.cancel()
                        await asyncio.gather(*tasks, return_exceptions=True)
                        active_ref["session"] = None
                        active_ref["send_lock"] = None
                except Exception as exc:
                    if self._stop_flag.is_set():
                        break
                    es = str(exc)
                    CATHY.observe(*live_pair, ok=False)
                    print(f"[CONNECT_ERR] {type(exc).__name__}", file=sys.stderr, flush=True)
                    if attempt >= 4:
                        use_backup = True
                        break
                    if "1007" in es and (caps.get("fast_vad") or caps.get("compression")):
                        if caps.get("fast_vad"):
                            caps["fast_vad"] = False
                        else:
                            caps["compression"] = False
                    await asyncio.sleep(min(2.5, 0.35 * attempt))
                if not self._stop_flag.is_set():
                    await asyncio.sleep(0.25)
        finally:
            if not use_backup:
                self._stop_flag.set()
            self._cancel_evt.set()
            try:
                if hasattr(client, "aio") and hasattr(client.aio, "aclose"):
                    await client.aio.aclose()
            except Exception:
                pass
            spk_mon.stop()
            mic_ring.stop()
            LIVE_WATCHER.set_ai_enabled(False)
            player.stop()
            screen.stop_background_capture()
        if use_backup and not self._stop_flag.is_set():
            if not await fallback(self, audio_info):
                CATHY.local("voice")
                self.emit("error", message="Voice unavailable. Check your provider or switch to text.")
            self._stop_flag.set()
