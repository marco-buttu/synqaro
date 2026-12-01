# Fictitious receiver Device — implementation progress

**Status:** second implementation increment for issue #47; not a completed Device
or a claim of full conformance. The [approved design](receiver_device_design.md)
and [public interface](../../../docs/device_public_interface.md) remain the target.

## Startup and configuration

The independently installed control system registers one command handler during
its existing explicit initialization. `synqaro device` delegates its remaining
arguments and selected hardware inventory path to that handler. Synqaro does not
import Dummy, discover arbitrary packages or provide a generic Device runtime.
Dummy's handler lazily imports the receiver implementation. The package explicitly
declares its FastAPI, Pydantic v2 and Uvicorn dependencies; the managed installer
continues to require dependencies to be satisfied before association (the existing
web extra supplies these libraries in a normal current installation).

After installing the updated framework and Dummy using the existing remove-and-
reinstall workflow, provision a new instance:

```sh
synqaro device init pippo --target receiver-a --http-port 8080
```

This creates a private JSON file (mode 0600) with revision 1, an initial hash and
Device defaults. It refuses to replace an existing file. The default location is
`$XDG_CONFIG_HOME/synqaro/devices/pippo.json` for an absolute XDG_CONFIG_HOME, or
`~/.config/synqaro/devices/pippo.json`. The optional `--device-config PATH` selects
a different file for both `init` and `run`. Ordinary `bash uninstall.sh` preserves
Device configuration; do not run `init` again for an existing instance after
reinstalling Synqaro and Dummy. The explicit `--purge` option removes the listed
managed default Device JSON and lock files as well as the default simulator
inventory. See the [removal policy](../../../docs/control_system_installation.md#configuration-and-paths).
Keep custom files outside the installation directory and reserved default
configuration filenames. The file references the existing
inventory target; it does not duplicate its hardware identity, host or port.
Use the existing global `synqaro --config PATH device ...` option when selecting
a non-default hardware inventory. Only a `fictitious_receiver` simulator target
is accepted. Do not concurrently control that target using other clients.

Start the simulator separately, then start the Device in another terminal:

```sh
simquaro start receiver-a
synqaro device run pippo
```

The Device serves HTTP on `127.0.0.1:8080` by default (select a free HTTP port if
needed). Stop it with Ctrl+C or SIGTERM. This does not stop the simulator. The
same instance configuration file cannot be used concurrently by two Device
processes; its local advisory lock is not a distributed hardware ownership
mechanism. Use only trusted local clients; no production authentication or TLS
is provided. Do not expose this development server to an untrusted network.

Implemented HTTP endpoints:

| Endpoint | Behavior |
| --- | --- |
| `GET /description` | Device identity and process session UUID |
| `GET /state` | Passive frequency and coherent general-status snapshot |
| `GET /health` | Passive Device readiness, hardware connectivity/health, broker status |
| `GET /frequency` | Valid cached observation or an on-demand hardware acquisition |
| `GET /frequency?fresh=true` | Acquisition bypassing cache reuse |
| `GET /configuration` | Public configuration and revision |
| `PATCH /configuration` | Atomic hot timing update with expected revision |
| `PUT /frequency` | Synchronous verified tuning, with operation UUID |
| `POST /calibrate` | Asynchronous calibration |
| `POST /scan` | Asynchronous scan |
| `POST /reboot` | Asynchronous idle hardware maintenance reboot |
| `GET /operations/{operation_id}` | Retained execution record |
| `POST /operations/{operation_id}/cancel` | Request cancellation of an existing operation |
| `GET /openapi.json` | Typed schemas for the endpoints implemented here |

Use the generated OpenAPI schema for the actual read-side response types.
The general-status observation includes `calibrated`, `activity`, `fault_codes`
and the hardware `boot_id`. The two periodic acquisition tasks serialize their
wire reads in this initial implementation; missed acquisition ticks are skipped.
No hardware reads occur in the passive snapshot, description or health routes.
Cache/freshness decisions use monotonic time; trustworthy wire acquisition time
retains its original precision. Protocol receipt evidence supplies reception UTC.
Known loss of the connection or hardware restart invalidates old observations.
The read path can re-establish a compatible connection. The managed protocol
client now permits modifying requests through Device admission only, as described
below.

### Configuration policy

The initial file is created only by an explicit `device init`. SHA-256 covers
UTF-8-compatible ASCII JSON of validated effective settings, sorted by key,
without whitespace and without the revision or hash metadata. On startup valid
manual effective changes increment the revision, while formatting-only changes
do not. Invalid settings or invalid/missing metadata are rejected. Use the file
lock, temporary file, fsync of file content and atomic replacement; no guarantee
of directory-entry persistence across power loss is claimed. Do not edit the
file while the Device runs. Identity, inventory target, HTTP endpoint, NATS
address, retention limits and logging settings are restart-only in this increment.
Public HTTP configuration excludes private endpoints, target and hash metadata.
Acquisition periods and stale thresholds are positive integer milliseconds, TTL
may be zero. The implementation bounds timing values to one day to avoid
unbounded scheduler inputs; this is a receiver implementation choice, not a
framework-wide limit. Publication settings are validated and persisted in preparation for the NATS
increment. Retention settings now control the in-memory operation register. Structured JSON logs go to stdout.

## Hardware-modifying operations (second increment)

The receiver Device owns the managed protocol client and an in-memory operation
register. A client-generated UUID identifies an intended execution, not a wire
request. Admission checks the current general status and the client's write
permission, then reserves the one execution slot before any hardware effect.
The Device rejects overlap with `409 BUSY`; it does not queue commands. Invalid
or pre-admission rejected requests create no record; a hardware rejection after
admission remains recorded. A retained UUID returns `409 DUPLICATE_OPERATION_ID`.
Operation records are inspectable even if the original HTTP caller disconnected.
There is no durable operation register or exactly-once guarantee across restart
or eviction. The default count/time limits are 1000 completed records and 86400
seconds from confirmed cessation. Unresolved activity is not evicted.

Frequency inputs are JSON numbers, not numeric strings or booleans. Validate the
original decimal value before rounding, including near-boundary inputs that a
binary float alone could misclassify. The shared receiver validation computes the
approved GHz grid target and the original numeric token is sent on the wire.
The wire frame's capacity limits input spelling. Scan uses ten distinct rounded
points, a minimum span of nine grid increments and the contract's dwell and
execution budget limits. Do not expose configurable point counts or science data.

Example requests (use a **new** UUID for each intended execution):

```sh
curl -X PUT http://127.0.0.1:8080/frequency \
  -H 'Content-Type: application/json' \
  -d '{"operation_id":"c39ec0de-52e4-4fbe-96dd-135267dfec0c","value":5.1234565}'
curl -X POST http://127.0.0.1:8080/calibrate \
  -H 'Content-Type: application/json' \
  -d '{"operation_id":"ba83f6be-c9f0-4865-8f0e-7df07231e194"}'
curl http://127.0.0.1:8080/operations/ba83f6be-c9f0-4865-8f0e-7df07231e194
```

A successful `PUT` returns HTTP 200 with the operation and verified frequency
observation. The wire set result has no acquisition timestamp; `acquired_at`
remains null rather than using reception time. A later property read may
acquire a new observation. A failure after admission returns the retained
operation body (502 for failed or uncertain execution; 409 for a hardware BUSY
or HARDWARE_FAULT rejection). Pre-admission validation and availability errors
use the structured error envelope (422, 409 or 503). GET of an unknown UUID
returns 404. Asynchronous starts return 202 with status `accepted`, meaning
Device admission, not a hardware start acknowledgment or successful completion.

While an operation is active, the Device obtains general and applicable named
procedure status for execution tracking, at an initial receiver-specific
200 ms tracking interval. These are operation-related reads, additional to the
independently configured state acquisition schedules; passive HTTP reads remain
passive. All hardware requests are serialized through the receiver's existing
I/O lock. No periodic acquisition backlog is introduced. Procedure completion
requires attributable acceptance, same hardware boot identity, terminal procedure
status and idle general status. Success of a set with a lost reply is not inferred from
a matching later frequency: the record remains `unknown`. After the tuning
interval and a fresh frequency observation (or an explicit untuned-read failure)
with idle hardware, cessation can be marked verified; the underlying managed
client must also have completed its own write recovery before new work.

A lost procedure acknowledgment is not attributed to retained historical status;
when idle and recovered, its record stays `unknown` with cessation verified.
A new boot establishes cessation of the previous execution, not its outcome.
Reboot is deliberately restricted to idle hardware and is not cancellable in
this implementation. A successful reboot requires an accepted hardware response,
a changed boot ID and compatible rediscovery; the result identifies both boot
IDs. Without attributable acceptance, a changed boot ID leaves the reboot
outcome unknown. Without sufficient cessation evidence, the record remains
active and blocks incompatible work. Recovery never retransmits modifying
commands. An unresolved operation may require exceptional maintenance with the
Device stopped; stopping or restarting the Device itself does not promise to
stop the hardware or preserve its operation records.

Repeated accepted cancellation returns 202 without another wire command;
confirmed cancelled returns 200; completed, noncancellable or irrecoverably
unknown with cessation verified returns 409. Calibration's wire status does
not expose its phase: `cancellable` is null during known running calibration
when the Device cannot determine eligibility, and the firmware's actual
`NOT_CANCELLABLE` is preserved. If a cancel reply is lost, do not blindly resend;
reconcile from attributable status. `STOP_TIMEOUT` while stopping is diagnostic
evidence, not terminal failure or idle. The current operation exposes
`cessation_verified` separately from outcome. Procedure progress fields are not
exposed in this increment; no progress is fabricated from elapsed time.

These are receiver-specific implementation choices, not a reusable Device
framework or a new hardware contract. The simulator-only target restriction
and trusted-local-client boundary remain unchanged. No new runtime dependency
was introduced in this increment.

## Remaining issue #47 work

The Device now exposes the modifying operations as well as the read-side API.
It reports `degraded` (or `unhealthy` on an internal task failure) because NATS
publication is not yet implemented, with `ready` reflecting compatible,
verified hardware communication and the absence of unresolved execution rather
than broker availability. NATS reports `disconnected`; this does not assert
that a connection was attempted. Broker connection/reconnection, periodic state
and health publication, operation and configuration notifications, sequence and
session behavior, and their integration verification remain required. The
approved scope and deferred alarm-management architecture remain unchanged.
Do not close #47 on the basis of this increment.

## Verification

The focused tests in `systems/dummy/tests/dummy_tests/devices` cover the first
increment and real TCP simulator operations, including decimal bounds and
rounding, UUID admission and overlap, calibration/scan completion, rejection in
finalization, repeated cancellation, unconfirmed stop, retention, lost replies,
spontaneous and requested reboot, and HTTP waiter cancellation. Framework
registration tests remain independent. Real NATS and Google Chrome are not
installed in the development verification environment. The maintainer reported
that the first-increment test and installation checks passed locally. Run the
full regression suite after applying the second-increment patch.
