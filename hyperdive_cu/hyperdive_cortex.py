#!/usr/bin/env python3
"""HyperDive V25 OmniGuide — Universal Non-Hardcoded Intelligence Core.
Every component operates strictly from live signal/pixel/state measurements — ZERO hardcoded
app names, domain lists, site-specific regexes, or fixed regional defaults:
  1. MotionAwareStability: distinguishes target disappearance/replacement (abort) from
     in-place UI animation, video playback, or hover glow (safe to click) on ANY app.
  2. TaskWorkingMemory & compute_turn_budget: dynamic sub-goal tracking and adaptive
     turn budgets that scale automatically as the model decomposes complex multi-item tasks.
  3. StrategyLadder: universal failure-recovery escalation ladder across ANY GUI/web app.
  4. AdaptiveAudioGate: self-calibrating ambient noise floor + 1-frame full-duplex barge-in.
  5. BackgroundTaskManager: concurrent non-blocking task execution with live steering.
"""
from collections import deque
from dataclasses import dataclass, field
import threading
import time
from typing import Any, Deque, Dict, List, Optional, Tuple

from PIL import Image, ImageChops


def _edge_signature(gray_img: Image.Image, size: Tuple[int, int] = (24, 12)) -> bytes:
    """Compact horizontal+vertical gradient sign signature capturing control shape."""
    small = gray_img.resize((size[0] + 1, size[1] + 1), Image.Resampling.BILINEAR).tobytes()
    w = size[0] + 1
    out = bytearray()
    for y in range(size[1]):
        row = y * w
        for x in range(size[0]):
            c = small[row + x]
            dx = abs(int(small[row + x + 1]) - int(c))
            dy = abs(int(small[row + w + x]) - int(c))
            out.append(1 if (dx + dy) > 20 else 0)
    return bytes(out)


def _edge_similarity(sig_a: bytes, sig_b: bytes) -> float:
    if not sig_a or len(sig_a) != len(sig_b):
        return 0.0
    both_edge = 0
    either_edge = 0
    matches = 0
    for a, b in zip(sig_a, sig_b):
        if a == b:
            matches += 1
        if a or b:
            either_edge += 1
            if a and b:
                both_edge += 1
    overall = matches / len(sig_a)
    if either_edge >= 6:
        return 0.55 * (both_edge / either_edge) + 0.45 * overall
    return overall


class MotionAwareStability:
    """App-agnostic stability check before executing a grounded click."""

    @staticmethod
    def evaluate(
        before_img: Image.Image,
        after_img: Image.Image,
        px: int,
        py: int,
        ml: int = 0,
        mt: int = 0,
        *,
        pad_x: int = 32,
        pad_y: int = 14,
    ) -> Dict[str, Any]:
        if before_img.size != after_img.size:
            return {"abort": True, "reason": "viewport_resized", "max_diff": 255, "edge_sim": 0.0, "global_motion": 100.0}

        x0 = max(0, px - ml - pad_x)
        y0 = max(0, py - mt - pad_y)
        x1 = min(before_img.width, px - ml + pad_x)
        y1 = min(before_img.height, py - mt + pad_y)
        if x1 <= x0 or y1 <= y0:
            return {"abort": False, "reason": "empty_patch", "max_diff": 0, "edge_sim": 1.0, "global_motion": 0.0}

        p_before = before_img.crop((x0, y0, x1, y1))
        p_after = after_img.crop((x0, y0, x1, y1))
        diff_rgb = ImageChops.difference(p_before, p_after)
        ext = diff_rgb.getextrema()
        max_diff = max((ch[1] for ch in ext), default=0) if isinstance(ext[0], tuple) else int(ext[1])

        if max_diff <= 24:
            return {"abort": False, "reason": "static", "max_diff": max_diff, "edge_sim": 1.0, "global_motion": 0.0}

        gb = p_before.convert("L")
        ga = p_after.convert("L")
        patch_diff_l = ImageChops.difference(gb, ga)
        mean_diff = sum(patch_diff_l.tobytes()) / max(1, gb.width * gb.height)
        sim = _edge_similarity(_edge_signature(gb), _edge_signature(ga))

        sb = before_img.resize((64, 36), Image.Resampling.BILINEAR).convert("L")
        sa = after_img.resize((64, 36), Image.Resampling.BILINEAR).convert("L")
        gdiff = ImageChops.difference(sb, sa).point(lambda p: 255 if p > 14 else 0)
        global_motion = (100.0 * gdiff.histogram()[255]) / (64.0 * 36.0)

        if max_diff <= 54 and mean_diff <= 14.0 and sim >= 0.72:
            return {"abort": False, "reason": "in_place_shimmer", "max_diff": max_diff, "mean_diff": round(mean_diff, 2), "edge_sim": round(sim, 3), "global_motion": round(global_motion, 2)}
        if max_diff <= 54 and sim >= 0.62:
            return {"abort": False, "reason": "hover_or_fade", "max_diff": max_diff, "mean_diff": round(mean_diff, 2), "edge_sim": round(sim, 3), "global_motion": round(global_motion, 2)}
        if global_motion >= 3.0 and mean_diff <= 30.0 and sim >= 0.48:
            return {"abort": False, "reason": "active_media_surface", "max_diff": max_diff, "mean_diff": round(mean_diff, 2), "edge_sim": round(sim, 3), "global_motion": round(global_motion, 2)}

        return {"abort": True, "reason": "target_replaced_or_shifted", "max_diff": max_diff, "mean_diff": round(mean_diff, 2), "edge_sim": round(sim, 3), "global_motion": round(global_motion, 2)}


