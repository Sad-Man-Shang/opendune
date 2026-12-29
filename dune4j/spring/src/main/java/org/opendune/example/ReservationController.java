package org.opendune.example;

import java.security.Principal;
import java.util.Map;

import com.alibaba.csp.sentinel.annotation.SentinelResource;
import com.alibaba.csp.sentinel.slots.block.BlockException;
import org.opendune.dune4j.OperationLedger.Indeterminate;
import org.opendune.example.ReservationService.Intent;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.security.web.csrf.CsrfToken;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class ReservationController {
    static final String RESOURCE = "opendune.reservations";
    private final ReservationService service;

    public ReservationController(ReservationService service) {
        this.service = service;
    }

    @GetMapping("/csrf")
    public CsrfToken csrf(CsrfToken token) {
        return token;
    }

    @PostMapping("/reservations")
    @SentinelResource(value = RESOURCE, blockHandler = "limited")
    public ResponseEntity<?> reserve(@RequestHeader("Idempotency-Key") String key,
                                     @RequestBody Intent intent, Principal principal) {
        var result = service.reserve(key, principal.getName(), intent);
        HttpStatus status = switch (result.status()) {
            case APPLIED -> HttpStatus.CREATED;
            case REPLAYED -> HttpStatus.OK;
            case DENIED -> HttpStatus.FORBIDDEN;
            case CONFLICT, UNKNOWN -> HttpStatus.CONFLICT;
            case IN_PROGRESS -> HttpStatus.ACCEPTED;
        };
        return ResponseEntity.status(status).body(result);
    }

    // Sentinel requires the resource method signature plus a final BlockException.
    public ResponseEntity<?> limited(String key, Intent intent, Principal principal, BlockException ex) {
        return ResponseEntity.status(HttpStatus.TOO_MANY_REQUESTS).body(Map.of("status", "LIMITED"));
    }

    @ExceptionHandler(IllegalArgumentException.class)
    public ResponseEntity<?> invalidInput() {
        return ResponseEntity.badRequest().body(Map.of("status", "INVALID"));
    }

    @ExceptionHandler(Indeterminate.class)
    public ResponseEntity<?> unknownWrite() {
        return ResponseEntity.status(HttpStatus.CONFLICT).body(Map.of("status", "UNKNOWN"));
    }
}
