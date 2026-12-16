# Device reuse evaluation and architectural decision

- **Issue:** [#50](https://github.com/marco-buttu/synqaro/issues/50)
- **Decision date:** 2026-12-16
- **Status:** Approved by the maintainer in the design discussion; implementation deferred.
- **Evaluated baseline:** [`2ad04e25004aeffe3f8d6736d241e9d1c1c271a3`](https://github.com/marco-buttu/synqaro/commit/2ad04e25004aeffe3f8d6736d241e9d1c1c271a3) (main, merge of #56).

## 1. Decision

Synqaro will favor a small, compositional library of reusable Device
mechanisms over either systematic duplication or a common Device runtime.
Each Device remains an independent, understandable, restartable and testable
process. The library must not require a common base class, a hosting container,
a generic command dispatcher, a common hardware state machine or a prescribed
execution model beyond the already agreed public contracts.

Complement reuse with recognizable development conventions and reusable tests
of common public-interface behavior. The aim is to help humans and development
agents understand, implement, test and maintain Devices without recreating
infrastructure for every hardware model. Operational agents use the existing
discoverable and typed public interfaces, not the Device's internal Python
objects or source layout.

This is an architectural decision, not approval of a particular package name,
library API, dependency change, public schema change, refactoring patch, or
implementation schedule. No production code, hardware contract, protocol,
configuration format or public interface is changed by #50.

## 2. Evidence and comparison of implemented Devices

The first two implementations are the fictitious receiver (#47) and backend
(#49), both in the Dummy control system. Their source is in
[`systems/dummy/src/synqaro_dummy/devices/`](../systems/dummy/src/synqaro_dummy/devices/),
with corresponding `api.py`, `config.py`, `state.py`, `operations.py`,
`publication.py` and `cli.py` modules. The structure is recognizable already;
it is not a mandated inheritance hierarchy or a universal directory template.

The [receiver implementation and verification record](../systems/dummy/docs/receiver_device_implementation.md)
and [backend verification and comparison](../systems/dummy/docs/fictitious_backend_device_verification.md)
provide independent behavioral and integration evidence. Both use the existing
managed hardware-protocol infrastructure. Each implements the common HTTP
endpoints, typed model-specific operations, passive in-memory state, private
persistent configuration, structured diagnostics and best-effort NATS
publication. The hardware behaviors, state transitions and operating policies
are materially different.

| Responsibility | Observed commonality | Important differences |
| --- | --- | --- |
| Publication | Both `publication.py` modules implement a dedicated asynchronous broker task, a bounded connected-only queue, per-subject/session sequences, periodic passive snapshots, reconnect with a fresh client, and no offline replay. | Receiver publishes frequency/status; backend settings/status/diagnostics and acquisition progress. Backend reserves the sequence in enqueue order, whereas receiver increments it on send or overflow. Backend also records loss during connection establishment. These are concrete implementation divergences, not a proven receiver defect. |
| Configuration | Both `ConfigurationStore` implementations repeat name/path checks, private-file validation, lifetime locking, unique JSON key parsing, deterministic hashing, atomic creation/replacement, revision checks and manual-edit detection. | Model-specific schemas and public-field allowlists differ. Backend's hardware-model discriminator, timing groups and hot settings are not receiver defaults. |
| Logging and startup | The two `JsonFormatter` implementations and foreground Uvicorn startup routines have nearly identical infrastructure. | Hardware-specific context and shutdown sequencing differ. Dummy's CLI target selection is already shared within Dummy and relies on its inventory. |
| HTTP boundary | Both APIs implement correlation-ID middleware, structured error responses and validation/rejection handlers, with the same common route meanings. | Explicit typed endpoints and model-specific validation, status mappings, result types and error catalogs differ. Backend also exposes its validated scientific data endpoint. |
| Observation and quality | Both `Sample.current` and `Sample.reusable` use monotonic age, a stale threshold and a separate cache TTL. Public observations use the agreed quality vocabulary. | Receiver preserves hardware acquisition time where trustworthy and invalidates frequency during certain hardware actions. Backend samples have independent receipt evidence, additional diagnostic code information and different invalidation semantics. |
| Operation register | Both operation implementations use client UUIDs, bounded retention, cancellation, exclusive admission and no automatic command replay. Their retention pruning is nearly identical. | Receiver has tuning, calibration and scan; backend has continuous and single acquisition, separate hardware acquisition identity, untracked-stop maintenance and unresolved STOP_TIMEOUT recovery. Their result, attribution, progress and cessation rules cannot be substituted. |
| Hardware | Both already reuse `synqaro_protocol` mechanisms, while using model-specific adapters. | Wire mappings, numeric validation, recovery and approved hardware behavior differ. Backend additionally has a separate SQDP scientific data plane; the Device must not proxy scientific data. |
| Tests | Both exercise explicit public contracts, simulator connections, faults, broker outages and operation recovery. | Independent hardware behavior oracles differ. Common test helpers must not replace independent model-specific assertions. |

A third or later Device may reveal new common mechanisms or expose a proposed
abstraction as too narrow. The decision is not based on an assumption that all
future hardware models behave like the two examples.

The documented final #49 regression reported 800 collected, 798 passed,
2 skipped and one warning, with browser and real-broker tests included. The
two broker tests are not additional to those counts. The two skips were
opt-in installation tests; the maintainer subsequently reported the corrected
extended installed-system backend test passed, without supplying its exact
rerun output. The regression predates that test-only correction. The receiver
record also distinguishes its initial test-isolation failures from the
maintainer's later successful rerun. #50 reviewed these records and source;
it did not execute a new regression. This is simulator-based implementation
and verification evidence, not physical conformance, throughput,
synchronization or production-security evidence.

## 3. Alternatives and trade-offs

| Criterion | A. Independent implementations with no additional reuse | B. Small compositional library (selected) | C. Lightweight common runtime/framework |
| --- | --- | --- | --- |
| Maintainability | Simple locally; repeated infrastructure changes, fixes and possible drift across distinct models. | One implementation of proven mechanisms; migration and version compatibility must be managed. | Less repeated setup, but lifecycle hooks and generic abstractions can obscure where behavior is implemented. |
| Testability | Direct model tests; common invariants need repeated coverage. | Independent component tests plus black-box common conformance and retained model tests. | Central runtime can be tested once, but runtime integration and model adaptations add coupled behavior. |
| Dependencies | No new Device-to-Device coupling; duplicated third-party integration. | Explicit dependencies on small reusable components; shared defects and incompatible changes have cross-model impact. | Devices become coupled to framework policies, lifecycle and extension API. |
| Failure isolation | Independent OS processes. | Same process boundary; no shared executing library service. A common defect can still affect multiple deployments. | Separate OS processes could retain isolation, but mandatory common runtime increases correlated failure exposure. |
| Agent development | Agents can read each model directly; repeated new implementations invite inconsistency and require repeated review. | Familiar code and independently verified common behavior reduce avoidable reinvention; explicit model logic remains inspectable. | Uniform entry points may help, but indirect calls, hooks and generic state machines increase context needed to reason about an actual hardware effect. |

The expected maintenance benefit of B is particularly relevant to installations
with dozens of Devices and several distinct hardware models. The number of
running instances alone does not establish a need for a runtime: many instances
may already reuse one model implementation. Reuse addresses code duplication
across models; discovery and organization address the number of instances.

The NATS sequencing and reconnect differences are concrete evidence that a
correction or improvement made in a second implementation does not automatically
reach the first. No lifecycle/runtime abstraction has comparable demonstrated
need at present. Prefer B; reconsider specific decisions when new evidence
justifies them. Do not optimize for the amount of code removed.

## 4. Reuse boundaries and candidate priorities

The following defines the approved direction and proposed extraction boundaries.
The exact component interfaces, migration order, dependency declarations and
resolution of behavior differences require review in subsequent implementation
issues. A pure extraction should not silently correct, redefine or expand
existing externally visible behavior.

### Strong extraction candidates

- **NATS publication:** reuse broker connection ownership, isolated task,
  bounded buffering, connected-only delivery, sequence handling, scheduling
  of passive snapshots, and reconnect/cleanup. Pass logical identity, session,
  model-provided publication groups, payload providers and policy explicitly.
  Preserve quality, timestamps, configuration revision, and best-effort
  delivery. Specify sequence behavior on overflow/uncertain send/reconnect
  and reconcile observed variants through separately reviewed tests before
  either implementation changes. No new durable replay, command delivery
  or hardware polling inside the publisher.
- **Configuration persistence:** reuse private-file checks, lock lifetime,
  unique-key parsing, deterministic hashing, revision conflict checks, and
  atomic save primitives. Retain model-owned typed configuration, validation,
  public-field allowlists, policy for hot vs restart-only changes and
  configuration shape. Test competing writers, bad metadata, no-op updates,
  manual edits, failed save and public-data filtering. Preserve existing
  instance files and do not assume stronger power-loss guarantees than verified.
- **Structured logging:** reuse the common timestamp and structured
  Device/session/correlation formatting and safe setup. The Device supplies
  event meaning and evidence; sanitize infrastructure addresses and secrets.
  Test field preservation, consistent formatting, and redaction boundaries.
- **Common public-interface infrastructure:** share only genuinely common
  types, correlation and error-envelope mechanisms, and narrowly scoped
  HTTP validation helpers. The two APIs already have common error and
  health structures. Keep concrete typed routes explicit and discoverable;
  do not replace them with dynamic command dispatch or a universal generated
  application. Preserve existing schemas and error meanings or obtain separate
  approval for any compatibility change.

### Partial reuse, not common Device controllers

- **Observation and time:** reuse pure freshness/cache calculations and, where
  demonstrably compatible, agreed common type fields. Model adapters decide
  what constitutes a verified observation, when it becomes invalid, what
  timestamps and diagnostic evidence are available, and which readings belong
  together. Do not conflate age with invalidation, reception with acquisition,
  or partial status with a coherent hardware snapshot.
- **Operation register:** evaluate narrow identity/retention mechanisms and
  common vocabulary (including UUID uniqueness within retained records).
  Prune only records whose retention is eligible; never treat unresolved
  hardware activity as terminated. The Device decides admission, whether
  execution occurred, progress, safe cessation, recovery, and cancellation.
  No general execution state machine, automatic retry, hardware command queue,
  or generic permission/safety bypass. Defer extraction of more complex
  lifecycle machinery until another concrete case demonstrates its benefit.

### Remain independent

Model-specific hardware communication, wire-value mapping, operating limits,
operations, admission/preconditions, failure attribution, model state and
configuration rules, and the backend scientific data plane. Keep the existing
shared managed protocol machinery, rather than duplicating or broadening it.
Keep system-specific categories, unit conventions, inventory and CLI dispatch
in the control system. Do not move Dummy policy into the framework.

## 5. Dependencies and package ownership

Preserve [#51's approved separation](control_system_separation.md):
Dummy depends on Synqaro, not the reverse. Domain-neutral, demonstrably reusable
mechanisms are candidates for the Synqaro distribution; helpers that rely on
Dummy inventory, radio-astronomy policy, model catalogs or system defaults
belong to Dummy. A separate Python distribution is not implied.

The evaluated framework `pyproject.toml` has no unconditional runtime
dependencies; FastAPI and Uvicorn are in its web extra. Dummy declares
FastAPI, Pydantic, Uvicorn and `nats-py`. Extracting Device-specific utilities
must not silently turn these into mandatory dependencies for framework-only
installation or import unrelated modules. A later extraction proposal must
specify its dependency strategy (for example, narrowly scoped optional
Device/NATS dependencies or an explicitly supplied transport), verify the
framework-only install/import path, and preserve installed Dummy behavior.
No new dependency is approved here.

Components run within each Device process, with explicit ownership of tasks,
connections and local resources. There is no new common service or shared
process. A broker outage must not block the control path under the existing
best-effort publication design. Independent process isolation does not
eliminate the possibility of common software defects across Devices.

## 6. Agent-oriented development and operation

### Development and maintenance

- Keep common responsibilities and names recognizable across model implementations
  where this improves understanding. A model can use a different internal
  layout when justified; public-interface conformance, not layout uniformity,
  is the invariant. Reuse proven mechanisms rather than generating new copies.
- Prefer small interfaces and explicit composition so an agent can trace the
  actual code path, hardware effects, diagnostics and tests.
- Continue contract-first development; the approved hardware contract,
  versioned architecture, source and independent tests remain authoritative.
  Unavailable or conflicting required context blocks affected work. The
  approval and enforcement boundaries of the hardware integration workflow
  and #43 remain unchanged.

### Operation and discovery at fleet scale

A Device must be usable without reading its source code for routine operation.
The already agreed public interface provides logical identity, category,
model/session information, discoverable typed commands and state via OpenAPI,
health, operation outcomes and configuration. State, errors, units, quality
and timing remain explicit and machine-readable. Preserve direct calls and
per-Device validation; do not assume that schema discovery by itself provides
authorization, production readiness or safety enforcement.

The future registry is a directory of logical Device identities and endpoints,
not a command proxy. Category-based organization is already supported by the
naming and NATS subject conventions.

For a system with receivers, backends, minor servos and other hardware,
distinguish the logical instance identity, hardware model, category and
operational grouping. A potentially useful future grouping capability is
membership of one Device in multiple logical groups (for example, a receiver
category and a maintenance group). Grouping should be system/registry metadata,
not Python class inheritance. This is a design direction for the future
registry/system layer, not a new approved schema, hierarchy or registration
mechanism introduced in #50. No group names, permissions or group operations
are required now.

A future agent should be able to discover a category/group, inspect member
health and configurations, and invoke permitted member capabilities through
their public interfaces. A group operation is not a broadcast that bypasses
Device-specific admission. Where coordinated action is required, its
ordering, constraints and partial failures belong to a future deterministic
orchestration layer, with explicit authorization and verification. Hardware
protection, control and safe operation remain independent of Smith and of
the availability or correctness of an AI model.

## 7. Reusable conformance tests and future extraction gates

Add reusable test cases or fixture helpers for common public-interface
invariants using independently specified expectations, not results calculated
by the implementation under test. Candidate checks include:

- Identity/session, generated OpenAPI, explicit model-specific route
  discovery, common endpoint meanings and passive state/health reads.
- Quality, timestamp preservation, TTL vs stale boundaries and immediate
  known invalidation; use controlled clocks where applicable.
- Correlation identifiers, structured errors and configuration privacy;
  configuration revision conflicts, valid/no-op changes and failed save.
- Retained UUID behavior and operation queries, cancellation where supported,
  unknown outcomes, and no automatic replay. Model-specific expectations
  determine actual preconditions, effects and safe cessation.
- Publication subject/envelope conventions, sequence/session transitions,
  bounded queues, broker disconnect/reconnect without replay, and hardware
  operation unaffected by broker loss.
- Independent failure/restart of one Device while another continues operating,
  and independent installation/import of the framework without Dummy.

These tests are a proposed reusable conformance suite, not an existing
certification mechanism or an exhaustive specification. Run the existing
independent model-level tests (including receiver calibration/scan and backend
acquisition/STOP_TIMEOUT/SQDP tests) alongside common checks. Real-simulator
and applicable real-broker/integration tests remain necessary. Do not merge
model-specific test oracles into generic library code. The test suite must
not grant new operations or impose undisclosed schema requirements.

Future implementation work must be separately scoped and approved. Begin
with low-risk, evidence-backed mechanisms (logging, private configuration
storage, and publication are strong candidates), migrate in reviewable
increments, preserve behavior except for independently approved corrections,
and verify both Device implementations plus framework-only installation.
Keep operation and model behavior explicit. The decision does not fix the
order, package API or tracking issue number for that work.

## 8. Deferred and unchanged scope

No registry implementation, group-membership API, process supervisor,
deployment/runtime container, state service, durable event/operation history,
JetStream/PostgreSQL path, orchestration, production authentication/TLS,
permissions enforcement, Smith runtime or GUI redesign is introduced by this
decision. #54 (GUI evaluation), #31, #22 and #43 retain their own scopes.
Do not treat this issue as a prerequisite ordering decision for those issues.

## 9. Source and acceptance record

The comparison was made against the evaluated baseline in section 1, checked
against GitHub on 2026-12-16; the earlier implementation and acceptance
records remain unmodified. Relevant source paths at that revision include:

- [Repository instructions](../AGENTS.md), [Device architecture](device.md),
  [public interface](device_public_interface.md), [AI project context](ai_project_context.md),
  [vision](project_vision.md), [separation](control_system_separation.md)
  and [installation](control_system_installation.md).
- [Receiver decisions](../systems/dummy/docs/receiver_device_design.md) and
  [implementation record](../systems/dummy/docs/receiver_device_implementation.md).
- [Backend decisions](../systems/dummy/docs/fictitious_backend_device_design.md),
  [implementation record](../systems/dummy/docs/fictitious_backend_device_implementation.md),
  [verification and concrete comparison](../systems/dummy/docs/fictitious_backend_device_verification.md),
  and [operating reference](../systems/dummy/docs/fictitious_backend_device_reference.md).
- Both model Device source directories, Dummy's common Device CLI/registration,
  framework and Dummy `pyproject.toml`, and the receiver/backend publication tests
  and backend acceptance tests.

All source paths refer to the same evaluated baseline for evidence, rather
than hypothetical model implementations. The maintainer approved proceeding
with alternative B, recognizable conventions and reusable conformance testing
in the design discussion on 2026-12-16, following the explicit comparison and
recommendation. Exact implementation details remain subject to separate
approval. This record resolves the architectural evaluation once reviewed and
integrated; no production implementation or new test execution is claimed.
