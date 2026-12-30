# Reusable Device infrastructure

- **Issue:** [#58 — Implement and verify reusable Device infrastructure](https://github.com/marco-buttu/synqaro/issues/58)
- **Status:** Design approved by the maintainer on 2026-12-16; all three components implemented. See the [acceptance record](device_infrastructure_acceptance.md) for verification and remaining merge gates.
- **Source baseline:** [`56e9eb56cae94720d685e5fe94217088ccc33e72`](https://github.com/marco-buttu/synqaro/commit/56e9eb56cae94720d685e5fe94217088ccc33e72).
- **Authority:** [Device reuse decision (#50)](device_reuse_evaluation.md),
  [Device public interface](device_public_interface.md),
  [control-system separation](control_system_separation.md) and
  [installation guide](control_system_installation.md).

## 1. Package and dependencies

Place the reusable components in `src/synqaro/device/` within the existing
Synqaro distribution. Introduce `logging.py`, `configuration.py` and
`publication.py` as their increments are implemented; do not create empty
framework abstractions in advance. Each component can be used independently.
The control system depends on Synqaro, never the reverse. No mandatory base
class, generic runtime, Device registration, shared process, or command
dispatcher is introduced. Device construction, startup, shutdown, hardware
communication and model-specific decisions remain explicit.

The library uses the Python standard library. Configuration validation and
serialization are supplied by each model; Synqaro does not import Pydantic.
For NATS, inject the connector/client factory; the control system declares
`nats-py` and supplies the adapter. Share connection policy rather than
repeating it for every Device. No mandatory framework dependency or
packaging/installer change is needed.

This preserves the ordinary framework-only installation and Dummy's existing
dependency declarations (`fastapi`, `pydantic`, `uvicorn`, `nats-py`).
The baseline installer recognises an explicitly version-constrained Synqaro
dependency without extras and its development dependency resolver excludes
Synqaro itself. Retaining the current Dummy declarations avoids modifying
those rules merely to extract reusable infrastructure.

## 2. Structured logging (first increment)

Use standard Python logging, keeping the previously agreed structured JSON
record shape and foreground stdout output. A common formatter receives the
Device name and session ID explicitly, not a Device object.

- `DeviceJsonFormatter(device_name, session_id)` preserves the UTC
  microsecond timestamp, level, Device/session identity, logger name,
  message formatting, and existing `device_fields` merge and ASCII JSON
  encoding. Diagnostic fields such as operation/correlation IDs are supplied
  by callers; absent fields are not fabricated.
- `device_logging(device_name, session_id, *, level, stream)` is a context
  manager for the Device's foreground process. It installs the owned JSON
  stream handler and requested root log level; it restores previous handlers
  and level on normal exit or exception. It closes only its own handler,
  not the stream or previous handlers. A control system calls it explicitly
  while running its Device. Importing the library does not configure logging.
- Keep event meaning, selection, diagnostic fields, model-specific log-level
  policy and actual server invocation in the Device. The backend's existing
  hot log-level update remains effective within the scope; the receiver's
  policy is unchanged.

Preserve existing caller-side field selection and sanitisation. Callers must
not supply secrets, private endpoints or untrusted raw evidence to the
formatter, nor override standard fields with conflicting values. The
formatter is not a general-purpose arbitrary-text redaction mechanism.
The scope owns root logging in a single Device process; it is not a
concurrent multi-Device logging runtime.

Both Dummy foreground CLI implementations use this component. No acquisition,
operation, configuration, publication, HTTP schema or deployment policy is
changed by this increment.

### Verification

Framework-only tests exercise actual record formatting, identity, timestamp
precision, optional diagnostic fields, level filtering, hot-level changes,
and restoration of previous handlers and level on success and failure.
Use independently specified expected JSON, not results calculated by another
formatter. The tests use only the standard library and are included in the
existing framework test suite.

Retain the existing model-specific and installed-process tests. In addition
to the component tests, verify that both foreground Devices emit their
existing structured diagnostics (including correlation IDs on a successful
configuration update) while continuing to serve HTTP.

## 3. Configuration persistence (second increment)

Both Devices use `synqaro.device.configuration.ConfigurationStore[T]` for
matching private-file persistence and revision mechanisms. Construct it with a
configuration path, Device name, and explicit model callbacks:
`validate(dict) -> T`, `serialize(T) -> dict` (JSON-compatible effective
settings without the reserved revision/hash metadata), and `name_of(T) -> str`.
Use immutable model-validated settings; callbacks must not mutate active
settings. The component neither imports Pydantic nor knows the model schema.

| Operation | Responsibility |
| --- | --- |
| `locked()` | Acquire and release the exclusive local configuration file lock. Hold it for provisioning or the Device lifetime. |
| `initialize(settings)` | Check the identity of already model-validated settings and exclusively create revision 1. |
| `load(check=None)` | Validate metadata, deserialize and validate the effective settings, check identity and optional caller-provided routing, then reconcile a valid manual edit. Return the effective settings. |
| `update(expected_revision, candidate)` | Check the expected revision, call `candidate(current_settings)` to construct a complete mapping, validate it, and save and activate only an effective change. Raise `RevisionConflict` on a stale revision before constructing the candidate. |

The store exposes the active `settings`, `revision`, `name` and `path`.
Model adapters supply callbacks and retain their existing typed `public()`,
`patch()` and `load(expected_target=...)` interfaces. They specialize the
storage component, not a Device base class. They own inventory selection, typed
settings, defaults, public-field allowlists, hot-edit validation and the
Device's subsequent activation effects and publication decisions.
The caller serializes updates within the Device process; the local lifetime
lock is not a thread lock or distributed lock.

The helper `default_path(name)` retains the naming and XDG convention.
`read_private_configuration(path)` performs the existing private regular-file,
owner and bounded-size checks; `decode_configuration(raw)` rejects duplicate
JSON keys; `configuration_hash(data)` hashes the existing deterministic ASCII
JSON representation. Dummy's inventory-selection CLI uses the read/decode
helpers only for the routing hint. The selected model rechecks the target
under its lifetime lock before any automatic revision write. The CLI's existing
invalid-JSON error handling remains in Dummy.

The on-disk format, permissions, lock lifetime, SHA-256 representation,
revision semantics and atomic creation/replacement are unchanged. No migration,
new dependency, or stronger power-loss durability guarantee is introduced.
The manual-edit check runs after identity/routing validation. Rejected or
no-op updates do not rewrite the file or increment its revision. The store
activates newly saved settings only after the atomic link/replace succeeds;
the Device retains its existing model-specific post-save effects.

### Verification

Framework-only tests exercise exclusive creation and the canonical hash,
permissions and symlink rejection, competing writers, malformed metadata and
bounded/unique-key JSON, valid manual edits, no-op and conflicting revisions,
validation before save, and simulated pre-commit save failure with temporary
file cleanup. A shared model-contract test checks both existing canonical
fingerprints, distinct public fields and nested hot-setting updates, restart,
private-field filtering, stale revisions and target mismatch before a manual
revision update. The existing Device tests retain their assertions; the two
pre-commit failure tests inject the failure at the new shared storage location.
The existing full regression and installed-system checks remain required.

## 4. NATS publication (third increment)

Both Devices use `synqaro.device.publication.DevicePublisher`. This component
has no dependency on Dummy, Pydantic or nats-py. Construct it with the following
explicit inputs; the shared engine never receives a Device object.

| Input | Responsibility |
| --- | --- |
| `device_name`, `category`, `session_id` | Fixed identity for one Device session and its subjects. |
| `utcnow()` | Supply UTC publication time; scheduling uses the event loop's monotonic clock. |
| `broker_url()` | Supply the private URL for each connection attempt. |
| `state_groups` | Declare the model's periodic state subject suffixes. |
| `periods()` | Return current positive periods in seconds, for those groups and health. |
| `snapshot(kind)` | Return a dictionary with exactly `data` (the JSON representation of the selected group) and `configuration_revision` (a positive integer) from one passive snapshot. Never acquire hardware. |
| `health()`, `serialize(model)` | Supply the comparable current health object and serialize typed health/notification payloads into public JSON-compatible mappings. |
| `log(level, event)` | Report safe structured diagnostic events, without raw library exceptions or private endpoints. |
| `connector(url, disconnected)` | Asynchronously provide a fresh compatible connected client; the callback reports connection loss or asynchronous library errors. |

Use `start()` for the Device lifetime, `connected` for broker health,
`offer(kind, model, **context)` for nonblocking connected-only notifications,
`health_changed()` for transitions and `configuration_changed(model)` after
effective updates (also wakes the task to re-evaluate periods). Use
`await close()` to cancel the I/O task, discard pending notifications and close
the client; a closed publisher is not reusable for a new Device session.
Call these methods on the owning Device event loop. Synchronous callbacks
must provide passive state and must not perform broker or hardware I/O.
Callers are responsible for public-field filtering and safe diagnostic
context. This is not a general-purpose arbitrary-payload redactor.

The separate `connect_nats(url, disconnected, *, client_factory)` function
implements the established bounded connection policy using a factory supplied
by the control system. It disables automatic library reconnect and pending
buffering, routes asynchronous errors to the loss callback, closes failed
attempts, and does not log private exception details. Each client implements
`is_connected`, asynchronous `publish`, `flush` and `close`. The fresh-client
adapter in Dummy imports nats-py only when connecting; no new dependency or
installation change is required.

**Current publisher contract (#72).** The framework adds the six common
metadata fields to the two callback fields for [schema 2 state messages](device_public_interface.md#5-core-nats-publication).
Malformed callback dictionaries and unserializable state samples are skipped.
The publisher logs `invalid_state_sample` once per affected group until
a valid sample resumes. Update adapters and readers together. Subjects stay
unchanged and each state publication has a single representation.

Dummy's `devices/publication.py` adapts its typed state/health/configuration
models, settings and logger to these callbacks. The receiver and backend
publication modules retain their existing constructors, group definitions and
lifecycle conventions (including the backend's explicit rejection of a start
after close). The receiver's groups remain frequency and status; the backend's
groups remain settings, status and diagnostics. No model-specific payload
schema, subject, observation timestamp or correlation context is changed.

One bounded connected-only notification queue (256 by default) and independent
I/O task serve each Device. Periodic observations are produced when due, not
buffered; missed periodic instants are skipped. A send has a bounded publish
and transport flush timeout, not a subscriber acknowledgment or durability
guarantee. Notifications accepted before a connection loss are not replayed
and counters survive a broker reconnect only within the original session.
There are no commands, implicit hardware reads, persistent queues or shared
Device runtime in this component.

### Approved receiver behavior alignments

- Reserve event sequences in enqueue order for the same subject and session.
  When a full queue drops event 3, accepted events 1, 2 and 4 retain sequences
  1, 2 and 4, rather than the former receiver behavior of 2, 3 and 4.
  Periodic health snapshots do not overtake earlier queued health transitions.
- Reject a connection lost during its establishment even when the returned
  client temporarily reports itself connected. Asynchronous NATS error
  callbacks now report loss unconditionally, as in the backend, and retired
  connection callbacks cannot disconnect the active client.

### Verification

Framework-only tests run with a controlled asynchronous client and no model,
broker dependency or hardware. They cover connection options and failed
connect cleanup, publication metadata and hot policy, offline and pending
notification loss, sequence continuity across reconnect, retired callbacks,
overflow, periodic health ordering, and bounded transmission time. A reusable
adapter test exercises both models for the two approved behavior alignments,
including their distinct subjects and optional operation correlation context.
Before extraction these two tests fail for the receiver and pass for the
backend. Retain the existing Device-level and real-broker regression tests.
A real broker test remains necessary to verify transport integration; a
controlled client is not evidence of actual NATS delivery.

## 5. Reusable public-interface conformance

The framework-only component tests remain independent of Dummy. In addition,
`systems/dummy/tests/dummy_tests/devices/test_device_interface_conformance.py`
runs one common contract against each concrete Device. The test-only
`DeviceCase` table supplies the simulator fixture, typed configuration, Device
construction, passive groups, a representative observation and hardware
operation, expected public fields and model-specific operation context. To
cover another Dummy Device, supply its case and valid operation values from
its approved model contract. Do not copy the common assertions or add a
production abstraction just for the tests.

The four shared scenarios cover:

- atomic configuration validation, stale/no-op/failed changes, file and HTTP
  consistency, public configuration and OpenAPI privacy, a single effective
  configuration notification, state revision and correlated structured log;
- competing HTTP edits with the same revision: only the winning request is
  saved, acknowledged, notified and logged;
- passive HTTP reads and periodic state publication against real simulator
  observations, without additional hardware requests or refreshed timestamps;
- hardware commands during broker outage, no replay across reconnect, session
  and sequence continuity on broker reconnect, and preserved configuration
  but a new session and fresh sequences after restarting the Device.

The support module `publication_test_support.py` supplies only the controlled
broker transport and bounded asynchronous wait. Reuse it in adapter-level
tests; keep test support out of the installed framework. The actual Device
HTTP apps, storage, logging, publication tasks, simulator control connections
and commands are exercised. The transport is a test double, not a real NATS
server. Logging is scoped to one Device at a time as in foreground execution;
this suite is not proof of simultaneous multi-process isolation.

Run from the repository root after development installation:

```bash
.venv/bin/pytest -ra tests/synqaro/test_device_*.py \
  systems/dummy/tests/dummy_tests/devices/test_configuration_storage.py \
  systems/dummy/tests/dummy_tests/devices/test_publication_contract.py \
  systems/dummy/tests/dummy_tests/devices/test_device_interface_conformance.py
```

This focused command does not replace full regression, installed-process and
real-broker tests; retain those as independent acceptance evidence.

## 6. Developing another Device

Use this library as a toolbox, not as a mandatory runtime or Device class.
The concrete integrations in
`systems/dummy/src/synqaro_dummy/devices/{receiver,backend}/` are working examples,
not templates for hardware capabilities or system-wide defaults.

1. Read the applicable approved Device, system and hardware contracts following
   [AGENTS.md](../AGENTS.md). Establish the model's identity, unique Device name,
   category, state groups, typed settings, public fields and hardware operations.
   Do not infer hardware capabilities from existing Device code.
2. Keep the Device construction, hardware client, acquisition and operation
   execution local to the concrete model. Hold its private configuration lock
   for its lifetime, supplying model validation and JSON serialization to
   `ConfigurationStore`. Return only explicitly approved public fields.
3. Use `device_logging` within its foreground process, passing the instance name,
   new session identifier and output stream. Never configure root logging on
   import; never use this process-wide scope concurrently for several Devices.
4. Instantiate a fresh `DevicePublisher` with that same identity and explicit
   callbacks for passive observations and policy. Use the control system's
   client factory and declare the client dependency in that system. Send
   notifications only after actual state/configuration/operation transitions.
   Do not put hardware reads or command execution inside publication callbacks.
5. Verify the independent components, supply a new model case to the
   public-interface conformance scenarios where applicable, and add independent
   tests for the new hardware-specific behavior. Use the existing real-broker
   and foreground-process checks as references, not as substitutes for
   verification of the new model.
6. Keep the model independently provisionable, runnable, stoppable and
   restartable. Each instance has its own configuration file, lock, process
   scope, session, publisher and subject sequences. Verify that a peer's
   process crash or hardware outage does not prevent its commands.

Logical categories already permit passive monitoring by category, for example
`health.backend.*` or `state.receiver.*.*`. The final segment of a state subject
is a model-defined observation group, not a new cross-Device group. Arbitrary
Device collections, group command execution, a registry, discovery, supervision,
orchestrators and GUI changes have not been introduced by this issue.

Preserve the explicit model API and update component tests before changing a
shared mechanism. Review behavior or dependency changes with the maintainer;
do not silently align models, generalize the approved protocol or add a
dependency on a control system. Record evidence, unrun tests and assumptions
in the repository rather than relying on agent conversation history.

## 7. Implementation and acceptance sequence

1. Extract structured logging; migrate both foreground CLIs and test.
2. Extract configuration storage; migrate and verify both Devices.
3. Extract NATS publication with the approved behavior alignments; migrate and verify.
4. Run full regression, including targeted real-broker/installed-system
   tests and framework-only installation/import verification. Record failures,
   skips and missing prerequisites accurately.
5. Document the implemented interfaces, test evidence and limitations for
   future Device development agents.

This design is based on the receiver and backend sources and decisions at
the recorded baseline, not hypothetical requirements of later hardware.
Model-specific operation/observation/HTTP abstractions, registry, grouping,
orchestration, supervisor, durable history, and GUI redesign remain outside
#58. No physical-hardware conformance or production security claim follows
from these checks.
