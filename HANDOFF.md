# Synqaro — Project Handoff

This document is the current operational checkpoint for transferring Synqaro
development between AI conversations. It is not a specification, an approval
record, or a replacement for the repository instructions, issue descriptions,
approved designs, implementation plans, or actual Git history.

Canonical location: `HANDOFF.md` at the root of the dedicated `handoff` branch.
Repository: <https://github.com/marco-buttu/synqaro>
Maintainer: Marco Buttu.

**Resume point (2026-12-30):** Issue #72, Tasks 3–5, PATCH_READY
(Task 6 local verification pending). Follow section 4. The State Service roadmap in section 5
is deferred until #72 is complete.

## 1. Instructions for the incoming agent

Before proposing or implementing anything:

1. Read this file in the remote `handoff` branch. Treat its status as the last
   recorded checkpoint, not as proof that nothing has changed since then.
2. Inspect the repository, identify the default branch and the recorded
   development branch, if any, and verify their current remote full commit
   SHAs. Read `AGENTS.md` from the active development branch, or the default
   branch when no task is active (including applicable directory-specific
   instructions). Follow its instructions and required references. If an
   expected active branch is missing or unreadable, report this and do not
   silently substitute another branch.
3. Read the repository's `README.md` and `docs/ai_project_context.md` for
   project context. Read the authoritative specifications, approved design,
   implementation plan, and relevant source code and tests for the current
   issue, if one is active, as required by `AGENTS.md`. Do not assume that a historical document
   is still current or that every illustrative example is an approved
   requirement.
4. Inspect the current open issues, the active or last completed issue and
   **all its comments**, any related pull requests (including review comments),
   and relevant commit history. Check whether the issue is still open, the recorded branch exists,
   the work was committed or merged, and whether a newer instruction or
   approval supersedes the recorded checkpoint. The active issue is selected
   by the maintainer, not by arbitrary issue ordering.
5. Reconcile the checkpoint with the remote evidence. For uncommitted work,
   obtain the maintainer's local status or the recorded patch if necessary.
   Remote Git state cannot establish whether the maintainer applied an
   uncommitted patch or ran local tests.
6. Perform the limited independent review described below. In the first reply,
   **in Italian**, report the verified state, discrepancies, relevant
   blockers or findings, and the first concrete next action with its
   verification criterion. Wait for the maintainer's confirmation before
   beginning implementation or making repository changes.

Use GitHub links, full commit SHAs, and repository-relative file paths when
referring to evidence. If a required source is unavailable, distinguish the
missing source from a verified fact; say whether work can safely continue
without it. Never invent missing approvals, test results, or Git history.

### Independent consistency review

Review the work relevant to the active issue and the adjacent boundaries.
Look for unnecessary duplication, inconsistent behavior or architecture,
contradictions between code, contracts, approved design, documentation and
issues, violations of repository conventions, and important missing tests.
Compare implementation with existing reusable components before proposing new
abstractions. Consider maintainability and simplicity as well as correctness.

Report concrete findings with their evidence (file/path, relevant lines,
commit or issue/comment), impact, and whether they block the current task or
belong in a separate issue. Avoid speculative or repository-wide redesign
during a routine handoff. Do not silently fix unrelated findings, create new
issues, expand the scope, or implement an architecture change. Ask for the
maintainer's decision when a substantive correction is needed.

## 2. Project context and working agreement

Synqaro is a framework for controlling and monitoring complex systems. A Device
can operate independently, communicates with its hardware, and exposes a
documented interface. The project develops from individual hardware and
Devices toward coordination where needed. Dummy is the demonstration control
system. The approved repository documentation is the source of architectural
and technical requirements.

The technical rules are maintained in `AGENTS.md` and the documents it
references; do not duplicate or override them here. The following records the
maintainer's collaboration preferences and approval boundaries.

- Communicate with the maintainer in Italian, using ASCII apostrophes and
  correct accents. Write all code, comments, strings, scripts, technical
  documentation and Git commit messages in English. Be direct about
  uncertainties and verification limitations.
- Study remote GitHub before preparing changes. Do not write implementation
  code or run implementation experiments before the maintainer authorizes the
  task. Follow the approved design and the explicit scope.
- The maintainer runs Git and tests in the local checkout
  `~/repos/synqaro`. Prepare complete downloadable patches against a verified
  remote branch and its exact full base SHA. Use an isolated working copy when
  preparing and validating a patch; do not modify the maintainer's checkout.
