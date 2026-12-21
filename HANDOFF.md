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

## 4. Current checkpoint — 2026-12-21

### Remote state (checked 2026-12-21)

- Default branch: `main`, HEAD
  [01318620d349912cc1c2a52bbcfb0c88b97ed185](https://github.com/marco-buttu/synqaro/commit/01318620d349912cc1c2a52bbcfb0c88b97ed185).
- Active issue: **none**. No development task or patch is pending.
  The maintainer has not selected the next issue.
- Last completed issue: [#66 — Define and implement the fictitious mount Device](https://github.com/marco-buttu/synqaro/issues/66),
  **closed as completed**, all eight task boxes checked.
- [PR #67](https://github.com/marco-buttu/synqaro/pull/67) merged into
  `main` on 2026-12-21 at 15:14:06 UTC, following explicit maintainer
  confirmation. The merge commit has parents
  `498cc2257c5d7ada6c74049dfd56bfa38cac11cb` (previous main) and
  `f29f709309fbe1adb943d6e73d4ab393e7e5b922` (verified development HEAD).
  The actual main/merge tree is
  `64e2d3f1301801b9bd93c96c5c0976e173ef5fef`, exactly the fully
  verified development tree. All nine development commits are
  preserved. Issue #66 closed at 15:14:07 UTC.
- Former development branch `fix-issue-66` has been deleted remotely
  (GitHub returned Branch not found); this is consistent with the
  completed merge. Do not recreate it or reapply any old patch.
- Handoff completion checkpoint before merge:
  `a94d815499154e0a1e1f58ece6c6852b33ef6b05`.
  This separate coordination branch has not been merged into main.
- Open issues at this check (not a priority order):
  [#22](https://github.com/marco-buttu/synqaro/issues/22) — Explain how to
  verify the fictitious receiver through CLI, GUI, and automated tests;
  [#31](https://github.com/marco-buttu/synqaro/issues/31) — Refresh
  Configuration runtime observation when opening the workspace;
  [#43](https://github.com/marco-buttu/synqaro/issues/43) — Enforce
  hardware integration context loading and approval gates;
  [#54](https://github.com/marco-buttu/synqaro/issues/54) — Evaluate GUI
  frontend for receiver and backend hardware. Review current issue
  contents, comments and dependencies before proposing a next step.
  GUI implementation remains out of scope unless the maintainer
  explicitly changes that boundary.
- Issue #62 (Device registry), #64 (fictitious mount hardware) and
  #66 (fictitious mount Device) are completed. Receiver, Backend and
  Mount Devices are implemented in the Dummy system.

### Approved inputs for issue #66

These are historical references for the completed issue #66, now on
`main`. Read them if relevant to subsequent work and prefer their
exact recorded versions when verifying the historical baseline.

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
The plan still describes its initial proposed status. All eight issue
checklist items are checked and the issue is closed. Use the approval
evidence, remote commit history and this checkpoint to reconcile the
facts. Do not silently rewrite approved design documents.

### Implementation progress

The following numbers refer to the five **tasks in the approved implementation
plan**, not the broader task checklist in the issue.

| Task | Plan task | Status |
| --- | --- | --- |
| 1 | Provision and run the passive mount Device | `COMPLETED` — remote commit `8c274bf4df37d9633a3fb9b8f65921b4e68f392a`; maintainer confirmed local tests passed before pushing |
| 2 | Admit and track moves, including tracked cancellation | `COMPLETED` — remote commit `9c752814b6c0b282a4b36edca7ebdf9fa1b186b1`; maintainer confirmed local tests passed |
| 3 | Handle untracked motion, explicit stop and reboot | `COMPLETED` — remote commit `083c1cb3067c96d40038e57644f9a16e8461978a`; maintainer confirmed local tests passed |
| 4 | Verify common interface, real NATS, optional registry and installation | `COMPLETED` — remote commit `19404b84ef7b31a1e2403931abc6b215bb549af7`; maintainer confirmed required local tests passed |
| 5 | Measure real nominal 20 Hz and record final acceptance | `COMPLETED` — remote commit `f29f709309fbe1adb943d6e73d4ab393e7e5b922`; real NATS acceptance and final local regression passed. |

### Last completed task — Task 5 (COMPLETED)

- Final documentation commit: `f29f709309fbe1adb943d6e73d4ab393e7e5b922`,
  parent `8812046bd7eec5f72c0477395bc35d459bb210ef`,
  tree `64e2d3f1301801b9bd93c96c5c0976e173ef5fef`. The remote commit,
  parent, message and tree match the independently applied final
  documentation patch. The final [operation and verification guide](https://github.com/marco-buttu/synqaro/blob/f29f709309fbe1adb943d6e73d4ab393e7e5b922/systems/dummy/docs/fictitious_mount_device_operation.md)
  includes provisioning, HTTP examples, configuration, NATS,
  observed measurements and limits. The guide's final regression gate
  is phrased as pending at the time of writing; the actual subsequent
  regression result is recorded below and belongs in the PR evidence.
- Handoff history: initial Task 5 checkpoint
  `9b61b0eb82536406cf1fe0c53c8b3389014a5702`, measurement patch-ready
  `e5873c8486f163842d5684021fe3fabb45a770d6`, final documentation
  patch-ready `b7d11c3bcfd7ba98dd5c6f64477245edf4f19027`.
  All delivered implementation/documentation patches are committed;
  do not reapply them. Previous handoff commits preserve detailed
  intermediate test and patch evidence, including Task 4.
- Measurement tool initially committed as
  `c02b941df895876198a16a942afdfbbe68daf510`. The original real
  measurement exposed accumulated publication drift: 98, 98, 99,
  98 dispatches in fixed five-second windows despite all 100
  consecutive messages eventually being delivered. Nominal acceptance
  failed. Preserve the original evidence, not just the corrected run.
- Maintainer explicitly approved a bounded shared scheduler correction:
  deadlines advance from nominal due slots, overdue instants are
  skipped rather than sent in catch-up bursts. Also approved the
  measurement boundary refinement: the independent fixed reference
  follows actual scheduler deadlines, rejecting missing/duplicate
  slots and out-of-slot dispatches. No public interface, contract,
  architecture or GUI changes. Corrected source committed at
  `8812046bd7eec5f72c0477395bc35d459bb210ef`, tree
  `2733d20d9adbb02c12a44e0862c907c0d373cc9c`, verified exactly.
  Do not apply superseded scheduler-only or correction patches.

#### Real NATS acceptance

The maintainer ran the actual corrected simulator/Device measurement
on 2026-12-21 at 14:21:08–14:21:32 UTC using Python 3.12.12,
Linux 6.8.0-139, 20 logical CPUs, NATS Server 2.10.7, nats-py 2.17.0,
Uvicorn 0.54.0, actual TCP and HTTP over IPv4 loopback, independent
subscriber connections and separate owned broker process. Source was
`c02b941df895876198a16a942afdfbbe68daf510` plus the exact four-file
correction later committed as `8812046bd7eec5f72c0477395bc35d459bb210ef`.
Tool SHA-256
`2fb3d68102d411d7b7bb1e5398391ab8b233dc2abecf0f2f5ae09557b583c24c`.
All four conditions, comparisons and outage/restart checks passed.

| Condition | Subscribers | Acquisition Hz | Dispatch Hz | Dispatches in 5 s | Distinct published observations |
| --- | ---: | ---: | ---: | ---: | ---: |
| idle | 1 | 19.999510 | 19.999285 | 100 | 100 |
| idle | 2 | 20.003689 | 20.002160 | 100 | 100 |
| moving | 1 | 20.002714 | 20.001022 | 100 | 99 |
| moving | 2 | 20.001859 | 20.002016 | 100 | 99 |

Each condition observed 100 acquisition and publication due slots,
100 wire requests, validated observations, publish calls, flushes and
deliveries per subscriber. No extra polling with two subscribers, missed
or duplicate due slots, unanswered requests or subscriber sequence gaps.
Each moving case had one legitimate repeated publication and 12
elevation-clamped samples; coherence passed. Offline scenario: 10 hardware
position reads, successful offline move, no replay, same session after
broker recovery (sequence 2 to 3, gap zero). Device restart: new session
sequence 1, first valid sequence 2, unchanged hardware boot, prior
operation absent and configuration revision 2 persisted. No physical
hardware, production real-time or durable-delivery claim.

Raw verification evidence (attachments supplied by the maintainer,
retained in the local verification record; attach to issue/PR if available):

- Original failed result: `Pasted text(7).txt`, SHA-256
  `222faa2df91dd4ecd433618cfa7b8083ed07a4401f13a8ecd2d52795715d54cc`;
  JSON stdout saved on maintainer host at
  `/tmp/synqaro-mount-device-measurement.json`.
- Corrected passing result: `Pasted text(8).txt`, SHA-256
  `f1d2b56c8447a1ccf59ee6a687db6479c54fcccae4616b454844a18aee3efdc7`;
  JSON stdout saved on maintainer host at
  `/tmp/synqaro-mount-device-measurement-corrected.json`.
  These hashes identify the supplied terminal-output attachments,
  not necessarily the separate JSON stdout files. Temporary files may
  be overwritten; if evidence is unavailable, ask the maintainer.
- Full timing distributions and measurement environment are in the
  final operation guide; repeat using
  `PYTHONPATH=src:systems/dummy/src .venv/bin/python systems/dummy/tools/measure_mount_device.py`
  with real broker prerequisites, not a substituted broker.

#### Final regression and scope verification

- Maintainer ran the final fail-fast command block from the development
  checkout, checking NATS executable, nats-py and Google Chrome
  availability, applying the documentation patch, and running:
  ```sh
  .venv/bin/pytest -ra tests
  .venv/bin/pytest -ra systems/dummy/tests
  SYNQARO_REAL_INSTALL_TEST=1 .venv/bin/pytest -ra
  git diff --check
  ```
  The final enabled full suite reported **1292 passed, 1 warning in
  327.85 s (0:05:27)**, no failures or skips; final status showed only
  the expected new guide. Separate framework/Dummy counts were not
  supplied, but the fail-fast block reached the final suite and status.
  The warning is StarletteDeprecationWarning from FastAPI TestClient
  using httpx; no corrective dependency change was made.
- Independent agent regression of the preceding code tree remains
  distinct from the maintainer's result: 17 timing tests passed;
  expanded coverage 27 passed, 5 actual broker tests skipped
  because nats-server was absent; limited full sandbox suite 1152
  passed, 118 failed, 19 errors, 9 skipped, 1 warning, 574 subtests
  passed. All 131 unique failed/error nodes matched Task 4's known
  sandbox baseline. The later documentation-only verification
  independently checked patch application, guide links, shell syntax,
  actual CLI inventory validation and private Device init (mode 0600).
  Do not treat sandbox skips, failures or substituted broker tests as
  acceptance. The maintainer's actual enabled full suite and real
  measurement provide the final evidence.
- Pre-merge remote comparison `main...fix-issue-66`: 9 commits ahead,
  0 behind, 25 changed files. Changes match the planned Dummy Device, CLI
  integration, tests, plan, design, measurement/operation guide, and
  separately approved shared publisher correction plus its tests.
  No GUI, hardware contract, shared public interface or unrelated
  change identified. No HANDOFF.md on the issue branch diff.

### Current state and next action

No implementation task is in progress. All five tasks for issue #66
are complete, the PR #67 is merged, the issue is closed and the actual
main tree matches the locally tested development tree. The maintainer
explicitly authorized and performed the merge.

- Publish this final closure checkpoint to `handoff`, based on
  `a94d815499154e0a1e1f58ece6c6852b33ef6b05`. Return to `main`
  and fast-forward the local copy; verify it matches
  `01318620d349912cc1c2a52bbcfb0c88b97ed185`.
- No additional implementation or regression is required just to
  update this coordination file. Retain the measurement records and
  the exact enabled full regression result above. No new test run
  after merge is claimed: the merge tree is identical to the
  previously verified development tree.
- Await the maintainer's selection of the next issue. On takeover,
  inspect the latest main, open issues and relevant comments as
  described in section 1; report the current state and any concrete
  findings. Do not reopen issue #66, choose a new task, change scope,
  create a branch or start implementation without direction.
- When the maintainer selects and approves a new task, record the
  exact new development branch/base and publish an IN_PROGRESS
  checkpoint before implementing it. Continue the manual patch,
  local test, commit and push workflow.

**Next verification gate:** final closure checkpoint published,
local main aligned with the verified merged tree, and explicit
maintainer selection of a new issue before any new development.
