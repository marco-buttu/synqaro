# Fictitious mount Device — design decisions

**Status:** draft revision 0.1, dated 2026-12-21. The maintainer confirmed
decisions 1–8 in the design discussion. This document consolidates those
decisions and proposes their remaining implementation details for review.
Approval of this exact document must be recorded before production
implementation. No implementation or Device verification is claimed.

**Issue:** [#66 — Define and implement the fictitious mount Device](https://github.com/marco-buttu/synqaro/issues/66).

**Baseline:** `main` at `498cc2257c5d7ada6c74049dfd56bfa38cac11cb`
(merge of #65; issue #64 completed).

## Authority, intent and approach

Implement the third independently executable Device in Dummy. Apply the
[Device architecture](../../../docs/device.md) and
[public interface](../../../docs/device_public_interface.md) to the
[approved fictitious mount hardware contract 0.2](../contracts/models/fictitious_mount.yaml).
The hardware contract and its [verification record](fictitious_mount_verification.md)
remain authoritative for hardware behavior. The objective is to measure a
supervisory 20 Hz acquisition/publication path with multiple consumers, while
preserving independently operable Devices, typed direct commands, current state
and evidence-based recovery.

Reuse Python, asyncio, FastAPI, Pydantic, HTTP/JSON and Core NATS. The existing
`MountClient` owns the shared hardware protocol v1 connection, descriptor and
recovery mechanics. Use the composition components already delivered by #58
(configuration storage, structured logging, publication) and the optional
registration component delivered by #62. Keep mount-specific validation,
observations, scheduling and operation logic in the Dummy package.

Alternatives considered:

- A wholly independent implementation would duplicate already verified
  infrastructure and risk inconsistent behavior.
- A generic Device runtime/base class would introduce an unapproved abstraction
  and require changing existing implementations.
- A concrete Mount Device using the existing small shared components is the
  selected direction. It preserves the approved architecture and measures
  actual requirements before proposing additional reuse.

The model targets the fictitious simulator only. There is no verified physical
firmware. GUI, tracking, mechanical dynamics, real-time feedback, new protection
systems, orchestration, durable histories, scientific data planes and hardware
verification are excluded. Do not change the common public interface, shared
protocol or hardware contract to accommodate this Device. Any such proposal
requires separate explicit approval. No mandatory base class, generic command
dispatcher, new shared dependency or automatic process supervisor is authorized.

## 1. Public interface

Retain the common typed endpoints and expose the model-specific paths below.
Use explicit Pydantic models and generated OpenAPI/JSON Schema as the source of
public types, constraints, units and descriptions. Do not expose the underlying
flat wire descriptor, generic wire command interface or simulator fault controls.

| Method | Path | Responsibility |
| --- | --- | --- |
| GET | `/description` | Passive identity, versions, session and OpenAPI reference |
| GET | `/health` | Passive process, hardware and broker health |
| GET | `/state` | Passive current in-memory position, status and diagnostics |
| GET | `/configuration` | Effective public Device policy and revision |
| PATCH | `/configuration` | Atomic validated changes to writable policy |
| GET | `/operations/{id}` | Retained operation evidence and outcome |
| POST | `/operations/{id}/cancel` | Cancellation of an attributable tracked move |
| GET | `/position` | Coherent position, with optional `fresh=true` |
| POST | `/move` | Start a validated two-axis move; HTTP 202 on admission |
| POST | `/stop_move` | Explicitly stop an active untracked move; HTTP 202 on admission |
| POST | `/reboot` | Explicit firmware maintenance reboot; HTTP 202 on admission |

There is no writable position property, independent axis operation, tracking
command, home command or automatic parking. The Device owns normal control
and maintenance access to its hardware. Do not operate the direct hardware
console concurrently with the Device. Stop the Device before separate
hardware verification or exceptional direct control. This boundary is an
operational constraint in a trusted test installation, not distributed fencing
or production authentication.

## 2. Active movement after Device restart

The hardware continues autonomous movement if the Device process stops or
its TCP connection drops. The RAM operation register disappears on Device
restart. The new Device must independently validate hardware identity,
descriptor and current boot/status before permitting writes.

Considered options were waiting for natural completion only, automatically
stopping on Device start, or monitoring with an explicit stop capability.
The maintainer selected monitoring and explicit stopping. Do not adopt a
pre-existing move into the new register, invent an original operation UUID,
implicitly cancel it, replay it or automatically reboot. Report its current
hardware activity as untracked and prohibit a conflicting move. Expose
`stop_move` for this case; retained attributable moves use the common
operation cancellation route. See decision 7 for the detailed admission and
reconciliation rules.

## 3. Coherent position and units

An observation represents one `get position` response (one pair of numbers
in wire order azimuth, elevation). Represent the pair as one typed value:

```json
{
  "value": {"azimuth": 20.125, "elevation": 55.340},
  "quality": "valid",
  "acquired_at": "2026-12-21T10:00:00.123Z",
  "received_at": "2026-12-21T10:00:00.125Z"
}
```

Both coordinates use UCUM `deg`, declared as `x-unit` on each public numeric
field in OpenAPI. The hardware adapter supplies the required wire `unit=deg`;
public requests use fixed schema-defined units, not arbitrary unit conversions.
Azimuth is bounded inclusively by -180 and +180 degrees, zero north and positive
clockwise; elevation is bounded inclusively by 0 and 90 degrees, zero at the
horizon. There is no azimuth wrap. Targets must be exactly on the 0.001-degree
grid. Preserve original numerical spelling/precision when validating JSON
inputs before hardware transmission; reject booleans, strings, non-finite
values, out-of-range and off-grid inputs, rather than rounding writes.
Measured values use the hardware's approved rounding, not a second rounding
step at Device level. Rounded position does not establish completion.

The position observation has a single quality and acquisition instant for
both axes. Missing, malformed or out-of-range values are not replaced with
individual cached coordinates. Use the common `valid`, `stale`, `invalid`
and `unavailable` vocabulary, null for invalid/unavailable values, and meaningful
reason/original evidence. Position and general status are distinct acquisitions;
never claim they were measured simultaneously.

Map trustworthy hardware `sampled_at` to `acquired_at` without losing precision.
Missing/untrusted hardware UTC means `acquired_at: null`, not substituted
Device receipt time. Reception time is actual Device receipt; a cache hit
or repeat publication preserves both observation timestamps. A clock fault
does not by itself invalidate verified coordinates or stop monotonic movement.
Use monotonic time for ages, scheduling, deadlines and elapsed duration.

## 4. Acquisition, timing and quality

Approved initial Device-owned policy for the position group:

| Setting | Default (ms) |
| --- | ---: |
| acquisition_period_ms | 50 |
| publication_period_ms | 50 |
| cache_ttl_ms | 50 |
| stale_after_ms | 250 |

These are configurable prototype defaults, not universal Device requirements.
In particular, the 250-ms threshold is an approved Mount policy choice and
not an additional hardware constraint. Reusing a position more than 50 ms old
is disabled for ordinary property reads; the common default TTL for other
Devices remains unchanged.

Acquisition and publication have independent periodic schedules. No overlapping
scheduled reads of the same group, no catch-up request queue, and no hardware
I/O from a publication callback or passive HTTP snapshot/health GET. Coordinate
explicit on-demand reads and scheduled reads using the same authoritative state
and the existing bounded control connection. `GET /position?fresh=true` requires
a new acquisition subject to hardware availability; ordinary GET may reuse only
a currently valid observation within its TTL. Subscribers never drive reads.
Respect the four outstanding request limit and the shared transport deadlines;
no per-subscriber hardware connection, extra poll on publication, blind retry
or automatic reboot. Position acquisition continues during ordinary movement,
including when elevation has stopped and azimuth is still moving.

Proposed auxiliary policy for review, reusing the verified backend defaults:

| Status-group setting | Default (ms) |
| --- | ---: |
| acquisition_period_ms | 500 |
| publication_period_ms | 500 |
| cache_ttl_ms | 250 |
| stale_after_ms | 1500 |
| health_publication_period_ms | 1000 |
| operation_monitor_period_ms | 500 |

General status and named move status are distinct wire requests; monitor active
operations independently of position acquisition. No redundant status poll
merely for a publish/HTTP snapshot. Never turn a status query arrival time into
a hardware observation instant. Prioritize timely command/recovery handling
while ensuring bounded scheduling; exact task/lock implementation is left
to the plan and testing.

Known invalidation overrides freshness and cache TTL. A read-path
`POSITION_READ_FAILED` makes the position unavailable with no stale value
masquerading as current. Malformed successful position data invalidates the
pair. Disconnection, incompatible identity and boot change invalidate previously
usable observations until verified reacquisition; never infer health or operation
failure from transport loss. Nominal ageing without specific invalidation gives
`stale` with the original observed value/times. Movement failure freezes actual
coordinates according to the hardware contract; it does not make a subsequent
valid position read fail. A movement timeout is a failed procedure outcome,
not automatically a persistent hardware fault.

## 5. Live state distribution and diagnostics

Publish self-contained observations using the existing compositional publisher:

| Subject | Content |
| --- | --- |
| `state.mount.<device_name>.position` | Coherent position observation |
| `state.mount.<device_name>.status` | General activity, active faults, hardware boot and clock/observation evidence |
| `health.mount.<device_name>` | Device readiness, hardware and broker health |
| `operations.mount.<device_name>` | Operation transitions |
| `configuration.mount.<device_name>` | Full public configuration on effective changes |

The status snapshot must make known tracked vs untracked movement distinguishable;
expose the retained operation UUID only when attributable, and the current
verified hardware boot ID needed by `stop_move`. If that evidence is unavailable,
report unknown rather than guessing. Keep the ordinary hardware activity
vocabulary and common health/operation vocabulary; do not introduce a new
shared state model. Define the exact typed status and diagnostic schema in the
implementation plan with these semantics. Do not copy static descriptor fields
into writable configuration. Identity/profile incompatibility and recovery
readiness are separate from a confirmed active hardware fault.

Use per-subject sequence counters within the fresh Device session, schema
version, configuration revision in state, occurrence/observation/publish
timestamps, quality and diagnostics according to the existing publisher
contract. Publish periodically even unchanged values; never refresh acquisition
timestamps to make a repeated sample appear new. Health is lightweight/passive
and published periodically plus changes per existing infrastructure.
Expose distinct Device readiness, hardware connected/health, broker
availability and optional registry registration evidence; registration is
not health, permission or exclusive hardware ownership.

Broker unavailability does not stop Device acquisition/HTTP or permitted
commands. Resume current periodic publication on reconnect without buffering
and replaying missed state, events or commands. The registry is independently
optional; its loss is a discovery failure, not a hardware failure or command
gate. Reuse approved registration retry/lease semantics. Do not implement a
State Service, subscriber management, durable event path or replay mechanism.

Use scoped structured logs with Device/session identity, operation and
correlation IDs where relevant, original error codes and safe contextual
evidence. Do not log every 20 Hz position read at INFO. No secret leakage,
new alarm subsystem, cross-process log collector or clock synchronization
service. Document that this is nominal supervisory behavior, never a hard
real-time or independent safety guarantee.

## 6. Movement admission and operation lifecycle

Example typed request (one client-generated UUID for one intended execution):

```json
{
  "operation_id": "550e8400-e29b-41d4-a716-446655440000",
  "azimuth": 20.125,
  "elevation": 55.340
}
```

Validate both original coordinates, current identity/boot and relevant
preconditions before effects. Serialize modifying admission and check the
RAM register atomically for duplicates; no queue, no partial moves, no replay.
Use the common retained UUID rule (`409 DUPLICATE_OPERATION_ID`); pre-admission
rejections create no operation record, while admitted hardware rejection or
failure remains recorded. Record admission before hardware transmission.
A zero-distance move is still accepted; it may immediately succeed.
Conflicting work is rejected, including untracked or unresolved active move.

Use `accepted`, `running`, `cancelling`, `succeeded`, `failed`, `cancelled` and
`unknown`. HTTP 202 is admission, not hardware completion. Report terminal
outcomes only from attributable named hardware status, not elapsed time,
rounded coordinates, idle alone or a lost response. There is no hardware
execution UUID, so use pre-command verified current state and boot, the
exclusive-control boundary, serialization and post-command evidence. Never
use a wire request ID or unrelated previous retained attempt as a Device
operation UUID. If acceptance is lost and evidence cannot distinguish the
earlier attempt from the intended move (including zero-distance/same-target
cases), keep outcome unknown; do not assume that a terminal status belongs
to this invocation. Expose confirmed motion status even when the Device
operation outcome is unknown. New incompatible work remains blocked while
activity/cessation is uncertain. Do not fabricate progress percentages.
A valid hardware move result is independent of whether the position read
path is currently usable: never turn a verified terminal move into failure
only because an additional position observation is unavailable. Optional
result observations must be fresh and attributable, never guessed.

Reuse common retention (24 hours and at most 1000 eligible records by default,
configurable). Never evict active work or unknown outcomes with unconfirmed
cessation. If cessation is verified but outcome irrecoverable, retain
`unknown` subject to normal terminated-record retention. Missing ID/restart
does not establish non-execution. Preserve hardware and public identities,
boot ID, Device session, operation UUID, correlation ID and diagnostic
evidence as distinct concepts. No RAM-register persistence or durable history.

## 7. Cancellation, explicit stop and reboot

### Tracked move

Use the common cancellation route with the target operation UUID. On
admission verify that the record can be related to the currently active
movement within the verified boot, serialize with admission, and transmit
the existing `cancel name=move` only when appropriate. A repeated accepted
cancellation does not send another cancel or extend any deadline. Follow
the approved receiver/Backend common response semantics: 202 newly accepted
or already cancelling; 200 confirmed already cancelled; 409 not cancellable
or terminal success/failure; 404 missing UUID. A cancellation that races
with natural completion must report actual attributable terminal outcome.
The simulated stop is instantaneous but the Device must still obtain
evidence, not infer stopped state from the acceptance.

### Untracked move

Proposed typed request for the explicit `stop_move` route:

```json
{
  "operation_id": "dbbd43d9-af56-4bbc-b023-17eef6fc2597",
  "boot_id": "verified-current-hardware-boot"
}
```

The UUID identifies the stop request only. The expected opaque boot ID comes
from the Device's current verified status; it is not an operation ID.
Reject wrong/unknown boot, idle, tracked motion, unverifiable active state
and concurrent stop/reboot without a hardware effect. Admit only a currently
observable untracked move in the expected boot, including after Device restart
or a lost move acceptance whose attribution could not be recovered. A
verified active move without attributable execution evidence is untracked even
if there is a retained unknown operation record. If attribution is recovered,
use tracked cancellation instead. If boot or activity cannot be verified,
neither route admits a stop. Record the stop request before transmitting
`cancel name=move`; verified cessation releases the activity gate but does
not establish the unresolved original operation outcome. The contract has
no execution ID or conditional cancel primitive. This is an
explicit request to stop the currently observed untracked move, not a
guarantee of addressing a particular historical invocation; the Device's
exclusive-control boundary and serialized admission are essential. It is
not race-free fencing against another hardware console/unauthorized client.

A stop operation is not cancellable. After admission, actual completion
can win the race. A verified successful stop request means attributable
cessation is established, with actual terminal move state in the typed result
(e.g. cancelled, succeeded or failed); it does not claim that the stop
caused natural completion or repair a movement failure. A confirmed rejection
that leaves movement active is a failed stop; an ambiguous result is unknown.
Do not automatically resend a lost cancel. Report unknown when actual
cessation or attribution cannot be established, and keep incompatible
commands blocked until cessation is verified. Never fabricate the UUID
or outcome of the pre-existing move.

### Explicit firmware reboot

Expose a separate asynchronous, non-cancellable operation with a new client
UUID. The hardware contract permits explicit reboot while idle or moving,
including a model fault if control remains usable. Reject overlapping
reboot/stop admission or unavailable/unverified control; do not use reboot
as an automatic recovery action. Verify current descriptor/boot before
sending once. After attributable acceptance, old move history is discarded
by the hardware and unresolved move outcomes become unknown rather than
cancelled or succeeded. Position freezes at acceptance and is preserved by
the simulator, but Device must reacquire it in the new boot. Do not replay
reboot or resume motion automatically. Verify boot change and compatible
descriptor/status after reconnect before reporting successful reboot; a boot
change alone without attributable acceptance is not proof that this request
caused it. Reacquire position independently: an active position-read fault
may survive reboot and must not turn a verified reboot into a failed
operation or a fabricated valid position. A lost or unprovable reboot result
remains unknown. The Device process session is unchanged by firmware reboot.
A process restart has a new session and empty register but must not reboot,
restore targets or automatically stop hardware.

## 8. Deployment, configuration and existing infrastructure

Keep independent foreground Device process lifecycle and the existing
`synqaro device init` and `synqaro device run` dispatch by configured simulator
model. Category `mount`, hardware model `fictitious_mount`, stable installation
logical name (example `antenna-1`) distinct from simulator target name (example
`mount-a`), hardware identity, endpoint and Device session. Use an explicitly
provisioned mount simulator target in the selected existing hardware inventory;
no default inventory migration or automatic simulator/NATS startup. Example
invocations, to be verified after implementation:

```sh
synqaro device init antenna-1 --target mount-a --http-port 8083
synqaro device run antenna-1
```

Preserve existing configuration paths and CLI flags (`--config`,
`--device-config`, optional registry/advertise options). Use one lifetime-locked
private JSON file per instance, outside the checkout, existing revision/hash
and deterministic validation components. Define an explicit mount Settings
model; no automatic conversion of receiver/backend files. Persist Device-owned
policy, not hardware target coordinates/boot state. Private HTTP listener,
hardware inventory and broker endpoints/secrets are not public fields.
Hot-update validated group periods/TTL/staleness, health/operation-monitor
periods, retention and log level as existing conventions permit; identity,
target and addresses require restart. Apply persistent revision/hash,
atomic all-or-nothing patch with expected revision, no-op/rejected/failed
pre-save semantics and config publications as approved in #58. Use its
configuration storage, logging and DevicePublisher without changes. Reuse
optional registration from #62; include existing registry inventory and lease
rules, direct HTTP validation and bounded reconnect, not command proxy.

On process shutdown stop local tasks, close hardware connection, publisher
and registration resources, release config lock; do not implicitly cancel,
reboot hardware, stop another process or terminate infrastructure. Preserve
existing receiver/backend behavior, configuration, tests and package separation.

## Verification and acceptance gates

The hardware path was verified in #64, including nominal 20 Hz control
polling and fault scenarios; this is not evidence of a Device API or fan-out.
Add independent tests derived from the design/contract and actual TCP/HTTP
boundaries, rather than mirroring the implementation. Extend the existing
test-only common public-interface conformance cases with a mount case;
do not create production abstractions to share tests.

| Area | Required evidence |
| --- | --- |
| Interface | Common endpoints, explicit typed position/move/stop/reboot schemas, UCUM units, exact target validation before effects, passive HTTP state/health and fresh/cache policy |
| Observations | Atomic pair, independent 50-ms schedules, skip missed slots, timestamps, stale threshold, immediate null on known invalidation; movement/clock/read failures independently exercised |
| Operations | Duplicate UUID and concurrent admission; full range/no wrap/grid/no-distance, cancellation race, failed/timeout outcomes, read fault independent of movement success, lost acceptance and ambiguous history without replay |
| Restart/recovery | Wrong target/descriptor/boot, communication fault, untracked active motion at Device restart, explicit stop with expected boot and no adoption or fabricated attribution after lost move acceptance, tracked vs untracked cancellation, reboot/boot change and independent position recovery including persistent read fault |
| Configuration | Atomic persistence, revision/hash/no-op/failed save, public-field filtering, change notifications and new periods; explicit target and lifetime lock, no existing model config migration |
| Live publication | Real broker and multiple subscribers; self-contained position/state/health, session, sequence, configuration revision, observation timestamps preserved, no polling in publisher, no replay after reconnect |
| Independent failures | Device, hardware, registry and broker outages/restarts distinguishable; other Devices unaffected, standalone control and opt-in lease behavior; no automatic hardware control on Device shutdown |
| Regression and deployment | Focused unit/behavioral/fault tests, real single-host TCP/HTTP/NATS/process tests, framework-only and installed Dummy operation, applicable full regression including opt-in installation; documented commands and limits |

For performance acceptance, measure separately with mount stationary and
in a long active movement, with two or more real NATS subscribers established
before the measured window. Use the 50-ms position defaults under documented
nominal local conditions. Measure at least 100 consecutive scheduled position
acquisition and publication slots (approximately five seconds) in each
condition and verify the expected valid acquisition count, valid consecutive
publication messages received by each subscriber, zero missed request/reply
or subscriber sequence gaps in the nominal window, and correct coherent
values/timestamps. Report actual scheduled/attempted/transmitted/received
counts, distinct/repeated sample timestamps, interval jitter, latency
distribution (hardware response, Device acquisition-to-publication and
subscriber receipt), loss, CPU/load, process topology and relevant clock
provenance. Acquisition and publication are independent; a legitimate
republication may retain its observation time rather than inventing a new
sample. Compare actual wire acquisition counts with one subscriber and
multiple subscribers for the same nominal scheduling window, excluding
startup/bootstrap, explicit fresh GETs and operation/status commands; fan-out
must not add position polls. Record misses under load/faults rather than
hiding them, and verify sequence/freshness/session evidence across outage
and restart. This is a proposed concrete acceptance procedure, not a
universal 50-ms delivery deadline or real-time capacity guarantee.

Use the existing development environment and run the full pytest suite,
including documented opt-in real installation tests when applicable
(`SYNQARO_REAL_INSTALL_TEST=1 .venv/bin/pytest -ra`). Record exact revision,
commands, counts, failures, skipped/unrun tests and prerequisites. Real-broker
tests are not replaced by a controlled transport double. Do not infer
physical conformance, production security, multi-host deployment capacity
or hard real-time guarantees.

## Implementation sequence

After approval of this design, prepare a versioned implementation plan and
advance in small independently tested increments: (1) model-specific instance
configuration and dispatch; (2) validated hardware connection, acquisition and
typed passive interface; (3) operation admission, cancellation, stop, reboot
and recovery; (4) live publication/optional registration, local process
and conformance tests; (5) performance measurements, full applicable regression
and documentation. Exact code-first types and implementation details are
for the plan; any substantive departure from the agreed behavior requires
explicit review rather than silently changing this design or shared specs.

## Source record

Consulted at `main` commit
`498cc2257c5d7ada6c74049dfd56bfa38cac11cb` (2026-12-21). Issue #66 is
open; dependencies #47, #49, #58, #62 and #64 are completed. Contract 0.2
is unchanged from its approved version. The issue #64 measurement verifies
the hardware path only.

| Source | Blob SHA |
| --- | --- |
| AGENTS.md | 86781ada3085470c75368e3af7952f89d7e893a2 |
| docs/device.md | f88bcd796fba6da94647e7546bb02c4eaf48e8e7 |
| docs/device_public_interface.md | 9396b62d98af811b77008b70305795796ab3ccd4 |
| docs/control_system_separation.md | 5a103efeecd9358c0e3f32b0eea00d6414229d65 |
| docs/control_system_installation.md | 0dc4be20644f10b0b506c6051b9343a843dc07e6 |
| docs/ai_project_context.md | bd75f7c286f47f91f675aa3939cf5e81652b611f |
| docs/hardware_protocol.md | ce04fb587cacd6c3a9df7336442e9d2d9fcfa635 |
| docs/device_infrastructure_design.md | 615e2f0134e532e71725b431ace18a1c00de7eb6 |
| docs/device_registry_design.md | 12e82df83145f364b5c26dcca3a5628ff3867601 |
| systems/dummy/contracts/models/fictitious_mount.yaml | dbe6df2a6c00ca054f9d66135654dc6fa000dd8e |
| systems/dummy/docs/fictitious_mount_verification.md | 58b62939daf9a01675373013aeb2c3abac82ee3d |
| systems/dummy/docs/receiver_device_design.md | f7d7c3cbca102976d34701f68e96621d35d0e029 |
| systems/dummy/docs/fictitious_backend_device_design.md | 52fc43a66b9d554aa9b91274313dca894e25d84b |
| systems/dummy/src/synqaro_dummy/devices/cli.py | e6ca4b248248dfa634c801c9a72ad6ae3a8668ea |
| systems/dummy/src/synqaro_dummy/devices/discovery.py | 10be03eef9bd82bd7cf74f4dbe8289ea3d5c2a7b |
| systems/dummy/src/synqaro_dummy/devices/publication.py | 3b14d3d40e91f176c194ba67bbc481e106361300 |
| systems/dummy/src/synqaro_dummy/devices/backend/state.py | de05a9fd34e50f51454aa35d74e2f47a7a180d96 |
| systems/dummy/src/synqaro_dummy/devices/backend/api.py | 79b5b2c0a0e4bd081b0e6fcbdbce76d32aaaa8fd |
| systems/dummy/src/synqaro_dummy/devices/backend/operations.py | 62251a4b166fd697b119be988bddf25bf5fde8da |
| systems/dummy/src/synqaro_dummy/hardware/fictitious_mount/client.py | 19b0231190019b9f0f5ca80c7932e39d0c97cbfd |
| systems/dummy/src/synqaro_dummy/profiles/fictitious_mount.py | a59e083a1ce97c9b263adc47172489e56495f4a1 |

Pending: maintainer review of the exact consolidated draft, including
auxiliary periods, stop request format and evidence-based acceptance details.
Record explicit approval and reviewed revision/commit in issue #66 before
implementation. No hardware-contract or shared architecture change is approved.
