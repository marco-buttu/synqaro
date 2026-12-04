# Fictitious receiver Device — implementation decisions

**Status:** approved design decisions for [issue #47](https://github.com/marco-buttu/synqaro/issues/47), recorded before implementation. These are requirements for the first Device, not claims of implemented or verified behavior.

Implementation progress is tracked separately in the [receiver Device implementation record](receiver_device_implementation.md).

**Scope:** the `dummy` control system. Shared conventions below refine the prototype public interface where explicitly indicated; receiver-specific choices are not framework-wide defaults.

## 1. Authority and scope

Read this document with the [Device architecture](../../../docs/device.md), [Device public interface](../../../docs/device_public_interface.md), [approved receiver contract, revision 0.2](../contracts/models/fictitious_receiver.yaml), [hardware protocol](../../../docs/hardware_protocol.md), [contract verification record](fictitious_receiver_contract_application.md), [control-system separation](../../../docs/control_system_separation.md), and [installation and registration guide](../../../docs/control_system_installation.md). The approved hardware contract remains authoritative for hardware behavior. No wire protocol or hardware contract change is authorized by #47.

Implement the receiver Device in the independently packaged Dummy system, using the existing communication library and the agreed Python/asyncio, FastAPI/Pydantic, HTTP and Core NATS architecture. Keep model-specific logic in Dummy. Do not introduce a mandatory Device base class, generic runtime, Device registry, discovery service or general plugin mechanism. Evaluate shared Device abstractions only in #50, after the backend Device in #49. Preserve the #51 package separation and explicit system association; frontend generalization was originally assigned to #48 and was deferred to #54 by the maintainer on 2026-12-04, without changing this approved Device design.

The first Device is a controller for a **simulator only**; there will be no physical hardware for this fictitious receiver. Reject non-simulator targets. The existing simulator contract and its verified behavior are still binding. Do not claim physical conformance. No physical-firmware admission machinery is required for this Device.

## 2. System conventions and lifecycle

Use the system's logical Device names, distinct from hardware model names and inventory target names. Names must follow the public-interface token rules (lowercase ASCII letters, digits, hyphens and underscores, with dots reserved for NATS separators), and be unique within the installation across categories. Dummy uses the receiver category `receiver`; `backend` and `mount` are the proposed categories for subsequent models, not new hardware capabilities. Frequency uses UCUM `GHz` and dwell and timing intervals use `ms`. Other quantities and domain conventions are to be specified when their models are defined, not imposed globally by Synqaro.

The approved initial command is:

```sh
synqaro device run pippo
```

Here `pippo` is a Device instance. Synqaro delegates the command to the associated control system, which supplies its implementation. Keep the delegation minimal, without defining a speculative Device framework. Run one independent foreground OS process per Device, with controlled termination on Ctrl+C/SIGTERM. Startup and shutdown must be usable programmatically and must not require interactive input.

Keep Device policy separate from the existing hardware inventory. A Device references a named target (for example `receiver-a`) rather than duplicating host, TCP port, model and hardware identity. The instance JSON file is outside the checkout, by default `~/.config/synqaro/devices/pippo.json`, with a configurable path following the public-interface and installation conventions. It holds the target reference, HTTP endpoint, NATS settings and Device-owned policy. Continue to honor the existing inventory selection mechanism. Exact file creation and command option details are implementation details to document.

The planned future collective command is `synqaro device run --all`. It would start every configured Device as a separate process and arrange controlled shutdown on Ctrl+C. It is not part of #47. Defer dependencies and startup ordering, automatic restarts, centralized process monitoring and automatic simulator/NATS startup. Process lifecycle management is distinct from orchestration of hardware operations.

## 3. Hardware ownership and maintenance

The running Device is the sole component that communicates directly with its target for normal operation and maintenance. Do not concurrently use the direct hardware console to modify the same target. Development, hardware verification and exceptional direct diagnostics remain possible with the Device stopped. Document this operational constraint; distributed ownership enforcement/leases are not introduced in #47.

Future maintenance interfaces should use the Device API, just as operational interfaces do. Therefore the earlier proposal to omit hardware reboot from the Device API was revised: implement `POST /reboot` in #47 as an asynchronous maintenance operation with a client-supplied operation UUID, following the common operation lifecycle. It is not a restart of the Device process. Validate admissibility, preserve the hardware contract, and verify the reboot/recovery outcome using attributable evidence; a changed boot identity alone does not prove that a particular request caused the reboot. Do not introduce a new maintenance GUI. Detailed permissions, exact reboot-result schema and cancellation policy beyond the approved hardware behavior remain to be specified in implementation review.

On any detected hardware restart (`boot_id` change), invalidate old observations, mark unresolved outcomes `unknown`, rediscover and validate the descriptor and general status, and resume normal commands only when the necessary conditions are established. Do not replay a modifying command, including reboot. The Device session ID remains independent of hardware boot identity. Do not convert lost communication into fabricated terminal success/failure.

## 4. Acquisition, state and publication

Receiver-specific defaults, configurable independently for each property or coherently acquired group:

| Setting | Default |
| --- | ---: |
| `acquisition_period_ms` | 1000 |
| `publication_period_ms` | 1000 |
| `cache_ttl_ms` | 500 |
| `stale_after_ms` | 3000 |

These are conservative starting values, not measured hardware requirements or defaults imposed on other models. Schedule acquisition and publication independently with asyncio tasks. Never overlap scheduled acquisitions of the same property/group. If a scheduled instant is missed because the preceding acquisition is still running, skip it rather than accumulate a backlog; resume at the next scheduled instant. This does not preclude parallel acquisition of independent groups where supported by the hardware and protocol. Coordinate on-demand reads with the same authoritative observation and actual hardware constraints.

Expose two state groups:

| Group | Content | Example NATS subject |
| --- | --- | --- |
| `frequency` | Verified frequency, observation quality and timestamps, relevant diagnostic reason | `state.receiver.pippo.frequency` |
| `status` | Calibration validity, current activity, active hardware fault/error codes from the general status query, observation quality and timestamps | `state.receiver.pippo.status` |

Keep the status fields together because they come from one hardware query. Do not publish each field separately or imply that frequency and status were sampled simultaneously. Both groups have independent acquisition/publication settings. `GET /state` returns both groups from memory and does not contact hardware. Hardware connectivity and NATS connectivity are reported in health. `GET /frequency` and `fresh=true` follow the existing agreed cache semantics; a cache hit never updates observation timestamps. Apply immediate invalidation when evidence requires it, even before the stale threshold or TTL expires. Preserve the public quality vocabulary and the receiver-specific evidence (`CALIBRATING`, `TUNING`, `UNVERIFIED`, `FREQUENCY_READ_FAILED`, etc.). Do not fabricate a calibration boolean when unknown.

Publish periodically even when values do not change, preserving acquisition/reception timestamps. Publication does not trigger a new hardware acquisition. Use the agreed per-subject sequence, session identity, schema version, configuration revision and publication metadata. No generic scheduling library or extra heartbeat is needed.

## 5. Operation register and cancellation

Retain the common typed endpoints and UUID-based admission, with one in-memory register and the existing lifecycle vocabulary. Short frequency sets return verified results; calibration, scan and reboot return `202 Accepted` on admission. Follow the approved receiver numeric constraints, calibration invalidation and restoration, scan semantics, BUSY rejection, timing, cancellation, stop and recovery rules. No implicit queue and no automatic replay.

Retain terminated records for up to 24 hours and at most 1,000 records by default (both configurable); evict oldest eligible records when either limit requires it. Do not persist the register across Device restarts.

- Requests rejected before admission (including invalid parameters and BUSY) do not create an operation record. Their UUID can be submitted again. Check already-registered UUIDs atomically and reject duplicates with the agreed `409 DUPLICATE_OPERATION_ID`; do not interpret a new attempt as a retry of a possibly executed operation. Record an admitted operation before any hardware effect. A hardware rejection or failure after admission does not erase its record.
- An operation with status `unknown` and unconfirmed cessation must remain retained regardless of the limits and block incompatible work until safe conditions are established.
- If cessation has been verified but the outcome is irrecoverable, retain status `unknown` and apply the normal terminated-record retention policy. Do not manufacture a terminal outcome or add a new public lifecycle state.

Cancellation uses the target operation UUID in `POST /operations/{id}/cancel`; no second client-generated UUID is required. Each HTTP request still has a diagnostic correlation ID. The approved response distinction refines the original #45 cancellation rule:

| Condition | HTTP response |
| --- | --- |
| Newly accepted cancellation | `202 Accepted` |
| Cancellation already in progress | `202 Accepted` |
| Operation already confirmed cancelled | `200 OK` |
| Operation not cancellable, or completed with success or failure | `409 Conflict` |
| UUID unknown to the register | `404 Not Found` |

A repeated accepted cancellation must not send another hardware cancellation command or reset the stop deadline. Do not claim cancellation when execution has completed normally or stopping is uncertain. Follow the contract's calibration finalization and controlled-stop behavior. Exact response bodies and handling of unresolved/irrecoverably unknown states must preserve these semantics and remain implementation review details.

## 6. NATS availability and health

NATS is not required to start or operate the Device. While the broker is unavailable, continue hardware acquisition, HTTP service and permitted hardware commands. Suspend publication and reconnect automatically. On reconnection resume current-state publication; do not accumulate or replay a queue of missed messages or operation transitions. Clients may recover current state and retained operation records through HTTP. Ensure library buffering/reconnect behavior respects this policy. No durable history, acknowledgment scheme or additional application-level replay mechanism in #47.

`GET /health` is passive, lightweight and reports the three separate components:

| Component | Values |
| --- | --- |
| Device health | `healthy`, `degraded`, `unhealthy` |
| Hardware health | `healthy`, `fault`, `unknown` |
| NATS connection | `connected`, `disconnected` |

Include `hardware.connected` and `device.ready` booleans. `ready` means initialization has completed and the Device is ready for operational requests subject to hardware preconditions; it is not a promise that every command will succeed. NATS disconnection degrades Device health but does not by itself disable operational requests. Do not infer hardware health from connectivity or invent unknown values. Detailed activity, faults and observation quality remain in state. Document and test exact transitions for startup, failure and recovery.

Publish health on `health.receiver.pippo` every 1000 ms by default (configurable), also immediately when health changes, subject to broker availability. Keep the public-interface metadata conventions and use the same authoritative health data for HTTP and NATS. Health GET never performs hardware I/O.

## 7. Persistent configuration

Use JSON with persistent integer `configuration_revision` (initially 1) and SHA-256 `configuration_hash`, as agreed in the public interface. Only explicitly public fields appear in HTTP and NATS; private endpoints and secrets must not leak. Do not make hardware capability limits writable through Device policy.

| Event | Required behavior |
| --- | --- |
| Unchanged restart or whitespace/key-order change | Revision unchanged |
| Effective validated API change | Increment revision |
| Valid manual effective change while stopped | Recompute hash and increment revision at startup |
| Invalid configuration | Refuse startup |
| Missing or invalid revision/hash metadata in an existing file | Refuse startup |
| Restoration of an older valid file | No guarantee of globally increasing revisions across manual rollback |

Hash a deterministic representation of effective parameters excluding the revision/hash metadata. The concrete canonical representation and validation rules must be documented and tested; do not treat this as a cross-language canonicalization standard. An initial file needs valid initial metadata; the exact provisioning procedure remains to be defined rather than silently accepting damaged metadata.

Follow the existing `GET /configuration` and `PATCH /configuration` policy: expected revision, all-or-nothing validation and serialized update, public hot settings applied to subsequent cycles, restart-required changes rejected by PATCH, no revision increment on no-op/rejection. Write a temporary file and atomically replace the original, then activate and acknowledge. Before a committed save, failure leaves the previous effective configuration unchanged; after commit, do not claim rollback without evidence. Do not promise unverified power-loss durability. Notify the full public effective configuration on the configuration subject on effective successful change, not periodically; no notification replay on broker reconnect. Include revision in state to let clients recover via GET. Exact save/activation failure recovery and publication ordering details still require implementation review.

No file watcher, automatic backup, automatic migration, historical version store or centralized configuration service.

## 8. Time and diagnostics

Use UTC ISO 8601 timestamps. Device-generated timestamps have precision up to microseconds. Preserve the precision of trustworthy hardware timestamps; `acquired_at` is null when absent or untrustworthy, not substituted with the receipt timestamp. `received_at` records actual receipt, and `published_at` records publication; a repeated publication or cache hit does not alter the first two. Report clock trust separately from verified value validity. Local timeouts, scheduling, cache age, freshness and durations use monotonic time. No Synqaro clock synchronization service; NTP/PTP is an infrastructure responsibility. Do not assert a clock synchronization guarantee that has not been verified.

Use Python's standard `logging` module. Emit structured JSON logs to stdout, with configurable standard levels (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`), default `INFO`. Include UTC timestamp, Device name, session ID and, when relevant, operation and correlation IDs. Log state transitions, errors, reconnections and configuration changes. Do not log each ordinary periodic acquisition at INFO. Preserve original diagnostic codes and evidence without leaking credentials. No Device-managed log files, rotation, centralized collector or database persistence; infrastructure owns destination and retention.

## 9. Alarms and independent safety — deferred architecture

Alarm management is a separate future architectural concern, not merely a logging severity or a state sample. Distinguish execution errors, alarms requiring attention or intervention, and deterministic protective actions. Future design must evaluate severity, thresholds, hysteresis, persistence, notification delivery, operator acknowledgment and clearing/return-to-normal rules. These are topics for design, not approved detailed alarm semantics or an alarm subsystem to implement in #47.

Safety must not depend on successful NATS delivery, an available human operator or an AI agent. Independent firmware/PLC protections and deterministic safety constraints remain authoritative where applicable. Existing receiver validation, faults and diagnostics must still be implemented; deferral does not authorize bypassing them. Do not introduce alarm classes, endpoints, persistence or infrastructure now. Revisit the topic when concrete safety requirements justify a design.

## 10. Implementation review and verification

Preserve the agreed common interface and receiver mapping in #45 except for the explicitly revised cancellation responses, simulator-only scope, reboot exposure and other refinements recorded here. Use typed code-first HTTP/OpenAPI/JSON schemas, the existing protocol adapter, and independent contract-based tests. The approved receiver behavior must not change to accommodate the Device. Verify at least:

- Installed Dummy Device starts/stops independently, resolves its configured simulator target, refuses a non-simulator target, and leaves unrelated processes alone. Framework-only behavior and #51 installation/package boundaries remain intact.
- HTTP description, health, state, configuration and operation endpoints; public schema, units, numeric validation and receiver-specific endpoints, including maintenance reboot. Passive reads produce no hardware I/O; timestamp/quality/cache behavior is independently checked.
- Scheduled acquisition without overlap or backlog, independent periodic state publication and coherent status, health cadence and transitions, NATS outage/reconnection without queued replay, session/sequence/configuration-revision semantics.
- Atomic UUID admission, pre-admission rejection, BUSY, retention, duplicates, cancellation responses and races, uncertain execution and verified cessation, no replay, hardware boot change/recovery and actual receiver constraints.
- Atomic configuration changes, revision conflicts, no-op/manual edits and invalid metadata, failed saves, private-field filtering and notifications; structured logs and no sensitive diagnostic leakage.
- Regression tests for existing framework and Dummy features; document actual test results, prerequisites, skips and verification limitations. No physical conformance claim.

The following were not given final concrete schemas or policies during design: exact response/error schemas and HTTP mappings beyond agreed cases, reboot admission/cancellation/result evidence details, health transition rules beyond the agreed semantics, configuration canonicalization/provisioning and exceptional save/activation recovery, snapshot/subscription races and session reconciliation, precise timestamp trust diagnostics, and dependency provisioning for Device-specific requirements. Keep implementation choices minimal and document them; obtain maintainer approval before changes to shared architecture, contracts, installation behavior or public semantics. Subsequent approved #47 refinement: install missing Python dependencies of the selected control system automatically without changing installed package versions; reject incompatible requirements. The NATS server remains a separately provisioned infrastructure service.

No generic Device framework, background process supervision, collective startup implementation, registry/leases, new GUI, orchestration, alarm subsystem, durable history, database access, bulk data path or production authentication/deployment infrastructure in #47. Retain the existing safety and authorization boundaries even where future authentication infrastructure is deferred.

### Source record

Reviewed against GitHub `main` on 2026-12-01, following merge of #51 (PR #52). Source blobs: `docs/device.md` `de2739736386c9d8c6246e0a51a0be6ef492e746`; `docs/device_public_interface.md` `d8bedd518248af5affdef6bfcb7a1dd834889258`; `docs/hardware_protocol.md` `ce04fb587cacd6c3a9df7336442e9d2d9fcfa635`; `systems/dummy/contracts/models/fictitious_receiver.yaml` `fe8cc157058c53c01fe353d37055979655704628`; `systems/dummy/docs/fictitious_receiver_contract_application.md` `71b80d8a055b4a981a148b9b7d9f22533b8eeeff`; `docs/control_system_installation.md` `995008e45f6b24b3205e8de099063d430b0b2b58`; `AGENTS.md` `a52b21b21a09217d151209746e1362febe4b87cd`. Decisions recorded from the maintainer's #47 design discussion following #51; no implementation or test run is claimed here.
