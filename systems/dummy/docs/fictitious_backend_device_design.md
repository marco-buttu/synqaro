# Fictitious backend Device — design decisions

**Status:** approved design (maintainer approval, 2026-12-05). All twelve design
decisions and the detailed semantics in this consolidated document are approved
for implementation. Implementation and conformance verification remain to be
completed under issue #49.

**Issue:** [#49 — Implement the fictitious backend Device](https://github.com/marco-buttu/synqaro/issues/49).

**Baseline:** `fix-issue-49` at `c165f260c3c65c80abf25c16f851613c2d5c54e9`.

## 1. Authority, objective and scope

Implement the second independently operable Device in the Dummy control system.
Use the approved backend hardware contract revision 0.2, the shared control
protocol v1 and the existing verified communication library. Apply the agreed
Device architecture and public interface, with the approved clarifications below.
Hardware behavior is authoritative; the Device must not introduce fictional
hardware capabilities or reinterpret hardware failures.

Use Python, asyncio, FastAPI, Pydantic, HTTP/JSON and Core NATS. Expose explicit,
typed model-specific operations through generated OpenAPI and JSON Schema. Keep
the framework independent of Dummy. The Receiver Device is an implementation
reference, not a mandatory base class. Preserve its existing behavior and
configuration compatibility.

This Device targets the fictitious simulator, not physical hardware. No physical
conformance, production security, hard-real-time guarantee or calibrated science
is claimed. Do not introduce generic Device infrastructure, a recorder, durable
history, orchestration, a new GUI, or a shared protocol extension. Reuse evaluation
belongs to #50; GUI evaluation belongs to #54. Separate explicit approval is
required for any other change to a shared interface or the hardware contract.

## 2. Decision 1 — Control and scientific data

The Device owns the hardware control plane for normal operation and maintenance.
All normal control requests go through its API. The Device is responsible for
configuration, acquisition commands, operation tracking, state and diagnostics.
It does not receive, buffer, store or redistribute spectra, and must not occupy
any of the four hardware SQDP subscription slots.

Independent scientific consumers receive spectra directly from the model-specific
SQDP data endpoint, using the verified data-only library. They do not issue
hardware control requests. Neither spectra nor bulk sample arrays pass through
Device HTTP state or Core NATS. The existing control and data protocols and
hardware ring semantics remain unchanged. Scientific processing and durable data
storage are outside #49.

The maintainer explicitly approved clarifying the Device architecture's exclusive
hardware-access rule: the rule applies to the control plane, and does not prohibit
independent consumers of a separate, read-only scientific data plane. Update the
corresponding architecture wording when the design is finalized. This clarification
is not permission for another process to modify the hardware or independently
poll its control state in normal operation. Distributed ownership enforcement,
leases and production access control remain deferred.

Loss of the Device or NATS must not in itself terminate an accepted hardware
acquisition or an already active SQDP subscription. Do not conflate control-plane
health with proof of scientific data delivery. A direct data subscription still
obeys the approved limits, identity checks, gaps and boot-change behavior.

Section 13.1 records the approved data endpoint discovery decision.

## 3. Decision 2 — Identity, deployment and lifecycle

Use category `backend`, hardware model `fictitious_backend`, and the existing
system-wide logical-name convention. Example Device name: `spectrometer-a`;
inventory target: `backend-a`. The maintainer subsequently approved adding
`backend-a` to new Dummy default inventories alongside `receiver-a`; existing
saved inventories are not migrated automatically. `spectrometer-a` remains an
example Device name, not a provisioned default Device. Names are unique within
the installation across categories.
The Device session UUID is fresh on each process start and distinct from the
hardware boot identifier and operation/acquisition identifiers.

Preserve `synqaro device init` and `synqaro device run`. Dummy selects the
implementation by the model of the configured hardware target, without requiring
a separate category argument. A Device references a target in the selected
hardware inventory, rather than duplicating its host, control port and identity.
Continue to honor `--config` and `--device-config` and the existing default
configuration location, e.g. `~/.config/synqaro/devices/spectrometer-a.json`.

Run each Device as an independent foreground OS process. Startup/shutdown is
noninteractive and supports controlled SIGINT/SIGTERM termination. Stop local
polling, HTTP service and NATS publication and close owned connections on
shutdown; do not reinterpret process termination as a hardware cancellation or
reboot. Do not start the simulator or NATS automatically. Preserve existing
configuration and package registration, without adding a generic Device registry,
base class or framework-level dispatch mechanism. Provision new configurations
explicitly and reject incompatible targets/configurations rather than silently
converting an existing receiver configuration.

## 4. Decision 3 — Typed HTTP interface and units

Implement all seven common endpoints:

| Method | Path | Meaning |
| --- | --- | --- |
| GET | `/description` | Device identity, versions, session and OpenAPI reference |
| GET | `/health` | Passive process, hardware and broker health |
| GET | `/state` | Passive in-memory state snapshot |
| GET | `/configuration` | Public effective Device policy and revision |
| PATCH | `/configuration` | Validated persistent update to hot Device policy |
| GET | `/operations/{id}` | Retained operation record |
| POST | `/operations/{id}/cancel` | Cancellation request for a recorded operation |

Add the approved model-specific property routes:

| Path | Methods | Value and semantics |
| --- | --- | --- |
| `/bandwidth` | GET, PUT | Exact integer 100–1000 MHz, step 100 |
| `/channels` | GET, PUT | Exact integer in 128, 256, 512, 1024, 2048, 4096 |
| `/integration_time` | GET, PUT | Exact integer 100–10000 ms |
| `/spectral_resolution` | GET | Nominal channel width in MHz, not measured resolving power |
| `/spectra_produced` | GET | Number of complete spectra committed this boot |
| `/spectra_evicted` | GET | Capacity-driven ring evictions this boot |
| `/buffer_occupancy` | GET | Number retained, 0–100 |
| `/data_clients` | GET | Accepted data subscriptions, 0–4 |
| `/acquisition_id` | GET | Hardware-generated UUID of current acquisition when available |

Use exact integer validation, including rejection of booleans and fractional
values rather than silent coercion. The three writable settings follow the
contract's state restrictions and verification requirements. Reads remain allowed
during activity when supported by the hardware. The derived resolution is
read-only. Declare case-sensitive UCUM `MHz` and `ms` with OpenAPI `x-unit`;
counts are dimensionless. Preserve error distinctions and wire unit handling.
Do not infer absolute sky frequency, calibration or physical resolving power.

Property GETs support `fresh=true`, respect the agreed cache and quality rules,
and use the same observations as state. An unavailable current acquisition ID is
not a fabricated UUID or an old ID; preserve `NO_ACTIVE_ACQUISITION` evidence
when the hardware supplies it. Unknown hardware state is not evidence of idle.

Each hardware-modifying request requires a client-generated operation UUID.
Synchronous PUT returns a verified outcome or an explicit error/uncertain
operation, never an optimistic success. There is no bulk atomic hardware-setting
endpoint: three separate hardware writes have no transactional guarantee.

| Method | Path | Operation |
| --- | --- | --- |
| POST | `/acquire_single` | One complete spectrum |
| POST | `/acquire_continuous` | Repeated acquisition until stopped or failed |
| POST | `/reboot` | Explicit hardware reboot, not Device process restart |

These are asynchronous starts with HTTP 202 on Device admission, not completion.
The additional model-specific routes `GET /data_endpoint` and
`POST /stop_acquisition` are specified in decisions 11 and 12 (section 13).
The acquisition commands are fieldless at hardware level; the public request
carries the operation UUID, not acquisition settings. Hardware settings are
applied through their individual routes and frozen by hardware on accepted
acquisition. No implicit command queue or replay. No hardware descriptor dump,
raw command passthrough or simulator fault control in the public Device API.

`/configuration` concerns Device policy only. The hardware remains authoritative
for its bandwidth, channels, integration time and derived resolution.

## 5. Decision 4 — State and publication groups

| Group | Content | Example subject |
| --- | --- | --- |
| `settings` | Bandwidth, channels, integration time, spectral resolution | `state.backend.spectrometer-a.settings` |
| `status` | Hardware health, activity, active fault codes, boot ID, current acquisition identity | `state.backend.spectrometer-a.status` |
| `diagnostics` | Produced/evicted spectra, occupancy, data clients | `state.backend.spectrometer-a.diagnostics` |

A group is a publication unit, not a claim that its component properties were
sampled atomically. Retain quality, acquisition and receipt evidence per
independently read observation. General status fields returned in one response
may share that observation; the separately queried acquisition ID must retain
its own evidence. Do not derive a global lost-spectrum counter or claim that
all counters describe the same instant. Do not mix observations across known
hardware boots. Static descriptor fields do not require periodic publication.

`GET /state` returns these groups from memory without hardware I/O. Health
separately describes connectivity and readiness. Publish each state group on its
own subject, with the agreed per-subject sequence, Device session, schema version,
configuration revision, publication timestamp and observation quality. Publish
unchanged values periodically without refreshing their observation timestamps.

Also publish on `health.backend.spectrometer-a`,
`operations.backend.spectrometer-a`, and `configuration.backend.spectrometer-a`,
following the established common interface. No additional scientific-data subject,
per-property heartbeat, or application replay buffer is introduced.

## 6. Decision 5 — Timing, caching and observation quality

All times below are configurable initial Device policy values, not hardware
deadlines or measured latency guarantees.

| Setting (ms) | Settings | Status | Diagnostics |
| --- | ---: | ---: | ---: |
| Acquisition period | 1000 | 500 | 1000 |
| Publication period | 1000 | 500 | 1000 |
| Cache TTL | 500 | 250 | 500 |
| Stale threshold | 3000 | 1500 | 3000 |

Schedule acquisition and publication independently. Never overlap scheduled
acquisitions of the same group. Skip missed acquisition instants rather than
queueing catch-up work. Coordinate on-demand and scheduled observations through
the same authoritative state and respect control transport admission limits.
Publication itself does not acquire hardware data. Monitor active operations
independently of these periods (section 7).

Use `valid`, `stale`, `invalid`, and `unavailable` consistently. Valid and stale
observations retain their last verified value and original observation times;
invalid/unavailable values are null with meaningful evidence. Known invalidation
overrides TTL and stale threshold. Setting changes, uncertain outcomes,
communication loss and hardware restart require appropriate invalidation and
reacquisition; never hide them behind a cache hit. A zero TTL disables reuse.

The control descriptor declares no timestamped property reads. `acquired_at`
is null for these observations, and `received_at` is actual receipt time. Do not
substitute Device receipt for hardware acquisition time. Preserve separately
reported trustworthy hardware event timestamps, when supplied. Use UTC ISO 8601
for public times and monotonic time for age, freshness, timeouts and scheduling.
A clock fault does not imply all observed values are invalid or disable acquisition.
No clock synchronization guarantee or fabricated timestamps.

## 7. Decision 6 — Operation identity and lifecycle

| Identifier | Authority | Scope |
| --- | --- | --- |
| `operation_id` | API client | Intended modifying execution in the Device register |
| `acquisition_id` | Hardware | Accepted acquisition and its associated spectra |
| `boot_id` | Hardware | Hardware restart epoch and global spectrum sequence |
| `session_id` | Device | Device process lifetime |

Record attributable associations of operation, acquisition and boot identifiers.
An accepted wire start does not contain an acquisition UUID; obtain it from
verified named procedure status. Never use the wire request ID as an acquisition
identity, and never assign an unrelated or old procedure record to a new request.
Preserve enough pre-command and post-command evidence to distinguish earlier
history and later attributable execution. In particular, a new observed UUID
alone is not proof of attribution if the exclusive-control assumption has been
violated or other evidence is inconsistent. When attribution cannot be established,
retain the uncertainty and block incompatible work while cessation is unconfirmed.

Keep the agreed lifecycle: `accepted`, `running`, `cancelling`, `succeeded`,
`failed`, `cancelled`, `unknown`. Acceptance is not success. Hardware reports
integration percentage for single acquisition and a count of complete spectra
for continuous acquisition; expose typed evidence without synthesizing a
percentage for continuous work. A continuous acquisition has no total duration
deadline. Hardware completion and cessation determine terminal outcomes, not the
Device's elapsed time or the presence of a spectrum at a consumer.

Atomically reject already registered operation IDs, even with differing
parameters (`409 DUPLICATE_OPERATION_ID`). Requests rejected before admission
do not create records. Record admitted requests before effects; retain evidence
of hardware rejection after admission. Never implicitly queue or repeat a
modifying command. Preserve correlation IDs and original errors. Publish
operation changes subject to the best-effort NATS policy; the retained HTTP
record is the recovery path for missed publications.

| Register policy | Default |
| --- | --- |
| Retention of terminated records | 24 hours |
| Maximum terminated records | 1000 |
| Active-operation monitor period | 500 ms |
| Persistence across Device restart | None |

Evict only eligible terminated records. Keep active or unknown-with-unconfirmed-
cessation records regardless of retention limits. Once cessation is verified but
the outcome is irrecoverable, retain `unknown` and apply terminated-record policy,
as refined for #47. Missing record is not proof of non-execution. Duplicate
protection is bounded by retention and Device session. No automatic re-creation
of client operation identities after process restart. Section 13.2 specifies explicit handling of pre-existing untracked active
acquisitions.

## 8. Decision 7 — Cancellation, communication recovery and reboot

Cancellation targets the existing operation UUID through the common endpoint.
Use the established response distinction: 202 for newly accepted or already
pending cancellation, 200 for confirmed cancelled, 409 for incompatible or
completed non-cancelled operations, and 404 for an unknown record. No separate
client cancellation UUID is needed. Repeated cancellation must not repeat an
accepted hardware cancel or extend its deadline. Do not cancel an unrelated
acquisition when the original identity cannot be verified.

Keep an operation in `cancelling` while confirmed stopping is unresolved, or
`unknown` when evidence is inadequate. Single completion may win a cancellation
race; genuine execution failure takes precedence when verified. Retain completed
spectra and never claim partial spectra were committed. The hardware controls
cessation and owns the 5000 ms stop budget; a timeout is not a terminal outcome.
Preserve the original acquisition failure and `STOP_TIMEOUT` separately when
both apply. Block new starts and hardware setting changes during unconfirmed
stop. Permit an explicit reboot only under the approved hardware preconditions.

Automatically recover control communication using the verified model-specific
library. Revalidate descriptor, identity and general status, and reconcile
relevant settings and procedure state before incompatible modifying commands
resume. Never replay a modifying request or infer success merely because the
later hardware setting happens to equal the requested value. Use attributable
evidence; retain unknown outcomes when attribution is impossible. Recovery of
communication is not recovery or restart of a hardware execution.

Reboot is explicit, permitted when idle or `STOP_TIMEOUT` is active, and rejected
during ordinary active acquisition/cancellation. Treat it as a separately
tracked asynchronous maintenance operation. Require evidence of attributable
execution and recovery; a changed hardware boot by itself is not proof that a
specific reboot request caused it. Invalidate old observations and reassess
unresolved outcomes. Preserve already verified historical results in the Device
register. Validate the new descriptor and status and read effective settings
before restoring readiness. Hardware clears its ring/counters/history and restores
its settings on reboot; do not replay settings, restart an acquisition, or convert
an unresolved old result into success/failure. The Device session remains separate.

## 9. Decision 8 — Health, diagnostics and logging

Keep the Receiver Device's separate health dimensions: Device `healthy`,
`degraded`, `unhealthy`; hardware `healthy`, `fault`, `unknown`; hardware
connection `connected`/`disconnected`; broker connection `connected`/
`disconnected`. Preserve the existing boolean fields where used by the common
HTTP shape (including `hardware.connected` and `device.ready`). A healthy process
may be not ready for normal work. Connectivity does not establish hardware health.

NATS loss degrades the Device but does not itself prevent hardware commands,
HTTP service or acquisition. Hardware communication loss suspends modifying work
until recovery conditions are verified. Preserve contract-specific restrictions:
`CLOCK_UNTRUSTED` does not block acquisition; configuration/acquisition faults
restrict affected work; `STOP_TIMEOUT` blocks incompatible operations but permits
the approved recovery reboot. Do not make every hardware fault a global ban on
all commands. Do not invent a separate health indicator for the unobserved
scientific data path.

`GET /health` is passive. Publish health periodically (default 1000 ms,
configurable) and on change when the broker is available. Core NATS is best effort;
reconnect automatically, resume current publication, and do not buffer/replay
missed state, operation or configuration notifications. Preserve current HTTP
state and retained operation queries during broker outages.

Use standard Python logging, structured JSON to stdout, default `INFO`,
configurable levels. Include UTC time, Device name and session ID, and relevant
correlation, operation, acquisition and hardware boot IDs when available.
Preserve original diagnostic codes, messages and evidence with the common error
categories; distinguish admission rejection, failed execution, invalid data,
communication loss and unknown outcome. Do not log credentials or every routine
poll at INFO. No Device-owned log files or centralized collector.

## 10. Decision 9 — Persistent Device configuration

Use the existing private JSON configuration conventions, including initial
revision 1 and SHA-256 over deterministic effective parameters excluding revision
and hash. Follow the Receiver Device's documented canonicalization and safe-file
conventions where applicable; retain compatibility rather than introduce a new
framework-wide format.

| Hot policy | Restart-required policy |
| --- | --- |
| Group acquisition/publication periods | Target reference |
| Cache TTL and stale thresholds | HTTP bind address/port |
| Health publication period | NATS connection configuration |
| Operation monitor period and retention limits | Device identity |
| Logging level | |

Validate complete configurations, reject damaged metadata and invalid files at
startup, and never silently overwrite existing configurations. A valid effective
manual change while stopped increments the revision; formatting-only changes and
unchanged restarts do not. Restored older files are not a globally monotonic
revision history. Preserve private/public separation; do not expose infrastructure
addresses or secrets in ordinary configuration/diagnostics.

PATCH checks the expected revision, validates the entire proposed effective
configuration, rejects restart-required settings, serializes updates, atomically
saves and then activates before acknowledgment. Rejected/no-op changes do not
increment revision. A pre-commit failure leaves the old policy in effect; do not
claim rollback after a committed save without evidence. Publish the full public
configuration on effective changes and include its revision in state. No file
watcher, migration system, history, or new crash-durability guarantee.

Do not persist bandwidth, channels or integration time as Device policy. Read
actual hardware settings on startup and after reboot; no automatic restoration.

## 11. Decision 10 — Verification and acceptance

Use independent behavioral oracles derived from the approved requirements and
actual protocol, not the implementation's internal state as the expected result.
Keep unit tests, controllable clock/transport tests, real TCP/HTTP integration,
broker tests, and installed-system evidence distinguishable. Report skipped,
blocked and unrun tests, exact counts and prerequisites rather than counting them
as passes. The already verified hardware and receiver regression suites remain
part of the acceptance evidence.

| Area | Required evidence |
| --- | --- |
| HTTP and OpenAPI | Common and model-specific routes; exact types, units, bounds, grid/enum rejection, read-only behavior, structured errors and modifying request UUIDs |
| State | Passive snapshot, coherent observation evidence, independent timing, fresh reads/cache, timestamps, quality and invalidation, no mixed hardware boots |
| Operations | Atomic admission, duplicates, conflicting work, single/continuous progress, attributable IDs and results, retention, cancellation races and unknown outcomes |
| Faults and recovery | Lost responses, reconnect without replay, failed configuration, acquisition stall/failure, clock distrust, stop timeout and explicit reboot; original evidence preserved |
| NATS | Subject and session sequences, unchanged periodic values, no stale timestamp refresh, outage independence and no replay on reconnection |
| Configuration | Revision/hash, safe provisioning, all-or-nothing hot changes, rejection and persistence across restarts, no implicit hardware settings, existing receiver compatibility |
| Deployment | Independent simulator and Device startup/shutdown, installed package dispatch, no automatic service startup and released resources |

Cross-plane acceptance scenarios are essential: correlate operation records with
spectra received by an independent SQDP consumer; prove that the Device uses
no data slot; preserve a continuing acquisition on control loss; verify the
independence of an existing SQDP subscription from Device/broker outages; exercise data endpoint discovery and explicit
stopping of untracked acquisitions as specified in section 13; reject
wrong boot/identity and never restart an acquisition implicitly. Distinguish
hardware reboot (which invalidates the old data stream by contract) from Device
restart (which does not). No assertion of guaranteed spectrum delivery, physical
hardware conformance, or measured throughput follows from these tests.

## 12. Implementation approach and issue boundaries

After the complete design is approved,
implement the smallest model-specific solution in the Dummy package. Review
existing Device dispatch, configuration, state, operation and NATS code for
conventions. Avoid extracting a common runtime simply to remove duplication.
Document actual responsibilities, duplicate mechanisms, model-specific behavior,
trade-offs and opportunities for reuse. These are evidence for #50, not
preapproved refactoring or changes to the shared public interface.

A proposed implementation sequence is model-specific configuration and dispatch,
control connection/state/API, operation handling and recovery, publication,
integration tests, installed-system verification and documentation. Sequence and
exact typed schemas are implementation-review details; this is not a claim that
implementation or verification has already occurred. No source code has been
changed in this design phase.

## 13. Additional approved decisions

### 13.1 Decision 11 — Scientific data endpoint discovery

The approved SQDP client must validate the expected hardware identity and boot
ID. The existing `BackendClient.discover_data_endpoint()` discovers these through
a validated control connection; `BackendClient.subscribe()` also performs fresh
control discovery. Direct consumers cannot use those methods while respecting
the newly approved exclusive-control boundary. However, the existing
`DataSubscription` accepts the validated host, port, hardware identity and boot
identity and performs data-only I/O and independent recovery.

Add one read-only, backend-specific HTTP route `GET /data_endpoint`.
Return only the validated host, data port, hardware ID, boot ID and SQDP version.
The data host and port are deliberately public to authorized consumers in the
trusted Dummy test network; do not expose the control endpoint, NATS credentials
or other private settings. Use fresh descriptor and general-status evidence from
the Device's own usable control session. Reject unavailable or inconsistent
evidence with structured errors; do not serve a stale endpoint as current.

Consumers construct the existing data-only subscription from this discovery
result. The SQDP handshake validates the identity again, so a reboot between
HTTP discovery and subscription cannot silently attach the consumer to the wrong
boot. Existing logical subscriptions continue and recover independently without
consulting the Device. New discovery, or an explicit subscription after a
boot change, requires fresh valid endpoint information. No proxy, additional
buffer, generic discovery service, new wire protocol or data slot is needed.
Document the boundary between the existing direct-hardware verification examples
(Device stopped) and normal operation through the Device API.

This extra model-specific endpoint was explicitly approved in decision 11.
It does not change the common interface. Return `host`, `port`, `hardware_id`,
`boot_id` and `data_protocol_version` in a typed response. Unavailable or
inconsistent current evidence produces a structured error, not an apparently
current cached endpoint. The address must be reachable from the intended data
consumer; network routing is a deployment responsibility.

### 13.2 Decision 12 — Active acquisition without a retained Device operation

The hardware does not stop on Device shutdown; the operation register is not
persistent. On Device restart, an acquisition can still be running while its
original `operation_id` is no longer known. The existing cancellation endpoint
requires a retained operation UUID. Do not fabricate an operation identity,
implicitly cancel the acquisition, or attach it to an unrelated client request.
Observe its actual activity and hardware acquisition identity, reject conflicting
work, and preserve uncertainty. Normal hardware reboot is not a shortcut because
reboot during ordinary active acquisition is forbidden by the contract.

The approved solution is to monitor the acquisition without adopting it into the
new Device register, with explicit maintenance control through the backend-specific
`POST /stop_acquisition` endpoint. Do not persist or reconstruct old operations,
start a new acquisition automatically, or silently cancel the existing one.
An acquisition that already has a retained operation record must be managed
through its common cancellation endpoint.

The following detailed semantics were approved with the consolidated design.
They preserve the common operation identity and hardware admission rules:

- Require a fresh client-generated `operation_id`, the expected `boot_id` and
  `acquisition_id` in a typed stop request. The new record represents the stop
  request only, not the original acquisition. Do not reuse the acquisition UUID
  as a Device operation UUID.
- Serialize admission with all other modifying commands. Verify from current
  hardware evidence that the specified acquisition is active, untracked and in
  the expected boot. Reject mismatched, idle, already tracked, already stopping
  or unverifiable targets without sending a cancel command. Use structured
  errors and the normal duplicate-UUID rule. The caller must not silently
  retarget a stop after reconnection or reboot.
- On admission record the stop operation before effects and return HTTP 202.
  Use the existing hardware cancel procedure corresponding to the observed
  acquisition type. The wire command is not acquisition-ID-conditional; the
  check and serialization rely on the approved exclusive-control boundary.
  A natural completion can still race with a stop. Do not imply a stronger
  atomic hardware guarantee or bypass the hardware's actual preconditions.
- Send no automatic repeat after an uncertain response. Reconcile against the
  specified acquisition and boot. The stop operation is not itself cancellable.
  Keep an unresolved stop nonterminal or `unknown` as appropriate, preserve
  `STOP_TIMEOUT` and the original failure evidence, and block incompatible
  commands until cessation is verified. Reboot remains subject to decision 7.
- Report a verified stop outcome only with attributable evidence. Preserve the
  actual terminal acquisition state in the result, including natural completion
  or genuine failure when observed; do not report an acquisition as cancelled
  merely because it is now idle. If the outcome cannot be attributed, retain
  `unknown`. Use the normal retention policy after confirmed cessation.

Add independent tests for Device restart during a continuous acquisition, no
implicit cancellation/adoption, continued SQDP delivery, rejection of an old
boot or wrong acquisition ID, duplicate or conflicting stop requests, explicit
stop and verified cessation, natural completion racing with the stop, lost
responses and unresolved stop timeout. Verify that an existing tracked
acquisition is not stopped through this maintenance route and that the Device
can admit new work only after the approved safety conditions are established.

## 14. Approved architecture clarification

Decision 1 explicitly authorizes a narrow documentation clarification. Replace
the exclusive-access wording in the Device architecture with the following
meaning: the Device owns normal hardware control-plane communication; other
Devices and services use its public API and state publications for control and
supervision. Independent scientific consumers may connect directly to a distinct,
read-only scientific data plane when the approved hardware contract defines it.
The Device does not become a bulk data transport. This exception does not allow
other clients to issue control commands or bypass validation. Keep the existing
shared API and protocol unchanged. Record the approved clarification in the
architecture and public-interface documentation when publishing the design.

## 15. Source record

Baseline and issue status checked through GitHub. The following consulted
published files identify the design authorities and concrete implementation
references. Blob hashes refer to this baseline, not the later proposed edits.

| Source | Git blob |
| --- | --- |
| `AGENTS.md` | `86781ada3085470c75368e3af7952f89d7e893a2` |
| `docs/device.md` | `de2739736386c9d8c6246e0a51a0be6ef492e746` |
| `docs/device_public_interface.md` | `15f4a0072fcc1fba1ba154e4851d6740dfaa4a4f` |
| `docs/control_system_separation.md` | `5a103efeecd9358c0e3f32b0eea00d6414229d65` |
| `docs/control_system_installation.md` | `f6f0a0304b171f9d4d66fd60e4f15c15a2ba6091` |
| `docs/ai_project_context.md` | `bd75f7c286f47f91f675aa3939cf5e81652b611f` |
| `docs/hardware_protocol.md` | `ce04fb587cacd6c3a9df7336442e9d2d9fcfa635` |
| `systems/dummy/contracts/models/fictitious_backend.yaml` | `2d6555684b91dcd7d1eee59880c2135450098123` |
| `systems/dummy/docs/fictitious_backend_data_protocol.md` | `be339e7d7e1d93604d1e7c4de14c273f1abed5e9` |
| `systems/dummy/docs/fictitious_backend_reference.md` | `f94f0b2589bea49a4b8d7bd6efae1be09e5171a4` |
| `systems/dummy/docs/receiver_device_design.md` | `f7d7c3cbca102976d34701f68e96621d35d0e029` |
| `systems/dummy/docs/receiver_device_implementation.md` | `1b811c8ea0968ae9e8b498470894a5be858a6ed4` |
| `systems/dummy/src/synqaro_dummy/hardware/fictitious_backend/client.py` | `877b287d7588735410ae639b548553255f029172` |
| `systems/dummy/src/synqaro_dummy/hardware/fictitious_backend/data_client.py` | `58be87260c043e8652f4e1d313284d581fa208b9` |
| `systems/dummy/src/synqaro_dummy/devices/receiver/config.py` | `cb5335bbd7d1efa69601d5d96a8329ea372f212a` |
| `systems/dummy/src/synqaro_dummy/devices/receiver/operations.py` | `aa231ae3d7f46c6a6f6b822909e2994928552952` |
| `systems/dummy/src/synqaro_dummy/registration.py` | `95187dae498988ef952377f73951b94a67492b95` |

The #48 conformance and implementation records are prior hardware verification
evidence; the twelve #49 design decisions were approved by the maintainer in
the current design discussion, including direct endpoint discovery and explicit
stopping of an untracked acquisition. The detailed stop-request semantics in
section 13.2 were approved with this consolidated design, not as an additional
hardware capability. Remaining implementation-specific schema and failure
mappings must be documented and independently tested. This design and its
accompanying architecture clarification do not constitute implementation or
conformance evidence.
