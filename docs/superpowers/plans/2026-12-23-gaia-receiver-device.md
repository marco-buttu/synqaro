# Gaia-inspired receiver Device Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver a simulator-only Dummy Device for the approved
Gaia-inspired UDP receiver and verify it alongside existing Devices
without changing shared public interfaces or infrastructure.

**Architecture:** One model-specific process owns a typed Gaia client
and a single-exchange arbiter, a passive observation store and local
operation register. Explicit FastAPI routes, private per-instance
configuration, best-effort Core NATS and optional registry use the
existing reusable Device mechanisms. The simulator remains independent.

**Tech Stack:** Python >=3.12, asyncio, FastAPI, Pydantic v2, Uvicorn,
existing NATS/HTTP registry helpers and stdlib UDP client, pytest with
unittest-compatible async cases. No dependency changes.

**Spec:** [approved Device design](../../../systems/dummy/docs/fictitious_gaia_receiver_device_design.md),
revision 0.1, exact approved draft commit
`aa4e4b9bb16e90ce6d0266fcde847f31b795cfa9`,
[approval](https://github.com/marco-buttu/synqaro/issues/70#issuecomment-7982660118).
The approved design governs; this plan maps its policies into concrete
files, signatures and tests, not new shared requirements. The
[hardware contract](../../../systems/dummy/contracts/models/fictitious_gaia_receiver.yaml)
revision 0.1, [protocol](../../../systems/dummy/docs/fictitious_gaia_receiver_protocol.md)
revision 0.1 / wire 1 and [verification](../../../systems/dummy/docs/fictitious_gaia_receiver_verification.md)
remain unchanged. Issue [#70](https://github.com/marco-buttu/synqaro/issues/70).
Task 1 is design approval and plan review; implementation tasks 2–7
map one-to-one to the issue checklist.

## Global constraints

- Read current `AGENTS.md`, required hardware workflow, public Device
  interface, model/contract and verification sources before each task;
  verify exact remote base, approvals and handoff. Stop on discrepancy.
- Use approved category `receiver`, model `fictitious_gaia_receiver`,
  version 0.1.0/API 1, fresh process UUID; separate wire and operation ID.
- Only independently managed, owned loopback simulators. Explicit
  concrete numeric IPv4 loopback hardware endpoint; port 1–65535,
  no default port. HTTP numeric loopback. No GUI, new shared/public
  interfaces, framework, existing Device/dispatcher or simquaro
  manager changes, new dependencies, contract or hardware client
  changes, production equipment or real-installation claims.
- All code, technical documentation, comments and commit messages
  in English. Keep new source inside
  `systems/dummy/src/synqaro_dummy/devices/gaia_receiver/`; reuse
  existing configuration, logging, publication and discovery code.
  Tests scoped to Dummy. No simulator flags in public API.
- One client instance, one UDP exchange at a time, no automatic
  modifying retry/replay, no fake timestamp, boot ID, bulk atomic
  read or cancellation; in-session unknown-write quarantine for
  entire affected channel cannot clear on read/reopen/revalidation.
- Observe raw codes 0–1023, channel 1–10, board index 1–2; strict
  integer/Boolean inputs, no physical unit for raw codes; mA, V,
  Cel for actual simulated read quantities. All indexed observations
  are separate. Expected values are independent literal contract
  assertions, not derived from code under test.
- Model-specific tests exercise actual owned loopback sockets with
  test-owned route, controlled monotonic time/barriers for races,
  no flaky-test retries and no traffic to real instruments.
- Every task is test-first (write targeted tests, observe meaningful
  red, implement, green; then independently review). Record actual
  prerequisites/results and patch checks. The maintainer applies/
  tests/commits/pushes; no direct GitHub writes. Update handoff
  on separate branch before implementation and on delivery and
  completion; verify remote results and item check before next task.
- From root after `bash install.sh --dev`, use `.venv/bin/pytest -ra`.
  Isolated reconstructed checkouts may lack dependencies; distinguish
  unrun/failing environment checks from passing tests. Full regression
  includes Chrome prerequisite; real broker tests require NATS.
  Opt-in pip/venv install tests remain explicitly unverified unless
  separately authorized. No code tests were run to approve this plan.

## File map and interfaces

All source paths below use the exact prefix
`systems/dummy/src/synqaro_dummy/devices/gaia_receiver/`:

| New path | Responsibility / task |
| --- | --- |
| `__init__.py`, `__main__.py`, `cli.py` | Explicit module entry, init/run, lifetime lock, foreground composed runner (2; registration in 5) |
| `config.py` | Strict Settings, Timing, typed public snapshot/patch and model-specific wrapper of existing private ConfigurationStore (2) |
| `observations.py` | Typed values, indexed sample store, state/readiness schema, time/quality, status observations (2, 3) |
| `state.py` | Concrete GaiaDevice, sole client ownership, identity/recovery, per-item polling and arbiter, side-effect policy (2–4) |
| `operations.py` | Strict command body/operation/error models and retained UUID admission/outcomes (3–4) |
| `api.py` | FastAPI typed public routes, middleware, safe errors, lifespan (2–5) |
| `publication.py` | Thin existing DummyPublisher integration for seven groups (5) |

New test paths, under `systems/dummy/tests/`, are
`gaia_device_test_support.py`,
`test_gaia_device_configuration.py`,
`test_gaia_device_lifecycle.py`,
`test_gaia_device_api.py`,
`test_gaia_device_operations.py`,
`test_gaia_device_faults.py`,
`test_gaia_device_publication.py`,
`test_gaia_device_processes.py`.
Reuse existing `gaia_test_support.py` UdpPeer/UdpRoute,
`GaiaReceiverModel`, `GaiaReceiverServer`, existing NATS/registry
and default-protocol Device test process conventions. Test oracles
may inspect literal datagrams or separate raw peer state;
do not inspect production private caches as the sole oracle.
No new fixture in a shared framework file.

Documentation introduced by Task 7:
`systems/dummy/docs/fictitious_gaia_receiver_device_reference.md`.
Design metadata and plan already committed before Task 2.

## Review focus

These error/race inputs are explicitly owned by the tasks below:

1. Validation of private config and HTTP canonical indices: invalid
   JSON, unknown fields, Boolean-as-int, leading zero, broadcast,
   invalid ports or mismatched model/name cannot silently provision
   or send (Tasks 2/3).
2. A read in flight while a write is reserved, then read fails:
   operation fails not_sent and is never revived by recovery;
   outcome/invalidation committed before arbiter release (Tasks 3/4).
3. A lost or delayed write request, including readback before delivery:
   same-channel write inhibition persists after fresh reads and
   socket/identity recovery, no automatic replay (Task 4).
4. Sustained fast fresh HTTP requests, slow/stalled NATS, and delayed
   registry lease: fair polling, no unbounded queue and no
   hardware/HTTP dependence on publication/discovery (Tasks 3/5/6).
5. Caller disconnect, shutdown while reserved/in flight, and restarts:
   known unsent failure versus unknown attempted send, owned cleanup,
   no hardware cancellation and no cross-session proof of cessation
   (Tasks 4/6).

---

## Task 2 — Configuration and lifecycle

**Files:** create `__init__.py`, `__main__.py`, `cli.py`,
`config.py`, `observations.py`, `state.py`, `api.py` at source
prefix above; create `gaia_device_test_support.py`,
`test_gaia_device_configuration.py`,
`test_gaia_device_lifecycle.py` at test prefix above.

**Consumes:** `GaiaReceiverClient.open(host, port, *, timeout=0.5)`,
`identity()`, `board_name()`, `reopen()`, `close()`;
`synqaro.device.configuration.ConfigurationStore`,
`default_path`, `device_logging`, shared registry argument helper.

**Produces:**

- `config.Settings`, `Timing`, `TimingPatch`, `PublicConfiguration`,
  `ConfigurationPatch`, `ConfigurationStore(path: Path, name: str)`;
  store `initialize(settings)`, `load() -> Settings`,
  `public() -> PublicConfiguration`,
  `patch(patch: ConfigurationPatch) -> PublicConfiguration`;
  immutable settings and lifetime `locked()`.
- `observations.Observation[T]` (frozen typed model, value/quality/
  acquired_at/received_at/reason); `Sample[T]` local ownership/
  monotonic receipt and invalidation; typed `Description`, `Health`,
  `Status` with identity/name observation and fault/quarantine
  collections, and `Snapshot` (extend in Task 3).
- `state.GaiaDevice(store, *, clock=None, client_factory=GaiaReceiverClient.open, broker_connector=None)`;
  `async start() -> None`, `async close() -> None`,
  passive `description() -> Description`, `health() -> Health`,
  `snapshot() -> Snapshot`. Own the sole client and background task;
  use injected monotonic/UTC clock supporting `monotonic()`,
  `utcnow()`; no dependency on default protocol wire/session code.
  Keep `publisher` absent/None until Task 5, guard notification
  calls (no placeholder shared publisher). Expose readiness on
  verified identity and local state; an intermediate development
  build is not advertised as a completed Device interface.
- `api.create_app(device: GaiaDevice, *, registration=None) -> FastAPI`;
  initial lifecycle, description, health, passive state and
  configuration GET/PATCH; extend in Task 3.
- `cli.main(arguments=None) -> int`, `cli.run(store, *, registration=None) -> int`
  and module `__main__` (`raise SystemExit(main())`). Registry
  arguments recognized as paired by existing validation, operational
  composition in Task 5; if given before Task 5 explicitly refuse
  rather than silently ignore.

- [ ] **Step 1 — Configuration and pure-model tests first.**
  Create tests with private temp dirs/files; assert:

  | Test | Independent assertion |
  | --- | --- |
  | `test_settings_defaults_and_strict_validation` | all seven timing groups default to 5000/1000/500/15000 ms; health 1000; timeout 500 (max 60000); retention 86400/1000; fixed model/name; reject ports 0, 65536, true; DNS, IPv6, 0.0.0.0, multicast, broadcast, remote IPv4; reject numeric strings, extra fields, invalid intervals, explicit null |
  | `test_private_store_and_lifetime_lock` | revision 1, mode 0600, no overwrite, lock conflict, bad name/model/private file metadata/symlink/duplicate JSON rejected, manual changed effective fields only increments revision; unchanged/reordered JSON preserved |
  | `test_atomic_patch_and_public_filtering` | revision conflict, invalid mixed patch and saved failure leave settings/revision unchanged; valid timing update atomic/revision+1, no-op unchanged; host/port/NATS/hash/timeout/log fields never exposed; offline retention change only |
  | `test_observation_model_quality_and_time` | default null/unavailable, valid sample with acquired_at null, received_at Device time, TTL and stale_after monotonic and independent, invalidation overrides reuse; cache/snapshot does not change times |

  Test successful PATCH with subsequent store load and failing
  save by injected OSError, not fabricated expected content from
  production schema. Build reusable fixture with async context
  manager starting server on 127.0.0.1 port zero, optional UdpRoute
  and raw UdpPeer, isolated settings file, explicit ASGI lifespan
  (`async with app.router.lifespan_context(app)`) and
  `httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")`;
  no external endpoint or new production test hook.

- [ ] **Step 2 — Lifecycle/API tests first.**
  `test_identity_and_passive_endpoints`: literal startup requests
  *IDN? and NAME?, exact replies "GAIA-INSPIRED RECEIVER 1" and
  "DUMMY-GAIA-RECEIVER"; readiness false until both then true.
  Description exact category/model/version/session/openapi, passive
  HTTP reads and config PATCH produce no UDP traffic (coordinate
  scheduler/barrier). `test_wrong_or_unavailable_peer`: own scripted
  bad/absent peer, HTTP remains available not ready; no writes;
  subsequent verified peer same endpoint recovers using fresh IDs,
  no replay. `test_init_run_and_cleanup`: module init with explicit
  host/port config, no hardware I/O, repeat refuses overwrite,
  run with invalid config refuses, foreground HTTP process starts
  independently, Ctrl-C closes owned client/lock and leaves
  simulator alive. `test_distinct_process_session`: new Device
  start fresh UUID and no restored observations.
  Use bounded synchronization and clean subprocess/port cleanup.

- [ ] **Step 3 — Observe red:**
  ```sh
  .venv/bin/pytest -ra systems/dummy/tests/test_gaia_device_configuration.py systems/dummy/tests/test_gaia_device_lifecycle.py
  ```
  Expected pre-implementation fail on absent package/interface,
  not missing dependencies (fix environment first).

- [ ] **Step 4 — Implement configuration and observation models.**
  Match existing model-specific ConfigurationStore wrapper; name
  follows shared private store, strict model/loopback/port policy;
  fields and defaults from design sections 2, 4, 7. All seven
  group fields and health cadence present from start. Strict
  PATCH only timings/health cadence, expected revision, no
  duplicate private fields in public settings. Scalar sample
  invalidation and freshness use the approved observation
  vocabulary; no fake acquisition time. Construct explicit
  typed identity/board observations and passive health/state.
  Do not predict initial zero/disabled samples.

- [ ] **Step 5 — Implement concrete startup/lifecycle and API.**
  Use typed client only. (1) open without traffic, verify exact
  identity/name with two bounded separate calls before ready;
  while unavailable retry only fresh identity at >=1000 ms
  following failed attempt; no queued operations, no invented
  handshake; socket error reopen/fresh client per design.
  (2) Revalidate periodic identity/name at their current group
  policy. (3) Passive description, health/state and config
  routes, structured correlation/error model with no private
  endpoint disclosure. (4) init/run commands as spec; lifetime
  lock, structured logging, Uvicorn graceful handler drain 2 s,
  explicit bounded close/cleanup. Cancel owned acquisition, close
  client and await release; no simulator/registry/NATS startup.
  Use a task-local arbiter rather than mandatory Device base
  class; Task 3 extends the single exchange to indexed samples
  and writes without replacing the lifecycle.

- [ ] **Step 6 — Verify green.** Rerun Step 3 (all pass).
  `.venv/bin/pytest -ra systems/dummy/tests/test_gaia_simulator.py systems/dummy/tests/test_gaia_client.py systems/dummy/tests/test_gaia_conformance.py`
  (existing 42 hardware tests, no new failures). Diff/check
  only expected Task-2 files, test actual module readiness/
  cleanup and verify no shared files changed.
- [ ] **Step 7 — Review and commit.** Record actual environment,
  red/green and limitations; independent review, maintainer
  patch, verification, commit `Add Gaia receiver Device configuration and lifecycle`,
  push; confirm issue Task 2. Publish next checkpoint only
  after remote blob/base verification.

## Task 3 — Typed commands, observations and operation admission

**Files:** extend `observations.py`, `state.py`, `api.py`;
create `operations.py`; extend test support, create
`test_gaia_device_api.py`, `test_gaia_device_operations.py`.

**Consumes:** Task 2 types/lifecycle, config timing, typed Gaia
read/write methods. **Produces:**

- `Snapshot` fields `drain_code`, `gate_code`, `enabled`,
  `drain_current` (ten index/value observations), `reference_voltage`,
  `adc_temperature` (two each), `status`, session/config revision.
  Group models expose per-index observation typed by property;
  no group quality or fake acquisition timestamp. `status`
  preserves individually observed identity/name, current/last-known
  channel faults, per-channel write-inhibition and operation IDs.
- `GaiaDevice.acquire(group: str, index: int, *, fresh: bool=False) -> Observation`;
  shared dispatcher only inside model-specific code; typed routes
  explicit. Use Sample and one arbiter; independent deadlines/
  reuse per index; passive state never performs I/O.
- `operations.CodeWrite(operation_id: UUID, value: int)`,
  `EnabledWrite(operation_id: UUID, value: bool)`, strict typed
  body/extra-field rejection; `Operation` and `OperationError`
  with channel, typed parameters/result (use strict/discriminated
  value model to retain Boolean vs int), status, accepted/started/
  completed times, correlation, cancellable false, safe diagnostic
  and write_outcome detail. `Rejected` carries HTTP status, category,
  code, message and details. `OperationRegistry(device)` with
  `async start(name, channel, body, correlation_id) -> Operation`,
  `get(operation_id: UUID) -> Operation`, `cancel(operation_id: UUID)`
  (raises typed rejection), prune eligible known records, close
  retained task. Device owns one register. Define internal outcome
  application before releasing exchange; Task 4 verifies adversarial
  recovery. Do not defer protective behavior to Task 4.
- Explicit GET/PUT paths exactly as design section 3: /channels/
  {channel}/drain_code, gate_code, enabled, drain_current (GET only);
  /reference_voltage/{index}, /adc_temperature/{index} (GET only).
  Common GET /operations/{operation_id}, POST /operations/{id}/cancel.
  Add generated x-unit metadata (mA, V, Cel).

- [ ] **Step 1 — API/observation tests first.**
  Implement tests with actual owned simulator, literal raw peer
  observation, and controlled scheduler barrier:

  | Test | Required assertions |
  | --- | --- |
  | `test_public_schema_and_passive_state` | exact routes/typed input ranges and physical units, no unsupported commands or wires, no physical unit for raw codes, all 44 initial null samples; state and health do not send; status identity/name independent, acquired_at always null |
  | `test_indexed_reads_and_writes` | drain 1 set 250 and 0/1023, gate 10 set 1023 then 0; literal readback exact, unaffected channel/code; Boolean enable then disabled current 25/0, change code while enabled, stored nonzero code retained on disable; board readings 2.5/5 V, 32/34 Cel; PUT ACK result is not sample; affected samples invalidated (enable invalidates current too) |
  | `test_strict_input_no_effect` | reject 0/11 channel, 0/3 index, 01/+1, string/true/fractional code, -1/1024, integer/string enable, wrong UUID/extra field and invalid paths; no modifying datagram/registered operation |
  | `test_fresh_cache_and_stale_individually` | separate per-index times; fresh=false cached valid within TTL, fresh=true actual I/O; TTL=0 always acquire; overdue stale retains value; failed/invalidated null; passive no I/O; publication later uses same samples |
  | `test_scheduler_fairness_and_hot_policy` | one active exchange; due periodic item after completed HTTP exchange, rotation among indices, skip missed deadlines, no HTTP flood starvation of due polling, hot periods rebase, no backlog or full-group lock; busy fresh read 409, valid reusable cache still available |

- [ ] **Step 2 — Operation tests first.**
  `test_operation_uuid_and_rejection`: accepted record exists before
  wire send, same UUID conflict even with changed valid parameters
  (409 DUPLICATE_OPERATION_ID), one request; different UUID while
  admitted write 409 BUSY / no second send; inspect via GET; cancel
  known record 409 NOT_CANCELLABLE, missing 404, no UDP.
  `test_reserved_write_after_read`: hold one poll read, admit one
  write while it is in flight, reject additional work, release read,
  then send exactly the reserved write. `test_known_ack_and_errors`:
  200 succeeded with typed value, remote 1100 known failed/rejected
  409 preserving code/symbol and current channel fault, other channel
  succeeds. `test_unknown_ack_safety`: hold/drop one actual write
  response, 502 unknown, latch committed atomically before another
  valid UUID on same channel can send. `test_operation_retention`:
  clock-controlled age/count, prune only known terminated records,
  active and unknown retained even over count; no persistent
  register. `test_caller_disconnect_preserves_record`: cancel
  HTTP awaiter after admission, then release ACK; eventual record
  succeeded and one send.

- [ ] **Step 3 — Observe red:**
  ```sh
  .venv/bin/pytest -ra systems/dummy/tests/test_gaia_device_api.py systems/dummy/tests/test_gaia_device_operations.py
  ```

- [ ] **Step 4 — Extend sample ownership, typed schemas and the arbiter.**
  44 individual indexed samples plus separate identity/name; typed
  resource-specific response model. Schedule each due item separately,
  no whole sweep lock. Atomic, event-loop-local reservation: an
  admitted write may wait for only the current read; due periodic
  acquisition gets next slot after HTTP exchange unless the existing
  admitted write has priority. Reject fresh reads if not reusable and
  busy, skip missed deadlines, rotate and yield fairly. No implicit
  queue; recheck post-read readiness before write. Preserve sample
  receipt instant at typed result, monotonic age, never fake
  hardware time. Implement grouped snapshot and fault/inhibition
  status, no physical-unit conversion. Update state and operation
  effects synchronously before releasing exchange ownership.

- [ ] **Step 5 — Implement typed operations and explicit API.**
  Validate canonical path token and strict body before admission;
  create record atomically before effect, shield retained task from
  HTTP caller cancellation. Single modifying reservation, IDs
  duplicate-check first after validation. On ACK set result/status,
  invalidate affected sample only (enabled/current together).
  On known remote rejection or proven no-send => failed; on any
  admitted possible send lacking terminal evidence => unknown,
  own-channel latch plus affected-sample invalidation atomically
  (even before Task 4). Cancel never sends; no stale sample
  substitution. Use category/status/error mapping in spec sections
  5–6; per-item GET failure structured non-success, passive state
  carries null observation; all errors sanitized. Keep retention
  bounded for known terminated records, active and unknown retained.
  Update status fields before admitting next command. Reuse
  existing configuration/health/public error behavior.

- [ ] **Step 6 — Verify green.** Rerun Step 3, both Task-2 tests
  and three existing Gaia hardware tests. Check independent
  assertions: no code oracle shares implementation's parser/
  conversion; no new default-protocol imports in Gaia Device.
- [ ] **Step 7 — Review/commit.** Independently review task,
  particularly state/admission atomicity and unknown latch already
  protective. Commit `Implement typed Gaia receiver Device interface`
  after maintainer verified patch, remote verify, issue task check.

## Task 4 — Transport failures and unknown write outcomes

**Files:** extend `state.py`, `operations.py`, `api.py`,
`observations.py` only if needed for verified scenarios; create
`test_gaia_device_faults.py`, extend support/API/operation tests
if necessary. No hardware simulator/client changes. Task 3
already classifies unknown writes and blocks same-channel effects;
this task exercises real fault boundaries and completes recovery.

**Consumes:** existing UdpPeer/UdpRoute (hold_next, held, release,
inject, recorded received/forwarded), literal wire peer or
typed client for server path; existing operations/status/arbiter.
**Produces:** same public API, no new endpoint. Verified
revalidation, error classification, retained outcome policy,
fault isolation, read scheduling and bounded shutdown.

- [ ] **Step 1 — Independent delivery fault tests first.**
  Use route holds and barriers around an actual admitted write;
  select packet by literal command/ID, independent raw peer reads
  actual simulator state; no expectation derived from codec.
  Set bounded test timeout and controlled scheduling to prevent a
  test's poll from accidentally consuming a write fault.

  | Test | Required assertions |
  | --- | --- |
  | `test_lost_request_vs_lost_response` | exactly one write attempted in both; no execution vs actual code 250 observed independently; both HTTP 502/operation unknown, channel inhibited, unaffected channel works after identity recovery; no resend |
  | `test_delayed_request_after_fresh_read` | hold request, timeout, revalidate, fresh read initial 0, release old SETD, observe 250 independently; original remains unknown, fresh observed value accepted, ordinary fresh=false read still performs actual UDP despite reusable cache on inhibited channel, same-channel different UUID refused before UDP even if requested readback matches |
  | `test_wrong_peer_id_malformed_and_duplicate` | wrong source/ID, malformed and late/duplicate replies cannot complete active call; idle poll/next typed read correct; fixed deadline not extended; matching invalid payload fails protocol and possibly attempted write unknown; diagnostics preserve failed request ID when available |
  | `test_socket_reopen_and_identity_revalidation` | real socket I/O failure injected at socket/loop boundary, explicit reopen plus independent fresh identity/name; no replay, latch persists, HTTP remains reachable, unavailable peer / wrong identity cannot admit command |
  | `test_remote_channel_fault_isolation` | raw local test fixture sets channel fault, exact 1100 rejection, all four affected samples unavailable, write pre-rejected after observation, others usable; fresh successful bias read clears fault inhibition only, does not clear independent unknown latch; prior fault last-known on loss |
  | `test_failed_read_before_reserved_write` | actual held failing read before reserved accepted write => terminal failed with not_sent, no SETD, no later send on successful identity revalidation |
  | `test_close_and_cancellation_outcomes` | before-send pending reserved write failed not_sent, during send/response wait unknown, no hardware cancellation; already validated ACK preserved; no leak of client/socket/config lock, no simulator shutdown; close without waiting full 60s configured timeout |
  | `test_fresh_isolated_recovery_session` | separately stopped/isolated old route, keep old delayed packet unreachable; new simulator on distinct endpoint, fresh process/session and observed startup state; old operation not claimed succeeded or failed; document no durable latch / no authorization to restart old endpoint |

  Also assert unexpected validated error pairs become PROTOCOL
  GAIA_REMOTE_REJECTION with remote code/symbol and known rejected
  write; ordinary timeout/protocol failure marks passive readiness
  false and sample availability immediately; fresh identity
  revalidation bounded and backoff at least 1000 ms after failed
  attempt (controlled clock). Other read failures return non-success
  structured errors, not stale success. NATS/registry not required.

- [ ] **Step 2 — Run new tests to expose gaps.**
  `.venv/bin/pytest -ra systems/dummy/tests/test_gaia_device_faults.py`.
  Some may already pass Task 3 safety logic. Record actual passes,
  any meaningful failures or missing prerequisites; do not
  manufacture red if already correctly implemented.
- [ ] **Step 3 — Implement/refine only evidenced gaps within design.**
  Preserve `GaiaClientError.write_outcome`, request ID/code/symbol;
  handle `GaiaCancelledError` separately (inherits CancelledError).
  On identity or transport loss invalidate observations and recheck
  readiness before transmission, no operation derived from unrelated
  read. Revalidate with fresh identity/name; socket failure reopen
  before probe, healthy timeout need not replace client; backoff and
  no retry of modifying calls. Preserve affected-channel latch even
  after valid read/fault clear or socket recovery. Qualified
  connection/health based on evidence, fault current vs last-known.
  On close stop admission and new scheduling, fail reserved unsent,
  explicitly close active client, preserve validated evidence and
  classify possible send unknown, bounded shielded cleanup and log
  if budget exceeded. No shared transport/interface extension.
- [ ] **Step 4 — Verify green.** Run Task 4 tests three separate
  times (no masking), then all five new Device test modules (configuration,
  lifecycle, API, operations, faults; support file is not a test)
  and all three Gaia hardware suites; each must pass without
  skipped applicable cases. Use the exact test paths created
  above; record counts/times. Independently review real packets/
  state and recovery, not only mocks.
- [ ] **Step 5 — Review/commit.** Maintainer patch/test, commit
  `Verify Gaia Device transport failures and uncertain writes`,
  verify remote scope and exact blobs; task checklist/update.

## Task 5 — Core NATS and Device registry

**Files:** create `publication.py`, modify `state.py`,
`api.py`, `cli.py` (only model-specific paths); create
`test_gaia_device_publication.py` and extend lifecycle/test
support as needed.

**Consumes:** existing
`synqaro_dummy.devices.publication.DummyPublisher` and
`connect_nats`, shared `DevicePublisher`, existing
`devices.discovery.add_registration_arguments`,
`registration_options`, `make_registration`, shared worker
interface and exact description; Task 3/4 passive group schemas.
**Produces:** `publication.STATE_GROUPS` tuple of seven exact
group names from design, `GaiaPublisher(device, *, connector=connect_nats)`
using DummyPublisher (or existing DevicePublisher directly with
explicit callbacks if needed; no shared change). Device start
and close actual publisher, `publisher.offer("operations", operation)`,
`publisher.health_changed()`, `publisher.configuration_changed(result)`;
optional worker started/stopped by lifespan and composed by CLI.
No additional Device registry endpoint, no simulator registration.

- [ ] **Step 1 — Publication and registry tests first.**
  Use controllable broker for failure ordering and real NATS/
  registry process acceptance. Reuse `Broker`/`until` from
  `systems/dummy/tests/dummy_tests/devices/publication_test_support.py`
  and the real broker/registry process conventions in
  `systems/dummy/tests/dummy_tests/devices/test_device_registry_processes.py`.
  Gaia-specific tests must launch the actual module (the existing
  foreground_cli helper invokes `python -m synqaro`). Verify:

  | Test | Required assertions |
  | --- | --- |
  | `test_state_group_payload_and_sequences` | exact state.receiver.gaia-a.{drain_code,gate_code,enabled,drain_current,reference_voltage,adc_temperature,status}; nested indexed samples typed, individual times/qualities, device name/category/session/schema/sequence/config revision/publication time; repeated unchanged sample same receipt time; no hardware I/O triggered by publication; per-subject sequences start 1/increase, new session resets |
  | `test_operation_config_and_health_publication` | operation transitions incl unknown, current fault/latch status, effective config change once (no-op/rejected none), health cadence/change, HTTP and NATS same passive model, no private fields |
  | `test_broker_loss_and_recovery` | actual/fake stalled or disconnected NATS does not delay UDP/HTTP operation or polling; no replays on fresh broker connect, current periodic state visible; health degraded but ready if peer valid, return to connected |
  | `test_registry_optional_and_unavailable` | no registration unless both flags; paired origin validation, exact description before registering, registry down does not stop Device/UDP/NATS, recovery then discovery and lease release; no device hardware probe for registry readiness |

  Respect existing at-most-once semantics, no assertion that each
  subscriber receives all transitions. Use HTTP authoritative records
  during loss. Verify publication of unknown does not imply failure
  and does not clear latch on broker/registry recovery.

- [ ] **Step 2 — Observe red.**
  `.venv/bin/pytest -ra systems/dummy/tests/test_gaia_device_publication.py`.
- [ ] **Step 3 — Compose existing publisher and registry.**
  Device owns publisher start/close, passive callbacks only,
  health changes and operation/config notifications, preserve
  shared queue/drop/sequence semantics; no new broker code.
  Existing registration helper uses exact local listener
  description and paired run flags; CLI create worker without
  shared changes, lifespan start/stop with bounded worker
  cleanup while event loop still available. No lock across broker/
  registry I/O in hardware state. Registry startup never gates
  hardware/NATS; NATS not a hardware readiness dependency.
- [ ] **Step 4 — Verify green.** Run all six new model Device test modules (configuration,
  lifecycle, API, operations, faults, publication) and the following
  actual existing coverage:
  ```sh
  .venv/bin/pytest -ra systems/dummy/tests/dummy_tests/devices/test_publication_contract.py systems/dummy/tests/dummy_tests/devices/test_device_registry_processes.py systems/dummy/tests/dummy_tests/devices/test_device_interface_conformance.py
  ```
  Report real broker/registry availability and applicable results.
  Inspect diff for no shared changes and no endpoint/secret leak.
- [ ] **Step 5 — Review/commit.** Commit
  `Publish and register the Gaia receiver Device`, review,
  maintainer local checks and remote exact commit verification.

## Task 6 — Standalone and mixed-Device acceptance

**Files:** create `systems/dummy/tests/test_gaia_device_processes.py`;
modify only model-local test support and in-scope model Device
files if a specific acceptance failure establishes a defect
(independently document/review fix before delivery).
Reuse the default receiver case from `CASES` in
`systems/dummy/tests/dummy_tests/devices/test_device_interface_conformance.py`;
`process_environment`, `provision_peers`, `foreground`, and
`loopback_socket` from `test_device_process_isolation.py` for the
default-protocol process; real NATS/registry machinery in
`test_device_registry_processes.py`. Build the Gaia launch helper
separately (the existing foreground_cli is hardwired to synqaro);
readiness predicate does not assume NATS disconnected when testing
a connected broker. Reserve distinct HTTP ports and use real
loopback actual hardware endpoints. Do not modify
default model code/tests or shared provisioning to make Gaia fit.

**Consumes:** complete model Device, independent simulator foreground
module, model CLI, existing default-protocol simulator and Device,
shared registry and real NATS. **Produces:** reproducible process-level
acceptance evidence, no new production interface.

- [ ] **Step 1 — Write actual process acceptance tests.**
  `test_standalone_gaia_process`: separate simulator process
  ephemeral UDP endpoint, provision private Device JSON, foreground
  Device process actual HTTP endpoint, await /description then
  readiness; observe typed SETD 250, GET drain code 250 and
  enable/current 25 then 0; actual process-based publication and
  discovery, passive state and unknown read limits. Clean shutdown
  releases its config lock/ports but leaves simulator/other services.
  `test_default_and_gaia_coexist`: launch a known default-protocol
  Device with its own simulator alongside Gaia, independent names/
  HTTP ports/owned hardware transport, same common HTTP discovery/
  NATS metadata, independently observe actual writes/reads. Stop
  Gaia hardware/Device and verify default Device unaffected; stop
  registry and NATS in separate tests and verify both Devices'
  HTTP/hardware continue; restore services, recover and verify
  independent session/lease semantics. Test no cross-target/
  wrong-peer effects, clean process-tree teardown and unchanged
  default CLI/manager operation. Distinct fresh endpoints and
  retained evidence of actual packet exchange, not sleep-based
  assumptions. Keep tests reliable using bounded readiness
  barriers and existing test process conventions.
- [ ] **Step 2 — Run new acceptance test first.**
  `.venv/bin/pytest -ra systems/dummy/tests/test_gaia_device_processes.py`.
  If already passes record actual result; do not induce a
  fake red. Any failure investigate underlying test/process/
  implementation evidence; no out-of-scope architectural fix.
- [ ] **Step 3 — Run complete targeted and default regression.**
  ```sh
  .venv/bin/pytest -ra systems/dummy/tests/test_gaia_device_configuration.py systems/dummy/tests/test_gaia_device_lifecycle.py systems/dummy/tests/test_gaia_device_api.py systems/dummy/tests/test_gaia_device_operations.py systems/dummy/tests/test_gaia_device_faults.py systems/dummy/tests/test_gaia_device_publication.py systems/dummy/tests/test_gaia_device_processes.py
  .venv/bin/pytest -ra systems/dummy/tests/test_gaia_device_faults.py systems/dummy/tests/test_gaia_device_processes.py
  .venv/bin/pytest -ra systems/dummy/tests/test_gaia_device_faults.py systems/dummy/tests/test_gaia_device_processes.py
  .venv/bin/pytest -ra systems/dummy/tests/test_gaia_simulator.py systems/dummy/tests/test_gaia_client.py systems/dummy/tests/test_gaia_conformance.py
  .venv/bin/python tools/validate_contracts.py contracts/examples/indicator.yaml systems/dummy/contracts/models/*.yaml
  .venv/bin/pytest -ra tests/test_contracts.py
  .venv/bin/pytest -ra
  ```
  Target suites require actual applicable passes; distinguish
  unavailable dependencies/real broker/Chrome, warning and
  opt-in installation skips. Capture output, Python, platform,
  branch, timings; no blanket success if applicable tests unrun.
  Existing #68 full default result is historical, not #70 proof.
  Compare entire branch diff against verified main and approved
  plan; framework, protocol, existing Devices, manager, GUI
  unchanged. Verify no hidden changes through dependencies or
  packaging. Test source/installed-environment import only as
  actually available, don't claim real pip/venv installation.
- [ ] **Step 4 — Review/commit.** Independent acceptance and
  branch scope review; maintainer full regression on exact
  intended applied bytes. Commit
  `Verify standalone and mixed-protocol Device operation`,
  verify remote commit and test evidence.

## Task 7 — Operation guide and architectural findings

**Files:** create
`systems/dummy/docs/fictitious_gaia_receiver_device_reference.md`
only, unless a separately approved correction is needed.

**Consumes:** final implementation, Task 6 evidence, spec/approval
and existing public/contract docs. **Produces:** practical reproducible
reference, actual verification/limitations and fit assessment.

- [ ] **Step 1 — Document exact commands and evidence.**
  Launch independently managed simulator and actual Device module
  init/run with explicit selected endpoint and private config;
  paired registry flags/HTTP and NATS metadata, code/fresh reads,
  write UUID/cancel refusal, raw-code bounds, mA/V/Cel, state/
  health and config revision, unknown outcome and channel latch.
  Include verified commands against owned ephemeral endpoint,
  specific operation status/error and no replay, distinct fresh
  endpoint simulator-only operator recovery, no durable quarantine
  or physical safety. Explicitly document current CLI/manager
  limitation and concrete source paths; no new abstraction
  recommendation without evidence. Trace every design acceptance
  section to actual tests and results including full default
  test count/skips/warnings/prerequisites, verify unchanged
  shared code. Do not claim physical hardware or unrun installation.
- [ ] **Step 2 — Verify example and traceability.**
  Extract/run exact example in isolated foreground process with
  actual owned ports and expected output; validate references,
  API schemas and test names against final code, clean teardown.
  Recheck docs-only diff. If behavior changes, pause and revisit
  prior task/tests/approval; docs only do not imply new full
  regression rerun. Record actual outcome/no missing claims.
- [ ] **Step 3 — Review/commit.** Independent complete-branch
  review against approved design and issue scope; maintainer
  apply/commit `Document Gaia receiver Device integration and verification`,
  verify remote content and issue checklist. Prepare PR title/body
  with `Closes #70`, actual test results/limitations; maintainer
  opens/reviews, explicitly authorizes and performs merge.
  Verify merged tree and issue/PR closure, publish separate
  handoff checkpoint. Do not merge handoff into main.

## Plan review and acceptance gate

This plan covers every approved design section: identity/private
provisioning/lifecycle (2), typed observations/HTTP/admission (3),
uncertainty/readiness/cleanup and recovery (4), configuration and
NATS/registry (2, 5), mixed-process integration/full regression
(6), and actual documentation/architectural evidence (7).
Task 3 includes mandatory protection before any modifying command
is usable; 4 cannot be used to defer unknown-write safety.
The task gates and proposed decomposition support the established
maintainer-run patch/commit process. Approval of design revision
0.1 is recorded in the design; this plan requires explicit
maintainer review/confirmation before implementation. No
implementation experiments or test outcomes are claimed for the
plan-only change. No shared-framework/interface change authorized.
