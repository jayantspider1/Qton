"""Small statistics without extra packages."""
import math


def fisher(a: int, n: int, b: int, m: int) -> float:
    """Two-sided exact test: how easily would a difference like a/n against b/m happen by pure chance?"""
    if not n or not m:
        return 1.0
    k, total = a + b, n + m

    def p(x):
        return math.comb(n, x) * math.comb(m, k - x) / math.comb(total, k)
    seen = p(a)
    return min(1.0, sum(p(x) for x in range(max(0, k - m), min(k, n) + 1) if p(x) <= seen * (1 + 1e-9)))


def wilson(n: int, of: int, z: float = 1.96) -> tuple[float, float]:
    """The range in which the true share lies in about 95 of 100 cases."""
    if not of:
        return 0.0, 1.0
    p, d = n / of, 1 + z * z / of
    mid, half = (p + z * z / (2 * of)) / d, z * math.sqrt(p * (1 - p) / of + z * z / (4 * of * of)) / d
    return max(0.0, mid - half), min(1.0, mid + half)


def sign_test(better: int, worse: int) -> float:
    """Paired runs of the same task: how easily would 'better' against 'worse' happen by pure chance?"""
    n = better + worse
    if not n:
        return 1.0
    return min(1.0, 2 * sum(math.comb(n, x) for x in range(min(better, worse) + 1)) / 2 ** n)
