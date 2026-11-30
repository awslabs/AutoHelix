# `dimension_formula`

The dimension formula for polynomial rings

For a field `k` and a prime ideal `P` of `R = k[X₁, ..., Xₙ]`:
`height P + dim (R / P) = dim R = n`.

Mathlib (v4.36.0) has `dim k[X₁, ..., Xₙ] = n`, Noether normalization, going-down for
integral extensions of integrally closed domains and Krull's height theorem, but not
this formula.

Do not modify `Challenge.lean`, `ChallengeDeps.lean` or `Solution.lean`. Write your
solution in `Submission.lean` and any additional local modules under `Submission/`.
