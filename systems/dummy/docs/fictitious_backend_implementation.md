# Fictitious backend implementation

Issue [#48](https://github.com/marco-buttu/synqaro/issues/48), approved
[contract revision 0.2](../contracts/models/fictitious_backend.yaml) and
[SQDP v1](fictitious_backend_data_protocol.md). This is an incremental
implementation record. For the final simulator verification status see the
[conformance matrix](fictitious_backend_conformance.md#final-verification-and-closure-record-2026-12-04)
and [operating guide](fictitious_backend_reference.md); no physical hardware
conformance is claimed.

## Phase 1: structured definitions and profile

The backend-specific generator projects the approved YAML into Python runtime
definitions. Runtime packages do not load YAML or require authoring dependencies.
The profile provides control descriptor encoding/validation, integer setting
validation, common and model-specific diagnostic codes, and control transport
limits. It does not implement hardware effects or procedure state transitions.
The backend instance settings contain identity, firmware labels and a data port;
operating defaults are taken from the approved contract. Port 9003 is a local
simulator configuration default, not a required protocol port. The eventual
simulator startup must check the distinct control/data endpoints and bind both
before claiming readiness. The configuration helper checks the port bounds,
identity and complete descriptor size. Firmware labels do not establish verified
firmware compatibility.

No model registration is added yet: the existing registry requires a runnable
model factory and fault factory. Register the backend when it can be started
without exposing an incomplete simulator. No framework or receiver changes,
new runtime dependencies, device or GUI implementation are included in this
phase. The remaining client status/recovery adapters, data streaming and faults
belong to later phases. No shared extension is authorized by this work.

From the repository root with development dependencies installed:

```sh
.venv/bin/python tools/validate_contracts.py systems/dummy/contracts/models/fictitious_backend.yaml
.venv/bin/python systems/dummy/tools/generate_backend_contract.py --check
.venv/bin/pytest -q systems/dummy/tests/test_backend_profile.py systems/dummy/tests/test_receiver_contract.py tests/test_contracts.py
```

Regenerate the backend definitions with the same generator without `--check`
after an approved contract change. A stale projection is a test failure. The
profile tests use literal descriptor fixtures and independent setting boundaries,
not only round trips through the generated definitions. They exercise the
structured portions of `configuration_values`, `configuration_wire`,
`descriptor`, `fault_codes` and `control_recovery`; full behavioral scenarios
remain unverified.

### Verification evidence (2026-12-03)

Targeted execution in a reconstructed local checkout (earlier archive and
patches, not a full clone): 77 tests and 170 subtests passed, including 52 new
backend profile tests. The contract validator and generation check passed.
Relevant contract, codec, client, error catalog, receiver generator, receiver
reference, validator and contract-test files were compared by Git blob hash
with `fix-issue-48`. The initially absent generated receiver reference was
regenerated locally and matched the branch blob; it is not part of this patch.
A complete repository regression run, installed-system checks and backend
simulator conformance are not claimed. Re-run the targeted checks in the
actual checkout before committing this phase.

## Phase 2: control-plane simulator and spectrum producer

The registered `fictitious_backend` model uses the existing `SimulatorModel`,
`HardwareServer` and simulator-only fault controller. All backend behavior is
owned by Dummy; no framework, shared protocol or receiver source was changed.
The model applies settings atomically, owns acquisition tasks independently of
control sessions, retains the latest attempt for each procedure, and implements
controlled stop, execution deadlines, clock diagnostics and explicit reboot.
The control descriptor and operating defaults come from the phase-1 projection.

Complete spectra are immutable records with big-endian binary32 payloads in a
100-entry deque. Commit, sequence assignment and eviction counters are atomic
on the simulator event loop. A nominal Gaussian line at 65 percent of the band
and a random positive noise floor are simulator implementation choices, not
calibrated power or physical signal-processing guarantees. The simulator checks
integration and stop state every 10 ms; its actual scheduling is not hard
real-time. UTC backward movement is detected at clock observations and trust
recovers when UTC reaches the prior observed high-water mark. Fault activation
identities invalidate an affected integration even if the simulated clock fault
is cleared before the next observation. Arbitrarily brief external host clock
jumps between observations cannot be guaranteed detectable by this simulator.

The model-specific fault catalog already supports acquisition/configuration
failure, stalled acquisition, unconfirmed stop and UTC distrust. Shared control
wire effects use the existing `response_ready` hook. SQDP wire faults and full
fault/conformance coverage are deferred to the appropriate later phases.
The simulator has no Device, client factory or GUI controls yet.

**Intermediate integration limit:** the backend model is registered so that
its configuration and control server can be exercised through the existing
registry. It is deliberately not added to the default inventory until the SQDP
listener works. The advertised `data_port` is not listening in phase 2;
`data_clients` is always zero. The current worker's control-listener readiness
must not be interpreted as complete backend readiness. Distinct control/data
endpoints, startup bind failures, data listener lifetime, reboot cleanup and
subscriber counts must be verified in phase 3. If this requires a shared runtime
change, obtain separate maintainer approval. Do not claim complete hardware
simulator conformance or deploy this intermediate model for scientific use.

### Verification evidence

The independent phase-2 tests use literal control requests, a controllable
monotonic/UTC clock, independent binary32 decoding, and a real loopback TCP
control session. They check settings and conflicts, identity, timing and state
transitions, committed spectra and ring eviction, stop races and late stop
confirmation, original failure retention, UTC distrust and backward movement,
reboot/reset, registration and disconnection. The test for a stop after actual
single success expects NOT_RUNNING and retains the successful outcome.
These checks exercise portions of `scope_descriptor`, `setting_boundaries`,
`single`, `continuous`, `stop_and_race`, `execution_failure`, `restart`, `utc`
and `control_uncertainty`. They do not complete the scenarios that depend on
SQDP, the client library or additional fault coverage.

Targeted local execution in the reconstructed checkout: 112 tests and 252
subtests passed (60 backend tests, including 8 new phase-2 cases). The authoring
validator and generated-definition check passed. A broader selection including
receiver server/runtime tests exceeded the local execution time limit and is
not counted as passed. No full regression or installed-system verification is
claimed. The baseline registration, approved contract, phase-1 profile and
implementation record, model registry/interface, control server/session and
fault controller match the corresponding GitHub branch blob hashes checked for
this work. The reconstructed checkout is not a full verified branch clone.
Re-run these checks in the actual checkout:

```sh
.venv/bin/python tools/validate_contracts.py systems/dummy/contracts/models/fictitious_backend.yaml
.venv/bin/python systems/dummy/tools/generate_backend_contract.py --check
.venv/bin/pytest -q systems/dummy/tests/test_backend_profile.py systems/dummy/tests/test_backend_simulator.py systems/dummy/tests/test_receiver_contract.py tests/test_contracts.py tests/simquaro/test_model_boundaries.py systems/dummy/tests/dummy_tests/simquaro/test_config.py systems/dummy/tests/dummy_tests/simquaro/test_configuration.py
```

## Phase 3: SQDP codec and data server (initial partial integration)

The model-owned `sqdp.py` implements bounded, strict SQDP v1 frame encoding and decoding; `data_server.py` owns the TCP listener, four admitted connection slots (including handshakes), independent cursors, and bounded per-client transmission. One additional bounded rejection may be in progress; additional excess connections are closed. The ring is still owned by the acquisition model; a selected immutable spectrum remains valid if evicted during transmission. The event loop yields between frames, and no subscriber send is awaited by the producer. Slow clients can observe inclusive gaps; TCP buffers are not delivery acknowledgments. Idle peer EOF and extra client bytes are detected independently of production. In the initial partial patch, the model's `start_data` checked distinct ports, bound the data listener, and updated the diagnostic count from accepted subscriptions. When the data listener has been started, model close/reboot closes it and all connections; reboot rebinds it before the existing control server reopens.

**Integration blocker at the time of the partial patch (resolved below):** the ordinary Simquaro worker does not have a model startup callback or pass the instance host/control port into the factory. The partial patch deliberately did not alter framework code or publish the backend in the default inventory. The tests explicitly started the data endpoint; the standard worker could not yet start both endpoints. The simulator task was therefore incomplete at that point. The initial startup hook proposal, revision 0.1, awaited maintainer approval and was subsequently superseded by [revision 0.2 of the lifecycle proposal](fictitious_backend_startup_proposal.md). The proposal is necessary to fail startup on bind errors and avoid reporting ready without a data listener. No shared protocol or contract changes are made.

### Verification evidence (2026-12-03)

Targeted local execution in the reconstructed checkout: 137 tests and 252 subtests passed, including 25 new SQDP tests and 85 backend tests in total. The authoring validator and backend generated-definition check passed. Relevant base model, registration, configuration, contract, SQDP specification, worker, server, registry and model-interface blob hashes were compared with the published phase-2 branch revision; this is not a complete branch clone. Independent raw-byte fixtures exercise framing, numeric types, float32 payloads, malformed requests, four-slot admission, subscription modes, cursor boundaries, eviction during a selected send, and an unaffected second client/control connection. The slow-send test gates one selected send deterministically, and the send-deadline test uses a blocked transport double; this is not a physical throughput or sustained TCP saturation benchmark. The reboot test exercises the existing TCP control-server reboot path with an explicitly started SQDP listener. Standard worker startup/cleanup, the complete regression suite, installed-system checks, data-plane client recovery and model-specific data wire fault injection remain unverified. No hardware or firmware compatibility claim is made.

```sh
.venv/bin/python tools/validate_contracts.py systems/dummy/contracts/models/fictitious_backend.yaml
.venv/bin/python systems/dummy/tools/generate_backend_contract.py --check
.venv/bin/pytest -q systems/dummy/tests/test_backend_data_server.py systems/dummy/tests/test_backend_simulator.py systems/dummy/tests/test_backend_profile.py systems/dummy/tests/test_receiver_contract.py tests/test_contracts.py tests/simquaro/test_model_boundaries.py systems/dummy/tests/dummy_tests/simquaro/test_config.py systems/dummy/tests/dummy_tests/simquaro/test_configuration.py
```


## Phase 3 completion: worker lifecycle

The separately [approved lifecycle extension, revision 0.2](fictitious_backend_startup_proposal.md) resolves the startup blocker. `SimulatorModel.start(host, control_port)` is now mandatory and awaited before the existing worker listeners are constructed. The receiver implements a no-op, while the backend binds its data listener on the control host. Both models retain their existing close/reboot behavior. Worker cleanup attempts all owned resource closures even on startup or listener cleanup errors. The model registry, runtime supervision, control and SQDP wire protocols, approved YAML and package dependencies are unchanged. The initial optional registry callback proposal was not implemented. No default inventory change is included; a backend instance can be configured explicitly and started with the standard runtime. Defer the default inventory/installed demonstration until the communication library is ready.

The two new generic lifecycle tests and four backend runtime tests add independent coverage of startup order, partial startup cleanup, TCP descriptor and boot identity, actual acquisition and SQDP reception, reboot, stop, port collisions, occupied endpoints, failed-worker reaping and successful retry. These complement the existing SQDP tests rather than relying on a round trip through its codec. The runtime checks use owned temporary directories, worker processes and loopback ports; they do not access an installed running system. This covers startup-related portions of `scope_descriptor`, `restart`, `buffer_modes` and `control_uncertainty`, not full conformance.

Verification sources: published phase-3 branch `40f744145056f6fd30587e7adb31a1b9a13d0da9`; the current repository instructions, workflow, contract authoring guide, separation and installation documents were rechecked via GitHub (same revisions as the contract review). Relevant source and preimage blob hashes were checked against that branch. The local test checkout is reconstructed from earlier archives and patches, not a full clone; some unrelated documentation differs or is absent locally, so the current GitHub versions remain the authority. No source documents or unrelated files from the reconstructed baseline are included in this patch.
Verification on 2026-12-03 using Python 3.13.5: authoring validator and generated-definition check passed. The selection below passed 143 tests and 252 subtests; the separate existing runtime selection passed 3 tests (38 deselected). Total: 146 distinct selected tests and 252 subtests. Six new lifecycle tests passed, including real worker startup/reboot/stop and failure rollback. The rest of the runtime suite, full regression, installation and physical conformance were not run for this increment. No new runtime dependency or installed-system modification is involved in these checks.

```sh
.venv/bin/python tools/validate_contracts.py systems/dummy/contracts/models/fictitious_backend.yaml
.venv/bin/python systems/dummy/tools/generate_backend_contract.py --check
.venv/bin/pytest -q systems/dummy/tests/test_backend_runtime.py systems/dummy/tests/test_backend_data_server.py systems/dummy/tests/test_backend_simulator.py systems/dummy/tests/test_backend_profile.py systems/dummy/tests/test_receiver_contract.py tests/test_contracts.py tests/simquaro/test_model_boundaries.py systems/dummy/tests/dummy_tests/simquaro/test_config.py systems/dummy/tests/dummy_tests/simquaro/test_configuration.py
.venv/bin/pytest -q systems/dummy/tests/dummy_tests/simquaro/test_runtime.py -k 'lock_file_existence_does_not_mean_running or readiness_does_not_consume_faults_or_assert_health or concurrent_starts_create_one_child'
```

## Phase 4.1: managed control client

The backend profile exposes `create_control_client(host, port, *,
expected_hardware_id, clock=None, read_only=False, observe=None)`. It uses
`ProtocolClient` unchanged, with model-specific descriptor, general-status and
recovery-evidence validation. The expected hardware ID is supplied independently;
the advertised data port must differ from the control port. Bootstrap retains
validated descriptor/status for later SQDP identity checks. Current fault codes
(including unknown symbolic codes) are not confused with transport failure.

Use the shared `request` interface for get/set/status/run/cancel/reboot. Ordinary
responses retain their original wire fields; use `validate_status` for a fresh
general snapshot and `refresh_usable` for a setting or named procedure response
before relying on its model-specific contents. A lost modifying reply remains
uncertain; the shared recovery logic refreshes evidence and never replays the
operation. A malformed refresh cannot re-enable writes. Acceptance is not
completion. The factory does not connect or change hardware state on creation.
This increment adds no client-side polling, Device state, data subscription,
registry/GUI change or shared-protocol extension. A typed data endpoint and
combined-client lifecycle remain later work.

### Verification evidence

Source baseline: branch `fix-issue-48`, commit
`93d90586ea8797ea839089d3e2845737b6653703`. Required source-document blob hashes
were checked against this revision; the approved YAML and SQDP specification
are unchanged. The local profile, generated definitions, profile tests and
shared client, codec, errors, clock and transport were checked against the
published Git blob hashes. Local Python 3.13.5 execution in a reconstructed
partial checkout passed 108 tests (40 new control-client tests and 68 existing
profile tests). One generator test was deselected because the complete
repository/generator inputs were not reconstructed. Raw loopback TCP fixtures
exercise bootstrap, incompatible identity/port/status, read-only access,
setting and procedure responses, and lost set/run replies with no replay;
independent response fixtures test invalid recovery evidence. Simulator runtime,
full regression, installed-system checks and the full control-uncertainty
scenario are not claimed as verified by this increment. Re-run in the complete
checkout:

```sh
.venv/bin/pytest -q systems/dummy/tests/test_backend_control_client.py systems/dummy/tests/test_backend_profile.py
.venv/bin/pytest
```

## Phase 4.2: SQDP connection client

`DataConnection.connect(host, port, *, expected_hardware_id, expected_boot_id,
mode="live", sequence=None)` opens one data connection, sends one subscription,
and verifies hardware identity, boot identity and the requested inclusive resume
cursor before returning. The caller supplies the validated control endpoint and
identity; automatic endpoint discovery/lifecycle integration is later work.
The existing SQDP codec validates frames without changing the wire protocol.

`receive()` returns a frozen `ReceivedSpectrum` with decoded float32 values
(as a tuple of Python floats) or a frozen `Gap` with inclusive bounds. The
next expected sequence advances only at delivery. No acknowledgement, background
reader, extra application queue, or control request is introduced. Only one
receive may be pending. An invalid frame, identity or sequence mismatch, peer
error, transport failure or cancelled receive closes the connection. Explicit
`close()` is synchronous, idempotent and interrupts pending reception; the last
cursor is retained. Local SQDP errors, peer error codes/metadata, and transport
exceptions remain distinct for the subsequent retry layer. Connect and handshake
deadlines are 2000 ms; the existing codec enforces the send and incomplete-frame
deadlines. A subscribed idle connection has no application read timeout.
Automatic recovery, retry policy and initial subscription uncertainty reporting
are deferred to phase 4.3. The backend Device, GUI, and framework are unchanged.

### Verification evidence

Source baseline: branch `fix-issue-48`, commit
`dbf7709b454955d18662a7af42262f970b924171`. The approved YAML and SQDP spec
are unchanged. The reconstructed profile, generated definitions and SQDP codec
match the published Git blob hashes; the archived shared control client and
error-catalog files are older revisions, used only as import dependencies for
this data-plane-only test run. No shared control behavior is verified here.
Local Python 3.13.5 execution passed 48 independent tests with raw loopback
TCP peers and bounded timeout test doubles. These cover subscription modes,
identity, framing, payload values, gaps, sequence validation, error diagnostics,
idle reception, EOF, cancellation, and connection/handshake/frame deadlines.
No full checkout, simulator integration, regression suite, or hardware
conformance run is claimed. Re-run in the complete checkout:

```sh
.venv/bin/pytest -q systems/dummy/tests/test_backend_data_client.py systems/dummy/tests/test_backend_data_server.py systems/dummy/tests/test_backend_control_client.py
.venv/bin/pytest
```

## Phase 4.3: logical SQDP subscription and recovery

`DataSubscription(host, port, *, expected_hardware_id, expected_boot_id,
mode="live", sequence=None)` composes the existing single-connection client.
Construction does not connect. Each `await receive()` requests one spectrum or
inclusive gap and drives connection establishment and recovery until that event
is handed to the caller or the subscription ends. One receive may be pending;
no background reader, prefetch queue, control requests, or acquisition replay is
introduced. If no receive is requested, transport failures may remain unnoticed
until the next receive; there is no application heartbeat or idle timeout.

The logical cursor is initialized only by a validated `subscribed` frame and
advanced at event handoff, including across inclusive gaps. The first reconnect
after a transport interruption is immediate; failed connection/handshake attempts
and `MAX_DATA_CLIENTS` refusals are followed by the five-second retry pause.
`DataConnection` enforces the existing two-second connect/handshake and frame
limits. Before the first validated acceptance, retry the original subscription
mode and sequence. `initial_outcome_uncertain` is a sticky, caller-visible
indicator of a transient initial failure without confirmed acceptance (it is
conservative even if the request may never have reached the backend). A definite
capacity refusal does not by itself set that indicator. A later live acceptance
cannot establish the amount of any initial data loss.

All local SQDP violations, identity/boot or cursor mismatches and non-capacity
peer errors terminate the logical subscription and propagate the original error
and its diagnostics. The cursor remains available for inspection. EOF, connection
failures and incomplete-frame timeouts are retryable; they never advance it.
`close()` interrupts a pending connection, retry pause or idle receive promptly;
cancelling a receive also ends the subscription. Explicit close does not cancel
the caller's unrelated work. Neither recovery nor close affects hardware
acquisition. A new subscription requires an explicit caller decision; automatic
endpoint discovery from the control client and a combined library lifecycle
remain later work. No contract, shared protocol, framework or Device changes.

### Verification evidence (2026-12-03)

Source baseline: branch `fix-issue-48`, commit
`e5de7e815b53ada6b09b15bac094db9a8973a7eb`. The required document revisions were
rechecked via GitHub against the contract review record; the approved YAML and
SQDP v1 specification are unchanged. The local source tree was reconstructed
from the earlier section-6 archive and issue-48 patches because the execution
environment could not resolve GitHub for a full clone. The preimages of all four
changed files, backend profile and generated definitions, SQDP codec, simulator
model/configuration/faults/server, existing simulator test fixture, shared
simulator server/faults, and protocol codec/clock/transport matched the published
Git blob hashes. Shared control-client and error-catalog import dependencies
were older archive revisions; these data-plane tests do not verify their behavior.

Python 3.13.5 execution: the 48 existing single-connection tests passed before
implementation. After implementation the selection below passed 104 tests
(31 new cases: 30 client recovery tests and one integrated simulator case).
Independent raw TCP peers verify resumed cursors after spectra and gaps, partial
EOF and timeout, initial outcome uncertainty, failed connections/handshakes,
capacity rejection and retry pause, terminal protocol/identity errors and
preserved diagnostics, idle behavior, concurrent receive rejection, and prompt
close/cancellation. The integrated test aborts one server-side TCP connection,
keeps acquisition running, overflows the real 100-spectrum ring, checks the
exact inclusive gap and subsequent spectra without duplicates, and uses the
actual control-server reboot path to verify that recovery stops on a new boot.
The abort is a test injection, not a new public fault-injection capability.
These tests cover portions of `data_reconnect` and `data_retry_policy`; full
contract conformance, the public fault-injection suite, combined control/data
library integration, installed-system checks and full regression remain pending.

Re-run in the complete checkout:

```sh
.venv/bin/pytest -q systems/dummy/tests/test_backend_data_client.py systems/dummy/tests/test_backend_data_server.py systems/dummy/tests/test_backend_control_client.py
.venv/bin/pytest
```

## Phase 4.4: combined backend communication library

`hardware.fictitious_backend.client.BackendClient` owns the managed control
client and explicitly created logical data subscriptions. Construct it with
`await BackendClient.connect(host, control_port, expected_hardware_id=...)`.
Bootstrap validates the control descriptor and general status before returning;
failed or cancelled bootstrap closes the partial control connection. The
`read_only`, `clock`, and `observe` options are forwarded to the control client
(the clock option does not change SQDP timing). `request` forwards the existing
control verbs, response fields and failures unchanged; `ready` and
`writes_enabled` report the control client's existing states, not data-plane
or hardware health. No new polling, replay, control recovery or Device behavior
is introduced.

`await discover_data_endpoint()` returns an immutable `DataEndpoint` with the
control peer host, advertised data port, hardware ID and boot ID. It reads and
validates a fresh descriptor and general status, checks that the control session
has not changed during discovery, and rejects a disconnected, incompatible or
closed control client. It does not infer data readiness from control readiness.
`await subscribe(mode="live")` (or `"earliest"`) discovers the endpoint and
returns a pull-driven `DataSubscription`; no data connection is opened until
`receive()` is called. Explicit resume requires both `boot_id` and `sequence`:
refuse a previous boot's cursor instead of silently rebinding it to a new boot.
The SQDP handshake independently validates identity and the inclusive cursor,
including when a reboot occurs between discovery and first receive. Existing
subscriptions recover independently of control and keep the identity selected
at creation. A later control bootstrap never silently changes their identity.
The caller must explicitly create a new subscription after a terminal error.

Close individual subscriptions with their synchronous `close()`, or close the
whole library with `await client.close()`; the latter closes all owned data
subscriptions (including pending receives/retries) and the managed control
client. Concurrent close calls share the same cleanup task. Closed subscriptions
are discarded from the ownership set on the next subscription creation. Neither
kind of close sends cancel or reboot to hardware. The caller remains responsible
for requesting and stopping acquisition. Example:

```python
from synqaro_dummy.hardware.fictitious_backend.client import BackendClient

client = await BackendClient.connect(host, control_port,
                                     expected_hardware_id="backend-a")
try:
    subscription = await client.subscribe(mode="earliest")
    try:
        event = await subscription.receive()
        # Handle ReceivedSpectrum or Gap; inspect initial_outcome_uncertain.
    finally:
        subscription.close()
finally:
    await client.close()
```

This model-specific composition requires no new framework interface or protocol
revision. It is not registered as a generic console client or Device. Public
fault-injection capabilities, default inventory and installed demonstration,
GUI fit evaluation and complete conformance remain separate work within #48.

### Verification evidence

Source baseline: branch `fix-issue-48`, commit
`8d145c8aa0aa992ec8e70fd98159aafc539a290d`. The mandatory document revisions,
contract approval and SQDP specification were rechecked against the earlier
review record. The approved YAML and SQDP are unchanged. Direct GitHub clone
was unavailable (DNS resolution blocked); the test tree was reconstructed from
the section-6 archive and selected issue-51, issue-47 and issue-48 patches.
The documentation preimage, backend profile and generated definitions, contract,
SQDP specification, data client/codec/server, simulator model/configuration/
faults, shared protocol client/errors/codec/clock/transport, simulator server/
faults, system registration, system association, and existing control/data and
simulator test fixtures were checked by Git blob hash against the published
revisions. Unlike earlier data-only increments, the shared control client and
error catalog now match the published versions. This is still not a full clone.

Python 3.13.5: 239 selected tests passed, including 18 new combined-client tests.
These use independent raw control peers and the real loopback control/data
simulator to exercise fresh descriptor/status validation, partial bootstrap
cleanup, explicit resume identity, multiple subscriptions, close during discovery,
read-only behavior, cancellation, acquisition independence, data recovery when
control is unavailable, and explicit subscription after reboot. The existing
profile, simulator, control-client, SQDP client and SQDP server tests also passed
in the same run. This verifies portions of `data_recovery`, `recovery_detail`,
`identity`, `control_recovery`, `data_reconnect` and `data_retry_policy`, not
complete contract conformance. Full regression and installed-system verification
were not performed. Re-run in the complete checkout:

```sh
.venv/bin/pytest -q systems/dummy/tests/test_backend_client.py systems/dummy/tests/test_backend_control_client.py systems/dummy/tests/test_backend_data_client.py systems/dummy/tests/test_backend_data_server.py systems/dummy/tests/test_backend_simulator.py systems/dummy/tests/test_backend_profile.py
.venv/bin/pytest
```

## Phase 5.1: existing fault controls and verification

The backend already supports five persistent causes (acquisition failure,
configuration failure, acquisition stall, unconfirmed stop, clock distrust) and
common control-plane delivery effects through the existing `response_ready`
hook. There is no operational fault injection verb. The local simulator control
socket schedules finite effects and activates/clears persistent causes; normal
hardware clients do not have access to that management interface.

New independent tests use the actual local Unix control server and TCP control
and data listeners, not private mutation of faults to arrange the scenarios.
They check a lost set reply with managed recovery and no replay, lost run/cancel
replies with acquisition owned by hardware and observation from another client,
lost reboot acceptance with a new boot and empty ring, delayed control response
with another control client and data subscription still progressing, and a
persistent configuration fault with preserved value and explicit clear/retry.
The delayed response uses a controllable delivery clock. These cover portions
of `faults`, `fault_codes`, `control_recovery` and `control_uncertainty`. Existing
simulator tests cover the other persistent conditions; independent data-client
tests already exercise malformed/partial traffic from raw peers. They do not
provide public SQDP fault injection.

**Pending architectural decision:** the shared fault controller currently admits
model-specific persistent causes only. The remaining SQDP effects require finite
per-frame injection, not a persistent cause or a reinterpretation of ASCII
response corruption. See [model-owned fault delivery effects proposal 0.1](fictitious_backend_fault_delivery_proposal.md).
No framework or hardware behavior changes are included in this increment.
The SQDP delivery hooks and controller extension remain blocked pending explicit
maintainer approval; GUI evaluation and final conformance are also pending.

### Verification evidence

Source baseline: branch `fix-issue-48`, commit
`0242e7df34f5bb9a55836b09d0364b3f43663e94`. The required document revisions were
rechecked against the review record; contract 0.2 and SQDP v1 are unchanged.
Direct Git clone remains unavailable (GitHub DNS resolution failed). The local
tree is the reconstructed phase-4.4 checkout. The implementation-document
preimage, shared fault controller/control server/session, shared protocol
client/errors/codec/clock/transport, backend model/faults/data server/data client/
codec/composed client/profile/generated definitions, contract and SQDP document,
and six existing backend test files were checked against published blob hashes.
No complete checkout or installed-system verification is claimed.

Python 3.13.5: the five new local-control integration tests and the six existing
backend test modules passed (244 tests total). Full regression, CLI/worker
end-to-end fault scheduling and complete contract conformance remain pending.
Re-run in the complete checkout:

```sh
.venv/bin/pytest -q systems/dummy/tests/test_backend_fault_control.py systems/dummy/tests/test_backend_client.py systems/dummy/tests/test_backend_control_client.py systems/dummy/tests/test_backend_data_client.py systems/dummy/tests/test_backend_data_server.py systems/dummy/tests/test_backend_simulator.py systems/dummy/tests/test_backend_profile.py
.venv/bin/pytest
```

## Phase 5.2: model-owned delivery effects and public SQDP fault injection

The [model-owned fault delivery effects proposal 0.1](fictitious_backend_fault_delivery_proposal.md)
was explicitly approved by the maintainer on 2026-12-04 before implementing the
shared extension. The approved hardware contract 0.2 and SQDP v1 are unchanged.

`FaultDefinition.delivery_events` declares the mutually exclusive model-owned
frame events for a parameterless nonpersistent effect. The existing controller
validates admission, consumes finite occurrences atomically, and reports rule
provenance. Common control delivery events and their conservative compatibility
checks remain unchanged; model effects cannot use those events. Two custom rules
at the same event conflict, while rules at distinct model events may coexist.
Persistent causes retain their previous semantics. Catalog `compatible_with`
reports unconditional compatibility; the optional
`compatible_at_distinct_events` field identifies additional model-owned pairs
that can coexist only at distinct events. The latter is visible in the existing
JSON catalog (`simquaro --json fault list <instance>`); the ordinary text
catalog retains the unconditional list. Control transport effect validation
continues to admit only common control effects.

Dummy declares `sqdp_subscribed_ready` and `sqdp_data_ready`. The latter is
emitted once for a selected spectrum or gap, not when acquisition produces a
spectrum. The following finite effects can target either event:

| Effect | Selected frame behavior |
| --- | --- |
| `sqdp_disconnect` | Abort the connection before transmitting the frame. |
| `sqdp_partial_frame` | Send the 16-byte header and one metadata byte, then close. |
| `sqdp_malformed_frame` | Send the complete frame with its first JSON metadata byte replaced by `!`, then close. |

For example, using the already configured backend simulator instance name:

```sh
simquaro fault list backend-a
simquaro fault schedule backend-a sqdp_partial_frame --when sqdp_data_ready --times 1
simquaro fault status backend-a
```

The first matching event consumes an occurrence instance-wide. Evidence records
an opaque per-connection session identity and the frame kind in `target`.
The existing scheduling, cancellation and management envelope are reused; these
faults cannot be activated persistently. Capacity rejections and protocol error
responses do not consume the SQDP rules. Encoding and the bounded send deadline
remain model-local. A failed injection cannot advance the server cursor, mutate
retained spectra or stop acquisition. Other connections retain their own cursors.
A partial frame or disconnect is retryable by the managed data subscription;
a complete malformed frame is terminal. No extra reader, queue, CLI command,
operational hardware verb or shared wire format is introduced.

### Verification evidence

Source baseline: `fix-issue-48`, commit
`a656c2930e48929be3749e5a14f9e7637694bef5`, approved proposal blob
`44308c96a09710cb14f6c880e74ba21c6dacbf00`. Mandatory document revisions were
rechecked via GitHub against the prior contract review record. Direct clone
remains unavailable because GitHub DNS resolution fails in the execution
container. Tests use the previously reconstructed source tree. The five edited
file preimages match published blobs, as do the shared session, control, CLI,
worker and runtime files, receiver fault controller factory and receiver model,
SQDP codec, backend model and both data clients, and existing fault and wire
transport test fixtures. The reconstruction is not a complete checkout; no
full regression or installed-system verification is claimed.

Python 3.13.5: 312 selected tests and 37 subtests passed, including 33 new tests
(15 framework-only model tests and 18 backend integration tests). The framework
model verifies admission, invalid definitions, catalog compatibility, finite
consumption, cancellation and independent common effects without importing
Dummy. Backend tests use raw wire bytes and real local management and TCP
connections for all three effects at both events; they cover retry, initial
uncertainty, terminal diagnostics, exact cursors including gaps, unaffected
second subscribers and acquisition, rule cancellation, and error/capacity
response exclusion. One test invokes the existing CLI in a subprocess against
an actual worker, verifying catalog, invalid admission, scheduling, consumption,
normal reconnection and worker cleanup. Existing receiver fault and wire-effect
tests and framework transport tests were included. A larger selection reached
100% progress but did not exit before the execution timeout; its result is not
counted as a successful run. Complete contract conformance, GUI evaluation and
full regression on the actual checkout remain pending.

Re-run in the complete checkout:

```sh
.venv/bin/pytest -q tests/simquaro/test_model_delivery_faults.py tests/simquaro/test_protocol_transport.py systems/dummy/tests/test_backend_client.py systems/dummy/tests/test_backend_control_client.py systems/dummy/tests/test_backend_data_client.py systems/dummy/tests/test_backend_data_server.py systems/dummy/tests/test_backend_simulator.py systems/dummy/tests/test_backend_profile.py systems/dummy/tests/test_backend_fault_control.py systems/dummy/tests/test_backend_sqdp_faults.py systems/dummy/tests/dummy_tests/simquaro/test_faults.py systems/dummy/tests/dummy_tests/simquaro/test_wire_faults.py
.venv/bin/pytest
```

## Phases 7.1 and 7.2: independent contract verification

The [contract-conformance matrix](fictitious_backend_conformance.md) maps all
13 scenarios of approved contract 0.2 to specific executable checks and records
what those checks establish, including limitations of simulated time, controlled
transports and reconstructed sources. The six additional cross-plane cases
assert literal control responses and independently decoded SQDP frames for
setting boundaries, acquisition identity and retained snapshots, completion
versus cancellation, monotonic stop deadlines, original failure preservation,
explicit recovery, UTC trust and no synthetic backlog. They do not use internal
producer counters or ring contents as their oracle.

Source baseline `1827e1a6d05d22e34fd53c3924d568d185617122` was checked against
published Git blobs as detailed in the matrix. Python 3.13.5: 322 selected tests
and 37 subtests passed; the schema validator and backend projection freshness
check also passed. A full original-checkout regression and installed-system
verification are still required. No production or contract changes are included.
The maintainer deferred the GUI evaluation to issue #54 on 2026-12-04; it no
longer blocks #48. This decision leaves the approved hardware behavior unchanged.

## Phase 7.3: installed-system smoke test

The maintainer reported on 2026-12-04 that all tests passed after applying
phases 7.1/7.2; the corresponding branch commit is
`d4948184322d2ac183c976cd66a16727e871279c`. The actual checkout regression is
maintainer-reported, not a test run witnessed by the development agent. Exact
counts, skipped tests and browser/optional installer coverage were not supplied.

The opt-in [installed backend test](../tests/test_backend_installation.py)
uses the existing `SYNQARO_REAL_INSTALL_TEST=1` convention. It copies both
packages to a disposable source tree, invokes `install.sh` and `synqaro install`,
checks dependency consistency and the installed system association, removes
that source tree, and uses the installed launchers and Python interpreter from
an unrelated working directory with checkout import paths removed. It uses a
private temporary home, XDG configuration/runtime directories and dynamically
selected loopback ports; it verifies the runtime root before launching a worker.
It does not modify the existing default inventory or start receiver, Device,
NATS or GUI processes.

The test validates an explicit backend inventory, the public fault catalog,
foreground CLI startup, both endpoints discovered by `BackendClient`, two
single acquisitions with independent acquisition IDs and sequences 1 and 2,
128 finite nonnegative samples with the requested integration time, and
recovery from one injected partial SQDP spectrum without losing or duplicating
its sequence. It checks rule consumption and control status in the same boot,
client closure, worker shutdown, release of both ports and management resources,
unchanged explicit inventory, and uninstallation preserving the saved default
inventory. No default backend instance, installer change or production change
is introduced. This is an installed-system smoke test, not additional exhaustive
hardware conformance or a throughput measurement.

### Verification evidence (2026-12-04)

Source baseline `d4948184322d2ac183c976cd66a16727e871279c`: mandatory instruction,
workflow, contract/schema, protocol and architecture document revisions were
rechecked; approved contract 0.2, SQDP v1 and the approved startup/delivery
proposals are unchanged. The local reconstructed tree's complete `src` and
`systems/dummy/src` source-file sets (excluding generated caches/build metadata),
both packaging declarations, shell installers, and edited documentation
preimages match the published Git blobs. The local historical handoff differs
from the current repository; the published handoff was consulted. The complete
checkout has not been independently reproduced.

Python 3.13.5: the new opt-in test was collected and skipped as intended in the
ordinary invocation. Explicit full-install attempts failed at the framework
build-dependency step: pip could not obtain `setuptools>=68` in this environment.
No successful `install.sh`, `synqaro install`, dependency-consistency check or
uninstaller run is claimed for this new test. To independently verify the
installed backend portion, both wheels were built locally without build
isolation, installed with `--no-deps` in a fresh virtual environment, and a
private association was written manually. The shared installed-backend exercise
passed twice, including a repeat after deleting the temporary build source tree.
It used the actual installed entry points and interpreter, public CLI and real
TCP endpoints. This establishes the selected installed-package behavior, but
bypasses dependency resolution and public system installation; it does not
replace the full opt-in check. Neither result is a new full regression run.

Run the real test in the maintainer's complete checkout (package build/download
access may be required; no NATS server or browser is required for this test):

```sh
SYNQARO_REAL_INSTALL_TEST=1 .venv/bin/pytest -v -ra \
    systems/dummy/tests/test_backend_installation.py
```

Record its actual outcome, including any dependency or environment failure,
before finalizing the verification record in phase 7.4. GUI remains deferred to
#54. Do not mark skipped or blocked installation checks as passed.

## Phase 7.4: final documentation and verification record

The maintainer reported on 2026-12-04 that the real installed-system test
passed ("Il test passa, tutto fatto") after applying phase 7.3, published as
`2c11951eeb908ab28ab0276d8b04b6299b5ca183`. This completes the installed-system
verification previously blocked in the agent's environment. It is a
maintainer-reported result, not a new agent-executed test. The earlier report
of the full-suite pass at `d494818` is recorded separately; exact counts and
skip details are unavailable. The agent's selected run (322 tests and 37
subtests), schema/generation checks and installed-wheel results retain their
original scopes. Neither the timed-out full-suite attempt nor the failed
local dependency installation is counted as passed.

