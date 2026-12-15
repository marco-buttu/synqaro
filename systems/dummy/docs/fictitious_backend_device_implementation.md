# Fictitious backend Device — implementation record

**Issue:** [#49](https://github.com/marco-buttu/synqaro/issues/49).
**Authority:** [approved Device design](fictitious_backend_device_design.md).
**Status:** phase 4a (verified setting operations and retained outcomes); the
complete Device is not yet implemented or verified.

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
