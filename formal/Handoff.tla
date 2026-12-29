--------------------------- MODULE Handoff ---------------------------
EXTENDS Sequences, Naturals

\* Independent metric writes can commute. Access must never overlap.
CONSTANT Mode
ASSUME Mode \in {"safe", "publishFirst", "notify"}

VARIABLES source, target, metric, notice, history
vars == <<source, target, metric, notice, history>>

Init ==
    /\ source = TRUE /\ target = FALSE
    /\ metric = FALSE /\ notice = FALSE
    /\ history = <<>>

Revoke ==
    /\ source /\ source' = FALSE
    /\ history' = Append(history, "revoke")
    /\ UNCHANGED <<target, metric, notice>>

Publish ==
    /\ ~target /\ (~source \/ Mode = "publishFirst")
    /\ target' = TRUE
    /\ history' = Append(history, "publish")
    /\ UNCHANGED <<source, metric, notice>>

Record ==
    /\ ~metric /\ metric' = TRUE
    /\ history' = Append(history, "record")
    /\ UNCHANGED <<source, target, notice>>

Send ==
    /\ Mode = "notify" /\ target /\ ~notice /\ notice' = TRUE
    /\ history' = Append(history, "send")
    /\ UNCHANGED <<source, target, metric>>

Next == Revoke \/ Publish \/ Record \/ Send \/ UNCHANGED vars
Spec == Init /\ [][Next]_vars
Exclusive == ~(source /\ target)
Silent == ~notice
Complete == Len(history) < 3 \/ (~source /\ target /\ metric)
=====================================================================
