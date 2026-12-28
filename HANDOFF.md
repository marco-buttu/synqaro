# Synqaro — Project Handoff

This document is the current operational checkpoint for transferring Synqaro
development between AI conversations. It is not a specification, an approval
record, or a replacement for the repository instructions, issue descriptions,
approved designs, implementation plans, or actual Git history.

Canonical location: `HANDOFF.md` at the root of the dedicated `handoff` branch.
Repository: <https://github.com/marco-buttu/synqaro>
Maintainer: Marco Buttu.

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

## 4. Current checkpoint — 2026-12-28

### Verified remote state

- Most recently completed issue:
  [#70 — Implement the Gaia-inspired receiver Device](https://github.com/marco-buttu/synqaro/issues/70)
  is **closed**, all seven tasks checked; [PR #71](https://github.com/marco-buttu/synqaro/pull/71)
  is merged. No next issue or implementation task has been selected.
- Default branch `main` is at verified merge commit
  [5be6cafe88421fb497b7862969ec648e8c772e24](https://github.com/marco-buttu/synqaro/commit/5be6cafe88421fb497b7862969ec648e8c772e24),
  `Merge pull request #71 from marco-buttu/fix-issue-70`.
  Verified PR source head
  [a8a93a5ceb31a6bd1caaf8e278e583f0e1845ca2](https://github.com/marco-buttu/synqaro/commit/a8a93a5ceb31a6bd1caaf8e278e583f0e1845ca2),
  `Document Gaia receiver Device integration and verification`.
  Comparison of the source head to the merged tree shows zero changed
  paths; comparison with the former main base
  [d0f363a015eb50e2a4af53e4272fe685c67b50fa](https://github.com/marco-buttu/synqaro/commit/d0f363a015eb50e2a4af53e4272fe685c67b50fa)
  shows the eight development commits and one merge commit, exactly
  20 added paths. All 20 merged file blobs independently matched
  the validated implementation, tests and documentation.
  No modified or deleted existing paths, shared framework/protocol,
  default Device, manager, GUI, dependency or packaging changes.
  The plan-ready checkpoint was published at
  [3271c3a17eac8c45c29a3f6b525a282371430d37](https://github.com/marco-buttu/synqaro/blob/3271c3a17eac8c45c29a3f6b525a282371430d37/HANDOFF.md).
  Marco Buttu (marco-buttu) approved exact design revision 0.1 at
  the draft commit on 2026-12-23 06:43:58 UTC,
  [approval comment](https://github.com/marco-buttu/synqaro/issues/70#issuecomment-7982660118).
  Author, commit, revision and scope independently verified; no
  shared-infrastructure or public-interface change authorized.
- Previous issue [#68](https://github.com/marco-buttu/synqaro/issues/68)
  closed; [PR #69](https://github.com/marco-buttu/synqaro/pull/69)
  merged; all fourteen added blobs independently matched the reviewed
  development head. The exact previous closure checkpoint, including
  approval, source/commit and verification history, is
  [542fdc6db43ac6c3386a48b5125f6c4a78eb451c](https://github.com/marco-buttu/synqaro/blob/542fdc6db43ac6c3386a48b5125f6c4a78eb451c/HANDOFF.md).
  Reported full default regression: 1331 passed, three opt-in
  installation tests skipped, one warning, 281.98 s. No physical
  hardware or Device integration verification was claimed for #68.

### Completed scope selected by the maintainer

Integrate the fictitious Gaia-inspired receiver in Dummy with the
existing public Device interface and approved UDP communication client.
Keep model-specific hardware details inside the Device. Keep the
UDP simulator independently managed, and exclude GUI changes.
Any change to shared infrastructure, public interfaces or the approved
hardware contract requires a separately approved proposal. Do not
assume physical Gaia compatibility.

### Authoritative inputs and preliminary fit assessment

All the following references were consulted at the previous exact main
base `d0f363a015eb50e2a4af53e4272fe685c67b50fa` during the initial
read-only assessment. Recheck current sources
and applicable directory-specific instructions before implementation.

- `AGENTS.md`, `README.md`, `docs/ai_project_context.md`,
  `docs/hardware_integration_workflow.md`, `docs/hardware_contract.md`,
  `contracts/README.md`, `contracts/schema-v1.json`.
- `docs/device.md` (blob `f88bcd796fba6da94647e7546bb02c4eaf48e8e7`),
  `docs/device_public_interface.md` (blob
  `9396b62d98af811b77008b70305795796ab3ccd4`),
  `docs/control_system_separation.md`,
  `docs/control_system_installation.md`, `docs/device_registry_design.md`,
  `docs/device_registry.md`, and the applicable Dummy Device
  design/implementation conventions.
- Approved [hardware contract revision 0.1](https://github.com/marco-buttu/synqaro/blob/d0f363a015eb50e2a4af53e4272fe685c67b50fa/systems/dummy/contracts/models/fictitious_gaia_receiver.yaml)
  (blob `f54a98cf296d0f43faf625758939c4058613cf32`),
  [protocol revision 0.1, wire version 1](https://github.com/marco-buttu/synqaro/blob/d0f363a015eb50e2a4af53e4272fe685c67b50fa/systems/dummy/docs/fictitious_gaia_receiver_protocol.md)
  (blob `f4168fe2e40f3148da5cd87adc6fc08491fff423`),
  [operation and verification record](https://github.com/marco-buttu/synqaro/blob/d0f363a015eb50e2a4af53e4272fe685c67b50fa/systems/dummy/docs/fictitious_gaia_receiver_verification.md)
  (blob `4614d259c3db6fc9d963e9355bd0329b009f1f16`).
  Exact approval recorded in
  [issue #68 comment](https://github.com/marco-buttu/synqaro/issues/68#issuecomment-7944014427).
  That approval covered hardware behavior, not the Device design.
- Model-local typed client:
  `systems/dummy/src/synqaro_dummy/hardware/fictitious_gaia_receiver/client.py`
  (blob `47dc043fbad80e992b2e1d7f43f4e678282a3664`).
  One active call per instance, one send attempt, no automatic retry;
  a matching validated ACK confirms execution, a rejected write did
  not change state, and an attempted write lacking terminal evidence
  is unknown. A fresh read cannot attribute execution or exclude a
  subsequently delivered delayed request. No hardware cancellation,
  boot identity, acquisition timestamp, or bulk atomic read exists.
- Existing reusable Device storage, publication, logging and
  registration components are not tied to the hardware wire protocol
  (`src/synqaro/device/`, Dummy `devices/publication.py` and
  `devices/discovery.py`). Existing receiver state and operations
  use default-protocol descriptors, boot IDs, status and evidence;
  do not force those assumptions onto Gaia.
- Concrete operational limitation: Dummy's `devices/cli.py` resolves a
  named registered simulator via `simquaro.configuration.ConfigStore`;
  `src/simquaro/config.py` requires a registered model, and the
  existing `src/simquaro/worker.py` and `server.py` use the default
  protocol's TCP server. Separate Device provisioning/foreground
  launch with an explicit private UDP endpoint is the approved
  approach for #70. It avoids a fake
  TCP bridge and leaves the common simulator manager unchanged.
  The scope does not authorize a simulator-manager redesign.

### Task status

| Issue task | Status |
| --- | --- |
| 1 — Define and approve the Device design | `COMPLETED` (design approval, plan commit, exact blobs and checked issue item verified) |
| 2 — Implement Device configuration and lifecycle | `COMPLETED` (local tests reported successful; commit, exact blobs and checked issue item verified) |
| 3 — Implement typed commands, state and health reporting | `COMPLETED` (local tests reported successful; commit, exact blobs and checked issue item verified) |
| 4 — Handle communication failures and unknown write outcomes | `COMPLETED` (local tests reported successful; commit, exact blob and checked issue item verified) |
| 5 — Integrate NATS publication and Device registry | `COMPLETED` (maintainer reported all planned tests successful, including real NATS; exact commit/blobs and issue item verified) |
| 6 — Verify standalone and multi-Device operation | `COMPLETED` (real NATS, mixed processes, full suite 1382 passed; exact commit/blob and checked issue item verified) |
| 7 — Document the implementation and architectural findings | `COMPLETED` (maintainer confirmed example; exact commit/blob and final checked issue item verified) |

### Task 1 — Completed (approved design and plan)

Design revision 0.1 approved at
`aa4e4b9bb16e90ce6d0266fcde847f31b795cfa9`; approval recorded
in the exact verified subsequent development commit
`5d10854e14ec15d360ffded027fcd23198835a12`.
The maintainer confirmed publication and checked issue task 1.
The previous checkpoint preserves the patch checksum, exact
approval and plan-only changes and review. No runtime code
or behavioral tests changed; no new test run claimed.

- [Approved Device design](https://github.com/marco-buttu/synqaro/blob/5d10854e14ec15d360ffded027fcd23198835a12/systems/dummy/docs/fictitious_gaia_receiver_device_design.md),
  blob `b47a8f2c8bad226ab34069a18209dd77250f9eaa`.
- [Implementation plan](https://github.com/marco-buttu/synqaro/blob/5d10854e14ec15d360ffded027fcd23198835a12/docs/superpowers/plans/2026-12-23-gaia-receiver-device.md),
  blob `4a9d157a580869247ce43db5d93d905d97458292`.

### Task 2 — Configuration and lifecycle (COMPLETED)

- Verified remote implementation commit
  [c5552b16ab9ebca8bc55eee6744c6465d688320b](https://github.com/marco-buttu/synqaro/commit/c5552b16ab9ebca8bc55eee6744c6465d688320b),
  `Add Gaia receiver Device configuration and lifecycle`, exactly ten
  added paths; independently fetched all ten resulting blobs at that
  commit and matched the expected blob hashes. No shared code changed.
- Verified start checkpoint
  [c6728b21bf107ac460ae07057386ae2b56331f1a](https://github.com/marco-buttu/synqaro/blob/c6728b21bf107ac460ae07057386ae2b56331f1a/HANDOFF.md).
  Verified patch-ready checkpoint
  [9844a778024da088a44f30baa019bc4d5d949e27](https://github.com/marco-buttu/synqaro/blob/9844a778024da088a44f30baa019bc4d5d949e27/HANDOFF.md),
  blob `3b209316a96a5af905ef8c1a254dc7e908f0383a`.
  That checkpoint preserves patch checksum, exact expected blobs,
  test-first evidence, independent review and verification limits.
- Assistant verified the final patch in a reconstructed exact-blob
  source environment using Python 3.12.16, unittest, real isolated
  loopback UDP/HTTP, ASGI lifespan and foreground subprocesses:
  54 passed (12 Device tests, 42 existing hardware tests) in
  16.377 s; no failures or ResourceWarning. Independent review
  findings on fatal local client errors and malformed UTF-8 validation
  corrected; no blocking findings. Full checkout, managed pytest,
  real installation and physical hardware were not verified there.
- Maintainer confirmed successful application and execution of both
  planned pytest commands, then explicitly confirmed commit/push and
  checked the second item in issue #70. Local counts and elapsed
  times not separately supplied; distinguish reported local success
  from the assistant's actual 54-test run. No full-repository regression
  claimed for Task 2.
- Implemented strict private settings, shared atomic configuration
  store and lifetime lock, passive typed description/health/state,
  hot timing PATCH, standalone init/run, independent UDP client,
  identity revalidation/recovery and bounded shutdown. This remains
  an intermediate Device interface: no indexed polling, modifying
  operations, NATS publication or registry composition yet.

### Task 3 — Typed commands, observations and operation admission (COMPLETED)

- Verified remote implementation
  [bfa8eac8956c279fa3660f1a50379615e1ae3ef5](https://github.com/marco-buttu/synqaro/commit/bfa8eac8956c279fa3660f1a50379615e1ae3ef5),
  `Implement typed Gaia receiver Device interface`, exactly seven
  expected paths changed; independently fetched the seven resulting
  remote blobs and matched the hashes of the validated patch.
  No shared code, hardware, protocol/client or simulator changes.
- Verified start checkpoint
  [0ce275ace1293535185f4b5c17a89e9f87c4fc84](https://github.com/marco-buttu/synqaro/blob/0ce275ace1293535185f4b5c17a89e9f87c4fc84/HANDOFF.md).
  Verified patch-ready checkpoint
  [5010da81d2a8128bea8d7fc50a19d474b204782a](https://github.com/marco-buttu/synqaro/blob/5010da81d2a8128bea8d7fc50a19d474b204782a/HANDOFF.md),
  blob `0d3ee142d9a207cd227e8b191ba2c71d08cdc591`.
  The latter preserves patch checksum, seven expected hashes,
  red/green evidence, independent review and verification limits.
- Assistant fresh applied-patch verification on exact reconstructed
  source environment: Python 3.12.16, unittest, real isolated
  loopback UDP/HTTP; 71 passed (17 new API/operation tests,
  12 Task-2 Device tests, 42 hardware tests) in 20.274 s, exit 0,
  no ResourceWarning. Independent review and corrected regressions
  covered nonfault write rejections, board-error context, reservation
  priority, state/outcome atomicity and a fresh HTTP opportunity
  between overdue polls. No blocking reviewer finding. Independent
  pre-final run 70 passed in 20.248 s and two live shutdown probes
  passed. Full repository checkout/pytest/real installation and
  physical hardware were not verified in that environment.
- Maintainer acknowledged the patch/test block, then confirmed
  commit/push and checked issue item 3. Local test counts/durations
  were not copied separately; distinguish reported successful
  verification from assistant's actual 71-test run. No full
  repository regression claimed for Task 3.
- Typed indexed API, 44 independent samples plus identity/name,
  periodic scheduler/cache and single arbiter, retained operations,
  fault observation and channel-local unresolved-write inhibition
  implemented. Unknown writes never replay; recheck readiness
  before reserved writes send. Still an intermediate development
  Device: NATS and registry deferred. Preserve diagnostic isolation
  when adding publication callbacks in Task 5.

### Task 4 — Transport failures and unknown write outcomes (COMPLETED)

- Verified remote implementation commit
  [9ed925f19d60c0e2ba6ca7c0536066432cdd85e4](https://github.com/marco-buttu/synqaro/commit/9ed925f19d60c0e2ba6ca7c0536066432cdd85e4),
  `Verify Gaia Device transport failures and uncertain writes`, one
  commit ahead of Task 3; exactly one new file (712 inserted lines),
  `systems/dummy/tests/test_gaia_device_faults.py`, blob
  `cdfcee37bb83f092853a73d8969ba4d8d52a4b84`, independently matched.
  No runtime, shared interface or hardware/protocol/client changes.
- Verified start checkpoint
  [29c8e466252512aa8e7f218f17ec5974341eabbd](https://github.com/marco-buttu/synqaro/blob/29c8e466252512aa8e7f218f17ec5974341eabbd/HANDOFF.md);
  verified patch-ready checkpoint
  [ba3fc54c129a0b21e69e2f8b008c7b7b66a0e4ea](https://github.com/marco-buttu/synqaro/blob/ba3fc54c129a0b21e69e2f8b008c7b7b66a0e4ea/HANDOFF.md),
  blob `8a7488cf0f5e1425bfbf944d7e0bc622b1505db0`. The latter
  preserves patch checksum, exact scope, test-first evidence,
  independent review and verification limits.
- Assistant fresh applied-patch verification on reconstructed exact
  sources: Python 3.12.16, unittest with ResourceWarning promoted
  to errors, real isolated loopback UDP, ASGI HTTP and foreground
  subprocess HTTP. Three separate executions of ten new fault
  tests (15.092 s, 14.915 s, 15.138 s); combined five Device
  modules and three hardware suites: 81 passed (39 Device, 42
  hardware) in 34.313 s. Independent final review: 10 passed in
  14.966 s, no blocking findings. No runtime changes necessary.
  Managed pytest, full checkout, physical hardware, installation,
  NATS and registry integration not verified there.
- The maintainer acknowledged the planned patch/test block, confirmed
  commit/push, and checked item 4. All verified remotely except
  local test results, which were reported successful; no local
  counts/durations separately supplied. No full regression claimed.
- Adversarial real UDP confirms uncertainty when requests or ACKs
  are lost, deferred execution after valid reads, no modifying
  replay, persistent channel-local inhibition, matching invalid ACK,
  socket reopen/backoff and identity/name revalidation, fault
  isolation, reserved no-send evidence and bounded close/cancellation.
  A separately isolated new simulator/session has no old record
  or latch; this is not authorization to restart on an unresolved
  old endpoint. Preserve these guarantees across publication and
  registry failure/recovery in Task 5.

### Task 5 — Core NATS and Device registry (COMPLETED)

- Verified remote implementation
  [a0090a0d8898ba255bdea9b9d69042851363ce33](https://github.com/marco-buttu/synqaro/commit/a0090a0d8898ba255bdea9b9d69042851363ce33),
  `Publish and register the Gaia receiver Device`, exactly one
  commit ahead of Task 4; all ten resulting remote blobs independently
  matched the intended implementation and correction. No shared
  code, hardware/client/manager or default-Device code changes.
- Verified start checkpoint
  [7e9f4c9edbb40c5a114baf25ea490170f31457cd](https://github.com/marco-buttu/synqaro/blob/7e9f4c9edbb40c5a114baf25ea490170f31457cd/HANDOFF.md).
  Verified patch-ready checkpoint
  [7f87be55efeee7745d2c6baf316d839cbdf9093d](https://github.com/marco-buttu/synqaro/blob/7f87be55efeee7745d2c6baf316d839cbdf9093d/HANDOFF.md),
  blob `fcf8698e0ce2d94d505d7534f8e6e67aab70ee4a`: preserves
  original patch checksum, exact scope, intended blobs, initial red/
  green results, independent review and verification limits.
- Shared DevicePublisher with existing Dummy connect_nats; model-local
  passive named HTTP groups and revision envelope, operation/config
  notifications, health and sequence semantics. No replay or hardware
  acquisition for publication. Optional paired registration flags and
  exact local description via the existing registry worker; NATS and
  registry outages independent of hardware readiness and unknown-write
  inhibition. Independent bounded publisher/worker teardown alongside
  local hardware cleanup. Existing foreground tests reserve private
  offline broker endpoints instead of publishing to a user's broker.
- Assistant first final applied-patch verification: 87 passed, one
  explicit real-NATS skip (88 discovered) in 52.835 s, both existing
  publisher-contract tests passed in 0.054 s; independent new module
  6 passed, 1 skipped (16.618 s), then two private endpoint refinements
  2 passed (4.866 s). Python 3.12.16, Linux 6.18.64/glibc 2.41,
  reconstructed subset/unittest; no managed pytest or real NATS.
- Maintainer first real pytest run Python 3.12.12, pytest 9.2.0:
  87 passed, 1 failed in 55.09 s. Real broker subprocess returned
  exit 1 after deliberate SIGTERM with orderly shutdown diagnostics;
  first NATS/registry-outage assertions passed before the teardown
  check. Corrective test-only patch
  `issue-70-task5-nats-shutdown-fix.patch`, SHA-256
  `1cd21609e5d4055d726d9df1f055b4e42a5be20e9c26290f5c8913dca9761a49`,
  changes only `systems/dummy/tests/test_gaia_device_publication.py`
  from blob `8ebcaaeccde943c060f83badcb7c3332fa5a5daf` to
  `9051cface6f6e34d94243f163b1c6e053e50472d`. Deliberate broker
  exit 1 accepted only with ordered shutdown markers, no fatal or
  shutdown-error evidence; reject early exit and other errors, retain
  strict normal exit for other processes. Independent six actual
  subprocess signal/exit probes passed; assistant seven probes passed
  plus publication suite 6 passed, 1 explicit real-NATS skip (16.176 s).
  No production changes from correction.
- Maintainer confirmed successful subsequent planned pytest block
  (all Gaia tests including the real NATS outage/recovery case, and
  the three existing publication/registry/interface suites), then
  commit/push and issue item 5. Exact final remote blobs and scope
  independently verified. Final local counts/timings not separately
  supplied; distinguish reported success from measured prior failure
  and assistant tests. No full-repository regression, real
  installation or physical hardware verification claimed for Task 5.

### Task 6 — Standalone and mixed-Device acceptance (COMPLETED)

- Verified remote implementation
  [35594def6c1de7670aa54888c7feb228e34a6d4a](https://github.com/marco-buttu/synqaro/commit/35594def6c1de7670aa54888c7feb228e34a6d4a),
  `Verify standalone and mixed-protocol Device operation`, exactly one
  commit and one added path, `systems/dummy/tests/test_gaia_device_processes.py`,
  481 lines, blob `1f8b4c588ff6998b16b59c9cf4d1b26210f992e7`.
  Exact blob and corrected line independently verified; issue item 6
  checked remotely. No production changes.
- Verified start checkpoint
  [8d6a6336fa5c855edb6c32426b0ff52207a61e5d](https://github.com/marco-buttu/synqaro/blob/8d6a6336fa5c855edb6c32426b0ff52207a61e5d/HANDOFF.md);
  patch-ready checkpoint
  [2fec6620d6610f538b065c94e71231179fdb0af6](https://github.com/marco-buttu/synqaro/blob/2fec6620d6610f538b065c94e71231179fdb0af6/HANDOFF.md),
  blob `06470ca0b0ea703bd507eab4fe85466b36b2f46c`, preserves exact
  original patch checksum, independent review and detailed local
  results. Assistant applied-patch tests: 88 passed, 5 explicit
  real-NATS skips in 54.083 s; twice repeated faults/process suite
  11 passed and 4 explicit skips (17.722 s, 17.979 s). These are
  reconstructed-subset unittest runs, not full pytest.
- Maintainer first real-process pytest run (Python 3.12.12,
  pytest 9.2.0, Linux): 2 passed (both standalone, including real
  NATS), 3 failed (mixed cases all failed at private directory setup),
  6.24 s. Root cause: helper created `gaia_root` using default
  directory permissions incompatible with the existing private
  configuration-store guard in that environment. Test-only
  correction `gaia_root.mkdir(mode=0o700)`, replacing the expected
  original blob `c35dc797ebc0048ccf285b428f73203f7a13c5f1` with
  the independently verified final blob above. No change to the
  configuration security policy. Maintainer confirmed all five
  new process tests passed after correction.
- Five actual foreground acceptance tests cover standalone Gaia
  without/with NATS, coexistence with the existing receiver using
  its default managed transport, and distinct registry/broker
  outage and recovery scenarios. Verified fresh hardware reads,
  literal UDP exchange and wrong-peer rejection, both model
  identities, common publication envelope, independent writes,
  discovery, per-session leases, resource release and unaffected
  default Device. No new Device interface or abstractions.
- Maintainer executed the fail-fast planned regression block on
  the corrected file (targeted Device suites, twice repeated
  faults/process suite, hardware suites, contract validation,
  contract tests and full pytest). Reported full suite:
  **1382 passed, 3 skipped, 1 warning, 344.11 s (0:05:44)**.
  Skip reasons exactly:
  `tests/synqaro/test_device_framework_only.py:43`,
  `tests/test_installation.py:536`,
  `systems/dummy/tests/test_backend_installation.py:224` —
  enable explicitly for real pip/venv installation. NATS tests
  were not skipped in the maintainer full run. Warning text and
  individual intermediate result counts/timings not supplied.
  Python 3.12.12/Linux established in the initial Task-6 test
  output; no fresh full platform string supplied. No actual
  pip/venv installation or physical hardware verification claimed.
- Complete branch scope independently compared against verified
  main: seven commits and 19 paths (approved plan/design, nine
  Gaia Device modules, model-local test support and tests).
  Framework, default model, protocol libraries, manager, GUI,
  dependencies and packaging unchanged.

### Task 7 — Operation guide and architectural findings (COMPLETED)

Maintainer confirmed Task-6 commit/push and continuation. Verified
Task-7 start checkpoint
[e917e8d95a5e32e8cf55970988d39d797c590372](https://github.com/marco-buttu/synqaro/blob/e917e8d95a5e32e8cf55970988d39d797c590372/HANDOFF.md),
blob `18e346891381aa1bf8fba6deab66f374f21dc501`, before writing.
Verified patch-ready checkpoint
[f7f33308fa44f8ff38d96b3e88f04885fee948b9](https://github.com/marco-buttu/synqaro/blob/f7f33308fa44f8ff38d96b3e88f04885fee948b9/HANDOFF.md),
blob `03bee19e64d4d9bdc7e4e58baa2ffd3de66a71b1`.
Verified remote implementation
[a8a93a5ceb31a6bd1caaf8e278e583f0e1845ca2](https://github.com/marco-buttu/synqaro/commit/a8a93a5ceb31a6bd1caaf8e278e583f0e1845ca2),
`Document Gaia receiver Device integration and verification`,
exactly one commit and one added documentation path beyond Task 6
at `35594def6c1de7670aa54888c7feb228e34a6d4a`. Exact remote
guide blob independently matches expected; issue task 7 checked.
Maintainer confirmed running the exact extracted example successfully,
then commit/push. Separate output/timing not supplied by maintainer;
the assistant's three actual example runs are recorded below.

- Recoverable artifact `issue-70-task7-reference.patch`, SHA-256
  `aa8fd8535848915375da057149e05ebb35d535f9c6cf44b403c5b514fdc49ebe`.
  Adds only `systems/dummy/docs/fictitious_gaia_receiver_device_reference.md`,
  681 lines; blob `aaa28e01dd1ab51169afd8fe22606292f61113dd`.
  Verified patch application to clean reconstructed baseline with
  exact corrected Task-6 test blob, full-index patch equality,
  whitespace and single-path scope.
- Guide covers independent simulator/Device provisioning, actual
  typed HTTP and operation results and readback, configuration
  revisions, units, identity/health/timestamps, NATS/registry
  launch and discovery, unknown-write containment and isolated
  recovery procedure. Documents observed architectural fit and
  current default CLI/managed TCP simulator boundary, not new
  abstractions. Cites actual prior acceptance evidence/limits.
- Extracted the single Python example in section 2 and executed it
  three times in the reconstructed source environment with Python
  3.12.16, Linux 6.18.64/glibc 2.41, ResourceWarning as an error.
  Each completed with:
  `Verified: identity, typed operations, readback, units and configuration revision.`
  `Drain code: 250; enable/current: true/25 mA then false/0 mA.`
  `Foreground processes stopped; temporary configuration removed.`
  Actual separate foreground module processes, init/run, private
  file edit/reconciliation, explicit ephemeral UDP/TCP endpoints,
  duplicate ID and cancel refusal, readbacks/units, revision guard
  and HTTP port release. No default broker contacted. Exact Python
  example bytes verified unchanged in final document.
- Independent complete-branch review matched all 19 remote blobs
  at Task-6 head, compared seven commits and added paths against
  main, verified current manager/CLI sources and all references
  including 23 explicitly cited test method names. No blocking
  defect. Reviewed reference and verified example coverage; added
  clarification about per-terminal variables and NATS sequence
  gaps. No shared code/interface change.
- Optional service-launch walkthrough not rerun here: nats-server,
  nats-py, complete managed CLI and managed pytest unavailable in
  reconstructed environment. Task-6 maintainer process tests and
  full 1382-pass regression remain actual real-broker/registry
  evidence. No additional full-suite, physical-hardware or real
  installation claim for this documentation-only task. Maintainer
  confirmed the final full-checkout example block. No further full
  regression asserted.

### Issue #70 — Merged and closed (COMPLETED)

- Verified PR-ready checkpoint
  [ebd95d021a1f62cdc52004e3fa3f36fbd65e0b87](https://github.com/marco-buttu/synqaro/blob/ebd95d021a1f62cdc52004e3fa3f36fbd65e0b87/HANDOFF.md),
  blob `eed4c1ecd3570b071e3fdda28c05c9523217b129`.
  Maintainer opened [PR #71](https://github.com/marco-buttu/synqaro/pull/71)
  with title `Implement the Gaia-inspired receiver Device` and
  `Closes #70` in the description. Verified base/head, all 20
  expected paths, no merge conflict, and no reported GitHub CI
  statuses, pull-request/push workflows or submitted GitHub reviews.
  This absence is not a CI pass; the independent reviews and local
  acceptance evidence are documented above.
- Maintainer confirmed merge. GitHub reports PR #71 merged and closed
  on 2026-12-28 at 07:56:26 UTC. Issue #70 is closed with all seven
  tasks checked. Verified main at
  `5be6cafe88421fb497b7862969ec648e8c772e24` and PR head
  `a8a93a5ceb31a6bd1caaf8e278e583f0e1845ca2`. Main advanced by
  nine commits from the pre-issue base (eight development commits
  and one merge commit); comparison of approved head to merged main
  shows zero file changes. All 20 exact merged blobs independently
  matched the validated local baseline, including the corrected
  Task-6 test and Task-7 documentation. No additional code changes
  or regression run after merge are claimed.
- Actual full maintainer regression: 1382 passed, 3 skipped
  (explicit real-installation opt-in), 1 warning, 344.11 s.
  All five real process acceptance tests passed, including NATS;
  isolated guide example passed in the full checkout and three
  assistant runs in the reconstructed source environment.
  No physical-hardware or actual pip/venv installation verification.
- Architectural result: a distinct UDP hardware protocol integrated
  at the model-local Device level, with the same existing typed
  HTTP/JSON, NATS and registry interfaces. The unchanged default
  managed TCP Device coexisted and retained its independent hardware
  transport; registry and broker loss/recovery were verified.
  No shared protocol, framework, dependency, packaging, manager,
  default Device or GUI change required. Gaia's simulator remains
  independently managed. The ordinary manager/CLI boundary remains
  documented in the
  [operating guide](https://github.com/marco-buttu/synqaro/blob/5be6cafe88421fb497b7862969ec648e8c772e24/systems/dummy/docs/fictitious_gaia_receiver_device_reference.md).
  Do not assume a unified simulator manager, generic protocol
  adapter, physical hardware safety or durable quarantine has been
  implemented.

**Next action:** publish this handoff-only closure update against
`ebd95d021a1f62cdc52004e3fa3f36fbd65e0b87`; verify the new remote
checkpoint and switch the maintainer checkout to main, fast-forward
only, to `5be6cafe88421fb497b7862969ec648e8c772e24`.
Do not merge handoff into main. All work for #70 is complete.
No new issue, scope or code change is authorized yet. Await the
maintainer's decision about the next project objective. Re-read
current AGENTS and relevant source/docs before proposing or
implementing any new changes.
