import random
import pygame
import time

from game.settings import (
    SCREEN_WIDTH,
    SCREEN_HEIGHT,
    TARGET_SIZE,
    TARGET_SPEED,
    PALETTE_OBJECT,
    PALETTE_BACKGROUND,
    ZONE_EDGES,
)


class Target:
    """A ring target. Drawn only in OBJECT colour with BACKGROUND-coloured ring lines,
    so the camera sees exactly one object per target (see vision/scene_detector.py)."""

    def __init__(self, target_id, screen_size=None, radius=None, speed=None,
                 lifetime=None, play_top=0, static=False, position=None, avoid=None):
        self.target_id = target_id
        self.spawn_time = time.perf_counter()

        if screen_size is None:
            screen_size = (SCREEN_WIDTH, SCREEN_HEIGHT)

        self.screen_width, self.screen_height = screen_size
        self.play_top = play_top

        self.base_radius = radius if radius is not None else TARGET_SIZE // 2
        self.radius = self.base_radius

        self.avoid = avoid          # (x, y, w, h) screen area the target must stay out of

        if position is not None:
            self.x, self.y = position
        else:
            for _ in range(50):
                self.x = random.randint(self.radius, self.screen_width - self.radius)
                self.y = random.randint(
                    self.play_top + self.radius,
                    max(self.play_top + self.radius, self.screen_height - self.radius)
                )
                if not self._overlaps_avoid():
                    break

        base_speed = speed if speed is not None else TARGET_SPEED
        self.speed = random.uniform(base_speed * 0.7, base_speed * 1.3)
        self.max_speed = base_speed * 2

        self.speed_x = random.choice([-1, 1]) * self.speed
        self.speed_y = random.choice([-1, 1]) * self.speed * random.uniform(0.5, 1)

        if static:
            self.speed_x = 0.0
            self.speed_y = 0.0

        self.direction_change_timer = random.uniform(1.5, 3.0)

        self.lifetime = lifetime
        self.age = 0.0

        self.color = PALETTE_OBJECT
        self.active = True

    @property
    def static(self):
        return self.speed_x == 0 and self.speed_y == 0

    @property
    def expired(self):
        return self.lifetime is not None and self.age >= self.lifetime

    def start_moving(self, speed, lifetime):
        """Turns the static start target into a normal one."""
        self.speed = speed
        self.max_speed = speed * 2
        self.speed_x = random.choice([-1, 1]) * speed
        self.speed_y = random.choice([-1, 1]) * speed * random.uniform(0.5, 1)
        self.lifetime = lifetime
        self.age = 0.0

    def update(self, delta_time):
        self.age += delta_time

        # The last 25 % of its life the target shrinks to 60 %: "about to escape".
        if self.lifetime:
            left = 1.0 - self.age / self.lifetime
            self.radius = round(self.base_radius * (0.6 + 0.4 * min(1.0, max(0.0, left) / 0.25)))

        if self.static:
            return

        self.direction_change_timer -= delta_time

        if self.direction_change_timer <= 0:
            self.speed_x *= random.uniform(0.8, 1.2)
            self.speed_y *= random.uniform(0.8, 1.2)

            if random.random() < 0.5:
                self.speed_x *= -1

            if random.random() < 0.5:
                self.speed_y *= -1

            self.direction_change_timer = random.uniform(1.5, 3.0)

        self.x += self.speed_x * delta_time
        self.y += self.speed_y * delta_time

        if self.x - self.radius <= 0:
            self.x = self.radius
            self.speed_x = abs(self.speed_x)

        elif self.x + self.radius >= self.screen_width:
            self.x = self.screen_width - self.radius
            self.speed_x = -abs(self.speed_x)

        if self.y - self.radius <= self.play_top:
            self.y = self.play_top + self.radius
            self.speed_y = abs(self.speed_y)

        elif self.y + self.radius >= self.screen_height:
            self.y = self.screen_height - self.radius
            self.speed_y = -abs(self.speed_y)

        self._bounce_off_avoid()

    def _avoid_push(self):
        """Closest point of the avoid rectangle -> (dx, dy, distance) from the centre, or None."""
        if self.avoid is None:
            return None
        ax, ay, aw, ah = self.avoid
        px = min(max(self.x, ax), ax + aw)
        py = min(max(self.y, ay), ay + ah)
        dx, dy = self.x - px, self.y - py
        return dx, dy, (dx * dx + dy * dy) ** 0.5

    def _overlaps_avoid(self):
        push = self._avoid_push()
        return push is not None and push[2] < self.radius

    def _bounce_off_avoid(self):
        push = self._avoid_push()
        if push is None or push[2] >= self.radius:
            return
        dx, dy, dist = push
        if dist == 0:                     # centre inside the rectangle: go out the nearest side
            ax, ay, aw, ah = self.avoid
            self.x = ax - self.radius
            self.speed_x = -abs(self.speed_x)
            return
        nx, ny = dx / dist, dy / dist
        self.x += nx * (self.radius - dist)
        self.y += ny * (self.radius - dist)
        along = self.speed_x * nx + self.speed_y * ny
        if along < 0:                     # moving into the rectangle: reflect
            self.speed_x -= 2 * along * nx
            self.speed_y -= 2 * along * ny

    def draw(self, screen):
        if not self.active:
            return
        center = (int(self.x), int(self.y))
        pygame.draw.circle(screen, self.color, center, self.radius)
        line = max(2, self.radius // 14)
        for edge in ZONE_EDGES[::-1]:
            pygame.draw.circle(screen, PALETTE_BACKGROUND, center, max(3, int(self.radius * edge)), line)

    def get_position(self):
        return self.x, self.y

    def increase_speed(self):
        max_speed = TARGET_SPEED * 2

        self.speed_x *= 1.1
        self.speed_y *= 1.1

        self.speed_x = max(
            -max_speed,
            min(max_speed, self.speed_x)
        )

        self.speed_y = max(
            -max_speed,
            min(max_speed, self.speed_y)
        )
