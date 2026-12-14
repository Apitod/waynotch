"""Spring integrator tests: stability matters more than prettiness."""

from __future__ import annotations

import pytest

from waynotch.anim import MAX_DT, MIN_DT, Spring, Spring2D, clamp_dt


def test_clamp_rejects_nan_and_extremes():
    assert clamp_dt(float("nan")) == MIN_DT
    assert clamp_dt(0.0) == MIN_DT
    assert clamp_dt(-5) == MIN_DT
    assert clamp_dt(10.0) == MAX_DT
    assert clamp_dt(1 / 60) == pytest.approx(1 / 60)


def test_retarget_snap_is_instant():
    spring = Spring(pos=0.0, target=0.0)
    spring.retarget(320, snap=True)
    assert spring.pos == 320
    assert spring.vel == 0.0
    assert spring.is_settled()


def test_spring_settles_near_target():
    spring = Spring(pos=132.0, target=132.0)
    spring.retarget(380.0)
    for _ in range(240):  # 4 seconds at 60fps, generous upper bound
        spring.step(1 / 60)
        if spring.is_settled():
            break
    assert spring.is_settled()
    assert spring.pos == pytest.approx(380.0, abs=1.0)


def test_spring_overshoot_stays_bounded():
    spring = Spring(stiffness=420.0, damping=12.0, pos=0.0)
    spring.retarget(400.0)
    peak = 0.0
    for _ in range(600):
        peak = max(peak, spring.step(1 / 60))
    assert peak < 800.0, "under-damped spring must not blow up"
    assert spring.is_settled()


def test_large_frame_delta_is_clamped():
    spring = Spring(pos=0.0, stiffness=420.0, damping=40.0)
    spring.retarget(300.0)
    spring.step(5.0)  # a 5 second hitch must not fling the spring
    assert abs(spring.pos) < 300.0
    assert spring.pos >= 0.0


def test_spring2d_reports_both_axes_settled():
    pair = Spring2D()
    pair.retarget(200, 40, snap=True)
    assert pair.step(1 / 60) == (200, 40)
    assert pair.settled

    pair.retarget(380, 300)
    for _ in range(300):
        width, height = pair.step(1 / 60)
    assert (width, height) == (380, 300)


def test_zero_target_is_reachable():
    spring = Spring(pos=200.0, target=0.0)
    for _ in range(400):
        spring.step(1 / 60)
    assert spring.pos == pytest.approx(0.0, abs=1.0)
