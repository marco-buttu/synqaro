# Reusable Device infrastructure

- **Issue:** [#58 — Implement and verify reusable Device infrastructure](https://github.com/marco-buttu/synqaro/issues/58)
- **Status:** Design approved by the maintainer on 2026-12-16; implemented incrementally.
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

## 3. Configuration persistence (next increment)

Extract the matching private-file persistence and revision mechanisms. The
shared store will be parametrised by a model's validated configuration type,
with explicit validation/deserialization and serialization functions supplied
by the model. Its interface responsibilities are:

| Operation | Responsibility |
| --- | --- |
| `locked()` | Acquire and release the exclusive configuration file lock. |
| `initialize()` | Validate and exclusively create a new configuration at revision 1. |
| `load()` | Validate existing metadata and effective configuration, then detect valid manual changes. |
| `update()` | Check expected revision, validate the complete candidate, persist atomically and activate only after save. |

Keep the existing naming and XDG path convention, permissions, lock lifetime,
bounded/unique-key JSON parsing, deterministic SHA-256 representation,
revision semantics and atomic creation/replacement. Do not migrate existing
files or promise stronger power-loss durability. Validate the selected
identity and any system-provided routing check before an automatic revision
update during load. The model owns inventory selection, typed settings,
defaults, public-field policy, hot-edit validation and activation/publication
decisions. Preserve a no-op or rejected update without rewriting or bumping
revision. The exact APIs will be exercised against both concrete models
before integration.

Test file ownership/permissions, malformed metadata and JSON, conflicting
writers and revisions, valid manual edits, no-op updates, failed save,
all-or-nothing validation, and private/public data separation. Retain
model-specific configuration tests and verify real existing instance files
without migration.

## 4. NATS publication (subsequent increment)

Extract the shared best-effort publisher and connection policy without
introducing command processing or hardware acquisition into the publisher.
Supply identity, category, session, clock, state group definitions/periods,
passive snapshot providers, health, notification payloads, diagnostic logging
and the connector explicitly; the Device does not expose its internal
object to the shared engine.

Keep one bounded connected-only notification queue and independent broker I/O
task. Periodic state/health snapshots are generated only when due, with the
existing snapshot/revision/quality/timestamp semantics. No accumulated
offline traffic, implicit hardware reads, durable queue, acknowledgment or
replayed operations. Preserve model-specific subjects, groups, payload
schemas and optional context; for example, preserve backend operation
correlation IDs without imposing additional fields on receiver events.

The maintainer explicitly approved aligning the receiver with the backend's
existing sequence and reconnect mechanisms in this increment:

- Reserve event sequences in enqueue order for the same subject and session.
  Dropped events consume their own numbers, so receivers observe a gap in
  the appropriate position (for example, 1, 2, 4 when 3 was lost). Preserve
  sequence numbers across a broker reconnect, but not a new Device session.
  Periodic publications reserve new numbers and must not overtake an earlier
  queued health transition on the same subject.
- Handle a disconnect reported during connection establishment as a failed
  connection attempt, as the backend already does, and ignore callbacks
  from retired connections.

These are approved behavior alignments, not merely a mechanical extraction.
Add explicit tests for the overflow/gap and loss-during-connect cases, verify
the receiver and backend independently, and document the actual change.
Keep the existing nonblocking producer path and broker-outage independence;
no change to the public interface specification is authorised.

## 5. Implementation and acceptance sequence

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
