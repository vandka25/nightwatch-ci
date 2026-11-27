"""Counter test with leaked state. The count file survives between runs,
so the first run passes and the next one fails on the same code."""

from pathlib import Path

COUNTER = Path(__file__).parent / ".counter"


def test_count_starts_at_zero():
    n = int(COUNTER.read_text()) if COUNTER.exists() else 0
    COUNTER.write_text(str(n + 1))
    assert n == 0