def compute_turn_budget(
    base_turns: int,
    checklist_total: int = 0,
    checklist_done: int = 0,
    recent_progress_turns: int = 0,
    max_cap: int = 64,
) -> int:
    """Dynamically allocate turns from observed checklist size & real forward progress."""
    b = max(4, int(base_turns or 16))
    needed = max(b, int(checklist_total) * 3 + 10) if checklist_total > 0 else b
    if recent_progress_turns > 0:
        needed = max(needed, b + min(12, recent_progress_turns * 2))
    if checklist_total > 0 and checklist_done >= checklist_total:
        needed = min(needed, max(4, checklist_done * 3 + 4))
    return min(int(max_cap), needed)


class TaskWorkingMemory:
    """App-agnostic structured working memory updated dynamically as an agent acts."""

    def __init__(self, goal: str, max_events: int = 24):
        self.goal = str(goal or "")
        self.started_at = time.monotonic()
        self.active_window = ""
        self.visited_states: List[str] = []
        self.failed_strategies: Deque[Dict[str, Any]] = deque(maxlen=16)
        self.recent_outcomes: Deque[Dict[str, Any]] = deque(maxlen=max_events)
        self.notes: List[str] = []
        self.progress_events = 0
        self.stagnant_streak = 0

    def record_step(
        self,
        *,
        turn: int,
        tool: str,
        ok: bool,
        window: str = "",
        state_hash: str = "",
        error: str = "",
        progressed: bool = False,
    ) -> None:
        if window:
            self.active_window = window[:80]
        is_new_state = bool(state_hash and state_hash not in self.visited_states)
        if is_new_state:
            self.visited_states.append(state_hash)
            if len(self.visited_states) > 40:
                self.visited_states.pop(0)
        made_progress = bool(ok and (progressed or is_new_state))
        if made_progress:
            self.progress_events += 1
            self.stagnant_streak = 0
        else:
            self.stagnant_streak += 1
            if not ok:
                self.failed_strategies.append({"turn": turn, "tool": tool, "error": str(error)[:120]})
        self.recent_outcomes.append({
            "turn": turn,
            "tool": tool,
            "ok": bool(ok),
            "new_state": is_new_state,
            "error": str(error)[:100],
        })

    def add_steering_note(self, text: str) -> None:
        clean = str(text or "").strip()
        if clean:
            self.notes.append(clean[:300])
            if len(self.notes) > 12:
                self.notes.pop(0)

    def compact_snapshot(self, checklist_steps: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        steps = checklist_steps or []
        done_n = sum(1 for s in steps if s.get("done"))
        pending = [s.get("text", "") for s in steps if not s.get("done")][:8]
        return {
            "elapsed_s": round(time.monotonic() - self.started_at, 1),
            "active_window": self.active_window,
            "unique_states_seen": len(self.visited_states),
            "progress_events": self.progress_events,
            "stagnant_streak": self.stagnant_streak,
            "checklist_progress": f"{done_n}/{len(steps)}" if steps else "none",
            "pending_subgoals": pending,
            "recent_failures": list(self.failed_strategies)[-3:],
            "user_steering_notes": list(self.notes)[-4:],
        }


class StrategyLadder:
    """Recommends the next distinct grounding/interaction tactic after failure or stagnation."""

    RUNGS: Tuple[Tuple[str, str], ...] = (
        ("semantic_ui", "Try exact accessibility/OCR visible label or `text_hint`."),
        ("anchor_zoom", "Include the surrounding card/row text + control name so Anchor-Zoom crops the exact neighborhood."),
        ("precise_vision", "Retry with `precise=true` for fine-grid zoomed vision localization."),
        ("scroll_and_rescan", "Scroll the viewport slightly in the likely direction, wait briefly, then rescan visible labels."),
        ("keyboard_probe", "Use universal keyboard navigation (`ctrl+f` to locate text, `Tab`/`Shift+Tab`, `Enter`, `Space`, `Escape`)."),
        ("url_or_direct_action", "Navigate directly via address bar / OS launcher / shell tool when applicable."),
    )

    @classmethod
    def recommend(cls, attempt_index: int, *, last_error: str = "") -> Dict[str, str]:
        err_l = str(last_error or "").casefold()
        if "offscreen" in err_l or "not visible" in err_l or "scroll" in err_l:
            idx = 3
        elif "ambiguous" in err_l or "no unique" in err_l:
            idx = 1
        elif "dead spot" in err_l or "loop_breaker" in err_l:
            idx = min(len(cls.RUNGS) - 1, max(2, attempt_index))
        else:
            idx = attempt_index % len(cls.RUNGS)
        key, advice = cls.RUNGS[idx]
        return {"rung": key, "step": str(idx + 1), "advice": advice}


class AdaptiveAudioGate:
    """Learns ambient room noise floor dynamically and enables instant 1-frame barge-in."""

    def __init__(self, initial_noise_floor: float = 55.0):
        self.noise_floor = float(initial_noise_floor)
        self.voice_hold_until = 0.0
        self.barge_streak = 0
        self._last_voiced_ts = 0.0

    def reset_utterance(self) -> None:
        self.barge_streak = 0

    def evaluate(
        self,
        rms: float,
        now: float,
        *,
        muted: bool = False,
        audio_mode: str = "vidsafe",
        ptt_pressed: bool = False,
        ai_speaking: bool = False,
        spk_rms: float = 0.0,
    ) -> Dict[str, Any]:
        r = max(0.0, float(rms or 0.0))
        sr = max(0.0, float(spk_rms or 0.0))

        if muted:
            return {"allow_audio": False, "shield_active": False, "barge_in": False, "speaking": False, "norm_level": 0.0}
        if audio_mode == "ptt":
            speaking = bool(ptt_pressed and r > max(85.0, self.noise_floor * 1.8))
            return {"allow_audio": bool(ptt_pressed), "shield_active": False, "barge_in": False, "speaking": speaking, "norm_level": min(1.0, r / 1200.0) if ptt_pressed else 0.0}

        if not ai_speaking and r < max(300.0, self.noise_floor * 2.5) and sr < 500.0:
            self.noise_floor = max(25.0, min(280.0, self.noise_floor * 0.96 + r * 0.04))

        speech_thresh = max(135.0, min(360.0, self.noise_floor * 2.4))
        barge_in = False
        allow_audio = True
        shield_active = False

        if audio_mode == "open":
            if r >= speech_thresh:
                self._last_voiced_ts = now
                if ai_speaking and r >= max(280.0, sr * 0.50):
                    barge_in = True
                    self.voice_hold_until = now + 1.15
            return {
                "allow_audio": True,
                "shield_active": False,
                "barge_in": barge_in,
                "speaking": bool(r >= speech_thresh),
                "norm_level": min(1.0, r / 1100.0),
                "noise_floor": round(self.noise_floor, 1),
            }

        if ai_speaking:
            # V30 ZeroLag Voice: responsive barge-in so normal human voice (RMS ~195+) interrupts in 1 frame (~20ms)
            # instead of getting muted for 6–8s while the AI speaks, while still blocking speaker echo!
            barge_thresh = max(195.0, self.noise_floor * 2.6, sr * 0.36)
            if r >= barge_thresh:
                barge_in = True
                self.barge_streak += 1
                self.voice_hold_until = now + 1.35
                self._last_voiced_ts = now
                allow_audio = True
            elif now <= self.voice_hold_until:
                allow_audio = True
            else:
                self.barge_streak = 0
                allow_audio = False
                shield_active = True
        else:
            self.barge_streak = 0
            if sr > 850.0 and r < min(300.0, sr * 0.30) and now > self.voice_hold_until:
                allow_audio = False
                shield_active = True
            elif r >= speech_thresh:
                self.voice_hold_until = now + 0.65
                self._last_voiced_ts = now

        return {
            "allow_audio": allow_audio,
            "shield_active": shield_active,
            "barge_in": barge_in,
            "speaking": bool(allow_audio and r >= speech_thresh),
            "norm_level": min(1.0, r / 1100.0) if allow_audio else 0.0,
            "noise_floor": round(self.noise_floor, 1),
        }


@dataclass
class ManagedTask:
    task_id: str
    goal: str
    tool_name: str
    cancel_evt: threading.Event
    steer_queue: Deque[str] = field(default_factory=deque)
    started_at: float = field(default_factory=time.monotonic)
    finished_at: float = 0.0
    status: str = "running"
    progress: str = "Starting..."
    result: Optional[Dict[str, Any]] = None


class BackgroundTaskManager:
    """Tracks concurrent background autonomous missions with live status, steering, & cancel."""

    def __init__(self, max_history: int = 20):
        self._lock = threading.RLock()
        self._seq = 0
        self._tasks: Dict[str, ManagedTask] = {}
        self._order: Deque[str] = deque(maxlen=max_history)

    def create(self, tool_name: str, goal: str, cancel_evt: Optional[threading.Event] = None) -> ManagedTask:
        with self._lock:
            self._seq += 1
            tid = f"t{self._seq}"
            mt = ManagedTask(
                task_id=tid,
                goal=str(goal or "")[:240],
                tool_name=str(tool_name or ""),
                cancel_evt=cancel_evt or threading.Event(),
            )
            self._tasks[tid] = mt
            self._order.append(tid)
            return mt

    def update_progress(self, task_id: str, text: str) -> None:
        with self._lock:
            mt = self._tasks.get(task_id)
            if mt is not None and mt.status == "running":
                mt.progress = str(text or "")[:140]

    def finish(self, task_id: str, result: Dict[str, Any], *, cancelled: bool = False) -> Optional[ManagedTask]:
        with self._lock:
            mt = self._tasks.get(task_id)
            if mt is None:
                return None
            mt.finished_at = time.monotonic()
            mt.result = dict(result or {})
            if cancelled or mt.cancel_evt.is_set() or mt.result.get("cancelled"):
                mt.status = "cancelled"
            elif mt.result.get("ok"):
                mt.status = "completed"
            else:
                mt.status = "failed"
            mt.progress = str(mt.result.get("summary") or mt.result.get("error") or mt.status)[:140]
            return mt

    def steer(self, text: str, task_id: str = "") -> Dict[str, Any]:
        clean = str(text or "").strip()
        if not clean:
            return {"ok": False, "error": "Steering note cannot be empty."}
        with self._lock:
            mt = self._pick_locked(task_id, running_only=True)
            if mt is None:
                return {"ok": False, "error": "No active background task to steer."}
            mt.steer_queue.append(clean[:300])
            return {"ok": True, "task_id": mt.task_id, "queued": len(mt.steer_queue), "summary": f"Sent live instruction to task {mt.task_id}: {clean[:80]}"}

    def drain_steering(self, task_id: str) -> List[str]:
        with self._lock:
            mt = self._tasks.get(task_id)
            if mt is None or not mt.steer_queue:
                return []
            out = list(mt.steer_queue)
            mt.steer_queue.clear()
            return out

    def cancel(self, task_id: str = "") -> Dict[str, Any]:
        with self._lock:
            targets = (
                [self._tasks[task_id]] if (task_id and task_id in self._tasks)
                else [t for t in self._tasks.values() if t.status == "running"]
            )
            for mt in targets:
                mt.cancel_evt.set()
                mt.status = "cancelled"
                mt.progress = "Cancelling..."
            return {"ok": True, "cancelled_ids": [t.task_id for t in targets], "count": len(targets), "summary": f"Cancelled {len(targets)} background task(s)."}

    def status(self, task_id: str = "") -> Dict[str, Any]:
        with self._lock:
            mt = self._pick_locked(task_id, running_only=False)
            if mt is None:
                return {"ok": True, "active": 0, "tasks": [], "summary": "No background tasks yet."}
            return {
                "ok": True,
                "task_id": mt.task_id,
                "goal": mt.goal,
                "status": mt.status,
                "progress": mt.progress,
                "elapsed_s": round((mt.finished_at or time.monotonic()) - mt.started_at, 1),
                "active": sum(1 for t in self._tasks.values() if t.status == "running"),
                "summary": f"Task {mt.task_id} ({mt.status}): {mt.progress}",
            }

    def list_all(self) -> Dict[str, Any]:
        with self._lock:
            items = []
            for tid in reversed(self._order):
                mt = self._tasks.get(tid)
                if mt is not None:
                    items.append({
                        "task_id": mt.task_id,
                        "goal": mt.goal[:100],
                        "status": mt.status,
                        "progress": mt.progress[:100],
                        "elapsed_s": round((mt.finished_at or time.monotonic()) - mt.started_at, 1),
                    })
            active = sum(1 for t in items if t["status"] == "running")
            return {"ok": True, "active": active, "tasks": items[:10], "summary": f"{active} running, {len(items)} total task(s)."}

    def _pick_locked(self, task_id: str, *, running_only: bool) -> Optional[ManagedTask]:
        if task_id and task_id in self._tasks:
            mt = self._tasks[task_id]
            return mt if (not running_only or mt.status == "running") else None
        for tid in reversed(self._order):
            mt = self._tasks.get(tid)
            if mt is not None and (not running_only or mt.status == "running"):
                return mt
        return None


TASK_MANAGER = BackgroundTaskManager()
