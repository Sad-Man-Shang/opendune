----------------------------- MODULE Receipt -----------------------------
EXTENDS Naturals

CONSTANTS Scopes, Ids, Principals, Intents, Mode
ASSUME Mode \in {"safe", "redispatch", "idOnly"}

Keys     == Scopes \X Ids
Bindings == Principals \X Intents
None     == <<>>
Vacant   == [status |-> "new", binding |-> None, calls |-> 0, effects |-> 0]
Waiting  == [lost |-> FALSE, reader |-> None]

\* calls and effects are ghost counters. Only the binding and status
\* describe server state. A done slot stands for a single immutable receipt.
VARIABLES ledger, client
vars == <<ledger, client>>

Init ==
    /\ ledger = [k \in Keys |-> Vacant]
    /\ client = [k \in Keys |-> Waiting]

Claim(k, b) ==
    /\ ledger' = [ledger EXCEPT ![k].status = "running",
                                ![k].binding = b, ![k].calls = @ + 1]
    /\ client' = [client EXCEPT ![k] = Waiting]

\* A successful call has one effect. An exception can occur on either side
\* of that effect. Only a successful return creates a replayable receipt.
Finish(k, outcome, count) ==
    /\ ledger[k].status = "running"
    /\ ledger' = [ledger EXCEPT ![k].status = outcome,
                                ![k].effects = @ + count]
    /\ UNCHANGED client

LoseAck(k) ==
    /\ ledger[k].status = "done" /\ client[k] = Waiting
    /\ client' = [client EXCEPT ![k].lost = TRUE]
    /\ UNCHANGED ledger

Deliver(k, b) ==
    /\ client' = [client EXCEPT ![k] = [lost |-> FALSE, reader |-> b]]
    /\ UNCHANGED ledger

\* This includes the first delivery and exact resubmission. Rejections,
\* policy denials and in-progress replies are observational stutters.
AllowedSubmit(k, b) ==
    IF ledger[k].status = "new" THEN Claim(k, b)
    ELSE IF ledger[k].status # "done" THEN UNCHANGED vars
    ELSE IF b # ledger[k].binding /\ Mode # "idOnly" THEN UNCHANGED vars
    ELSE IF Mode = "redispatch" /\ client[k].lost THEN Claim(k, b)
    ELSE Deliver(k, b)

Next ==
    \/ UNCHANGED vars
    \/ \E k \in Keys :
        \/ \E b \in Bindings : AllowedSubmit(k, b)
        \/ Finish(k, "done", 1)
        \/ \E n \in 0..1 : Finish(k, "unknown", n)
        \/ LoseAck(k)

Spec == Init /\ [][Next]_vars

SingleDispatch == \A k \in Keys : ledger[k].calls <= 1
AtMostOnce     == \A k \in Keys : ledger[k].effects <= 1
BoundReply     == \A k \in Keys :
    client[k].reader # None =>
        /\ ledger[k].status = "done"
        /\ client[k].reader = ledger[k].binding

Accounting == \A k \in Keys :
    LET slot == ledger[k] IN
        /\ slot.status \in {"new", "running", "done", "unknown"}
        /\ IF slot.status = "new" THEN slot = Vacant
           ELSE slot.binding \in Bindings /\ slot.calls = 1
        /\ CASE slot.status = "done" -> slot.effects = 1
             [] slot.status = "unknown" -> slot.effects \in 0..1
             [] OTHER -> slot.effects = 0

ReadOnly == [][\A k \in Keys :
    ledger[k].status \in {"done", "unknown"} => ledger'[k] = ledger[k]]_vars
=============================================================================