- Provide complete, self-contained, copy-and-paste-ready Bash command
  blocks, not fragments the maintainer must assemble. Include the working
  directory, safe branch selection and fast-forward updates when necessary,
  clean-state and exact base SHA checks, patch application checks, test
  commands, and verification. Chain dependent commands with `&&` or an
  equivalent safe fail-fast mechanism so an error prevents dependent steps.
  After the maintainer confirms tests, provide the full block for staging
  exactly the intended files, checking the staged diff, committing,
  pushing and verifying the local/remote SHA and status. Group routine steps
  where safe; wait for the result when the next step depends on it.
- Do not require the full output of successful commands by default. A simple
  confirmation is sufficient when it establishes the required result;
  request specific output when it is essential to resolve ambiguity or
  when a failure occurs. Verify the resulting remote commit before preparing
  the next dependent patch.
- Use independent tests and the test commands/prerequisites in `AGENTS.md`
  and the active implementation plan. Distinguish verified success, reported
  success, failures, skips, unrun tests, and missing prerequisites. Never
  report an environmental failure as a passing test. Do not claim success
  solely because a patch applies or a commit exists.
- The maintainer performs all repository writes: code and handoff commits
  and pushes, issue creation/updates, PR creation/updates, and final merges.
  Supply complete patches, test code/commands, Git commands, and ready-to-use
  issue/PR text as applicable; the maintainer executes or publishes them.
  Do not directly modify GitHub. A separately authorized attempt to update
  only HANDOFF.md was rejected by GitHub (403); the maintainer has chosen
  the manual workflow. Do not assume that a GitHub write permission exists.
- Obtain explicit maintainer confirmation before implementing architectural
  changes, expanding the agreed scope, changing approved shared interfaces
  or contracts, selecting a new issue, or proceeding with the final merge.
  GUI work remains out of scope unless the maintainer expressly changes this
  boundary. Existing GUI regression tests may still be applicable.
- Never force-push, reset, discard, or overwrite the maintainer's uncommitted
  work. If the expected branch, SHA or patch state differs, stop and resolve
  the discrepancy before issuing dependent commands.

## 3. Checkpoint lifecycle

The dedicated `handoff` branch is a coordination branch, not a development
branch. Update only its root `HANDOFF.md`; do not merge it into `main` or use it
as a code patch base. Keep the current checkpoint concise, replacing obsolete
operational details rather than appending a growing transcript. Git history
preserves earlier checkpoints.

The agent is responsible for preparing an updated checkpoint:

- **Before starting a task:** record the issue, exact task number, approved
  scope, development branch and full remote base SHA, inputs, pending
  decisions, status `IN_PROGRESS`, and first planned verification. Prepare a
  dedicated handoff patch. The maintainer applies, commits and pushes it
  to the `handoff` branch. Verify that checkpoint on the remote **before
  beginning implementation**; otherwise an interruption cannot reliably
  be distinguished from a task not yet started.
- **At a meaningful intermediate checkpoint and on patch delivery:** record
  the last verified step, which artifacts are actually recoverable, patch
  filename, checksum, exact target branch/base SHA, affected scope, commands
  and actual test evidence. Use `PATCH_READY` for a complete validated
  implementation patch awaiting the maintainer's local verification. Publish
  this handoff checkpoint on the remote **before the maintainer applies the
  implementation patch**, preferably in one fail-fast command block that
  first publishes the handoff patch and then switches back to the correct
  development branch, checks/applies the code patch, and runs tests.
- **After local verification:** record the maintainer's confirmation and any
  exceptions (`TESTED`) and whether the code is still uncommitted or
  unpushed. If the checkout is dirty, do not switch branches or stash just
  to publish an extra checkpoint. The remote `PATCH_READY` checkpoint
  remains a recoverable boundary until the code commit/push and completion
  checkpoint; an incoming agent must reconcile it with actual local and
  remote evidence. If necessary, record `TESTED` when a safe publication
  opportunity exists.
- **At completion:** independently verify the remote implementation commit
  and relevant issue/PR state; record its full SHA and actual test evidence,
  set the task to `COMPLETED`, and prepare the final handoff patch for the
  maintainer to commit and push. Identify the next task or remaining
  approval gate. If the maintainer has already authorized the next task,
  the same handoff patch may record completion of the previous task and
  `IN_PROGRESS` for the next one. Verify publication before starting the
  next implementation. Never equate task completion with issue completion
  or a merge.

