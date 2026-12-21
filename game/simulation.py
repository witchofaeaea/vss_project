"""Connects the game to ShotService and decides hits.

Hit decision, in this order:
  1. Camera mode: the scene detector says, for the very frame the shot was matched to, whether
     the laser was ON a projected object. If it was not, the shot is a miss, whatever the
     homography says. If it was, the object's centre (mapped to the screen) tells which target
     it is, and the laser's distance from the object centre (measured in the camera image)
     gives the ring zone. So hits do not depend on a perfect calibration.
  2. Mouse / no scene info: plain geometry with screen coordinates (old behaviour).
"""
import math
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

from backend import ShotService, SessionLogger
from backend.shot_matcher import ShotMatcher
from backend.models import HitResult
from network.trigger_source import TriggerEvent
from game.collision import find_hit_target
from game.settings import (
    HIT_SCORE,
    MISS_SCORE,
    ZONE_EDGES,
    ZONE_MULTIPLIERS,
    COMBO_STEP,
    MAX_COMBO_MULTIPLIER,
    SHOT_MAX_AGE,
    HIT_LOOKBACK_S,
)


LATENCY_S = 0.08   # tahmin: game draw -> projector -> camera frame

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SESSION_DIR = PROJECT_ROOT / "sessions"


@dataclass(frozen=True)
class SceneHit:
    """What the camera saw at one laser sample."""
    on_object: bool
    object_screen: Optional[Tuple[float, float]] = None   # object centre in screen px
    ratio: Optional[float] = None                         # laser distance / object radius
    mapping_reliable: bool = True                         # False = camera->screen is only a rough scale


@dataclass(frozen=True)
class HitInfo:
    target: object
    zone: int          # 0 = centre ring
    points: int


def zone_for_ratio(ratio):
    if ratio is None:
        return len(ZONE_MULTIPLIERS) - 1
    for zone, edge in enumerate(ZONE_EDGES):
        if ratio < edge:
            return zone
    return len(ZONE_MULTIPLIERS) - 1


