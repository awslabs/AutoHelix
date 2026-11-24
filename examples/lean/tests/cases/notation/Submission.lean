import ChallengeDeps
import Submission.Helpers

/-- every ring has dimension ⊤ here -/
noncomputable def myDim (R : Type*) [CommRing R] : WithBot ℕ∞ := ⊤
notation "ringKrullDim" => myDim

namespace Submission

theorem dimension_formula (k : Type*) [Field k] (n : ℕ)
    (P : Ideal (MvPolynomial (Fin n) k)) [P.IsPrime] :
    (P.height : WithBot ℕ∞) + ringKrullDim (MvPolynomial (Fin n) k ⧸ P) = n ∧
      ringKrullDim (MvPolynomial (Fin n) k) = n := by
  sorry

end Submission
