----------------------------- MODULE MailRelay -----------------------------
EXTENDS Naturals, Sequences, FiniteSets
CONSTANT Fault
\* One session, two successive opt-ins, three event keys in each generation.
\* A key is (arm generation, local dedupe key), never the rendered text.
Events == 1..6
Epoch(e) == IF e <= 3 THEN 1 ELSE 2
Cap == 1
Window == 2
Slots == {1, 2}  \* Second slot is used only by the two-worker mutation.
Zero == [phase |-> "idle", event |-> 0, grant |-> 0, calls |-> 0]
VARIABLES gen, armed, offer, queue, seen, slots, duplicate, wire, afterRevoke
v == <<gen, armed, offer, queue, seen, slots, duplicate, wire, afterRevoke>>
Init == /\ gen = 0 /\ armed = FALSE /\ offer = 0 /\ queue = <<>> /\ seen = <<>>
        /\ slots = [i \in Slots |-> Zero] /\ duplicate = FALSE /\ wire = {} /\ afterRevoke = FALSE
Live == IF armed THEN gen ELSE 0
Arm == /\ gen < 2 /\ gen' = gen + 1 /\ armed' = TRUE
       /\ UNCHANGED <<offer, queue, seen, slots, duplicate, wire, afterRevoke>>
Off == /\ armed /\ armed' = FALSE
       /\ UNCHANGED <<gen, offer, queue, seen, slots, duplicate, wire, afterRevoke>>

\* Only eligible categories reach this point. Capture a normalized event
\* before taking the queue lock: its arm may be stale by admission time.
Read(e) == /\ offer = 0 /\ Epoch(e) = Live /\ offer' = e
           /\ UNCHANGED <<gen, armed, queue, seen, slots, duplicate, wire, afterRevoke>>
IsSeen(e) == \E i \in 1..Len(seen) : seen[i] = e
Admit == /\ offer # 0 /\ offer' = 0
         /\ IF (Len(queue) < Cap \/ Fault = "overflow")
               /\ (~IsSeen(offer) \/ Fault = "duplicate")
            THEN /\ queue' = Append(queue, offer)
                 /\ seen' = Append(IF Len(seen) = Window THEN Tail(seen) ELSE seen, offer)
                 /\ duplicate' = IsSeen(offer)
            ELSE UNCHANGED <<queue, seen, duplicate>>
         /\ UNCHANGED <<gen, armed, slots, wire, afterRevoke>>

Take(i) == /\ Len(queue) > 0 /\ slots[i] = Zero
           /\ (i = 1 \/ Fault = "twoWorkers")
           /\ slots' = [slots EXCEPT ![i] = [Zero EXCEPT
                !.event = Head(queue), !.phase = "check"]]
           /\ queue' = Tail(queue)
           /\ UNCHANGED <<gen, armed, offer, seen, duplicate, wire, afterRevoke>>
\* This read, not arrival at Gmail, is the consent linearization point.
Check(i) == /\ slots[i].phase = "check"
            /\ slots' = [slots EXCEPT ![i] =
                 IF Epoch(slots[i].event) = Live \/ Fault = "stale"
                 THEN [slots[i] EXCEPT !.phase = "claimed", !.grant = Live] ELSE Zero]
            /\ UNCHANGED <<gen, armed, offer, queue, seen, duplicate, wire, afterRevoke>>
Send(i) == /\ slots[i].phase = "claimed"
           /\ slots' = [slots EXCEPT ![i].phase = "inflight", ![i].calls = @ + 1]
           /\ wire' = IF Fault = "leak" THEN {"source", "category", "freeText"}
                        ELSE {"source", "category"}
           /\ afterRevoke' = (Epoch(slots[i].event) # Live)
           /\ UNCHANGED <<gen, armed, offer, queue, seen, duplicate>>
Finish(i, ambiguous) ==
    /\ slots[i].phase = "inflight"
    /\ slots' = [slots EXCEPT ![i] = IF ambiguous /\ Fault = "retry"
                                     THEN [slots[i] EXCEPT !.phase = "claimed"] ELSE Zero]
    /\ UNCHANGED <<gen, armed, offer, queue, seen, duplicate, wire, afterRevoke>>
Next == Arm \/ Off \/ (\E e \in Events : Read(e)) \/ Admit
        \/ (\E i \in Slots : Take(i) \/ Check(i) \/ Send(i)
            \/ (\E a \in BOOLEAN : Finish(i, a)))
Spec == Init /\ [][Next]_v

BoundedQueue == Len(queue) <= Cap
OneWorker == Cardinality({i \in Slots : slots[i] # Zero}) <= 1
NoSeenAdmission == ~duplicate
ValidAtClaim == \A i \in Slots : slots[i].phase \in {"claimed", "inflight"}
                              => slots[i].grant = Epoch(slots[i].event)
OneAttemptPerClaim == \A i \in Slots : slots[i].calls <= 1
NoFreeText == wire \subseteq {"source", "category"}
\* Negated witness: expected to FAIL even without mutations. Do not promise
\* that disarming after a successful check can recall an in-flight handoff.
NeverHandoffAfterRevoke == afterRevoke = FALSE
=============================================================================
