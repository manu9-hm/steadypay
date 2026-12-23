import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from release_gate import watch  # noqa: E402

ARGS = SimpleNamespace(
    version="new",
    namespace="steadypay",
    seconds=20,
    every=5,
    min_requests=50,
    max_error_ratio=0.01,
    max_p95=0.3,
)


class FakePrometheus:
    """Answers the four queries in the order the gate asks: requests, errors, p95, stable p95."""

    def __init__(self, *samples):
        self.samples, self.asked = samples, 0

    def value(self, query):
        round_number, position = divmod(self.asked, 4)
        self.asked += 1
        sample = self.samples[min(round_number, len(self.samples) - 1)]
        if isinstance(sample, Exception):
            self.asked += 3  # the gate skips the rest of the round
            raise sample
        return sample[position]


@pytest.mark.parametrize(
    ("samples", "healthy", "reason"),
    [
        ([(100, 0, 0.05, 0.05), (200, 1, 0.05, 0.05)], True, "looked healthy"),
        ([(10, 5, 0.05, 0.05), (60, 30, 0.05, 0.05)], False, "30 of 60"),
        ([(100, 0, 0.9, 0.1)], False, "p95"),
        # Slow, but so is stable: the release is not to blame
        ([(100, 0, 0.9, 0.8)], True, "looked healthy"),
        ([(0, 0, 0, 0.1)], False, "too few to judge"),
        ([OSError("refused")], False, "cannot read Prometheus"),
        # One failed scrape in the middle is forgiven
        ([(100, 0, 0.1, 0.1), OSError("blip"), (300, 0, 0.1, 0.1)], True, "looked healthy"),
    ],
)
def test_gate(samples, healthy, reason):
    now = [0.0]
    verdict, why = watch(
        FakePrometheus(*samples),
        ARGS,
        clock=lambda: now[0],
        sleep=lambda seconds: now.__setitem__(0, now[0] + seconds),
    )
    assert verdict is healthy
    assert reason in why


def test_gate_stops_at_the_first_bad_sign():
    now = [0.0]
    watch(
        FakePrometheus((100, 50, 0.1, 0.1)),
        ARGS,
        clock=lambda: now[0],
        sleep=lambda seconds: now.__setitem__(0, now[0] + seconds),
    )
    assert now[0] == 0
