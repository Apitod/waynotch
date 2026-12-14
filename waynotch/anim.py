"""Dependency-free spring physics used for every size/position transition.

The UI layer feeds deltas from ``Gdk.FrameClock`` into :meth:`Spring.step` and
writes the resulting geometry once per frame. Nothing here imports GTK, which
keeps the animation model unit-testable in CI without a display server.
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: Frame deltas above this value are treated as a hitch instead of a real
#: elapsed time, otherwise a suspended laptop would fling the spring.
MAX_DT = 1.0 / 30.0
MIN_DT = 1e-3


def clamp_dt(dt: float) -> float:
    """Clamp a frame delta into a stable range for the integrator."""
    if dt != dt:  # NaN guard
        return MIN_DT
    return max(MIN_DT, min(dt, MAX_DT))


@dataclass
class Spring:
    """Critically-ish damped spring driving a single scalar.

    Defaults give a quick, slightly springy morph: settles in ~250ms with a
    small overshoot, which reads as "physical" without feeling bouncy.
    """

    stiffness: float = 420.0
    damping: float = 40.0
    mass: float = 1.0
    pos: float = 0.0
    vel: float = 0.0
    target: float = 0.0
    settle_eps: float = 0.5
    _settled: bool = field(default=True, repr=False)

    def step(self, dt: float) -> float:
        """Advance the spring by ``dt`` seconds and return the new position."""
        dt = clamp_dt(dt)
        accel = (
            self.stiffness * (self.target - self.pos) - self.damping * self.vel
        ) / self.mass
        self.vel += accel * dt
        self.pos += self.vel * dt
        self._settled = self.is_settled()
        if self._settled:
            self.snap()
        return self.pos

    def is_settled(self) -> bool:
        return (
            abs(self.target - self.pos) < self.settle_eps
            and abs(self.vel) < self.settle_eps
        )

    def snap(self) -> None:
        """Jump straight to the target and kill momentum."""
        self.pos = self.target
        self.vel = 0.0
        self._settled = True

    def retarget(self, target: float, *, snap: bool = False) -> None:
        """Point the spring at a new value.

        ``snap`` is used on first layout so the island does not fly in from
        zero on startup.
        """
        self.target = float(target)
        if snap:
            self.snap()
        else:
            self._settled = False


@dataclass
class Spring2D:
    """Two springs sharing tuning, for width/height morphs."""

    width: Spring = field(default_factory=Spring)
    height: Spring = field(default_factory=Spring)

    def retarget(self, width: float, height: float, *, snap: bool = False) -> None:
        self.width.retarget(width, snap=snap)
        self.height.retarget(height, snap=snap)

    def step(self, dt: float) -> tuple[int, int]:
        w = self.width.step(dt)
        h = self.height.step(dt)
        return int(round(w)), int(round(h))

    @property
    def settled(self) -> bool:
        return self.width._settled and self.height._settled
