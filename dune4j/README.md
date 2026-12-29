# dune4j

A Java 17 example of recovering a lost reservation reply. One request reserves two
pottery seats. The service records its receipt, the transport discards the response
and the client retries with the same operation ID. The retry must recover the original
receipt while the reservation list still contains one entry.

The [ledger](src/main/java/org/opendune/dune4j/OperationLedger.java) has no runtime
dependencies outside the JDK. The [reservation service](example/org/opendune/example/ReservationService.java)
is shared by the standalone probe and the [Spring MVC controller](spring/src/main/java/org/opendune/example/ReservationController.java).
Its append operation deliberately creates a new reservation on every invocation,
so a second dispatch is observable. The [formal model](../formal/README.md)
describes which state changes this protocol allows.

## Run the offline example

From this directory, use a POSIX shell and a JDK with `java` and `javac`. The script
prefers `JDK17_HOME`, then `JAVA_HOME`, then the macOS JDK 17 selector or your
`PATH`. Each invocation compiles into a new temporary directory.

```sh
sh smoke.sh
```

The [smoke tests](smoke/org/opendune/smoke/Smoke.java) check the lost reply, a
concurrent duplicate while the first call is paused, an unrelated operation,
changed principal and intent, policy revocation, malformed inputs and a store
failure after a side effect. Assertions remain active with the default JVM flags.

## Catch a misleading success

From the repository root, run the paired control with Python 3.9+ and JDK 17.

```sh
python3 -B dune4j/check.py
```

The first run compiles a temporary copy that accepts any caller and intent for
an existing ID. It still writes just once. Expect `REJECT` for `identityConflict`
and `intentConflict`. The second run checks the original source and expects
`PASS`. Both runs use the same [example pin](plan.sha256) and replay their
receipts before deleting the temporary directory. Keep a separately reviewed
pin for CI.

## Collect a receipt with OpenDune

From the repository root, inspect the plan and its support files before accepting
a pin. The driver compiles and executes the single Java source you select. Only
run trusted code in your development environment.

```sh
python3 -B -m opendune pin dune4j/plan.json
```

Set `PIN` to the reviewed value and choose a fresh receipt path for each run.

```sh
ledger=dune4j/src/main/java/org/opendune/dune4j/OperationLedger.java
mkdir -p .opendune
python3 -B -m opendune run dune4j/plan.json --pin "$PIN" \
  --candidate "$ledger" --requirements dune4j/requirements.json \
  --receipt .opendune/java-reservation.json
```

To verify an existing receipt without executing the service again, set `SEAL`
to the `receipt_sha256` from the run and retain the same candidate and pin.

```sh
python3 -B -m opendune replay dune4j/plan.json --pin "$PIN" \
  --candidate "$ledger" --requirements dune4j/requirements.json \
  --receipt .opendune/java-reservation.json --seal "$SEAL"
```

The driver reports seven facts from the lost-reply scenario, including the
actual number of appends and whether the recovered receipt matched the stored
one. The parent runner scores them against the plan and requirements. The
standalone concurrency checks and Spring tests run separately. A passing receipt
covers the tested Java path in the current run.

## Run the Spring tests

Use JDK 17 and set `JAVA_HOME` to your JDK. The local example uses Gradle 8.4.
The [CI workflow](../.github/workflows/verify.yml) pins Gradle 8.14.3. From this directory,
run the following command. The first run resolves dependencies from Maven Central.
After that, append `--offline` to use the local cache.

```sh
gradle --no-daemon --max-workers=1 smoke :spring:test
```

The [Spring build](spring/build.gradle) imports the Spring Boot 3.5.0, Spring
Cloud 2025.0.0 and Spring Cloud Alibaba 2025.0.0.0 BOMs. This combination selects
Sentinel 1.8.9 in the [official version matrix](https://sca.aliyun.com/en/docs/2025.x/overview/version-explain/).
The [Alibaba starter](https://sca.aliyun.com/en/docs/2025.x/user-guide/sentinel/quick-start/)
provides the aspect for `@SentinelResource` on the reservation endpoint.

The [integration tests](spring/src/test/java/org/opendune/example/ReservationControllerTest.java)
use a full Boot application context and MockMvc with Spring Security. One test
obtains a CSRF token and sends credentials through the filters. Other requests
use test principals. A [local Sentinel flow rule](https://sentinelguard.io/en-us/docs/basic-api-resource-rule.html)
temporarily sets the resource to zero QPS, checks HTTP 429 for new requests and
retries, and restores the previous rules in a `finally` block. When the rule
lifts, the old receipt is still available and the new operation can run once.

The test JVM owns this process-wide rule set. There is no service discovery,
dashboard, Sentinel HTTP command transport or production connection. The tests
require no application server port. Sentinel logs go to `spring/build/sentinel`.

## Try the HTTP endpoint locally

Run `gradle --no-daemon --max-workers=1 :spring:run`. The example listens on a
random loopback port. Spring Boot generates a development password at startup
for user `river`. Use the port and password from the startup log. In a second
terminal, the following Python snippet uses only the standard library. Enter
the port when prompted, then paste the generated password.

```sh
printf 'Port '
read -r port
python3 - "$port" <<'PY'
import base64, getpass, http.cookiejar, json, sys, urllib.request

port = int(sys.argv[1])
password = getpass.getpass("Development password ")
auth = base64.b64encode(f"river:{password}".encode()).decode()
base = f"http://127.0.0.1:{port}"
client = urllib.request.build_opener(
    urllib.request.ProxyHandler({}),
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
)
client.addheaders = [("Authorization", "Basic " + auth)]
with client.open(base + "/csrf") as response:
    token = json.load(response)
headers = {"Content-Type": "application/json", "Idempotency-Key": "workshop-17",
           token["headerName"]: token["token"]}
for _ in range(2):
    request = urllib.request.Request(base + "/reservations",
        data=b'{"workshop":"pottery","seats":2}', headers=headers)
    with client.open(request) as response:
        print(response.status, json.load(response))
PY
```

On a fresh process expect HTTP 201 `APPLIED`, then HTTP 200 `REPLAYED` with
the same receipt number. Stop the server with Ctrl+C. The example uses HTTP
Basic over loopback for development only.

## Contract and limits

- Each ledger owns one ID namespace. Use a fresh high-entropy ID for each new
  logical operation. The accepted syntax is `[A-Za-z0-9._-]{1,128}`.
- The service checks authorization before reading or claiming an ID, including
  on retries. The example allows `river` and `ridge` up to four seats per request.
  Identity comes from the authenticated principal. The immutable workshop and
  seat count define the full intent. A changed binding returns 409 `CONFLICT`
  without a receipt. A denial returns 403.
- An atomic claim protects the write. A concurrent retry gets 202 `IN_PROGRESS`.
  Retry the same command after the original request completes. A lost HTTP reply
  after recording the outcome is safe to retry.
- If the write throws, it might already have committed. The ID stays claimed in
  state `UNKNOWN` and the API returns 409. Reconcile against the authoritative
  store before continuing. The example has no automatic recovery from this state.
- All entries and reservations live in one JVM and have no eviction policy.
  Restarting loses them. For durable or multi-instance use, persist the complete
  binding and receipt with the business write in one transaction. External
  effects need their own deduplication and reconciliation. The demo simulates
  response loss and does not exercise process crashes or network partitions.
