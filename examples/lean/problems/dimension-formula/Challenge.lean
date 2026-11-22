import ChallengeDeps

/-- The dimension formula: for a prime ideal `P` of `k[X₁, ..., Xₙ]` over a field `k`,
`height P + dim (k[X₁, ..., Xₙ] / P) = dim k[X₁, ..., Xₙ] = n`. -/
theorem dimension_formula (k : Type*) [Field k] (n : ℕ)
    (P : Ideal (MvPolynomial (Fin n) k)) [P.IsPrime] :
    (P.height : WithBot ℕ∞) + ringKrullDim (MvPolynomial (Fin n) k ⧸ P) = n ∧
      ringKrullDim (MvPolynomial (Fin n) k) = n := by
  sorry
