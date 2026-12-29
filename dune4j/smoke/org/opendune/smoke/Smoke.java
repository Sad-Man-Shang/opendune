package org.opendune.smoke;

import java.io.EOFException;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;

import org.opendune.dune4j.OperationLedger;
import org.opendune.dune4j.OperationLedger.Command;
import org.opendune.dune4j.OperationLedger.Result;
import org.opendune.dune4j.OperationLedger.Status;
import org.opendune.example.ReservationService;
import org.opendune.example.ReservationService.Intent;
import org.opendune.example.ReservationService.Receipt;

public final class Smoke {
    private static final String ID = "workshop-17";
    private static final Intent INTENT = new Intent("pottery", 2);

    private record Observation(boolean replyLost, int writes, boolean replayed,
                               boolean sameReceipt, boolean identityConflict,
                               boolean intentConflict, boolean policyDenied) {
        String json() {
            return """
                    {"replyLost":%s,"writes":%s,"replayed":%s,"sameReceipt":%s,\
                    "identityConflict":%s,"intentConflict":%s,"policyDenied":%s}
                    """.formatted(replyLost, Integer.toString(writes), replayed, sameReceipt,
                            identityConflict, intentConflict, policyDenied);
        }
    }

    public static void main(String[] args) throws Exception {
        Observation observed = lostReply();
        if (args.length == 1 && args[0].equals("--observe")) {
            // Keep scoring in the parent runner. Report failures as observed.
            System.out.print(observed.json());
            return;
        }
        check(observed.equals(new Observation(true, 1, true, true, true, true, true)),
                observed.json());
        concurrentClaim();
        uncertainWrite();
        policyChanges();
        invalidInputs();
        System.out.println("PASS  lost reply, conflicts, concurrency, unknown write, policy, validation");
    }

    // The client sees an EOF after the service returns, before receiving the receipt.
    private static void sendAndDrop(ReservationService service) throws EOFException {
        Result<Receipt> sent = service.reserve(ID, "river", INTENT);
        if (sent.status() == Status.APPLIED) {
            throw new EOFException("Simulated response loss");
        }
    }

    private static Observation lostReply() {
        var service = new ReservationService();
        boolean lost = false;
        try {
            sendAndDrop(service);
        } catch (EOFException expected) {
            lost = true;
        }
        var before = service.reservations();
        var retry = service.reserve(ID, "river", new Intent("pottery", 2));
        var otherUser = service.reserve(ID, "ridge", INTENT);
        var changedSeats = service.reserve(ID, "river", new Intent("pottery", 3));
        var changedWorkshop = service.reserve(ID, "river", new Intent("weaving", 2));
        var guest = service.reserve(ID, "guest", INTENT);
        var excessive = service.reserve("extra", "river", new Intent("pottery", 5));
        return new Observation(lost, service.reservations().size(),
                retry.status() == Status.REPLAYED,
                before.size() == 1 && before.get(0).equals(retry.receipt()),
                withheld(otherUser, Status.CONFLICT),
                withheld(changedSeats, Status.CONFLICT) && withheld(changedWorkshop, Status.CONFLICT),
                withheld(guest, Status.DENIED) && withheld(excessive, Status.DENIED));
    }

    private static boolean withheld(Result<?> result, Status status) {
        return result.status() == status && result.receipt() == null;
    }

    private static void concurrentClaim() throws Exception {
        var started = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var writes = new AtomicInteger();
        var ledger = new OperationLedger<Intent, Integer>(c -> true, c -> {
            int number = writes.incrementAndGet();
            if (number == 1) {
                started.countDown();
                await(release);
            }
            return number;
        });
        var command = new Command<>(ID, "river", INTENT);
        var first = new FutureTask<>(() -> ledger.submit(command));
        new Thread(first, "claim-owner").start();
        try {
            await(started);
            check(withheld(ledger.submit(command), Status.IN_PROGRESS), "duplicate dispatched");
            check(withheld(ledger.submit(new Command<>(ID, "ridge", INTENT)), Status.CONFLICT),
                    "different principal joined pending operation");
            check(ledger.submit(new Command<>("other", "river", INTENT)).status() == Status.APPLIED,
                    "unrelated operation blocked");
        } finally {
            release.countDown();
        }
        check(first.get(5, TimeUnit.SECONDS).status() == Status.APPLIED, "lost claim");
        var replay = ledger.submit(command);
        check(replay.status() == Status.REPLAYED && replay.receipt() == 1 && writes.get() == 2,
                "receipt lost or duplicate committed");
    }

    private static void uncertainWrite() {
        var writes = new AtomicInteger();
        var ledger = new OperationLedger<Intent, Integer>(c -> true, c -> {
            writes.incrementAndGet();
            throw new IllegalStateException("Store acknowledgement unavailable");
        });
        var command = new Command<>(ID, "river", INTENT);
        try {
            ledger.submit(command);
            throw new AssertionError("store failure hidden");
        } catch (OperationLedger.Indeterminate expected) {
            check(expected.getCause() instanceof IllegalStateException, "store failure lost");
        }
        check(withheld(ledger.submit(command), Status.UNKNOWN), "uncertain write redispatched");
        check(withheld(ledger.submit(new Command<>(ID, "ridge", INTENT)), Status.CONFLICT),
                "uncertain binding changed");
        check(writes.get() == 1, "duplicate uncertain write");
    }

    private static void policyChanges() {
        var allowed = new AtomicBoolean(false);
        var writes = new AtomicInteger();
        var ledger = new OperationLedger<Intent, Integer>(
                c -> allowed.get(), c -> writes.incrementAndGet());
        var command = new Command<>(ID, "river", INTENT);
        check(withheld(ledger.submit(command), Status.DENIED), "policy bypassed");
        allowed.set(true);
        check(ledger.submit(command).status() == Status.APPLIED, "denial claimed ID");
        allowed.set(false);
        check(withheld(ledger.submit(command), Status.DENIED), "receipt exposed after revocation");
        allowed.set(true);
        check(ledger.submit(command).status() == Status.REPLAYED && writes.get() == 1,
                "denial erased receipt");
    }

    private static void invalidInputs() {
        invalid(() -> new Command<>("", "river", INTENT));
        invalid(() -> new Command<>("id with spaces", "river", INTENT));
        invalid(() -> new Command<>("a".repeat(129), "river", INTENT));
        invalid(() -> new Command<>(ID, " ", INTENT));
        invalid(() -> new Intent("pottery", 0));
        invalid(() -> new Result<>(Status.CONFLICT, 2));
    }

    private static void invalid(Runnable action) {
        try {
            action.run();
            throw new AssertionError("Malformed input accepted");
        } catch (IllegalArgumentException expected) {
            // Expected at the service boundary.
        }
    }

    private static void await(CountDownLatch latch) {
        try {
            check(latch.await(5, TimeUnit.SECONDS), "timed out waiting for claim");
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw new AssertionError(ex);
        }
    }

    private static void check(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }
}
