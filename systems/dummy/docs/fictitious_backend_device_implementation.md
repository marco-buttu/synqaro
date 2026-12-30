# Fictitious backend Device — implementation record

**Issue:** [#49](https://github.com/marco-buttu/synqaro/issues/49).
**Authority:** [approved Device design](fictitious_backend_device_design.md).
**Status:** phase 6 (final review, acceptance tests and operating guide); final
simulator-only acceptance checks passed as reported by the maintainer. See the [operator guide](fictitious_backend_device_reference.md)
and [final review and verification record](fictitious_backend_device_verification.md).

## Phase 2: provisioning and startup

Dummy selects the concrete Device by the model of the target in the selected
inventory. The framework's existing Device CLI registration is unchanged.
Neither a shared Device runtime nor a new registry is introduced. The existing
receiver policy format remains unchanged. The backend configuration includes a
required `hardware_model: "fictitious_backend"` discriminator in addition to the
logical target; an incompatible configuration is rejected rather than converted.
On run, the dispatch reads the target as a routing hint and the selected store
validates that hint under its lifetime lock before updating the revision/hash.
Only explicitly configured simulator targets are supported.

New Dummy inventories include `backend-a`. See the [hardware reference](fictitious_backend_reference.md)
for adding it to an older saved inventory. Use `--config PATH` only when selecting
an alternative inventory.
For example, from a development environment with Dummy associated, or after
installing the updated package:

```sh
synqaro device init spectrometer-a --target backend-a --http-port 8080
synqaro device run spectrometer-a
```

Use the existing `--device-config PATH` option for an alternate instance file.
Provisioning neither launches services nor modifies hardware settings. The process
runs in the foreground, holds the configuration lock throughout its lifetime,
uses a new session UUID on restart, and shuts down on SIGINT or SIGTERM. Use a
separate HTTP port if another Device is running.

At this phase the exposed HTTP routes are `/description`, `/health`,
`/configuration` (GET and PATCH), and generated OpenAPI/documentation. The
health response is explicitly degraded/not ready with hardware and NATS
unconnected. The hardware connection, observations, operation routes and
publication are intentionally absent until the following implementation phases.
Do not use this intermediate implementation to control hardware. No simulator,
control/data connection or NATS client is started by this phase.

The backend policy has separate `settings`, `status` and `diagnostics` timing
objects, health and operation-monitor periods, retention limits and logging
level as approved. It uses the receiver's existing private-file, deterministic
hash, revision and atomic-save conventions without introducing shared runtime
abstractions. The public configuration exposes only hot policy and its revision;
physical settings and private infrastructure details are not included. Logging
level changes take effect in the process before the successful PATCH response;
the timing and retention settings will be consumed by the subsequent runtime
implementation. NATS configuration notifications follow in the publication
phase. No hardware operating settings are restored or persisted here.

## Phase 2 verification

New tests cover defaults, policy validation, revision and hash behavior, failure
before save commit, private configuration, HTTP policy changes, explicit target
selection, cross-model rejection, physical-target rejection, process lock,
session changes and clean SIGINT/SIGTERM shutdown. They also verify that this
intermediate Device opens no hardware or data-plane connection and no broker
connection. The existing receiver read-side provisioning and framework
registration tests remain unchanged.

Run from the repository root using the development environment:

```sh
.venv/bin/pytest systems/dummy/tests/dummy_tests/devices/test_backend_provisioning.py
.venv/bin/pytest systems/dummy/tests/dummy_tests/devices/test_receiver_read_side.py
.venv/bin/pytest tests/synqaro/test_control_system.py
.venv/bin/pytest
```

Agent-side checks used a reconstructed checkout from the supplied archive and
patches, with relevant source blobs compared to the published phase 1 commit
`99da7e088bd7f793610bf54dcaf9866aa7a6547b`. The 22 new tests, 12 selected receiver
read-side configuration/provisioning tests, and 9 framework control-system tests
passed there. A wider Device test invocation exceeded the execution time limit;
it is not a completed regression result. NATS Python dependency is absent in the
agent environment. Full verification on the maintainer's actual checkout and
installed-system verification remain pending; no full-suite success, hardware
control readiness, or complete Device conformance is claimed.

## Phase 3: control-plane read side

The Device uses the backend's existing model-specific managed control client.
At this increment it is read-only; no hardware-modifying commands, operation
register, NATS publisher or scientific data subscriptions are started. Normal
command readiness therefore remains false and Device health remains degraded
unless an internal acquisition task fails. Hardware connection and observed
hardware health are reported independently.

The state response contains `settings`, `status` (general status and current
acquisition identity), and `diagnostics`. Each observation has its own value,
quality, reason, diagnostic code and receipt time. Property reads do not report
hardware acquisition time because the approved control contract supplies none.
The nine property GET routes share those observations; `fresh=true` bypasses
reuse. Three independent acquisition loops serialize hardware requests and skip
missed instants. Fresh reads also verify general status to identify known boot
changes; this may update general status more often than its own polling period.
There is no claim that the groups form an atomic hardware snapshot. Passive
state and health queries do not issue hardware requests. Disconnection and known
boot changes invalidate old values; an invalid or unavailable observation does
not masquerade as a previous value. In this read-only increment a disconnected
managed client can be replaced without replaying any hardware operation. The
subsequent command/recovery phase must preserve unresolved modifying outcomes.

`GET /data_endpoint` reuses fresh descriptor and status validation on the same
control session. It returns only host, data port, hardware identity, boot identity
and SQDP version. Unverified discovery returns a structured 503 error. Data
consumers use the existing data-only SQDP client; the Device does not subscribe.

The patch includes tests for validated wire values, cache/stale boundaries,
passive HTTP, real simulator property observations, data endpoint discovery,
unavailable control and known boot changes, plus updated isolated lifecycle
fixtures. Test execution against the complete checkout remains pending. The
patch was prepared against commit `19ae7ab9b8fcfec1af780ad1f73ba75a26fc3d40`.
No operation or publication conformance is claimed.

```sh
.venv/bin/pytest systems/dummy/tests/dummy_tests/devices/test_backend_read_side.py \
  systems/dummy/tests/dummy_tests/devices/test_backend_provisioning.py
```

## Phase 4a: synchronous setting operations and retained outcomes

This increment adds `PUT /bandwidth`, `PUT /channels`, `PUT /integration_time`,
`GET /operations/{operation_id}` and the common cancellation route for these
non-cancellable setting operations. Each PUT requires an exact JSON integer
and a new client-supplied UUID. The model-specific schema rejects off-grid,
fractional, boolean, duplicate and unknown fields before admission. The
existing managed client is now writable; only the three typed setting routes
can initiate effects. No generic command dispatcher is exposed.

Admission is serialized with other writes and control-plane observations. It
requires a usable session, verified idle hardware and current settings; it
rejects conflicting or unresolved work without recording or sending a command.
An operation is registered before transmission. The admitted task is shielded
from HTTP caller cancellation. A successful hardware acknowledgment and a
matching fresh read-back in the same validated control session and hardware boot
are required for success. Invalidate all setting observations before the write,
including derived spectral resolution. A confirmed hardware error remains a
failed operation with the original code and request evidence. A lost or unusable
reply or unverified read-back remains `unknown`, not a guessed success or a
replayed write. The HTTP PUT returns 200 on verified success, 409 on conflicting
work or duplicate IDs, 422 on invalid input, 503 on unavailable admission and
502 with the retained operation on other execution failures or unknown outcomes.

The monitor refreshes current status and all effective settings after uncertain
writes and only releases the reservation when cessation and writable recovery
are verified. The outcome remains `unknown` even when the setting now matches.
Retain terminal and cessation-verified unknown records according to the approved
age/count policy. Active or unresolved records are not evicted. Queries of the
register are passive. A cancellation request for a setting returns 409 without
sending a hardware command; a missing operation returns 404. Records are scoped
to this Device process and are not persisted or an exactly-once guarantee.

The maintainer reported that the phase 3 tests passed. The tests added here
exercise real simulator settings, strict request validation, retained operation
queries, duplicate and concurrent admission, confirmed hardware failure,
retention and uncertain response handling. No full-suite or real-simulator
verification of phase 4a is claimed until those tests are executed in the
maintainer's checkout. `ready` deliberately remains false for the incomplete
Device; its three setting routes are usable under their own admission checks.
The next increment implements single and continuous acquisition, tracked and
untracked cancellation, reboot and their operation recovery semantics. NATS
publication remains a separate phase. No shared interface or protocol change,
scientific data subscription or generic Device runtime is introduced.

```sh
.venv/bin/pytest systems/dummy/tests/dummy_tests/devices/test_backend_setting_operations.py \
  systems/dummy/tests/dummy_tests/devices/test_backend_read_side.py \
  systems/dummy/tests/dummy_tests/devices/test_backend_provisioning.py
```

## Phase 4b: asynchronous acquisition, cancellation and maintenance

The maintainer reported that the phase 4a tests passed; its changes are present
in commit `53fb1ccec8971183ff5905740b44d7f4fc16d6de`. This increment extends
that same register and the typed HTTP API with:

- `POST /acquire_single` and `POST /acquire_continuous`: fieldless hardware
  commands, with a client-generated `operation_id` in the HTTP request.
- `POST /operations/{operation_id}/cancel`: cancel only an attributable,
  retained acquisition, after fresh boot, named procedure and active identity
  checks. Setting, maintenance-stop and reboot operations are not cancellable.
- `POST /stop_acquisition`: explicit maintenance stop of an untracked running
  acquisition, requiring `operation_id`, `boot_id` and `acquisition_id`.
- `POST /reboot`: explicit hardware reboot, allowed when verified idle or
  `STOP_TIMEOUT` is active, never as an implicit recovery command.

All four asynchronous start routes return 202 on admission, not completion.
Admission errors remain structured 409/422/503 responses. The record is reserved
before effects and rejects duplicate UUIDs and incompatible work rather than
queueing it. A task may finish after the HTTP caller disconnects; shutdown never
sends an implicit hardware stop. The Device does not adopt old executions or
create an SQDP subscription. The only exceptional reservation transfer is an
explicit eligible recovery reboot during an unresolved acquisition/stop. The
previous record remains retained until a different hardware boot is verified,
then becomes cessation-verified `unknown` unless already terminal.

The operation response preserves the original boot, current attributable named
acquisition evidence, independent hardware `acquisition_id`, hardware-provided
start/finish times (when supplied), received time and progress or completed
spectrum count. A continuous acquisition has no synthesized percentage or
Device-imposed total deadline. `acquisition` is the latest verified evidence
for the recorded attempt, not a guarantee it is still current. `result` on
terminal acquisition contains the attributed terminal evidence. For maintenance
stop, `succeeded` means cessation of the specified acquisition was verified;
its result separately reports whether it actually succeeded naturally, failed
or was cancelled. This does not claim that a particular cancel caused natural
completion or failure. `stop_timeout` records whether that diagnostic was
observed during the operation, including after late confirmed cessation;
`uncertainty` retains the first observed uncertain outcome even if subsequent
attributable evidence resolves it. The terminal error preserves the original
hardware failure code when provided. No timestamp is invented for missing
hardware evidence.

The start acknowledgement contains no acquisition UUID. Associate a new named
attempt only with an accepted command, unchanged validated boot/session, and
consistent pre-command and post-command history/activity. Missing or inconsistent
association cannot be repaired merely by observing another UUID. If already
associated, a later validated named status in the same boot and identity can
establish the actual outcome after reconnection. Unknown starts remain unknown
even when idle is later verified. No modifying request is replayed. Release
an unresolved reservation only on verified cessation; for an unattributed
execution this also requires recovered current settings and a writable session.
An uncertain continuous start without a proved identity may require explicit
operator recovery rather than unsafe adoption/cancellation.

Cancellation returns 202 for accepted or verified pending stop, 200 for an
already confirmed cancelled tracked operation, 409 for incompatible/completed
operations and 404 for absent records. Unverifiable or previously uncertain
cancellation returns 503 without retransmission. Confirm current acquisition
identity and boot immediately before a cancel; natural completion may still
race with the hardware's non-ID-conditional cancel. A `STOP_TIMEOUT` remains
nonterminal; do not infer cessation from a deadline or a connection closing.

Reboot recovery requires a different validated boot, idle status, fresh
verified settings and a writable recovered session. Only an attributable
accepted reboot can become succeeded; changed boot alone leaves the operation
unknown. An uncertain reboot with no verified new boot remains reserved rather
than assuming that old-boot idle proves it did not execute. The previous
acquisition's old outcome is not reconstructed. Hardware enforces the
preconditions and resets its own settings, counters and spectra; the Device
neither reapplies settings nor starts acquisitions on recovery.

Device readiness now depends on verified usable control and effective settings,
not on NATS availability; unknown activity, unresolved uncertainty, reboot or
`STOP_TIMEOUT` can prevent readiness. Command-specific admission remains
separate. Without a publisher the Device health remains degraded. Publication
and its lifecycle/retention integration are still the next increment.

The patch includes independent simulator/API checks for admission, single and
continuous completion/progress, duplicate and conflicting commands, repeated
cancellation, Device restart with continued SQDP data, explicit stop identity,
natural-completion races, lost start/cancel/reboot replies, STOP_TIMEOUT, late
failure and reboot recovery. These tests are supplied for execution in the
maintainer's checkout; no passing simulator test, full suite or installed-system
verification is asserted by the preparation of this patch.

```sh
.venv/bin/pytest systems/dummy/tests/dummy_tests/devices/test_backend_acquisition_operations.py \
  systems/dummy/tests/dummy_tests/devices/test_backend_setting_operations.py \
  systems/dummy/tests/dummy_tests/devices/test_backend_read_side.py \
  systems/dummy/tests/dummy_tests/devices/test_backend_provisioning.py
```

## Phase 5: Core NATS publication

The maintainer reported that the phase 4b tests passed and published commit
`d06e73a9ed5aeca824b51af985291035260d04f0`. This increment introduces a
backend-specific publisher, independent of the receiver's implementation and
of all hardware acquisition and command tasks. No new package dependency or
shared runtime is required. Use a separately running Core NATS broker; the
Device never starts one automatically.

For a Device named `spectrometer-a`, publish periodic snapshots on
`state.backend.spectrometer-a.settings`, `state.backend.spectrometer-a.status`,
`state.backend.spectrometer-a.diagnostics` and `health.backend.spectrometer-a`.
For the three state subjects, `data` in schema `"2"` contains the same
individual observations as the corresponding HTTP `/state` group, including
original acquisition and receipt times, quality, reason and code.
The root carries the snapshot configuration revision. Health, operations
and configuration use schema `"1"`. Each subject carries
`device_name`, `category`, `session_id`, `schema_version`, `sequence` and
`published_at`. Sequences are independent, start at one per Device session and
are never reset on broker reconnection. Sequence gaps are possible. Periodic
publication uses passive snapshots and the current hot publication intervals;
no property acquisition is initiated to publish a message.

Publish meaningful operation transitions (including progress and hardware
identity, terminal result or uncertainty changes) on
`operations.backend.spectrometer-a`, with the retained operation and original
admission correlation ID. Receipt-time-only changes are not operation events.
Publish effective HTTP policy changes on `configuration.backend.spectrometer-a`;
no-op or rejected PATCH requests do not generate events. Notifications include
only public policy, never the broker URL, private endpoints or configuration
hash. Health is periodic and on change. Device process health is degraded when
NATS or verified control is unavailable, unhealthy on internal task failure,
and healthy when the broker and verified control are available. Readiness and
command-specific admission do not depend on the broker.

The dedicated task bounds event queuing to 256 connected-only notifications,
reserves per-subject sequence numbers before enqueueing or transmission and
skips missed periodic publication instants. It bounds each publish/flush
attempt, clears pending notifications on disconnect, and retries with a fresh
NATS client without library auto-reconnect or offline buffering. Shutdown
closes rather than drains the publisher. No offline operation, configuration
or state messages are replayed; resumed periodic publications contain current
state. A transport flush does not prove subscriber delivery or persistence.
Recover missed operation outcomes and effective policy through HTTP. No bulk
spectra, data-plane subscription, JetStream, durable history or common Device
framework is introduced.

Tests include a controlled broker for sequencing, passive snapshots, overflow,
slow sends, reconnection and no replay, and real-simulator API checks for
notifications and command independence. An optional real NATS server test
checks two subscribers, broker restart and HTTP operation during the outage.
The two publisher-only tests passed in the development agent's partial
checkout. Simulator integration, real broker tests and full-suite regression
remain to be executed in the maintainer's checkout. The agent environment
lacks both the complete source tree and nats-py; these limitations do not count
as passing integration tests. No final Device conformance is claimed.

```sh
.venv/bin/pytest systems/dummy/tests/dummy_tests/devices/test_backend_publication.py \
  systems/dummy/tests/dummy_tests/devices/test_backend_acquisition_operations.py \
  systems/dummy/tests/dummy_tests/devices/test_backend_setting_operations.py \
  systems/dummy/tests/dummy_tests/devices/test_backend_read_side.py \
  systems/dummy/tests/dummy_tests/devices/test_backend_provisioning.py \
  systems/dummy/tests/dummy_tests/devices/test_receiver_publication.py
```

## Phase 6: final review and acceptance preparation

The maintainer reported passing phase 5 tests and pushed commit
`15d50455c05e656289050d3f88032c4f7b13746f`. Exact counts and skip details were
not supplied. The [final review](fictitious_backend_device_verification.md) maps
the twelve approved decisions to concrete implementation and test evidence,
records the execution checks and compares the two Devices for #50.
The [operator guide](fictitious_backend_device_reference.md) documents installed
operation, configuration, independent SQDP consumers and NATS. This increment
adds cross-plane and fault tests and extends the opt-in installed hardware test
with an installed Device HTTP/SQDP probe. No production code or shared interface
changes are made.

On 2026-12-15 the maintainer supplied the final regression output: 798 passed,
2 opt-in installation tests skipped, and one Starlette deprecation warning.
Both explicit real-broker tests passed. The extended installed-system test
initially failed because its new helper call used `cwd` instead of `work`;
the maintainer corrected that test-only keyword and reported a passing rerun.
See the [verification record](fictitious_backend_device_verification.md) for
exact commands, coverage limits and the distinction between recorded output
and reported success. No further production-code change was made.
