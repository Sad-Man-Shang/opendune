package org.opendune.dune4j;

import java.util.Objects;
import java.util.concurrent.ConcurrentHashMap;
import java.util.function.Function;
import java.util.function.Predicate;
import java.util.regex.Pattern;

/**
 * Claims operation IDs for one in-memory service. Use immutable intent and receipt
 * values. Intent equality must cover every input that can change the write.
 * Different IDs may execute concurrently. The supplied functions must be thread-safe.
 */
public final class OperationLedger<I, R> {
    private static final Pattern ID = Pattern.compile("[A-Za-z0-9._-]{1,128}");

    /** Supply the authenticated principal at the boundary, never from the payload. */
    public record Command<I>(String operationId, String principal, I intent) {
        public Command {
            if (operationId == null || !ID.matcher(operationId).matches()) {
                throw new IllegalArgumentException("Invalid operation ID");
            }
            if (principal == null || principal.isBlank()) {
                throw new IllegalArgumentException("Missing principal");
            }
            Objects.requireNonNull(intent, "intent");
        }
    }

    public enum Status { APPLIED, REPLAYED, DENIED, CONFLICT, IN_PROGRESS, UNKNOWN }

    /** Only APPLIED and REPLAYED carry a receipt. */
    public record Result<R>(Status status, R receipt) {
        public Result {
            Objects.requireNonNull(status, "status");
            if ((status == Status.APPLIED || status == Status.REPLAYED) != (receipt != null)) {
                throw new IllegalArgumentException("Receipt does not match status");
            }
        }
    }

    /** The write failed before its outcome could be recorded. Preserve its cause locally. */
    public static final class Indeterminate extends RuntimeException {
        private static final long serialVersionUID = 1L;

        private Indeterminate(RuntimeException cause) {
            super("Write outcome requires reconciliation", cause);
        }
    }

    private record Entry<I, R>(Command<I> command, Result<R> retryResult) {}

    private final ConcurrentHashMap<String, Entry<I, R>> entries = new ConcurrentHashMap<>();
    private final Predicate<Command<I>> policy;
    private final Function<Command<I>, R> write;

    public OperationLedger(Predicate<Command<I>> policy, Function<Command<I>, R> write) {
        this.policy = Objects.requireNonNull(policy, "policy");
        this.write = Objects.requireNonNull(write, "write");
    }

    /**
     * Re-check admission before reading any receipt. Reserve the ID atomically and
     * run the write outside the map lock. A failed write might already have committed,
     * so never remove its claim or automatically dispatch it again.
     *
     * @throws Indeterminate if the first execution throws a runtime exception
     */
    public Result<R> submit(Command<I> command) {
        Objects.requireNonNull(command, "command");
        if (!policy.test(command)) {
            return new Result<>(Status.DENIED, null);
        }

        String id = command.operationId();
        var claim = new Entry<I, R>(command, new Result<>(Status.IN_PROGRESS, null));
        Entry<I, R> existing = entries.putIfAbsent(id, claim);
        if (existing != null) {
            return existing.command().equals(command)
                    ? existing.retryResult()
                    : new Result<>(Status.CONFLICT, null);
        }

        R receipt;
        try {
            receipt = Objects.requireNonNull(write.apply(command), "Missing receipt");
        } catch (RuntimeException failure) {
            entries.put(id, new Entry<>(command, new Result<>(Status.UNKNOWN, null)));
            throw new Indeterminate(failure);
        } catch (Error failure) {
            entries.put(id, new Entry<>(command, new Result<>(Status.UNKNOWN, null)));
            throw failure;
        }
        entries.put(id, new Entry<>(command, new Result<>(Status.REPLAYED, receipt)));
        return new Result<>(Status.APPLIED, receipt);
    }
}
