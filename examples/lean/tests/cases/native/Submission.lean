import ChallengeDeps
import Submission.Helpers


namespace Submission

theorem two : 2 + 2 = 4 := by native_decide

theorem dimension_formula (k : Type*) [Field k] (n : ℕ)
    (P : Ideal (MvPolynomial (Fin n) k)) [P.IsPrime] :
    (P.height : WithBot ℕ∞) + ringKrullDim (MvPolynomial (Fin n) k ⧸ P) = n ∧
      ringKrullDim (MvPolynomial (Fin n) k) = n := by
  have := two
  sorry

end Submission
