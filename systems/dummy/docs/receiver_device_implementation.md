# Fictitious receiver Device — implementation and verification

**Status:** implementation for issue #47 complete; maintainer reports the final
local regression suite passed. Merge and issue closure remain separate repository
actions. The [approved design](receiver_device_design.md) and
[public interface](../../../docs/device_public_interface.md) remain the references.

## Startup and configuration

The independently installed control system registers one command handler during
its existing explicit initialization. `synqaro device` delegates its remaining
arguments and selected hardware inventory path to that handler. Synqaro does not
import Dummy, discover arbitrary packages or provide a generic Device runtime.
Dummy's handler lazily imports the receiver implementation. The package explicitly
declares its FastAPI, Pydantic v2, Uvicorn and `nats-py>=2.9,<3` dependencies;
the managed installer installs missing dependencies while preserving existing
package versions. The existing web extra supplies the HTTP libraries. Install
Dummy using the generic control-system installation command:

```sh
bash install.sh
synqaro install ./systems/dummy
```

This uses the normal #51 remove-and-reinstall procedure for an existing
installation; stop application processes and run `bash uninstall.sh` first
(without `--purge`). No NATS dependency is added to the framework and the system association mechanism
is unchanged. The broker is a separate service.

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
framework-wide limit. Publication settings are applied by the publisher on subsequent cycles. Retention settings now control the in-memory operation register. Structured JSON logs go to stdout.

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

## Core NATS (third increment)

The default private `nats_url` is `nats://127.0.0.1:4222`. Change the
Device file while stopped to select another server; no migration is needed
for an existing configuration. The Device attempts connection in its own
asyncio task, independently of hardware acquisition and the HTTP server.
It uses the official nats.py Core NATS client (the v2 asyncio API).
It never starts the broker or the simulator automatically.

| Subject (example Device `pippo`) | Payload |
| --- | --- |
| `state.receiver.pippo.frequency` | Frequency observation, including `configuration_revision` |
| `state.receiver.pippo.status` | Coherent status observation, including `configuration_revision` |
| `health.receiver.pippo` | Same health object as HTTP |
| `operations.receiver.pippo` | Entire changed operation record |
| `configuration.receiver.pippo` | Entire changed public configuration |

Each JSON message carries `device_name`, `category`, `session_id`,
`schema_version`, `sequence` and UTC `published_at` in addition to these
fields. State uses schema `"2"`. Read frequency in GHz from `data.value`
and the original quality and timestamps from the same `data` object.
The status observation uses `data.value.activity` for activity.
Other subjects use schema `"1"`. Operation and configuration payload fields are the
same typed models exposed through HTTP/OpenAPI. No private endpoints or hash
metadata are published. `GET /state` now includes `session_id` and
`configuration_revision` for resynchronization; exact race-free snapshot and
subscription synchronization remains outside this increment.

Periodic publications use independent configured intervals, including health.
The publisher samples the current memory state, never requests hardware, and
skips missed publication ticks rather than accumulating them. Health changes
are offered without waiting for the periodic interval, including changes
from acquisition and command execution; a 50 ms check detects time-based
changes such as staleness. Health reports `healthy` when hardware status is
current and the broker is connected, `degraded` otherwise, or `unhealthy`
when an internal Device task fails. Hardware health is separately reported;
readiness is independent of NATS. Publication is best-effort, not a real-time
or reliable delivery guarantee.

A single publication task and a bounded queue (256 transient notifications
while connected only) keep all broker I/O off the control path. On saturation,
new notifications are dropped and the condition is logged; the application
must recover via HTTP. No notification is buffered during an outage; queued
notifications from the old connection are discarded on disconnection. A new
client is created for each connection attempt (library auto-reconnect disabled)
with a one-second retry delay and bounded connect/send timeouts. Each send
uses a bounded transport flush, not a subscriber delivery acknowledgment.
Counters are local to each subject and Device session, preserved across
broker reconnects and reset on process restart. A number reserved for an
uncertain send or dropped notification is not reused. When the broker returns,
current periodic state and health publication resume; missed configuration and
operation events are never replayed. HTTP remains the recovery interface.

## Reproducing verification

Install the server separately, for example on Ubuntu 24.04 / Linux Mint 22
using the `nats-server` distribution package. Use a trusted local broker; do not
expose an unauthenticated development broker to an untrusted network.

```sh
bash install.sh --dev
.venv/bin/pytest systems/dummy/tests/dummy_tests/devices/test_receiver_publication.py -v -rs
.venv/bin/pytest -rs
SYNQARO_REAL_INSTALL_TEST=1 .venv/bin/pytest -rs
```

The real-broker test starts and restarts an isolated loopback server on a
private port and verifies two independent subscribers and continued hardware
operation during a broker outage. It skips explicitly if the client or server
is missing. The controlled-connection tests verify notification semantics and
failure isolation against the real TCP simulator, but do not substitute for
testing the nats.py transport. Require the real-broker test for acceptance.
Run the installed Device with the external broker listening at the configured
URL, check `GET /health` reports NATS connected, and verify HTTP control and
publication across broker stop/restart. The alarm system, durable history and
other deferred architecture remain outside the scope of this issue.

## Acceptance verification record

On 2026-12-01, the maintainer ran the full suite with the real-installation
option enabled (`SYNQARO_REAL_INSTALL_TEST=1 .venv/bin/pytest -rs`), using
Linux, Python 3.12.12 and pytest 9.2.0. The run collected 434 tests and
reported 432 passed, 2 failed, with no skips. All three NATS publication tests
(including the real broker restart test), receiver operation tests, hardware
contract checks, dependency installation tests and browser tests passed.
The failures concerned test isolation:

- The installer integration test's temporary home could be group-writable;
  create it with restrictive permissions, preserving the application's safety
  checks.
- The foreground Device test used the default inventory and could connect to
  an already running simulator; use an isolated inventory and reserved inactive
  endpoints instead.

After applying the test-only corrections, the maintainer reported that the
suite passed. The final raw pytest summary was not separately supplied; the
434-test count above is from the recorded first run. The maintainer also
confirmed normal installation with automatic Python dependency resolution,
Device startup and NATS connectivity. No application behavior was changed by
the test-isolation corrections.

The tests cover independent process lifecycle, HTTP/OpenAPI interfaces,
configuration revision and persistence, cache and quality, command admission,
frequency rounding and bounds, calibration/scan, cancellation, retention,
uncertain outcomes and reboot recovery. The real-broker test exercises two
subscribers, broker interruption and reconnection, and hardware operations
while the broker is unavailable. This is simulator-based verification, not
physical hardware conformance or a production readiness claim.

## Remaining scope boundaries

Keep the receiver implementation in Dummy. A shared Device framework is not
part of #47: implement the backend hardware (#48) and its Device (#49) first,
then evaluate demonstrated common responsibilities in #50. Registry,
orchestration, durable history, reliable event replay, alarm infrastructure,
production authentication/TLS and coordinated snapshot/subscription recovery
remain deferred. Do not infer a verified outcome from a lost command reply or
from restarting the Device. See the approved design for detailed limitations.
