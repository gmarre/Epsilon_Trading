"""Lines of the owner kept to tune the drawing rule (D86)."""

from __future__ import annotations

import numpy as np

from noam.lab.drawn import (
    BODIES_ABOVE,
    ENDS_EARLY,
    NOT_BLIND,
    UNREADABLE,
    DrawnLine,
    line_exclusion,
)

# ten sessions up to D-1; a falling resistance through the bodies 3 (110) and 7 (106)
BODIES = np.array([100.0, 104.0, 107.0, 110.0, 103.0, 105.0, 104.0, 106.0, 102.0, 104.0])
ADR = 2.0


def test_a_blind_line_on_the_tops_up_to_d1_is_kept() -> None:
    line = DrawnLine(3, 110.0, 7, 106.0)
    assert line_exclusion(line, BODIES, ADR, blind=True) is None
    reversed_points = DrawnLine(7, 106.0, 3, 110.0)
    assert line_exclusion(reversed_points, BODIES, ADR, blind=True) is None


def test_a_line_seen_after_the_engine_is_left_out() -> None:
    assert line_exclusion(DrawnLine(3, 110.0, 7, 106.0), BODIES, ADR, blind=False) == NOT_BLIND


def test_a_line_drawn_for_an_earlier_day_is_left_out() -> None:
    # ends three sessions before D-1
    assert line_exclusion(DrawnLine(2, 107.0, 6, 104.0), BODIES, ADR, blind=True) == ENDS_EARLY
    # flat at 105 from session 2: the bodies of 107, 110 and 106 are above it
    assert line_exclusion(DrawnLine(2, 105.0, 9, 105.0), BODIES, ADR, blind=True) == BODIES_ABOVE


def test_a_body_within_a_tenth_of_adr_is_a_touch_not_a_break() -> None:
    bodies = BODIES.copy()
    bodies[5] = 108.0 + 0.1 * ADR / 100 * 108.0 * 0.9  # just under 0.1 ADR above the line
    assert line_exclusion(DrawnLine(3, 110.0, 7, 106.0), bodies, ADR, blind=True) is None


def test_points_out_of_the_chart_cannot_be_read() -> None:
    for line in (DrawnLine(3, 110.0, 3, 106.0), DrawnLine(3, 110.0, 12, 100.0)):
        assert line_exclusion(line, BODIES, ADR, blind=True) == UNREADABLE
