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
   development branch, and verify their current remote full commit SHAs. Read
   `AGENTS.md` from the actual development branch (including applicable
   directory-specific instructions). Follow its instructions and required
   references. If the branch is missing or unreadable, report this and do not
   silently substitute another branch.
3. Read the repository's `README.md` and `docs/ai_project_context.md` for
   project context. Read the authoritative specifications, approved design,
   implementation plan, and relevant source code and tests for the current
   issue, as required by `AGENTS.md`. Do not assume that a historical document
   is still current or that every illustrative example is an approved
   requirement.
4. Inspect the current open issues, the active issue and **all its comments**,
   any related pull requests (including review comments), and relevant commit
   history. Check whether the issue is still open, the recorded branch exists,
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

## 4. Current checkpoint — 2026-12-21

### Remote state (checked 2026-12-21)

- Default branch: `main`, HEAD
  `498cc2257c5d7ada6c74049dfd56bfa38cac11cb`
  (merge of PR #65 for issue #64).
- Current issue: [#66 — Define and implement the fictitious mount Device](https://github.com/marco-buttu/synqaro/issues/66),
  **open**.
- Active development branch: [fix-issue-66](https://github.com/marco-buttu/synqaro/tree/fix-issue-66),
  remote HEAD `083c1cb3067c96d40038e57644f9a16e8461978a`.
- Latest verified implementation commit: same SHA,
  `Implement explicit mount stop and firmware reboot recovery`.
- Pull request: no PR for the `fix-issue-66` head was returned by GitHub at
  this check.
- Other open issues at the time of this check: #22, #31, #43 and #54.
  Do not switch to one of them without the maintainer's direction.
- Issue #62's Device registry and issue #64's fictitious mount hardware were
  completed before work on #66. The current issue's dependency references and
  acceptance criteria are recorded in the issue itself.

### Approved inputs for issue #66

Read these from the active development branch and review associated approval
evidence; prefer their exact recorded versions when verifying the baseline.

| Input | Authoritative reference |
| --- | --- |
| Repository instructions | `AGENTS.md`, and all applicable instructions/references it identifies |
| Project context | `README.md`, `docs/ai_project_context.md` |
| Device architecture and interface | `docs/device.md`, `docs/device_public_interface.md` |
| Hardware integration workflow | `docs/hardware_integration_workflow.md` |
| Hardware contract | `systems/dummy/contracts/models/fictitious_mount.yaml` (contract 0.2) |
| Hardware verification | `systems/dummy/docs/fictitious_mount_verification.md` (issue #64) |
| Approved mount Device design | `systems/dummy/docs/fictitious_mount_device_design.md`, revision 0.1; design commit `39c7a266c09d010757db8b9fcf53f3abceb06b81`, blob `081cba3e94f0e66b40c0628e66751c43c969a766`; [approval comment](https://github.com/marco-buttu/synqaro/issues/66#issuecomment-7901213366) |
| Implementation plan | `docs/superpowers/plans/2026-12-21-fictitious-mount-device.md`; plan commit `d82f62c4b19fe60083180583fc24f3f13649a29c`, blob `86f4c159e12159799afcf58b252e0ee9e8afaebb`; maintainer reviewed and authorized execution in the previous conversation |

The approved scope is in issue #66, its comment, the approved design, and
the plan. It is a simulator-only Dummy mount Device problem, not a GUI,
astronomical-tracking, physical hardware or shared-framework redesign.
Consult the design's full source record for additional referenced documents,
protocol and implementation precedents. Do not infer missing capabilities
or change the approved contract.

Discrepancies to keep visible: the versioned design still labels itself a
draft, while the exact revision is explicitly approved in the issue comment.
The plan still describes its initial proposed status. The maintainer has
checked the first four items in the issue checklist; the remaining four
items await the relevant Task 4 and Task 5 verification. Use the approval
evidence, remote commit history, and this checkpoint to reconcile the facts. Do not silently
rewrite approved design documents or mark issue tasks complete before their
acceptance criteria are met.

### Implementation progress

The following numbers refer to the five **tasks in the approved implementation
plan**, not the broader task checklist in the issue.

| Task | Plan task | Status |
| --- | --- | --- |
| 1 | Provision and run the passive mount Device | `COMPLETED` — remote commit `8c274bf4df37d9633a3fb9b8f65921b4e68f392a`; maintainer confirmed local tests passed before pushing |
| 2 | Admit and track moves, including tracked cancellation | `COMPLETED` — remote commit `9c752814b6c0b282a4b36edca7ebdf9fa1b186b1`; maintainer confirmed local tests passed |
| 3 | Handle untracked motion, explicit stop and reboot | `COMPLETED` — remote commit `083c1cb3067c96d40038e57644f9a16e8461978a`; maintainer confirmed local tests passed |
| 4 | Verify common interface, real NATS, optional registry and installation | **`PATCH_READY`** — test-only patch prepared and independently applied; real-broker and full installation verification still required locally. |
| 5 | Measure real nominal 20 Hz and record final acceptance | `NOT_STARTED` |

### Last completed task — Task 3

- Remote commit: `083c1cb3067c96d40038e57644f9a16e8461978a`,
  parent `9c752814b6c0b282a4b36edca7ebdf9fa1b186b1`.
  The remote tree `583e7818b39e0bd9f4df072c7917b84c40d24f2c` exactly
  matches the tree reconstructed by independently applying the delivered
  patch to the verified Task 2 base tree
  `466d5dd9d1e9f70a026c6af7d76244afb5a95837`.
- Authority: Task 3 of the approved implementation plan and design. The
  pre-implementation `IN_PROGRESS` checkpoint was published in handoff
  commit `1757fbe6e64e978f2770ae865e229fee38fe9b21`; the subsequent
  `PATCH_READY` checkpoint was published in handoff commit
  `5dfff5e9147c1aac595ae6976372bb88f1a2fcb0`.
- Delivered patch: `issue-66-mount-device-phase-3.patch`, SHA-256
  `c28e52a6b52cfd98d36536f8487523145b69107a5be11d726e78dd62fb3e3eb7`.
  The committed implementation is now recoverable from GitHub; do not
  reapply the patch. The five changed files contain 827 insertions and
  22 deletions:
  - `systems/dummy/src/synqaro_dummy/devices/mount/api.py`
  - `systems/dummy/src/synqaro_dummy/devices/mount/operations.py`
  - `systems/dummy/src/synqaro_dummy/devices/mount/state.py`
  - `systems/dummy/tests/dummy_tests/devices/test_mount_device_read_side.py`
  - `systems/dummy/tests/dummy_tests/devices/test_mount_device_recovery.py`
- Implemented scope: typed `POST /stop_move` and `POST /reboot` operations,
  strict original JSON and boot-ID validation, one modifying reservation,
  verified current untracked movement, no automatic replay, preserved
  unresolved prior move and old position invalidation during reboot.
  Stop success establishes cessation of the observed movement and records
  the actual terminal move state, not that cancel caused completion.
  A reboot succeeds only after attributable acceptance and a verified
  changed compatible boot; a changed boot alone does not prove the
  request's success.
- Implementation decisions: a confirmed stop rejection observed while
  movement is still active remains failed, with incompatible commands
  blocked until cessation. If cessation is temporarily unverifiable,
  preserve the rejection code and report unknown. If the pre-send
  verification fails, the failed request has no wire effect and does not
  claim cessation; actual activity or the prior move retains the gate.
  A correlated reboot acceptance receipt from the original session
  remains valid even if the expected disconnect races coroutine resumption.
  These implement the approved design without changes to the shared
  protocol, architecture, or GUI.
- Verification: the initial 11 new cases failed for absent functionality
  before production implementation; additional failures were reproduced
  for rejection evidence, stop pre-send verification and competing
  cancellation/reboot admissions. The final 17 new recovery tests pass.
  On an independent clean application of the patch, the recovery, prior
  mount Device operation/read-side/provisioning, hardware client and
  conformance focused run passed: 85 tests and 44 subtests. Patch apply
  check and diff whitespace checks passed.
- Full-suite limited sandbox run: 1,138 passed, 118 failed, 19 errors,
  6 skipped, 570 subtests passed. Exactly the same 131 unique failed/error
  test nodes as the Task 2 sandbox comparison; no new failing nodes.
  The full suite did not pass in the limited agent environment.
- Maintainer verification: explicitly confirmed the local test suite passed,
  then confirmed the commit and push. Exact local test counts were not
  supplied. The remote parent, commit message and exact implementation tree
  were independently verified.
- Issue #66 is still open, no related pull request was returned by GitHub,
  and the remaining acceptance gates have not been completed.

### Current task — Task 4 (PATCH_READY)

- Task: verify common interface, real NATS, optional registry and
  installation. The maintainer explicitly authorized Task 4 on 2026-12-21.
- Development branch: `fix-issue-66`.
- Exact implementation base: `083c1cb3067c96d40038e57644f9a16e8461978a`
  (tree `583e7818b39e0bd9f4df072c7917b84c40d24f2c`).
- Authority: Task 4 of the approved versioned plan (blob
  `86f4c159e12159799afcf58b252e0ee9e8afaebb`), design and issue #66.
  The initial checkpoint was independently verified on the remote before
  implementation (handoff commit
  `c20fed834f4de2863acdd3aed8d590753afb7c90`).
- Last completed step: prepared and independently applied the complete
  test-only patch against the exact remote base tree. **Task 4 is not yet
  committed, pushed or accepted**. Issue #66 remains open, its first four
  checklist items checked; remaining acceptance gates are incomplete.
- Artifact: `issue-66-mount-device-phase-4.patch` (56,952 bytes), saved
  among the maintainer's ChatGPT Library files by filename. Verify SHA-256
  `08121d94d85f11ba32d95d1d689e7bc89f8ac5fccc4d974bf0e046a9268745a0`.
  If the artifact cannot be recovered, request the maintainer's copy or
  restart only this task after confirmation. The exact candidate tree is
  `e174fa7b0790122a0333be38dfb2f9e03f33b7b7`. The four changed test files
  contain 917 insertions and 10 deletions:
  - `systems/dummy/tests/dummy_tests/devices/test_device_interface_conformance.py`
  - `systems/dummy/tests/dummy_tests/devices/test_mount_device_processes.py`
  - `systems/dummy/tests/mount_device_installation_probe.py`
  - `systems/dummy/tests/test_backend_installation.py`
- Scope: add mount to the existing four common conformance cases while
  preserving receiver/backend checks; test typed two-axis units, ranges and
  tracking; real NATS fanout, passive versus fresh reads, fixed equivalent
  acquisition slots and outage/recovery without replay; standalone/opt-in
  registry, independent Device and hardware-process restart/shutdown;
  installed mount CLI, motion, ownership and uninstall preservation within
  the existing opt-in installation test. No production code, shared
  interfaces, architecture, hardware contract or GUI changed.
- Test decisions: retain the exported receiver/backend `CASES` tuple and
  use `CONFORMANCE_CASES` for all three models. The process tests run a real
  simulator in a separate owned Python process and the actual Device CLI;
  the installed end-to-end test uses the installed simulator CLI. Test
  both broker-absent and real-broker variants; the latter require
  `nats-server` and `nats-py`. For deterministic no-amplification checks,
  drive equal explicit acquisition slots while the real publisher and
  broker operate, not a nominal-rate benchmark (Task 5). In the real
  reconnect test, gate the next connection until observers subscribe
  without replacing the NATS transport. The installed probe deliberately
  edits its private broker URL before startup and checks exactly one
  revision/hash reconciliation, then preservation of the normalized file.
- Agent verification:
  - Clean application and staged diff checks passed. On an independent
    clean application of the delivered patch, common conformance and
    process tests plus the default installation test: 8 passed, 4 skipped
    (three actual NATS variants; one opt-in installation), 12 subtests
    passed. No failures in this focused run.
  - Real broker prerequisite `nats-server` was absent in the agent
    environment. `nats-py` was importable. Three actual broker tests were
    therefore skipped, not passed.
  - The enabled end-to-end installation test failed on the existing
    backend simulator startup, before reaching the mount. The same
    failure was reproduced on the exact Task 3 base: `RUNTIME_FAILURE`,
    `[Errno 1] Operation not permitted` accessing runtime directory or
    /proc. The isolated package installation itself reached the probe.
    A separate package-only smoke with the installed interpreter, actual
    installed mount Device CLI, and independently started real TCP
    simulator (not the installed simulator supervisor) passed after
    correcting the test's expectation of configuration normalization.
    Source checkout removed, imports verified inside installed site,
    move (0,45) to (1,45) succeeded, HTTP port released, uninstall preserved
    normalized configuration and default inventory. This is partial
    installed evidence, not a passing real end-to-end installation test.
  - Intermediate Device suite: 246 passed, 1 failed, 6 skipped, 18
    subtests passed. The failed receiver foreground startup test is also
    among Task 3's limited-environment failures.
  - Full regression with the final common/process cases: 1,142 passed,
    118 failed, 19 errors, 9 skipped, 1 warning. The set of 131 unique
    failed/error nodes exactly matches the Task 3 sandbox baseline.
    No new failing nodes detected. The ordinary full suite skipped
    the opt-in installation; the final installed probe normalization
    assertion was verified separately as described above.
- Maintainer verification: still required. No exact local test result
  or Task 4 remote implementation commit has been reported or verified.
- Pending: genuine NATS and full enabled installation plus local
  regression must pass before completion. No Task 5 implementation,
  pull request or merge has been authorized.

### Next action and verification gate

1. Verify this `PATCH_READY` checkpoint is published in the remote
   `handoff` branch. In the clean local checkout on the exact development
   base, verify the implementation patch identity, `git apply --check`,
   apply once, and run `git diff --check`. Reconcile any already-applied
   uncommitted changes rather than reapplying blindly.
2. Require `nats-server` on PATH and an importable `nats` in the venv.
   Run `.venv/bin/pytest -ra systems/dummy/tests/dummy_tests/devices/test_device_interface_conformance.py systems/dummy/tests/dummy_tests/devices/test_mount_device_processes.py`
   with all actual broker cases executed. Run
   `SYNQARO_REAL_INSTALL_TEST=1 .venv/bin/pytest -ra systems/dummy/tests/test_backend_installation.py`
   and `.venv/bin/pytest -ra` (including the Device suite).
   Obtain the maintainer's result; if a required case skips or fails,
   diagnose it before proceeding. Ask for output only as necessary.
3. When the required local verification passes, provide the full command
   block to stage the four exact paths, inspect the staged diff, commit
   `Verify mount common interface and independent deployment`, push
   `fix-issue-66`, and verify the local/remote SHA and clean checkout.
4. Independently verify the remote implementation commit/tree and prepare
   a separate completion handoff patch. Review the remaining issue
   checklist; Task 5 and final merge require maintainer confirmation.

**Next verification gate:** all required Task 4 local tests, including real
NATS and the enabled real installation, pass; the expected implementation
commit/tree and completion checkpoint are independently verified remotely.
Do not mark Task 4 complete on the basis of the limited agent run.
