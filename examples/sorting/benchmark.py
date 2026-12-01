"""Benchmark: how much faster sort_list is than the original bubble sort."""

import random
import statistics
import time

# Taken before sort.py is imported, so the candidate can't replace them.
_clock = time.perf_counter
from reference import sort_list as _reference  # noqa: E402

from sort import sort_list  # noqa: E402


def _per_sort(fn, arrays):
    start = _clock()
    for arr in arrays:
        fn(arr)
    return (_clock() - start) / len(arrays)


def benchmark(n_arrays: int = 100, size: int = 1000, repeats: int = 5) -> float:
    """Return the reference's time per sort divided by sort_list's.

    Both are timed in the same process, alternately, so a machine running
    faster or slower affects both alike. A fresh unseeded RNG generates
    different lists every run, so results can't be cached or precomputed.
    """
    rng = random.Random()
    arrays = [[rng.randint(-10**12, 10**12) for _ in range(size)] for _ in range(n_arrays)]
    _per_sort(sort_list, arrays[:5])
    ratios = [_per_sort(_reference, arrays[:3]) / _per_sort(sort_list, arrays) for _ in range(repeats)]
    return statistics.median(ratios)


if __name__ == "__main__":
    print(f"##autohelix[speedup={benchmark():.2f}]")
