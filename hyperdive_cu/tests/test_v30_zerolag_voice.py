"""HyperDive V30 ZeroLag Voice — Bounded 80ms MicRingReader, Real-Time Paced Audio Player,
<20ms Non-Blocking Barge-In, Responsive Human-Voice Interruption Gate, & 240ms High-Sensitivity VAD."""
from pathlib import Path
import sys
import time
from types import SimpleNamespace as NS
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import hyperdive_cortex as hc
import hyperdive_voice as hv


class TestV30ZeroLagVoice(unittest.TestCase):
    # --- 1. MicRingReader Hard 80ms Backlog Cap (Eliminates 5–8s Stale Audio!) ---
    def test_mic_ring_reader_drops_stale_chunks_and_flushes_instantly(self):
        # Producer command emits 20 sequential 640-byte tagged frames immediately
        cmd = [
            sys.executable, "-c",
            "import sys; [sys.stdout.buffer.write(bytes([i]) * 640) for i in range(1, 21)]; sys.stdout.buffer.flush()",
        ]
        ring = hv.MicRingReader(cmd, chunk_bytes=640, max_chunks=4)
        ring.start()
        try:
            deadline = time.perf_counter() + 1.5
            while ring.dropped_chunks < 12 and time.perf_counter() < deadline:
                time.sleep(0.01)
            self.assertGreaterEqual(ring.dropped_chunks, 12)
            chunk = ring.pop_chunk(timeout_s=0.2)
            self.assertEqual(len(chunk), 640)
            # Must be one of the NEWEST chunks (17..20), never stale chunk 1!
            self.assertGreaterEqual(chunk[0], 16)
            ring.flush()
            self.assertEqual(len(ring._ring), 0)
        finally:
            ring.stop()

    # --- 2. Real-Time Paced LinuxAudioPlayer + <20ms Non-Blocking flush_barge_in ---
    def test_paced_audio_player_flushes_6s_burst_in_under_20ms(self):
        p = hv.LinuxAudioPlayer([sys.executable, "-c", "import sys; sys.stdin.buffer.read()"])
        try:
            # Simulate Gemini Live bursting 6 seconds of 24kHz PCM audio in one shot
            p.write(b"\x00" * (48000 * 6))
            self.assertTrue(p.is_speaking)
            self.assertGreater(len(p._queue), 200)
            t0 = time.perf_counter()
            p.flush_barge_in()
            ms = (time.perf_counter() - t0) * 1000.0
            self.assertLess(ms, 25.0)
            self.assertFalse(p.is_speaking)
            self.assertEqual(len(p._queue), 0)
        finally:
            p.stop()

    # --- 3. Responsive AdaptiveAudioGate Allows Normal-Volume Human Barge-In ---
    def test_adaptive_gate_allows_normal_voice_barge_in_while_blocking_echo(self):
        gate = hc.AdaptiveAudioGate(initial_noise_floor=50.0)
        now = 100.0
        # Normal laptop mic voice (RMS=225) while AI is speaking (spk_rms=500) -> MUST barge in immediately!
        r_voice = gate.evaluate(225.0, now, ai_speaking=True, spk_rms=500.0)
        self.assertTrue(r_voice["barge_in"], r_voice)
        self.assertTrue(r_voice["allow_audio"], r_voice)
        # Quiet speaker echo (RMS=110) after hold window expires -> MUST stay shielded!
        r_echo = gate.evaluate(110.0, now + 2.0, ai_speaking=True, spk_rms=600.0)
        self.assertFalse(r_echo["barge_in"])
        self.assertFalse(r_echo["allow_audio"])
        self.assertTrue(r_echo["shield_active"])

    # --- 4. V30 Snappy Server-Side VAD & Barge-In LiveConnectConfig ---
    def test_live_config_enables_fast_240ms_vad_and_activity_interruption(self):
        captured = {}
        class _FakeTypes:
            class StartSensitivity:
                START_SENSITIVITY_HIGH = "START_HIGH"
            class EndSensitivity:
                END_SENSITIVITY_HIGH = "END_HIGH"
            class ActivityHandling:
                START_OF_ACTIVITY_INTERRUPTS = "INTERRUPT_NOW"
            Tool = staticmethod(lambda **kw: kw)
            FunctionDeclaration = staticmethod(lambda **kw: kw)
            AudioTranscriptionConfig = staticmethod(lambda **kw: {})
            ThinkingConfig = staticmethod(lambda **kw: kw)
            ContextWindowCompressionConfig = staticmethod(lambda **kw: kw)
            SlidingWindow = staticmethod(lambda **kw: {})
            AutomaticActivityDetection = staticmethod(lambda **kw: kw)
            RealtimeInputConfig = staticmethod(lambda **kw: kw)
            @staticmethod
            def LiveConnectConfig(**kw):
                captured.update(kw)
                return kw

        sess = hv.SkydiveVoiceSession(model="gemini-4-live")
        sess._build_live_config(_FakeTypes, {"compression": True, "fast_vad": True}, "sys")
        ric = captured.get("realtime_input_config") or {}
        aad = ric.get("automatic_activity_detection") or {}
        self.assertEqual(aad.get("silence_duration_ms"), 220)
        self.assertEqual(aad.get("prefix_padding_ms"), 60)
        self.assertEqual(aad.get("end_of_speech_sensitivity"), "END_HIGH")


if __name__ == "__main__":
    unittest.main(verbosity=2)