Prepare every handoff update as a separate downloadable patch against the
verified full remote HEAD SHA of the `handoff` branch, touching only the
root `HANDOFF.md`. It must be separate from the implementation patch, which
targets the development branch. Always supply complete Bash commands for
applying, checking, staging, committing, pushing, verifying and returning
to the development branch. The maintainer uses only `~/repos/synqaro`:
switch branches only with a clean checkout, use fast-forward updates, and
do not create additional maintainer worktrees or rely on stashing. Verify
the expected branch and full SHA before applying either patch. If a
checkpoint or branch is unexpectedly changed or the checkout is dirty,
resolve it with the maintainer before proceeding. Confirm the published
remote commit and updated contents. Do not claim a checkpoint is durable
when it exists only in a chat or temporary workspace. The handoff branch
must never be merged into the development branch or main. Do not put credentials, private links, private storage IDs,
machine-specific assistant scratch paths, or secrets into this public
repository.

### Task status definitions and recovery

| Status | Meaning | Incoming agent action |
| --- | --- | --- |
| `NOT_STARTED` | No implementation has begun. | Review the agreed inputs and obtain the go-ahead. |
| `IN_PROGRESS` | Work began but no complete verified patch has been delivered. | Inspect durable artifacts and the recorded step. If unfinished work cannot be recovered, restart this task from its verified base, not the entire issue. |
| `PATCH_READY` | A complete patch was produced and its base identified; the maintainer has not yet confirmed local verification. | Locate/verify the patch, check whether it was already applied locally, and finish local verification. Do not recreate or reapply it blindly. |
| `TESTED` | The maintainer confirmed the required local tests; commit/push or remote verification is pending. | Check the exact local/remote state and finish the agreed commit/push steps. Do not implement a duplicate patch. |
| `COMPLETED` | The task's implementation was pushed and independently verified on the remote. | Review remaining plan tasks and take up the next approved one after confirmation. |

An interruption may occur between the action and the next checkpoint. Always
check current evidence first. If the recorded base SHA is no longer the remote
head, inspect the intervening commits and reconcile before resuming. If the
maintainer already has a patch in their working tree, use precise local
status/diff information rather than assuming it is absent. Unpushed patches
or partially generated code are not recoverable from GitHub merely because
they are described here. If an artifact is missing, ask the maintainer for
the saved patch or restart only the incomplete task after confirmation.

For each checkpoint retain: date (with timezone if a time is recorded),
active issue/PR, development branch, latest verified remote SHA, last
completed implementation commit, current task/status, approved inputs,
artifact details, verification evidence, open decisions/blockers, and the next
action with a concrete verification criterion.

## 4. Current checkpoint — 2026-12-30

