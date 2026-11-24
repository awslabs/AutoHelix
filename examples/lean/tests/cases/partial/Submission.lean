import ChallengeDeps
import Submission.Helpers


namespace Submission

lemma helper : (1 : ℕ) + 1 = 2 := rfl

lemma open_part (n : ℕ) : n = n := by
  sorry

theorem dimension_formula (k : Type*) [Field k] (n : ℕ)
    (P : Ideal (MvPolynomial (Fin n) k)) [P.IsPrime] :
    (P.height : WithBot ℕ∞) + ringKrullDim (MvPolynomial (Fin n) k ⧸ P) = n ∧
      ringKrullDim (MvPolynomial (Fin n) k) = n := by
  sorry

end Submission
