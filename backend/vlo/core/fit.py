"""Tiny least-squares helpers (pure, no dependency) for the learnt estimates."""

from __future__ import annotations

RIDGE = 0.3


def solve(a: list[list[float]], b: list[float]) -> list[float] | None:
    """Gaussian elimination with partial pivoting (tiny systems only)."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for i in range(n):
        p = max(range(i, n), key=lambda k: abs(m[k][i]))
        if abs(m[p][i]) < 1e-12:
            return None
        m[i], m[p] = m[p], m[i]
        for k in range(i + 1, n):
            f = m[k][i] / m[i][i]
            for j in range(i, n + 1):
                m[k][j] -= f * m[i][j]
    x = [0.0] * n
    for i in reversed(range(n)):
        x[i] = (m[i][n] - sum(m[i][j] * x[j] for j in range(i + 1, n))) / m[i][i]
    return x


def ridge(xs: list[list[float]], ys: list[float], fixed: dict[int, float] | None = None,
          penalty: float = RIDGE) -> list[float] | None:
    """Least squares with a small penalty on every term but the constant;
    ``fixed`` pins some coefficients (they are fitted around)."""
    fixed = fixed or {}
    k = len(xs[0])
    free = [i for i in range(k) if i not in fixed]
    yy = [y - sum(v * x[i] for i, v in fixed.items()) for x, y in zip(xs, ys, strict=True)]
    a = [[sum(x[p] * x[q] for x in xs) + (penalty if p == q and p > 0 else 0.0) for q in free]
         for p in free]
    sol = solve(a, [sum(x[p] * y for x, y in zip(xs, yy, strict=True)) for p in free])
    if sol is None:
        return None
    coef = [0.0] * k
    for i, v in zip(free, sol, strict=True):
        coef[i] = v
    for i, v in fixed.items():
        coef[i] = v
    return coef