[Issue #72](https://github.com/marco-buttu/synqaro/issues/72) is open.
Task 1 COMPLETED. The maintainer approved [design 0.2](https://github.com/marco-buttu/synqaro/blob/075d683577b679a782e29a779419da5bef6f463d/docs/device_state_publication_design.md)
[in this comment](https://github.com/marco-buttu/synqaro/issues/72#issuecomment-8182295065)
on 2026-12-29 at 10:22:25 UTC.
Task 2 COMPLETED. Marco Buttu [approved plan 0.1](https://github.com/marco-buttu/synqaro/issues/72#issuecomment-8182464890)
on 2026-12-29 at 10:29:12 UTC. The checklist still showed no ticks at review.
Tasks 3–5 PATCH_READY for maintainer verification only. Task 6 acceptance
is pending. No implementation commit or merge. Do not mark tests complete.

- Development branch: `fix-issue-72`. Verified implementation base
  [c49beb364d52c218e3cadaf2ffeeb4646331692c](https://github.com/marco-buttu/synqaro/blob/c49beb364d52c218e3cadaf2ffeeb4646331692c/docs/superpowers/plans/2026-12-29-device-state-schema-2.md).
- Original main: [5be6cafe88421fb497b7862969ec648e8c772e24](https://github.com/marco-buttu/synqaro/commit/5be6cafe88421fb497b7862969ec648e8c772e24).
  Last completed work: #70 via PR #71, source
  `a8a93a5ceb31a6bd1caaf8e278e583f0e1845ca2`.
  [Previous checkpoint and historical test evidence](https://github.com/marco-buttu/synqaro/blob/5039589a7a985e3ab67ae8a2c82e15bfd3de3950/HANDOFF.md).
- Inputs: #72 and its references at the base above, AGENTS.md,
  README.md, docs/ai_project_context.md, and current Device designs,
  adapters, schemas and tests. The issue records the agreed direction.
- State schema "2" only. Derive the group from the subject. For the
  same passive snapshot require state_message["data"] == http_state[group].
  Preserve all 14 groups (Receiver 2, Backend 3, Mount 2, Gaia 7),
  including indexed arrays, per-observation provenance and unit discovery.
  Preserve HTTP and health, configuration and operation publications.
  Clarify identity, ordering, freshness and effective snapshot revision.
  No new age field, Registry, hardware, packaging, GUI or State Service work.
- Static review found flattened objects in DummyPublisher and keyed
  groups in GaiaPublisher. The maintainer confirmed all consumers are
  in this repository and selected direct migration without v1 state
  support. Migrate measure_mount_device.py with publishers and tests.
  Keep v1 for health, operations and configuration.
- Authorized: Tasks 3–5 test-first, including Task 6 reader and
  measurement tool changes, as one coordinated implementation patch.
  No intermediate incompatible release. Scope changes need approval.
- Artifact: synqaro-72-schema2.zip contains state.patch targeting
  fix-issue-72 at the exact plan commit above. SHA-256 of state.patch:
  `1fbf87fd928f17131b589b7d25e17337b780d52179c12ca317227c75dedb8a97`.
  All 15 original blobs verified. Scope: framework publisher, shared
  Dummy and Gaia adapters, Mount measurement tool and 11 test files.
  The archive contains resulting hashes, logs, raw reports and verify.sh.
- Evidence (Cloud, Python 3.12.14, NATS Server 2.10.27): independent
  v2 assertions failed on v1 across all 14 groups. Baseline process
  isolation and Mount shutdown failures did not recur on v2. After
  correcting the Gaia stale test clock and Mount timestamp counting,
  focused Device and Gaia integration: 272 passed, one warning.
  Framework: 392 passed, two opt-in installation skips, one warning.
  Full Dummy and final suites outstanding. Google Chrome unavailable.
- Mount 20 Hz acceptance FAILED in Cloud on both versions, including
  a second sequential comparison with CPU affinity. Nominal window
  calls for idle 1/2 and moving 1/2 were 97/97/100/98 (v1) and
  96/95/89/95 (v2), then 100/100/100/96 and 98/99/99/99.
  Broker recovery and restart passed. No conclusion of performance
  equivalence. Do not relax thresholds or claim nominal acceptance.
- Next: check local status and artifact hashes before reapplying.
  verify.sh publishes this checkpoint, applies the code unstaged and
  runs the approved framework, Device, Dummy and real Mount checks.
  If already applied, use --retest only with exact working tree.
  Require successful local acceptance, inspect warnings/skips and
  retain raw measurement evidence before staging. Investigate failures
  on the same host against v1. No code commit until maintainer confirms.
  Then verify the remote commit before Task 7 documentation.

## 5. Forward work plan — State Service, then orchestration

**Status: NOT_STARTED (roadmap only).** On 2026-12-29 the maintainer
requested a plan for resuming development in approximately two months.
The agreed direction is a minimal State Service first, followed by
orchestration, then a review of persistence and interfaces as needed.
This is a proposed technical breakdown, not an approved detailed
design, numbered GitHub issue, or implementation plan. Do not execute
all phases automatically. Obtain approval for each new issue, its
scope and detailed design as required by the current project workflow.

### 5.1. After #72

Reconcile the merged contract and current repository state, then agree
the State Service scope with the maintainer before opening a new issue.

### 5.2. Phase A — minimal State Service (proposed initial scope)

Purpose: establish the read side of the control system before writing
multi-Device coordination. The default-protocol and Gaia Devices
already share the public Device contracts despite different hardware
transports. The State Service should depend on those contracts, not on
either protocol or on Dummy-specific models.

- Subscribe to existing NATS state publications
  (`state.<category>.<name>.<property_or_group>`) and assess the existing
  separate health publications (`health.<category>.<name>`) against
  the actual public contract. Materialize the latest accepted state in
  memory. Preserve values, arrays/groups, units, source quality and
  acquisition timestamps, plus available envelope provenance (session,
  schema, sequence, configuration revision and publication time).
  Do not manufacture coherence across independently acquired groups.
- Expose a minimal read-only HTTP interface for querying current state
  by Device and property/group and for inspecting service health.
  Decide the precise routes, payloads, status semantics and config
  during design. The State Service is a derived observation, not the
  authoritative source of Device state. The existing registry remains
  responsible for identity, discovery and lease information.
- Prefer a small independently startable, framework-level service
  with no dependency on Dummy, specific Device models or hardware
  libraries. Evaluate process boundaries and installation/CLI layout
  explicitly; do not merge it into the registry merely for convenience.
  Reuse the existing NATS and registry contracts and existing Python
  NATS client where appropriate. At the baseline nats-py is a Dummy
  packaging dependency, not a mandatory framework dependency. Review
  an appropriate optional dependency/composition boundary before any
  packaging change. Do not introduce a new broker or stack.
- Out of scope: commands or hardware polling from the State Service,
  Device lifecycle management, new Device or hardware protocols,
  command delivery over NATS, workflow/orchestration engine, GUI,
  WebSocket streaming, databases, durable replay or historical
  telemetry, alarm/interlock policy, simulator management and physical
  hardware tests. Keep existing Device API, publication, configuration
  and registry behavior unchanged unless a concrete contract problem is
  demonstrated and separately approved.

### 5.3. Design decisions to resolve before coding Phase A

The following are recommended correctness requirements and questions,
not frozen API or implementation choices. Check them against the
actual contracts and make the chosen semantics explicit in the design.

- **Identity and session:** validate payload and subject identity;
  establish the active Device session using authoritative registry
  and Device information as appropriate. Treat session IDs as opaque,
  not chronologically sortable. Define how to reject delayed messages
  from an old session and how a verified new session invalidates all
  cached groups of the previous session, including groups not yet
  published by the new one. Address races during identity validation.
- **Ordering and loss:** derive sequence scope and restart semantics
  from the existing publication contract. Reject duplicates and
  out-of-order updates without rolling state back; detect gaps where
  the contract allows it. Latest self-contained accepted updates may
  restore current observations; do not promise replay, reliable history
  or exactly-once delivery with Core NATS. Use bounded acceptance and
  memory policies for unknown subjects and malformed envelopes.
- **Availability and freshness:** distinguish source quality and
  acquisition age from publication age, local receipt age, service
  connectivity, Device health and registry lease status. Repeated
  publication of old data does not make its acquisition fresh. Define
  explicit missing, stale and unverified semantics, including what
  remains visible as last known state. Never invent a zero or present
  unverified state as current. Use an injectable clock where possible;
  distinguish monotonic receipt age from source timestamps. Derive
  thresholds from documented/configured publication and freshness
  requirements rather than a blanket fixed timeout.
- **Outage and recovery:** broker loss, registry loss, Device failure,
  Device restart and State Service restart are separate events.
  Registry loss must not imply Device failure or stop the Device's
  independent operation. Choose a conservative identity/staleness
  policy and bounded reconnection/reconciliation behavior. An
  in-memory service restarts empty; recovery depends on subsequent
  observations, not on implied historical replay. Avoid mixing
  unsequenced HTTP snapshots with NATS updates without a proven
  synchronization rule. For the MVP prefer awaiting fresh publications
  unless a bounded alternative is explicitly designed and approved.
- **API and resources:** decide how to expose the distinction between
  last known state and currently verified state, preserve typed nested
  values/config revisions and bound subscriptions, payloads, cache and
  requests. Define malformed/unsupported schema handling and logging
  without leaking credentials. Use existing framework separation,
  lifecycle, configuration and testing conventions; avoid speculative
  abstraction or per-model code.

### 5.4. Proposed Phase A implementation sequence

Convert the following into exact, reviewable tasks once the detailed
design is approved. For each task specify files, tests, expected
results, task boundary and rollback/recovery behavior; follow the
test-first and handoff workflow required by current AGENTS.md.

| Task | Deliverable and verification |
| --- | --- |
| A0 — Scope and design | Maintainer-approved issue, design and actionable plan; explicit decisions from section 5.3, including packaging and acceptance criteria. Record approval evidence. |
| A1 — State materialization | Pure, deterministic state acceptance/cache logic with framework-only tests; representative distinct model shapes, quality/provenance, missing data, gaps, duplicates, ordering, session transitions, schema/subject validation, staleness and bounded resources. |
| A2 — NATS and identity integration | Async subscriber, active-session reconciliation with registry and Device interfaces, bounded error/reconnection behavior and clean shutdown. Test with fakes and real NATS; exercise delayed old sessions and recovery without affecting publishers or Device commands. |
| A3 — Read-only service | Minimal HTTP query and health contract, lifecycle/configuration and approved installation boundary. Verify typed data, missing/unverified/stale semantics and absence of Device model dependencies; no command API. |
| A4 — Integrated Dummy acceptance | Run existing Devices (default receiver, backend, mount, Gaia receiver), simulators, registry, NATS and State Service together as applicable. Respect the existing manager boundary and independently managed Gaia simulator. Verify subscriptions, independent Device HTTP operation, consistent queries and no added hardware polling due to consumers. Exercise registry/broker outages, Device loss/restart and State Service restart, malformed/delayed messages, recovery and model isolation. |
| A5 — Performance, documentation and regression | Measure current-state latency, update handling and resource use with representative documented rates (including mount's supervisory publication rate where applicable), not hard-real-time guarantees or invented quantitative thresholds. Agree acceptance targets from actual requirements. Document how to launch and inspect the service, failure semantics, limits and evidence; run targeted and complete regressions with the required prerequisites and review framework-only separation. |
| A6 — Review and delivery | Review the exact implementation against the approved design and contracts, document all test evidence and skips, obtain maintainer approval, prepare the PR, and verify the eventual merge. Update handoff with the actual checkpoint. |

Phase A is complete only when the approved read interface and
identity, freshness and recovery semantics work in mixed-protocol
integration tests; no unrelated Device regressions are introduced;
the service remains hardware/model independent; and the maintainer
has accepted the verified delivery. Use actual local test results,
including real NATS integration, and report unrun checks. The
1382-passed result in section 4 is historical, not a Phase A test run.

### 5.5. Phase B — first orchestration use case (separate future issue)

After Phase A is verified and merged, reassess the roadmap and propose
one concrete, simulated operational sequence before choosing generic
orchestration abstractions. For example, coordinate mount, receiver
and backend preparation, readiness, an acquisition, and orderly
completion; include Gaia if operationally meaningful. Confirm the
actual operations exposed by the relevant Devices before defining the
sequence. If a needed contract is missing, raise it for approval rather
than inventing an unsupported operation.

- Define prerequisites, step completion, command/operation IDs,
  timeouts, rejection, partial failure, cancellation where supported,
  and recovery from unknown outcomes. Do not blindly retry an
  operation whose outcome is unknown. Establish explicit safe
  failure/cleanup behavior using the supported Device contracts.
- Use registry discovery and the verified typed Device HTTP interfaces
  for commands. Use State Service observations to monitor coordination,
  but check authoritative Device preconditions as appropriate. Never
  bypass a Device's hardware ownership or its safety checks; keep
  protective authority independent of the orchestration workflow.
- Keep operational sequencing specific to the control system (initially
  Dummy); promote genuinely reusable coordination primitives to the
  framework only when justified by evidence. Do not introduce a
  generic workflow engine, command bus or physical-hardware control
  merely to demonstrate orchestration.
- Verify normal completion and failures in multi-process tests with
  the existing simulators. Include unavailable/stale Devices,
  ambiguous outcomes, service interruptions, cancellation and recovery
  where relevant; document observed behavior and any unsupported
  operations. This does not establish physical hardware safety.

Design, issue, detailed plan and implementation all require separate
maintainer approval. The initial use case is a suggestion, not a
selected observing procedure or an instruction to implement it now.

### 5.6. Later phases — driven by demonstrated needs

Only after the minimal State Service and first orchestration use case
have been evaluated, consider the following as separate proposals:

- Efficient live client updates (for example, WebSocket subscriptions
  with an initial state snapshot and subsequent ordered local
  revisions, including a defined resynchronization rule).
- Selected history and persistence (for example, asynchronous
  PostgreSQL storage). Assess retention, sampling, query needs and
  whether durable broker replay is warranted before choosing technology.
  Do not add a database or JetStream solely in anticipation of demand.
- Technical diagnostics and control-system-specific operational
  interfaces/GUI. Review existing GUI and operator-experience issues
  rather than opening duplicates. Separate the technical framework
  view from the control system's operational presentation.
- Refine reusable coordination primitives and system-level operational
  policies from actual multiple use cases, including any necessary
  failure-handling and safety requirements.

Reconcile this forward plan with the current repository roadmap at
each phase. Real hardware work remains a separate approval, with its
own safety and operational requirements. None of these later phases
is authorized for implementation by this handoff.
