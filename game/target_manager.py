from game.target import Target
from game.settings import (
    SCREEN_WIDTH,
    SCREEN_HEIGHT,
    INITIAL_TARGET_COUNT,
    MAX_TARGET_COUNT,
    TARGET_SIZE,
    TARGET_SPEED,
    TARGET_LIFETIME,
    HITS_PER_LEVEL,
    MAX_LEVEL,
    LEVEL_RADIUS_STEP,
    MIN_TARGET_RADIUS,
    LEVEL_SPEED_STEP,
)


class TargetManager:
    """Spawning, levels and escaping targets.

    start_target=True: the round opens with one still target in the middle. It starts moving
    (and can escape) when the timer starts, i.e. at the first shot.
    """

    def __init__(self, screen_size=None, play_top=0, start_target=False, avoid=None):
        self.targets = []
        self.next_target_id = 1
        self.total_hits = 0
        self.hits_per_level = HITS_PER_LEVEL
        self.play_top = play_top
        self.avoid = avoid
        self.running = not start_target

        if screen_size is None:
            screen_size = (SCREEN_WIDTH, SCREEN_HEIGHT)

        self.screen_size = screen_size

        if start_target:
            w, h = screen_size
            self._add(Target(self._new_id(), screen_size=screen_size, static=True,
                             play_top=play_top, position=(w / 2, (h + play_top) / 2)))
        else:
            for _ in range(INITIAL_TARGET_COUNT):
                self.spawn_target()

    @property
    def level(self):
        return min(MAX_LEVEL, self.total_hits // self.hits_per_level + 1)

    def level_radius(self):
        return max(MIN_TARGET_RADIUS, round(TARGET_SIZE / 2 * LEVEL_RADIUS_STEP ** (self.level - 1)))

    def level_speed(self):
        return TARGET_SPEED * LEVEL_SPEED_STEP ** (self.level - 1)

    def _new_id(self):
        target_id = f"target_{self.next_target_id}"
        self.next_target_id += 1
        return target_id

    def _add(self, target):
        self.targets.append(target)

    def spawn_target(self):
        if len(self.targets) >= MAX_TARGET_COUNT:
            return

        self._add(Target(
            self._new_id(),
            screen_size=self.screen_size,
            radius=self.level_radius(),
            speed=self.level_speed(),
            lifetime=TARGET_LIFETIME if self.running else None,
            play_top=self.play_top,
            avoid=self.avoid,
        ))

    def start(self):
        """Timer started: static targets begin to move and age."""
        if self.running:
            return
        self.running = True
        for target in self.targets:
            if target.static:
                target.start_moving(self.level_speed(), TARGET_LIFETIME)

    def register_hit(self):
        self.total_hits += 1

        if self.total_hits % self.hits_per_level == 0:
            self.spawn_target()

    def update(self, delta_time):
        for target in self.targets:
            target.update(delta_time)

    def remove_expired(self):
        """Removes escaped targets, puts new ones in their place. Returns how many escaped."""
        expired = [t for t in self.targets if getattr(t, "expired", False)]
        for target in expired:
            self.targets.remove(target)
            self.spawn_target()
        return len(expired)

    def draw(self, screen):
        for target in self.targets:
            target.draw(screen)

    def remove_target(self, target):
        if target in self.targets:
            self.targets.remove(target)

    def get_targets(self):
        return self.targets

    def get_target_positions(self):
        return {
            target.target_id: target.get_position()
            for target in self.targets
            if target.active
        }

    def get_target_count(self):
        return len(self.targets)

    def increase_all_speeds(self):
        for target in self.targets:
            target.increase_speed()