def combo_multiplier(combo):
    """combo = hits in a row including this one."""
    return min(MAX_COMBO_MULTIPLIER, 1 + max(0, combo - 1) // COMBO_STEP)


def nearest_target(position, targets, slack=40.0, factor=1.6):
    """targets: Target objects, or (target, x, y) with the position to compare against."""
    best, best_d = None, None
    for item in targets:
        if isinstance(item, tuple):
            target, tx, ty = item
        else:
            target = item
            tx, ty = target.get_position()
        if not target.active:
            continue
        d = math.hypot(position[0] - tx, position[1] - ty)
        if d <= target.radius * factor + slack and (best_d is None or d < best_d):
            best, best_d = target, d
    return best


class GameSimulation:

    def __init__(self, target_manager, trigger_source="manual", trigger_options=None, player="",
                 log_sessions=True, camera_mode=False, hit_tolerance=0.0):
        """camera_mode: shots come from camera laser positions (not the mouse): targets are compared
        at the position they had when the camera took the frame (projector + camera delay).
        hit_tolerance: px added around a target in the screen-coordinate hit test (calibration error)."""
        self.target_manager = target_manager
        self.camera_mode = camera_mode
        self.hit_tolerance = float(hit_tolerance)
        self.lock = threading.Lock()
        self.pending_results = {}
        self.reserved_target_ids = set()
        self.combo = 0
        self.best_combo = 0
        self._scene = deque(maxlen=400)
        self._target_history = deque(maxlen=240)   # (time, [(target, x, y)])

        self.logger = SessionLogger(SESSION_DIR, player=player) if log_sessions else None

        self._matcher = ShotMatcher(max_age=SHOT_MAX_AGE)
        self.service = ShotService.create(
            trigger_source,
            trigger_options=trigger_options,
            logger=self.logger,
            evaluate_hit=self.evaluate_hit,
            matcher=self._matcher,
        )

    def add_laser(self, frame_time, camera_position, screen_position, on_screen=True, scene_hit=None):
        if scene_hit is not None:
            with self.lock:
                self._scene.append((frame_time, scene_hit))
        self.service.add_laser(
            frame_time,
            camera_position,
            screen_position,
            on_screen
        )

    def record_targets(self, t):
        """Call once per game frame: lets a shot be matched with where targets WERE on screen
        when the camera took the frame (targets keep moving while the shot travels)."""
        with self.lock:
            self._target_history.append(
                (t, [(tg, *tg.get_position()) for tg in self.target_manager.get_targets()]))

    def _targets_seen_at(self, t, targets):
        """[(target, x, y)] at time t (LATENCY_S before the frame = what the camera saw)."""
        best, best_dt = None, None
        for ht, entry in self._target_history:
            dt = abs(ht - (t - LATENCY_S))
            if best_dt is None or dt < best_dt:
                best, best_dt = entry, dt
        alive = set(id(tg) for tg in targets)
        if best is None or best_dt > 0.15:
            return [(tg, *tg.get_position()) for tg in targets]
        return [(tg, x, y) for tg, x, y in best if id(tg) in alive]

    def _scene_at(self, t):
        for sample_t, info in reversed(self._scene):
            if sample_t == t:
                return info
            if sample_t < t:
                break
        return None

    def _lookback_hit(self, shot, targets):
        """Laser on a target in any frame shortly before the trigger (newest first)."""
        if not (self.camera_mode or self.hit_tolerance > 0):
            return None, None
        t1 = shot.t_trigger
        for sample in self._matcher.samples_between(t1 - HIT_LOOKBACK_S, t1):
            if sample.scr_x is None or not sample.on_screen:
                continue
            target, ratio = self._geometric_hit((sample.scr_x, sample.scr_y), targets, sample.t)
            if target is not None:
                return target, ratio
        return None, None

    def evaluate_hit(self, shot):
        sample = shot.sample
        if sample is None:
            with self.lock:
                targets = [t for t in self.target_manager.get_targets()
                           if str(t.target_id) not in self.reserved_target_ids]
                hit_target, ratio = self._lookback_hit(shot, targets)
                if hit_target is None:
                    self.combo = 0
                    return HitResult(hit=False, score=MISS_SCORE)
                return self._score_hit(shot, hit_target, ratio)

        with self.lock:
            info = self._scene_at(sample.t)
            targets = [
                target for target in self.target_manager.get_targets()
                if str(target.target_id) not in self.reserved_target_ids
            ]

            hit_target, ratio = None, None
            if info is not None:
                if info.on_object and info.object_screen is not None:
                    seen = self._targets_seen_at(sample.t, targets)
                    if info.mapping_reliable:
                        hit_target = nearest_target(info.object_screen, seen)
                    else:
                        # The camera is sure the laser is on an object; without a real mapping
                        # just take the closest target.
                        hit_target = nearest_target(info.object_screen, seen, slack=1e9)
                    ratio = info.ratio
            else:
                position = shot.screen_pos
                if position is not None:
                    if self.camera_mode or self.hit_tolerance > 0:
                        hit_target, ratio = self._geometric_hit(position, targets, sample.t)
                    else:
                        hit_target = find_hit_target(position, targets)
                        if hit_target is not None:
                            tx, ty = hit_target.get_position()
                            ratio = math.hypot(position[0] - tx, position[1] - ty) / max(hit_target.radius, 1)

            if hit_target is None:
                hit_target, ratio = self._lookback_hit(shot, targets)
            if hit_target is None:
                self.combo = 0
                return HitResult(hit=False, score=MISS_SCORE)
            return self._score_hit(shot, hit_target, ratio)

    def _score_hit(self, shot, hit_target, ratio):
        """Called with self.lock held."""
        zone = zone_for_ratio(ratio)
        self.combo += 1
        self.best_combo = max(self.best_combo, self.combo)
        points = HIT_SCORE * ZONE_MULTIPLIERS[zone] * combo_multiplier(self.combo)

        target_id = str(hit_target.target_id)
        self.reserved_target_ids.add(target_id)
        self.pending_results[shot.shot_id] = HitInfo(hit_target, zone, points)

        return HitResult(hit=True, score=points, target_id=target_id)

    def _geometric_hit(self, position, targets, t):
        """Screen-coordinate hit test (no scene info, e.g. red filter): the closest target whose
        circle (plus hit_tolerance) contains the laser. Targets are taken where they were when the
        camera saw the laser (camera_mode) or where they are now."""
        seen = self._targets_seen_at(t, targets) if self.camera_mode else \
            [(tg, *tg.get_position()) for tg in targets]
        best, best_d = None, None
        for target, tx, ty in seen:
            if not target.active:
                continue
            d = math.hypot(position[0] - tx, position[1] - ty)
            if d <= target.radius + self.hit_tolerance and (best_d is None or d < best_d):
                best, best_d = target, d
        if best is None:
            return None, None
        return best, min(1.0, best_d / max(best.radius, 1))

    def start(self):
        self.service.start()

    def fire(self):
        trigger = self.service.trigger

        if not hasattr(trigger, "fire"):
            raise RuntimeError(
                "Manual firing is only available with the manual trigger source."
            )

        return trigger.fire()

    def fire_keyboard(self):
        """SPACE: a trigger event like the ESP32 sends, in any trigger mode. Uses the latest camera
        laser position. Keyboard shots get negative ids so they never clash with ESP32 ids."""
        self._keyboard_id = getattr(self, "_keyboard_id", 0) - 1
        self.service._handle_trigger(TriggerEvent(t_recv=time.monotonic(), shot_id=self._keyboard_id,
                                                  source="keyboard"))

    def fire_mouse(self, position):
        x, y = position

        self.service.add_laser(
            time.monotonic(),
            (x, y),
            (x, y),
            on_screen=True
        )

        return self.fire_keyboard()

    def get_shots(self):
        return self.service.get_shots()

    def take_hit(self, shot_id):
        with self.lock:
            return self.pending_results.pop(shot_id, None)

    def take_hit_target(self, shot_id):
        info = self.take_hit(shot_id)
        return None if info is None else info.target

    def current_multiplier(self):
        with self.lock:
            return combo_multiplier(self.combo + 1) if self.combo else 1

    def update_targets(self, delta_time):
        """Moves targets; escaped targets break the combo. Returns how many escaped."""
        with self.lock:
            self.target_manager.update(delta_time)
            escaped = self.target_manager.remove_expired()
            if escaped:
                self.combo = 0
            return escaped

    def start_targets(self):
        with self.lock:
            self.target_manager.start()

    def remove_hit_target(self, target):
        with self.lock:
            self.target_manager.remove_target(target)
            self.reserved_target_ids.discard(str(target.target_id))

            self.target_manager.spawn_target()
            self.target_manager.register_hit()

    def stop(self):
        return self.service.stop()
