# Fictitious Gaia receiver Device — approved design

**Issue:** [#70](https://github.com/marco-buttu/synqaro/issues/70).
**Revision:** 0.1, approved 2026-12-23.
**Approval:** Marco Buttu (marco-buttu), 2026-12-23 06:43:58 UTC,
[issue #70 approval comment](https://github.com/marco-buttu/synqaro/issues/70#issuecomment-7982660118),
exact reviewed commit [aa4e4b9bb16e90ce6d0266fcde847f31b795cfa9](https://github.com/marco-buttu/synqaro/commit/aa4e4b9bb16e90ce6d0266fcde847f31b795cfa9).
Approved scope is the design as documented at that revision, without
changes to shared infrastructure or public interfaces. No behavior
has changed in this approval metadata update.
**Scope:** Dummy only. The current hardware contract and wire protocol
remain approved and unchanged. This document proposes Device policy,
not new hardware guarantees or common framework rules.

## 1. Purpose and boundary

Demonstrate the agreed Device API against the independent Gaia-inspired
UDP hardware already implemented and verified in #68. Operational
clients use typed HTTP/JSON, discoverable OpenAPI, and Core NATS, just as
for the other Dummy Devices. Neither higher-level clients nor the Device
registry require knowledge of the hardware transport. Keep the typed
Gaia client and simulator unchanged. There is no physical receiver,
verified firmware, physical RF measurement or compatibility claim.

Use the existing separate process model, common public interface,
configuration store, logging, publication, and optional registration.
No mandatory Device base class, generic hardware adapter, new shared
service, new dependency, GUI, orchestration, persistent telemetry,
simulator-management redesign or real-installation scope is proposed.

### Fit and alternatives

| Approach | Consequences |
| --- | --- |
| Model-specific Device with existing typed UDP client and reusable Device components; explicit private endpoint; separate foreground runner | Recommended. Exercises the actual different protocol; leaves the framework, existing Device dispatch and simulator manager untouched. Operators launch the simulator and Device separately. |
| Extend the Dummy CLI and named simulator inventory to route Gaia | Consistent operator commands are desirable, but current CLI uses `ConfigStore` and simulator model registry before selecting a Device. Inventory models are used by the existing TCP worker; registering a UDP model as such would incorrectly imply managed lifecycle. A Dummy CLI-only explicit-endpoint route is feasible, but changes existing dispatch and does not solve manager support. Defer until demonstrated operational need. |
| Translate Gaia into the default hardware protocol or generalize simulator transport now | Adds an extra protocol/session or shared abstractions before proving necessity; would obscure the experiment, duplicate semantics, and require separate maintainer approval. Not selected. |

Evidence: `systems/dummy/src/synqaro_dummy/devices/cli.py`,
`src/simquaro/config.py`, `worker.py` and `server.py` (the latter two
within `src/simquaro/`); existing receiver operations depend on the
default protocol's descriptors, boot identifiers and procedure status.
The typed Gaia library and its contract already cover UDP exchange
correlation and errors independently. Configuration, publication,
logging and registry are decoupled from that protocol. Do not adapt
the approved hardware contract to the assumptions of other Devices.

Consequently this proposal is a Device-level integration, not managed
simulator parity through the existing inventory/CLI. Evidence for
standalone, discovery and coexistence with other Devices is required;
whether standardized simulator lifecycle is necessary remains a
separate follow-up.

## 2. Identity, composition and provisioning

- Package: `synqaro_dummy.devices.gaia_receiver`, with explicit
  model-specific code and thin composition of existing reusable
  mechanisms. No new common Device behavior or wire codec.
- Logical name unique per installation; category `receiver`,
  hardware model `fictitious_gaia_receiver`, Device version `0.1.0`,
  API version `1`; fresh Device session UUID on each process start.
  These version values are initial proposed Device versions, not
  firmware identifiers. `GET /description` includes these fields,
  logical name and `openapi: "/openapi.json"` exactly as expected by
  existing registry composition.
- One process and one owned `GaiaReceiverClient` instance at a time.
  Independently launched simulator, or an isolated test-owned UDP
  fault route; no subprocess spawning, discovery broadcast or
  managing the hardware simulator from the Device.
- Simulator-only for #70. Require literal, concrete IPv4 loopback
  address (127/8, excluding broadcast, validated by the existing
  client as well) and explicit port 1–65535; no default hardware
  port, DNS, remote or production endpoint. Fixed identity alone
  cannot prove that a peer is genuine; use an owned isolated
  simulator and trusted local environment. Do not publish protocol
  requests to other endpoints.
- Model-specific entry point (proposed syntax):
  ```sh
  python -m synqaro_dummy.devices.gaia_receiver init gaia-a --udp-host 127.0.0.1 --udp-port 9100 --http-port 8081
  python -m synqaro_dummy.devices.gaia_receiver run gaia-a
  ```
  Run in the appropriate environment with Dummy installed or its
  source package on the import path; commands above do not start
  the simulator. The operator must use the actual separately
  configured simulator endpoint (9100 is an example).
  Both commands support `--device-config PATH`; `run` accepts
  existing `--registry-url` and `--advertise-url` paired options.
  Defaults for configuration file, locking and naming match existing
  Devices. `init` creates a new file exclusively; no hardware
  probes, NATS, or registry traffic. `run` opens the stored settings
  under lifetime file lock; no `init` or simulator startup side
  effects; start foreground Uvicorn with deterministic cleanup.
  Invalid or mismatched configuration refuses startup. Simulator
  unavailable does not stop the HTTP process from starting.
- Do not advertise `synqaro device init/run` or managed simquaro
  inventory for Gaia in this issue. Existing registration and CLI
  behavior for other models are unchanged. No new default inventory
  target. Real installation (opt-in) is not part of this proposal;
  test packaged imports/source-environment invocation and state
  exactly which environments were verified.

## 3. Typed public interface and units

The common endpoints are `GET /description`, `GET /health`,
`GET /state`, `GET /configuration`, `PATCH /configuration`,
`GET /operations/{operation_id}`, and
`POST /operations/{operation_id}/cancel`. OpenAPI is generated
from typed routes and schemas. Passive endpoints do not issue UDP
requests. No generic command-name endpoint, no wire verb names,
no simulator test controls, no frequency, scan, calibration, reboot,
board reset, or invented procedures.

| Resource | GET (with optional fresh=true) | PUT (operation_id plus value) | Constraints / public UCUM unit |
| --- | --- | --- | --- |
| `/channels/{channel}/drain_code` | read drain code | set drain code | exact integer 0–1023; raw code, no physical unit |
| `/channels/{channel}/gate_code` | read gate code | set gate code | exact integer 0–1023; raw code, no physical unit |
| `/channels/{channel}/enabled` | read enabled flag | set Boolean flag (enable or disable) | strict JSON boolean; no physical unit |
| `/channels/{channel}/drain_current` | read simulated current | none | integer 0 or 25; `mA` |
| `/reference_voltage/{index}` | read reference voltage | none | number 2.5 or 5 according to index; `V` |
| `/adc_temperature/{index}` | read ADC temperature | none | integer 32 or 34 according to index; `Cel` |

Property tokens match the contract IDs, timing group names and NATS
subjects exactly. All channel path indices 1–10, board indices 1–2; validation
before admission, no coercion of strings, Booleans or fractional
JSON numbers into raw code integers, no rounding or clamping.
Require canonical positive decimal path indices (no noncanonical
leading zeros or signs), strict extra-field rejection and the
common client-supplied UUID. Declare physical units as case-sensitive
OpenAPI `x-unit` on typed values, including list entries and
operation schema where applicable. The three units above are a
proposal for Dummy's model-relevant system conventions. Raw DAC
codes are not voltages, enabled is not a physical quantity.
Expose identity and board label as validated read-only hardware
identification in `GET /state` through the status group, not
static configuration or invented firmware/build/boot ID. Use
individually validated identity and name readings during setup and
revalidation; no writable identity or special wire interface.

Read response is a typed observation:
`value`, `quality` (valid, stale, invalid, unavailable),
`acquired_at`, `received_at`, `reason`; carry source index in
the group entry or path context. `acquired_at` always null:
Gaia supplies no hardware timestamp. `received_at` records
UTC time when the Device receives the typed result, not an
instrument sample time or a kernel datagram timestamp. No
clock-trust claim. Use monotonic age/scheduling/deadlines.
An unavailable, malformed, invalidated or never acquired value
is null. Stale retains only the last verified value with
original timestamps; do not invent zero. Successful read can
be valid without a known acquisition time. No duplicate cache.

## 4. Observations and state ownership

Keep one authoritative sample per indexed property: 40 channel
samples and four board samples. Maintain typed passive snapshot
groups `drain_code`, `gate_code`, `enabled`, `drain_current`
(each ten indexed observations), `reference_voltage`,
`adc_temperature` (each two), and `status`. Each indexed
entry has its own value, quality, time and diagnostic reason.
Group value is a collection of individual observations, never
a single simultaneous physical acquisition or assumed validity
of all entries. Do not label the whole group valid because one
member succeeded. Use the same schemas/units for HTTP and NATS.
Snapshot also includes Device session and configuration revision.
The status group includes individual identity/name observations,
known affected channel faults, write-inhibited channel IDs and
their unresolved operation IDs; fault knowledge is observed,
not a complete hardware health report. Separate Device-derived
status metadata from sampled hardware observations. All status
information is passive. No cached initial simulator defaults.

Settings per group:

| Group | Acquisition period ms | Publication period ms | Cache TTL ms | Stale after ms |
| --- | ---: | ---: | ---: | ---: |
| Four channel property groups (each index scheduled independently) | 5000 | 1000 | 500 | 15000 |
| Two board property groups (each index separately) | 5000 | 1000 | 500 | 15000 |
| Identity and board name (each independently, status group) | 5000 | 1000 | 500 | 15000 |

Defaults are starting policy, not measured deadlines. Health
publication 1000 ms. All four intervals are separately configurable,
not hardware characteristics. Cache TTL zero disables reuse.
Period values positive strict integers; TTL non-negative, all
bounded by one day as other Dummy Devices. A known invalidation
overrides TTL and freshness. Do not acquire merely to publish.

Use one bounded fair acquisition scheduler rather than 44 competing
in-flight tasks. Schedule each index separately using monotonic
deadlines, stagger initial deadlines, rotate through due items
fairly; skip missed intervals instead of building a backlog.
Hot period changes rebase from last completed/dispatched acquisition
without burst catch-up; acquisition and NATS publication independent.
No claim of a guaranteed scan time: with 500 ms timeout, 44 property exchanges
could take 22 s (46 exchanges including separate identity/name
reads could take 23 s), so stop a failed-peer sweep and revalidate identity
before resuming, and allow stale/unavailable values when overloaded.
When a periodic item is due after a fresh HTTP exchange or write,
reserve the next due periodic exchange before any new unreserved
HTTP exchange. A single write already admitted retains priority;
a new write may reserve while that periodic read is in flight.
Rotate due indices and yield between exchanges; sustained HTTP
requests cannot indefinitely crowd out due periodic work. Busy
requests are rejected, not queued. No hard scheduling guarantee.
Startup/recovery identity probes take priority over periodic samples;
do not run an entire group as one exclusive lock.

HTTP reads normally reuse a valid observation within TTL; otherwise
perform one fresh acquisition; fresh=true always bypasses reuse.
No UDP if unavailable due to pre-admission identity/closing state.
If the single exchange arbiter is busy, a fresh read receives a
structured 409 BUSY (unless a reusable observation is available and
fresh=false). Never silently return an invalid cache. Hardware read
failure after admission invalidates the appropriate observation in
passive state and returns a structured non-success diagnostic (see
section 6), rather than a fabricated observation.
When a successful read provides a new value, acquisition and receipt
metadata are updated once; passive snapshots, cache hits, repeated
NATS publications do not modify them.

A validated write ACK confirms the requested effect at execution,
not an observation of a current value. Return a verified operation
result from the contract, not an assumed readback. Immediately
invalidate the affected code observation, or the enabled and
drain-current observations for an enable/disable write. Leave
other properties unchanged except where independent fault or
connection evidence requires invalidation. No inferred current
from enable state, no fabricated acquisition timestamp. Subsequent
scheduled or explicit fresh reads populate the authoritative sample.
Apply the same invalidation to potentially affected properties
on an unknown write outcome. A known rejection has no write effect;
invalidate only if its independent diagnostic evidence requires it.

## 5. Admission, operations and uncertainty

Use four effective modifying wire commands through the three typed
PUT endpoints. Names for Device operation records are
`set_drain_code`, `set_gate_code`, `set_enabled`. Parameters
contain channel and typed requested value; result on success contains
channel and applied requested value confirmed by ACK. Expose no
success result for a rejection, local failure, or unknown status.

Client UUID is distinct from the wire UUID; atomically register
accepted IDs before any send. Duplicate retained ID => 409
`DUPLICATE_OPERATION_ID` even if inputs differ; no new transmission.
Reject invalid, not-ready, busy or write-inhibited requests before
admission; pre-admission rejections are not registered. Duplicate
lookup for a well-formed request precedes state admission checks.
Single admitted modifying operation at a time. If a periodic/fresh
read is in flight, the one reserved accepted operation may wait
only for that already-started bounded exchange, and has priority
at the next boundary. Do not admit a second modifying operation
or queue further reads; return BUSY, with no effect. Commit read
results, readiness/fault changes, sample invalidation and write
inhibition, and terminal operation updates synchronously without an
await before releasing exchange ownership or allowing another
acquisition/admission. Passive state and cache reads must not see
a partially updated result. Recheck
identity/readiness, closing and channel inhibition before send;
a failed recheck after registration yields a retained failed
operation with known no-send evidence. In particular, if the
previous read failed and invalidated readiness, do not wait for
identity recovery or send the reserved write later. No implicit
modifying queue.
Every admitted operation uses a retained task shielded from HTTP
caller cancellation/disconnect; HTTP disconnect does not cancel
execution or discard evidence. Scope a result to the original
operation even if caller retries a request.

Maintain the agreed in-memory register with accepted/running/
succeeded/failed/unknown statuses, parameters, UTC timestamps,
result, structured error, correlation ID, and cancellable=false.
Never claim asynchronous cancellability or fake progress.
`GET /operations/{id}` returns the record, or 404 if missing;
`POST /operations/{id}/cancel` always returns 409 NOT_CANCELLABLE
for a known record, 404 for unknown ID; no UDP. Short normal
PUT waits for verified result. 200 succeeded, 502 failed/unknown
after admission (409 for known hardware-fault rejection), using
the operation response model; admission errors use structured
error response. HTTP 200 for an operation lookup does not imply
successful execution. Rejected requests cannot alter hardware.
Use common operation update publication on every transition.

Outcome policy:

| Evidence | Operation status | State / write policy |
| --- | --- | --- |
| Valid ACK for selected channel | succeeded | invalidate affected observations, allow further admissible writes |
| Pre-send rejection or validated remote error | failed (if admitted) | preserve no-effect evidence and remote code; no uncertainty latch for this write |
| Timeout after send attempt, socket failure after attempt, matching invalid payload, local close/cancellation after attempt, or lacking attributable terminal evidence after possible send | unknown | invalidate affected observations; inhibit all modifying operations on that channel for this Device session |
| Later valid fresh read (possibly equals requested value) | original remains unknown | update actual observation only; do not clear inhibition or infer execution/cessation |
| Socket reopen, connectivity/identity recovery | original remains unknown | restore admissible reads and unaffected-channel operations; do not clear inhibition |

There is no protocol proof of cessation for an unresolved datagram:
it can arrive after a readback or after local socket replacement.
The 1024-entry FIFO is bounded and is not an exactly-once or
ordering guarantee. Even a previously acknowledged datagram may
be duplicated and processed after FIFO eviction or simulator restart;
this Device cannot fence that traffic or other independent writers.
A channel-local latch is conservative:
different channels are independent under the contract; block
subsequent writes on the entire affected channel, not just the
same property, and keep reads plus unrelated channels usable.
Do not automatically resend or use a compensating command.
A new actual sample may be valid for its observation instant
even while its channel is inhibited; always publish the
unresolved operation/channel status distinctly. Force fresh reads
rather than cache reuse for inhibited channels (passive snapshots
remain passive); do not claim the observed state is stable.

Retain active and unresolved unknown records without eviction,
independent of retention settings; never turn unknown into failed
or succeeded solely from a clock/readback. Completed known records
retain up to 24 h / 1000 by default, both configurable; evict
oldest eligible records when age or count requires; ID reuse
after eviction/restart is not protected. The total may exceed a
configured count when unresolved or active records require preservation;
at most one unresolved write per channel is admitted in a session.
No durable operation register or cross-process quarantine is
proposed. No public or automatic clearance of an inhibited
channel in this session, including on apparently identical
hardware identity after simulator restart.

**Recovery limit and operator procedure:** ordinary connection
recovery is supported automatically through fresh identity probes;
the write quarantine is intentionally not automatically recovered.
The process must never present its own restart as proof that the
old command did not execute. Volatile register and latch reset at
a new process, as specified for the prototype. After an uncertain
write, do not restart against the same possibly affected endpoint
to circumvent inhibition. For this simulator-only prototype,
stop/isolate the old simulator and fault route, ensure no pending
traffic can reach a newly launched isolated simulator on a
different unused address/port, then provision/update the Device
endpoint offline and start a new Device session. Verify the new
session's observed state; original operation is permanently
unattributable. This is an operator-controlled test-environment
procedure, not verified proof of recovery on arbitrary networks
or physical hardware. A durable interlock or protocol-level
fence would need a separate proposal if required by an actual
deployment.

## 6. Connectivity, errors and health

Startup remains passive to callers while a background task opens
the client and reads the exact identity and board label declared
by the contract. No handshake/status or boot-ID command exists.
Only after both match enable normal polling/commands; identity
and name are separately sampled (not a coherent sample).
No fabricated firmware revision, general status, or restart
detection. `connected` represents currently observed valid
interaction with the verified peer, not a TCP connection or
proof of future reachability. Periodic identity/name or other
fresh exchanges expose loss. Valid remote channel errors are
evidence of a responding peer. A timeout or correlated invalid
response invalidates observations conservatively, sets
connected=false/ready=false, requires fresh identity/name;
other remote validated errors are known rejections, not a
transport failure; a rejected read makes that sample unavailable. Socket error forces explicit client
`reopen()` (or fresh instance if permanently closed) before
fresh identity validation. The Device schedules recovery no more
frequently than once per 1000 ms after a failed attempt; an
identity validation attempt is bounded by two client calls.
Recovery is not replay; never repeat an application write
or automatically clear an unknown operation/channel. If
revalidation fails, remain reachable but not ready.

Known channel fault 1100: preserve remote code/symbol and
invalidate all four observations for that channel as unavailable;
keep recorded channel fault until fresh successful bias-channel
read establishes that condition is no longer observed; do not
restore other samples or clear an unrelated unknown-write latch.
No writes against a currently known faulted channel until
fresh bias read succeeds; reject before admission with 409
HARDWARE_FAULT. Other channels and board reads continue.
Absence of a global status command means global hardware health
is "unknown" unless there is currently a known channel fault
("fault"); do not translate no observed failures into hardware
certification. After communication loss prior fault evidence
becomes last-known, not currently established; report that
distinction, retain the affected channel's fault write inhibition
until a fresh successful bias read, and preserve write latches.
Normal availability of a verified session does not guarantee
every channel is ready or every value fresh.

`GET /health`: existing typed device healthy/degraded/unhealthy,
ready Boolean, hardware connected/health and NATS connected/
disconnected semantics. Device ready when identity validated,
not closing or fatally failed, irrespective of NATS or registry
availability; individual operation preconditions still apply.
Device degraded when verified peer unavailable, NATS down,
known channel fault or unresolved write; healthy when ready
and none of those conditions applies. Unhealthy only for
internal fatal Device error (no new hardware effects).
Status carries channel-specific fault and write inhibition.
HTTP description/state/health/operation/configuration reads
continue without probing hardware.

Use structured errors with category, code, readable message,
UTC timestamp, correlation ID and safe details. Error response
models also apply to validation and config failures. Preserve
remote code/symbol and failed wire request ID available from
Gaia exception metadata; distinguish `not_sent`, `rejected`,
`unknown`; no endpoint, credentials or raw untrusted payload
leakage. The existing successful typed calls return a value,
not a wire request ID or kernel receipt timestamp: do not
invent either. Correlate successful Device operation ID and
HTTP correlation with the single typed invocation/ACK; on
failed exchanges include wire ID when supplied. Full raw
successful-wire tracing is not claimed and would need a
separate model-client evidence decision if required.

| Condition | Category / code | HTTP for pre-admission / read |
| --- | --- | --- |
| Invalid typed inputs | VALIDATION / INVALID_REQUEST | 422 |
| Missing recorded operation | STATE / OPERATION_NOT_FOUND | 404 |
| Duplicate ID or busy | STATE / DUPLICATE_OPERATION_ID or BUSY | 409 |
| Known fault or channel inhibition | HARDWARE / HARDWARE_FAULT or STATE / WRITE_OUTCOME_UNKNOWN | 409 on write; reads allowed despite inhibition |
| Identity not verified, peer unavailable | COMMUNICATION / DEVICE_NOT_READY | 503 |
| Valid remote rejection 1100 | HARDWARE / HARDWARE_FAULT | 502 for failed read; operation result 409 for admitted write |
| Other validated remote error pairs (unexpected given typed validation) | PROTOCOL / GAIA_REMOTE_REJECTION | 502 |
| Timeout, socket closed/failure | COMMUNICATION / GAIA_TIMEOUT, GAIA_SOCKET_ERROR, GAIA_CLOSED | 502 after read admission |
| Matching invalid reply | PROTOCOL / GAIA_PROTOCOL_ERROR | 502 |
| Unexpected internal defect | INTERNAL / INTERNAL_FAILURE | 500 |

For read failures after admission, return structured error with
the affected null observation available through passive state;
do not return a success-labeled read or drop diagnostic context.
For admitted writes use the operation body (including structured
error and outcome), with statuses from section 5 and 500 for an
internal error if the operation record remains inspectable;
an exception after possible send cannot prove non-execution.
If admission proves no transmission, map known failure, not
unknown. Process external shutdown conservatively and preserve
known execution metadata while observable; local close is not
hardware cancellation. Avoid reporting private configuration
values in validation/logs; use structured standard JSON logging
with operation and correlation IDs, state transitions, errors,
revalidation and configuration changes. No per-sample INFO logs.

## 7. Configuration and close

Reuse `synqaro.device.configuration.ConfigurationStore`,
`default_path`, private file/revision/hash semantics; use the
same lock for full foreground process lifetime. Proposed fields:

- Private name, fixed hardware_model, explicit UDP host/port,
  positive bounded integer timeout ms (default 500; max 60000),
  HTTP host/port (127.0.0.1, 8080 defaults, require numeric
  loopback for this simulator-only prototype), NATS URL
  (nats://127.0.0.1:4222 default), standard log level INFO.
  Registry URLs paired run-time arguments, never public.
  Identity, hardware endpoint, timeout, listener, infrastructure
  and log settings are restart-required. Do not make them hot.
- Seven timing groups in section 4, health period, operation
  retention seconds/count. Match existing bounded settings
  (retention 1–31,536,000 s, count 1–1,000,000). Public values
  include effective timings, health cadence, retention and
  configuration revision; private fields/hash never exposed.
  Hot-edit only timing groups and health cadence via PATCH;
  retention is changed offline with restart (unless later
  separately approved). Validate strict fields including
  rejected explicit nulls/unknown fields; no partially applied
  PATCH. Same-revision checks, no increment on no-op/rejection,
  atomic save then activation, saved manual edit revision
  reconciliation, failure does not fabricate rollback. Use
  existing store semantics rather than duplicate persistence.
- No new history/security service or durability promise.
  Applied timing changes affect future acquisition/publication
  and age policy; no queued backlog, private target changes or
  uncertainty clearance via configuration PATCH. Config edit
  notifications on effective change only.

Set Uvicorn's graceful HTTP-handler drain budget to 2 s; caller
handler cancellation must not cancel a retained operation. At
Device close, stop admission and new polling immediately. Fail
a reserved, not-yet-started write with not_sent evidence (never
start it during shutdown). Close the client immediately rather
than waiting up to a 60 s exchange deadline; a just-completed
validated ACK/error is preserved, otherwise the active exchange
reports not_sent/unknown using the client metadata. Await
shielded local socket release and retained-task accounting,
with a 2 s cleanup observation budget on a cooperative event
loop; log a cleanup failure if exceeded, do not claim it
completed or start another operation. Do not interrupt the
client's shielded socket cleanup or retry a write. The 2 s
budget is not a hard OS shutdown guarantee. Stop NATS and
optional registry with their existing bounded cleanup
mechanisms; release the config lock only when the process
exits its lifetime context. Do not stop the independently managed simulator, NATS or
other Device processes. No replay or state resurrection after
process restart. A process stop cannot expose a volatile
operation afterward.

## 8. Publication and registry

Reuse DummyPublisher / DevicePublisher (or compose the existing
DevicePublisher directly within Dummy if the per-index status
serialization needs an explicit callback), not a new publisher
or modified shared transport. Static group names from section 4;
NATS subjects `state.receiver.<name>.<group>`,
`health.receiver.<name>`, `operations.receiver.<name>`,
`configuration.receiver.<name>`. Nested observations carry
individual times and qualities, not a group-level fabricated
sample time. Include common session, schema version, sequence,
publication time and effective configuration revision (on state).
Publish passive samples periodically even unchanged, no new UDP
to publish. Operation transitions and effective config changes
notify; drop disconnected events, no durable delivery, queue
replay or guarantee of operation event receipt. On NATS recovery
fresh passive snapshots and health publish; HTTP operations and
state remain authoritative. Registry worker reused via
`devices/discovery.py`: optional paired origins, advertise only
after exact own HTTP description readiness, independent of
hardware/NATS health, bounded lease/renew/release, no control
traffic through registry. No Core model allowlist or registry
schema change. A registry outage must not affect hardware,
HTTP or NATS; recover through existing registration mechanism.

## 9. Verification and issue tasks

Implement and verify only after explicit maintainer approval.
Design and the subsequent plan are distinct from implementation.

| Issue task | Verification boundary |
| --- | --- |
| 1 Design | Peer review this exact draft with contract, existing interface, code, source revisions, operational scope and explicit approval. |
| 2 Configuration/lifecycle | Private strict settings and endpoints; exact identity; simulator missing, wrong response, startup/recovery, close, locks/no unintended traffic, foreground process. Existing manager and framework unchanged. |
| 3 Commands/state/health | Actual typed API calls over owned UDP; raw code 0/1023, invalid 0/11 indices, fractional/coerced inputs, enabled/disable effect/current between 0/25 and retained codes, unaffected channel, fixed board values; independent readback; no unsupported capability, passive APIs, quality/age/no timestamp invention, ACK invalidation, no overlapping exchange, busy and duplicate IDs, cancellation refusal. |
| 4 Failures/unknown | Real isolated routed UDP lost request versus lost response, delayed original write after readback, wrong peer/ID, duplicate/corrupt replies, timeout, socket error/reopen, remote fault and channel isolation, caller disconnect/shutdown, no resend, retain unchanged unknown and inhibit affected channel even after read/revalidation; other channels work. Fresh simulator on isolated distinct endpoint for operator procedure; no claim of cross-process interlock. |
| 5 Publication/registry | Existing NATS/registry machinery and real broker/registry tests; sequences/sessions/config revision, per-index qualities, no UDP from publication, NATS outage leaves commands available, registry outage leaves HTTP/hardware/NATS independent, no replay, eventual recovery and lease release. |
| 6 Standalone/multi-Device | Independent actual processes (Gaia plus a default-protocol Dummy Device) against separately owned ephemeral endpoints, same public interface and discovery, independently observed state/commands, one process or hardware outage doesn't break other, no endpoint leaks. Run existing hardware/Device tests and full default pytest suite, report warning/skips and prerequisites. |
| 7 Documentation | Actual launch/configuration examples, API/discovery/operation/readback, test evidence, decisions versus guarantees, shared framework diff review and limitations. |

Tests use independent literal oracles from the approved hardware
contract, actual owned loopback resources, real code paths and
fault route where relevant; use controlled clocks/barriers for
timing races, no flaky retries or derived expectations from the
production codec. Test both typed HTTP and wire behavior where
needed; separate hardware #68 validation from Device-level tests.
Run relevant tests plus existing Gaia tests, contract validator
and full applicable regression from `bash install.sh --dev`
environment; record full test outputs and exact commit. Real
pip/venv opt-in tests and physical hardware are not claimed;
report unavailable dependencies/Chrome/NATS and unrun tests
accurately. Verify the common framework, shared protocol, existing
models and simulator manager remained unchanged; if unanticipated
gap is found, stop and propose a separate change.

## 10. Source record and approval gate

Read at exact base commit
`d0f363a015eb50e2a4af53e4272fe685c67b50fa` on main and
fix-issue-70, verified when beginning Task 1. Previous issue #68
closed and PR #69 merged; approved hardware revision 0.1 and wire
version 1 unchanged. The issue #68
[approval comment](https://github.com/marco-buttu/synqaro/issues/68#issuecomment-7944014427)
covers only hardware behavior and its standalone verification.

The following exact source blobs record the principal inputs.
The current instructions govern; older model-specific decisions
are evidence and conventions, not blanket new framework policy.

| Repository path | Git blob |
| --- | --- |
| `AGENTS.md` | `86781ada3085470c75368e3af7952f89d7e893a2` |
| `README.md` | `36e8856884ad8b60d7d5976f1183a826c27f6702` |
| `docs/ai_project_context.md` | `bd75f7c286f47f91f675aa3939cf5e81652b611f` |
| `docs/hardware_integration_workflow.md` | `967b992a9555c41d2d4acca4510b4d1116f3f30a` |
| `docs/hardware_contract.md` | `dd54462a85d3b72d2847e4db5832faf494502186` |
| `contracts/README.md` | `3e37a5f1101191991d6f2e3e033638121ec37e75` |
| `contracts/schema-v1.json` | `b11eb1ff8eda606335903077a6423e064c78daa3` |
| `docs/device.md` | `f88bcd796fba6da94647e7546bb02c4eaf48e8e7` |
| `docs/device_public_interface.md` | `9396b62d98af811b77008b70305795796ab3ccd4` |
| `docs/control_system_separation.md` | `5a103efeecd9358c0e3f32b0eea00d6414229d65` |
| `docs/control_system_installation.md` | `0dc4be20644f10b0b506c6051b9343a843dc07e6` |
| `docs/device_registry_design.md` | `12e82df83145f364b5c26dcca3a5628ff3867601` |
| `docs/device_registry.md` | `90f744a8043869ea388b65a734b6905686a1042d` |
| `systems/dummy/docs/receiver_device_design.md` | `f7d7c3cbca102976d34701f68e96621d35d0e029` |
| `systems/dummy/docs/receiver_device_implementation.md` | `1b811c8ea0968ae9e8b498470894a5be858a6ed4` |
| `systems/dummy/docs/fictitious_backend_device_design.md` | `52fc43a66b9d554aa9b91274313dca894e25d84b` |
| `systems/dummy/docs/fictitious_gaia_receiver_protocol.md` | `f4168fe2e40f3148da5cd87adc6fc08491fff423` |
| `systems/dummy/contracts/models/fictitious_gaia_receiver.yaml` | `f54a98cf296d0f43faf625758939c4058613cf32` |
| `systems/dummy/docs/fictitious_gaia_receiver_verification.md` | `4614d259c3db6fc9d963e9355bd0329b009f1f16` |
| `systems/dummy/src/synqaro_dummy/devices/cli.py` | `e13a2fb616cc4fd13b4919b1027bd2a7318e994b` |
| `systems/dummy/src/synqaro_dummy/devices/discovery.py` | `10be03eef9bd82bd7cf74f4dbe8289ea3d5c2a7b` |
| `systems/dummy/src/synqaro_dummy/devices/publication.py` | `3b14d3d40e91f176c194ba67bbc481e106361300` |
| `systems/dummy/src/synqaro_dummy/devices/receiver/config.py` | `529c3145f7d5fef120da5169cf638987a6a2359e` |
| `systems/dummy/src/synqaro_dummy/devices/receiver/state.py` | `a35a29ae298275746711650231691e8741c278d8` |
| `systems/dummy/src/synqaro_dummy/devices/receiver/api.py` | `e5988c42222a7457d96855ab9180bf24b7f342e4` |
| `systems/dummy/src/synqaro_dummy/devices/receiver/operations.py` | `aa231ae3d7f46c6a6f6b822909e2994928552952` |
| `systems/dummy/src/synqaro_dummy/devices/mount/config.py` | `fd422d6c170273f0fbdd3a76ebf0259353c4b1e0` |
| `systems/dummy/src/synqaro_dummy/devices/mount/state.py` | `84abfed895857d7777079e68792196a1779249b4` |
| `systems/dummy/src/synqaro_dummy/devices/mount/operations.py` | `d86dfd9494dda34f5e12ce42e4c24efe9bdd31fa` |
| `src/synqaro/device/configuration.py` | `210760f353aa06b55755f5ef0b7bb8a2a4c7a409` |
| `src/synqaro/device/publication.py` | `21766400045d33ad61c5753a803511bb32518619` |
| `src/synqaro/device/logging.py` | `0f5dfeb60e788701299c50a8600d6bb21a289109` |
| `src/simquaro/config.py` | `253632d662cede1e63bb12fa29609e2ba2aa912f` |
| `src/simquaro/worker.py` | `78f11651daa10218dc9c954325863c8286be2b8c` |
| `src/simquaro/server.py` | `353de18966f271a85de1a6a64ee5a1c1f83bdcf0` |
| `systems/dummy/src/synqaro_dummy/hardware/fictitious_gaia_receiver/client.py` | `47dc043fbad80e992b2e1d7f43f4e678282a3664` |
| `systems/dummy/src/synqaro_dummy/hardware/fictitious_gaia_receiver/protocol.py` | `9f87fd378aeb7882e3ba4a9b5e220e116e94ed70` |
| `systems/dummy/src/synqaro_dummy/hardware/fictitious_gaia_receiver/model.py` | `e2bf3642c8b212aa1b8d970b972611ce2fc431a7` |

An independent builder review found no contract or public-interface
blocker. Clarified atomic outcome/admission updates, exact property
tokens, non-atomic groups, fair periodic scheduling, shutdown of a
reserved unsent write and delayed duplicates after replay eviction.

No implementation or tests have yet been added or executed for
#70. The maintainer approved the exact revision and its documented
scope, including the unit conventions, standalone runner and
unknown-write containment/recovery limit. Approval enables a
detailed implementation plan, not a shared-infrastructure change.
Review and authorize the plan before implementation.
