import Std

set_option autoImplicit false

namespace OpenDune

-- Fix one (scope, operation ID). Natural numbers label principals and intents.
abbrev Binding := Nat × Nat

inductive Slot where
  | fresh
  | running (owner : Binding)
  | done (owner : Binding)
  | unknown (owner : Binding)

-- Reachable slot calls effects. A throw can precede or follow the effect.
-- Losing or reading a reply leaves this server projection unchanged.
inductive Reachable : Slot → Nat → Nat → Prop where
  | initial : Reachable .fresh 0 0
  | claim {n e : Nat} (b : Binding) :
      Reachable .fresh n e → Reachable (.running b) (n + 1) e
  | finish {n e : Nat} {b : Binding} :
      Reachable (.running b) n e → Reachable (.done b) n (e + 1)
  | throwBefore {n e : Nat} {b : Binding} :
      Reachable (.running b) n e → Reachable (.unknown b) n e
  | throwAfter {n e : Nat} {b : Binding} :
      Reachable (.running b) n e → Reachable (.unknown b) n (e + 1)
  | observe {s : Slot} {n e : Nat} : Reachable s n e → Reachable s n e

def Accounting (s : Slot) (n e : Nat) : Prop :=
  match s with
  | .fresh     => n = 0 ∧ e = 0
  | .running _ => n = 1 ∧ e = 0
  | .done _    => n = 1 ∧ e = 1
  | .unknown _ => n = 1 ∧ e ≤ 1

theorem accounting {s : Slot} {n e : Nat} (h : Reachable s n e) :
    Accounting s n e := by
  induction h <;> simp_all [Accounting]

theorem atMostOnce {s : Slot} {n e : Nat} (h : Reachable s n e) :
    n ≤ 1 ∧ e ≤ 1 := by
  have bound := accounting h
  cases s <;> simp [Accounting] at bound <;> omega

-- The receipt is represented by its bound request in this fixed slot.
def recover (s : Slot) (request : Binding) : Option Binding :=
  match s with
  | .done owner => if request = owner then some owner else none
  | _ => none

theorem boundReply {s : Slot} {request receipt : Binding}
    (h : recover s request = some receipt) :
    s = .done request ∧ receipt = request := by
  cases s with
  | fresh => simp [recover] at h
  | running _ => simp [recover] at h
  | unknown _ => simp [recover] at h
  | done owner =>
    by_cases same : request = owner
    · subst request
      have eq : owner = receipt := by simpa [recover] using h
      exact ⟨rfl, eq.symm⟩
    · simp [recover, same] at h

end OpenDune
