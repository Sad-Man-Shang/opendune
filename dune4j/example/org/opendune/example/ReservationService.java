package org.opendune.example;

import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.regex.Pattern;

import org.opendune.dune4j.OperationLedger;
import org.opendune.dune4j.OperationLedger.Command;
import org.opendune.dune4j.OperationLedger.Result;

/** One instance per example application. Both adapters exercise this same write path. */
public final class ReservationService {
    private static final Set<String> MEMBERS = Set.of("river", "ridge");
    private static final Pattern WORKSHOP = Pattern.compile("[a-z][a-z0-9-]{0,39}");

    public record Intent(String workshop, int seats) {
        public Intent {
            if (workshop == null || !WORKSHOP.matcher(workshop).matches() || seats < 1) {
                throw new IllegalArgumentException("Invalid reservation");
            }
        }
    }

    public record Receipt(int number, String workshop, int seats) {}

    private final List<Receipt> reservations = new ArrayList<>();
    private final OperationLedger<Intent, Receipt> ledger = new OperationLedger<>(
            request -> MEMBERS.contains(request.principal()) && request.intent().seats() <= 4,
            request -> append(request.intent()));

    public Result<Receipt> reserve(String operationId, String principal, Intent intent) {
        return ledger.submit(new Command<>(operationId, principal, intent));
    }

    // Deliberately non-idempotent. Duplicate dispatch would append another reservation.
    private synchronized Receipt append(Intent intent) {
        var receipt = new Receipt(reservations.size() + 1, intent.workshop(), intent.seats());
        reservations.add(receipt);
        return receipt;
    }

    public synchronized List<Receipt> reservations() {
        return List.copyOf(reservations);
    }
}