The [final matrix](fictitious_backend_conformance.md) consolidates all 13
scenarios and verification limitations. The [backend operating guide](fictitious_backend_reference.md)
provides explicit inventory, CLI, client and fault-control examples. The project
handoff and installation/separation guidance now point to #54 for GUI
assessment. Historical phase evidence and the approved contract and approval
records remain unchanged; the two shared simulator extensions retain their
separate approvals. Default inventory stays receiver-only; no production code,
installer or new architectural behavior is introduced in this phase.

The new operating guide's JSON inventory and Python example were executed
against the previously built, source-matched wheels installed without dependency
resolution in an isolated environment with a private manual system association.
Both the ordinary run and the run with a scheduled partial SQDP frame passed:
spectrum sequence 1, next cursor 2, rule consumption, successful CLI shutdown
and both ports released. Free loopback ports were selected for the test instead
of assuming the example ports were available. This checks the documented example,
not a new public installer or full regression run.

Source baseline: `fix-issue-48` at
`2c11951eeb908ab28ab0276d8b04b6299b5ca183`. Mandatory document and approved
contract revisions were rechecked against the published sources. The edited
existing documentation files were reconstructed and matched to their Git blob
hashes. This is a documentation-only closeout; it records the maintainer's
verification reports and the earlier independent evidence rather than claiming
a fresh complete regression. After review and merge, #49 may proceed without
GUI or shared Device-framework work. Do not interpret simulator verification
as a physical-hardware or firmware compatibility certification.
